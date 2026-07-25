from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

from .simulation import DigitalTwin


def write_csv(path: Path, rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader(); writer.writerows(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run EcoLoop baseline vs grid-aware closed loop.")
    parser.add_argument("--days", type=int, default=7)
    parser.add_argument("--output", default="outputs/latest")
    args = parser.parse_args()
    output = Path(args.output); output.mkdir(parents=True, exist_ok=True)
    hours = args.days * 24
    base, agent = DigitalTwin("baseline"), DigitalTwin("agent")
    baseline_metrics, agent_metrics = base.run(hours), agent.run(hours)
    reduction = round(100 * (baseline_metrics["total_kwh"] - agent_metrics["total_kwh"]) / baseline_metrics["total_kwh"], 2)
    summary = {"baseline": baseline_metrics, "agent": agent_metrics, "energy_reduction_pct": reduction,
               "carbon_avoided_kg": round(baseline_metrics["total_co2_kg"] - agent_metrics["total_co2_kg"], 2),
               "cost_saved": round(baseline_metrics["total_cost"] - agent_metrics["total_cost"], 2)}
    (output / "metrics.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    write_csv(output / "baseline_telemetry.csv", base.rows)
    write_csv(output / "telemetry.csv", agent.rows)
    with (output / "decision_ledger.jsonl").open("w", encoding="utf-8") as f:
        for decision in agent.ledger:
            f.write(json.dumps(decision.json()) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
