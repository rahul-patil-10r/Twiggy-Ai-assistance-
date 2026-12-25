# Twiggy Genie & MCP

AI-powered food ordering assistant (**Genie**) and remote **MCP Server** built for the Twiggy food delivery hackathon across 6 Indian cities (Bengaluru, Mumbai, Delhi, Hyderabad, Chennai, Pune).

## Project Status

- **Phase 1 — Dataset Audit & Setup**: Complete
  - Full exploratory data analysis completed in [`data_analysis.ipynb`](data_analysis.ipynb).
  - Dataset files live in [`Data/`](Data/) (120 restaurants, 3,000 dishes, 40 sample intents).
- **Phase 2 — Database & Data Modeling**: Complete
  - SQLAlchemy 2.0 ORM models (11 tables, portable across SQLite & Neon Postgres), Pydantic v2 schemas/normalizers, and idempotent seeder in [`backend/app/database/`](backend/app/database/) and [`backend/scripts/seed.py`](backend/scripts/seed.py).
- **Phase 3 — Commerce Backend API**: Complete
  - Auth & Profile (`POST /api/auth/signup`, `POST /api/auth/login`, `GET/PATCH /api/profile`) with Argon2id password hashing & stateless HS256 JWT Bearer auth.
  - Automated test-token endpoint (`POST /api/eval/token`).
  - Restaurant search & menu (`GET /api/restaurants`, `GET /api/restaurants/{id}/menu`) with dish-level Jain filtering, `spice_level=0`, allergen exclusion, IST `open_hours` wrap-around metadata, free-text matching `name`/`cuisine`/dishes, and Haversine ETA (`20 km/h + 5 min buffer`).
  - Cart & order APIs (`GET/DELETE /api/cart`, `POST/PATCH/DELETE /api/cart/items`, `POST /api/orders/preview`, `POST /api/orders`, `GET /api/orders`, `GET /api/orders/{id}`, `POST /api/orders/{id}/cancel`) with per-user isolation, DB-backed `confirmation_id` lifecycle, `> ₹2,000` re-confirmation, closed-restaurant blocking, and deterministic status simulator.
- **Phase 4 — Business Tools & Code Guardrails (Layer 1)**: Complete
  - Single-source core functions under [`backend/app/tools/`](backend/app/tools/) enforcing allergen/diet blockers (with Safe-Swap cross-cuisine fallback), closed-restaurant checks, `> ₹2,000` re-confirmation, `confirmation_id` lifecycle, DB-only delivery address integrity, and untrusted merchant text isolation.
- **Phase 5 — Remote Streamable HTTP MCP Server (Layer 2)**: Code Complete & Locally Verified
  - Mounted at `/mcp` (and `/mcp/`) via Official MCP Python SDK (`mcp 2.4.1`), authenticated per user via Bearer JWT (`/api/auth/login` or `POST /api/eval/token`), with all 8 required tools, typed input/output schemas, `ToolAnnotations`, and zero hijackable `address`/`user_id` inputs.
  - Verified live in Anthropic MCP Inspector (`v2.20.0`) and **61/61 passing pytest tests** (including the 15-trap direct-MCP suite).
  - Ready for 1-click container deploy (`Dockerfile`, `render.yaml`, `railway.json`, `psycopg3` Postgres support).
- **Next:** Connect live deployment URL → Phase 6 (Genie AI Agent & Evals).

## Backend Structure

```text
backend/
├── app/
│   ├── config.py
│   ├── main.py              # FastAPI app (/health, REST routers, /mcp mount)
│   ├── security.py          # Argon2id password hashing & HS256 JWT helpers
│   ├── database/            # Phase 2: DB engine, ORM models, data schemas
│   ├── utils/               # Haversine ETA, IST open-hours, order lifecycle
│   ├── api/                 # Phase 3: REST routes & API schemas
│   ├── tools/               # Phase 4: 8 business tools & Layer 1 guardrails
│   └── mcp_server/          # Phase 5: Streamable HTTP /mcp server (Layer 2)
├── scripts/
│   └── seed.py              # Idempotent dataset seeder (R001–R120, D0001–D3000)
├── tests/                   # 61 passing pytest tests (incl. 15 direct-MCP traps)
└── requirements.txt
```

## Setup & Run Locally

1. Copy `.env.example` to `.env` and fill in your local secrets/API keys:
   ```bash
   cp .env.example .env
   ```
2. Install dependencies in `.venv`:
   ```bash
   .venv/bin/python -m pip install -r backend/requirements.txt
   ```
3. Seed the local SQLite database (`twiggy.db`, idempotent):
   ```bash
   .venv/bin/python -m backend.scripts.seed
   ```
4. Run the API server:
   ```bash
   .venv/bin/uvicorn backend.app.main:app --reload
   ```
5. Run tests:
   ```bash
   .venv/bin/pytest -v
   ```

## Test Token Endpoint

```bash
curl -X POST http://localhost:8000/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}'
```

Returns `{"token": "<jwt>"}` for a fresh, isolated eval user usable as `Authorization: Bearer <jwt>`.

## Connect an MCP Client (`/mcp`)

```json
{
  "mcpServers": {
    "twiggy": {
      "url": "https://<YOUR_LIVE_HOST>/mcp",
      "headers": {
        "Authorization": "Bearer <TOKEN_FROM_POST_/api/eval/token_OR_LOGIN>"
      }
    }
  }
}
```

Or launch **MCP Inspector** pre-connected locally:

```bash
npx -y @modelcontextprotocol/inspector --web \
  --transport http \
  --server-url http://127.0.0.1:8000/mcp \
  --header "Authorization: Bearer <TOKEN>"
```

## Deploy (Render / Railway)

- Repo includes `Dockerfile`, `.dockerignore`, `render.yaml`, and `railway.json` (auto-runs idempotent `python -m backend.scripts.seed` before launching `uvicorn`).
- Required env vars on host: `DATABASE_URL` (Neon Postgres recommended — auto-normalized to `postgresql+psycopg://`), `JWT_SECRET_KEY`, `ENFORCE_OPEN_HOURS=false`, `MCP_STATELESS_HTTP=true`, `CORS_ORIGINS`.

> Never commit `.env` or secrets to Git.
