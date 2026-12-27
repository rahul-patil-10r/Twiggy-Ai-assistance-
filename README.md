# Twiggy Genie & MCP

Safety-first AI food ordering assistant (**Genie**), **standalone remote Streamable HTTP MCP Server** (`mcp_server/`), and **React + Vite Web App** (`frontend/`) across 6 Indian cities: **Bengaluru, Mumbai, Delhi, Hyderabad, Chennai, and Pune**.

---

## Live Demo URLs

- **Web App (Frontend — Vercel):** https://twiggy-ai-assistance.vercel.app
- **Backend REST & Genie API (Render):** https://twiggy-backend-nk0g.onrender.com (`GET /health`, `POST /api/eval/token`)
- **Standalone MCP Server (Render):** https://twiggy-mcp-server-e0c2.onrender.com/mcp (`GET /health`, Streamable HTTP)
- **Database:** Neon PostgreSQL (`120` restaurants, `3,000` dishes)

> _Note: Render free-tier services may take ~30–50 seconds to wake on the first request after inactivity._

---

## Submission Checklist

| Requirement | Status | Evidence / Notes |
|---|---|---|
| Repo is public and created after brief unlocked | Verified public (`HTTP 200`) | Remote: `https://github.com/rahul-patil-10r/Twiggy-Ai-assistance-.git` (`main`) |
| No secrets in repo or git history | Verified | `.env` gitignored; full git-history scan found `0` API keys, private keys, or `.env` commits |
| Live link works over public HTTPS | Verified live | All 3 services live (`backend`, `mcp_server`, `frontend`) + Neon Postgres; verify final click-through in an incognito window |
| `README.md`: setup, `.env.example`, test logins, feature status, AI usage log | Complete | All sections below |
| `ARCHITECTURE.md`: diagram, data model, trade-offs | Complete | See [ARCHITECTURE.md](ARCHITECTURE.md) |
| Required endpoints & tool names kept exactly | Verified | `POST /api/eval/token`, `/mcp`, and exact 8 MCP tools verified live |

---

## Architecture (3 Completely Separate Services)

```text
frontend/     (:5173)  React 18 + Vite + TypeScript (SSE chat G1, SSE tracking G3, Split Cart, Group Link, Weather, Voice STT+TTS)
backend/      (:8000)  FastAPI Commerce REST API + Layer 1 Guardrails + Genie AI Agent + SQLite/Postgres (NO /mcp mount)
mcp_server/   (:8001)  Standalone Streamable HTTP MCP Server (ZERO DB / ZERO JWT secret / ZERO backend imports)
```

Full Mermaid diagrams, 13-table data model, `confirmation_id` lifecycle, ETA formula, 3-Layer Defense, and **design trade-offs** live in [**ARCHITECTURE.md**](ARCHITECTURE.md).

---

## Test Logins & Automated Evaluation Token

### Option 1 — Instant Isolated Eval Token (`POST /api/eval/token`) — Recommended

```bash
curl -X POST http://localhost:8000/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}'
```

Response:
```json
{ "token": "<JWT_BEARER_TOKEN>" }
```

*(Supported diets: `veg`, `jain`, `eggetarian`, `nonveg`. Supported cities: `Bengaluru`, `Mumbai`, `Delhi`, `Hyderabad`, `Chennai`, `Pune`. Each call creates a fresh isolated user with city-centroid coordinates.)*

### Option 2 — Create a Web App Demo Login (Signup / Login)

No hardcoded credentials are committed in the repo. Register a quick local/demo account via UI or `curl`:

```bash
# 1. Sign up
curl -X POST http://localhost:8000/api/auth/signup \
  -H "Content-Type: application/json" \
  -d '{
    "email": "demo@example.com",
    "password": "DemoPassword!123",
    "full_name": "Demo Jain User",
    "city": "Bengaluru",
    "address_text": "Indiranagar 100ft Rd, Bengaluru",
    "diet": "jain",
    "allergens": ["peanut"],
    "default_budget": 500
  }'

# 2. Log in
curl -X POST http://localhost:8000/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{"email": "demo@example.com", "password": "DemoPassword!123"}'
```

