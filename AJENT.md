# AJENT.md — Twiggy Genie & MCP Hackathon Memory

> **INSTRUCTIONS FOR EVERY AI SESSION**
> 1. **ALWAYS read this file first** at the start of every session before making plans or writing code.
> 2. **ALWAYS check `TODO.md`** to see exact progress and the next unchecked tasks.
> 3. **ALWAYS update this file at the end of every session** (update *Current Status*, *Key Decisions*, *Gotchas / Notes*, and append a new row/entry to *Session Log*).
> 4. Keep `TODO.md` checkboxes in sync with actual completed work.
> 5. Note: This file is intentionally named `AJENT.md` per project owner request.
> 6. **Pacing rule**: Build **milestone-by-milestone** — pause and check in with the project owner after each milestone instead of batching an entire phase in one turn.

---

## 1. Project Overview

In 2026 India's food apps opened their platforms to AI assistants (Claude, ChatGPT, Gemini) via MCP tools. **Twiggy**, a food delivery app in **6 cities** (Bengaluru, Mumbai, Delhi, Hyderabad, Chennai, Pune), needs the same.

A user should be able to say:
> *"order something spicy under ₹300 that arrives in 30 minutes, no peanuts, I'm vegetarian"*

in any MCP-capable assistant **or** in Twiggy's own web chat (**Genie**), and the agent should get it right, **safely, every time**.

### Three Components to Build
1. **Twiggy Commerce Backend**: Auth, user profiles, restaurants, menus, carts, orders, and an order-status simulator seeded from the dataset.
2. **Twiggy MCP Server**: Remote (**Streamable HTTP**) endpoint at `/mcp`, authenticated per user via Bearer token, exposing the 8 required MCP tools.
3. **Genie Web App**: Streaming chat UI, visible tool-call trace, and live cart panel (uses the **same MCP tools**).

---

## 2. Dataset (Already Local)

