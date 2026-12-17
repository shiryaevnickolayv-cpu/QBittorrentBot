import asyncio
from contextlib import nullcontext
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage

from src import tasks
from src.bot.dialog import allowed, begin, Dialog
from src.bot.handlers import on_message
from src.bot.handlers.callbacks.delete import delete_all_callbacks as deletion
from src.bot.filters.callbacks import DeleteAllData
from src.client_manager.qbittorrent_manager.qbittorrent_manager import QbittorrentManager
from src.settings.enums import UserRolesEnum as Role


def context():
    return FSMContext(storage=MemoryStorage(), key=StorageKey(bot_id=1, chat_id=2, user_id=2))


def test_permissions():
    for step in Dialog.__all_states__:
        assert not allowed(Role.Reader, step.state)
        assert allowed(Role.Administrator, step.state)
    assert allowed(Role.Manager, Dialog.torrent.state)
    assert not allowed(Role.Manager, Dialog.setting.state)
    assert not allowed(Role.Manager, Dialog.delete_batch.state)
    assert not allowed(Role.Administrator, "unknown")


def test_dialog_replaces_payload():
    async def run():
        state = context()
        await begin(state, Dialog.setting, key="limit")
        await begin(state, Dialog.rename_path, old_path="a#b|c")
        assert await state.get_data() == {"old_path": "a#b|c"}
        assert await state.get_state() == Dialog.rename_path.state
    asyncio.run(run())


@pytest.mark.parametrize("role", [Role.Reader, Role.Manager])
def test_direct_document(monkeypatch, role):
    monkeypatch.setattr(on_message, "_", lambda text: text)
    manager = AsyncMock()
    prepare = AsyncMock()
    monkeypatch.setattr(on_message, "prepare", prepare)
    monkeypatch.setattr(on_message.ClientRepo, "get_client_manager", lambda _: lambda settings: manager)
    monkeypatch.setattr(on_message, "send_menu", AsyncMock())
    bot = AsyncMock()
    bot.get_file.return_value = NS(file_path="remote")
    user = NS(user_id=2, role=role)
    settings = NS(users=[user], client=NS(type="test"))
    message = NS(from_user=NS(id=2), chat=NS(id=2), text=None, reply=AsyncMock(),
                 document=NS(file_name="../../fake.TORRENT", file_id="x"))
    handler = on_message.get_router().message.handlers[-1].callback
    asyncio.run(handler(message, context(), bot, settings))
    if role == Role.Reader:
        bot.get_file.assert_not_awaited()
        manager.add_torrent.assert_not_awaited()
    else:
        from pathlib import Path
        target = Path(bot.download_file.await_args.args[1])
        assert target.name == "upload.torrent" and ".." not in target.parts
        prepare.assert_awaited_once()
        assert prepare.await_args.kwargs["path"] == str(target)
        manager.add_torrent.assert_not_awaited()


def test_batch_only_explicit_hashes():
    manager = QbittorrentManager(NS())
    client = MagicMock()
    client.call = AsyncMock()
    client.__aenter__.return_value = client
    manager._client = lambda: client
    asyncio.run(manager.delete_batch([], delete_files=True))
    with pytest.raises(ValueError):
        asyncio.run(manager.delete_batch(["all"], delete_files=True))
    client.call.assert_not_awaited()
    hashes = ["a" * 40, "b" * 40]
    asyncio.run(manager.delete_batch(hashes, delete_files=False))
    client.call.assert_awaited_once_with(client.client.torrents_delete, delete_files=False, torrent_hashes=hashes)


@pytest.mark.parametrize("changed", [True, False])
def test_batch_confirmation(monkeypatch, changed):
    monkeypatch.setattr(deletion, "_", lambda text: text)
    monkeypatch.setattr(deletion, "send_menu", AsyncMock())
    manager = AsyncMock()
    manager.get_torrents.return_value = [NS(hash="b" if changed else "a")]
    monkeypatch.setattr(deletion.ClientRepo, "get_client_manager", lambda _: lambda settings: manager)
    handler = deletion.get_router().callback_query.handlers[-1].callback

    async def run():
        state = context()
        await begin(state, Dialog.delete_batch, hashes=["a"], token="ok", expires=deletion.time()+60)
        query = NS(answer=AsyncMock(), from_user=NS(id=2), message=NS(message_id=3))
        for token in ("stale", "ok", "ok"):
            await handler(query, DeleteAllData(token=token), AsyncMock(), NS(client=NS(type="test")), state)
        if changed:
            manager.delete_batch.assert_not_awaited()
        else:
            manager.delete_batch.assert_awaited_once_with(["a"], delete_files=True)
    asyncio.run(run())


def test_notification_retries_only_failed_recipient(monkeypatch):
    monkeypatch.setattr(tasks, "_", lambda text: text)
    manager = AsyncMock()
    manager.get_torrents.return_value = [NS(hash="abc", category="", name="<movie>")]
    monkeypatch.setattr(tasks.ClientRepo, "get_client_manager", lambda _: lambda settings: manager)
    users = [NS(user_id=i, notification_filter=[], notify=True, locale="ru") for i in (1, 2)]
    settings = NS(client=NS(type="test"), users=users)
    redis = AsyncMock()
    keys = set()
    redis.exists.side_effect = keys.__contains__
    redis.set.side_effect = lambda key, value: keys.add(key)
    bot = AsyncMock()
    bot.send_message.side_effect = [None, RuntimeError("offline"), None]
    ctx = NS(use_locale=lambda lang: nullcontext())
    middleware = NS(i18n=NS(context=lambda: nullcontext(ctx)))
    for _ in range(3):
        asyncio.run(tasks.torrent_finished(bot, redis, settings, middleware))
    assert [call.args[0] for call in bot.send_message.await_args_list] == [1, 2, 2]
    assert "&lt;movie&gt;" in bot.send_message.await_args.args[1]
