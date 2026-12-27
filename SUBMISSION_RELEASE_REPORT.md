# Twiggy Genie — Submission Release Report

**Verdict: BLOCKED for live submission links.** The GitHub release is published; the Vercel proxy config is prepared, but Vercel is not deployed or verified.

## Published source

- Repository: https://github.com/windchime0805/twiggy-genie
- Branch: `main`
- Source release commit: `7f6fa33b7ef63d50c9b5cdcf99adb5920f5bd934`
- Vercel proxy and Render verification commit: `c0894c1261594d4bfcb784a100d999feeafc33ec`
- Both pushes succeeded with normal fast-forward updates; no force-push was used.

## Deployment status

- **Vercel:** no deployment or production URL. This checkout has no Vercel project link, CLI, or authenticated Vercel session. `frontend/vercel.json` now rewrites `/api/*` to the user-provided Render origin before the SPA fallback; it has not been deployed.
- **Render:** `https://twiggy-genie-nzwe.onrender.com/healthz` returned `ok`. `/readyz` returned `ok` and `dishes=0`; its database query completed, but the production catalogue is empty. The public OpenAPI schema includes auth, Genie, and cart routes; an unauthenticated `GET /api/genie/mode` correctly returned 401. The public Render MCP endpoint was not called.
- **Neon:** no direct connection. The Render readiness route performed its read-only dish-count query; no data was written, no migration was run manually, and no production order was placed.
- **Vercel API routing and live frontend smoke:** not run because Vercel authentication/project selection is unavailable. Restaurant search could not be exercised safely with an empty production catalogue.

## Local verification evidence

- Backend: 103 passed, 0 failed, 0 skipped in the expanded local suite; focused demo/MCP/PostgreSQL tests 9/9 passed.
- Frontend: 3 component tests passed; typecheck, lint, and production build passed.
- Playwright: 1 local Edge end-to-end test passed, including one persisted disposable-database order and replay protection. Eight earlier debugging attempts failed on issues fixed before the passing run.
- Production dependency audit (`npm audit --omit=dev`): 0 vulnerabilities. Full audit: 8 development dependency vulnerabilities (3 critical, 2 high, 3 moderate); non-breaking remediation was unavailable.
- Gemini: not verified; zero provider requests because no key was configured. The local deterministic demo is labeled as such and is not claimed as Gemini.

## Remaining submission requirements

1. Authenticate Vercel in the deployment environment and confirm the intended Vercel project/account.
2. Deploy the Vite frontend from root directory `frontend`; verify the actual Vercel URL, API rewrites, and refresh behavior.
3. Populate the production catalogue only through its approved data-loading process, after explicit authorization, then repeat read-only restaurant search.

Until those steps pass, the local demo is verified but the application does not have a working public Vercel submission link. Gemini compliance remains unverified.
