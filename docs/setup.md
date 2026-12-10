# Setup

[← Back to the README](../README.md)

Install and run the platform locally.

## Prerequisites

- Python 3.12
- Node.js 20.19+ or 22.12+ (Vite 8 needs one of these; CI uses 24)
- PostgreSQL 16 or newer, with an empty database named `ai_workflow`
- A free Groq API key from [console.groq.com](https://console.groq.com/keys)

## Configure

Copy `backend/.env.example` to `backend/.env` and fill in your own values. `backend/.env` is git-ignored and must never be committed. Optional settings (model, approval expiry, reasoning effort) are listed, commented out, in `.env.example`. If your database password contains `@`, `:`, `/`, `#` or `%`, URL-encode those characters in `DATABASE_URL` (for example `@` becomes `%40`).

## Run the backend

From the repository root in PowerShell:

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
python scripts/check_db.py
python run.py
```

`check_db.py` confirms the database connection and creates a separate `ai_workflow_test` database for the test suite. `run.py` starts uvicorn with auto-reload and a `SelectorEventLoop`: psycopg's async mode does not work on Windows' default `ProactorEventLoop`, which uvicorn would otherwise pick when started without `--reload`.

Open [http://127.0.0.1:8000/health](http://127.0.0.1:8000/health). You should see `"status": "ok"` and `"storage": "postgresql"`. Without `DATABASE_URL` the app still starts, with `"storage": "memory"`, and keeps runs only until it stops. Interactive docs are at [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs).

If PowerShell blocks the activate script, run this once in that terminal, then activate again:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
```

## Run the frontend

In a second terminal, from the repository root:

```powershell
cd frontend
npm install
npm run dev
```

Open [http://localhost:5173](http://localhost:5173). Start the backend first, or the page says the API is unreachable. The API address defaults to `http://127.0.0.1:8000`; set `VITE_API_BASE_URL` to change it.

Checks: `npm run build` (TypeScript type check and production build), `npm run lint` (oxlint), `npm test` and `npm run test:e2e` (see [Testing](testing.md)).

## Layout

| Path | Purpose |
| --- | --- |
| `backend/app/main.py` | FastAPI application, `/health` route, mounts the mock APIs |
| `backend/app/mock_enterprise/` | Simulated CRM and HR/payroll systems |
| `backend/app/mock_enterprise/data/` | Synthetic JSON records (no real people or companies) |
| `backend/app/registry/` | Tool definition format (`base.py`) and the registry (`registry.py`) |
| `backend/app/registry/tools/` | Registered tools for customer support and HR/payroll |
| `backend/app/planning/` | Plan format (`models.py`), validator (`validator.py`), example plans (`examples.py`), request understanding (`understanding.py`), LLM planner (`planner.py`) |
| `backend/app/llm/` | Groq client with structured outputs and retries, plus a scripted fake for tests (`client.py`); fixed demo answers for browser tests and CI (`scripted.py`, only with `LLM_MODE=scripted`) |
| `backend/app/security/` | Roles and permissions (`roles.py`), demo sign-in and self-service scope (`auth.py`), personal-data redaction (`redaction.py`) |
| `backend/app/approvals/` | Approval records (`models.py`) and the approval rules (`service.py`) |
| `backend/app/engine/` | Workflow engine (`graph.py`), run records (`models.py`), reference resolution (`references.py`) |
| `backend/app/db/` | Tables (`models.py`), run stores (`store.py`), PostgreSQL startup (`setup.py`) |
| `backend/app/config.py` | Settings read from environment variables or `backend/.env` |
| `backend/run.py` | Starts the server (use this instead of calling uvicorn directly) |
| `backend/scripts/check_db.py` | Checks `DATABASE_URL` and creates the test database |
| `backend/scripts/try_understanding.py`, `try_planning.py` | Try the real model on one request from the command line (nothing is run) |
| `backend/app/evaluation/`, `backend/evals/`, `backend/scripts/evaluate.py` | Evaluation runner, cases with known right answers, and the scorecard script |
| `backend/app/api/` | Platform routes (`/requests`, `/tools`, `/plans/validate`, `/runs`, `/approvals`) |
| `backend/tests/` | Pytest suite |
| `backend/ruff.toml`, `backend/.coveragerc` | Lint rules and the coverage settings (fails below 90%) |
| `backend/requirements.txt`, `backend/requirements-dev.txt` | Python packages the API needs to run; plus the test and lint tools (pytest, pytest-cov, ruff) |
| `backend/.env.example` | Template for local settings (Groq key, database URL) |
| `frontend/` | React + Vite dashboard (TypeScript, no UI libraries): `src/api/` (API client and types), `src/pages/` (one file per screen), `src/components/`, `src/session/` (demo sign-in); tests next to the code (`*.test.tsx`) and browser tests in `e2e/` |
| `.github/workflows/ci.yml` | Continuous integration: backend, frontend and browser tests on every push |
| `docs/` | This documentation; `docs/images/` holds the screenshots (`npm run screenshots` in `frontend`) |
