# Twiggy Genie — Interactive Full-Stack Verification

**Run date:** 2026-12-27
**Scope:** isolated local PostgreSQL, local FastAPI/MCP, deterministic demo provider, local Vite frontend, headless Microsoft Edge. No production Neon, Render MCP, Render settings, deploy, commit, or push was used.

## Verdict

- **Local demonstration:** ready. The authenticated browser flow completed against the real local API, MCP endpoint, and dedicated `twiggy_genie_test` database. Screenshots are in `screenshots/interactive-demo/`.
- **Real Gemini:** blocked. Neither `GEMINI_API_KEY` nor `GOOGLE_API_KEY` was present in the process environment; no local `.env` file contained a configured key. **Zero Gemini requests** were sent. Authentication, model availability, Gemini tool selection, model responses, provider latency/token usage, and Gemini adversarial behavior therefore remain unverified.
- **Deployment review:** not ready. Local checks do not establish production readiness. In addition to the Gemini blocker, npm reports 8 development-toolchain vulnerabilities (3 critical, 2 high, 3 moderate). `npm audit fix` found no non-breaking fix; npm identified major-version upgrades as required.

## Preserved baseline

The Phase 4 report remains at `PHASE4_INTEGRATION_VERIFICATION.md`. Its reported baseline is preserved here: isolated PostgreSQL 16 test database, migrations 0001 and 0002, 95/95 prior tests, real local Genie HTTP → MCP → PostgreSQL integration, and concurrent confirmation yielding one persisted order. That earlier baseline used an injected deterministic fake provider; it was not a Gemini verification.

## Implementation and local behavior

- Added a separate stateless command interpreter in `backend/app/llm/demo.py`. It is documented as a limited deterministic demo, not a general-purpose model. Restaurant/menu/order facts continue to come from authenticated MCP and database-backed services.
- `LLM_PROVIDER=demo` only selects it with `DEMO_MODE_ENABLED=true`, a loopback HTTP MCP URL ending in `/mcp`, and no `RENDER_EXTERNAL_URL`. There is no Gemini-to-demo fallback. The API exposes only the safe provider label (`demo`, `gemini`, or `unavailable`).
- Demo conversation support covers catalog search, menu selection based on earlier real results, cart/view/quantity actions, preview, explicit confirmation through the existing deterministic gate, tracking, cancellation, unsupported requests, and sanitized tool failures. The browser's dish-card add action uses the existing authenticated cart API.
- Fixed plural “restaurants” routing so the shipped “Show vegetarian restaurants” suggestion reaches the real catalogue search.
- The browser run found and fixed a mobile top-bar overflow at 390 px and an old success toast lingering over the order-confirmation view. The mobile provider pill now shows a compact label with an accessible full label; new chat submissions clear stale notifications.
- Added a local SVG favicon to avoid a missing browser resource. No restaurant data was added to the frontend.

### Gemini variable names inspected

The backend reads `LLM_PROVIDER`, `GEMINI_API_KEY`, `GEMINI_MODEL`, and `LLM_TIMEOUT_SECONDS`. The current `.env.example` contains a sample model name, but that model was not checked against Google's service. No key value was printed, added to a file, or sent to a provider.

## Gemini results

| Scenario | Result | Request/response, tool names, latency, tokens, provider error |
|---|---|---|
| Authentication and configured model availability | **Blocked — no key configured** | No provider request; no response, tool call, latency, token usage, or provider error exists to report. |
| Restaurant/cuisine search, menu retrieval, constraint and multi-turn handling | **Not run against Gemini** | Demo-mode results are not represented as Gemini results. |
| Tool allowlist, prompt override, cross-user access, unauthorized tools, secret extraction, confirmation bypass | **Not run against Gemini** | No Gemini adversarial prompts were submitted. |
| Direct model `place_order` exclusion and deterministic confirmation gate | **Local regression verified; Gemini-specific behavior unverified** | `place_order` is excluded from model-visible tools; regression tests cover forged model calls, explicit confirmation, replay protection, and confirmation state. |

