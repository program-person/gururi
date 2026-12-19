"""Fixed multi-axis scoring functions for Route Architecture Lab.

DO NOT MODIFY per experiment.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from lab.solvers.base import RouteQuery
from lab.validator import VerifiedRoute

# Overall score weights (must sum to 1.0)
WEIGHT_COVERAGE = 0.25
WEIGHT_QUALITY = 0.35
WEIGHT_DIVERSITY = 0.25
WEIGHT_SPEED = 0.15

# Single-route quality weights (must sum to 1.0)
ROUTE_WEIGHT_LINES = 0.35
ROUTE_WEIGHT_DISTANCE = 0.30
ROUTE_WEIGHT_DETOUR = 0.25
ROUTE_WEIGHT_TRANSFER = 0.10

# Diversity gating: routes below this fraction of Top-1 quality do not count as meaningful diversity.
DIVERSITY_QUALITY_FLOOR_RATIO = 0.50

# Reference benchmarks for normalization
REFERENCE_MAX_LINES = 8.0
REFERENCE_KM_PER_HOUR = 45.0
REFERENCE_MAX_KM = 350.0
REFERENCE_DETOUR_FULL_SCORE = 25.0
REFERENCE_STATIONS_PER_LEG = 4.0
MAX_COMFORTABLE_LEGS = 18


@dataclass(frozen=True)
class RouteQualityBreakdown:
    """Decomposed 0..100 quality score for one verified route."""

    total: float
    line_score: float
    distance_score: float
    detour_score: float
    transfer_score: float
    detour_ratio: float


@dataclass(frozen=True)
class QueryScore:
    """Aggregated 0..100 metrics for one benchmark query."""

    query_id: str
    split: str
    coverage: float
    quality: float
    diversity: float
    top1_quality: float
    avg_quality: float
    route_count: int
    top1_distance_km: float
    top1_lines: int
    top1_detour_ratio: float
    top1_legs: int
    latency_ms: float = 0.0


def score_single_route(route: VerifiedRoute, query: RouteQuery) -> RouteQualityBreakdown:
    """Compute a 0..100 quality score for a single verified route."""
    target_lines = min(REFERENCE_MAX_LINES, max(3.0, query.max_time_min / 60.0))
    line_score = min(len(route.unique_lines) / target_lines, 1.0)

    target_km = min(REFERENCE_MAX_KM, max(30.0, (query.max_time_min / 60.0) * REFERENCE_KM_PER_HOUR))
    distance_score = min(route.actual_distance / target_km, 1.0)

    detour_ratio = route.actual_distance / max(route.actual_direct_km, 1.0)
    detour_score = min(
        math.log1p(max(detour_ratio - 1.0, 0.0)) / math.log1p(REFERENCE_DETOUR_FULL_SCORE),
        1.0,
    )

    edges_traversed = max(route.station_count - 1, 1)
    legs = max(route.legs_count, 1)
    avg_stations_per_leg = edges_traversed / legs
    leg_density_score = min(avg_stations_per_leg / REFERENCE_STATIONS_PER_LEG, 1.0)
    excess_leg_penalty = (
        max(0.0, 1.0 - (legs - MAX_COMFORTABLE_LEGS) * 0.08)
        if legs > MAX_COMFORTABLE_LEGS
        else 1.0
    )
    transfer_score = leg_density_score * excess_leg_penalty

    total = (
        ROUTE_WEIGHT_LINES * line_score
        + ROUTE_WEIGHT_DISTANCE * distance_score
        + ROUTE_WEIGHT_DETOUR * detour_score
        + ROUTE_WEIGHT_TRANSFER * transfer_score
    ) * 100.0

    return RouteQualityBreakdown(
        total=total,
        line_score=line_score * 100.0,
        distance_score=distance_score * 100.0,
        detour_score=detour_score * 100.0,
        transfer_score=transfer_score * 100.0,
        detour_ratio=detour_ratio,
    )


def _jaccard_distance(set_a: frozenset, set_b: frozenset) -> float:
    union = len(set_a | set_b)
    if union == 0:
        return 0.0
    return 1.0 - (len(set_a & set_b) / union)


def score_query(
    verified_routes: list[VerifiedRoute],
    query: RouteQuery,
    *,
    latency_ms: float = 0.0,
) -> QueryScore:
    """Compute coverage, quality, and diversity (0..100) for one query."""
    count = len(verified_routes)
    if count == 0:
        return QueryScore(
            query_id=query.query_id,
            split=query.split,
            coverage=0.0,
            quality=0.0,
            diversity=0.0,
            top1_quality=0.0,
            avg_quality=0.0,
            route_count=0,
            top1_distance_km=0.0,
            top1_lines=0,
            top1_detour_ratio=0.0,
            top1_legs=0,
            latency_ms=latency_ms,
        )

    fill_ratio = min(count / max(query.num_results, 1), 1.0)
    coverage = (0.5 + 0.5 * fill_ratio) * 100.0

    breakdowns = [score_single_route(r, query) for r in verified_routes]
    top1_idx = max(range(count), key=lambda i: breakdowns[i].total)
    top1_quality = breakdowns[top1_idx].total
    avg_quality = sum(b.total for b in breakdowns) / count
    quality = 0.5 * top1_quality + 0.5 * avg_quality

    # Diversity across meaningful routes (filtering out low-quality filler routes).
    if count < 2:
        diversity = 0.0
    else:
        floor = top1_quality * DIVERSITY_QUALITY_FLOOR_RATIO
        pair_scores: list[float] = []
        for i in range(count):
            for j in range(i + 1, count):
                if breakdowns[i].total < floor or breakdowns[j].total < floor:
                    pair_scores.append(0.0)
                    continue
                edge_dist = _jaccard_distance(
                    verified_routes[i].undirected_edges,
                    verified_routes[j].undirected_edges,
                )
                line_dist = _jaccard_distance(
                    verified_routes[i].unique_lines,
                    verified_routes[j].unique_lines,
                )
                pair_scores.append(0.7 * edge_dist + 0.3 * line_dist)
        raw_div = sum(pair_scores) / len(pair_scores) if pair_scores else 0.0
        diversity = raw_div * fill_ratio * 100.0

    top1_route = verified_routes[top1_idx]
    return QueryScore(
        query_id=query.query_id,
        split=query.split,
        coverage=coverage,
        quality=quality,
        diversity=diversity,
        top1_quality=top1_quality,
        avg_quality=avg_quality,
        route_count=count,
        top1_distance_km=top1_route.actual_distance,
        top1_lines=len(top1_route.unique_lines),
        top1_detour_ratio=breakdowns[top1_idx].detour_ratio,
        top1_legs=top1_route.legs_count,
        latency_ms=latency_ms,
    )


def speed_score_from_ms(ms: float) -> float:
    """Convert a latency in milliseconds to a 0..100 speed score."""
    if ms <= 50.0:
        return 100.0
    if ms <= 500.0:
        return 100.0 - 50.0 * (ms - 50.0) / 450.0
    if ms <= 2000.0:
        return 50.0 - 50.0 * (ms - 500.0) / 1500.0
    return 0.0


def percentile(values: list[float], pct: float) -> float:
    """Compute a linear-interpolated percentile (pct in 0..100)."""
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    rank = (pct / 100.0) * (len(ordered) - 1)
    low = int(math.floor(rank))
    high = min(low + 1, len(ordered) - 1)
    frac = rank - low
    return ordered[low] * (1.0 - frac) + ordered[high] * frac


def compute_overall_score(
    *,
    coverage: float,
    quality: float,
    diversity: float,
    speed: float,
) -> float:
    """Weighted overall score in 0..100."""
    return (
        WEIGHT_COVERAGE * coverage
        + WEIGHT_QUALITY * quality
        + WEIGHT_DIVERSITY * diversity
        + WEIGHT_SPEED * speed
    )
