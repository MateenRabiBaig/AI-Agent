"""Run from the backend directory: python -m evals.cli [--only NAME] [--repeat N] [--delay S]

Uses the real model and a throw-away database. Costs API quota: use --delay on free tiers.
"""
import argparse
import asyncio
import sys
import tempfile
from pathlib import Path

from app.bootstrap import build_container
from app.core.config import get_settings
from app.db.database import Database
from evals.runner import format_report, run_all
from evals.scenarios import SCENARIOS


class DbProbe:
    def __init__(self, db: Database) -> None:
        self._db = db

    def _count(self, table: str) -> int:
        with self._db.connect() as conn:
            return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]   # table names are constants below

    def count_leads(self) -> int:
        return self._count("leads")

    def count_consultations(self) -> int:
        return self._count("consultation_requests")


async def _run(container, probe, scenarios, repeat, delay):
    try:
        return await run_all(container.chat, probe, scenarios, repeat=repeat, delay=delay)
    finally:
        await container.aclose()      # close HTTP connections before the event loop ends (fixes the Windows exit traceback)


def main() -> int:
    parser = argparse.ArgumentParser(description="Behavioural evaluation of the agent")
    parser.add_argument("--only", action="append", help="scenario name (repeatable)")
    parser.add_argument("--repeat", type=int, default=1, help="runs per scenario, to measure flakiness")
    parser.add_argument("--delay", type=float, default=2.0, help="seconds between model calls (rate limits)")
    parser.add_argument("--list", action="store_true", help="list scenarios and exit")
    args = parser.parse_args()

    if args.list:
        for s in SCENARIOS:
            print(f"{s.name:<28} {s.description}")
        return 0
    chosen = [s for s in SCENARIOS if not args.only or s.name in args.only]
    unknown = set(args.only or []) - {s.name for s in SCENARIOS}
    if unknown:
        print(f"Unknown scenario(s): {sorted(unknown)}. Use --list.", file=sys.stderr)
        return 2

    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "eval.db"
        settings = get_settings().model_copy(update={"database_path": db_path, "admin_api_key": None})
        container = build_container(settings)
        print(f"Model: {settings.llm_model}   scenarios: {len(chosen)}   repeat: {args.repeat}   (throw-away DB)\n")
        results = asyncio.run(_run(container, DbProbe(Database(db_path)), chosen, args.repeat, args.delay))
    print(format_report(results))
    failures = sum(r.status == "fail" for runs in results.values() for r in runs)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
