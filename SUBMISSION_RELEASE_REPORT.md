# Twiggy Genie — Submission Release Report

**Verdict: BLOCKED for full production completion.** The public frontend and backend are reachable; the isolated backend suite and frontend checks pass. Production catalog target, authenticated commerce, and live Gemini generation remain unverified.

## Published source

- Repository: https://github.com/windchime0805/twiggy-genie
- Branch: `main`
- Last remotely confirmed commit before current completion changes: `eaa8b47b411074086f786d7d7392e63195d83527`

## Deployment

- **Vercel:** https://twiggy-genie-windchime0805.vercel.app/ and `/chat` return HTTP 200. `/api/genie/mode` and `/api/restaurants` return JSON 401 responses, confirming API rewrites reach Render. The served JavaScript asset matches the local production build; no Vercel commit ID is exposed.
- **Render:** `/healthz` and `/readyz` return HTTP 200. Deployed readiness reports `restaurants=0`, `dishes=0`, and includes the new restaurant-count field, confirming that source behavior is deployed. No Render commit identifier is exposed.
- **Authentication:** anonymous protected requests return 401. Valid-user production access was not exercised.

## Catalog

- Dataset: 120 unique restaurant IDs and 3,000 unique dish IDs.
- Production readiness: restaurants=0, dishes=0.
- The seed is insert-only and idempotent. A read-only plan reports candidates/skips; existing records are never updated or deleted.
- Local isolated test DB: 120 restaurants/3,000 dishes; repeat seed inserted 0 rows; counts stayed unchanged.
- No production connection is available locally and Render Free Shell is unavailable. No production plan or write was run.

## Gemini and MCP

- Provider implementation and SDK adapter tests pass locally.
- Current process has no Gemini key; Render Free Shell is unavailable. No production model discovery or generation request was made.
- Genie mode is authenticated; chat persists conversation data. No valid production user session was available and no production conversation was created.
- MCP server/tools pass the local full backend suite; live authenticated MCP calls remain unverified.

## Tests

- Backend: 107 passed against loopback-only `twiggy_genie_test`.
- Frontend: typecheck, lint, 3 component tests, and production build passed.
- No real production orders were placed.

## Remaining blockers

1. Make the intended Neon target available through a trusted local environment, run `python -m scripts.seed --plan`, and confirm target/counts before any production seed.
2. Provide a safe authorized path to verify model listing and actual Gemini generation without printing secrets.
3. Use an authorized test account for live catalog/menu and MCP checks; do not place an order.
4. Deployment revision IDs are not visible from the public endpoints.
