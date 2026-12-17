from io import BytesIO
from typing import Union, List
import logging
import re

import qbittorrentapi

from src.settings import Settings
from ..client_manager import ClientManager
from .async_qbittorrent_client import AsyncQbittorrentClient

from ..mappers.mapper_repo import MapperRepo
from ..entities.torrent import Torrent

logger = logging.getLogger(__name__)


def _added_ok(result) -> bool:
    # qBittorrent < 5.1 answers "Ok."/"Fails."; >= 5.1 answers JSON
    # (TorrentsAddedMetadata) with success/pending/failure counts.
    if isinstance(result, str):
        return result == "Ok."
    try:
        return (result.get("success_count", 0) + result.get("pending_count", 0)) > 0
    except AttributeError:
        return False


class QbittorrentManager(ClientManager):
    def __init__(self, settings: Settings):
        self.settings = settings
        super().__init__(settings)

    def _client(self) -> AsyncQbittorrentClient:
        return AsyncQbittorrentClient(**self.settings.client.connection_string)

    async def add_magnet(self, magnet_link: Union[str, List[str]], category: str = None) -> bool:
        if category == "None":
            category = None

        async with self._client() as qbt:
            logger.debug(f"Adding magnet with category {category}")
            result = await qbt.call(qbt.client.torrents_add, urls=magnet_link, category=category)

        return _added_ok(result)

    async def add_torrent(self, file_name: str, category: str = None) -> bool:
        if category == "None":
            category = None

        try:
            async with self._client() as qbt:
                logger.debug(f"Adding torrent with category {category}")
                result = await qbt.call(qbt.client.torrents_add, torrent_files=file_name, category=category)
            return _added_ok(result)

        except qbittorrentapi.exceptions.UnsupportedMediaType415Error:
            return False

    async def resume_all(self) -> None:
        logger.debug("Resuming all torrents")
        async with self._client() as qbt:
            await qbt.call(qbt.client.torrents_start, torrent_hashes="all")

    async def pause_all(self) -> None:
        logger.debug("Pausing all torrents")
        async with self._client() as qbt:
            await qbt.call(qbt.client.torrents_stop, torrent_hashes="all")

    async def resume(self, torrent_hash: str) -> None:
        logger.debug(f"Resuming torrent with has {torrent_hash}")
        async with self._client() as qbt:
            await qbt.call(qbt.client.torrents_start, torrent_hashes=torrent_hash)

    async def pause(self, torrent_hash: str) -> None:
        logger.debug(f"Pausing torrent with hash {torrent_hash}")
        async with self._client() as qbt:
            await qbt.call(qbt.client.torrents_stop, torrent_hashes=torrent_hash)

    async def delete_one_no_data(self, torrent_hash: str) -> None:
        logger.debug(f"Deleting torrent with hash {torrent_hash} without removing files")
        await self.delete_batch([torrent_hash], delete_files=False)

    async def delete_one_data(self, torrent_hash: str) -> None:
        logger.debug(f"Deleting torrent with hash {torrent_hash} + removing files")
        await self.delete_batch([torrent_hash], delete_files=True)

    async def delete_batch(self, hashes: list[str], *, delete_files: bool) -> None:
        if not hashes:
            return
        if any(not re.fullmatch(r"[a-fA-F0-9]{40}(?:[a-fA-F0-9]{24})?", h) for h in hashes):
            raise ValueError("Invalid torrent hash")
        async with self._client() as qbt:
            await qbt.call(qbt.client.torrents_delete, delete_files=delete_files, torrent_hashes=hashes)

    async def delete_all_no_data(self) -> None:
        await self.delete_batch([t.hash for t in await self.get_torrents()], delete_files=False)

    async def delete_all_data(self) -> None:
        await self.delete_batch([t.hash for t in await self.get_torrents()], delete_files=True)

    async def get_categories(self):
        async with self._client() as qbt:
            return await qbt.call(qbt.client.torrents_categories)

    async def set_torrents_category(self, category: str, torrent_hashes: str | List[str]):
        async with self._client() as qbt:
            await qbt.call(qbt.client.torrents_set_category, category=category, torrent_hashes=torrent_hashes)

    async def get_torrent(self, torrent_hash: str, status_filter: str = None) -> Union[Torrent, None]:
        logger.debug(f"Getting torrent with hash {torrent_hash}")
        async with self._client() as qbt:
            mapper = MapperRepo.get_mapper(self.settings.client.type)

            torrent = next(
                iter(
                    await qbt.call(qbt.client.torrents_info, status_filter=status_filter, torrent_hashes=torrent_hash)
                ), None
            )
            if torrent is None:
                raise qbittorrentapi.exceptions.NotFound404Error("Torrent not found")
            return mapper.map(torrent)

    async def rename_torrent(self, torrent_hash: str, new_name: str) -> None:
        async with self._client() as qbt:
            await qbt.call(qbt.client.torrents_rename, torrent_hash=torrent_hash, new_torrent_name=new_name)

    async def get_torrent_files(self, torrent_hash: str):
        async with self._client() as qbt:
            return await qbt.call(qbt.client.torrents_files, torrent_hash=torrent_hash)

    async def rename_torrent_folder(self, torrent_hash: str, old_path: str, new_path: str) -> None:
        async with self._client() as qbt:
            await qbt.call(
                qbt.client.torrents_rename_folder,
                torrent_hash=torrent_hash,
                old_path=old_path,
                new_path=new_path,
            )

    async def rename_torrent_file(self, torrent_hash: str, old_path: str, new_path: str) -> None:
        async with self._client() as qbt:
            await qbt.call(
                qbt.client.torrents_rename_file,
                torrent_hash=torrent_hash,
                old_path=old_path,
                new_path=new_path,
            )

    async def get_torrents(self, torrent_hash: str = None, status_filter: str = None) -> List[Torrent]:
        async with self._client() as qbt:
            mapper = MapperRepo.get_mapper(self.settings.client.type)
            torrents = await qbt.call(
                qbt.client.torrents_info, status_filter=status_filter, torrent_hashes=torrent_hash
            )
            return mapper.map(torrents)

    async def edit_category(self, name: str, save_path: str) -> None:
        logger.debug(f"Editing category {name}, new save path: {save_path}")
        async with self._client() as qbt:
            await qbt.call(qbt.client.torrents_edit_category, name=name, save_path=save_path)

    async def create_category(self, name: str, save_path: str) -> None:
        logger.debug(f"Creating new category {name} with save path: {save_path}")
        async with self._client() as qbt:
            await qbt.call(qbt.client.torrents_create_category, name=name, save_path=save_path)

    async def remove_category(self, name: str) -> None:
        logger.debug(f"Removing category {name}")
        async with self._client() as qbt:
            await qbt.call(qbt.client.torrents_remove_categories, categories=name)

    async def check_connection(self) -> str:
        logger.debug("Checking Qbt Connection")
        async with self._client() as qbt:
            return await qbt.call(lambda: qbt.client.app.version)

    async def export_torrent(self, torrent_hash: str) -> BytesIO:
        logger.debug(f"Exporting torrent with hash {torrent_hash}")
        async with self._client() as qbt:
            torrent_bytes = await qbt.call(qbt.client.torrents_export, torrent_hash=torrent_hash)
            torrent_name = await qbt.call(qbt.client.torrents_info, torrent_hashes=torrent_hash)
            if not torrent_name:
                raise qbittorrentapi.exceptions.NotFound404Error("Torrent not found")
            torrent_name = torrent_name[0].name

            file_to_return = BytesIO(torrent_bytes)
            file_to_return.name = f"{torrent_name}.torrent"
            return file_to_return

    async def get_preferences(self):
        async with self._client() as qbt:
            return await qbt.call(qbt.client.app_preferences)

    async def set_preferences(self, preferences: dict) -> None:
        async with self._client() as qbt:
            await qbt.call(qbt.client.app_set_preferences, prefs=preferences)

    async def get_speed_limit_mode(self) -> bool:
        async with self._client() as qbt:
            return str(await qbt.call(lambda: qbt.client.transfer.speedLimitsMode)) == "1"

    async def toggle_speed_limit(self) -> bool:
        async with self._client() as qbt:
            await qbt.call(qbt.client.transfer.setSpeedLimitsMode)
            return str(await qbt.call(lambda: qbt.client.transfer.speedLimitsMode)) == "1"