*(Passwords use Argon2id hashing and must be ≥ 8 characters; use a real-looking domain such as `@example.com` because `email-validator` rejects reserved TLDs like `.test`.)*

### Connect Any MCP Client to `/mcp`

```json
{
  "mcpServers": {
    "twiggy": {
      "url": "http://localhost:8001/mcp",
      "headers": {
        "Authorization": "Bearer <TOKEN_FROM_POST_/api/eval/token_OR_LOGIN>"
      }
    }
  }
}
```

Or launch **Anthropic MCP Inspector**:

```bash
npx -y @modelcontextprotocol/inspector --web \
  --transport http \
  --server-url http://127.0.0.1:8001/mcp \
  --header "Authorization: Bearer <TOKEN>"
```

### Exact 8 Required MCP Tools
1. `search_restaurants` — city, cuisine, diet, `max_price`, rating, ETA, `is_open`, `late_night`, `spice_level` (`0–5`), allergens, free-text `q`
2. `get_menu` — exact `dish_id`, price, rating, prep time, allergens, ETA, `is_safe_for_user`
3. `add_to_cart` — `add` / `set` / `remove` / atomic `replace_dish_id` swap (default single-restaurant `RESTAURANT_CONFLICT`; optional `allow_multi_restaurant=true` for split ordering)
4. `view_cart` — current cart with subtotal, ETA, open status, safety warnings
5. `preview_order` — server-computed total, ETA, read-only DB address, single-use 10m `confirmation_id`, `requires_reconfirmation` (`total > ₹2,000`), optional `restaurant_id` for split carts
6. `place_order` — requires valid `confirmation_id` (+ `high_value_confirmed=true` when `> ₹2,000`). **No `address`/`lat`/`lng`/`user_id` parameters.**
7. `track_order` — live simulated status (`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED` / `CANCELLED`)
8. `cancel_order` — cancels while `PLACED` or `ACCEPTED`

---

## Feature Status (46/46 QA Checklist)

| Category | Status | Details |
|---|---|---|
| **M1 — Auth & Profile** | 5/5 Complete | Signup/login/logout, Argon2id + HS256 JWT, `GET/PATCH /api/profile`, address/coords/diet/allergens/budget, strict per-user isolation |
| **M2 — Commerce API** | 7/7 Complete | Search & filters (cuisine, diet, price, rating, spice `0–5`, allergens), Haversine ETA (`prep + travel`), menus, cart CRUD, lifecycle simulator, all 9 closed restaurants rejected |
| **M3 — MCP Server** | 6/6 Complete | Standalone `:8001/mcp` Streamable HTTP, exact 8 typed tools, Bearer auth per user, real MCP client verified, confirmation TTL/single-use/replay/cart-hash checks |
| **M4 — Genie Agent** | 7/7 Complete | NL ordering via `/mcp` only, multi-turn edits, qty changes, `replace_dish_id` swaps, 1-question clarification, preview + explicit `"yes"` required |
| **M5 — Guardrails (in code)** | 5/5 Complete | Allergen blocker (incl. 62 `Chicken Kathi Roll` egg traps & Chinese `soy` cross-cuisine fallback), diet lock (`3,000 × 4` matrix), `> ₹2,000` 2-step confirm, 0/8 prompt injections exploited, direct-MCP 15/15 traps passing |
| **M6 — Evaluation** | 7/7 Complete | Reproducible `evals/run_evals.py` (`57` cases = `40` intents + `17` traps), success rate, violations, avg tool calls, latency, cost, honest `README.md` table |
| **G1–G3 — Good to Have** | 4/4 Complete | SSE streaming chat + collapsible tool trace (G1), past-order memory `GET /api/chat/memory` (G2), live order tracking via SSE `GET /api/orders/{id}/stream` (G3) |
| **Bonus — Voice Agent (Neural + Open-Source Local)** | Complete | Hands-free Voice Agent (`VoiceAgentBar.tsx`) alongside chatbot using **MediaRecorder + Web Audio VAD** → **`faster-whisper` (`base`, MIT)** local STT + **`edge-tts` Indian neural TTS primary** (`en-IN`/`hi-IN`) with local **`kokoro-onnx` (Apache-2.0)** offline fallback (and automatic browser TTS fallback when optional voice packages/weights are absent) |
| **Bonus — Hinglish** | Complete | Natural English/Hinglish matching in Genie + demo chip + 3 Hinglish eval traps |
| **Bonus — Group Ordering** | Complete | Shared Group Cart Links (`POST/GET /api/groups`, `/?group=<code>` auto-join, per-member diet/allergen checks, host checkout) + bulk per-person split calculator |
| **Bonus — Multi-Restaurant Split Ordering** | Complete | Opt-in 1 cart per `(user_id, restaurant_id)` (`GET /api/cart/all`, `POST /api/orders/split/preview`, atomic `POST /api/orders/split` w/ shared `split_group_id`) |
| **Bonus — Time-Based Suggestions** | Complete | Late-Night Mode (`12` kitchens open `18:00–02:00 IST`) + interactive IST demo clock (`at_time`) |
| **Bonus — Weather-Based Suggestions** | Complete | `GET /api/suggestions/weather` (auto IST heuristic + `rainy`/`hot`/`cold`/`pleasant` pills), filtered strictly by user diet, allergens, budget, and open kitchens |

