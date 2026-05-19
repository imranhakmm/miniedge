"""Run a full MiniEdge scenario and print the EOD report location."""

from __future__ import annotations

import argparse
from pathlib import Path

from miniedge.harness import SCENARIOS, run_scenario_sync

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    """Parse scenario flags, run the full harness, and print a concise summary."""
    parser = argparse.ArgumentParser(description="Run a MiniEdge scenario.")
    parser.add_argument("--scenario", default="calm_market", choices=sorted(SCENARIOS))
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--minutes", type=int, default=5)
    parser.add_argument("--speed", type=float, default=500.0)
    args = parser.parse_args()

    result = run_scenario_sync(
        args.scenario,
        seed=args.seed,
        minutes=args.minutes,
        speed=args.speed,
    )
    report = result.report
    print("MiniEdge scenario complete")
    print(f"scenario={report.scenario} seed={report.seed} run_id={report.run_id}")
    print(f"hypothesis={report.hypothesis}")
    print(
        "trades="
        f"{report.total_trades} booked={report.booked_trades} rejected={report.rejected_trades} "
        f"rfq_capture={report.rfq_capture_rate:.1%}"
    )
    print(f"channels={report.volume_by_channel}")
    print(f"report_json={report.json_report_path}")
    print(f"report_md={report.markdown_report_path}")
    print(f"edge_state={Path(report.output_dir) / 'edge_state.json'}")


if __name__ == "__main__":
    main()
