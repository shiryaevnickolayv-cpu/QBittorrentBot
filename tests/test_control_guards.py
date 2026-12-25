import asyncio
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import pytest
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.memory import MemoryStorage, StorageKey

from src.bot.handlers.callbacks.delete import delete_single_callbacks as deletion
from src.bot.handlers import intake, tools, file_ui
from src.settings.enums import UserRolesEnum as Role


def state():
    return FSMContext(storage=MemoryStorage(), key=StorageKey(bot_id=10, user_id=2, chat_id=2))


@pytest.mark.parametrize(
    "reason", ["timeout", "new_added_on", "rename", "server", "message", "token", "valid", "path"]
)
def test_single_delete_checks_identity_and_expiry(monkeypatch, reason):
    monkeypatch.setattr(deletion, "tr", lambda ru, en: ru)
    monkeypatch.setattr(deletion, "send_menu", AsyncMock())
    manager = AsyncMock()
    monkeypatch.setattr(deletion.ClientRepo, "get_client_manager", lambda _: lambda settings: manager)

    async def run():
        ctx, bot = state(), AsyncMock()
        key = "a" * 40
        item = NS(hash=key, name="test", size=5, save_path="/data", added_on=123)
        settings = NS(client=NS(type="test"))
        q = NS(bot=bot, from_user=NS(id=2), message=NS(message_id=7), answer=AsyncMock())
        await deletion.confirm_selection(q, ctx, settings, [item])
        q.data = bot.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard[1][0].callback_data
        if reason == "timeout":
            await ctx.update_data(expires=1)
        elif reason == "new_added_on":
            item.added_on += 1
        elif reason == "rename":
            item.name = "new"
        elif reason == "path":
            item.save_path = "/other"
        elif reason == "server":
            settings._server_id = "nas"
        elif reason == "message":
            q.message.message_id = 8
        elif reason == "token":
            q.data = "erase:wrong:data"
        manager.get_torrents.return_value = [item]
        handler = deletion.get_router().callback_query.handlers[-1].callback
        for _ in range(2):
            await handler(q, settings, ctx, bot)
        if reason == "valid":
            manager.delete_batch.assert_awaited_once_with([key], delete_files=True)
        else:
            manager.delete_batch.assert_not_called()

    asyncio.run(run())


def test_reader_cannot_change_files_or_torrent_limits(monkeypatch):
    for module in (file_ui, tools):
        monkeypatch.setattr(module, "tr", lambda ru, en: ru)

    async def run():
        cfg = NS(_intake=AsyncMock())
        key = "a" * 40
        ctx = state()
        await ctx.set_state(file_ui.FileEdit.active)
        await ctx.set_data(dict(message_id=8, token="legit", expires=1e11))
        user = NS(role=Role.Reader, user_id=2)
        q = NS(data="edit:legit:apply", from_user=NS(id=2), message=NS(message_id=8), answer=AsyncMock())
        await file_ui.get_router().callback_query.handlers[-1].callback(q, ctx, cfg, user)
        q.data = "tools:dl2:" + key
        await tools.get_router().callback_query.handlers[-1].callback(q, user, cfg, AsyncMock(), NS())
        cfg._intake.call.assert_not_called()

    asyncio.run(run())


def test_batch_preserves_edits_and_rejects_duplicate_clicks(monkeypatch):
    monkeypatch.setattr(intake, "tr", lambda ru, en: ru)
    monkeypatch.setattr(intake, "send_menu", AsyncMock())

    async def run():
        ctx, bot = state(), AsyncMock()
        api = AsyncMock()
        cfg = NS(_intake=api, rules=[], servers={})
        key = "b" * 40
        magnet = "magnet:?xt=urn:btih:" + key
        meta = {"hash": key, "info": {"name": "abc", "files": [{"length": 512, "path": "a"}]}}
        api.call.side_effect = [meta, meta, {}, [], {"success_count": 1}]
        msg = NS(text=magnet + "\n" + magnet, answer=AsyncMock(return_value=NS(message_id=9)))
        await intake.prepare(msg, ctx, cfg, None)
        user = NS(role=Role.Manager)
        q = NS(from_user=NS(id=2), message=NS(message_id=9), answer=AsyncMock())
        callback = intake.get_router().callback_query.handlers[0].callback
        for op in ("stopped", "batch", "choose:1", "batch", "addall"):
            token = (await ctx.get_data())["token"]
            q.data = f"draft:{token}:{op}"
            await callback(q, ctx, cfg, user, bot)
        await callback(q, ctx, cfg, user, bot)
        assert not await ctx.get_data()
        assert api.call.await_count == 5
        assert api.call.await_args.kwargs["is_stopped"] is True
        assert "дубликатов 1" in bot.send_message.await_args.args[1]

    asyncio.run(run())
