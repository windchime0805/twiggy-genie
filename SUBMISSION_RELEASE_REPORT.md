# Twiggy Genie — Submission Release Report

**Verdict: BLOCKED for live submission links.** The GitHub release is published; Vercel is not deployed or verified.

## Published source

- Repository: https://github.com/windchime0805/twiggy-genie
- Branch: `main`
- Release commit: `7f6fa33b7ef63d50c9b5cdcf99adb5920f5bd934`
- Push: succeeded with a normal fast-forward update; remote `HEAD` matches this commit.

## Deployment status

- **Vercel:** no deployment or production URL. This checkout has no Vercel project link, CLI, or authenticated Vercel session. The deployment also needs an API rewrite to the actual Render hostname.
- **Render:** the repository identifies a Blueprint service name but contains no verified public origin. Health status was not checked; no guessed host was contacted. The public Render MCP endpoint was not called.
- **Neon:** not contacted. No production database reads, migrations, writes, or ordering tests were performed.
- **API routing and live frontend smoke:** not run because Vercel and the Render origin are not configured here.

## Local verification evidence

- Backend: 103 passed, 0 failed, 0 skipped in the expanded local suite; focused demo/MCP/PostgreSQL tests 9/9 passed.
- Frontend: 3 component tests passed; typecheck, lint, and production build passed.
- Playwright: 1 local Edge end-to-end test passed, including one persisted disposable-database order and replay protection. Eight earlier debugging attempts failed on issues fixed before the passing run.
- Production dependency audit (`npm audit --omit=dev`): 0 vulnerabilities. Full audit: 8 development dependency vulnerabilities (3 critical, 2 high, 3 moderate); non-breaking remediation was unavailable.
- Gemini: not verified; zero provider requests because no key was configured. The local deterministic demo is labeled as such and is not claimed as Gemini.

## Remaining submission requirements

1. Supply the exact public Render origin from the Render dashboard so the Vercel API rewrite can target it.
2. Authenticate Vercel in the deployment environment and confirm the intended Vercel project/account.
3. Deploy the Vite frontend, verify `/healthz` and read-only auth/API routes, then record the actual Vercel URL and Render health result here and in the README.

Until those steps pass, the local demo is verified but the application does not have a working public Vercel submission link. Gemini compliance remains unverified.
