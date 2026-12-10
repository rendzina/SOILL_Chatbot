FROM python:3.12-slim-bookworm

WORKDIR /app

RUN pip install --no-cache-dir uv

COPY pyproject.toml uv.lock ./
COPY packages ./packages
COPY apps ./apps
COPY web ./web
# Canonical living labs roster used for list questions (see packages/soill/.../living_labs_roster.py).
COPY data/living_labs_roster.csv ./data/living_labs_roster.csv

RUN uv sync --package soill-api --no-dev

EXPOSE 8080

CMD ["sh", "-c", "cd /app && uv run --directory apps/api uvicorn main:app --host 0.0.0.0 --port ${PORT:-8080}"]
