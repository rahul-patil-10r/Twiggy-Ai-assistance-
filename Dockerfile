FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Install Python dependencies first for better layer caching
COPY backend/requirements.txt /app/backend/requirements.txt
RUN pip install --upgrade pip && pip install -r /app/backend/requirements.txt

# Copy application code and canonical dataset (needed for idempotent seeding)
COPY backend /app/backend
COPY Data /app/Data

# Default port for Render / Railway / Fly.io (hosts override PORT automatically)
ENV PORT=8000 \
    APP_ENV=production \
    ENFORCE_OPEN_HOURS=false \
    MCP_STATELESS_HTTP=true

EXPOSE 8000

# Create schema + idempotently seed R001-R120 / D0001-D3000 before serving HTTP + /mcp
CMD ["sh", "-c", "python -m backend.scripts.seed && exec uvicorn backend.app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
