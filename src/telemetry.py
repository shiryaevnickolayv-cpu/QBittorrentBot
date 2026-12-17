"""Bounded daily counters and per-incident alert keys."""
from datetime import date, timedelta


def sample(history, server, today):
    pair = [server.get(k) for k in ("alltime_dl", "alltime_ul")]
    if not all(isinstance(n, int) and n >= 0 for n in pair):
        return
    last = history.get("last", pair)
    days = history.setdefault("days", {})
    bucket = days.setdefault(today.isoformat(), [0, 0])
    for i, current in enumerate(pair):
        bucket[i] += max(0, current - last[i])
    history["last"] = pair
    cutoff = (today - timedelta(days=29)).isoformat()
    history["days"] = {key: value for key, value in days.items() if key >= cutoff}


def totals(history, today, window):
    start = today - timedelta(days=window-1)
    rows = [v for k, v in history.get("days", {}).items() if start <= date.fromisoformat(k) <= today]
    return len(rows), sum(v[0] for v in rows), sum(v[1] for v in rows)


def incidents(history, snapshot, now, free_gib, stalled_minutes, max_gap=180):
    active = {}
    last = history.get("observed")
    previous = history.get("idle", {}) if last is not None and 0 <= now-last <= max_gap else {}
    idle = {}
    free = snapshot.server.get("free_space_on_disk")
    if free is not None and 0 <= free < free_gib * 1024**3:
        active["disk"] = None
    for t in snapshot.torrents.values():
        if t.state in {"error", "missingFiles"}:
            active["error:" + t.hash] = t
        elif t.state in {"downloading", "forcedDL", "metaDL", "forcedMetaDL", "stalledDL"} and t.progress < 1 and not t.dlspeed:
            old = previous.get(t.hash)
            since = old[0] if old and old[1] == t.progress else now
            idle[t.hash] = [since, t.progress]
            if now - since >= stalled_minutes * 60:
                active["idle:" + t.hash] = t
    history.update(idle=idle, observed=now)
    return active


def pending(active, sent, enabled, categories):
    return {key: item for key, item in active.items()
            if key not in sent and key.split(":")[0] in enabled
            and (item is None or not categories or item.category in categories)}
