"""File names and indexes come from qBittorrent, never from Telegram."""

from pathlib import PurePosixPath
import re

VIDEO = {".mkv", ".mp4", ".webm", ".avi", ".m4v", ".mov", ".ts", ".m2ts", ".mpg", ".mpeg", ".wmv"}
SAMPLE = re.compile(r"(?<!\w)(?:samples?|с[еэ]мпл)(?!\w)", re.I)
SEASON = re.compile(r"(?:\bS|season[ ._-]*|сезон[ ._-]*)(\d{1,3})(?:[ ._-]*E\d+|\b)", re.I)


def folders(files):
    return sorted(
        {
            parent.as_posix()
            for f in files
            for parent in PurePosixPath(f["path"]).parents
            if parent.as_posix() != "."
        }
    )


def season(f):
    m = SEASON.search(f["path"].replace("_", " "))
    return int(m[1]) if m else None


def select_files(files, action, arg=None):
    if action == "range":
        indexes = set()
        for part in arg.replace(" ", "").replace("–", "-").split(","):
            m = re.fullmatch(r"(\d{1,6})(?:-(\d{1,6}))?", part)
            if not m or not 1 <= int(m[1]) <= int(m[2] or m[1]) <= len(files):
                raise ValueError("Invalid range")
            indexes.update(range(int(m[1]) - 1, int(m[2] or m[1])))
    elif action == "video":
        indexes = {i for i, f in enumerate(files) if PurePosixPath(f["path"]).suffix.casefold() in VIDEO}
    elif action == "nosample":
        indexes = {
            i for i, f in enumerate(files) if f["priority"] and not SAMPLE.search(f["path"].replace("_", " "))
        }
    elif action == "folder":
        indexes = {i for i, f in enumerate(files) if f["path"].startswith(arg + "/")}
    elif action == "season":
        indexes = {i for i, f in enumerate(files) if season(f) == arg}
    elif action in {"all", "none"}:
        indexes = set(range(len(files))) if action == "all" else set()
    else:
        raise ValueError("Unknown selector")
    if not indexes and action != "none":
        raise ValueError("No matching files")
    for i, f in enumerate(files):
        f["priority"] = (f["priority"] or 1) if i in indexes else 0


def live_files(raw):
    return [
        {
            "path": f["name"],
            "size": f["size"],
            "priority": f["priority"],
            "index": f["index"],
            "progress": f.get("progress", 0),
        }
        for f in raw
    ]


async def commit_files(client, key, original, changes):
    if not changes or not any(f["priority"] for f in changes):
        return False
    current = live_files(await client.call("torrents_files", torrent_hash=key))

    def signature(files):
        return [(f["index"], f["path"], f["size"], f["priority"]) for f in files]

    if signature(current) != signature(original):
        return False
    # Enable before disabling. Never leave a torrent with no selected file.
    for priority in (7, 6, 1, 0):
        ids = [
            f["index"]
            for old, f in zip(current, changes, strict=True)
            if f["priority"] == priority and priority != old["priority"]
        ]
        if ids:
            await client.call("torrents_file_priority", torrent_hash=key, file_ids=ids, priority=priority)
    return True