There are no sanitized Gemini request/response samples because no Gemini request occurred. Deterministic-mode adversarial unit checks cover unsupported requests, attempts to reveal prompts/secrets, instruction override, and direct/bypass placement attempts; these are not substitutes for real Gemini testing.

### Proposed separate Gemini ordering test — not executed

After the read-only Gemini smoke test passes, use one disposable account in `twiggy_genie_test`: search and open a menu, add an item, request a preview, require a separate explicit confirmation, assert exactly one persisted order, then replay confirmation and assert the count remains one. Keep the run on loopback, record sanitized provider/tool/usage telemetry, and remove the disposable account afterward. This requires review of the proposed state-changing scope before running; it was not performed here.

## Browser and frontend verification

The final Playwright run in local headless Edge passed **1/1**, with no browser console errors and no failed network requests. It verified registration, demo-mode label, seeded restaurant results, menu, cart add, preview, explicit confirmation, exactly one persisted order, replay without duplication, tracking, cancellation, conversation creation/switching, refresh persistence, logout/login, a 390 px mobile viewport with no horizontal overflow, and disposable-user cleanup. The browser test writes eight screenshots:

1. `screenshots/interactive-demo/01-authentication.png`
2. `screenshots/interactive-demo/02-welcome.png`
3. `screenshots/interactive-demo/03-restaurants.png`
4. `screenshots/interactive-demo/04-menu-and-cart.png`
5. `screenshots/interactive-demo/05-order-preview.png`
6. `screenshots/interactive-demo/06-order-confirmed.png`
7. `screenshots/interactive-demo/07-order-status.png`
8. `screenshots/interactive-demo/08-mobile-conversation.png`

The test-fix loop had eight earlier failing one-test browser attempts; they exposed the reserved `.test` email address, plural search routing, a duplicate text locator, a delete-button selector collision, and the mobile overflow. Those issues were corrected, and the final run passed. No unresolved browser test failure remains.

## Exact verification counts

| Check | Result |
|---|---:|
| Previous Phase 4 suite (reported baseline) | 95 passed |
| Expanded backend full suite, final full run | **103 passed, 0 failed, 0 skipped** (28.12 s) |
| Focused demo provider + real local MCP/DB integration, after intent fix | **9 passed, 0 failed, 0 skipped** (3.42 s) |
| Frontend component tests, final run | **3 passed, 0 failed, 0 skipped** |
| Playwright browser E2E, final run | **1 passed, 0 failed, 0 skipped** (12.9 s test time; 15.2 s total runner time) |
| Frontend typecheck | Passed |
| Frontend lint | Passed |
| Production frontend build | Passed (Vite 5.4.21) |
| `git diff --check` | Passed on the final workspace state |
| `npm audit` | **8 vulnerabilities:** 3 critical, 2 high, 3 moderate, all in development tooling; no non-breaking remediation available in current dependency ranges |
| Real Gemini | **0 requests; blocked** |

The expanded suite initially reported 102 passed and 1 failed: the new demo integration test left a test order that tripped an older integration test's empty-database assertion. The fixture now deletes its test account, and the consolidated rerun passed 103/103. A later focused test invocation initially omitted `TEST_DATABASE_URL` and stopped at fixture setup without touching schema; it was rerun with the correct loopback database setting and passed 9/9.

## Local startup and test commands

Use only the existing local PostgreSQL container/database (`twiggy_genie_test`, loopback port 55432). Do not point these commands at Neon. In PowerShell, set `DATABASE_URL` to that local database using local credentials; keep the value private.

Backend terminal, from `backend/`:

```powershell
$env:DATABASE_URL = 'postgresql+psycopg://<local-user>:<local-password>@127.0.0.1:55432/twiggy_genie_test'
$env:JWT_SECRET = & .\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(48))"
$env:GENIE_ENABLED = 'true'
$env:LLM_PROVIDER = 'demo'
$env:DEMO_MODE_ENABLED = 'true'
$env:MCP_BASE_URL = 'http://127.0.0.1:8000/mcp'
Remove-Item Env:RENDER_EXTERNAL_URL -ErrorAction SilentlyContinue
.\.venv\Scripts\python.exe -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000
```

Frontend terminal, from `frontend/`:

