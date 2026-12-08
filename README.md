# AI Workflow Platform

Portfolio project that will turn a natural-language business request into a validated, auditable workflow. Customer support and payroll will share one execution engine. This repository is a demonstration project, not a production system.

**Current milestone: 7 of 13, human approval.** The backend validates a plan (a JSON list of tool steps) and runs it with one generic LangGraph engine: parallel waves, references between steps, conditions, safe retries and a step-by-step timeline. High-risk steps, such as issuing a refund, pause the run until an authorised reviewer approves or rejects them; the same run then continues from its saved checkpoint. Runs, approvals, audit events and checkpoints are stored in PostgreSQL and survive restarts. There is no LLM yet: plans are written by hand (Milestone 8 adds the planner).

## Layout

| Path | Purpose |
| --- | --- |
| `backend/app/main.py` | FastAPI application, `/health` route, mounts the mock APIs |
| `backend/app/mock_enterprise/` | Simulated CRM and HR/payroll systems |
| `backend/app/mock_enterprise/data/` | Synthetic JSON records (no real people or companies) |
| `backend/app/registry/` | Tool definition format (`base.py`) and the registry (`registry.py`) |
| `backend/app/registry/tools/` | Registered tools for customer support and HR/payroll |
| `backend/app/planning/` | Plan format (`models.py`), validator (`validator.py`), example plans (`examples.py`) |
| `backend/app/security/` | Roles and permissions (`roles.py`), demo sign-in (`auth.py`) |
| `backend/app/approvals/` | Approval records (`models.py`) and the approval rules (`service.py`) |
| `backend/app/engine/` | Workflow engine (`graph.py`), run records (`models.py`), reference resolution (`references.py`) |
| `backend/app/db/` | Tables (`models.py`), run stores (`store.py`), PostgreSQL startup (`setup.py`) |
| `backend/app/config.py` | Settings read from environment variables or `backend/.env` |
| `backend/run.py` | Starts the server (use this instead of calling uvicorn directly) |
| `backend/scripts/check_db.py` | Checks `DATABASE_URL` and creates the test database |
| `backend/app/api/` | Platform routes (`/tools`, `/plans/validate`, `/runs`, `/approvals`) |
| `backend/tests/` | Pytest suite |
| `backend/requirements.txt` | Python packages for the API and tests |
| `backend/.env.example` | Template for local settings (Groq key, database URL) |
| `frontend/` | React + Vite dashboard shell |

## Prerequisites

- Python 3.12
- Node.js 20 or newer
- PostgreSQL 16 or newer, with an empty database named `ai_workflow`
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

