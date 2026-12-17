"""Validate deployment settings without writing files or opening connections."""
from pathlib import Path
import sys

import yaml
from pydantic import ValidationError

from src.settings import Settings


def validate(path: Path) -> Settings:
    settings = Settings.model_validate(yaml.safe_load(path.read_text(encoding="utf-8-sig")))
    token = settings.telegram.bot_token
    bot_id, sep, secret = token.partition(":")
    if not sep or not bot_id.isdecimal() or not secret or any(c.isspace() for c in token):
        raise ValueError("Укажи токен BotFather в telegram.bot_token.")
    ids = [u.user_id for u in settings.users]
    if not ids or len(ids) != len(set(ids)) or any(uid <= 0 or uid == 123456789 for uid in ids):
        raise ValueError("Проверь Telegram ID пользователей и удали демонстрационный ID.")
    for client in (settings.client, *settings.servers.values()):
        if client.host.host == "qbittorrent.example" or "replace-me" in (client.user, client.password):
            raise ValueError("Замени демонстрационные параметры Web UI.")
    for extra in settings.servers.values():
        if not set(extra.allowed_users).issubset(ids):
            raise ValueError("В allowed_users обнаружен ID, отсутствующий в users.")
    return settings


def load_runtime() -> Settings:
    try:
        return validate(Path(__file__).resolve().parents[1] / "data/config.yml")
    except OSError:
        raise ValueError("Не удалось прочитать data/config.yml. Проверь путь и права.") from None
    except (yaml.YAMLError, UnicodeError):
        raise ValueError("Проверь синтаксис YAML и кодировку UTF-8.") from None
    except ValidationError as exc:
        fields = ["/".join(map(str, err["loc"])) or "config" for err in exc.errors()]
        raise ValueError("Проверь настройки: " + ", ".join(fields)) from None


def main():
    try:
        settings = load_runtime()
    except ValueError as exc:
        sys.exit(str(exc))
    print(f"Конфигурация проверена. Серверов — {1+len(settings.servers)}, пользователей — {len(settings.users)}.")


if __name__ == "__main__":
    main()