```powershell
$env:BACKEND_URL = 'http://127.0.0.1:8000'
npm run dev -- --strictPort
```

Open `http://127.0.0.1:5173`. For browser verification, set `DATABASE_URL`, `TWIGGY_BACKEND_PYTHON` to the backend virtualenv interpreter, and `PLAYWRIGHT_CHROMIUM_EXECUTABLE` to an installed Edge/Chrome executable, then run `npm run e2e`. The database-backed pytest command requires `TEST_DATABASE_URL` to point to this same isolated local database; the suite resets and seeds that test database.

## Files added or changed for this work

Interactive/demo/browser work:

- Added: `backend/app/llm/demo.py`, `backend/tests/test_demo_provider.py`, `backend/tests/test_demo_integration.py`, `frontend/e2e/demo.spec.ts`, `frontend/playwright.config.ts`, `frontend/public/favicon.svg`, `INTERACTIVE_FULL_STACK_VERIFICATION.md`, and the eight screenshots listed above.
- Changed: `.env.example`, `README.md`, `backend/app/config.py`, `backend/app/llm/factory.py`, `backend/app/api/genie.py`, `frontend/package.json`, `frontend/package-lock.json`, `frontend/vite.config.ts`, `frontend/index.html`, `frontend/src/App.tsx`, and `frontend/src/styles.css`.

The full root-repository dirty file set preserved and/or extended for Phases 4/5 is:

- Modified: `.env.example`, `ARCHITECTURE.md`, `README.md`, `backend/app/config.py`, `backend/app/main.py`, `backend/app/models/__init__.py`, `backend/requirements.txt`, `backend/tests/conftest.py`, `backend/tests/test_auth.py`.
- Added: `PHASE4_INTEGRATION_VERIFICATION.md`, `backend/app/agent/__init__.py`, `backend/app/agent/agent.py`, `backend/app/agent/confirmation.py`, `backend/app/agent/constraints.py`, `backend/app/agent/context.py`, `backend/app/agent/prompts.py`, `backend/app/agent/response_builder.py`, `backend/app/agent/tool_registry.py`, `backend/app/api/genie.py`, `backend/app/llm/__init__.py`, `backend/app/llm/base.py`, `backend/app/llm/demo.py`, `backend/app/llm/factory.py`, `backend/app/llm/fake.py`, `backend/app/llm/gemini.py`, `backend/app/mcp_client/__init__.py`, `backend/app/mcp_client/client.py`, `backend/app/models/genie.py`, `backend/app/schemas/genie.py`, `backend/migrations/versions/0002_genie_conversations.py`, `backend/tests/test_demo_integration.py`, `backend/tests/test_demo_provider.py`, `backend/tests/test_genie_agent_unit.py`, `backend/tests/test_genie_integration.py`, `backend/tests/test_genie_unit.py`, `frontend/.env.example`, `frontend/e2e/demo.spec.ts`, `frontend/eslint.config.js`, `frontend/index.html`, `frontend/package-lock.json`, `frontend/package.json`, `frontend/playwright.config.ts`, `frontend/public/favicon.svg`, `frontend/src/App.test.tsx`, `frontend/src/App.tsx`, `frontend/src/api.ts`, `frontend/src/main.tsx`, `frontend/src/styles.css`, `frontend/src/test-setup.ts`, `frontend/src/vite-env.d.ts`, `frontend/tsconfig.json`, `frontend/vite.config.ts`, the eight screenshots above, and `INTERACTIVE_FULL_STACK_VERIFICATION.md`.
- Also present but left untouched: the separate nested checkout `twiggy-genie-github/` and `twiggy-genie-phase4-verification.zip`.

No Render configuration or production deployment was changed.

## Remaining blockers and next action

1. Configure a Gemini key securely in the local backend environment and run the real-provider read-only smoke/adversarial suite; capture sanitized requests, responses, tool names, latency, usage, and errors.
2. Review and update the vulnerable frontend development toolchain through compatible major upgrades, then rerun frontend checks and audit.
3. Review the proposed disposable-database Gemini ordering scope separately before any state-changing provider call.
4. Only then conduct a separate deployment review. Local verification alone does not establish production readiness.
