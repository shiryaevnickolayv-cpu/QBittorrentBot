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


def apply_rules(settings, draft):
    if not draft.get("title"):
        return
    for rule in settings.rules:
        if rule.server != server_id(settings) or rule.contains.casefold() not in draft["title"].casefold():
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

    def refresh(self):
        if self.generation == self.root._generation:
            return
        self.sessions.clear()
        profiles = {}
        for sid, client in {"main": self.root.client, **self.root.servers}.items():
            users = [u for u in self.root.users if sid == "main" or u.user_id in client.allowed_users]
            profile = self.root.model_copy(update={"client": client, "users": users})
            profile._server_id = sid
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
