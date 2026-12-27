# Twiggy Genie

Order food from any AI assistant over MCP. India AI Open, Round 2.

**Status: Phase 3 of 8. Ordering works over REST and all 8 MCP tools (tested locally).**

## Local setup
Needs Python 3.12 and PostgreSQL (or a Neon database).

    cd backend
    python -m venv .venv
    source .venv/bin/activate          # Windows: .venv\Scripts\activate
    pip install -r requirements.txt
    cp ../.env.example .env            # then fill it in
    alembic upgrade head
    python -m scripts.seed             # imports data/, safe to repeat
    uvicorn app.main:create_app --factory --reload

## Environment variables
See `.env.example`. Required: `DATABASE_URL`, `JWT_SECRET`.

## Tests
Set `TEST_DATABASE_URL` to a separate database ending in `_test` (its tables are dropped), then:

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

## Test results (27 Dec 2026, local, Python 3.12, PostgreSQL 16)
- `python -m pytest -q`: 80 passed, 0 failed, three consecutive runs.
- Inspector CLI 2.21.0: `tools/list` and all 8 tools passed.
- Not yet tested on Render or Neon, or with Claude Desktop or Cursor.

## Deploy (Render + Neon)
1. Create a Neon project and copy its connection string.
2. Push this repository to GitHub. In Render choose New > Blueprint and select it.
3. Enter `DATABASE_URL` when asked. Migrations run at start.
4. Seed once from your machine with the same `DATABASE_URL` in `backend/.env`: `python -m scripts.seed`.
5. Check `/readyz` shows 3000 dishes, then run the Inspector against the public `/mcp`.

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
- [ ] Genie agent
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
