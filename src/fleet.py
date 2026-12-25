"""Runtime profiles, user selection and notification namespaces."""

import asyncio
import logging


def server_id(settings):
    return getattr(settings, "_server_id", "main")


def prefix(settings):
    return f"[{server_id(settings)}] " if getattr(settings, "servers", None) else ""


def marker(settings, key):
    sid = server_id(settings)
    return key if sid == "main" else f"server:{sid}:{key}"


def rule_matches(rule, draft):
    from fnmatch import fnmatchcase

    name = draft["title"].casefold()
    if rule.contains and rule.contains.casefold() not in name:
        return False
    if getattr(rule, "pattern", None) and not fnmatchcase(name, rule.pattern.casefold()):
        return False
    files = draft.get("files", [])
    if getattr(rule, "extension", None) and not any(
        f["path"].casefold().endswith("." + rule.extension.casefold().lstrip(".")) for f in files
    ):
        return False
    size = sum(f["size"] for f in files)
    return (getattr(rule, "min_mib", None) is None or size >= rule.min_mib * 1024**2) and (
        getattr(rule, "max_mib", None) is None or size <= rule.max_mib * 1024**2
    )


def apply_rules(settings, draft):
    if not draft.get("title"):
        return
    for rule in settings.rules:
        if rule.server != server_id(settings) or not rule_matches(rule, draft):
            continue
        if not draft.get("category") and rule.category in draft["categories"]:
            draft["category"] = rule.category
        draft.update(stopped=rule.stopped, top=rule.top, sequential=rule.sequential)
        break


class Fleet:
    def __init__(self, root):
        self.root = root
        self.generation = -1
        self.sessions = {}
        self.profiles = {}
        self.live = {}

    def stop_live(self, uid):
        task = self.live.pop(uid, None)
        if task:
            task.cancel()

    def refresh(self):
        if self.generation == self.root._generation:
            return
        for uid in list(self.live):
            self.stop_live(uid)
        self.sessions.clear()
        profiles = {}
        for sid, client in {"main": self.root.client, **self.root.servers}.items():
            users = [u for u in self.root.users if sid == "main" or u.user_id in client.allowed_users]
            profile = self.root.model_copy(update={"client": client, "users": users})
            profile._server_id = sid
            profile._timer_wake = asyncio.Event()
            profile._speed_lock = asyncio.Lock()
            profile._files_lock = asyncio.Lock()
            profile._intake = profile._sync = None
            profiles[sid] = profile
        self.profiles = profiles
        self.generation = self.root._generation

    def available(self, uid):
        self.refresh()
        return [sid for sid, profile in self.profiles.items() if any(u.user_id == uid for u in profile.users)]

    def select(self, uid, sid, floor):
        if sid not in self.available(uid):
            raise PermissionError("Server unavailable")
        self.sessions[uid] = (sid, floor)
        return self.profiles[sid]

    def current(self, uid, message_id):
        self.refresh()
        if uid not in self.sessions:
            return None
        sid, floor = self.sessions[uid]
        return self.profiles[sid] if message_id >= floor else None

    async def run(self, job, **kwargs):
        self.refresh()

        async def run_one(profile):
            try:
                await job(settings=profile, **kwargs)
            except Exception as exc:
                logging.error("Job %s on %s failed: %s", job.__name__, server_id(profile), type(exc).__name__)

        await asyncio.gather(*(run_one(profile) for profile in self.profiles.values() if profile.users))
