# Servicio IA (FastAPI) gestionado con uv, mismo flujo que en local.
FROM python:3.12-slim

# Binario de uv (imagen oficial distroless).
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

WORKDIR /app

# Capa de dependencias cacheable: se instala desde el lockfile antes de copiar
# el codigo, asi un cambio de codigo no invalida la cache de dependencias.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev

# Codigo de la app (.venv y demas quedan excluidos via .dockerignore).
COPY . .

# El venv del proyecto en el PATH + el codigo importable: permite invocar
# `alembic`, `uvicorn` y `python query_examples.py` directamente, sin `uv run`
# (p. ej. `docker compose run --rm ai_service alembic upgrade head`).
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONPATH=/app

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
