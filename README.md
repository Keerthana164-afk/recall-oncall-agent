# RECALL

RECALL is an AI-powered production incident response agent. This repository
contains the initial FastAPI backend and Vite + React + TypeScript frontend
scaffolds. Incident-response behavior and LLM integrations are not implemented
yet.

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
copy `backend/.env.example` to `backend/.env` and set `HINDSIGHT_API_KEY` and
`HINDSIGHT_BASE_URL`; `HINDSIGHT_BANK_ID` defaults to the existing
`recall-platform-oncall` bank. Do not commit `.env` files or real credentials.

Start the API from the backend directory:

```powershell
Set-Location backend
uvicorn app.main:app --reload
```

The API is available at <http://127.0.0.1:8000>; interactive API documentation
is at <http://127.0.0.1:8000/docs>. The SQLite database defaults to
`backend/recall.db`.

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
retained as successful resolutions. Groq is intentionally not configured by
the application.
