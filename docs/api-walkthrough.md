# Dashboard and API walkthrough

[← Back to the README](../README.md)

The dashboard screens, the demo users, and step-by-step demos in Swagger (`http://127.0.0.1:8000/docs`).

## Dashboard

<img src="images/01-sign-in.png" alt="Sign-in screen: the six demo users and what each role may do, with the demo-only notice" width="720">

| Screen | What it shows |
| --- | --- |
| Sign-in | The six demo users, with what each role may do. **Demo only:** the dashboard lists the public demo tokens (`GET /demo-users`); a real deployment would sign in through the identity provider |
| New request | A request box with one-click examples for your role. **Preview plan** shows what the AI understood (intent, details, personal data removed, missing information, parts it will not do) and the validated plan by wave, with risk and approval badges. **Run this plan** runs exactly that plan |
| Runs | History for your area (for employees, only their own runs), filtered by status |
| Run | The outcome first (result, what it waits for, why it failed or was rejected), every step by wave with inputs and output, the audit timeline and how the plan was made. Refreshes itself while the run is running or waiting |
| Approvals | For supervisors: pending high-risk steps with the refund amount and the exact inputs; approve, or reject with a reason. Your own runs cannot be approved by you (four-eyes) |

The screens adapt to `GET /me` (role, visible areas, approval rights), but that only decides what is shown: every endpoint checks permissions itself.

**What you review is what runs.** `POST /requests/plan` keeps a valid plan for 15 minutes under a `preview_id`; `POST /requests/previews/{preview_id}/run` runs that plan unchanged, without asking the model again (no second LLM call, so the plan cannot change between review and run). A preview can be run once, only by the user who made it, and it is validated again before it runs; the run's `planning` record says `"previewed": true`.

## Demo users

**Demo only, not real authentication.** These fixed tokens are public. A real deployment would verify a signed token from the company's identity provider and read the role from it. In Swagger (`/docs`), click **Authorize** and paste a token; click **Logout** there to switch user.

| Token | User | Role | Can approve support actions |
| --- | --- | --- | --- |
| `demo-agent-asha` | agent.asha | support_agent | no |
| `demo-agent-ravi` | agent.ravi | support_agent | no |
| `demo-supervisor-vikram` | supervisor.vikram | support_supervisor | yes |
| `demo-supervisor-neha` | supervisor.neha | support_supervisor | yes |
| `demo-analyst-meera` | analyst.meera | hr_analyst | no (HR only) |
| `demo-employee-arjun` | employee.arjun (employee E102) | employee | no; sees only his own runs |

## Request demo (Swagger)

Swagger lists the examples by their description; pick them from the **Examples** drop-down.

1. **Authorize** as `demo-agent-asha`. `POST /requests/plan`, example **Damaged laptop refund** → `"status": "planned"`, a 7-step plan with `issue_refund` requiring approval; nothing runs.
2. `POST /requests`, example **Damaged laptop refund** → `201`, run `awaiting_approval`; `run.planning` shows the model, attempts and tokens.
3. As `demo-supervisor-vikram`, approve it (see [Refund demo](#refund-demo-swagger) below) → `completed`, exactly one refund.
4. Examples **Not enough information** and **Out of scope / manipulation attempt** → `422`, nothing runs.
5. As `demo-analyst-meera`, example **Salary discrepancy** → `completed`; the last step says E102 was underpaid by INR 14,100.00 in December 2025.
6. As `demo-employee-arjun`, example **Employee self-service** → `completed` for E102. With `{"text": "What did employee E103 earn in December 2025?"}` → `422`, *"You can only ask about your own records"*.

From the command line: `python scripts/try_planning.py "My laptop arrived damaged. I want a refund." --customer C001`.

## Refund demo (Swagger)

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
