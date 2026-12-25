"""Architectural boundary tests enforcing complete Backend <-> MCP separation."""

from __future__ import annotations

import ast
from pathlib import Path

from fastapi.testclient import TestClient

from backend.app.main import create_app
from mcp_server.main import create_mcp_app

FORBIDDEN_MCP_IMPORTS = {"backend", "sqlalchemy", "sqlite3", "psycopg", "psycopg2"}


def test_mcp_server_has_zero_backend_or_db_imports():
    mcp_dir = Path(__file__).resolve().parents[2] / "mcp_server"
    py_files = sorted(mcp_dir.rglob("*.py"))
    assert py_files, "Expected standalone modules under mcp_server/"

    violations: list[str] = []
    for path in py_files:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    if top in FORBIDDEN_MCP_IMPORTS:
                        violations.append(f"{path.name}: import {alias.name}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                top = node.module.split(".")[0]
                if top in FORBIDDEN_MCP_IMPORTS:
                    violations.append(f"{path.name}: from {node.module} import ...")

    assert not violations, f"Standalone mcp_server leaked forbidden imports: {violations}"


def test_backend_does_not_mount_mcp_and_exposes_health():
    backend_app = create_app()
    paths = {getattr(r, "path", "") for r in backend_app.router.routes}
    assert "/mcp" not in paths
    assert "/mcp/" not in paths
    assert "/api/eval/token" in backend_app.openapi()["paths"]

    with TestClient(backend_app) as client:
        h = client.get("/health")
        assert h.status_code == 200
        assert h.json() == {"status": "ok", "service": "backend"}
        assert client.post("/mcp", json={}).status_code == 404


def test_standalone_mcp_health_and_zero_rest_routes():
    mcp_app = create_mcp_app(backend_api_url="http://127.0.0.1:8000")
    paths = {getattr(r, "path", "") for r in mcp_app.router.routes}
    assert "/mcp" in paths
    assert "/mcp/" in paths
    assert "/api/eval/token" not in paths
    assert "/api/orders" not in paths

    with TestClient(mcp_app) as client:
        h = client.get("/health")
        assert h.status_code == 200
        assert h.json()["status"] == "ok"
        assert h.json()["service"] == "mcp_server"
