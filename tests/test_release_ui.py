import asyncio
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage

from src.bot.handlers import common, intake
from src.bot.handlers.callbacks.category import category_callbacks
from src.settings.enums import UserRolesEnum as Role


def state():
    return FSMContext(storage=MemoryStorage(), key=StorageKey(bot_id=1, chat_id=2, user_id=2))


def test_long_category(monkeypatch):
    name = "Кино: полнометражные фильмы и сериалы" * 2
    manager = AsyncMock()
    manager.get_categories.return_value = {name: {}}
    monkeypatch.setattr(common.ClientRepo, "get_client_manager", lambda _: lambda s: manager)
    monkeypatch.setattr(common, "_", lambda text: text)
    monkeypatch.setattr(common, "tr", lambda ru, en: ru)
    monkeypatch.setattr(category_callbacks, "tr", lambda ru, en: ru)
    monkeypatch.setattr(category_callbacks, "send_menu", AsyncMock())

    async def run():
        ctx, bot, settings = state(), AsyncMock(), NS(client=NS(type="test"))
        await common.list_categories(bot, 2, 9, settings, ctx, "assign", "a" * 40)
        markup = bot.edit_message_text.await_args.kwargs["reply_markup"]
        btn = markup.inline_keyboard[1][0]
        assert len(btn.callback_data.encode()) <= 64
        q = NS(data=btn.callback_data, message=NS(message_id=9), from_user=NS(id=2), answer=AsyncMock())
        callback = category_callbacks.get_router().callback_query.handlers[-1].callback
        await callback(q, bot, settings, ctx, NS(role=Role.Manager))
        manager.set_torrents_category.assert_awaited_once_with(category=name, torrent_hashes="a"*40)
    asyncio.run(run())


def test_preview_is_bound_to_original_message(monkeypatch):
    monkeypatch.setattr(intake, "tr", lambda ru, en: ru)
    monkeypatch.setattr(intake, "send_menu", AsyncMock())

    async def run():
        ctx, api = state(), AsyncMock()
        settings = NS(_intake=api, rules=[], servers={})
        metadata = {"hash": "a"*40, "info": {"name": "x", "files": [
            {"length": 45, "path": "b"}, {"length": 50, "path": "a", "priority": 0}]}}
        api.call.side_effect = [[metadata], {}, [], {"success_count": 1}]
        msg = NS(answer=AsyncMock(return_value=NS(message_id=5)))
        await intake.prepare(msg, ctx, settings, None, path="upload.torrent")
        token = (await ctx.get_data())["token"]
        q = NS(data=f"draft:{token}:confirm", from_user=NS(id=2), answer=AsyncMock())
        handler = intake.get_router().callback_query.handlers[0].callback
        for mid in (3, 5, 5):
            q.message = NS(message_id=mid)
            await handler(q, ctx, settings, NS(role=Role.Manager), AsyncMock())
            if mid == 3:
                assert api.call.await_count == 2
        assert api.call.await_count == 4
        assert api.call.await_args.kwargs["file_priorities"] == [1, 0]
    asyncio.run(run())