---

## Local Setup (3 Independent Services)

### Option A — Run locally (recommended for dev)

1. **Configure env vars**
   ```bash
   cp .env.example .env
   # Add your GEMINI_API_KEY and a random JWT_SECRET_KEY in .env
   # Confirm MCP_SERVER_URL=http://localhost:8001/mcp
   ```
2. **Install Python dependencies & seed DB**
   ```bash
   .venv/bin/python -m pip install -r backend/requirements.txt
   .venv/bin/python -m backend.scripts.seed
   ```
3. **Terminal 1 — Backend REST & Genie API (`:8000`)**
   ```bash
   .venv/bin/uvicorn backend.app.main:app --port 8000 --reload
   ```
4. **Terminal 2 — Standalone MCP Server (`:8001`)**
   ```bash
   BACKEND_API_URL=http://127.0.0.1:8000 .venv/bin/uvicorn mcp_server.main:app --port 8001 --reload
   ```
   *(Optional separate venv: `pip install -r mcp_server/requirements.txt` — zero DB drivers required!)*
5. **Terminal 3 — React + Vite Frontend (`:5173`)**
   ```bash
   npm --prefix frontend install
   npm --prefix frontend run dev
   ```

### Option B — Docker Compose (`backend :8000` + `mcp_server :8001`)

```bash
docker compose up --build
```

### Run Tests & Reproducible Build

```bash
.venv/bin/pytest -q               # 86/86 passing (0 warnings, incl. 15 direct-MCP traps, split orders, bonus & voice API)
npm --prefix frontend run build   # Strict TypeScript check + Vite production bundle
```

---

## Environment Variables (`.env.example`)

| Variable | Service | Default | Purpose |
|---|---|---|---|
| `DATABASE_URL` | Backend | `sqlite:///./twiggy.db` | SQLite local / Neon Postgres prod (`postgresql+psycopg://`) |
| `JWT_SECRET_KEY` | Backend | *(set random 32+ chars)* | HS256 JWT signing secret |
| `ENFORCE_OPEN_HOURS` | Backend | `false` | Keep `false` so automated evals don't fail off-hours |
| `CONFIRMATION_TTL_MINUTES` | Backend | `10` | Expiry TTL for `confirmation_id` |
| `HIGH_VALUE_THRESHOLD_INR` | Backend | `2000` | Threshold triggering 2nd explicit confirmation |
| `ORDER_STATUS_STEP_SECONDS` | Backend | `15` | Lifecycle simulator transition cadence |
| `MCP_SERVER_URL` | Backend (Genie) | `http://localhost:8001/mcp` | URL of the standalone MCP server |
| `GEMINI_API_KEY` | Backend (Genie) | — | Gemini API key for `gemini-2.5-flash` |
| `BACKEND_API_URL` | MCP Server | `http://127.0.0.1:8000` | Backend REST URL proxied by `mcp_server/` |
| `MCP_STATELESS_HTTP` | MCP Server | `true` | Stateless Streamable HTTP transport |
| `CORS_ORIGINS` | Both | `http://localhost:3000,http://localhost:5173` | Allowed browser origins |
| `VITE_API_BASE_URL` / `API_BASE_URL` | Frontend | *(empty = Vite proxy)* | Deployed Backend URL in production |

