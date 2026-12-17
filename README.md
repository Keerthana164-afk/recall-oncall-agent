# RECALL

RECALL is an incident-investigation assistant for on-call engineers. It stores
incident evidence and engineer-confirmed outcomes in SQLite, can retrieve
historical incident memories from Hindsight, and optionally uses Groq for
structured investigations. It does not execute remediation.

## Problem

On-call engineers often troubleshoot recurring incidents without the context
of previous incidents, successful fixes, or failed attempts. That context is
hard to search and easy to lose between incidents.

## Solution

RECALL captures current incident evidence, separates it from historical
memories and engineer-confirmed facts, and presents an investigation with
provenance. Confirmed outcomes are saved locally and submitted to Hindsight
for future recall. The temporary baseline remains available when an LLM is not
configured; it reports an unknown root cause rather than inventing one.

## Architecture

```text
React + TypeScript + Vite
          |
          | /api (JSON)
          v
FastAPI routes -> investigation service -> provider interface
       |                 |                 |-> temporary evidence baseline
       |                 |                 |-> optional Groq provider
       |                 |
       |                 +-> Hindsight recall (when memory is enabled)
       |                     and reflection (on explicit insights requests)
       |
       +-> SQLAlchemy -> SQLite
       |
       +-> Hindsight retain (incident and confirmed outcomes)
```

The backend owns the API and persistence contracts. The frontend calls those
APIs for incidents, investigations, feedback, memory status, and the learning
comparison. `LLM_PROVIDER=fallback` is the default; Groq is selected only when
`LLM_PROVIDER=groq`. Memory OFF skips Hindsight recall and supplies no
historical evidence to the investigation provider.

## Folder structure

```text
backend\
  app\
    api\                FastAPI routes and response helpers
    core\               Settings and database initialization
    models\             SQLAlchemy incident, investigation, feedback, timeline
    schemas\            Pydantic API and investigation schemas
    services\           Investigation, provider, and Hindsight integrations
    utils\              Evidence filtering and normalization
  tests\                Backend unit and API tests
  .env.example          Environment variable template
data\
  incidents.json        20 explicitly synthetic demonstration incidents
frontend\
  src\                  React pages, reusable components, API client, types
```

## Technology stack

- Python, FastAPI, Pydantic, SQLAlchemy, SQLite
- Hindsight Python SDK for incident memory
- Optional official Groq Python SDK for LLM investigations
- React, TypeScript, Vite, Tailwind CSS
- `unittest` for backend tests; TypeScript compiler and Vite production build
  for frontend validation

## Prerequisites

- Python 3.11 or newer
- Node.js 20 or newer and npm
- Hindsight Cloud credentials for live memory operations
- Groq credentials only when enabling the Groq provider

## Installation

From the repository root, create a Python environment, install backend
dependencies, and prepare local configuration:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r backend\requirements.txt
Copy-Item backend\.env.example backend\.env
```

Edit `backend\.env` and set the variables described below. Keep `.env` files
and real credentials private; do not commit them.

Install frontend dependencies in a separate terminal:

```powershell
Set-Location frontend
npm install
```

## Environment variables

| Variable | Default / requirement | Purpose |
|---|---|---|
| `APP_ENV` | `development` | Enables local development CORS when set to a development value. |
| `DATABASE_URL` | `sqlite:///./recall.db` | SQLAlchemy database URL. The relative SQLite path is resolved from the process working directory (the backend directory in the run instructions). |
| `LLM_PROVIDER` | `fallback` | Selects `fallback` or `groq`. Groq is not called unless set to `groq`. |
| `GROQ_API_KEY` | Required only for Groq | Groq API credential. Never log or expose it. |
| `GROQ_PRIMARY_MODEL` | `openai/gpt-oss-120b` | Primary supported Groq model. |
| `GROQ_FALLBACK_MODEL` | `openai/gpt-oss-20b` | Supported Groq fallback model. `qwen/qwen3-32b` is not currently listed as supported. |
| `HINDSIGHT_API_KEY` | Required for Hindsight | Hindsight Cloud credential. |
| `HINDSIGHT_BASE_URL` | Required for Hindsight | Hindsight API base URL. |
| `HINDSIGHT_BANK_ID` | `recall-platform-oncall` | Hindsight bank used for retention and recall. |

The backend reads `backend\.env` for Hindsight configuration regardless of the
current working directory. The checked-in `backend\.env.example` contains
placeholders, not usable credentials.

## Running

Start the backend from the backend directory:

```powershell
Set-Location backend
uvicorn app.main:app --reload
```

The API is available at <http://127.0.0.1:8000>, with interactive
documentation at <http://127.0.0.1:8000/docs>. `GET /api/health` checks the API
and SQLite connection. Incident, investigation, feedback, timeline, history,
and memory endpoints are under `/api`; `GET /api/history` returns incident
history.

In another terminal, start the frontend:

```powershell
Set-Location frontend
npm run dev
```

Open the Vite URL, normally <http://localhost:5173>.

## Hindsight integration

Hindsight stores incident evidence and engineer-confirmed outcomes. Incident
and fix documents use stable IDs and replace-mode retention so retrying does
not create duplicate documents. A failed retention is reported and remains
eligible for retry; RECALL does not report a memory as retained until Hindsight
confirms it. Only engineer-confirmed successful fixes are represented as
successful resolutions.

The backend exposes:

