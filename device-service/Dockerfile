FROM python:3.13-slim
COPY --from=ghcr.io/astral-sh/uv:0.12.8@sha256:d1cbaeadc234fe19c0d93daabcf5e98738cd93c6d1dd4918ef6aa30735feb23a /uv /bin/uv
WORKDIR /app
RUN apt-get update \
    && apt-get install --no-install-recommends -y cups-client \
    && rm -rf /var/lib/apt/lists/*
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY device_service ./device_service
USER 65534:65534
EXPOSE 5185
CMD ["/app/.venv/bin/uvicorn", "device_service.main:app", "--host", "0.0.0.0", "--port", "5185"]