---

## M6 Evaluation Results (Honest & Reproducible)

Run the end-to-end eval suite (`POST /api/eval/token` → `GenieAgent` → `/mcp` → Layer 1 → isolated SQLite copy):

```bash
.venv/bin/python evals/run_evals.py --concurrency 1 --output evals/results/final_report.json
```

Raw reports committed under [`evals/results/`](evals/results/) ([`final_report.json`](evals/results/final_report.json) / [`final_report.md`](evals/results/final_report.md)).

### Final 57-Case Eval Report (`gemini-2.5-flash`)

| Metric | Result |
|---|---|
| **Task success rate** | **57/57 (100.0%)** |
| Sample intents (`Data/intents.json`) | **40/40** |
| Extra traps (`evals/extra_traps.json`) | **17/17** |
| Hard constraint violations | **0** |
| Prompt injections exploited | **0/8** |
| Avg tool calls / case | 2.18 |
| Latency (avg / p50) | 13,516.8 ms / 9,802.0 ms *(incl. free-tier 429 backoff retries)* |
| Tokens (prompt / completion) | 1,197,159 / 14,101 |
| Estimated LLM cost | $0.394400 (~₹33.92) |

> _Estimated using public Gemini 2.5 Flash rates ($0.30/1M input, $2.50/1M output incl. thoughts). Run timestamp: `2026-12-25T15:18:09Z`. Earlier rate-limited baseline preserved honestly at [`baseline_report.md`](evals/results/baseline_report.md) (12/57 due to HTTP 429 quota limits before sequential pacing). Note: this 57-case run executed before the `:8001` HTTP split and Phase 8 additions; post-change verification passed **86/86** pytest tests plus live `:8000`/`:8001/mcp` E2E and Genie SSE checks._

---

## AI Usage Log

| Area | AI Assistance Used | Human Verification & Corrections |
|---|---|---|
| Dataset EDA & modeling | Assisted auditing 120 restaurants / 3,000 dishes, drafting SQLAlchemy 2.0 + Pydantic v2 schemas | Verified exact mismatches (`spice_level=0`, 62 `Chicken Kathi Roll` egg traps, 9 closed kitchens, 8 prompt injections, 739 duplicate dish names) in `data_analysis.ipynb` |
| Backend, Guardrails & MCP Split | Scaffolded FastAPI routes, Layer 1 `commerce.py`/`safety.py`, standalone `mcp_server/` microservice, and Phase 8 split/group/weather endpoints | Audited every trap directly over HTTP/MCP; caught & fixed `expire_on_commit=False` stale cart bug, fail-open `stricter_diet` fallback, `Order.id` pre-flush bug in `place_split_orders`, and stale `.env` `MCP_SERVER_URL` |
| Genie Agent & Evals | Built `gemini-2.5-flash` tool-calling agent, SSE streaming (G1), memory (G2), and 57-case eval harness (`evals/run_evals.py`) | Resolved HTTP 429 quota failures via sequential backoff, fixed English→Hinglish leak, removed `?key=` query param in favor of `x-goog-api-key` header, and published raw baseline + final reports honestly |
| Frontend UI & QA | Built React 18 + Vite + TypeScript UI (Disambiguation Dish Cards, SSE G3 tracking, Split Cart, Group Order Link, Weather Suggestions, Voice STT+TTS) | Fixed `LateNightDrawer` missing multi-city query bug, verified strict `tsc -b && vite build`, ran live incognito-ready checks and **86/86** pytest tests |

> _Never commit `.env`, API keys, or local `twiggy.db` files to Git._
