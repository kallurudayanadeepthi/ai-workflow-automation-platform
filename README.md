# AI Workflow Platform

Portfolio project that will turn a natural-language business request into a validated, auditable workflow. Customer support and payroll will share one execution engine. This repository is a demonstration project, not a production system.

**Current milestone: Phase 1.** The backend answers a health check. The frontend displays that response. No planner, tools, database, or model calls exist yet.

## Layout

| Path | Purpose |
| --- | --- |
| `backend/app/main.py` | FastAPI application and the `/health` route |
| `backend/requirements.txt` | Python packages for the API |
| `backend/.env.example` | Template for local settings (Groq key, database URL) |
| `frontend/` | React + Vite dashboard shell |

## Prerequisites

- Python 3.12
- Node.js 20 or newer
- PostgreSQL (used from a later milestone; any recent version works)
- A free Groq API key from [console.groq.com](https://console.groq.com/keys)

## Configure

Copy `backend/.env.example` to `backend/.env` and fill in your own values. `backend/.env` is git-ignored and must never be committed. If your database password contains `@`, `:`, `/`, `#` or `%`, URL-encode those characters in `DATABASE_URL` (for example `@` becomes `%40`).

## Run the backend

From the repository root in PowerShell:

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --reload --port 8000
```

Open [http://127.0.0.1:8000/health](http://127.0.0.1:8000/health). You should see JSON with `"status": "ok"`. Interactive docs are at [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs).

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

Open the URL Vite prints (normally [http://localhost:5173](http://localhost:5173)). The page requests `/health` from the backend. Start the backend first, or the page will say the API is unreachable.

## Phase 1 check

1. `http://127.0.0.1:8000/health` returns `"phase": "1"`.
2. The Vite page shows the same status.
3. `http://127.0.0.1:8000/docs` lists only `GET /health`.

Next milestone, after this one is confirmed: a tool registry with metadata and two harmless sample tools.
