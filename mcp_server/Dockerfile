FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY mcp_server/requirements.txt /app/mcp_server/requirements.txt
RUN pip install --upgrade pip && pip install -r /app/mcp_server/requirements.txt

COPY mcp_server /app/mcp_server

ENV PORT=8001 \
    BACKEND_API_URL=http://backend:8000 \
    MCP_STATELESS_HTTP=true

EXPOSE 8001

CMD ["sh", "-c", "exec uvicorn mcp_server.main:app --host 0.0.0.0 --port ${PORT:-8001}"]
