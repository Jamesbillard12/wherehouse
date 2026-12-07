FROM python:3.13-slim

ARG WHEREHOUSE_VERSION=development
ARG WHEREHOUSE_DROPBOX_APP_KEY
ENV WHEREHOUSE_VERSION=${WHEREHOUSE_VERSION} DROPBOX_APP_KEY=${WHEREHOUSE_DROPBOX_APP_KEY}

WORKDIR /app

RUN apt-get update \
    && apt-get install --no-install-recommends -y postgresql-client \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir uv

COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev

ENV PATH="/app/.venv/bin:${PATH}"

COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
