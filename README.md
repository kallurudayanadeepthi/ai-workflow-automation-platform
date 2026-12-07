# AI Workflow Platform

Portfolio project that will turn a natural-language business request into a validated, auditable workflow. Customer support and payroll will share one execution engine. This repository is a demonstration project, not a production system.

**Current milestone: 3 of 13, tool registry.** The backend serves two mock enterprise systems (CRM/orders and HR/payroll) and a catalogue of 11 registered tools that call them. No planner, workflow engine, database or model calls exist yet.

## Layout

| Path | Purpose |
| --- | --- |
| `backend/app/main.py` | FastAPI application, `/health` route, mounts the mock APIs |
| `backend/app/mock_enterprise/` | Simulated CRM and HR/payroll systems |
| `backend/app/mock_enterprise/data/` | Synthetic JSON records (no real people or companies) |
| `backend/app/registry/` | Tool definition format (`base.py`) and the registry (`registry.py`) |
| `backend/app/registry/tools/` | Registered tools for customer support and HR/payroll |
| `backend/app/api/` | Platform routes (`GET /tools`) |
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

## Tool registry

A tool is an async Python function decorated with `@tool`. Its input and output type hints are Pydantic models, which become the JSON Schemas the planner reads. Each tool also declares a permission, a risk level and whether it is safe to retry. Anything not in the registry cannot run, and there is intentionally no endpoint that runs a tool directly: tools will only run inside a validated workflow.

| Tool | Domain | Permission | Risk | Kind |
| --- | --- | --- | --- | --- |
| `find_customer_order` | support | `orders:read` | low | CRM lookup |
| `get_order` | support | `orders:read` | low | CRM lookup |
| `get_policy` | support | `policies:read` | low | CRM lookup |
| `check_replacement_eligibility` | support | `replacements:evaluate` | low | Business rule |
| `create_replacement` | support | `replacements:create` | **high** | CRM write (idempotent) |
| `send_customer_notification` | support | `notifications:send` | medium | CRM write (not idempotent) |
| `get_employee` | payroll | `employees:read` | low | HR lookup (sensitive fields removed) |
| `get_payroll_record` | payroll | `payroll:read` | low | HR lookup |
| `get_salary_structure_for_month` | payroll | `payroll:read` | low | HR lookup + grade-in-effect rule |
| `calculate_expected_salary` | payroll | `payroll:analyze` | low | Business rule |
| `compare_salary_with_payroll` | payroll | `payroll:analyze` | low | Business rule |

Tool errors say whether a retry could help: network failures and HTTP 5xx are retryable; HTTP 4xx and invalid input are not. Business rules use `Decimal` arithmetic and never call the LLM.

## Run the tests

From `backend` with the virtual environment active:

```powershell
python -m pytest
```

## Milestone 3 check

1. `python -m pytest` reports all tests passed.
2. `http://127.0.0.1:8000/docs` shows `GET /tools`, which lists 11 tools with their schemas.
3. `GET /tools?domain=hr_payroll` lists only the 5 payroll tools.

Next milestone: the plan format and plan validator, which reject any plan that names an unknown tool, passes invalid inputs, has broken dependencies or lacks permission.
