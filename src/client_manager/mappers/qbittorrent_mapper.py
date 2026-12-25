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
            item.hash,
            item.name,
            item.progress,
            item.dlspeed,
            item.upspeed,
            item.state,
            item.size,
            item.eta,
            item.category,
            num_seeds=getattr(item, "num_seeds", None),
            num_leechs=getattr(item, "num_leechs", None),
            ratio=getattr(item, "ratio", None),
            added_on=getattr(item, "added_on", None),
            completion_on=getattr(item, "completion_on", None),
            last_activity=getattr(item, "last_activity", None),
            amount_left=getattr(item, "amount_left", None),
            save_path=getattr(item, "save_path", None),
            download_path=getattr(item, "download_path", None),
        )
