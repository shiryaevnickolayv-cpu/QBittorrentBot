import asyncio
import logging
from typing import Any, Optional

from .emulator import RedisEmulator

try:
    import redis.asyncio as redis
except ImportError:
    redis = None


class RedisWrapper:
    def __init__(self, url: Optional[str] = None):
        self._url = url
        self._client = None
        self._emulator = RedisEmulator()
        self._remote = None

    async def connect(self):
        if not self._url or not redis:
            logging.warning("Redis disabled. using in-memory storage")
            logging.warning(
                "Redis emulator is intended for development use only, configure redis to avoid data loss"
            )
            self._client = self._emulator
            return

        try:
            client = self._remote = redis.from_url(
                str(self._url), decode_responses=True, socket_connect_timeout=3, socket_timeout=5
            )
            await client.ping()
            self._client = client
            logging.info("Connected to Redis")
        except Exception as e:
            logging.warning("Redis unavailable (%s), using in-memory storage", type(e).__name__)
            self._client = self._emulator

    @property
    def persistent(self):
        return self._remote is not None and self._client is self._remote

    async def probe(self, dp, fleet):
        if self._remote is None:
            return False
        try:
            await self._remote.ping()
            target = self._remote
        except Exception:
            target = self._emulator
        if self._client is target:
            return False
        self._client = target
        # Never replay an interrupted command or merge a volatile dialog into Redis.
        dp.fsm.storage = self.dialog_storage()
        for uid in list(fleet.live):
            fleet.stop_live(uid)
        fleet.sessions.clear()
        for profile in fleet.profiles.values():
            profile._timer_wake.set()
        logging.warning("Storage changed. Redis active: %s", self.persistent)
        return True

    async def supervise(self, dp, fleet, bot):
        from src.settings.enums import UserRolesEnum

        if self._remote is None:
            return
        announce = not self.persistent
        while True:
            if announce:
                for u in fleet.root.users:
                    if u.notify and u.role == UserRolesEnum.Administrator:
                        if self.persistent:
                            msg = (
                                "🟢 Redis восстановлен. Открой /menu."
                                if u.locale == "ru"
                                else "Redis restored. Open /menu."
                            )
                        else:
                            msg = (
                                "⚠️ Redis недоступен. Временные настройки не сохранятся. Открой /menu."
                                if u.locale == "ru"
                                else "Redis offline. Temporary changes will not persist. Open /menu."
                            )
                        try:
                            await bot.send_message(u.user_id, msg)
                        except Exception as exc:
                            logging.warning("Storage alert failed: %s", type(exc).__name__)
            await asyncio.sleep(30)
            announce = await self.probe(dp, fleet)

    def dialog_storage(self):
        from aiogram.fsm.storage.memory import MemoryStorage
        from aiogram.fsm.storage.redis import RedisStorage

        if self._client is self._emulator:
            return MemoryStorage()
        return RedisStorage(redis=self._client, state_ttl=1800, data_ttl=1800)

    # Unified API
    async def get(self, key: str) -> Optional[Any]:
        return await self._client.get(key)

    async def set(self, key: str, value: Any, ex: int | None = None):
        await self._client.set(key, value, ex=ex)

    async def delete(self, key: str):
        await self._client.delete(key)

    async def exists(self, key: str) -> bool:
        return await self._client.exists(key)
