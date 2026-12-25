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
        return item.state in {"downloading", "forcedDL", "metaDL", "forcedMetaDL"}
    if status == "waiting":
        return item.state in {"queuedDL", "stalledDL"}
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
            for name in (
                "name",
                "progress",
                "dlspeed",
                "upspeed",
                "state",
                "size",
                "eta",
                "category",
                "num_seeds",
                "num_leechs",
                "ratio",
                "added_on",
                "completion_on",
                "last_activity",
                "amount_left",
                "save_path",
                "download_path",
            ):
                if name in changes:
                    values[name] = changes[name]
            rows[key] = Torrent(**values)
        return Snapshot(rid, rows, server)

    def select(self, status=None):
        return [item for item in self.torrents.values() if matches(item, status)]


@dataclass(frozen=True)
class Polling:
    download: int = 15
    upload: int = 60
    idle: int = 120
    retry_max: int = 300

    def __post_init__(self):
        if not 5 <= self.download <= self.upload <= self.idle <= self.retry_max <= 3600:
            raise ValueError("Expected 5 <= download <= upload <= idle <= retry_max <= 3600")

    def interval(self, snap, failures=0):
        if failures:
            return min(self.retry_max, self.download * 2 ** min(failures - 1, 10))
        delay = self.idle
        for row in snap.torrents.values():
            if matches(row, "stopped") or matches(row, "errors"):
                continue
            if row.state in {"downloading", "forcedDL", "metaDL", "forcedMetaDL"} or (
                row.progress < 1 and row.dlspeed > 0
            ):
                return self.download
            if row.state in {"uploading", "forcedUP"} or row.upspeed > 0:
                delay = self.upload
        return delay


class ServerSync:
    def __init__(self, fetch, clock=monotonic, polling=None):
        self.polling = polling or Polling()
        self.due = float("-inf")
        self.wake = asyncio.Event()
        self.fetch = fetch
        self.clock = clock
        self.lock = asyncio.Lock()
        self.snapshot = Snapshot()
        self.updated = float("-inf")
        self.failures = 0
        self.offline = False

    async def read(self, max_age=5):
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
            # A user refresh can shorten an idle wait. Never postpone a background check.
            candidate = self.updated if self.failures else self.updated + self.polling.interval(merged)
            if candidate < self.due:
                self.due = candidate
                self.wake.set()
            return merged

    async def wait_due(self):
        while (remaining := self.due - self.clock()) > 0:
            self.wake.clear()
            try:
                await asyncio.wait_for(self.wake.wait(), timeout=remaining)
            except TimeoutError:
                return

    def record_check(self, success):
        self.failures = 0 if success else self.failures + 1
        self.due = self.clock() + self.polling.interval(self.snapshot, self.failures)
        if not self.offline and self.failures >= 3:
            self.offline = True
            return "offline"
        if self.offline and success:
            self.offline = False
            return "online"
        return None
