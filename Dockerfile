FROM ghcr.io/astral-sh/uv:0.7.13 AS tooling
FROM python:3.11.13-slim-bookworm AS builder
COPY --from=tooling /uv /usr/local/bin/uv
WORKDIR /srv
COPY pyproject.toml uv.lock README.md ./
ENV UV_PYTHON_DOWNLOADS=never
RUN uv sync --locked --no-dev --no-install-project --no-cache

FROM python:3.11.13-slim-bookworm
WORKDIR /srv
RUN useradd --create-home --uid 10001 wayfarer
COPY --from=builder /srv/.venv /srv/.venv
COPY app/ app/
COPY fli/ fli/
COPY alembic.ini ./
ENV PATH="/srv/.venv/bin:${PATH}" PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHON_DOTENV_DISABLED=1 WAYFARER_ENV=production WAYFARER_MAX_EXECUTIONS=2 WAYFARER_EXECUTION_SECONDS=90
USER 10001
EXPOSE 10000
HEALTHCHECK --interval=30s --timeout=6s --start-period=180s --retries=3 CMD python -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:'+os.getenv('PORT','10000')+'/ready',timeout=4).close()"
CMD ["sh","-c","exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-10000} --workers 1 --timeout-graceful-shutdown 105 --no-access-log"]
