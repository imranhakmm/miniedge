"""Regenerate or display a MiniEdge scenario EOD report."""

from __future__ import annotations

import argparse
from pathlib import Path

from miniedge.analytics import load_report
from miniedge.harness import latest_run_dir, replay_scenario

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    """Build a report from a saved event log, defaulting to the latest scenario run."""
    parser = argparse.ArgumentParser(description="Generate a MiniEdge EOD report.")
    parser.add_argument("--run-dir", type=Path, default=None)
    parser.add_argument("--event-log", type=Path, default=None)
    args = parser.parse_args()

    run_dir = args.run_dir or latest_run_dir()
    event_log = args.event_log
    if event_log is None:
        if run_dir is None:
            raise SystemExit("no scenario run found; run `make demo` first")
        event_log = run_dir / "events.jsonl"
    report = replay_scenario(event_log)
    loaded = load_report(report.json_report_path)

    print("MiniEdge EOD report")
    print(f"scenario={loaded.scenario} seed={loaded.seed} run_id={loaded.run_id}")
    print(f"booked={loaded.booked_trades} rejected={loaded.rejected_trades}")
    print(f"rfq_capture_rate={loaded.rfq_capture_rate:.1%}")
    print(f"json={loaded.json_report_path}")
    print(f"markdown={loaded.markdown_report_path}")
    print(f"duckdb={loaded.duckdb_path}")


if __name__ == "__main__":
    main()
