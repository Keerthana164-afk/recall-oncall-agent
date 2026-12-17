Here is your complete, updated `README.md` rewritten directly from your existing README—keeping all accurate details (exact folder structure, `unittest`, `LLM_PROVIDER=fallback`, `SYNTH-INC-001/005/020`, `backend\.env`, real endpoints, Groq config), removing the outdated "$0 credit" audit warnings now that your `$50.00` credits and `recall-platform-oncall` bank are live, and adding the **About Hindsight** section and **Mermaid architecture diagrams**—all in one copy-paste block:

```markdown
# RECALL — Persistent-Memory On-Call Incident Assistant

**Core Stack:** React, TypeScript, Vite, Tailwind CSS, FastAPI, Python, SQLAlchemy, SQLite, Hindsight Cloud, Groq (optional)

> **Every production incident should make the next incident easier to resolve.**

RECALL is an incident-investigation assistant for on-call engineers. It stores incident evidence and engineer-confirmed outcomes in SQLite, retrieves historical incident memories from **Hindsight**, and optionally uses **Groq** for structured investigations. It does **not** execute automated remediation—every action remains human-approved.

---

## Problem

On-call engineers often troubleshoot recurring incidents without the context of previous incidents, successful fixes, or failed attempts. That context is hard to search and easy to lose between incidents.

## Solution

RECALL captures current incident evidence, separates it from historical memories and engineer-confirmed facts, and presents an investigation with clear provenance. Confirmed outcomes—both successful fixes and failed troubleshooting attempts—are saved locally in SQLite and retained in Hindsight for future recall. A temporary evidence-based baseline remains available when an LLM is not configured; it reports an `UNKNOWN` root cause rather than inventing one.

---

## About Hindsight

**Hindsight** is a persistent agent memory system that lets AI agents remember, recall, and improve across incidents rather than starting from zero every time. RECALL uses Hindsight under the bank ID `recall-platform-oncall` with three core operations:

| Operation | Purpose | How RECALL Uses It |
|---|---|---|
| **`Retain`** | Store structured experiences | Saves incident evidence and engineer-confirmed outcomes (both successful fixes and failed attempts) using stable IDs and replace-mode retention so retries never create duplicates. |
| **`Recall`** | Retrieve relevant historical memory | Queries the `recall-platform-oncall` bank when memory is enabled, returning matching past incidents with provenance. |
| **`Reflect`** | Synthesize recurring patterns | Runs on explicit insights requests (`GET /api/memory/insights`) to surface cross-incident patterns. |

Only engineer-confirmed successful fixes are represented as successful resolutions. If retention fails, RECALL reports the failure and keeps the document eligible for retry rather than claiming it was retained.

---

## Why RECALL is Different

| Conventional AI Chatbot | RECALL |
|---|---|
| Sees only the logs pasted right now | Combines current incident evidence with historical team memory |
| Blends guesses with facts | Separates current evidence, historical memories, and confirmed facts with provenance |
| Can repeatedly suggest fixes that already failed | Explicitly retains **failed attempts** alongside confirmed fixes |
| Treats every outage independently | Builds persistent organizational memory using `Retain`, `Recall`, and `Reflect` |

---

## Architecture

### System Architecture

```mermaid
flowchart TB
    subgraph UI["Frontend (React + TypeScript + Vite + Tailwind CSS)"]
        D["Operations Overview & History"]
        I["Incident Intake & Timeline"]
        B["Investigation Briefing & Feedback"]
        L["Learning Comparison (Memory ON / OFF)"]
    end

    subgraph API["Backend (FastAPI + Python)"]
        R["REST API (/api/*)"]
        SVC["Investigation Service"]
    end

    subgraph LLM["Provider Interface"]
        FB["Temporary Evidence Baseline (default)"]
        GQ["Optional Groq Provider<br/>(openai/gpt-oss-120b / openai/gpt-oss-20b)"]
    end

    subgraph MEM["Persistent Memory"]
        H[("Hindsight Cloud<br/>Bank: recall-platform-oncall<br/>(Retain · Recall · Reflect)")]
    end

    subgraph DB["Operational Database"]
        S[("SQLAlchemy → SQLite<br/>(Incidents, Investigations, Feedback, Timelines)")]
    end

    UI <-->|"/api (JSON)"| R
    R --> SVC
    SVC --> FB
    SVC -.->|"LLM_PROVIDER=groq"| GQ
    SVC <-->|"Recall (Memory ON) / Reflect (Insights)"| H
    R <-->|"SQLAlchemy"| S
    R -->|"Retain (Incidents & Confirmed Outcomes)"| H

```

### Continuous Learning Loop

```mermaid
flowchart LR
    A["1. New Incident"] --> B{"Memory Enabled?"}
    B -->|"Memory OFF"| D["Investigation<br/>(Current Evidence Only)"]
    B -->|"Memory ON"| C["Hindsight Recall<br/>(recall-platform-oncall)"]
    C --> D
    D --> E["Human-Approved<br/>Fix Attempt"]
    E --> F{"Outcome?"}
    F -->|"Fix Failed"| G["Save to SQLite +<br/>Retain Failed Attempt"]
    F -->|"Fix Worked"| H["Save to SQLite +<br/>Retain Resolution"]
    G --> C
    H --> I["Hindsight Reflect<br/>(/api/memory/insights)"]
    I --> C

