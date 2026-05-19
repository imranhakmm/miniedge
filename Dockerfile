FROM python:3.11-slim

WORKDIR /app

COPY pyproject.toml README.md ./
COPY config ./config
COPY docs ./docs
COPY scripts ./scripts
COPY src ./src
COPY ui ./ui

RUN python -m pip install --no-cache-dir -e .

ENV PYTHONPATH=/app/src

CMD ["python", "scripts/run_all.py", "--scenario", "calm_market", "--seed", "7", "--minutes", "1", "--speed", "1000"]
