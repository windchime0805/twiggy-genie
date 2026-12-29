# Twiggy Genie

Order food from any AI assistant over MCP. India AI Open, Round 2.

**Status: Local demo verified; hosted frontend reachable.** REST and MCP commerce tools remain available, with an authenticated Genie API and React client. Deterministic backend integration, frontend checks, and the local Edge browser flow pass. Live Gemini generation and authenticated production commerce remain unverified.

## Project overview

Twiggy Genie helps diners discover restaurants and dishes, manage a cart, and place an order only after
reviewing a preview and explicitly confirming. The demo uses real local catalogue and commerce services;
its command interpreter is deterministic and is not presented as live Gemini.

**Technology:** React, TypeScript, Vite, FastAPI, Python, MCP, SQLAlchemy, PostgreSQL, and an optional Google Gemini provider.

## Architecture

```mermaid
flowchart LR
    U[ diner ] --> W[React web app]
    W -->|authenticated /api requests| G[FastAPI Genie API]
    G --> A[Genie agent and confirmation gate]
    A --> L[Gemini or explicitly enabled local demo]
    A --> C[MCP client]
    C --> M[Authenticated MCP tools]
    M --> S[Catalog, cart, and order services]
    S --> P[(PostgreSQL)]
```

| Submission link | Status |
|---|---|
| GitHub | [windchime0805/twiggy-genie](https://github.com/windchime0805/twiggy-genie) |
| Vercel frontend | [twiggy-genie-windchime0805.vercel.app](https://twiggy-genie-windchime0805.vercel.app/) returns the app; `/api` requests reach Render |
| Render health endpoint | [`/healthz`](https://twiggy-genie-nzwe.onrender.com/healthz) returned `ok`; [`/readyz`](https://twiggy-genie-nzwe.onrender.com/readyz) returned `ok`, `restaurants=0`, `dishes=0` |

## Local setup
Needs Python 3.12 and PostgreSQL (or a Neon database).

    cd backend
    python -m venv .venv
    source .venv/bin/activate          # Windows: .venv\Scripts\activate
    pip install -r requirements.txt
    cp ../.env.example .env            # then fill it in
    alembic upgrade head
    python -m scripts.seed --plan      # read-only preview of inserts and skipped ids
    python -m scripts.seed             # inserts missing ids only; never updates existing rows
    uvicorn app.main:create_app --factory --reload

For local work, use the loopback-only disposable PostgreSQL test instance described in
`PHASE4_INTEGRATION_VERIFICATION.md`; never use a production database for development or tests.

## Frontend

The React + TypeScript + Vite client lives in `frontend/`. It uses the backend's bearer-token auth,
Genie conversation endpoints, and cart endpoints. The development server proxies `/api` to
`http://127.0.0.1:8000`; no CORS change is needed for local development. For a separate frontend host,
set `VITE_API_BASE_URL` to the intended API origin and configure that backend's CORS policy deliberately.

    cd frontend
    npm ci
    npm run dev

Open `http://127.0.0.1:5173`. The frontend build and checks are:

    npm run typecheck
    npm run lint
    npm test
    npm run build

The browser keeps the JWT in `sessionStorage`, so it is scoped to the active tab session. The client never
calls Gemini, MCP, or the direct order-placement endpoint. An order preview is followed by a separate
explicit confirmation message to the authenticated Genie API.

### Interactive local demo mode

For a no-key local demo, set these **server-side** values in `backend/.env`:

    LLM_PROVIDER=demo
    DEMO_MODE_ENABLED=true
    MCP_BASE_URL=http://127.0.0.1:8000/mcp

Keep `DATABASE_URL` pointed at the dedicated local PostgreSQL database and set a local `JWT_SECRET`.
The provider factory enables this mode only when the demo flag is explicit, the MCP endpoint is loopback,
and `RENDER_EXTERNAL_URL` is absent. Otherwise Genie reports the provider as unavailable. It never falls
back from Gemini after a provider error. The UI labels this command-based implementation “LOCAL DEMO ·
deterministic”. It is not a general-purpose LLM and obtains restaurant, menu, cart, preview, and order
facts from the authenticated MCP tools.

The supported command flow is: find/filter restaurants; open a selected restaurant's menu; add a menu item;
view or adjust the cart; request an order preview; explicitly confirm with “yes, place it”; then track or
clearly cancel that confirmed order. For a total budget follow-up, say whether the amount is per dish or for
the whole order. Unsupported requests receive a short explanation. `place_order` is never a model-visible
tool; the backend confirmation gate is unchanged.

To use real Gemini instead, set `LLM_PROVIDER=gemini`, `GEMINI_API_KEY`, and `GEMINI_MODEL` on the backend
only, and leave `DEMO_MODE_ENABLED=false`. A Gemini failure returns an error and does not switch providers.

### Browser end-to-end checks

With the existing PostgreSQL container running and the local backend configured for demo mode, start the
backend and Vite frontend in separate terminals. The browser test uses a locally installed Edge/Chrome
executable, a disposable signup, and deletes that user afterward. Keep the test process pointed at the
same isolated local database; never point it to Neon.

    cd frontend
    npm run e2e

The test saves sanitized screenshots under `screenshots/interactive-demo/`. It uses an installed
Chromium-based browser executable, so a Playwright browser download is unnecessary.
For PowerShell, set `DATABASE_URL` to the same disposable local `twiggy_genie_test` database used by the
backend, `TWIGGY_BACKEND_PYTHON` to `backend\.venv\Scripts\python.exe`, and
`PLAYWRIGHT_CHROMIUM_EXECUTABLE` to an installed Edge or Chrome executable before `npm run e2e`.

## Environment variables

See `.env.example`. Required for the app: `DATABASE_URL`, `JWT_SECRET`. `JWT_TTL_HOURS`,
`MCP_ALLOWED_HOSTS`, and `ORDER_STEP_SECONDS` are optional. Genie uses `GENIE_ENABLED` (default `true`),
`LLM_PROVIDER`, `GEMINI_API_KEY`, `GEMINI_MODEL`, `LLM_TIMEOUT_SECONDS`, and the three `GENIE_MAX_*`
limits. `GEMINI_API_KEY` and `GEMINI_MODEL` are required when `LLM_PROVIDER=gemini`; the code does not
contact Gemini during startup. `MCP_BASE_URL` is optional on Render, where `RENDER_EXTERNAL_URL` is used;
locally, set it to the app's `/mcp` URL. `TEST_DATABASE_URL` is for tests only.

## Tests
Database tests require a dedicated local PostgreSQL database named exactly `twiggy_genie_test`; the suite
drops and rebuilds its schema. The harness rejects remote hosts and differently named databases before any
migration runs. Set `TEST_DATABASE_URL` to that local database, then run:

    python -m pytest -q

## Get an evaluation token

    curl -X POST http://localhost:8000/api/eval/token -H "Content-Type: application/json" \
      -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'

Returns `{"token": "..."}`, valid for 24 hours. Each call creates a new user.

## Commerce API
All routes need `Authorization: Bearer <token>`. Interactive docs are at `/docs`.

| Route | Purpose |
|---|---|
| `GET /api/restaurants` | query, cuisine, diet, max_price, min_rating, max_eta, min_spice, max_spice, exclude_allergens |
| `GET /api/restaurants/{id}/menu` | Safe dishes only |
| `GET /api/cart`, `POST /api/cart/items` | View; signed quantity change |
| `PUT` / `DELETE /api/cart/items/{dish_id}` | Set quantity; remove |
| `POST /api/orders/preview` | Returns `confirmation_id`, valid 10 minutes |
| `POST /api/orders` | Place with `confirmation_id` |
| `GET /api/orders/{id}`, `POST /api/orders/{id}/cancel` | Track; cancel in PLACED or ACCEPTED |

Each order status lasts `ORDER_STEP_SECONDS` (default 60).

## Conversational Genie

Configure `LLM_PROVIDER=gemini`, `GEMINI_API_KEY`, and `GEMINI_MODEL` to enable the Gemini-backed assistant.
Verify that the configured model is available to the key with Google's model-list API before relying on it. The
agent calls the existing authenticated MCP server with the caller's bearer token and persists conversations by
user. Set `GENIE_ENABLED=false` to disable chat. In Render, `MCP_BASE_URL` can be left empty; the app uses its
`RENDER_EXTERNAL_URL` and `/mcp`. Locally, set `MCP_BASE_URL=http://localhost:8000/mcp`.

| Route | Purpose |
|---|---|
| Method | Endpoint | Auth | Request | Response | Stream |
|---|---|---|---|---|---|
| POST | `/api/genie/chat` | Bearer | `{"message":"...","conversation_id":"<optional UUID>"}` | `GenieChatResponse` JSON | No |
| POST | `/api/genie/conversations` | Bearer | None | `GenieConversationSummary` JSON | No |
| GET | `/api/genie/conversations` | Bearer | None | List of summaries | No |
| GET | `/api/genie/conversations/{conversation_id}` | Bearer | UUID path | Detail with up to 100 user/assistant messages | No |
| DELETE | `/api/genie/conversations/{conversation_id}` | Bearer | UUID path | `204 No Content` | No |

Chat returns `401` for missing/invalid auth, `404` for an unowned or missing conversation, `422` for an invalid
body, and `503` when the configured MCP service cannot be prepared or reached. Provider outages are returned as
a `200` `GenieChatResponse` with `status="provider_unavailable"`.

The chat tool set is allowlisted and schema-validated. `place_order` is excluded from Gemini's visible tool list;
the deterministic backend gate invokes it only after a current preview and exact confirmation phrase from a later
user message. Diet, allergen, and catalog constraints are passed to the existing commerce services. A profile or
catalog property with incomplete ingredient data is not presented as verified.

### Safe local verification

Database-independent Phase 4 tests use the fake provider and a fake MCP boundary while exercising the real agent
loop. Run them without a database from `backend/`:

    python -m pytest -p no:cacheprovider -vv tests/test_genie_unit.py tests/test_genie_agent_unit.py

The complete Phase 1-4 suite also runs migration and commerce tests; use only local PostgreSQL database
`twiggy_genie_test` through `TEST_DATABASE_URL`. The test fixture refuses remote hosts and all other database
names before Alembic can drop or create tables. Never point it at `DATABASE_URL` or a production Neon branch.

`FakeLLMProvider` is available from `app.llm.fake` and is injected when constructing `GenieAgent` in tests. It
does not make a Gemini call. Chat is currently non-streaming. A configured Gemini key is required for a real
provider smoke test; no real Gemini request is part of the local test suite.

### Migration procedure

The migration is `0002` after `0001`. In a controlled production change, take the normal database backup, set the
service's intended `DATABASE_URL`, and run `alembic upgrade head` from `backend/` before accepting traffic on the
new schema. This verification did not run that command against production.

## Connect an MCP client
Endpoint: `/mcp` (Streamable HTTP, `Authorization: Bearer <token>`).

Tools: `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`,
`place_order`, `track_order`, `cancel_order`. A refused action returns `isError: true` with
`[code] message`, for example `[cart_changed] ...`. A missing or bad token gets HTTP 401.

Check all eight with MCP Inspector (needs Node.js; places and cancels a test order):

    python -m scripts.inspector_check http://localhost:8000

A single call by hand:

    npx @modelcontextprotocol/inspector@2.21.0 --cli http://localhost:8000/mcp --transport http \
      --header "Authorization: Bearer <token>" --method tools/list

## MCP tool contracts
| Tool | Input (? = optional) | Output |
|---|---|---|
| `search_restaurants` | query?, cuisine?, diet?, max_price?, min_rating?, max_eta?, min_spice?, max_spice?, exclude_allergens?, limit? (1-20) | `restaurants[]` with id, name, cuisine, rating, eta_minutes, matching_dishes, top_dishes |
| `get_menu` | restaurant_id, max_price?, min_spice?, max_spice?, exclude_allergens? | restaurant, `dishes[]`, hidden_unsafe_dishes |
| `add_to_cart` | dish_id, quantity? (signed change, default 1) | restaurant_id, `items[]`, total, warnings |
| `view_cart` | none | same as above |
| `preview_order` | none | confirmation_id, expires_at, items, total, eta_minutes, address, over_budget, needs_second_confirmation, warnings |
| `place_order` | confirmation_id | order_id, status, items, total, eta_minutes, address, placed_at, cancelled_at, can_cancel, timeline |
| `track_order` | order_id | same as `place_order` |
| `cancel_order` | order_id | same as `place_order`, status `CANCELLED` |

The exact JSON schemas come from `tools/list`.

### Examples (captured from a local run; long lists and fields trimmed)
    add_to_cart {"dish_id":"D0001"}
    -> {"restaurant_id":"R001","items":[{"dish_id":"D0001","name":"Mysore Masala Dosa","unit_price":343,"quantity":1}],"total":343,"warnings":[]}

    preview_order {}
    -> {"confirmation_id":"<id>","total":343,"eta_minutes":37,"over_budget":false,"needs_second_confirmation":false, ...}

    place_order {"confirmation_id":"<id>"}
    -> {"order_id":"<uuid>","status":"PLACED","total":343,"can_cancel":true, ...}

    place_order {"confirmation_id":"<the same id>"}
    -> isError: "Error executing tool place_order: [confirmation_used] This confirmation was already used. Call preview_order."

### Test a deployed server
    python -m scripts.inspector_check https://YOUR-APP.onrender.com

With a bad or expired token the server returns HTTP 401. Inspector then tries an OAuth login and
reports `auth_required`: get a new token. There is no OAuth server.

## Verification status (27 Dec 2026)

- Previously reported Phase 4 local baseline: PostgreSQL 16 isolated to loopback; migrations 0001 and 0002,
  upgrade/downgrade and schema checks verified; backend suite 95 passed; all eight MCP tools and the real
  local Genie HTTP → MCP → PostgreSQL integration passed with the deterministic fake provider; simultaneous
  confirmation persisted exactly one order. This prior baseline was not rerun for the frontend work.
- Current frontend checks: typecheck, lint, production build, and 3 component tests passed. The local Edge end-to-end flow passed, including explicit order confirmation, replay protection, logout/login, conversation persistence, and a 390 px mobile layout. Screenshots are under `screenshots/interactive-demo/`.
- In the current session, Docker confirmed the existing `twiggy-postgres-test` container is running with
  loopback-only port 55432. A first backend suite attempt used placeholder local credentials and failed
  before the migration could connect; rerunning with the container's settings passed all 103 tests. The
  focused demo provider and local MCP/database integration tests passed 9/9.
- Real Gemini remains unverified in production; this environment had no process key, so no authenticated provider request was sent.
- `npm audit --omit=dev` reports zero production dependency vulnerabilities; the full audit reports 8
  development dependency vulnerabilities. No Render deployment, production migration, or Neon access was performed.

## Deployment status

`render.yaml` describes the existing Render service and its environment group. The backend origin
`https://twiggy-genie-nzwe.onrender.com` returned HTTP 200 from `/healthz` and `/readyz`; deployed readiness
reports `restaurants=0` and `dishes=0`. The response includes the current source's restaurant count field,
though Render does not expose an exact deployed commit ID. The API schema includes auth, Genie, and cart
routes. Unauthenticated requests to Genie mode and restaurant search returned 401, as expected.

The Vercel frontend at `https://twiggy-genie-windchime0805.vercel.app/` returned the app with HTTP 200; `/chat`
also returned the SPA. `/api/genie/mode` and `/api/restaurants` returned JSON 401 responses, confirming that
the `/api` rewrite reaches Render. The deployed Vercel and Render revisions could not be read from available
public diagnostics. Authenticated Genie, menu retrieval, and ordering remain unverified. Production readiness
reports an empty dish catalog; the additive seed's `--plan` mode must be run against the verified production
database before seeding.

## Test logins
Sign up with `POST /api/auth/signup` (email, password, address, city, diet, allergens, budget),
or use an evaluation token. No shared password is stored in this repository.

## Feature status
- [x] Sign up, log in, profile (tested locally)
- [x] Dataset import (tested locally)
- [x] `POST /api/eval/token` (tested locally)
- [x] `/mcp` with bearer auth and all 8 tools (tested locally with an MCP client and Inspector CLI)
- [x] Commerce API: search, menu, cart, preview, orders, lifecycle, cancel (tested locally)
- [x] Guardrails and confirmations in services (tested locally over REST and MCP)
- [x] Genie agent implementation (verification status above)
- [ ] Frontend
- [ ] Evaluations (no results yet)
- [ ] Deployment and external verification

## Known limitations
- Users can order only from restaurants in their profile city, one restaurant per cart.
- Budget is reported (`over_budget`) but does not block an order.
- ETA assumes 20 km/h in a straight line, from the city centre if no coordinates are saved.
- No delivery fee or tax.
- No rate limit on the public sign-up, login or token endpoints yet.
- Tokens cannot be revoked before they expire. No password reset.
- Restaurant availability will use `is_open` only. The dataset has `open_hours`, but they are not enforced.

## Evaluation results
Not run yet.

## AI usage log
| Date | Tool | Used for | Checked by |
|---|---|---|---|
| 26 Dec 2026 | Claude | Dataset audit and plan | Developer approved the plan |
| 26 Dec 2026 | Claude | Phase 1 code, tests and docs | Automated tests run by Claude; developer review pending |
| 26 Dec 2026 | Claude | Phase 2 code, tests and docs | Automated tests run by Claude; developer review pending |
| 27 Dec 2026 | Claude | Phase 3 MCP tools, tests and docs | Automated tests and Inspector CLI run by Claude; developer review pending |