```

The backend owns the API and persistence contracts. The frontend calls those APIs for incidents, investigations, feedback, memory status, and the learning comparison. `LLM_PROVIDER=fallback` is the default; Groq is selected only when `LLM_PROVIDER=groq`. Memory OFF skips Hindsight recall and supplies no historical evidence to the investigation provider.

---

## Folder Structure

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

## Technology Stack

* **Backend:** Python 3.11+, FastAPI, Pydantic, SQLAlchemy, SQLite
* **Memory:** Hindsight Python SDK (`hindsight.vectorize.io`)
* **LLM (Optional):** Official Groq Python SDK
* **Frontend:** React, TypeScript, Vite, Tailwind CSS
* **Testing & Validation:** `unittest` (backend); TypeScript compiler & Vite production build (frontend)

---

## Prerequisites

* Python 3.11 or newer
* Node.js 20 or newer and npm
* Hindsight Cloud credentials (with active credits and the `recall-platform-oncall` bank created)
* Groq credentials only when enabling the Groq provider

## Installation

From the repository root, create a Python environment, install backend dependencies, and prepare local configuration:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r backend\requirements.txt
Copy-Item backend\.env.example backend\.env

```

Edit `backend\.env` and set the variables below. Keep `.env` files and real credentials private—never commit them.

Install frontend dependencies in a separate terminal:

```powershell
Set-Location frontend
npm install

```

## Environment Variables

| Variable | Default / requirement | Purpose |
| --- | --- | --- |
| `APP_ENV` | `development` | Enables local development CORS when set to a development value. |
| `DATABASE_URL` | `sqlite:///./recall.db` | SQLAlchemy database URL, resolved from the backend working directory. |
| `LLM_PROVIDER` | `fallback` | Selects `fallback` or `groq`. Groq is not called unless set to `groq`. |
| `GROQ_API_KEY` | Required only for Groq | Groq API credential. Never log or expose it. |
| `GROQ_PRIMARY_MODEL` | `openai/gpt-oss-120b` | Primary supported Groq model. |
| `GROQ_FALLBACK_MODEL` | `openai/gpt-oss-20b` | Supported Groq fallback model. |
| `HINDSIGHT_API_KEY` | Required for Hindsight | Hindsight Cloud credential. |
| `HINDSIGHT_BASE_URL` | Required for Hindsight | Hindsight API base URL. |
| `HINDSIGHT_BANK_ID` | `recall-platform-oncall` | Hindsight bank used for retention and recall. |

The backend reads `backend\.env` for Hindsight configuration regardless of the current working directory.

---

## Running Locally

### 1. Seed the 20 Synthetic Incidents (Backend)

`data\incidents.json` contains 20 explicitly labeled synthetic incidents (recurring service, database-pool, deployment, cache, gateway, memory, queue, and dependency patterns). The seeder is idempotent and safe to run repeatedly:

```powershell
Set-Location backend
python -m app.seed_incidents

```

### 2. Start the Backend API

```powershell
Set-Location backend
uvicorn app.main:app --reload

```

* **API:** `http://127.0.0.1:8000`
* **Interactive Docs:** `http://127.0.0.1:8000/docs`
* **Key Endpoints:**
* `GET /api/health` — API and SQLite connectivity check
* `GET /api/history` — Incident history
* `GET /api/memory/status` — Hindsight connectivity
* `GET /api/memory/records` — Actual records in the Hindsight bank
* `GET /api/memory/insights` — Hindsight reflection insights



### 3. Start the Frontend

In a second terminal:

```powershell
Set-Location frontend
npm run dev

```

Open `http://localhost:5173`.

---

## Groq Activation (Optional)

Leave `LLM_PROVIDER=fallback` to use the temporary evidence baseline, or opt in via `backend\.env`:

```dotenv
LLM_PROVIDER=groq
GROQ_API_KEY=your-groq-api-key
GROQ_PRIMARY_MODEL=openai/gpt-oss-120b
GROQ_FALLBACK_MODEL=openai/gpt-oss-20b

```

The Groq provider validates structured responses with Pydantic, retries transient errors, and switches to the fallback model on primary-model failure or invalid output. It never executes remediation commands.

---

## Learning Comparison & Demonstration Workflow

The Learning Comparison page compares `SYNTH-INC-001`, `SYNTH-INC-005`, and `SYNTH-INC-020`. Current evidence comes from SQLite; historical memories and fix outcomes come only from actual Hindsight recall results—no hardcoded incident answers or invented time-saving statistics.

1. Seed the 20 synthetic incidents.
2. Create and investigate a new incident.
3. Review current evidence separately from recalled historical memories.
4. Record a failed fix and verify it appears in the local timeline.
5. Record a successful fix with engineer-confirmed root cause and resolution time.
6. Confirm retention status with Hindsight.
7. Submit a similar incident and inspect the recalled records.
8. Repeat with memory **OFF** to verify zero recalled memories or historical evidence are supplied.

---

## Testing & Validation

Run the backend test suite:

```powershell
Set-Location backend
python -m unittest discover -s tests -v

```

Build and type-check the frontend:

```powershell
Set-Location frontend
npm run build

```

The local validation suite passes **42 backend unit/API tests** and the **frontend TypeScript/Vite production build**.

```

```