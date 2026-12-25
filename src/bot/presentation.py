"""Formatting and per-message list preferences. No Telegram requests here."""

from dataclasses import dataclass, field
from time import time
from secrets import token_hex
from html import escape

from src.server_sync import matches
from src.utils import convert_eta, convert_size, convert_speed, status_icon

SECTIONS = ("all", "downloading", "seeding", "completed", "stopped", "errors", "waiting")
SORTS = {
    "default": ("По умолчанию", "Default"),
    "name": ("Название А–Я", "Name A–Z"),
    "speed": ("Скорость ↓", "Speed ↓"),
    "progress": ("Прогресс ↓", "Progress ↓"),
    "size": ("Размер ↓", "Size ↓"),
    "added": ("Сначала новые", "Newest"),
}


@dataclass
class View:
    message_id: int
    status: str = "all"
    page: int = 1
    query: str = ""
    order: str = "default"
    category: str | None = None
    special: str = ""
    mode: str = "normal"
    favorites: list[str] = field(default_factory=list)
    selecting: bool = False
    selected: list[str] = field(default_factory=list)
    token: str = field(default_factory=lambda: token_hex(5), compare=False)

    def preferences(self, data):
        self.favorites = data.get("favorites", [])
        self.mode = data.get("display", "normal")
        if data.get("order") in SORTS:
            self.order = data["order"]

    @classmethod
    def restore(cls, data, message_id):
        saved = data.get("browse", {})
        if saved.get("message_id") == message_id:
            return cls(**saved)
        return cls(message_id)

    def apply(self, items):
        words = self.query.casefold().split()
        result = [t for t in items if all(w in t.name.casefold() for w in words)]
        if self.category is not None:
            result = [t for t in result if (t.category or "") == self.category]
        if self.special == "favorites":
            fav = set(self.favorites)
            result = [t for t in result if t.hash in fav]
        if self.special in {"large", "old", "inactive"}:
            cutoff = time() - 30 * 86400
            result = [
                t
                for t in result
                if t.progress >= 1
                and t.state in {"stoppedUP", "pausedUP", "stalledUP", "queuedUP"}
                and not t.upspeed
            ]
            if self.special == "old":
                return sorted((t for t in result if 0 < (t.added_on or 0) < cutoff), key=lambda t: t.added_on)
            if self.special == "inactive":
                return sorted(
                    (t for t in result if 0 < (t.last_activity or 0) < cutoff), key=lambda t: t.last_activity
                )
            return sorted(result, key=lambda t: -t.size)
        if self.order == "default":
            return result
        keys = {
            "name": lambda t: t.name.casefold(),
            "speed": lambda t: -(t.dlspeed + t.upspeed),
            "progress": lambda t: -t.progress,
            "size": lambda t: -t.size,
            "added": lambda t: -(t.added_on or 0),
        }
        key = keys[self.order]
        return sorted(result, key=lambda t: (key(t), t.name.casefold(), t.hash))


def display(value, formatter):
    return formatter(value) if value is not None and value >= 0 else "—"


def dashboard(snapshot, ru):
    if snapshot is None:
        return (
            "🔴 <b>qBittorrent</b>\n\nНе удалось обновить данные. Попробуй ещё раз."
            if ru
            else "🔴 <b>qBittorrent</b>\n\nCould not refresh data. Try again."
        )
    server = snapshot.server
    rows = snapshot.torrents.values()
    counts = {s: sum(matches(t, s) for t in rows) for s in SECTIONS}
    down = display(server.get("dl_info_speed"), convert_speed)
    up = display(server.get("up_info_speed"), convert_speed)
    free = display(server.get("free_space_on_disk"), convert_size)
    lines = [
        f"🟢 <b>qBittorrent</b>  ·  {len(rows)} " + ("всего" if ru else "total"),
        f"⬇️ {down}   ⬆️ {up}",
        "",
        f"📥 {'Загружаются' if ru else 'Downloading'}   <b>{counts['downloading']}</b>",
        f"🌱 {'Раздаются' if ru else 'Seeding'}   <b>{counts['seeding']}</b>",
        f"⏸ {'Остановлены' if ru else 'Stopped'}   <b>{counts['stopped']}</b>",
    ]
    waiting = counts["waiting"]
    if waiting:
        lines.insert(4, f"🕓 {'В очереди / без движения' if ru else 'Queued / stalled'}   <b>{waiting}</b>")
    if counts["errors"]:
        lines.append(f"⚠️ {'Ошибки' if ru else 'Errors'}   <b>{counts['errors']}</b>")
    lines += ["", f"💾 {'Свободно' if ru else 'Free'}  ·  <b>{free}</b>"]
    if server.get("use_alt_speed_limits"):
        lines.append("🐢 " + ("Включены альтернативные лимиты" if ru else "Alternative limits enabled"))
    return "\n".join(lines)


def card(t, label, ru):
    pct = max(0, min(1, t.progress))
    filled = int(pct * 14)
    bar = "▰" * filled + "▱" * (14 - filled)
    lines = [
        f"<b>{escape(t.name[:600])}</b>",
        f"{status_icon(t.state)} {escape(label)}",
        "",
        f"<code>{bar}</code>  <b>{int(pct * 100)}%</b>",
        f"📦 {display(int(t.size * pct), convert_size)} / {display(t.size, convert_size)}",
        f"⬇️ {display(t.dlspeed, convert_speed)}   ⬆️ {display(t.upspeed, convert_speed)}",
    ]
    if pct < 1 and t.dlspeed > 0:
        lines.append(f"⏳ {convert_eta(t.eta)}")
    if t.num_seeds is not None and t.num_leechs is not None:
        lines += [
            "",
            f"🌱 {'Сиды' if ru else 'Seeds'} {t.num_seeds}  ·  {'Пиры' if ru else 'Peers'} {t.num_leechs}",
        ]
    if t.ratio is not None and t.ratio >= 0:
        lines.append(f"📈 {'Рейтинг' if ru else 'Ratio'}  {t.ratio:.2f}")
    if t.category:
        lines.append(f"📂 {escape(t.category[:300])}")
    return "\n".join(lines)
