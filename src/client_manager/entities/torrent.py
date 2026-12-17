from dataclasses import dataclass
from typing import Union


@dataclass
class Torrent:
    hash: str
    name: str
    progress: int
    dlspeed: int
    upspeed: int
    state: str
    size: int
    eta: int
    category: Union[str, None]
    num_seeds: int | None = None
    num_leechs: int | None = None
    ratio: float | None = None
    added_on: int | None = None
