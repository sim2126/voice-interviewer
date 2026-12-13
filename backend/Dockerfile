FROM ghcr.io/astral-sh/uv:0.11.6 AS uv
FROM python:3.12-slim

WORKDIR /app
ENV PYTHONUNBUFFERED=1 UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
COPY --from=uv /uv /usr/local/bin/uv
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY interviewer ./interviewer
COPY migrations ./migrations
ENV PATH="/app/.venv/bin:$PATH"
CMD ["sh", "-c", "python -m interviewer.migrate && exec python -m interviewer.main"]