- `GET /api/memory/status` for Hindsight connectivity.
- `GET /api/memory/records` for actual bank records.
- `GET /api/memory/insights` for Hindsight reflection.
- Incident investigation endpoints for Hindsight recall when memory is on.

An empty bank is valid and produces no recalled memories. Memory OFF calls the
same investigation flow with recall disabled and no historical evidence.

### Live integration audit

The initial live audit requests to Hindsight's version/health endpoint returned
API version `1.3.0`, and the memory-list operation returned an empty bank.
However, later calls to the same API from the running backend also failed.
Authentication/connectivity was therefore only observed to work initially,
not consistently. The audit did **not** confirm successful retention, recall,
or reflection:

- Seeding found all 20 synthetic incidents already in SQLite, but Hindsight
  confirmed 0 of 56 requested documents. The operations failed because the
  account had insufficient credits.
- Live MEMORY ON comparison returned HTTP 500 for all three selected incidents.
  The backend log showed `RuntimeError: Timeout context manager should be used
  inside a task` in the Hindsight SDK's async HTTP path.
- The live `/api/memory/insights` reflection endpoint also returned HTTP 500
  with that SDK task-context error. Direct Hindsight operations additionally
  reported insufficient account credits.
- After earlier successful status/list requests, later `/api/memory/status`
  requests in the same backend process also returned HTTP 500 with the same
  task-context error.
- A live MEMORY OFF comparison completed for all three incidents. Each result
  showed Hindsight disabled, zero recalled memories, and the temporary
  baseline's `UNKNOWN` root cause.

Consequently, do not treat Hindsight recall or reflection as operational in
this environment until both the account-credit issue and the live SDK/API
failure are resolved and retested. Mocked tests cover these service paths but
do not establish live service success.

## Groq activation

Groq is optional. Leave `LLM_PROVIDER=fallback` to use the temporary baseline,
or set the following in `backend\.env` to opt in:

```dotenv
LLM_PROVIDER=groq
GROQ_API_KEY=your-groq-api-key
GROQ_PRIMARY_MODEL=openai/gpt-oss-120b
GROQ_FALLBACK_MODEL=openai/gpt-oss-20b
```

The Groq provider validates structured responses with Pydantic, retries
transient errors, and switches to the fallback model after primary-model
failure or invalid output. It does not execute remediation commands.
Investigations distinguish hypotheses from confirmed facts. Confidence is
included only with a validated Groq response. No live Groq API request was
performed during the integration audit; provider failure and response cases
are covered by mocked tests.

## Synthetic seeding

`data\incidents.json` contains exactly 20 explicitly labeled synthetic
incidents, including recurring service, database-pool, deployment, cache,
gateway, memory, queue, and dependency patterns. The seeder validates the
dataset, stores incidents and their engineer-confirmed troubleshooting
history in SQLite, and requests retention in Hindsight:

```powershell
Set-Location backend
python -m app.seed_incidents
```

The command is safe to run repeatedly. It uses stable IDs, avoids duplicate
SQLite records and Hindsight documents, and reports created, existing,
confirmed-retained, and failed operations as JSON. Failed Hindsight operations
are retried on a later run; successful retention is only reported after
backend confirmation. All dataset content is synthetic, not production
evidence.

## Learning comparison and demonstration workflow

The Learning Comparison page compares `SYNTH-INC-001`, `SYNTH-INC-005`, and
`SYNTH-INC-020`. Current evidence comes from SQLite; historical memories and
fix outcomes come only from actual Hindsight recall results. The page does not
hardcode incident-specific answers or time-saving statistics.

Expected workflow when external services are available:

1. Seed the 20 synthetic incidents.
2. Create and investigate a new incident.
3. Review current evidence separately from recalled historical memories.
4. Record a failed fix and verify that the local timeline records it.
5. Record a successful fix with engineer-confirmed root cause and resolution
   time.
6. Confirm the retention status with Hindsight before expecting the outcome
   to appear as a historical memory in a later investigation.
7. Submit a similar incident and inspect the actual recalled records.
8. Repeat with memory OFF to verify that no recall results or historical
   evidence are supplied.

If Hindsight is empty, unavailable, or rejects retention, RECALL must show
that state rather than present fabricated memories or successful retention.
The live audit above documents the current environment's blockers.

## Testing

Run the backend test suite from the backend directory:

```powershell
Set-Location backend
python -m unittest discover -s tests -v
```

Build and type-check the frontend:

```powershell
Set-Location frontend
npm run build
```

The latest local run completed with 42 backend tests passing and the frontend
production build/type-check passing. The backend test run emitted an
`aiohttp` unclosed client-session/connector `ResourceWarning` from the live
Hindsight health test despite a successful exit code. Mocked Hindsight tests
verify retain, recall, reflect, empty-bank handling, and error mapping; they are
not substitutes for the live integration results above.

## Known limitations

- Hindsight account credits were insufficient during the live audit; no
  successful memory retention was confirmed, and the bank was empty.
- Live API recall and reflection returned HTTP 500 due to an
  `aiohttp`/Hindsight SDK task-context error. MEMORY ON learning comparison is
  therefore not currently usable in this environment.
- Groq remains opt-in and was not live-tested in the audit. The active
  configuration used the temporary baseline.
- Two additional `[SYNTHETIC]` audit incidents were created in the local
  SQLite database during live workflow testing; they are separate from the
  20 seeded demonstration records.
- SQLite integrity and foreign-key checks passed, but this does not validate
  behavior against a production database service.
