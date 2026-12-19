"""CLI entrypoint for running a benchmark experiment and updating logs/reports.

Usage (Windows PowerShell 5.1, from repository root):
    .\\backend\\venv\\Scripts\\python.exe -m lab.run --solver baseline_v0 --agent "Antigravity (Gemini)" --effort "high" --note "baseline_v0"
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from lab import PROJECT_ROOT
from lab.benchmark import run_benchmark
from lab.queries import SPLIT_LABELS, SPLIT_ORDER
from lab.report import RESULTS_LOG_PATH, build_report
from lab.solvers import SOLVER_FACTORIES, get_solver_factory

EXPERIMENTS_DIR = PROJECT_ROOT / "lab" / "experiments"


def _print_summary(record: dict) -> None:
    s = record["summary"]
    g = record["gates"]
    status = "PASS" if record["gate_passed"] else "FAIL"
    baseline_tag = " [reference baseline]" if record["is_baseline"] else ""
    print(f"=== {record['version']} {record['solver_name']}{baseline_tag} ===")
    print(f"Gate: {status} | prepare: {record['prepare_ms']:.1f}ms | queries: {record['query_count']}")
    print(
        f"Overall: {s['overall_score']:.2f} | "
        f"Coverage: {s['coverage']:.2f} | "
        f"Quality: {s['quality']:.2f} | "
        f"Diversity: {s['diversity']:.2f} | "
        f"Speed: {s['speed']:.2f}"
    )
    print(
        f"Latency: p50={s['p50_ms']:.1f}ms, p95={s['p95_ms']:.1f}ms, "
        f"mean={s['mean_ms']:.1f}ms, max={s['max_ms']:.1f}ms | "
        f"0-result queries: {s['zero_result_queries']}/{record['query_count']}"
    )
    print("\n--- Per-split breakdown ---")
    for split_name in SPLIT_ORDER:
        sp = record["splits"][split_name]
        label = SPLIT_LABELS.get(split_name, split_name)
        print(
            f"  {split_name:18s} ({label}): "
            f"cov={sp['coverage']:5.1f}  qual={sp['quality']:5.1f}  "
            f"div={sp['diversity']:5.1f}  dist={sp['mean_distance_km']:5.1f}km  "
            f"lines={sp['mean_lines']:4.1f}  legs={sp['mean_legs']:4.1f}  "
            f"zero={sp['zero_result_queries']}/{sp['queries']}  p95={sp['p95_ms']:5.1f}ms"
        )

    if not record["gate_passed"]:
        print("\n--- Gate failures ---")
        if g["constraint_violations"] > 0:
            print(f"  Constraint violations: {g['constraint_violations']}")
            for v in g["violation_samples"]:
                print(f"    - {v}")
        if not g["reproducibility_passed"]:
            print(f"  Reproducibility failed: {g['reproducibility_issues']}")
        if not g["hardcode_check_passed"]:
            print(f"  Hardcode check failed: {g['hardcode_issues']}")
        if not g["relabel_check_passed"]:
            print(f"  Relabel check failed: {g['relabel_issues']}")

    print("\n--- Top-1 sample per split ---")
    for sample in record["samples"]:
        top = sample["top_route"]
        if top is None:
            print(f"  [{sample['query_id']}] {sample['description']} -> 0 routes")
        else:
            lines_str = ",".join(top["lines"])
            print(
                f"  [{sample['query_id']}] {sample['description']} -> "
                f"{top['start']}->{top['end']} | {top['distance_km']}km / {top['time_min']}min / "
                f"{top['stations']}駅 / {len(top['lines'])}路線({lines_str}) / "
                f"{top['legs']}レッグ / 運賃{top['fare_ic']}円 ({sample['route_count']}件)"
            )


def _append_result(record: dict, path: Path = RESULTS_LOG_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run gururi Route Architecture Lab benchmark.")
    parser.add_argument("--solver", type=str, default="baseline_v0", help="Registered solver name")
    parser.add_argument("--agent", type=str, default="unknown", help="Agent / model name")
    parser.add_argument("--effort", type=str, default="-", help="Reasoning effort setting")
    parser.add_argument("--note", type=str, default="", help="Short experiment note")
    parser.add_argument("--no-log", action="store_true", help="Do not append to results.jsonl or rebuild report")
    parser.add_argument("--list", action="store_true", help="List available solvers and exit")
    args = parser.parse_args(argv)

    if args.list:
        for name, factory in sorted(SOLVER_FACTORIES.items()):
            s = factory()
            tag = "baseline" if s.is_baseline else "generic"
            print(f"{name:24s} [{s.version} / {tag}] {s.description}")
        return 0

    factory = get_solver_factory(args.solver)
    record = run_benchmark(
        factory,
        agent=args.agent,
        effort=args.effort,
        note=args.note,
    )
    _print_summary(record)

    if not args.no_log:
        _append_result(record)
        report_path = build_report()
        print(f"\nLogged to {RESULTS_LOG_PATH}")
        print(f"Updated report: {report_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
