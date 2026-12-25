import asyncio
from pathlib import Path
import json

import yaml
from pydantic import BaseModel, PrivateAttr, Field, model_validator
from src.server_sync import Polling, ServerSync

from src.utils import inejct_new_config_data

from .client import Client
from .user import User
from .telegram import Telegram
from .redis import Redis


class Server(Client):
    allowed_users: list[int] = Field(min_length=1)


class Rule(BaseModel):
    contains: str | None = Field(default=None, min_length=1, max_length=120, pattern=r"\S")
    pattern: str | None = Field(default=None, min_length=1, max_length=150)
    extension: str | None = Field(default=None, pattern=r"^\.?[a-zA-Z0-9]{1,16}$")
    min_mib: int | None = Field(default=None, ge=0)
    max_mib: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def check_filter(self):
        if (
            not any((self.contains, self.pattern, self.extension))
            and self.min_mib is None
            and self.max_mib is None
        ):
            raise ValueError("Provide a filter")
        if self.min_mib is not None and self.max_mib is not None and self.min_mib > self.max_mib:
            raise ValueError("Invalid size interval")
        return self

    server: str = "main"
    category: str | None = None
    stopped: bool = False
    top: bool = False
    sequential: bool = False


class Settings(BaseModel):
    servers: dict[str, Server] = Field(default_factory=dict)
    rules: list[Rule] = Field(default_factory=list)
    _server_id: str = PrivateAttr(default="main")
    _generation: int = PrivateAttr(default=0)
    _changed: asyncio.Event = PrivateAttr(default_factory=asyncio.Event)
    polling: Polling = Field(default_factory=Polling)

    @model_validator(mode="after")
    def check_servers(self):
        import re

        ids = [user.user_id for user in self.users]
        if len(set(ids)) != len(ids):
            raise ValueError("Duplicate user ID")
        for key in self.servers:
            if key == "main" or not re.fullmatch(r"[a-zA-Z0-9_-]{1,24}", key):
                raise ValueError("Invalid or reserved server ID")
        for rule in self.rules:
            if rule.server != "main" and rule.server not in self.servers:
                raise ValueError("Rule references unknown server")
        return self

    _intake: object | None = PrivateAttr(default=None)
    _timer_wake: asyncio.Event = PrivateAttr(default_factory=asyncio.Event)
    _speed_lock: asyncio.Lock = PrivateAttr(default_factory=asyncio.Lock)
    _files_lock: asyncio.Lock = PrivateAttr(default_factory=asyncio.Lock)
    _sync: ServerSync | None = PrivateAttr(default=None)
    rss_hosts: list[str] = Field(default_factory=list)
    free_gib: int = Field(default=100, ge=0)
    stalled_minutes: int = Field(default=30, ge=1)
    digest_hour: int = Field(default=21, ge=0, le=23)
    utc_offset: int = Field(default=3, ge=-12, le=14)
    client: Client
    telegram: Telegram
    users: list[User]
    redis: Redis

    def export_settings(self):
        settings_file_path = Path(__file__).parent.parent.parent / "data/config.yml"

        with open(settings_file_path, "w", encoding="UTF-8") as settings_file:
            yaml.dump(self.model_dump(mode="json"), settings_file, indent=2)

    def update_from(self, new: "Settings") -> None:
        self._generation += 1
        self._changed.set()
        if self.client != new.client:
            self._sync = None
            self._intake = None
        for field in Settings.model_fields:
            setattr(self, field, getattr(new, field))

    @classmethod
    def load_settings(cls):
        base_path = Path(__file__).parent.parent.parent / "data"
        yml_path = base_path / "config.yml"
        json_path = base_path / "config.json"

        # If YAML config does not exist
        if not yml_path.exists():
            # If old JSON config exists, convert it
            if json_path.exists():
                with open(json_path, "r", encoding="UTF-8") as json_file:
                    json_data = json.load(json_file)

                inejct_new_config_data(json_data)

                settings = cls(**json_data)

                with open(yml_path, "w", encoding="UTF-8") as yml_file:
                    yaml.dump(settings.model_dump(mode="json"), yml_file, indent=2)

                # Preserve the original config.json for rollback.
                return settings

            # Otherwise create default config
            settings = cls.get_default_settings()

            with open(yml_path, "w", encoding="UTF-8") as yml_file:
                yaml.dump(settings.model_dump(mode="json"), yml_file, indent=2)

            return settings

        # Load existing YAML config
        with open(yml_path, "r", encoding="UTF-8") as yml_file:
            return cls(**yaml.safe_load(yml_file))

    @classmethod
    def get_default_settings(cls):
        data = {
            "client": {
                "type": "qbittorrent",
                "host": "http://localhost:8080",
                "user": "admin",
                "password": "adminadmin",
            },
            "telegram": {"bot_token": "PUT_YOUR_TELEGRAM_BOT_TOKEN_HERE", "proxy": None},
            "users": [{"user_id": 123456789, "role": "administrator", "notify": True}],
            "redis": {"url": None},
        }

        return cls(**data)