Open the URL Vite prints (normally [http://localhost:5173](http://localhost:5173)). The page requests `/health` from the backend. Start the backend first, or the page will say the API is unreachable.

## Simulated enterprise APIs

These stand in for third-party systems such as a CRM or an HR platform. The workflow tools added in later milestones call them over HTTP, the same way they would call a real external API. Created replacements, refunds and notifications are kept in memory and reset when the server restarts.

| System | Route | Purpose |
| --- | --- | --- |
| CRM | `GET /mock/crm/customers/{id}` | Customer profile |
| CRM | `GET /mock/crm/customers/{id}/orders` | A customer's orders, newest first |
| CRM | `GET /mock/crm/orders/{id}` | One order |
| CRM | `GET /mock/crm/policies?policy_type=&category=` | Replacement and refund policies |
| CRM | `POST /mock/crm/replacements` | Create a replacement (idempotent per order) |
| CRM | `GET /mock/crm/orders/{id}/refunds` | Refunds already issued for an order |
| CRM | `POST /mock/crm/refunds` | Issue a refund (idempotent per key; at most one refund per order) |
| CRM | `POST /mock/crm/notifications` | Send a simulated email or SMS |
| HR | `GET /mock/hr/employees/{id}` | Employee record, including sensitive fields |
| HR | `GET /mock/hr/employees/{id}/payroll` | All payroll records |
| HR | `GET /mock/hr/employees/{id}/payroll/{YYYY-MM}` | One month's payroll |
| HR | `GET /mock/hr/salary-structures/{grade}` | Pay structure for a grade |

### Demo data

| Scenario | Data |
| --- | --- |
| Replacement or refund, eligible | Customer `C001`, order `ORD-1001`: laptop bought 10 days ago, delivered 4 days ago, INR 72,000 (above the approval threshold) |
| Replacement, outside window | Customer `C002`, order `ORD-1002`: headphones delivered 45 days ago |
| Replacement, not delivered | Customer `C003`, order `ORD-1003`: chair still shipping |
| Payroll discrepancy | Employee `E102` was promoted from G3 to G4 on 2025-12-01, but December 2025 payroll still applied G3 (INR 70,300 credited instead of 84,400) |
| Payroll, correct with unpaid leave | Employee `E103`, December 2025, 2 loss-of-pay days |

Order dates are stored as "days ago" so the demos stay inside their policy windows whenever the project is run. The electronics refund policy (`POL-RFND-ELEC`) allows refunds within 10 days of delivery for damaged, defective or wrong items (full refund) and for a change of mind (10% restocking fee).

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
| `check_refund_eligibility` | support | `refunds:evaluate` | low | Business rule (window, delivery, reason, not refunded before) |
| `calculate_refund_amount` | support | `refunds:evaluate` | low | Business rule (amount, restocking fee, explanation) |
| `issue_refund` | support | `refunds:issue` | **high** | CRM write (idempotent per run step) |
| `get_employee` | payroll | `employees:read` | low | HR lookup (sensitive fields removed) |
| `get_payroll_record` | payroll | `payroll:read` | low | HR lookup |
| `get_salary_structure_for_month` | payroll | `payroll:read` | low | HR lookup + grade-in-effect rule |
| `calculate_expected_salary` | payroll | `payroll:analyze` | low | Business rule |
| `compare_salary_with_payroll` | payroll | `payroll:analyze` | low | Business rule |

Tool errors say whether a retry could help: network failures and HTTP 5xx are retryable; HTTP 4xx and invalid input are not. Business rules use `Decimal` arithmetic and never call the LLM.

## Plans and validation

A plan is pure data: a goal, a domain and up to 15 steps. Each step names one registered tool, its inputs, the steps it depends on and an optional condition. An input can use an earlier step's result with `$s1.output` or `$s1.output.field`; inside longer text the reference is replaced by its text value. Conditions are a single reference compared with a constant (`equals` / `not_equals`), so a plan can never contain executable logic.

The validator rejects a plan, listing every problem at once, when:

| Code | Problem |
| --- | --- |
| `invalid_plan_format` | The JSON does not match the plan format |
| `unknown_role` | The role is not recognised |
| `duplicate_step_id` | Two steps share an ID |
| `unknown_tool` | The tool is not registered |
| `domain_mismatch` | The tool belongs to another business domain |
| `permission_denied` | The role lacks the tool's permission |
| `unknown_input` / `missing_input` / `invalid_input` | Inputs do not match the tool's input schema |
| `unknown_dependency` / `self_dependency` / `dependency_cycle` | The dependency graph is broken |
| `missing_dependency` | A step uses another step's output without depending on it |
| `invalid_reference` / `invalid_condition` | A reference points at a missing step or a field the tool does not return |
| `untrusted_input` | A protected input (for example the refund `proposal` of `issue_refund`) does not come from the tool that must produce it, so a plan cannot invent a refund amount |

A valid plan comes back with its steps grouped into waves (steps in one wave can run in parallel) and with approval flags. Any step using a high-risk tool always requires human approval; a plan can add approval to other steps but never remove it.

| Role | Permissions |
| --- | --- |
| `support_agent` | orders, policies, replacement and refund evaluation and creation, notifications |
| `support_supervisor` | everything a support agent has, plus approving support actions |
| `hr_analyst` | employee profiles, payroll records, payroll analysis |
| `employee` | none yet |

## Workflow engine

`POST /runs` validates a plan and, only if it is valid, runs it. One LangGraph graph runs every plan; it knows nothing about orders or payroll.

```
START -> schedule --(ready steps)--> run_step x N (parallel) --+
          ^  |                                                 |
          |  +--------------------------------------------------+
          |  |  (only a step needing approval is left)
          |  +--> approval_gate  (pauses: interrupt(), waits for a human)
          +------------+
             |  (nothing left to run)
             v
           finish -> END
```

- **schedule** finds steps whose dependencies have succeeded, skips a step when its condition is false or an upstream step was skipped, parks steps that need approval, and sends the rest to `run_step` together (LangGraph `Send`).
- **run_step** fills in `$step.output` references, calls the tool through `ToolSpec.run` (input and output validated), and records inputs, output, attempts and timing.
- **approval_gate** pauses the run with LangGraph's `interrupt()`. The checkpoint is saved and the request returns. A decision resumes the graph with `Command(resume=...)` at this exact point: steps that already finished are not run again.
- **finish** sets the run status: `completed`, `failed`, `rejected` or `awaiting_approval`.

| Rule | Behaviour |
| --- | --- |
| Retries | Only when the error is retryable **and** the tool is idempotent; up to 3 attempts with growing delays |
| Timeouts | Each tool call is limited (15 s by default); a timeout counts as a retryable error |
| Failure | After a step fails, no new steps start; waiting steps are marked skipped |
| Approval | A step that needs approval never runs until it is approved. Everything that does not need approval runs first; then the run pauses as `awaiting_approval` |
| Rejection | A rejected (or expired) step is marked `rejected`, the steps that depend on it are skipped, and the run ends as `rejected` |

State is checkpointed by LangGraph after every step, keyed by run ID. The engine keeps one shared HTTP client, because creating a client per call costs about 250 ms.

## Human approval

The demo scenario: *"My laptop arrived damaged. I purchased it 10 days ago and want a refund."* The refund plan (`REFUND_PLAN` in `app/planning/examples.py`) finds the order, reads the refund policy, checks eligibility, calculates the refund, then pauses before `issue_refund`. The amount comes from deterministic Python rules, never from the plan or an LLM.

The reviewer sees the run ID, order, product, reason, amount paid, proposed refund, eligibility and an explanation. The approval request records the exact inputs the tool will receive, so what is approved is exactly what runs.

| Endpoint | Purpose |
| --- | --- |
| `POST /runs` | Start a run as the signed-in user (body: `plan`, optional `request_text`) |
| `GET /runs`, `GET /runs/{run_id}` | Run history, limited to the user's domain |
| `GET /approvals?status=&run_id=` | Reviewers see the approvals they could decide; other users see their own requests |
| `GET /approvals/{approval_id}` | One approval with its full request |
| `POST /approvals/{approval_id}/decision` | `{"decision": "approve" \| "reject", "comment": "..."}`: records the decision and resumes the same run |
| `POST /runs/{run_id}/resume` | Recovery only: finishes a run whose decision was saved but whose resume did not complete (for example the server stopped) |

| Rule | Behaviour |
| --- | --- |
| Reviewers | Only users with the domain's approval permission (support supervisors for support); others get `403` |
| Four-eyes | The person who started the run cannot approve it (`403 own_request`) |
| One decision | A decision is saved with `UPDATE ... WHERE status = 'pending'`, so two simultaneous decisions cannot both win; a repeat gets `409 already_decided` |
| Rejection | Needs a reason in `comment` (`422` otherwise); the refund is never issued |
| Expiry | After 24 hours (`APPROVAL_TTL_HOURS`) the approval expires and the run is closed as `rejected`; approving it then returns `409 expired` |
| Exactly once | `issue_refund` sends the idempotency key `<run_id>:<step_id>`; the CRM returns the existing refund for a repeated key and refuses a second refund for the same order |
| Failures | If the refund API fails after approval, the decision stands and the run ends `failed` with the error and attempts recorded; no refund is created |
| Missing checkpoint | If a run's checkpoint is gone, the decision is recorded with `resume_error` and the API returns `409 checkpoint_unavailable` |

### Demo users

**Demo only, not real authentication.** These fixed tokens are public. A real deployment would verify a signed token from the company's identity provider and read the role from it. In Swagger (`/docs`), click **Authorize** and paste a token; click **Logout** there to switch user.

| Token | User | Role | Can approve support actions |
| --- | --- | --- | --- |
| `demo-agent-asha` | agent.asha | support_agent | no |
| `demo-agent-ravi` | agent.ravi | support_agent | no |
| `demo-supervisor-vikram` | supervisor.vikram | support_supervisor | yes |
| `demo-supervisor-neha` | supervisor.neha | support_supervisor | yes |
| `demo-analyst-meera` | analyst.meera | hr_analyst | no (HR only) |
| `demo-employee-arjun` | employee.arjun | employee | no |

### Refund demo (Swagger)

Start the server with `python run.py` and open http://127.0.0.1:8000/docs. Do the rejection first: once ORD-1001 has been refunded, a new refund run for it is correctly found ineligible (restart the server to reset the mock CRM).

Rejection path:

1. **Authorize** as `demo-agent-asha`. `POST /runs`, example **refund** → `201`, `"status": "awaiting_approval"`.
2. **Logout**, **Authorize** as `demo-supervisor-vikram`. `GET /approvals` with `status` = `pending` → copy the `approval_id` (`apr_..._s5`).
3. `POST /approvals/{approval_id}/decision`, example **reject** → `200`; the approval is `rejected` and the run is `rejected`, with `s5` rejected and `s6` skipped.
4. `GET /mock/crm/orders/ORD-1001/refunds` → `[]`: no money moved.

Approval path:

1. As `demo-agent-asha`, start another refund run.
2. As `demo-supervisor-vikram`, approve its new `approval_id` with example **approve** → `200`; the run is `completed`.
3. `GET /mock/crm/orders/ORD-1001/refunds` → exactly one refund of `72000.00` with idempotency key `<run_id>:s5`.
4. Send the same approval again → `409 already_decided`; still one refund.

## Persistence

| Table | Contents |
| --- | --- |
| `workflow_runs` | One row per run: goal, domain, role, who requested it and their request text, status, the validated plan, the latest state of every step, timestamps |
| `approvals` | One row per paused step: the request, who asked, expiry, who decided, when and why, and when the run resumed (or why it could not) |
| `audit_events` | Append-only timeline: one row per event (run started, step started, retried, succeeded, failed, skipped, approval requested, granted, rejected or expired, run finished), with the tool involved, numbered per run |
| `checkpoint*` | LangGraph's own tables (`AsyncPostgresSaver`): the engine state needed to resume a paused run |

After each engine invocation the run is upserted and only new events are appended, so saving the same run twice never duplicates history. `GET /runs` lists history newest first (filters: `status`, `domain`, `limit`, `offset`); `GET /runs/{run_id}` returns one run with its timeline.

Tables are created at startup with SQLAlchemy `create_all`. Because `create_all` never changes a table that already exists, columns added later are added by the idempotent `ALTER TABLE ... ADD COLUMN IF NOT EXISTS` statements in `SCHEMA_UPGRADES` (`app/db/setup.py`), which run on every startup. A longer-lived project would manage schema changes with Alembic migrations.

## Run the tests

From `backend` with the virtual environment active:

```powershell
python -m pytest
```

Database tests use `ai_workflow_test` (never `ai_workflow`) and are skipped when `DATABASE_URL` is not set.

## Milestone 7 check

1. `python -m pytest` reports all tests passed (none skipped).
2. Follow the refund demo above: the rejected run issues no refund; the approved run issues exactly one; a repeated approval returns `409`.
3. Try deciding as `demo-agent-ravi` (`403`) or as the user who started the run (`403 own_request`).
4. Start a refund run, stop the server while it waits for approval, start it again: `GET /approvals` still lists it and approving it completes the same run.

Next milestone: the Groq-powered planner. A natural-language request becomes a plan that goes through the same validator, engine and approvals.
