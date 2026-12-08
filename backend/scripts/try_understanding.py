"""Send one request to the real model and print what it understood.

    python scripts/try_understanding.py "My laptop arrived damaged. I purchased it 10 days ago and want a refund." --customer C001
    python scripts/try_understanding.py "I'm E102 and my December 2025 salary looks wrong."

Uses GROQ_API_KEY from backend/.env. Nothing is run or stored.
"""

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # make "import app" work

from app.config import get_settings  # noqa: E402
from app.llm.client import GroqClient, LLMError  # noqa: E402
from app.planning.understanding import RequestContext, understand_request  # noqa: E402


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("text", help="The business request, in quotes")
    parser.add_argument("--customer", help="Customer the agent has open, e.g. C001")
    parser.add_argument("--employee", help="Employee ID, e.g. E102")
    args = parser.parse_args()

    settings = get_settings()
    client = GroqClient.from_settings(settings)
    try:
        result = await understand_request(
            client, args.text, context=RequestContext(customer_id=args.customer, employee_id=args.employee)
        )
    except (LLMError, ValueError) as exc:
        print(f"FAILED: {exc}")
        return 1
    finally:
        await client.aclose()
    print(result.model_dump_json(indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
