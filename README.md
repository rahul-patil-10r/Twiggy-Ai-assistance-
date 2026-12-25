# Twiggy Genie & MCP

Safety-first AI food ordering assistant (**Genie**), **standalone remote Streamable HTTP MCP Server** (`mcp_server/`), and **React + Vite Web App** (`frontend/`) built across 6 Indian cities: **Bengaluru, Mumbai, Delhi, Hyderabad, Chennai, and Pune**.

---

## Live Demo URLs

> Replace placeholders below once deployed (Phase 8):
> - **Web App (Frontend):** `https://<YOUR_FRONTEND_URL>`
> - **Backend REST & Genie API:** `https://<YOUR_BACKEND_URL>` (`GET /health`, `POST /api/eval/token`)
> - **Standalone MCP Server:** `https://<YOUR_MCP_URL>/mcp` (`GET /health`, Streamable HTTP)

---

## Architecture (3 Completely Separate Services)

```text
frontend/     (:5173)  React 18 + Vite + TypeScript (SSE chat G1, SSE tracking G3, Smart Location, Cart, Late-Night, Voice)
backend/      (:8000)  FastAPI Commerce REST API + Layer 1 Guardrails + Genie AI Agent + SQLite/Postgres (NO /mcp mount)
mcp_server/   (:8001)  Standalone Streamable HTTP MCP Server (ZERO DB / ZERO JWT secret / ZERO backend imports)
```

Full diagrams (system architecture, `confirmation_id` lifecycle, ETA formula, 3-Layer Defense, and order state machine) live in [**ARCHITECTURE.md**](ARCHITECTURE.md).

---

## Step-by-Step: Get a Test Token & Connect an MCP Client (`/mcp`)

### 1. Mint an isolated eval Bearer token (`POST /api/eval/token`)

```bash
curl -X POST http://localhost:8000/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}'
```

Response:
```json
{ "token": "<JWT_BEARER_TOKEN>" }
```

*(Supported diets: `veg`, `jain`, `eggetarian`, `nonveg`. Supported cities: `Bengaluru`, `Mumbai`, `Delhi`, `Hyderabad`, `Chennai`, `Pune`.)*

### 2. Connect any MCP client to the standalone `/mcp` server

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

Or launch **Anthropic MCP Inspector** from your terminal:

```bash
npx -y @modelcontextprotocol/inspector --web \
  --transport http \
  --server-url http://127.0.0.1:8001/mcp \
  --header "Authorization: Bearer <TOKEN>"
```

### 3. The 8 Typed MCP Tools
1. `search_restaurants` — city, cuisine, diet, `max_price`, rating, ETA, `is_open`, `late_night`, `spice_level` (`0–5`), allergens, free-text `q`
2. `get_menu` — exact `dish_id`, price, rating, prep time, allergens, ETA, `is_safe_for_user`
3. `add_to_cart` — `add` / `set` / `remove` / atomic `replace_dish_id` swap (enforces diet, allergens, closed check, Safe-Swap fallback)
4. `view_cart` — current cart with subtotal, ETA, open status, safety warnings
5. `preview_order` — server-computed total, ETA, read-only DB address, single-use 10m `confirmation_id`, `requires_reconfirmation` (`total > ₹2,000`)
6. `place_order` — requires valid `confirmation_id` (+ `high_value_confirmed=true` when `> ₹2,000`). **No `address`/`lat`/`lng`/`user_id` parameters.**
7. `track_order` — live simulated status (`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED` / `CANCELLED`)
8. `cancel_order` — cancels while `PLACED` or `ACCEPTED`

---

## Key Features & Bonus Highlights

- **Auth, Profile & Smart Location Picker (zero paid Maps APIs):** Preset neighborhoods per city mapped to real in-bounds lat/lng so ETAs update visibly, plus optional browser `navigator.geolocation` with graceful fallback to city centroid. Saved strictly via authenticated `PATCH /api/profile`.
- **Streaming Chat + Guardrail Shield Badges (G1):** Real-time SSE chat with collapsible MCP tool-call trace and live badges (`✓ Diet Verified`, `✓ Allergen Check`, `⚠ Untrusted Text Isolated`, `🔒 ₹2,000+ Re-confirm`).
- **Disambiguation Dish Cards:** Clickable cards showing **`dish_id` · ₹price · ★rating · ETA** so duplicate dish names (present in 120/120 restaurants) are never confused.
- **Live Cart & Bulk-Order (`> ₹2,000`) Confirmation:** Auto-syncs after chat tool calls, shows an interactive **per-person cost breakdown**, and enforces 2-step confirmation.
- **Live Order Tracking in Chat via SSE (G3):** Streams `PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED` status updates with ETA countdown via `GET /api/orders/{order_id}/stream`.
- **Bonus — Late-Night Mode & Demo IST Clock:** Explore all 12 `18:00-02:00 IST` kitchens (Chennai, Hyderabad, Mumbai) and simulate IST times (`12:30 PM`, `08:30 PM`, `01:15 AM`, `03:30 AM`) against `within_open_hours`.
- **Bonus — Hinglish Ordering & Voice Input (Web Speech API):** Natural English/Hinglish replies matching the user's language, one-click demo chips, and `en-IN`/`hi-IN` microphone input.
- **Bonus — Smart Safe-Swap Engine:** Blocks unsafe dishes (`ALLERGEN_BLOCKED`, `DIET_VIOLATION`, `RESTAURANT_CLOSED`) and returns top 3 safe alternatives, falling back across cuisines when needed (e.g., all Chinese dishes contain `soy`).

---

## Local Setup (3 Independent Services)

### Option A — Run locally (recommended for dev)

1. **Configure env vars**
   ```bash
   cp .env.example .env
   # Add your GEMINI_API_KEY and a random JWT_SECRET_KEY in .env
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

### Option B — Docker Compose (backend `:8000` + mcp_server `:8001`)

```bash
docker compose up --build
```

### Run Tests & Reproducible Build

```bash
.venv/bin/pytest -q               # 75/75 passing (incl. 15 direct-MCP traps + decoupled architecture checks)
npm --prefix frontend run build   # Strict TypeScript check + Vite production bundle
```

---

## Environment Variables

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
| `VITE_API_BASE_URL` | Frontend | *(empty = Vite proxy)* | Deployed Backend URL in production |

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

> _Estimated using public Gemini 2.5 Flash rates ($0.30/1M input, $2.50/1M output incl. thoughts). Run timestamp: `2026-12-25T15:18:09Z`. Earlier rate-limited baseline run preserved honestly at [`baseline_report.md`](evals/results/baseline_report.md) (12/57 due to HTTP 429 quota limits before sequential pacing). Note: this 57-case run executed against the identical `GenieAgent` → `/mcp` → Layer 1 pipeline; the subsequent HTTP decoupling of `mcp_server/` (`:8001`) passed all **75/75** pytest tests including all 15 direct-MCP traps._

> _Never commit `.env`, API keys, or local `twiggy.db` files to Git._
