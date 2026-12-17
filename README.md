# QBittorrentBot 4.4.0rc1

Telegram-бот для управления qBittorrent в личном чате. Это кандидат в релиз русскоязычного форка [ch3p4ll3/QBittorrentBot](https://github.com/ch3p4ll3/QBittorrentBot). Доступны поиск, сортировка, предпросмотр Magnet и .torrent, выбор файлов, очередь, мониторинг и несколько серверов.

**Статус** — до запуска на основном сервере проверь сборку и сценарии на отдельном экземпляре. Этот репозиторий не обновляет образ исходного проекта.

## Запуск через Docker Compose

Нужны Docker с Compose v2, токен от [BotFather](https://t.me/BotFather), числовой Telegram ID и доступный из контейнера qBittorrent с Web UI. Для предпросмотра используй qBittorrent 5.2+ с Web API 2.11.9 или новее. Целевая версия клиента — 5.3.0.

1. Получи код этой ветки.

```sh
git clone --branch v4-release --single-branch https://github.com/shiryaevnickolayv-cpu/QBittorrentBot.git
cd QBittorrentBot
```

2. Создай каталог `data` и скопируй туда [config.example.yml](config.example.yml) под именем `config.yml`. При обновлении сохрани копию имеющегося конфига и данных Redis. Не затирай их примером.
3. В локальной копии укажи токен, собственный ID, адрес, логин и пароль Web UI. Роль `administrator` позволяет удалять данные. Не оставляй демонстрационный ID. Внутри контейнера `localhost` указывает на сам контейнер. Используй доступный сетевой адрес qBittorrent. Не открывай Web UI в интернет ради бота.
4. На Linux дай UID 10001 доступ на чтение к файлу настроек. Секреты не включаются в образ. Контейнер монтирует конфигурацию только для чтения. После замены файла пересоздай контейнер бота.
5. Для первой проверки используй отдельные токен и клиент. Не запускай параллельно два polling-процесса с одинаковым токеном.

```sh
docker compose config --quiet
docker compose build bot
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

Отправь одну Magnet-ссылку или файл .torrent. Выбор файлов и категории доступен до подтверждения. Для получения метаданных Magnet сервер может связаться с пирами. При первом запуске с чистым Redis включённые уведомления о завершении могут прийти и для старых раздач. В примере они отключены. Для включения задай `notify: true`.

| Роль | Возможности |
| --- | --- |
| reader | Списки, поиск, карточки, статистика, экспорт .torrent |
| manager | Дополнительно добавление, запуск, остановка, очередь, переименование и выбор категории |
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

Workflow Verify release проверяет тесты, сборку и импорт приложения без сети. При ручном запуске он сохраняет архив образа Linux amd64 на семь дней. Публикация в Docker Hub отключена.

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
