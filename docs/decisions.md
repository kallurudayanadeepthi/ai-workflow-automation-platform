# Design decisions

[← Back to the README](../README.md)

The choices that shaped the platform, why they were made, and what they cost. Most of them follow from one rule: **the AI decides what should happen; the application controls how.**

## Plans are data, not code

**Decision.** The model writes a JSON plan: tool names, inputs, dependencies, simple conditions and references such as `$s4.output`. It never writes code, and the engine never runs anything that is not a registered tool.

**Why.** Every plan can be validated before it runs: tool exists, user may use it, inputs match the schema, references point at real outputs, no cycles. Generated code can't be checked like that.

**Trade-off.** Less flexible: a new capability needs a new tool, written and tested by a developer. For actions that move money, that is the point.

## Understand first, then plan, with Python in between

**Decision.** Two model calls. The first extracts intent and details (customer, order, reason, days). Python rules then decide what is missing, whether the request is supported, and whether it is within the user's scope. Only then does the second call write a plan.

**Why.** Most bad requests (missing customer, unsupported, manipulation) stop before any plan exists, with a clear reason. The planner sees a small, checked set of facts instead of raw text.

**Trade-off.** Two calls cost about 3,500–5,000 tokens and 3–4 seconds per request. On Groq's free tier that allows about two requests a minute.

## Strict structured output, then validate anyway

**Decision.** The model must answer in Groq's strict JSON-schema mode, and the answer is validated again with Pydantic and by the plan validator. An invalid plan goes back to the model once, with the validator's errors; if it is still invalid, nothing runs.

**Why.** Schema mode removes most formatting failures; the validator catches the rest, including plans that are well-formed but not allowed. One repair attempt fixes most mistakes without hiding a model that keeps getting it wrong.

**Trade-off.** Ties the client to providers with structured outputs. The repair attempt adds a second call when it is needed.

## Numbers come from Python, not the model

**Decision.** Eligibility and refund amounts are calculated by business-rule tools using `Decimal`. `issue_refund` accepts only a proposal produced by `calculate_refund_amount` (the validator's `untrusted_input` rule), and re-checks it against the live order before paying.

**Why.** A model can be wrong, or talked into a number. A rule cannot.

**Trade-off.** Every policy change is a code change. In a real company those rules would come from a policy service, still outside the model.

## Pause for a person with LangGraph `interrupt()`

**Decision.** High-risk steps go through an approval gate that pauses the run with LangGraph's `interrupt()`. The state is checkpointed in PostgreSQL. A supervisor's decision is saved first, then resumes the same run at the same point; steps that already ran are not run again.

**Why.** Approval can take hours. The run must survive restarts, and must not redo lookups or send a second email when it continues. A recovery endpoint (`POST /runs/{id}/resume`) finishes a run whose decision was saved but whose resume did not complete.

**Trade-off.** More moving parts: checkpoint tables, a recovery path, and expiry for approvals nobody answers.

## Exactly one refund, even when things go wrong

**Decision.** Three layers. A decision is saved with `UPDATE … WHERE status = 'pending'`, so two clicks cannot both win. `issue_refund` sends the idempotency key `<run_id>:<step_id>`, so a retry returns the same refund. The CRM allows one refund per order, so two separate runs cannot both pay. The engine retries a step only when the error is retryable **and** the tool is idempotent.

**Why.** Double payment is the worst failure for this workflow, and its causes are different (double click, network retry, two agents), so each layer handles one.

**Trade-off.** Tools must declare whether they are idempotent. A customer email is not, so a failed email is reported, never resent automatically.

## What you review is what runs

**Decision.** **Preview plan** stores the validated plan under a `preview_id` for 15 minutes. **Run this plan** sends only that ID; the server runs the stored plan, validated again, once, and only for the user who previewed it. The model is not asked again.

**Why.** Asking the model a second time could produce a different plan from the one the agent approved.

**Trade-off.** Previews live in one process's memory. Several servers would need a shared store such as Redis.

## Security checks never depend on the model

**Decision.** Who the user is, which customer or employee a request is about, and what the user may do are decided by Python, from the sign-in and the agent's screen, never from the model's output.

**Why.** Found the hard way. In the payroll evaluation the model classified *"What was employee E103's net pay?"* (asked by employee E102) as unsupported, and usually left the employee ID empty. The colleague check relied on that field, so it never fired. The request was still refused, but only because the model happened to call it unsupported, and the user was given the wrong reason. Python now finds other employee IDs in the text itself, before the model's answer is used.

**Trade-off.** None worth keeping. The model may help understand a request; it must never be what stands between a user and data they may not see.

## A business "no" is not a failure

**Decision.** Outside the refund window, no policy for the category, not yet delivered: the run **completes**, and the customer is emailed an explanation written from the failed checks.

**Why.** Those are correct outcomes, and the customer deserves an answer. Failed runs are kept for real problems (a system down, a missing record), so they can be monitored and alerted on.

## Enterprise systems are called over HTTP

**Decision.** The simulated CRM and HR systems are separate routes, and tools call them over HTTP through one shared client, exactly as they would call a real API.

**Why.** Tools face real integration problems: timeouts, `4xx` vs `5xx`, retries, idempotency keys. Swapping in a real system means changing a URL and credentials, not the tools.

**Trade-off.** Slower than calling functions directly (one shared client avoids paying about 250 ms per call to create one).

## Test the platform without the model, measure the model separately

**Decision.** Unit and API tests script the model (`FakeLLM`). Browser tests use an opt-in scripted mode (`LLM_MODE=scripted`, off by default, with a warning). The real model is measured by evaluation sets: requests with known right answers, run through the whole pipeline.

**Why.** Tests must be fast, free and repeatable; a model is none of those. Mixing them gives flaky tests and still says little about model quality. The evaluation set answers that question directly: 24 / 24 expected outcomes over two runs of the support cases.

**Trade-off.** CI does not prove the real model still behaves; the evaluation set has to be rerun after prompt or model changes, by hand, using quota.

## An open-weight model on Groq

**Decision.** `openai/gpt-oss-120b` on Groq, with low reasoning effort, through a small `httpx` client instead of an SDK. The model is one setting (`GROQ_MODEL`).

**Why.** Fast, strict JSON-schema support, a free tier suited to a demo, and an open-weight model a company could also host itself. Low reasoning effort keeps a request at about 3.5 s and within the per-minute token limit; the evaluation results above were measured with it.

**Trade-off.** Free-tier limits shape the demo: about two requests a minute, and evaluation runs paced to match.

## With more time

- Real sign-in through an identity provider, with roles from group membership.
- Previews and rate limits in Redis; database migrations with Alembic.
- Tracing (OpenTelemetry) across model calls, steps and tool calls; alerts on failed runs and expiring approvals.
- Run the evaluation set automatically on prompt or model changes, and track results over time.
- A policy service, so business rules change without a deploy.
