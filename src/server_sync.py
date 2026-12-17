"""One serialized sync/maindata stream per bot process."""
import asyncio
from collections.abc import Mapping
from dataclasses import dataclass, field
from time import monotonic

from src.client_manager.entities.torrent import Torrent


def matches(item, status):
    if status in (None, "all"):
        return True
    if status == "errors":
        return item.state in {"error", "missingFiles"}
    if status == "completed":
        return item.progress >= 1
    if status == "downloading":
        return item.state in {"downloading", "forcedDL", "metaDL", "forcedMetaDL", "stalledDL", "queuedDL"}
    if status == "seeding":
        return item.state in {"uploading", "forcedUP", "stalledUP", "queuedUP"}
    if status == "stopped":
        return item.state in {"stoppedDL", "stoppedUP", "pausedDL", "pausedUP"}
    return False


@dataclass
class Snapshot:
    rid: int = 0
    torrents: dict[str, Torrent] = field(default_factory=dict)
    server: dict = field(default_factory=dict)

    def merge(self, data):
        rid = data["rid"]
        if type(rid) is not int or rid <= 0:
            raise ValueError("Invalid response ID")
        full = data.get("full_update", False)
        if not self.rid and not full:
            raise ValueError("Missing initial snapshot")
        rows = {} if full else self.torrents.copy()
        server = {} if full else self.server.copy()
        server.update(data.get("server_state", {}))
        for key in data.get("torrents_removed", []):
            rows.pop(key, None)
        for key, changes in data.get("torrents", {}).items():
            if not isinstance(changes, Mapping):
                raise ValueError("Invalid torrent update")
            previous = rows.get(key)
            values = vars(previous).copy() if previous else {"hash": key, "category": ""}
            for name in ("name", "progress", "dlspeed", "upspeed", "state", "size", "eta", "category",
                         "num_seeds", "num_leechs", "ratio", "added_on"):
                if name in changes:
                    values[name] = changes[name]
            rows[key] = Torrent(**values)
        return Snapshot(rid, rows, server)

    def select(self, status=None):
        return [item for item in self.torrents.values() if matches(item, status)]


class ServerSync:
    def __init__(self, fetch, clock=monotonic):
        self.fetch = fetch
        self.clock = clock
        self.lock = asyncio.Lock()
        self.snapshot = Snapshot()
        self.updated = float("-inf")
        self.failures = 0
        self.offline = False

    async def read(self, max_age=3):
        async with self.lock:
            if self.clock() - self.updated < max_age:
                return self.snapshot
            try:
                data = await self.fetch(self.snapshot.rid)
                merged = self.snapshot.merge(data)
            except Exception:
                # After a lost response the server may have advanced its cursor.
                self.snapshot = Snapshot()
                self.updated = float("-inf")
                raise
            self.snapshot = merged
            self.updated = self.clock()
            return merged

    def record_check(self, success):
        self.failures = 0 if success else self.failures + 1
        if not self.offline and self.failures >= 3:
            self.offline = True
            return "offline"
        if self.offline and success:
            self.offline = False
            return "online"
        return None
