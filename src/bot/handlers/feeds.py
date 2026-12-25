"""Subscriptions to existing qBittorrent feeds. Never add anything without review."""

import asyncio
from hashlib import sha256
from html import escape
import json
import logging
from secrets import token_hex
from urllib.parse import urlsplit

from aiogram import F, Router
from aiogram.types import InlineKeyboardMarkup

from src.bot.filters.callbacks import Menu
from src.bot.handlers.common import _edit_or_send, button, tr
from src.bot.handlers.intake import prepare, session
from src.bot.preferences import prefs, save, toggle
from src.fleet import marker, prefix, server_id
from src.intake import valid_magnet
from src.settings.enums import UserRolesEnum
from src.utils import paginate


def identifier(value):
    return sha256(value.encode()).hexdigest()[:20]


def feeds(tree, path=""):
    for name, value in tree.items():
        if not isinstance(value, dict):
            continue
        if isinstance(value.get("url"), str):
            yield identifier(value.get("uid") or value["url"]), path + name, value.get("articles", [])
        else:
            yield from feeds(value, path + name + " / ")


def articles(rows):
    return {
        identifier(str(a.get("id") or a.get("torrentURL") or a.get("link") or a.get("title"))): a
        for a in rows
        if isinstance(a, dict) and a.get("title")
    }


def source(article, settings):
    value = article.get("torrentURL") or article.get("link") or ""
    if not isinstance(value, str):
        return None
    if valid_magnet(value):
        return value
    try:
        url = urlsplit(value)
        if (
            url.scheme == "https"
            and url.hostname in settings.rss_hosts
            and not url.username
            and not url.password
            and url.port in (None, 443)
            and not any(ch.isspace() for ch in value)
        ):
            return value
    except ValueError:
        pass
    return None


async def read_feeds(settings):
    tree = await session(settings).call("rss_items", include_feed_data=True)
    return {key: (name, articles(rows)) for key, name, rows in feeds(tree)}


async def collect_rss(settings, bot, redis):
    cached = None
    for u in settings.users:
        if not u.notify:
            continue
        subs = (await prefs(redis, settings, u.user_id)).get("rss", [])
        if not subs:
            continue
        if cached is None:
            cached = await read_feeds(settings)
        for key in subs:
            if key not in cached:
                continue
            name, items = cached[key]
            seen_key = marker(settings, f"rss:{u.user_id}:{key}")
            seen = await redis.get(seen_key)
            known = set(json.loads(seen)) if seen else set(items)
            fresh = [i for i in items if i not in known]
            for i in fresh[:5]:
                article = items[i]
                ru = u.locale == "ru"
                markup = None
                if u.role != UserRolesEnum.Reader and source(article, settings):
                    token = token_hex(8)
                    await redis.set(
                        "article:" + token, json.dumps([u.user_id, server_id(settings), key, i]), ex=86400
                    )
                    markup = InlineKeyboardMarkup(
                        inline_keyboard=[[button("Предпросмотр" if ru else "Preview", "article:" + token)]]
                    )
                try:
                    await bot.send_message(
                        u.user_id,
                        prefix(settings) + "📰 " + escape(name[:100]) + "\n" + escape(article["title"][:400]),
                        reply_markup=markup,
                    )
                except Exception as exc:
                    logging.warning("RSS delivery failed: %s", type(exc).__name__)
                    break
                known.add(i)
            if seen is None or fresh:
                await redis.set(seen_key, json.dumps(sorted(known.intersection(items))))


async def watch_rss(settings, bot, redis):
    while True:
        try:
            await collect_rss(settings, bot, redis)
        except Exception as exc:
            logging.warning("RSS poll failed: %s", type(exc).__name__)
        await asyncio.sleep(900)


def get_router():
    router = Router()

    @router.callback_query(F.data.startswith("rss:"))
    async def menu(callback_query, settings, user, redis):
        q = callback_query
        _, op, page = q.data.split(":")
        data = await prefs(redis, settings, user.user_id)
        current = await read_feeds(settings)
        if op in current and user.notify:
            if toggle(data, "rss", op):
                await redis.set(marker(settings, f"rss:{user.user_id}:{op}"), json.dumps(list(current[op][1])))
            await save(redis, settings, user.user_id, data)
        items, page, total = paginate(list(current.items()), int(page), 7)
        text = tr(
            "📰 RSS · уведомления о новых публикациях каждые 15 минут",
            "📰 RSS · new releases checked every 15 minutes",
        )
        if not current:
            text += "\n" + tr(
                "Добавь ленты в RSS qBittorrent и включи их обновление.",
                "Add feeds to qBittorrent and enable RSS refresh.",
            )
        if not user.notify:
            text += "\n" + tr("Уведомления отключены в config.yml", "Notifications disabled in config.yml")
        rows = (
            [
                [button(("✅ " if k in data.get("rss", []) else "⬜ ") + name[:60], f"rss:{k}:{page}")]
                for k, (name, _) in items
            ]
            if user.notify
            else []
        )
        if total > 1 and user.notify:
            rows.append(
                [
                    button("‹", f"rss:menu:{max(1, page - 1)}"),
                    button(f"{page}/{total}", f"rss:menu:{page}"),
                    button("›", f"rss:menu:{min(total, page + 1)}"),
                ]
            )
        rows.append([button(tr("🏠 Меню", "🏠 Menu"), Menu())])
        await _edit_or_send(
            q.bot, user.user_id, q.message.message_id, text, InlineKeyboardMarkup(inline_keyboard=rows)
        )
        await q.answer()

    @router.callback_query(F.data.startswith("article:"))
    async def article(callback_query, state, user, redis, settings):
        q = callback_query
        raw = await redis.get(q.data)
        if raw and user.role in {UserRolesEnum.Administrator, UserRolesEnum.Manager}:
            uid, sid, key, ref = json.loads(raw)
            if (
                uid == user.user_id
                and sid == server_id(settings)
                and key in (await prefs(redis, settings, uid)).get("rss", [])
            ):
                data = await read_feeds(settings)
                url = source(data.get(key, ("", {}))[1].get(ref, {}), settings)
                if url:
                    if await state.get_state():
                        return await q.answer(
                            tr("Заверши текущий диалог", "Finish the current dialog"), show_alert=True
                        )
                    await q.answer()
                    return await prepare(q.message, state, settings, None, rss_source=url)
        await q.answer(
            tr("Запись недоступна на этом сервере", "Article unavailable on this server"), show_alert=True
        )

    return router
