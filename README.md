# RECALL

RECALL is a production incident response agent with a FastAPI backend and a
Vite + React + TypeScript frontend scaffold. Its configured evidence-based
investigation provider does not require LLM credentials.

## Prerequisites

- Python 3.11 or newer
- Node.js 20 or newer and npm

## Backend setup

From the repository root, create and activate a virtual environment, then
install the backend dependencies:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r backend\requirements.txt
```

The existing `backend/.env` is intentionally preserved. For a fresh checkout,
copy `backend/.env.example` to `backend/.env` and configure Hindsight using
`HINDSIGHT_API_KEY` and `HINDSIGHT_BASE_URL`; `HINDSIGHT_BANK_ID` defaults to
the existing `recall-platform-oncall` bank. `LLM_PROVIDER=fallback` selects a
temporary evidence-based baseline and does not require Groq credentials. The
baseline displays evidence but never asserts a root cause or runs remediation.
Do not commit `.env` files or real credentials.

Start the API from the backend directory:

```powershell
Set-Location backend
uvicorn app.main:app --reload
```

The API is available at <http://127.0.0.1:8000>; interactive API documentation
is at <http://127.0.0.1:8000/docs>. Submit an incident to
`POST /api/incidents` to save it, then use
`POST /api/incidents/{id}/investigate` for a new evidence-based investigation.
Incident detail, list, timeline, and full history are available under
`/api/incidents` and `GET /api/history`.

Engineer outcomes are submitted to `POST
/api/incidents/{id}/resolve` or `POST /api/incidents/{id}/fail`. Both payloads
require a stable
`submission_id` UUID; clients must reuse it when retrying the same submission.
A successful report requires the confirmed root cause, successful resolution,
time to resolve in minutes, and engineer identity. A failed report requires the
attempted fix, failure reason, and engineer identity; it leaves the incident
open and returns a fresh investigation. Hindsight retention failures are
returned in `hindsight_status` and `hindsight_error`; local feedback remains
saved for retry. Each attempt uses a stable Hindsight document ID and
replace-mode retention to prevent duplicate memories on retries.

Memory connectivity, records, and insights use Hindsight's real status, list,
and reflection operations at `/api/memory/status`, `/api/memory/records`, and
`/api/memory/insights`. API responses use a consistent `data`/`error` JSON
envelope. Development CORS permits the local Vite origins on port 5173. The
SQLite database defaults to `backend/recall.db`.

The database schema is initialized automatically at API startup. Run the
backend's isolated SQLite tests from the repository root with:

```powershell
Set-Location backend
..\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Fix attempts and engineer feedback are stored as append-only history. AI
hypotheses are stored separately from engineer-confirmed feedback.

## Frontend setup

In a separate terminal, install dependencies and start the Vite development
server:

```powershell
Set-Location frontend
npm install
npm run dev
```

Open the URL printed by Vite (by default <http://localhost:5173>).

## Configuration and scope

Backend settings are read from environment variables, with `backend/.env`
loaded by the Hindsight service regardless of the current working directory.
The Hindsight service provides incident retention, recall, reflection, memory
listing, and health checks. Only engineer-confirmed successful fixes are
retained as successful resolutions. Groq is not called by this implementation.
