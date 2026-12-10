"""Run an evaluation set against the real model and print a scorecard.

    python scripts/evaluate.py evals/support_cases.json
    python scripts/evaluate.py evals/support_cases.json --only refund-damaged-laptop
    python scripts/evaluate.py evals/payroll_cases.json
    python scripts/evaluate.py evals/support_cases.json --repeat 3 --json evals/results.json

Each case is understood and planned by the real model (GROQ_API_KEY in
backend/.env), then run on fresh in-memory mock data; runs that pause are
approved. The PostgreSQL databases are not used.

Groq's free tier allows 8,000 tokens a minute, so cases are spaced out
(--pause); a full run takes about 6-7 minutes.
"""

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # make "import app" work

from app.config import get_settings  # noqa: E402
from app.evaluation.runner import (  # noqa: E402
    EvaluationReport,
    evaluate_case,
    format_report,
    in_process_http_factory,
    load_cases,
)
from app.llm.client import GroqClient  # noqa: E402
from app.main import app  # noqa: E402
from app.registry.registry import build_default_registry  # noqa: E402


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("cases", help="Path to a cases file, e.g. evals/support_cases.json")
    parser.add_argument("--only", nargs="*", help="Run only these case IDs")
    parser.add_argument("--repeat", type=int, default=1, help="Run every case this many times")
    parser.add_argument("--pause", type=float, default=30.0, help="Seconds between cases (rate limit)")
    parser.add_argument("--json", help="Also save the full results to this file")
    args = parser.parse_args()

    cases = load_cases(args.cases)
    if args.only:
        cases = [c for c in cases if c.id in args.only]
    settings = get_settings()
    llm = GroqClient.from_settings(settings)
    registry = build_default_registry()
    http = in_process_http_factory(app)

    results = []
    total = len(cases) * args.repeat
    try:
        for n in range(total):
            case = cases[n % len(cases)]
            if n:
                await asyncio.sleep(args.pause)
            print(f"[{n + 1}/{total}] {case.id} ...", flush=True)
            results.append(await evaluate_case(llm, registry, case, http))
    finally:
        await llm.aclose()

    report = EvaluationReport(model=llm.model, results=results)
    print()
    print(format_report(report))
    if args.json:
        Path(args.json).write_text(report.model_dump_json(indent=2), encoding="utf-8")
        print(f"\nSaved {args.json}")
    return 0 if report.passed == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main(), loop_factory=asyncio.SelectorEventLoop))
