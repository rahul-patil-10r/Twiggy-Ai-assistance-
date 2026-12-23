# Twiggy Genie & MCP

AI-powered food ordering assistant (**Genie**) and remote **MCP Server** built for the Twiggy food delivery hackathon across 6 Indian cities (Bengaluru, Mumbai, Delhi, Hyderabad, Chennai, Pune).

## Project Status

- **Phase 1 — Dataset Audit & Setup**: Complete
  - Full exploratory data analysis completed in [`data_analysis.ipynb`](data_analysis.ipynb).
  - Dataset files live in [`Data/`](Data/) (120 restaurants, 3,000 dishes, 40 sample intents).
- **Phase 2 — Database & Data Modeling**: Complete
  - SQLAlchemy 2.0 ORM models (11 tables, portable across SQLite & Neon Postgres), Pydantic v2 schemas/normalizers, and idempotent seeder in [`backend/app/database/`](backend/app/database/) and [`backend/scripts/seed.py`](backend/scripts/seed.py).
- **Phase 3 — Commerce Backend API**: In Progress
  - **Done:** Auth & Profile (`POST /api/auth/signup`, `POST /api/auth/login`, `GET/PATCH /api/profile`) with Argon2id password hashing & stateless HS256 JWT Bearer auth.
  - **Done:** Automated test-token endpoint (`POST /api/eval/token`).
  - **Next:** Restaurant search, menu, Haversine ETA helper, carts, orders, and status simulator.

## Backend Structure

```text
backend/
├── app/
│   ├── config.py
│   ├── main.py              # FastAPI app (/health + mounted routers)
│   ├── security.py          # Argon2id password hashing & HS256 JWT helpers
│   ├── database/            # Phase 2: DB engine, ORM models, data schemas
│   │   ├── db.py
│   │   ├── models.py
│   │   └── schemas.py
│   └── api/                 # Phase 3: REST routes & API schemas
│       ├── deps.py          # Strict Bearer auth & city-center lookup
│       ├── schemas.py       # Auth & profile request/response schemas
│       ├── auth.py
│       ├── profile.py
│       └── eval.py
├── scripts/
│   └── seed.py              # Idempotent dataset seeder (R001–R120, D0001–D3000)
├── tests/                   # 15 passing pytest tests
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

> Never commit `.env` or secrets to Git.
