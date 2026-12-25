from secrets import token_hex

from aiogram import F, Router
from aiogram.types import InlineKeyboardMarkup

from src.bot.filters.callbacks import Menu
from src.bot.handlers.callbacks.delete.delete_single_callbacks import confirm_selection
from src.bot.handlers.common import tr, button, _edit_or_send, list_active_torrents
from src.bot.handlers.intake import session
from src.bot.preferences import prefs, save
from src.bot.presentation import View
from src.client_manager.live import snapshot
from src.settings.enums import UserRolesEnum as Role
from src.utils import paginate


def get_router():
    router = Router()

    @router.callback_query(F.data.startswith("library:") | F.data.startswith("mark:"))
    async def library(callback_query, user, state, settings, redis, bot):
        q = callback_query
        uid, mid = user.user_id, q.message.message_id
        head, op, *args = q.data.split(":")
        data = await state.get_data()
        view = View.restore(data, mid)
        admin = user.role == Role.Administrator
        manage = user.role in {Role.Administrator, Role.Manager}
        expired = tr("Открой список заново", "Reopen the list")
        if op in {"cleanup", "large", "inactive", "old", "delete"} and not admin:
            return await q.answer()
        if op == "cleanup":
            await state.clear()
            rows = [
                [button(tr(ru, en), "library:" + key)]
                for key, ru, en in [
                    ("large", "Крупные · по размеру", "Largest"),
                    ("old", "Старше 30 дней", "Older than 30 days"),
                    ("inactive", "Нет обмена 30 дней", "Inactive for 30 days"),
                ]
            ]
            rows.append([button(tr("🏠 Меню", "🏠 Menu"), Menu())])
            text = tr(
                "🧹 Только завершённые без активной отдачи. Отметь вручную. Размер раздач может отличаться от места, которое освободится.",
                "🧹 Completed without active uploads. Select manually. Sizes may differ from space reclaimed.",
            )
            await _edit_or_send(bot, uid, mid, text, InlineKeyboardMarkup(inline_keyboard=rows))
            return await q.answer()
        if op in {"large", "old", "inactive", "favorites"}:
            view = View(mid, special=op, selecting=op != "favorites")
        elif data.get("browse", {}).get("message_id") != mid:
            return await q.answer(expired)
        elif head == "mark":
            if not manage or op != view.token or not view.selecting or not args:
                return await q.answer(expired)
            key = args[0]
            if key in view.selected:
                view.selected.remove(key)
            elif len(view.selected) < 100 and key in (await snapshot(settings)).torrents:
                view.selected.append(key)
            else:
                return await q.answer(tr("Раздача недоступна или выбрано 100", "Unavailable or 100 selected"))
        elif op in {"pause", "resume", "delete"}:
            if not manage or not view.selected or not view.selecting:
                return await q.answer(expired)
            snap = await snapshot(settings, max_age=0)
            valid = {t.hash: t for t in view.apply(snap.select(view.status))}
            if not set(view.selected) <= valid.keys():
                return await q.answer(
                    tr("Список изменился. Повтори выбор.", "List changed. Select again."), show_alert=True
                )
            if op == "delete":
                return await confirm_selection(
                    q,
                    state,
                    settings,
                    [valid[h] for h in view.selected],
                    cleanup=view.special in {"large", "old", "inactive"},
                )
            await session(settings).call(
                "torrents_stop" if op == "pause" else "torrents_start", torrent_hashes=view.selected
            )
            view.selected = []
            view.selecting = False
            await snapshot(settings, max_age=0)
        elif op == "select" and manage:
            view.selecting = not view.selecting
            view.selected = []
        elif op == "mode":
            options = await prefs(redis, settings, uid)
            options["display"] = {"normal": "compact", "compact": "detail", "detail": "normal"}[view.mode]
            await save(redis, settings, uid, options)
        elif op == "categories":
            cats = sorted({t.category or "" for t in (await snapshot(settings)).torrents.values()})
            names = [None] + cats
            token = token_hex(5)
            await state.update_data(cat_picker=[token, names])
            group, page, total = paginate(names, int(args[0]), 8)
            rows = [
                [
                    button(
                        tr("Все категории", "All categories")
                        if name is None
                        else name or tr("Без категории", "Uncategorized"),
                        f"library:cat:{token}:{i}",
                    )
                ]
                for i, name in enumerate(group, (page - 1) * 8)
            ]
            if total > 1:
                rows.append(
                    [
                        button("‹", f"library:categories:{max(1, page - 1)}"),
                        button(f"{page}/{total}", f"library:categories:{page}"),
                        button("›", f"library:categories:{min(total, page + 1)}"),
                    ]
                )
            rows.append([button(tr("‹ Назад", "‹ Back"), "browse:back")])
            await _edit_or_send(
                bot,
                uid,
                mid,
                tr("Фильтр по категории", "Filter by category"),
                InlineKeyboardMarkup(inline_keyboard=rows),
            )
            return await q.answer()
        elif op == "cat":
            token, names = data.get("cat_picker", [None, []])
            if len(args) != 2 or token != args[0] or not args[1].isdecimal() or int(args[1]) >= len(names):
                return await q.answer(expired)
            view.category = names[int(args[1])]
            view.page = 1
            view.selected = []
        else:
            return await q.answer()
        await list_active_torrents(
            bot,
            uid,
            mid,
            settings,
            status_filter=view.status,
            page=view.page,
            view=view,
            state=state,
            redis=redis,
        )
        await q.answer()

    return router
