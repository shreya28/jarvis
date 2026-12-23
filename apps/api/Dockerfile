# JARVIS API image. Runs migrations, then serves on 0.0.0.0:8040 inside the container
# (compose publishes it on 127.0.0.1 only).
FROM python:3.11-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app

COPY pyproject.toml ./
COPY src ./src
RUN pip install .

COPY alembic.ini ./
COPY migrations ./migrations

RUN useradd --system --uid 10001 jarvis
USER jarvis
EXPOSE 8040
ENV JARVIS_HOST=0.0.0.0 JARVIS_PORT=8040
CMD ["sh", "-c", "alembic upgrade head && python -m jarvis"]
