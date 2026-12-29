# Twiggy Genie — Submission Release Report

**Verdict: PARTIAL.** The hosted frontend/backend are reachable, the production catalog is populated, and local backend/frontend suites pass. Authenticated production menu access and live Gemini generation still need verification.

## Source and deployment

- Repository: https://github.com/windchime0805/twiggy-genie
- Branch: `main`
- Source revision before this report update: `a6121e9cd0e2d29a8a73b59d07ef726db2f3267f`
- Vercel: https://twiggy-genie-windchime0805.vercel.app/ and `/chat` return HTTP 200. API rewrites reach Render; anonymous protected routes return JSON 401.
- Render: `/healthz` and `/readyz` return HTTP 200. Current readiness: `restaurants=120`, `dishes=3000`.
- Exact Vercel/Render commit IDs are not exposed publicly. Render's new readiness shape is live.

## Production catalog

- Confirmed target: sanitized Neon host `ep-broad-tooth-bs41xwyw-pooler.c-7.ap-southeast-1.aws.neon.tech`, database `twiggy-genie`.
- Approved plan: insert 120 restaurants and 3,000 dishes; skip 0; updates 0; deletions 0.
- Seed result: first run inserted 120 restaurants and 3,000 dishes; updates/deletions 0. The explicitly requested idempotency run inserted 0/0.
- Verification: totals 120/3,000, zero orphan dishes, 25 dishes per restaurant. Read-only catalog service menu retrieval returned 22 safe items.
- No production user or order was created. Authenticated HTTP menu retrieval remains unverified.

## Gemini and MCP

- Gemini provider code and tests pass locally. A local key is present, but `GEMINI_MODEL` is unset. No live model listing or generation was performed; no key value is recorded here.
- Deterministic fallback tests pass and production Gemini failures do not silently fall back to demo.
- Local MCP integration tests pass. Live authenticated MCP calls remain unverified.

## Tests

- Backend: 107 passed on the loopback-only `twiggy_genie_test` database.
- Frontend typecheck/lint passed; 3 component tests passed; production build passed.
- No real production orders were placed.

## Remaining blockers

1. An authorized existing user session is required to verify authenticated production menu retrieval and live MCP reads.
2. Verify Gemini model availability and live generation. The Render Free plan has no Shell; the authenticated chat route persists a conversation, so a production chat requires explicit authorization.
3. Exact deployed commit IDs are unavailable from the public endpoints.
