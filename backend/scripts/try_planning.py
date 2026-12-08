"""Understand a request and plan it with the real model. Nothing is run.

    python scripts/try_planning.py "My laptop arrived damaged. I purchased it 10 days ago and want a refund." --customer C001
    python scripts/try_planning.py "I'm E102. My December 2025 salary looks wrong." --role hr_analyst
    python scripts/try_planning.py "..." --json        (print the full result as JSON)

Uses GROQ_API_KEY from backend/.env.
"""

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # make "import app" work

from app.config import get_settings  # noqa: E402
from app.llm.client import GroqClient, LLMError  # noqa: E402
from app.planning.planner import plan_request  # noqa: E402
from app.planning.understanding import RequestContext, understand_request  # noqa: E402
from app.registry.registry import get_registry  # noqa: E402


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("text", help="The business request, in quotes")
    parser.add_argument("--customer", help="Customer the agent has open, e.g. C001")
    parser.add_argument("--employee", help="Employee ID, e.g. E102")
    parser.add_argument("--role", default="support_agent",
                        choices=["support_agent", "support_supervisor", "hr_analyst", "employee"])
    parser.add_argument("--json", action="store_true", help="Print the full result as JSON")
    args = parser.parse_args()

    settings = get_settings()
    client = GroqClient.from_settings(settings)
    try:
        understanding = await understand_request(
            client, args.text, context=RequestContext(customer_id=args.customer, employee_id=args.employee)
        )
        result = await plan_request(client, get_registry(), understanding, role=args.role)
    except (LLMError, ValueError) as exc:
        print(f"FAILED: {exc}")
        return 1
    finally:
        await client.aclose()

    if args.json:
        print(result.model_dump_json(indent=2))
        return 0
    print(f"Intent: {understanding.intent} | {understanding.summary}")
    print(f"Result: {result.status}: {result.message}")
    for attempt in result.attempts:
        print(f"  attempt {attempt.attempt}: {'valid' if attempt.valid else 'INVALID'}, "
              f"{attempt.trace.duration_ms} ms, {attempt.trace.prompt_tokens}+{attempt.trace.completion_tokens} tokens")
        for error in attempt.errors:
            print(f"    - [{error.code}] {error.step_id or ''} {error.message}")
    if result.status == "planned":
        plan = result.validation.plan
        print(f"Goal: {plan.goal}")
        for step in plan.steps:
            extra = " [APPROVAL]" if step.requires_approval else ""
            if step.condition:
                extra += f" if {step.condition.ref} {step.condition.operator} {json.dumps(step.condition.value)}"
            print(f"  {step.id} {step.tool}{extra}  inputs={json.dumps(step.inputs)}")
        print(f"Waves: {plan.stages}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
