"""Validate torrent metadata and build an explicit, ordered priority vector."""
import re
from urllib.parse import parse_qs, urlsplit


def valid_magnet(source):
    if not source.startswith("magnet:?") or any(c.isspace() for c in source):
        return False
    values = parse_qs(urlsplit(source).query).get("xt", [])
    return any(re.fullmatch(r"urn:(?:btih:(?:[a-f0-9]{40}|[a-z2-7]{32})|btmh:1220[a-f0-9]{64})", v, re.I)
               for v in values)


def preview(raw):
    info = raw["info"]
    key = raw["hash"]
    if not re.fullmatch("[0-9a-fA-F]{40}", key) or not info["files"]:
        raise ValueError("Invalid metadata")
    files = [{"path": f["path"], "size": int(f["length"]), "priority": int(f.get("priority", 1))}
             for f in info["files"]]
    return {"key": key, "title": info["name"], "files": files}


def selection(files):
    chosen = [f for f in files if f["priority"]]
    return len(chosen), sum(f["size"] for f in chosen)


def add_options(draft):
    priorities = [row["priority"] for row in draft["files"]]
    if not any(priorities):
        raise ValueError("No files selected")
    return dict(urls=draft["key"], file_priorities=priorities, category=draft.get("category") or None,
                is_stopped=draft.get("stopped", False), add_to_top_of_queue=draft.get("top", False),
                is_sequential_download=draft.get("sequential", False))
