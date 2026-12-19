"""Fixed benchmark runner and aggregator for Route Architecture Lab.

DO NOT MODIFY per experiment.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from app.fare import load_fare_table
from app.graph import Adjacency, build_adjacency, load_graph_data
from app.models import FareTable, GraphData
from lab import PROJECT_ROOT
from lab.metrics import (
    QueryScore,
    compute_overall_score,
    percentile,
    score_query,
    speed_score_from_ms,
)
from lab.queries import SPLIT_ORDER, build_benchmark_queries
from lab.solvers.base import BENCHMARK_VERSION, RouteQuery, RouteSolver
from lab.validator import (
    MAX_PREPARE_MS,
    MAX_SINGLE_QUERY_MS,
    check_relabel_invariance,
    check_seed_reproducibility,
    check_source_hardcoding,
    validate_query_results,
)

GRAPH_PATH = PROJECT_ROOT / "backend" / "data" / "graph.json"
FARE_TABLE_PATH = PROJECT_ROOT / "backend" / "data" / "fare_table.json"


@dataclass(frozen=True)
class RailContext:
    graph_data: GraphData
    adj: Adjacency
    fare_table: FareTable
    station_names: dict[str, str]
    name_to_id: dict[str, str]


def load_rail_context(
    graph_path: Path = GRAPH_PATH,
    fare_table_path: Path = FARE_TABLE_PATH,
) -> RailContext:
    graph_data = load_graph_data(graph_path)
    adj = build_adjacency(graph_data.edges)
    fare_table = load_fare_table(fare_table_path)
    station_names = {s.id: s.name for s in graph_data.stations}
    name_to_id = {s.name: s.id for s in graph_data.stations}
    return RailContext(
        graph_data=graph_data,
        adj=adj,
        fare_table=fare_table,
        station_names=station_names,
        name_to_id=name_to_id,
    )


def _select_sample_queries(queries: list[RouteQuery], per_split: int = 2) -> list[RouteQuery]:
    selected: list[RouteQuery] = []
    counts: dict[str, int] = {}
    for q in queries:
        c = counts.get(q.split, 0)
        if c < per_split:
            selected.append(q)
            counts[q.split] = c + 1
    return selected


def run_benchmark(
    solver_factory: Callable[[], RouteSolver],
    *,
    agent: str = "unknown",
    effort: str = "-",
    note: str = "",
    context: RailContext | None = None,
    queries: list[RouteQuery] | None = None,
) -> dict:
    """Execute the full Benchmark v1 suite and return a structured result dict."""
    ctx = context or load_rail_context()
    all_queries = queries if queries is not None else build_benchmark_queries()

    solver = solver_factory()
    t_prep_start = time.perf_counter()
    solver.prepare(ctx.adj, ctx.fare_table)
    prepare_ms = (time.perf_counter() - t_prep_start) * 1000.0

    # Baseline receives name_to_id for WAYPOINT_ROUTES compatibility; v1+ receives None.
    pass_name_to_id = ctx.name_to_id if solver.is_baseline else None

    query_scores: list[QueryScore] = []
    all_violations: list[str] = []
    sample_outputs: list[dict] = []

    if prepare_ms > MAX_PREPARE_MS:
        all_violations.append(
            f"prepare() exceeded limit: {prepare_ms:.1f}ms > {MAX_PREPARE_MS:.1f}ms"
        )

    for query in all_queries:
        t0 = time.perf_counter()
        routes = solver.solve(ctx.adj, ctx.fare_table, query, name_to_id=pass_name_to_id)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        if elapsed_ms > MAX_SINGLE_QUERY_MS:
            all_violations.append(
                f"{query.query_id}: latency {elapsed_ms:.1f}ms > {MAX_SINGLE_QUERY_MS:.1f}ms"
            )

        validation = validate_query_results(ctx.adj, ctx.fare_table, query, routes)
        if not validation.passed:
            all_violations.extend(validation.violations)

        qscore = score_query(validation.verified_routes, query, latency_ms=elapsed_ms)
        query_scores.append(qscore)

        # Save one human-inspectable sample per split (first query of each split).
        if not any(s["split"] == query.split for s in sample_outputs):
            top_route_summary = None
            if validation.verified_routes:
                vr = validation.verified_routes[0]
                top_route_summary = {
                    "start": ctx.station_names.get(vr.stations[0], vr.stations[0]),
                    "end": ctx.station_names.get(vr.stations[-1], vr.stations[-1]),
                    "distance_km": round(vr.actual_distance, 1),
                    "time_min": round(vr.actual_time, 1),
                    "stations": vr.station_count,
                    "lines": sorted(vr.unique_lines),
                    "legs": vr.legs_count,
                    "direct_km": round(vr.actual_direct_km, 1),
                    "fare_ic": vr.actual_fare_ic,
                }
            sample_outputs.append(
                {
                    "query_id": query.query_id,
                    "split": query.split,
                    "description": query.description,
                    "route_count": len(validation.verified_routes),
                    "top_route": top_route_summary,
                }
            )

    # Seed reproducibility check (2 queries per split = 10 queries).
    repro_queries = _select_sample_queries(all_queries, per_split=2)
    repro_passed, repro_issues = check_seed_reproducibility(
        solver, ctx.adj, ctx.fare_table, repro_queries, name_to_id=pass_name_to_id
    )

    # Fairness checks (enforced on non-baseline solvers).
    if solver.is_baseline:
        hardcode_passed, hardcode_issues = True, ["baseline_v0 exempt (reference)"]
        relabel_passed, relabel_issues = True, ["baseline_v0 exempt (reference)"]
    else:
        hardcode_passed, hardcode_issues = check_source_hardcoding(
            solver.__class__, ctx.graph_data
        )
        relabel_queries = [
            q for q in all_queries if q.query_id in {"free_01", "short_02", "fare_02"}
        ] or repro_queries[:3]
        orig_quality_map = {qs.query_id: qs.quality for qs in query_scores}
        relabel_passed, relabel_issues = check_relabel_invariance(
            solver_factory, ctx.adj, ctx.fare_table, relabel_queries, orig_quality_map
        )

    # Aggregate per split and overall.
    latencies = [qs.latency_ms for qs in query_scores]
    p50_ms = percentile(latencies, 50.0)
    p95_ms = percentile(latencies, 95.0)
    mean_ms = sum(latencies) / len(latencies) if latencies else 0.0
    max_ms = max(latencies) if latencies else 0.0
    speed_score = 0.7 * speed_score_from_ms(p95_ms) + 0.3 * speed_score_from_ms(mean_ms)

    def summarize_group(items: list[QueryScore]) -> dict:
        if not items:
            return {
                "queries": 0,
                "coverage": 0.0,
                "quality": 0.0,
                "diversity": 0.0,
                "top1_quality": 0.0,
                "mean_distance_km": 0.0,
                "mean_lines": 0.0,
                "mean_detour_ratio": 0.0,
                "mean_legs": 0.0,
                "zero_result_queries": 0,
                "mean_ms": 0.0,
                "p95_ms": 0.0,
            }
        n = len(items)
        non_empty = [x for x in items if x.route_count > 0]
        ne = max(len(non_empty), 1)
        group_lat = [x.latency_ms for x in items]
        return {
            "queries": n,
            "coverage": round(sum(x.coverage for x in items) / n, 2),
            "quality": round(sum(x.quality for x in items) / n, 2),
            "diversity": round(sum(x.diversity for x in items) / n, 2),
            "top1_quality": round(sum(x.top1_quality for x in items) / n, 2),
            "mean_distance_km": round(sum(x.top1_distance_km for x in non_empty) / ne, 1) if non_empty else 0.0,
            "mean_lines": round(sum(x.top1_lines for x in non_empty) / ne, 2) if non_empty else 0.0,
            "mean_detour_ratio": round(sum(x.top1_detour_ratio for x in non_empty) / ne, 2) if non_empty else 0.0,
            "mean_legs": round(sum(x.top1_legs for x in non_empty) / ne, 2) if non_empty else 0.0,
            "zero_result_queries": sum(1 for x in items if x.route_count == 0),
            "mean_ms": round(sum(group_lat) / n, 2),
            "p95_ms": round(percentile(group_lat, 95.0), 2),
        }

    splits_summary: dict[str, dict] = {}
    for split_name in SPLIT_ORDER:
        split_items = [qs for qs in query_scores if qs.split == split_name]
        splits_summary[split_name] = summarize_group(split_items)

    overall_group = summarize_group(query_scores)
    overall_score = compute_overall_score(
        coverage=overall_group["coverage"],
        quality=overall_group["quality"],
        diversity=overall_group["diversity"],
        speed=speed_score,
    )

    gate_passed = (
        len(all_violations) == 0
        and repro_passed
        and hardcode_passed
        and relabel_passed
    )

    return {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "benchmark_version": BENCHMARK_VERSION,
        "solver_name": solver.name,
        "version": solver.version,
        "is_baseline": solver.is_baseline,
        "description": solver.description,
        "agent": agent,
        "effort": effort,
        "note": note,
        "query_count": len(all_queries),
        "prepare_ms": round(prepare_ms, 2),
        "gate_passed": gate_passed,
        "gates": {
            "constraint_violations": len(all_violations),
            "violation_samples": all_violations[:10],
            "reproducibility_passed": repro_passed,
            "reproducibility_issues": repro_issues[:5],
            "hardcode_check_passed": hardcode_passed,
            "hardcode_issues": hardcode_issues[:5],
            "relabel_check_passed": relabel_passed,
            "relabel_issues": relabel_issues[:5],
        },
        "summary": {
            "overall_score": round(overall_score, 2),
            "coverage": overall_group["coverage"],
            "quality": overall_group["quality"],
            "diversity": overall_group["diversity"],
            "speed": round(speed_score, 2),
            "zero_result_queries": overall_group["zero_result_queries"],
            "p50_ms": round(p50_ms, 2),
            "p95_ms": round(p95_ms, 2),
            "mean_ms": round(mean_ms, 2),
            "max_ms": round(max_ms, 2),
        },
        "splits": splits_summary,
        "samples": sample_outputs,
    }
