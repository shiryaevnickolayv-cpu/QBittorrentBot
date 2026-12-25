"""Preferences share the existing server- and user-scoped monitor key."""

import json
from src.fleet import server_id


def pref_key(settings, uid):
    return f"monitor:{server_id(settings)}:prefs:{uid}"


async def prefs(redis, settings, uid):
    return json.loads(await redis.get(pref_key(settings, uid)) or "{}")


async def save(redis, settings, uid, data):
    await redis.set(pref_key(settings, uid), json.dumps(data))


def toggle(data, field, key):
    values = data.setdefault(field, [])
    if key in values:
        values.remove(key)
        return False
    values.append(key)
    return True
