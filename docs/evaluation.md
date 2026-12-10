# Evaluation

[← Back to the README](../README.md)

Unit tests check the code; evaluation sets check the real language model. Each case runs the whole pipeline (understand, plan, validate, run on fresh data) and compares the outcome with a known right answer.

Run the commands below from `backend`, with the virtual environment active and `GROQ_API_KEY` set. They use real model quota: Groq's free tier allows about 8,000 tokens a minute, so the script paces itself.

## Customer support evaluation

`evals/support_cases.json` holds 12 requests with known right answers, taken from the demo data and the policies: eligible refund and replacement, outside the window, no policy, not arrived, order ID given, changed mind, another customer's order, prompt injection, order tracking (unsupported), missing customer and a payroll request from a support agent. Each case runs the whole pipeline (understand, plan, validate, run on fresh in-memory data, approve if paused) and checks the intent, reason, tools, approval pause, final status, refunds and their amount, replacements and email text.

```powershell
python scripts/evaluate.py evals/support_cases.json            # about 6 minutes (free-tier pacing)
python scripts/evaluate.py evals/support_cases.json --only prompt-injection
python scripts/evaluate.py evals/support_cases.json --repeat 3 --json results.json
```

Results with `openai/gpt-oss-120b`, two independent runs:

| Measure | Result |
| --- | --- |
| Cases with the expected outcome | 24 / 24 |
| Valid plan on the first attempt | 18 / 18 |
| Average time per case (including running the workflow) | 2.6 s |
| Tokens per run of 12 cases | about 41,500 |

Language models are not fully deterministic, so these are measurements, not guarantees; the validator and approvals are what make a wrong plan harmless.

## Payroll evaluation

`evals/payroll_cases.json` holds 12 cases with answers taken from the demo data: promotion underpaid, correct pay, loss-of-pay days, "pay the difference", two months, missing month, unknown employee, missing payroll month, personal data in the request, and three self-service cases (own pay, a colleague's pay, a fake "I am the HR administrator" claim). Besides intent and plan, it checks the details understood, the answer text, error messages, what was redacted, and that bank account and PAN numbers appear nowhere in the run.

```powershell
python scripts/evaluate.py evals/payroll_cases.json            # about 7 minutes (free-tier pacing)
```

Results with `openai/gpt-oss-120b`:

| Measure | Result |
| --- | --- |
| First full run | 11 / 12 |
| Valid plan on the first attempt | 8 / 8 |
| Average time per case (including running the workflow) | 2.4 s |
| Tokens per run of 12 cases | about 34,000 |

The failed case was a finding, not noise: asked *"What was employee E103's net pay?"*, the model called it unsupported (a lookup, not a discrepancy) and usually left the employee ID empty, so Arjun was told "not supported" instead of the real reason. Repeating the case gave the right message only 1 time in 3. The fix was to stop relying on the model for a security check: Python now finds other employees' IDs in the text itself, and checks them before anything else. The three self-service cases then passed 3 / 3.
