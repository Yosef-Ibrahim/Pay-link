FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DEFAULT_TIMEOUT=120 \
    PIP_RETRIES=5

WORKDIR /app

COPY requirements.txt .
ARG PIP_INDEX_URL=https://pypi.org/simple
RUN pip install --no-cache-dir --index-url "$PIP_INDEX_URL" -r requirements.txt

COPY alembic.ini .
COPY migrations ./migrations
COPY config ./config
COPY src ./src
COPY frontend ./frontend

# So `python -m paylink.cli` works inside the container (see README).
ENV PYTHONPATH=/app/src

EXPOSE 8000

CMD ["sh", "-c", "alembic upgrade head && uvicorn paylink.main:app --app-dir src --host 0.0.0.0 --port 8000"]
