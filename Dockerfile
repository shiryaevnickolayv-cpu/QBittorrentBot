# syntax=docker/dockerfile:1
FROM python:3.13-slim-bookworm AS base
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PATH="/app/.venv/bin:$PATH"

FROM base AS build
COPY --from=ghcr.io/astral-sh/uv:0.12.11 /uv /usr/local/bin/uv
ENV UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
COPY pyproject.toml uv.lock README.md ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev --no-install-project
COPY src ./src
RUN pybabel compile -d src/locales -D messages && python -c "import src.main"

FROM base AS runtime
LABEL org.opencontainers.image.title="QBittorrentBot" \
      org.opencontainers.image.version="4.4.0rc1" \
      org.opencontainers.image.source="https://github.com/shiryaevnickolayv-cpu/QBittorrentBot"
RUN mkdir -p /app/data/logs && chown -R 10001:10001 /app/data
COPY --from=build /app/.venv ./.venv
COPY --from=build /app/src ./src
USER 10001:10001
CMD ["python", "-m", "src.main"]
