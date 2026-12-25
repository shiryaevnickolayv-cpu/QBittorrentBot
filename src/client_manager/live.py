import asyncio
import logging

import qbittorrentapi
from qbittorrentapi.exceptions import APIError

from src.server_sync import ServerSync, matches

logger = logging.getLogger(__name__)


def stream(settings):
    if settings._sync is None:
        # Keep the HTTP session and response cursor together across requests.
        client = qbittorrentapi.Client(**settings.client.connection_string, REQUESTS_ARGS={"timeout": (3.05, 12)})

        async def fetch(rid):
            return await asyncio.to_thread(client.sync_maindata, rid=rid)

        settings._sync = ServerSync(fetch, polling=settings.polling)
    return settings._sync


async def snapshot(settings, max_age=5):
    source = stream(settings)
    try:
        result = await source.read(max_age)
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise APIError("Invalid sync response") from exc
    if source is not settings._sync:
        raise APIError("Server configuration changed")
    return result


async def listing(settings, manager, status=None):
    if hasattr(settings, "_sync"):
        try:
            current = await snapshot(settings)
            return current.select(status), current.server.get("free_space_on_disk")
        except APIError as exc:
            logger.warning("Falling back to torrents/info: %s", type(exc).__name__)
    if status in {"errors", "waiting", "downloading"}:
        return [t for t in await manager.get_torrents() if matches(t, status)], None
    return await manager.get_torrents(status_filter=status), None
