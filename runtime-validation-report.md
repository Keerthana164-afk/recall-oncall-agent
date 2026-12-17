# Runtime Validation Report

**Generated**: 2026-12-17  
**Target**: `C:\Users\a2zid\Downloads\recall-oncall-agent`

## Summary

| Step | Status | Exit code | Details |
|---|---|---:|---|
| Backend startup | PASS | n/a | Uvicorn started; `/docs` returned 200 and `/api/health` returned 200 with SQLite connected. |
| Frontend startup | PASS | n/a | Vite started; `/` returned 200 and the app rendered in the browser. |
| Backend tests | PASS | 0 | 42 tests passed, 0 failed. The command emitted an aiohttp unclosed client-session/connector `ResourceWarning`. |
| Frontend build/type-check | PASS | 0 | `npm run build` completed, including `tsc -b` and Vite production build. |
| SQLite integrity | PASS | 0 | `PRAGMA integrity_check` returned `ok`; `PRAGMA foreign_key_check` returned no violations. |
| Live incident workflow | PARTIAL | n/a | Incident creation, fallback investigation, failed/successful feedback, and timeline persisted locally. Hindsight retention was not confirmed. |
| Browser learning comparison | PARTIAL | n/a | MEMORY OFF completed 3/3. MEMORY ON completed 0/3 because each investigation returned HTTP 500. |
| Live Hindsight integration | FAIL | n/a | Initial status and list requests succeeded, but later status, recall, and reflection calls produced SDK task-context HTTP 500 errors; retention also failed for insufficient credits. |
| Live Groq | UNVERIFIED | n/a | `LLM_PROVIDER=fallback`; no live Groq request was made. |

## Environment

```text
docker: UNAVAILABLE - Docker command not found
node: AVAILABLE - v26.14.0
playwright: AVAILABLE - `npx playwright install --with-deps chromium` completed successfully
infra-tier: FALLBACK (local SQLite) - Docker was unavailable
browser-tier: PRIMARY (Playwright browser) - interactive browser workflow exercised
```

## Test evidence

- Backend command, run from `backend\`:
  `python -m unittest discover -s tests -v`
  Result: exit code 0; 42 passed, 0 failed.
- Frontend command, run from `frontend\`:
  `npm run build`
  Result: exit code 0; TypeScript build and Vite production build passed.
- Browser: Dashboard and Learning Comparison rendered. MEMORY OFF comparison loaded three real SQLite incidents and returned three temporary-baseline investigations with `Hindsight disabled`, zero recalled memories, and `UNKNOWN` root cause.
- Browser: MEMORY ON comparison returned `0 of 3 investigations completed`; each incident displayed HTTP 500.
- SQLite: 22 incidents were present after the audit (20 seeded incidents plus 2 synthetic audit incidents). Database integrity passed, and no foreign-key violations were found.
- Hindsight: an initial version/health request returned API version `1.3.0`; an initial memory-list request returned zero records. Subsequent status calls also returned HTTP 500.
- Hindsight seeder: 20 incidents were already present in SQLite; 0 of 56 requested Hindsight documents were confirmed, with failures reported for insufficient account credits.
- Live API workflow: created two `[SYNTHETIC]` audit incidents. The first accepted a baseline investigation, failed-fix feedback, and successful-fix feedback locally; it resolved and its timeline contained the failed and successful outcomes. Both retention receipts failed. The second incident's MEMORY OFF investigation succeeded with no historical evidence.
- Secret handling: `backend\.env` is ignored by Git; no key values were printed during these checks.
- Groq provider: mocked tests cover valid responses, malformed output, transient failure/retry, fallback switching, tool argument validation, and error secrecy. This does not verify live Groq availability.

## Live integration failures

1. Hindsight retain requests from the seeder and feedback workflow were rejected
   because the account had insufficient credits. Local incident and feedback
   persistence succeeded, but no successful memory retention was reported.
2. Memory-enabled investigations and `/api/memory/insights` returned HTTP 500.
   The backend traceback ended with
   `RuntimeError: Timeout context manager should be used inside a task` in the
   Hindsight SDK's aiohttp request path.
3. Hindsight status initially succeeded but later returned the same task-context
   HTTP 500 from the running backend process; connectivity was not consistent.
4. The live comparison could not validate empty-bank or relevant-memory recall
   behavior because the MEMORY ON API path failed. Empty-bank, irrelevant
   memory, recall filtering, and reflection behavior have passing mocked unit
   tests, not live-service confirmation.

## Browser and test scope

The browser comparison was exercised interactively against the running
frontend and backend. No checked-in Playwright spec files were added. Local
SQLite was used because Docker was unavailable; production database fidelity
was not tested. No external Hindsight operation can be claimed successful
based on mocked tests.

## Verdict

**Overall: FAIL / NEEDS REMEDIATION** - application startup, local SQLite,
frontend build, and the MEMORY OFF workflow passed. Live Hindsight retention
was blocked by account credits; live recall/reflection and later status checks
failed with an aiohttp task-context error. The requested full learning
workflow and successful memory-retention loop therefore remain unverified.
