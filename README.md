# QBittorrentBot 4.5.0rc1

Telegram-бот для управления qBittorrent в личном чате. Русскоязычный форк [ch3p4ll3/QBittorrentBot](https://github.com/ch3p4ll3/QBittorrentBot). Доступны поиск, сортировка, предпросмотр Magnet и .torrent, выбор файлов, очередь, мониторинг и несколько серверов.

В ветке `master` тестируется 4.5.0rc1. [Что изменилось и как проверить на OMV](docs/controls-ru.md). Для этой версии используй сборку из исходников. Команда с тегом `latest` ниже устанавливает опубликованную стабильную версию.

При обновлении сохрани копию конфигурации и данных Redis.

## Скриншоты

<table>
  <tr>
    <td align="center" width="33%"><img src="docs/images/v4/menu.jpg" width="240" alt="Главное меню"><br><sub>Главное меню</sub></td>
    <td align="center" width="33%"><img src="docs/images/v4/sections.jpg" width="240" alt="Разделы списка"><br><sub>Разделы списка</sub></td>
    <td align="center" width="33%"><img src="docs/images/v4/list.jpg" width="240" alt="Список торрентов"><br><sub>Список торрентов</sub></td>
  </tr>
  <tr>
    <td align="center"><img src="docs/images/v4/torrent-card.jpg" width="240" alt="Карточка торрента"><br><sub>Карточка торрента</sub></td>
    <td align="center"><img src="docs/images/v4/magnet-preview.jpg" width="240" alt="Предпросмотр Magnet"><br><sub>Предпросмотр Magnet до закачки</sub></td>
    <td align="center"><img src="docs/images/v4/traffic.jpg" width="240" alt="Трафик и оповещения"><br><sub>Трафик и оповещения</sub></td>
  </tr>
  <tr>
    <td align="center"><img src="docs/images/v4/server.jpg" width="240" alt="Команда /server"><br><sub><code>/server</code></sub></td>
    <td align="center"><img src="docs/images/v4/settings.jpg" width="240" alt="Настройки клиента"><br><sub>Настройки клиента</sub></td>
    <td></td>
  </tr>
</table>

## Запуск через Docker Compose

Нужны Docker с Compose v2, токен от [BotFather](https://t.me/BotFather), числовой Telegram ID и доступный из контейнера qBittorrent с Web UI. Для предпросмотра используй qBittorrent 5.2+ с Web API 2.11.9 или новее. Целевая версия клиента — 5.3.0.

1. Скачай образ и сохрани пример ниже как `compose.yaml`.

```sh
docker pull ghcr.io/shiryaevnickolayv-cpu/qbittorrent-bot:latest
```

```yaml
services:
  bot:
    image: ghcr.io/shiryaevnickolayv-cpu/qbittorrent-bot:latest
    restart: unless-stopped
    depends_on:
      redis:
        condition: service_healthy
    volumes:
      - type: bind
        source: ./data/config.yml
        target: /app/data/config.yml
        read_only: true
        bind:
          create_host_path: false
    cap_drop: [ALL]
    security_opt:
      - no-new-privileges:true
    stop_grace_period: 30s

  redis:
    image: redis:7-alpine
    restart: unless-stopped
    command: ["redis-server", "--appendonly", "yes"]
    volumes:
      - cache:/data
    healthcheck:
      test: ["CMD", "redis-cli", "ping"]
      interval: 5s
      timeout: 3s
      retries: 10

volumes:
  cache:
```

2. Создай каталог `data` и скопируй туда [config.example.yml](config.example.yml) под именем `config.yml`.
3. В локальной копии укажи токен, собственный ID, адрес, логин и пароль Web UI. Роль `administrator` позволяет удалять данные. Не оставляй демонстрационный ID. Внутри контейнера `localhost` указывает на сам контейнер. Используй доступный сетевой адрес qBittorrent. Не открывай Web UI в интернет ради бота.
4. На Linux дай UID 10001 доступ на чтение к файлу настроек. Секреты не включаются в образ. Контейнер монтирует конфигурацию только для чтения. После замены файла пересоздай контейнер бота.
5. Для первой проверки используй отдельные токен и клиент. Не запускай параллельно два polling-процесса с одинаковым токеном.

```sh
docker compose config --quiet
docker compose run --rm --no-deps bot python -m src.preflight
docker compose up -d
docker compose logs --tail=80 bot
```

Команда preflight проверяет локальную конфигурацию без запросов к Telegram и qBittorrent. Redis из Compose хранит данные в именованном томе. Его порт на хосте не публикуется. При недоступности Redis бот переходит на временную память. Для остановки без удаления тома используй `docker compose down`.

## Команды

| Команда | Действие |
| --- | --- |
| /start, /menu | Главный экран и обновление меню |
| /server | Скорости, число торрентов и свободное место на сервере |
| /servers | Выбор доступного сервера |
| /traffic | История трафика и настройка оповещений |
| /stats | Ресурсы среды, в которой работает бот |
| /cancel | Сброс текущего диалога |

Отправь до десяти Magnet-ссылок или файлов .torrent. Выбор файлов и категории доступен до подтверждения. Для получения метаданных Magnet сервер может связаться с пирами. При первом запуске новой версии бот запоминает уже завершённые раздачи без рассылки. В примере они отключены. Для включения задай `notify: true`.

| Роль | Возможности |
| --- | --- |
| reader | Списки, поиск, карточки, просмотр файлов, избранное, подписки, статистика, экспорт .torrent |
| manager | Дополнительно добавление, запуск, остановка, очередь, приоритеты файлов, лимиты раздачи, переименование и выбор категории |
| administrator | Дополнительно удаление раздач и файлов, управление категориями и настройками клиента |

[Несколько серверов, правила и оповещения](docs/v4-ru.md) · [Изменения и проверка перед обновлением](CHANGELOG.md)

## Запуск без Docker

Нужны Python 3.13 и uv. Для внешнего Redis укажи свой адрес вместо имени сервиса из Compose. Для теста без Redis задай `redis: {url: null}`.

```sh
uv sync --locked --python 3.13
uv run --locked pybabel compile -d src/locales -D messages
uv run --locked python -m pytest -q
uv run --locked python -m src.preflight
uv run --locked python -m src.main
```

## Сборка

Для сборки из исходников используй `compose.yaml` из репозитория. Подготовь `data/config.yml` по инструкции выше.

```sh
git clone https://github.com/shiryaevnickolayv-cpu/QBittorrentBot.git
cd QBittorrentBot
docker compose build bot
docker compose up -d
```

Workflow Verify release проверяет тесты, сборку и импорт приложения без сети. При ручном запуске он сохраняет архив образа Linux amd64 на семь дней. Публикация в Docker Hub отключена.

## Лицензия

Проект сохраняет лицензию GPL-3.0 исходного проекта. Полный текст см. в [LICENSE](LICENSE).

В основе форка — [ch3p4ll3/QBittorrentBot](https://github.com/ch3p4ll3/QBittorrentBot), созданный ch3p4ll3 и участниками проекта. Файлы изменены и дополнены в 2026 году.

## Contributors ✨

Thanks goes to these wonderful people ([emoji key](https://allcontributors.org/docs/en/emoji-key)):

<!-- ALL-CONTRIBUTORS-LIST:START - Do not remove or modify this section -->
<!-- prettier-ignore-start -->
<!-- markdownlint-disable -->
<table>
  <tbody>
    <tr>
      <td align="center" valign="top" width="14.28%"><a href="https://github.com/bushig"><img src="https://avatars.githubusercontent.com/u/2815779?v=4?s=100" width="100px;" alt="Bogdan"/><br /><sub><b>Bogdan</b></sub></a><br /><a href="https://github.com/ch3p4ll3/QBittorrentBot/commits?author=bushig" title="Code">💻</a></td>
      <td align="center" valign="top" width="14.28%"><a href="https://github.com/joey00797"><img src="https://avatars.githubusercontent.com/u/52893618?v=4?s=100" width="100px;" alt="joey00797"/><br /><sub><b>joey00797</b></sub></a><br /><a href="#translation-joey00797" title="Translation">🌍</a></td>
      <td align="center" valign="top" width="14.28%"><a href="https://github.com/rdfortega"><img src="https://avatars.githubusercontent.com/u/19917918?v=4?s=100" width="100px;" alt="Rodolfo Ortega"/><br /><sub><b>Rodolfo Ortega</b></sub></a><br /><a href="#translation-rdfortega" title="Translation">🌍</a></td>
      <td align="center" valign="top" width="14.28%"><a href="https://github.com/fiveh"><img src="https://avatars.githubusercontent.com/u/12550241?v=4?s=100" width="100px;" alt="Andrew Miroshnichenko"/><br /><sub><b>Andrew Miroshnichenko</b></sub></a><br /><a href="https://github.com/ch3p4ll3/QBittorrentBot/commits?author=fiveh" title="Code">💻</a> <a href="https://github.com/ch3p4ll3/QBittorrentBot/issues?q=author%3Afiveh" title="Bug reports">🐛</a></td>
      <td align="center" valign="top" width="14.28%"><a href="https://github.com/SokolovYaroslav"><img src="https://avatars.githubusercontent.com/u/22151264?v=4?s=100" width="100px;" alt="Yaroslav Sokolov"/><br /><sub><b>Yaroslav Sokolov</b></sub></a><br /><a href="https://github.com/ch3p4ll3/QBittorrentBot/commits?author=SokolovYaroslav" title="Code">💻</a> <a href="https://github.com/ch3p4ll3/QBittorrentBot/issues?q=author%3ASokolovYaroslav" title="Bug reports">🐛</a></td>
    </tr>
  </tbody>
</table>

<!-- markdownlint-restore -->
<!-- prettier-ignore-end -->

<!-- ALL-CONTRIBUTORS-LIST:END -->

This project follows the [all-contributors](https://github.com/all-contributors/all-contributors) specification. Contributions of any kind welcome!
