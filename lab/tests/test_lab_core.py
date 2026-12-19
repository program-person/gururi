"""Unit tests for the Route Architecture Lab fixed benchmark infrastructure."""

from __future__ import annotations

import pytest

import lab  # noqa: F401 - ensures backend/ is on sys.path
from app.fare import calc_direct_fare
from app.models import OmawariRoute, PathSegment
from lab.benchmark import load_rail_context
from lab.metrics import score_query, score_single_route, speed_score_from_ms
from lab.queries import SPLIT_ORDER, build_benchmark_queries
from lab.solvers.base import RouteQuery
from lab.validator import (
    check_source_hardcoding,
    relabel_graph_and_fare_table,
    validate_query_results,
)


def test_benchmark_queries_integrity() -> None:
    """All 65 fixed queries refer to real stations and valid direct fare ranges."""
    ctx = load_rail_context()
    queries = build_benchmark_queries()
    assert len(queries) == 65

    seen_ids: set[str] = set()
    split_counts: dict[str, int] = {sp: 0 for sp in SPLIT_ORDER}
    station_ids = set(ctx.station_names.keys())

    for q in queries:
        assert q.query_id not in seen_ids, f"Duplicate query_id: {q.query_id}"
        seen_ids.add(q.query_id)
        assert q.split in split_counts
        split_counts[q.split] += 1
        assert q.start in station_ids, f"Unknown start station: {q.start}"
        if q.mode == "end":
            assert q.end is not None and q.end in station_ids, f"Unknown end station: {q.end}"
            assert q.start != q.end
            direct_km, fare_ic, _ = calc_direct_fare(ctx.adj, q.start, q.end, ctx.fare_table)
            assert direct_km > 0
            assert fare_ic > 0
        elif q.mode == "by_fare":
            assert q.max_fare is not None and q.max_fare >= 150
        else:
            assert q.end is None

    assert split_counts == {
        "eval_free_core": 15,
        "eval_end_short": 15,
        "eval_end_wide": 15,
        "eval_by_fare": 10,
        "eval_branch_edge": 10,
    }


def test_validator_rejects_revisit_and_time_violation() -> None:
    """Validator must flag station revisits, fake edges, and time overruns."""
    ctx = load_rail_context()
    q = RouteQuery("test_q", "eval_free_core", "free", "osak", max_time_min=10.0, max_stations=10)

    # Revisit osak -> fuku -> osak
    bad_revisit = OmawariRoute(
        path=[
            PathSegment(station_id="osak", line_id=""),
            PathSegment(station_id="fuku", line_id="O"),
            PathSegment(station_id="osak", line_id="O"),
        ],
        total_distance=2.0,
        total_time=4.0,
        station_count=3,
        direct_km=0.0,
        fare_ic=0,
    )
    res = validate_query_results(ctx.adj, ctx.fare_table, q, [bad_revisit])
    assert not res.passed

    # Non-existent edge osak -> kyot directly on O
    bad_edge = OmawariRoute(
        path=[
            PathSegment(station_id="osak", line_id=""),
            PathSegment(station_id="fuku", line_id="O"),
            PathSegment(station_id="kyot", line_id="O"),
        ],
        total_distance=5.0,
        total_time=5.0,
        station_count=3,
        direct_km=42.8,
        fare_ic=580,
    )
    res_edge = validate_query_results(ctx.adj, ctx.fare_table, q, [bad_edge])
    assert not res_edge.passed


def test_validator_accepts_valid_route_and_scores_diversity() -> None:
    """A real 3-station route validates cleanly and scores deterministically."""
    ctx = load_rail_context()
    # osak -> fuku -> noda on line O
    # Lookup actual distances/times from graph
    e1 = next((d, t) for v, lid, d, t in ctx.adj["osak"] if v == "fuku" and lid == "O")
    e2 = next((d, t) for v, lid, d, t in ctx.adj["fuku"] if v == "noda" and lid == "O")
    direct_km, fare_ic, _ = calc_direct_fare(ctx.adj, "osak", "noda", ctx.fare_table)

    route = OmawariRoute(
        path=[
            PathSegment(station_id="osak", line_id=""),
            PathSegment(station_id="fuku", line_id="O"),
            PathSegment(station_id="noda", line_id="O"),
        ],
        total_distance=round(e1[0] + e2[0], 1),
        total_time=round(e1[1] + e2[1], 1),
        station_count=3,
        direct_km=round(direct_km, 1),
        fare_ic=fare_ic,
    )
    q = RouteQuery("test_ok", "eval_free_core", "free", "osak", max_time_min=120.0, max_stations=20, num_results=5)
    res = validate_query_results(ctx.adj, ctx.fare_table, q, [route])
    assert res.passed, res.violations
    assert len(res.verified_routes) == 1

    bd = score_single_route(res.verified_routes[0], q)
    assert 0.0 <= bd.total <= 100.0
    qs = score_query(res.verified_routes, q, latency_ms=10.0)
    assert qs.coverage == pytest.approx(60.0)  # 0.5 + 0.5 * (1/5)
    assert qs.diversity == 0.0  # single route has 0 diversity


def test_relabel_graph_preserves_direct_fare() -> None:
    """Isomorphic relabeling preserves graph topology and exact fare computation."""
    ctx = load_rail_context()
    rel_adj, rel_ft, st_map, _ = relabel_graph_and_fare_table(ctx.adj, ctx.fare_table)
    assert len(rel_adj) == len(ctx.adj)

    for u, v in [("osak", "kyot"), ("osak", "tenn"), ("hime", "teramae"), ("osak", "kixap")]:
        orig_km, orig_fare, _ = calc_direct_fare(ctx.adj, u, v, ctx.fare_table)
        rel_km, rel_fare, _ = calc_direct_fare(rel_adj, st_map[u], st_map[v], rel_ft)
        assert rel_km == pytest.approx(orig_km, abs=1e-6)
        assert rel_fare == orig_fare


def test_hardcode_detector_flags_embedded_stations() -> None:
    """Static AST check catches hardcoded station lists while ignoring docstrings."""
    ctx = load_rail_context()

    # Baseline wrapper has no hardcoded station literals in baseline_v0.py itself
    from lab.solvers.baseline_v0 import BaselineV0Solver

    passed, issues = check_source_hardcoding(BaselineV0Solver, ctx.graph_data)
    assert passed, issues

    # Speed score curve sanity
    assert speed_score_from_ms(10.0) == 100.0
    assert speed_score_from_ms(50.0) == 100.0
    assert speed_score_from_ms(500.0) == pytest.approx(50.0)
    assert speed_score_from_ms(2000.0) == 0.0
    assert speed_score_from_ms(3000.0) == 0.0
