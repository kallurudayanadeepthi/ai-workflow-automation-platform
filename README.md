# AI Workflow Platform

Portfolio project that will turn a natural-language business request into a validated, auditable workflow. Customer support and payroll will share one execution engine. This repository is a demonstration project, not a production system.

**Current milestone: 2 of 13, simulated enterprise APIs.** The backend serves a health check plus two mock enterprise systems (CRM/orders and HR/payroll) backed by synthetic data. No planner, tools, database or model calls exist yet.

## Layout

| Path | Purpose |
| --- | --- |
| `backend/app/main.py` | FastAPI application, `/health` route, mounts the mock APIs |
| `backend/app/mock_enterprise/` | Simulated CRM and HR/payroll systems |
| `backend/app/mock_enterprise/data/` | Synthetic JSON records (no real people or companies) |
| `backend/tests/` | Pytest suite |
| `backend/requirements.txt` | Python packages for the API and tests |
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

## Simulated enterprise APIs

These stand in for third-party systems such as a CRM or an HR platform. The workflow tools added in later milestones call them over HTTP, the same way they would call a real external API. Created replacements and notifications are kept in memory and reset when the server restarts.

| System | Route | Purpose |
| --- | --- | --- |
| CRM | `GET /mock/crm/customers/{id}` | Customer profile |
| CRM | `GET /mock/crm/customers/{id}/orders` | A customer's orders, newest first |
| CRM | `GET /mock/crm/orders/{id}` | One order |
| CRM | `GET /mock/crm/policies?policy_type=&category=` | Replacement and refund policies |
| CRM | `POST /mock/crm/replacements` | Create a replacement (idempotent per order) |
| CRM | `POST /mock/crm/notifications` | Send a simulated email or SMS |
| HR | `GET /mock/hr/employees/{id}` | Employee record, including sensitive fields |
| HR | `GET /mock/hr/employees/{id}/payroll` | All payroll records |
| HR | `GET /mock/hr/employees/{id}/payroll/{YYYY-MM}` | One month's payroll |
| HR | `GET /mock/hr/salary-structures/{grade}` | Pay structure for a grade |

### Demo data

| Scenario | Data |
| --- | --- |
| Replacement, eligible | Customer `C001`, order `ORD-1001`: laptop delivered 4 days ago, INR 72,000 (above the approval threshold) |
| Replacement, outside window | Customer `C002`, order `ORD-1002`: headphones delivered 45 days ago |
| Replacement, not delivered | Customer `C003`, order `ORD-1003`: chair still shipping |
| Payroll discrepancy | Employee `E102` was promoted from G3 to G4 on 2025-12-01, but December 2025 payroll still applied G3 (INR 70,300 credited instead of 84,400) |
| Payroll, correct with unpaid leave | Employee `E103`, December 2025, 2 loss-of-pay days |

Order dates are stored as "days ago" so the replacement demo stays inside its 30-day window whenever the project is run.

## Run the tests

From `backend` with the virtual environment active:

```powershell
python -m pytest
```

## Milestone 2 check

1. `python -m pytest` reports all tests passed.
2. `http://127.0.0.1:8000/docs` shows the **Mock CRM** and **Mock HR & Payroll** groups.
3. `GET /mock/crm/orders/ORD-1001` returns the laptop order.
4. `GET /mock/hr/employees/E102/payroll/2025-12` shows `"grade_applied": "G3"`.

Next milestone: a tool registry, where each tool declares its description, input and output schemas, required permission and risk level.