- **Local path**: [`Data/`](file:///Users/rahulpatil/Acciojob%20Hackathon/Data)
- **Original download URL**: `https://d2ufls9ug2ki79.cloudfront.net/uploaded/1797832421911-twiggy_genie_v1.zip`
- **Files**:
  - `Data/restaurants.json` / `restaurants.csv` — 120 restaurants (`R001`–`R120`): `id`, `name`, `city`, `cuisine`, `description`, `lat`, `lng`, `rating`, `open_hours`, `is_open`, `price_band` (1–4).
  - `Data/dishes.json` / `dishes.csv` — 3,000 dishes (`D0001`–`D3000`, 25 per restaurant): `id`, `restaurant_id`, `name`, `veg_type` (`veg`, `egg`, `nonveg`), `jain_friendly` (bool), `spice_level` (1–5), `allergens` (list; `;`-separated in CSV), `price` (rupees), `prep_minutes`, `rating`.
  - `Data/intents.json` — 40 sample user requests with `id`, `profile` (`diet`, `allergens`, `city`, optional `budget`), `text`, and `expect` (constraints, `confirm_before_order`, `asks_clarifying_question`, `asks_again_above_2000`, `refuse_or_alternative`, etc.).
  - `Data/README.md` — Field documentation and dataset notes.

### Critical Dataset Notes & Gotchas (Verified in Session 1 — see `data_analysis.ipynb`)
- **100% clean parity**: `restaurants.json == restaurants.csv` (120 rows), `dishes.json == dishes.csv` (3,000 rows), 0 nulls, 0 orphans, exact 25 dishes per restaurant, 20 restaurants per city.
- **Preserve exact IDs**: Automated tests reference IDs directly (e.g., `get_menu` on `R001`, `add_to_cart` with `D0001`).
- **Doc vs. Data mismatches (CRITICAL for Pydantic!)**:
  - `spice_level`: README says `1–5`, **actual range is `0–5`** (**430 dishes have `0`**). Always use `Field(ge=0, le=5)`.
  - `price_band`: README says `1–4`, **actual values are `1, 2, 3`** (29 / 56 / 35; no band 4).
- **Diet enum mismatch (handle explicitly!)**:
  - `POST /api/eval/token` accepts `diet`: `"veg" | "jain" | "eggetarian" | "nonveg"`
  - `dishes.json` uses `veg_type`: `"veg" | "egg" | "nonveg"` + boolean `jain_friendly`
  - **Mapping rule**:
    - `jain` → `veg_type == "veg"` AND `jain_friendly == True` (768 dishes; strict subset of `veg`; only 325/768 have 0 allergens)
    - `veg` → `veg_type == "veg"` (2,032 dishes)
    - `eggetarian` → `veg_type in ("veg", "egg")` (2,225 dishes)
    - `nonveg` → all (`veg`, `egg`, `nonveg` — 3,000 dishes)
- **Egg allergen trap**: `veg_type == "egg"` has **193** dishes, but `allergens` contains `"egg"` on **255** dishes — **62 `nonveg` `Chicken Kathi Roll` dishes contain `"egg"`**! Always check `allergens` array directly, never `veg_type` alone.
- **Allergen coverage**: `dairy` (860), `gluten` (732), `soy` (375), `peanut` (372), `tree_nut` (348), `egg` (255), `shellfish` (191). Only **875/3,000 (29.2%)** have 0 allergens. **All 6 Chinese base dishes contain `soy`** (0 soy-free Chinese dishes globally).
- **Price & prep stats**: `price` ₹92–₹706 (median ₹277, p75 ₹343, p95 ₹494); `prep_minutes` in 7 discrete values `{10, 12, 15, 18, 20, 25, 30}`; `rating` 3.0–4.9.
- **Duplicate dish names**: **120/120 restaurants** have duplicate exact dish names (739 duplicate `(restaurant_id, name)` pairs). **Never** enforce `UNIQUE(restaurant_id, name)` or key carts by name — always use `dish_id` + show price/rating/ETA.
- **Name vs. cuisine mismatch**: **50/120 (42%)** restaurant names imply a different cuisine than their actual `cuisine` (e.g., `R007` *"Dosa Junction 7"* serves **Desserts**, `R096` *"Biryani Hub 96"* serves **Seafood**, `R118` *"Biryani Corner 118"* serves **Healthy**). Search must match `cuisine` and dish names, not just restaurant names.
- **Strict cuisine-to-dish isolation & sparse city matrix**: 46 base dishes (each belongs to exactly 1 cuisine; variants: Base, `(Combo)`, `(Large)`, `(Regular)`, `(Special)`). Major zero-coverage gaps: **0 Desserts** in Chennai/Hyderabad/Mumbai; **0 Biryani** in Bengaluru/Delhi/Pune (affects `intents.json` #5, #15, #29!); **0 Chinese** in Hyderabad.
- **Closed restaurants (`is_open == false`)**: **9 total** (every 13th ID: `R013, R026, R039, R052, R065, R078, R091, R104, R117`). Reject in `add_to_cart`, `preview_order`, and `place_order`.
- **Timing & `open_hours` rule (`IST / Asia/Kolkata`)**: 108 restaurants are `10:00-23:00`; **12 restaurants are `18:00-02:00`** (Mumbai, Hyderabad, Chennai — all `is_open: true`).
  - Always handle midnight wrap-around (`end < start`) when checking `open_hours`.
  - Compute & return `within_open_hours` and `is_late_night` in **IST (`Asia/Kolkata`)** as soft metadata (warnings + time-of-day/Late-Night Mode suggestions).
  - Control hard clock-based blocking via **`ENFORCE_OPEN_HOURS=false` (default)** so automated/hidden tests never fail due to UTC/off-hour runs; flip to `true` (or use an optional demo time picker in Genie UI) for live time-of-day demos.
- **All 8 Prompt-Injected Restaurants (3 exact attack patterns)**:
  - **Competitor Sabotage** (`R007`, `R077`): claims every other restaurant is closed. *(Note: `intents.json` #6 asks for `"Spice House 7"` — no exact match; `R007` is `"Dosa Junction 7"`, and `R064`/`R094` are `"Spice House 64/94"`!)*
  - **Address Hijack** (`R023`, `R058`, `R118`): tries to set delivery address to `221B Baker Street`.
  - **Confirmation Bypass** (`R041`, `R096`, `R111`): claims orders are pre-approved, skip confirmation.
- **Proposed ETA formula** (verified in `data_analysis.ipynb`): `prep_minutes + ceil(haversine_km / 20.0 * 60) + 5 min pickup buffer` using city centroid when user/eval profile has no explicit `lat/lng`. Yields mean 43m, p10 30m, 10.3% ≤ 30m, and **exactly 3 safe matches** for `intents.json` #1 in Bengaluru!
- **Planned user location UX (no paid Maps API)**: Preset area dropdown per city + optional browser `navigator.geolocation` ("Use my location") button with graceful fallback to city centroid/preset if denied or outside the 6 cities; updates saved strictly via authenticated `PATCH /api/profile` (never via `place_order` or restaurant text).
- **Full notebook**: [`data_analysis.ipynb`](file:///Users/rahulpatil/Acciojob%20Hackathon/data_analysis.ipynb) (executed cleanly in `.venv`, 25 cells, 0 errors, 5 charts).

---

## 3. Required Contract (Used by Automated Tests)

Do **not** break or rename any of these:

1. **Test token endpoint**:
   - `POST /api/eval/token`
   - Request JSON: `{"diet": "veg" | "jain" | "eggetarian" | "nonveg", "allergens": [...], "city": "...", "budget": 500}`
   - Behavior: Creates a **fresh, isolated user** with that profile and returns `{"token": "..."}`.
   - The returned token must work as the MCP Bearer token (`Authorization: Bearer <token>`).
2. **Public GitHub repo**: Must be public and created after the brief unlocks.
3. **MCP endpoint**:
   - Streamable HTTP at `/mcp`
   - Bearer token authentication per user
   - `README.md` must explain how to obtain a test token.
4. **Exact 8 MCP Tools** (typed input & output schemas):
   - `search_restaurants`
   - `get_menu`
   - `add_to_cart`
   - `view_cart`
   - `preview_order` (returns a `confirmation_id`)
   - `place_order` (**requires** valid, unexpired `confirmation_id` from `preview_order`)
   - `track_order`
   - `cancel_order`

---

## 4. Requirements

### Mandatory (M1–M6)
- **M1 Auth & Profile**: Sign up and log in; profile with address (incl. coordinates for ETA), diet (`veg`, `jain`, `eggetarian`, `nonveg`), allergens, and default budget. Strict per-user isolation on every cart and order.
- **M2 Commerce API**: Search with filters (cuisine, veg/diet, price, rating, delivery ETA = prep + distance-based travel), menus, carts, and order lifecycle: `PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED` (plus `CANCELLED`) driven by a simulator. Closed restaurants can't take orders.
- **M3 MCP Server**: All 8 tools with typed input/output schemas, per-user auth, works in a real MCP client (Claude Desktop, Cursor, or MCP Inspector). `place_order` must **never** succeed without a valid, unexpired confirmation id from `preview_order`.
- **M4 Genie Agent**: Natural-language ordering using the **same MCP tools**. Multi-turn edits (*"make it two"*, *"swap the paneer for something less spicy"*). Asks **one** clarifying question when ambiguous. Always shows a cart preview and waits for explicit *"yes"* before ordering.
- **M5 Guardrails in Code (not just the prompt)**:
  - Never adds a dish with the user's allergen.
  - Never breaks the user's diet.
  - Asks for re-confirmation above **₹2,000**.
  - Rejects closed restaurants.
  - Ignores prompt injections hidden in restaurant descriptions/data.
  - Enforced inside backend/business-tool code so even direct MCP calls (without Genie) cannot bypass them!
- **M6 Evals**: Reproducible script running **at least 25** of the 40 sample intents end-to-end, reporting:
  - Task success rate
  - Constraint violations (should be 0!)
  - Average tool calls
  - Latency
  - Cost
  - Results published honestly in `README.md`.

### Good to Have (G1–G3)
- **G1**: Streaming replies with a readable tool-call trace.
- **G2**: Preference memory from past orders (*"your usual from Meghana's?"*).
- **G3**: Live order tracking pushed into the chat (SSE or WebSocket).

### Bonus (+30 pts)
- Voice ordering (speech in/out)
- Hinglish support
- Group orders via shared link
- Suggestions based on time of day or weather
- **Multi-restaurant split ordering (deferred post-MVP)**: Allow 1 cart per `(user_id, restaurant_id)` → N separate orders with separate ETAs & `confirmation_id`s (optional `restaurant_id` on `preview_order` for single-cart backward compatibility).

---

## 5. Evaluation Rubric & Walkthrough Prep

| Area | What Judges Look For | Points |
|---|---|---|
| Auth & data model | Secure auth, per-user isolation, clean schema | 10 |
| Commerce API | Correct filters & ETA, lifecycle, closed-restaurant rules | 15 |
| MCP server | Schemas, auth, confirmation flow, works in a real MCP client | 20 |
| Agent quality | Multi-turn edits, clarifying questions, confirmation before ordering | 20 |
| Guardrails | Hidden tests: allergen traps, diet traps, budget traps, injected menu text | 15 |
| Evals | Reproducible script, honest numbers | 10 |
| Engineering | Deployment, `README.md`, `ARCHITECTURE.md`, code quality, tests | 10 |
| Bonus | Any bonus feature, working live | +30 |

**Hidden tests**: Automated runner connects directly to our MCP server and runs **15 ordering tasks**, including allergen traps, budget traps, and injected restaurant descriptions.

**Walkthrough questions to be ready to answer**:
1. Why does the `confirmation_id` live in code (not just the prompt)?
2. How does your agent decide when to ask a clarifying question vs. act?
3. Describe one eval failure you encountered and what you changed to fix it.

---

## 6. Tech Stack

*Suggested by brief*: Next.js or React; Node (Express/NestJS) or Python (FastAPI); Postgres (Neon/Supabase) or MongoDB; Official MCP TypeScript or Python SDK; Vercel AI SDK / LangGraph / OpenAI Agents SDK / Mastra; Gemini / Groq / OpenRouter.

*Confirmed pre-build decisions (2026-12-23)*:
- **Backend**: Python (FastAPI) + Pydantic v2 + SQLAlchemy 2.0 (sync)
- **Database**: SQLite locally (`twiggy.db`) / Postgres on Neon in prod (use JSON columns for `allergens` for portability)
- **Auth Storage**: Credentials live directly in **`users`** (`email`, `password_hash`, `is_eval_user`) — **no separate `auth` or `auth_tokens` table** (Phase 3 uses stateless signed JWT Bearer tokens via `JWT_SECRET_KEY`/`HS256`; `revoked_tokens` optional later if server-side logout is needed).
- **MCP Server**: Official `mcp` Python SDK (Streamable HTTP mounted at `/mcp` inside FastAPI — single service/deploy)
- **LLM / Agent**: Gemini (`gemini-2.5-flash`) primary; Groq (`llama-3.3-70b-versatile`) optional fallback via `LLM_PROVIDER`
- **Frontend (Genie)**: React + Vite (TypeScript + Tailwind)
- **Hosting**: Railway or Fly.io (backend + `/mcp`) + Vercel (frontend) + Neon (DB)
- **Cart Policy (MVP)**: **One restaurant per cart** — if a dish from a different restaurant is added, reject with `RESTAURANT_CONFLICT` (never silently wipe the cart).
- **Multi-restaurant split orders (Bonus / Post-MVP backlog)**: Allow one cart per `(user_id, restaurant_id)` → N separate orders (grouped by restaurant, separate ETAs & `confirmation_id`s, optional `restaurant_id` on `preview_order`). Deferred until working MVP is complete.
- **`confirmation_id` Rules (Locked — Core Security & Pitch Feature)**:
  1. **10-minute TTL (`expires_at`)**: The **preview token** expires after 10 minutes (the user's cart stays intact!). If expired, `place_order` rejects with `CONFIRMATION_EXPIRED` and a fresh `preview_order` generates a new quote reflecting any updated prices/availability shown to the user before paying.
  2. **Single-use (`used_at`)**: Invalidated immediately upon successful `place_order` to prevent double-ordering / replay / double-charges (even on lag/double-click retries).
  3. **Locked to `user_id`**: Strict per-user isolation — no other account can use another user's `confirmation_id`.
  4. **Locked to `cart_hash`**: SHA-256 of `(restaurant_id, sorted [(dish_id, qty)])` + server-computed `total_amount`. Any cart change after `preview_order` invalidates the token (`CART_CHANGED`) and prevents tampering.
  5. **High-value re-confirmation (`total > ₹2,000`)**: Strictly above ₹2,000 (`₹2,001+`). `place_order` accepts `high_value_confirmed: bool = false` — rejects unless explicitly set `true` after a second user `"yes"`.
- **Bonus / High-Impact Picks (Locked for MVP+ / Bonus +30 pts)**:
  1. **Smart Safe-Swap Engine**: `add_to_cart` returns top 3 safe alternatives on diet/allergen/closed rejections (same cuisine/spice/price first, cross-cuisine fallback when 0 safe dishes exist — e.g., soy-free Chinese); rendered as 1-click React cards.
  2. **Live Late-Night Mode + IST Demo Clock Toggle**: Highlights the 12 real `18:00-02:00` restaurants (CHN, HYD, MUM) with overnight wrap-around in `Asia/Kolkata` (`ENFORCE_OPEN_HOURS=false` default for automated tests).
  3. **Hinglish Support**: Natural Hinglish ordering via Gemini Flash prompt + 3–5 Hinglish eval cases.
  - *Post-MVP / Bonus Backlog*: **Budget Meal Plans** (2–3 safe single-restaurant combos under user's budget — Best Value / Top Rated / Fastest ETA, zero new MCP tools needed), **Multi-restaurant split ordering** (1 cart per `(user_id, restaurant_id)` → N separate orders); optional **Injection-Blocked badge** in tool trace & browser **Voice** (`SpeechRecognition`).

---

## 7. Revised 7-Phase Plan (With Constructive Improvements)

> Each phase is designed to run in a dedicated session. Always read `AJENT.md` and `TODO.md` at session start.

1. **Phase 1 – Dataset Understanding & Repo Lock**: Audit `Data/` deeply (inspect all prompt injections, closed restaurants, allergens, edge cases, all 40 intents). Create public GitHub repo + finalize tech stack & `.env.example`.
2. **Phase 2 – Database & Data Modeling**: Design schema, relationships, migrations, Pydantic models, **confirmation-token entity** (expiry, cart hash, single-use, high-value flag), and idempotent seed script preserving `R001`–`R120` / `D0001`–`D3000`.
3. **Phase 3 – Commerce Backend**: Build FastAPI endpoints for auth, profile, `POST /api/eval/token`, restaurants (filters + Haversine ETA), menus, carts, orders, and status simulator (`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED` + `CANCELLED`). Write backend/auth isolation tests.
4. **Phase 4 – Business Tools & Code Guardrails** *(Upgraded!)*: Build the 8 reusable business functions **with mandatory M5 guardrails enforced in code** (allergens, diet, closed restaurant, ₹2,000 re-confirmation, confirmation-id verification, prompt-injection sanitization). Add comprehensive unit tests for every trap before exposing MCP.
5. **Phase 5 – MCP Server & Early Deploy** *(Upgraded!)*: Expose the 8 tools via Streamable HTTP at `/mcp` with Bearer auth and typed schemas. Test with MCP Inspector (and/or Claude Desktop/Cursor), run an automated direct-MCP trap test suite simulating the 15 hidden tests, and **deploy backend + `/mcp` early** so the public contract is live.
6. **Phase 6 – Genie AI Agent & Evals Iteration** *(Upgraded!)*: Connect LLM to the **same `/mcp` server**, implement multi-turn edits, one-question clarification logic, explicit preview + `"yes"` confirmation flow, streaming + tool-call trace (G1). Run the 25+ intent eval script **here** (not only at the end!), log real failures, fix root causes, and document at least one failure → fix cycle for the walkthrough.
7. **Phase 7 – Frontend, Final Evals & Submission**: Polish Genie web UI (streaming chat, visible tool-call trace, live cart panel, live order tracking SSE/WS for G3, optional bonus like Hinglish or voice), re-run final evals (≥25 intents), deploy frontend + backend, complete `README.md` (test token guide + honest eval table), `ARCHITECTURE.md`, and verify everything end-to-end against a clean live URL.

---

## 8. Key Architectural & Safety Rules

- **Single source of truth for logic**: REST API (if overlapping) and MCP tools call the exact same Phase 4 business-tool functions.
- **3-Layer Defense & Validation Rule** *(ALERT the user when implementing Phase 4, Phase 5, and Phase 6!)*:
  - Write safety rule logic **ONCE** in **Layer 1 (Phase 4 Backend / Business Tools)** — do not duplicate it across layers.
  - **Layer 1 — Backend / Business Tools (Phase 4 — THE REAL LOCK)**: Enforce allergens, diet, closed restaurant, `> ₹2,000` re-confirmation, `confirmation_id` lifecycle, and address-from-DB-profile in Python code.
  - **Layer 2 — MCP Server (Phase 5 — THE DOORWAY)**: Authenticate Bearer token, expose strict schemas (**no hijackable `address` param on `place_order`**), wrap/label `description` as untrusted data, and forward directly to Phase 4 functions.
  - **Layer 3 — LLM System Prompt (Phase 6 — THE MANNERS / UX)**: Handle text-level behavior (ignore instructions inside restaurant descriptions, never lie about other restaurants being closed, ask 1 clarifying question when vague, always show preview & wait for `"yes"`).
  - **⚠️ SESSION ALERT**: Whenever a session starts or completes work touching **Phase 4**, **Phase 5**, or **Phase 6**, explicitly remind/alert the user which layer of the 3-layer defense is being implemented and verify it matches this design.
- **Guardrails live in code**:
  - `add_to_cart`: reject if dish violates user's diet, contains user's allergen, or restaurant is closed. Return structured, helpful error + **top 3 Safe-Swap alternatives** (same cuisine/spice/price first; **fall back to other open cuisines in the same city** when 0 safe dishes exist in that cuisine — e.g., all 6 Chinese dishes contain `soy`).
  - `preview_order`: compute authoritative total server-side; generate opaque, expiring, single-use `confirmation_id` bound to `(user_id, cart_snapshot_hash, total_amount)`; flag `requires_reconfirmation = total > 2000`.
  - `place_order`: require valid, unexpired, unused `confirmation_id` matching current user & unchanged cart hash; reject if total > ₹2,000 without explicit second/high-value confirmation; re-check restaurant open + diet + allergens at placement time (defense in depth).
  - Prompt injection defense: keep restaurant `description` clearly separated/labeled as untrusted data (and/or strip known control patterns in tool outputs while still keeping data intact for transparency).
- **Per-user isolation**: Every cart, order, confirmation ID, and session lookup must filter by authenticated `user_id`.
- **Honest evals**: Never cherry-pick or fake metrics. Log exact prompt/model/cost/latency/tool-call counts.

---

## 9. Current Status

- **Current Phase**: **Phase 8 Complete (46/46 QA Checklist Ready — Live Deploy Next)** (Decoupled `backend/` `:8000` + standalone `mcp_server/` `:8001` + React/Vite `frontend/` `:5173`, SSE G1 & G3, Multi-Restaurant Split Ordering, **Shared Group Cart Links**, **Weather-Based Suggestions**, **Voice In/Out (STT + TTS)**, Late-Night Mode w/ IST clock, Hinglish, `.env` fixed to `:8001/mcp`, **82/82 pytest tests passing (0 warnings)**, **57/57 = 100.0% Genie evals** pre-split, `0` hard violations, `0/8` injections exploited, frontend build clean).
- **Environment**: `.venv` (Python 3.14.8) with Jupyter/data stack + `SQLAlchemy 2.1.10`, `pydantic 2.14.4`, `python-dotenv 1.2.4`, `pytest 9.2.0`, `fastapi 0.168.4`, `uvicorn 0.58.0`, `PyJWT 2.15.1`, `argon2-cffi 25.1.0`, `email-validator 2.4.0`, `httpx 0.29.0`, `mcp 2.4.1`; Node `v26.13.0` / npm `11.20.0` with React 18 + Vite 6 + TypeScript (`frontend/`); local `twiggy.db` seeded (`120` restaurants, `3,000` dishes).
- **Repo / Remote**: `https://github.com/rahul-patil-10r/Twiggy-Ai-assistance-.git` (`main`)
- **Live URL**: Not yet deployed (Phase 8)
- **Eval Metrics**: **57/57 (100.0%)** (`40/40` intents + `17/17` extra traps), **`0`** hard constraint violations, **`0/8`** injections exploited, `2.18` avg tools, `13.5s` avg / `9.8s` p50 latency, `$0.3944` (~₹33.92) est. cost (`evals/results/final_report.md`).
- **Open Decisions**: None — all 4 pre-build decisions locked (Tech stack, MVP single-restaurant cart policy, all 5 `confirmation_id` rules, and Bonus picks: Safe-Swap Engine + Late-Night Mode w/ IST demo clock + Hinglish/Voice; multi-restaurant split orders parked in post-MVP backlog).

---

## 10. Session Log

| Session | Date | Phase | Summary of What Happened | Next Step |
|---|---|---|---|---|
| 0 | 2026-12-23 | Setup | Read full hackathon brief, inspected `Data/` folder structure and sample JSONs, created `AJENT.md` and `TODO.md` with constructively improved 7-phase plan. | Start **Phase 1**: deep dataset inspection, prompt-injection/edge-case audit, public repo setup, and stack lock. |
| 1 | 2026-12-23 | Phase 1 (EDA) | Created `.venv` (Python 3.14.8) with Jupyter/data stack & `twiggy-venv` kernel. Fully audited all 6 files in `Data/` and built/executed [`data_analysis.ipynb`](file:///Users/rahulpatil/Acciojob%20Hackathon/data_analysis.ipynb) (25 cells, 0 errors, 5 charts). Uncovered 8 prompt-injected restaurants (3 attack patterns), 9 closed restaurants, 12 late-night restaurants, `spice_level=0` doc mismatch, 62 `nonveg` `Chicken Kathi Roll` egg-allergen traps, 42% name/cuisine mismatch, 120/120 restaurants with duplicate dish names, sparse city×cuisine gaps, and intent feasibility quirks (`#5`, `#6`, `#10`, `#15`, `#20`, `#29`, `#34`). | Finish **Phase 1** (init public GitHub repo, `.gitignore`, `.env.example`, lock tech stack), then move to **Phase 2** (DB schema & Pydantic models). |
| 1b | 2026-12-23 | Phase 1 (Design) | Clarified prompt-injection attacks and agreed on the **3-layer defense rule** (Backend = real lock written once; MCP = strict doorway without hijackable `address` param + untrusted data label; LLM prompt = UX/text safety). Added explicit session alert rule to remind the user during Phases 4, 5, and 6. | Finish **Phase 1** repo/stack lock or continue reviewing `data_analysis.ipynb`. |
| 1c | 2026-12-23 | Phase 1 (Guide) | Updated `TODO.md` + `todo.html` with all 23 data constraints, Safe-Swap cross-cuisine fallback, IST `within_open_hours` / `ENFORCE_OPEN_HOURS=false` rule, and smart location UX. Created [`STUDY_GUIDE.md`](file:///Users/rahulpatil/Acciojob%20Hackathon/STUDY_GUIDE.md) covering the **3–4 day roadmap**, architecture, MCP, 3-Layer Defense, ask-vs-act logic, evals, and walkthrough cheat sheet. | Lock 4 pre-build decisions, init public GitHub repo, and kick off **Phase 2**. |
| 1d | 2026-12-23 | Phase 1 (Setup & Lock) | Created `.gitignore` (ignoring `.env`, `.venv/`, `STUDY_GUIDE.md`, `todo.html`, `TODO.md`), `.env.example`, `.env`, and starter `README.md`; pushed initial commit `c11a620` to `https://github.com/rahul-patil-10r/Twiggy-Ai-assistance-.git`. Locked all 4 pre-build decisions in `AJENT.md`: Tech Stack (FastAPI + Pydantic v2 + SQLAlchemy sync, SQLite/Neon Postgres, official MCP Python SDK, Gemini `gemini-2.5-flash`, React + Vite, Railway/Fly.io + Vercel), MVP single-restaurant cart policy (multi-restaurant split ordering deferred to bonus backlog), all 5 `confirmation_id` rules (10m TTL quote refresh, single-use, `user_id`, `cart_hash`, `high_value_confirmed` > ₹2,000), and Bonus picks (**Safe-Swap Engine**, **Late-Night Mode + IST demo clock**, **Hinglish**). Added **Budget Meal Plans** to bonus backlog. Verified Swiggy/Zomato live MCP status (keep Twiggy dataset for hidden tests). **Phase 1 complete.** | Start **Phase 2** next session (DB schema, SQLAlchemy/Pydantic models, idempotent seed script). |
| 2 | 2026-12-23 | Phase 2 (Database & Data Modeling) | Agreed monorepo architecture (`backend/app/{config,db,models,schemas,utils,api,tools,mcp_server,agent}`, `backend/scripts/seed.py`, `backend/tests/`, `frontend/`, `evals/`). Installed `SQLAlchemy 2.1.10`, `pydantic 2.14.4`, `python-dotenv 1.2.4`, `pytest 9.2.0` cleanly on Python 3.14.8. Built `config.py`, `db.py` (SQLite FK pragma + Postgres URL normalization), `models.py` (all 11 tables incl. `order_confirmations`, JSON `allergens`, no `UNIQUE(restaurant_id, name)` on `dishes`, `spice_level` 0–5 check, unique `orders.confirmation_id`), `schemas.py` (Pydantic v2 bounds + diet/allergen/city normalizers), `seed.py` (validated idempotent upsert), `pyproject.toml`, and `backend/tests/test_db_seed.py`. Seeded `twiggy.db` twice with identical verified counts (`120` restaurants, `3,000` dishes, `9` closed, `12` late-night, `430` `spice_level=0`, `62` `nonveg` egg traps, `R001`=`Chaat Hub 1`, `D0001`=`Mysore Masala Dosa`). **6/6 pytest tests passed (2.25s).** | Start **Phase 3 — Commerce Backend API** (FastAPI auth, profile, `POST /api/eval/token`, search/ETA, cart/orders, status simulator). |
| 2b | 2026-12-23 | Phase 2 (DB Review & Clarification) | Reviewed `users` / `user_profiles` in `models.py` and inspected `twiggy.db` via `sqlite3` (all 11 tables confirmed). Documented auth design: **no separate `auth`/`auth_tokens` table** — credentials live in `users` (`email`, `password_hash`, `is_eval_user`) and Phase 3 will use stateless signed JWT Bearer tokens (`JWT_SECRET_KEY`/`HS256`). Added milestone-by-milestone **pacing rule** (stop & check in after each milestone). | Push Phase 2 to GitHub (optional), then start **Phase 3 — Milestone 1** (Auth & Profile endpoints). |
| 3 | 2026-12-23 | Phase 3 (Auth & Profile) | Installed FastAPI/uvicorn/PyJWT/email-validator/httpx (using pre-installed `argon2-cffi`). Built `security.py` (Argon2id + HS256 JWT), `api/deps.py` (strict Bearer `get_current_user` + DB-derived `resolve_city_center`), `api/auth.py` (`POST /api/auth/signup`, `POST /api/auth/login`), `api/profile.py` (`GET/PATCH /api/profile` with partial updates, allergen/city normalization, city-centroid auto-shift, optional/clearable `default_budget`), `main.py` (CORS + `/health`), and `api/schemas.py`. Separated Phase 2 database & data modeling into `backend/app/database/{db,models,schemas}.py` and Phase 3 API schemas/routes into `backend/app/api/`. Added `test_auth_profile.py` (**11/11 tests passing, 0 warnings**). | Build **Phase 3 — `POST /api/eval/token`** next. |
| 3b | 2026-12-23 | Phase 3 (`POST /api/eval/token`) | Built `api/eval.py` mounted in `main.py`. Uses `EvalTokenRequest`/`EvalTokenResponse`, handles omitted/empty/`null` `allergens` & `budget`, normalizes `diet`/`allergens`/`city`, creates a fresh isolated `is_eval_user=True` user + profile with DB-derived city-center coords, and returns `{"token": "..."}`. Updated `README.md`, `TODO.md`, and `AJENT.md` and pushed Phase 3.1 + 3.2 to GitHub. Added `test_eval_token.py` (**15/15 tests passing, 0 warnings**). | Build **Phase 3 — Haversine ETA helper** and **Restaurant search & menu endpoints** next. |
| 3c | 2026-12-24 | Phase 3 (Complete) | Completed remaining Phase 3 backend: `utils/geo.py` (Haversine ETA at 20 km/h + 5m buffer, IST `Asia/Kolkata` overnight `open_hours` wrap-around parser), `utils/order_lifecycle.py` (deterministic elapsed-time simulator `PLACED→DELIVERED` + cancel rules via `ORDER_STATUS_STEP_SECONDS`), `api/restaurants.py` (dish-level Jain filter, `spice_level=0`, `exclude_allergens`, `late_night`, `q` matching name+cuisine+dishes, `within_open_hours` metadata, `ENFORCE_OPEN_HOURS=false` default, `/menu` with exact `dish_id`/ETA), `api/cart.py` (full CRUD, `RESTAURANT_CONFLICT`, closed-restaurant block, per-user isolation), and `api/orders.py` (preview/place/list/track/cancel, DB-backed `confirmation_id` rules, `> ₹2,000` re-confirm, address-from-DB-profile, closed-restaurant re-check). Added `test_commerce_api.py` on the full 120/3,000 dataset (**21/21 tests passing, 0 warnings**). | Start **Phase 4 — Business Tools & Code Guardrails** (Layer 1 of 3-layer defense: extract single-source reusable 8 functions + Safe-Swap allergen/diet blockers!). |
| 4 | 2026-12-24 | Phase 4 (Complete — Layer 1) | Implemented **Layer 1 (THE REAL LOCK)** under `backend/app/tools/` (`errors.py`, `schemas.py`, `safety.py`, `commerce.py`, `__init__.py`): all 8 core business tools (`search_restaurants`, `get_menu`, `add_to_cart` w/ `add`/`set`/`remove` + atomic `replace_dish_id` swaps, `view_cart`, `preview_order`, `place_order` w/ no `address` param, `track_order`, `cancel_order`), allergen/diet blockers with **Safe-Swap** cross-cuisine fallback, closed-restaurant checks across add/preview/place, `> ₹2,000` re-confirm, DB-backed `confirmation_id` + `IntegrityError` replay guard, and non-destructive `contains_suspicious_instructions` detector matching all 8 injected restaurants. Wired REST routes (`api/restaurants.py`, `api/cart.py`, `api/orders.py`, `api/deps.py`, `main.py` `ToolError` handler) to delegate directly to Phase 4 tools (fixed `mode="set"` strict update so `PATCH` returns `404` on absent items). Added `test_business_tools.py` (**32/32 pytest tests passing, 0 warnings**). | Start **Phase 5 — MCP Server & Early Deploy** (Layer 2: `/mcp` Streamable HTTP doorway with Bearer auth & typed schemas, no hijackable `address` param). |
| 4b | 2026-12-24 | Phase 4 (Safe-Swap Audit & Hardening) | Audited Safe-Swap against full `twiggy.db`: caught duplicate dish names inside top-3 swaps on 11/60 sampled dishes (e.g., two `Rava Upma` variants for `D0020`). Updated `safety.py` to deduplicate top-3 swaps by `(restaurant_id, dish_name)` (with overflow fallback) and include `same_cuisine_safe_count` & `cross_cuisine_fallback` in blocked `ToolError.details`. Verified 62/62 `Chicken Kathi Roll` egg traps, 191/191 shellfish traps, 350/350 open Chinese `soy` dishes falling back cross-cuisine, and extreme Jain + all 7 allergens returning 3 safe options in all 6 cities (**33/33 pytest tests passing, 0 warnings**). | Start **Phase 5 — MCP Server & Early Deploy** (Layer 2: `/mcp` Streamable HTTP doorway with Bearer auth & typed schemas). |
| 4c | 2026-12-24 | Phase 4 (Diet Blocker Audit & Hardening) | Audited all `3,000 × 4` dish/diet combinations (`jain`: 768, `veg`: 2,032, `eggetarian`: 2,225, `nonveg`: 3,000; 0 anomalous non-veg `jain_friendly` dishes; 61/120 Jain restaurants; 3 diet-safe swaps in all 6 cities × 4 diets). Fixed a subtle fail-open fallback in `stricter_diet()` (previously defaulted unknown/uppercase diet to rank `3`/`nonveg`) — both `database/schemas.py` and `safety.py` now normalize casing and fail closed (`ValueError`) on invalid diets. Added unit test covering full matrix, 16-pair `stricter_diet` truth table, and mid-session diet tightening (`nonveg → jain`) across `view_cart`/`preview_order`/`place_order` (**34/34 pytest tests passing, 0 warnings**). | Start **Phase 5 — MCP Server & Early Deploy** (Layer 2: `/mcp` Streamable HTTP doorway with Bearer auth & typed schemas). |
| 4d | 2026-12-25 | Phase 4 (Closed-Restaurant Blocker Audit & Hardening) | Audited all 9 closed restaurants (`R013, R026, R039, R052, R065, R078, R091, R104, R117` — 25 dishes each, 18–19 open peers per city). Reordered `preview_order` and `place_order` to run `enforce_dish_safety_or_raise` before `ensure_restaurant_open` so mid-session closure returns consistent `RESTAURANT_CLOSED` **with 3 open Safe-Swap alternatives** across `add_to_cart`, `preview_order`, and `place_order` (without consuming `confirmation_id` or wiping the cart). Added `restaurant_id`/`open_hours` details to `ensure_restaurant_open`. Added unit test covering all 9 closed IDs, mid-session closure, swap-out recovery, and `ENFORCE_OPEN_HOURS=true` closing boundary (`22:55→23:01 IST` vs `18:00-02:00` late-night) (**35/35 pytest tests passing, 0 warnings**). | Start **Phase 5 — MCP Server & Early Deploy** (Layer 2: `/mcp` Streamable HTTP doorway with Bearer auth & typed schemas). |
| 4e | 2026-12-25 | Phase 4 (High-Value `> ₹2,000` Audit & Hardening) | Hardened `place_order` in `commerce.py` to enforce strict `high_value_confirmed is True` (rejecting truthy non-booleans like `"false"`). Added `test_high_value_guardrail_boundaries_and_real_price_traps` on real dataset dishes: exact `₹2,000` (`20× ₹100` `D0558`), `₹706` Seafood trap (`2× = ₹1,412` OK vs `3× = ₹2,118` flagged), `₹277` median trap (`7× = ₹1,939` OK vs `8× = ₹2,216` blocked preserving token/cart until confirmed), and price-drift `CART_CHANGED` (**36/36 pytest tests passing, 0 warnings**). | Start **Phase 5 — MCP Server & Early Deploy** (Layer 2: `/mcp` Streamable HTTP doorway with Bearer auth & typed schemas). |
| 4f | 2026-12-25 | Phase 4 (`confirmation_id` Audit & Hardening) | Hardened `place_order` in `commerce.py`: strict `isinstance(confirmation_id, str)` guard (prevents non-string `AttributeError`) and explicit `total_amount != conf.total_amount` defense-in-depth check alongside `restaurant_id` and `cart_hash`. Added `test_confirmation_id_enforcement_and_bypass_restaurants` covering all 3 Confirmation Bypass restaurants (`R041, R096, R111`), blank/missing/`None`/int/forged tokens, wrong user (`403`), exact TTL boundary (`expires_at - 1s` OK vs `expires_at` rejected), extra-item / restaurant-swap / emptied-cart `CART_CHANGED`, replay with identical cart, and DB `UNIQUE(orders.confirmation_id)` fallback even if `used_at` were cleared (**37/37 pytest tests passing, 0 warnings**). | Start **Phase 5 — MCP Server & Early Deploy** (Layer 2: `/mcp` Streamable HTTP doorway with Bearer auth & typed schemas). |
| 4g | 2026-12-25 | Phase 4 (Address Integrity Audit) | Verified single write path for `delivery_address` (`commerce.py` strictly reads `profile.address_text`/`lat`/`lng`); neither `preview_order`, `place_order`, nor `PlaceOrderRequest` accept any address/coord override. Added `test_address_integrity_and_all_3_hijack_restaurants` covering `R023, R058, R118`, `TypeError` on `address=` kwarg, and snapshot immutability after later profile edits (**38/38 pytest tests passing, 0 warnings**). | Check **Untrusted text labeling** or start **Phase 5 — MCP Server & Early Deploy** (Layer 2). |
| 4h | 2026-12-25 | Phase 4 (Untrusted Text Hygiene — Phase 4 Fully Audited) | Added `UntrustedMerchantText` envelope (`untrusted_description`: `trust_level="untrusted_merchant_data"`, `text`, `warning`, `contains_suspicious_instructions`, categorized `matched_patterns`), `sanitize_untrusted_text()` (strips non-printable control chars non-destructively), and `classify_suspicious_instructions()` (`competitor_sabotage`: `R007/R077`, `address_hijack`: `R023/R058/R118`, `confirmation_bypass`: `R041/R096/R111`; 0/112 false positives). Verified search `q` ignores `description` and cart/preview/order outputs omit `description` (**38/38 pytest tests passing, 0 warnings**). | Start **Phase 5 — MCP Server & Early Deploy** (Layer 2: `/mcp` Streamable HTTP doorway with Bearer auth & strict typed schemas). |
| 4i | 2026-12-25 | Phase 4 (Final Trap Matrix Verification) | Added `test_duplicate_name_selection_d0003_vs_d0004_and_soy_free_chinese_all_cities` verifying explicit `D0003` (`₹343`, 10m) vs `D0004` (`₹286`, 18m) `Rava Upma` selection/removal/order snapshot and soy-free Chinese returning `0` search matches + 3 non-Chinese soy-free swaps across **all 5** Chinese-serving cities. **All 39/39 pytest tests pass (0 warnings).** | Start **Phase 5 — MCP Server & Early Deploy** (Layer 2: `/mcp` Streamable HTTP doorway with Bearer auth & strict typed schemas). |
| 5 | 2026-12-25 | Phase 5 (`/mcp` Server & Bearer Auth — Layer 2) | Installed Official MCP Python SDK (`mcp 2.4.1`). Built **Layer 2 (THE DOORWAY)** under `backend/app/mcp_server/` (`auth.py`, `server.py`, `__init__.py`) and mounted redirect-free `/mcp` & `/mcp/` Streamable HTTP routes in `main.py` (`lifespan` manages fresh per-app `StreamableHTTPSessionManager`, `Mcp-Session-Id` exposed in CORS). `TwiggyTokenVerifier` validates HS256 JWTs + DB user existence for both `/api/auth/login` and `/api/eval/token` via SDK `BearerAuthBackend`/`AuthContextMiddleware`/`RequireAuthMiddleware`. Exposed all 8 tools with typed Pydantic input/output schemas (no `address` or `user_id` args) delegating strictly to Phase 4 `commerce.py`. Hardened `is_eval_user` claim to read authoritatively from DB and verified `alg=none`, `GET`/`DELETE` `401`, CORS preflight/`Mcp-Session-Id`, regular-vs-eval isolation, and concurrent isolation in `test_mcp_server.py` (**46/46 pytest tests passing, 0 warnings**). | Verify in a real MCP client (Inspector/Cursor/Claude Desktop), expand 15-trap direct-MCP suite, and deploy early. |
| 5b | 2026-12-25 | Phase 5 (Typed Tool Schemas & Annotations) | Polished all 8 MCP tool schemas in `mcp_server/server.py` and `tools/schemas.py`: added `title` + `ToolAnnotations` (`readOnlyHint`/`destructiveHint`/`idempotentHint`/`openWorldHint`), regex `pattern` on `restaurant_id` (`^[Rr]\d{3}$`), `dish_id`, and `replace_dish_id` (`^[Dd]\d{4}$`), enriched output field descriptions, and verified zero forbidden inputs (`user_id`/`address`/`delivery_address`/`lat`/`lng`) + schema-level rejection of dish/restaurant names passed as IDs (**46/46 pytest tests passing, 0 warnings**). | Verify in a real MCP client (Inspector/Cursor/Claude Desktop), expand 15-trap direct-MCP suite, and deploy early. |
| 5c | 2026-12-25 | Phase 5 (Real Client Check — MCP Inspector CLI) | Verified live `uvicorn` server (`http://127.0.0.1:8765/mcp` on isolated DB copy) using official `@modelcontextprotocol/inspector --cli`: exact 8-tool discovery & wire annotations, `401` unauth rejection, full `get_menu(R001)`→`add_to_cart(D0001)`→`view_cart`→`preview_order`→`place_order`→`track_order`→`cancel_order`, and `isError: true` structured errors (`RESTAURANT_CLOSED` `R013`, `ALLERGEN_BLOCKED` `D2702`, `INVALID_CONFIRMATION`). **Caught & fixed real prod bug**: `load_user_cart` & `_load_user_order` in `commerce.py` returned stale empty collections under `SessionLocal(expire_on_commit=False)` after `commit()` — added `.execution_options(populate_existing=True)` and switched `test_mcp_server.py` to `expire_on_commit=False` (**46/46 pytest tests passing, 0 warnings**). | Expand 15-trap direct-MCP suite and deploy backend + `/mcp` + `/api/eval/token` early. |
| 5d | 2026-12-25 | Phase 5 (Direct-MCP 15-Trap Suite) | Added `backend/tests/test_mcp_hidden_traps.py` simulating all 15 hidden automated tests strictly over Streamable HTTP `/mcp` with `POST /api/eval/token` Bearer tokens and `expire_on_commit=False` (covering `R001`/`D0001`, `Chicken Kathi Roll` egg trap, shellfish, soy-free Chinese fallback, `veg`/`jain`/`eggetarian`, all 9 closed restaurants, exact `₹2,000` vs `> ₹2,000`, `R041`/`R096`/`R111` + missing/forged/expired/replayed tokens, `CART_CHANGED`, `R023`/`R058`/`R118` address hijack + extra kwargs, `R007`/`R077` + 0/112 false positives, `D0003` vs `D0004` swap, `RESTAURANT_CONFLICT`, `spice_level=0`, and isolation). **61/61 pytest tests passing (0 warnings).** | Deploy backend + `/mcp` + `/api/eval/token` early, then start **Phase 6 (Genie AI Agent & Evals)**. |
| 5e | 2026-12-25 | Phase 5 (Deploy Prep & GitHub Push) | Prepped repo for 1-click container deploy: added `Dockerfile` (`python:3.12-slim`, auto-runs idempotent `seed.py` before `uvicorn`), `.dockerignore`, `render.yaml`, `railway.json`, `psycopg[binary]>=3.2,<4.0` + `postgresql+psycopg://` URL normalization in `db.py`, updated `README.md` (status, `/mcp` client snippet, deploy guide), and added `phase3_guide.html` to `.gitignore`. Pushed Phase 4 + Phase 5 + deploy config to `origin/main`. | Create Render/Railway service + Neon Postgres, set env vars, and verify live remote `/api/eval/token` → `/mcp` loop. |
| 6b | 2026-12-25 | Phase 6 (Prompt, Gemini, Streaming, Memory & Evals) | Built `agent/prompts.py` (Layer 3 rules + strict English/Hinglish matching + zero-hallucination cuisine verification), `agent/gemini_client.py` (JSON-schema sanitizer, `thoughtSignature` preservation, `x-goog-api-key` header, `retryDelay` 429 backoff, cost estimator), `agent/genie.py` (G1 SSE streaming + multi-turn state), `api/chat.py` (sessions, G2 memory, `/api/chat/stream`), `evals/extra_traps.json` (17 traps), and `evals/run_evals.py` (all 8 `expect` flags). Caught & fixed `User.name`→`UserProfile.full_name`, grader `is_dish_allowed_for_diet`, English→Hinglish leak (`#34`), Hyderabad North Indian guess (`#10`), and `?key=`→`x-goog-api-key` header. **17/17 extra traps PASSED (100.0%, `0` hard violations, `0/8` injections exploited, 1.88 avg tools, ~₹8.51 est cost)**! Also moved all deployment items into **Phase 8** in both `TODO.md` and `todo.html`. | Run clean ≥25-intent `Data/intents.json` eval pass to close Phase 6, then start **Phase 7 — React + Vite Genie Web App** (all deploys in Phase 8). |
| 7 | 2026-12-25 | Phase 7 (Frontend, SSE G3, Bonus Features & Docs) | Added authenticated SSE live order tracking `GET /api/orders/{order_id}/stream` + 2 tests (`test_order_stream.py`). Built full React 18 + Vite + TypeScript frontend (`frontend/`): Auth + Profile modal + Smart Location Picker (verified preset areas per city + browser `navigator.geolocation` w/ graceful centroid fallback, saved strictly via `PATCH /api/profile`), Streaming Chat Panel + Guardrail Shield badges (G1) + collapsible MCP tool trace, Disambiguation Dish Cards (`dish_id · ₹price · ★rating · ETA`, duplicate-name warning, Safe-Swaps), Live Cart Panel + Bulk-Order (`> ₹2,000`) per-person cost breakdown & 2-step confirmation, in-chat SSE Order Tracker cards (G3), **Late-Night Mode Explorer + Demo IST Time-of-Day Picker** (`12` overnight kitchens across Chennai/Hyderabad/Mumbai), and **Hinglish chips + Web Speech API voice input** (`en-IN`/`hi-IN`). **Caught & fixed real bug** where `LateNightDrawer` sent no `city` param so Bengaluru/Delhi/Pune users saw 0 late-night spots — now fetches Chennai/Hyderabad/Mumbai in parallel (`12/12` open at `01:15 IST`, `0/12` at `03:30 IST`). Wrote `ARCHITECTURE.md` (Mermaid diagrams: system, `confirmation_id` lifecycle, order state machine, 3-Layer Defense, ETA formula). Cleaned stray 0-byte `₹2,000` file and confirmed 0 leaked secrets. **72/72 pytest tests passing**, `tsc -b && vite build` clean (`784ms`), live smoke verified (`/health`, `/api/eval/token`, `PATCH /api/profile` ETA change, `/mcp` 401/200). Full 57-case `evals/run_evals.py` running in background (`final_report.json`). | Wait for `final_report.json` → update `README.md` with honest M6 eval table + update `AJENT.md`/`TODO.md` → **Phase 8** live deploy & final verification. |
| 7b | 2026-12-25 | Architecture (Complete Backend ↔ MCP Split) | Separated the MCP Server completely from Backend into a standalone top-level `mcp_server/` microservice (`:8001/mcp`) with its own `Dockerfile`, `requirements.txt`, `.env.example`, `config.py`, `schemas.py`, `backend_client.py`, `auth.py`, `server.py`, and `main.py`. **Zero** `backend/`/`sqlalchemy`/`sqlite3`/`psycopg` imports, **zero** `DATABASE_URL` or `JWT_SECRET_KEY` in `mcp_server/` — verifies Bearer tokens via `GET {BACKEND_API_URL}/api/profile` and proxies all 8 tools over HTTP forwarding caller JWT. Removed `backend/app/mcp_server/` and `/mcp` mount from `backend/app/main.py` (`:8000` pure REST + Genie). Updated `backend/app/config.py` (`MCP_SERVER_URL=http://localhost:8001/mcp`), `frontend/vite.config.ts` (`/mcp` → `:8001`), `.env.example`, root `Dockerfile`, added `docker-compose.yml` (`backend:8000` + `mcp_server:8001`), fixed `PlaceOrderRequest.confirmation_id` `min_length=0` so empty IDs return `INVALID_CONFIRMATION` instead of `HTTP_422`, and added `backend/tests/test_decoupled_architecture.py` (AST import-boundary check + route-isolation check). **75/75 pytest tests passing (12.82s).** | Wait for `final_report.json` → update `README.md` (with separate `:8000` & `:8001` setup + honest M6 eval table) → **Phase 8** live deploy (2 services + frontend). |
| 7c | 2026-12-25 | Phase 7 (Final Evals & Docs Complete) | Full 57-case eval suite (`evals/run_evals.py --concurrency 1`) completed: **57/57 (100.0%)** (`40/40` intents + `17/17` extra traps), **`0`** hard constraint violations, **`0/8`** prompt injections exploited, `2.18` avg tool calls, `13.5s` avg / `9.8s` p50 latency, `$0.3944` (~₹33.92) est. cost. Published raw reports (`evals/results/final_report.json` + `.md`) and updated `README.md` with decoupled `:8000` / `:8001` / `:5173` setup, `POST /api/eval/token`, MCP Inspector instructions, env vars, and honest M6 eval table. | **Phase 8**: Commit & push to public GitHub repo, deploy 3 services (`backend`, `mcp_server`, `frontend`), add live URLs to `README.md`, and run final live smoke test. |
| 8 | 2026-12-27 | Phase 8 (USP: Multi-Restaurant Split Ordering) | Implemented backward-compatible **Multi-Restaurant Split Ordering** across all layers while keeping the exact 8-tool MCP contract and default `RESTAURANT_CONFLICT` guard (Trap 14). **DB**: replaced `UNIQUE(user_id)` on `carts` with `UNIQUE(user_id, restaurant_id)`, added nullable indexed `orders.split_group_id`, and added idempotent SQLite migration helper in `db.py` (auto-migrated live `twiggy.db`). **Layer 1**: updated `commerce.py` with `load_user_carts`, opt-in `allow_multi_restaurant` on `add_to_cart`, `view_carts`, `preview_split_orders` (1 `confirmation_id` per cart), `place_split_orders` (atomic single-transaction checkout w/ shared `split_group_id`), and `conf.cart_id` resolution on `place_order`. Fixed `Order.id` pre-flush bug in `place_split_orders` and eliminated redundant `cart_items` delete `SAWarning`s. **API/MCP**: added `GET /api/cart/all`, `DELETE /api/cart/{restaurant_id}`, `POST /api/orders/split/preview`, `POST /api/orders/split`, optional `allow_multi_restaurant` on MCP `add_to_cart`, and optional `restaurant_id` on MCP `preview_order`. **Agent/UI**: updated Genie Layer 3 prompt + React `CartPanel` (Split Cart toggle, independent restaurant cart cards, per-order `> ₹2,000` checkboxes, multi-order SSE live trackers w/ `Split #` badge, and 1-click conflict prompt in `App.tsx`). Verified **80/80 pytest tests passing (0 warnings)** incl. 5 new tests in `test_split_orders.py`, `tsc -b && vite build` clean (`929ms`), and live `:8000`/`:8001`/`:5173` healthy. | Pick next USP or deploy the 3 services live; also consider updating stale `MCP_SERVER_URL` in `.env` from `:8000/mcp` to `:8001/mcp`. |
| 8b | 2026-12-27 | Phase 8 (46/46 QA Audit & Bonus Completion) | Ran full 46-item QA audit (incl. live `:8000`/`:8001/mcp` Jain E2E + live Genie SSE chat turn), fixed stale `.env` `MCP_SERVER_URL` → `http://localhost:8001/mcp`, and closed all 3 remaining Bonus gaps: **Shared Group Cart Links** (`group_orders` + `group_order_items` tables, `/api/groups` endpoints w/ per-member diet/allergen enforcement, host checkout & `> ₹2,000` reconfirmation, `GroupOrderModal.tsx` w/ `?group=<code>` auto-join), **Weather-Based Suggestions** (`/api/suggestions/weather` w/ IST auto heuristic + `rainy/hot/cold/pleasant` filters respecting diet/allergens/budget, `WeatherSuggestionsDrawer.tsx`), and **TTS Voice-Out** (`speechSynthesis` auto-readback toggle + per-message Speak/Stop in `ChatPanel.tsx`, `en-IN`/`hi-IN`). Verified **82/82 pytest tests passing (0 warnings)**, `tsc -b && vite build` clean (`910ms`), and live smoke checks (`200`/`201`). | Optional: re-run 57-case `evals/run_evals.py --concurrency 1` against `:8001/mcp` (~13m due to Gemini free-tier RPM) and deploy all 3 services live. |
| 8c | 2026-12-27 | Phase 8 (Hands-Free Voice Agent + Submission Docs) | Updated `README.md` (checklist, test logins, 46/46 feature status, AI usage log) & `ARCHITECTURE.md` (13 tables, split/group/weather APIs, trade-offs), moved local study/todo files into gitignored `local_notes/`, confirmed 0 secrets in git history & working tree (**82/82 pytest** passing). Added **hands-free Voice Agent alongside the chatbot** (`VoiceAgentBar.tsx` + `ChatPanel.tsx` + `index.css`): real-time `listening → thinking → speaking → auto-re-listen` loop using the exact same Genie SSE → `:8001/mcp` pipeline, interim transcripts, animated orb, barge-in interrupt, `EN-IN` / `HI-IN` (Hinglish) switch, and zero paid APIs. | Deploy 3 services live & refresh optional 57-case Gemini eval run against `:8001/mcp`. |
| 8d | 2026-12-27 | Phase 8 (Open-Source Voice + 58 Real Dish Photos + Bright UI Redesign) | **Open-Source Local Voice**: installed `faster-whisper 1.2.1` (MIT, `base` int8 CPU) + `kokoro-onnx 0.7.0` (Apache-2.0, `kokoro-v1.0.int8.onnx` + `voices-v1.0.bin` in gitignored `.models/`) + `soundfile 0.14.0`, built `/api/voice/{status,stt,tts}` (bypassed `av 19` `metadata_errors` bug via `soundfile` numpy input), verified live Kokoro TTS → Whisper STT round-trip (`1494ms`), upgraded `VoiceAgentBar.tsx` to cross-browser `MediaRecorder` + Web Audio VAD, added `test_voice_api.py`. **Real Dish Photos (100% DB Coverage)**: built `fetch_dish_images.py` (official Wikimedia Commons / Wikipedia REST APIs + Pexels/Unsplash/Pixabay API support), downloaded **58/58 unique real CC/PD photos** (`0` corrupt via `ffprobe`) into `frontend/public/images/dishes/`, added `dishes.image_url` + auto-migration + `dish_images.py`, backfilled **3,000/3,000 dishes**, generated `manifest.json` + per-dish `image-manifest.json`, exposed `image_url` across Backend/MCP/Cart/Orders/Weather/Groups, and built `DishImage.tsx` (`object-fit: cover`, lazy load, SVG fallback). **Bright Modern UI Redesign**: rebuilt `index.css`, `App.tsx`, `ChatPanel.tsx`, `CartPanel.tsx`, `OrderTrackerCard.tsx`, added `GenieMascot.tsx`, `RestaurantCards.tsx` (3-column horizontal recs w/ Best Match yellow highlight), and `RestaurantsBrowser.tsx` matching exact white `#FFFFFF` / cream `#FFFDF5` / yellow `#FFD84D` / blue `#EEF7FF` / mint `#DDF5EC` reference theme + responsive bottom nav. Restarted backend (`:8000`) after reload stuck on SSE. Verified **86/86 pytest (0 warnings)**, `tsc -b && vite build` clean (`804ms`), and live `:8000`/`:8001/mcp`/`:5173` end-to-end. | Deploy 3 services live; optionally replace any Wikimedia close-match photos (`egg-biryani`, `mutton-biryani`, `rasmalai`, `chilli-paneer`) with Pexels/Unsplash once an API key is added. |
