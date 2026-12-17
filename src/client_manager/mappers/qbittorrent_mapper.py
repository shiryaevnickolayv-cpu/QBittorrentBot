from typing import List, Union

from ..entities.torrent import Torrent
from .mapper import Mapper
from qbittorrentapi.torrents import TorrentInfoList, TorrentDictionary


class QBittorrentMapper(Mapper):
    @classmethod
    def map(cls, torrents: Union[TorrentDictionary, TorrentInfoList]) -> Union[Torrent, List[Torrent]]:
        if isinstance(torrents, (TorrentInfoList, list)):
            return [cls._one(item) for item in torrents]
        return cls._one(torrents)

    @staticmethod
    def _one(item: TorrentDictionary) -> Torrent:
        # item.info performs a new Web API request. All fields are already present.
        return Torrent(
            item.hash, item.name, item.progress, item.dlspeed, item.upspeed,
            item.state, item.size, item.eta, item.category,
        )
