"""Fixed constraint validator and fairness checker for Route Architecture Lab.

DO NOT MODIFY per experiment.
"""

from __future__ import annotations

import ast
import inspect
import random
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from app.fare import calc_direct_fare
from app.graph import Adjacency
from app.models import (
    AirportSurcharge,
    FareTable,
    GraphData,
    OmawariRoute,
    SpecificFare,
)
from lab.solvers.base import RouteQuery, RouteSolver

FLOAT_TOLERANCE = 0.25
TIME_BUDGET_EPS = 1e-6
HARDCODE_LITERAL_THRESHOLD = 3
MAX_PREPARE_MS = 5000.0
MAX_SINGLE_QUERY_MS = 5000.0


@dataclass(frozen=True)
class VerifiedRoute:
    """Route recomputed and verified directly against the ground-truth graph."""

    stations: tuple[str, ...]
    lines: tuple[str, ...]
    actual_distance: float
    actual_time: float
    station_count: int
    unique_lines: frozenset[str]
    legs_count: int
    undirected_edges: frozenset[tuple[str, str, str]]
    actual_direct_km: float
    actual_fare_ic: int


@dataclass
class QueryValidationResult:
    """Validation outcome for all routes returned for a single query."""

    violations: list[str] = field(default_factory=list)
    verified_routes: list[VerifiedRoute] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return len(self.violations) == 0


def count_legs(lines: tuple[str, ...] | list[str]) -> int:
    """Count contiguous same-line segments from path lines (lines[0] == '')."""
    legs = 0
    prev_line = ""
    for line_id in lines[1:]:
        if line_id != prev_line:
            legs += 1
            prev_line = line_id
    return legs


def validate_query_results(
    adj: Adjacency,
    fare_table: FareTable,
    query: RouteQuery,
    routes: list[OmawariRoute],
) -> QueryValidationResult:
    """Strictly verify every returned route against the rail graph and JR rules."""
    result = QueryValidationResult()

    if len(routes) > query.num_results:
        result.violations.append(
            f"{query.query_id}: returned {len(routes)} routes > num_results={query.num_results}"
        )

    seen_signatures: set[tuple[str, ...]] = set()

    for idx, route in enumerate(routes):
        prefix = f"{query.query_id}[{idx}]"
        if not route.path:
            result.violations.append(f"{prefix}: empty path")
            continue

        stations = tuple(seg.station_id for seg in route.path)
        lines = tuple(seg.line_id for seg in route.path)

        if stations in seen_signatures:
            result.violations.append(f"{prefix}: duplicate route signature")
            continue
        seen_signatures.add(stations)

        if len(stations) < 3:
            result.violations.append(f"{prefix}: station_count={len(stations)} < 3")
            continue

        if stations[0] != query.start:
            result.violations.append(
                f"{prefix}: start mismatch ({stations[0]} != {query.start})"
            )
            continue

        if lines[0] != "":
            result.violations.append(
                f"{prefix}: first segment line_id must be empty, got {lines[0]!r}"
            )
            continue

        if query.mode == "end" and query.end is not None and stations[-1] != query.end:
            result.violations.append(
                f"{prefix}: end mismatch ({stations[-1]} != {query.end})"
            )
            continue

        if stations[0] == stations[-1]:
            result.violations.append(f"{prefix}: start and end station are identical ({stations[0]})")
            continue

        if len(stations) != len(set(stations)):
            result.violations.append(f"{prefix}: revisited station in path")
            continue

        if len(stations) > query.max_stations:
            result.violations.append(
                f"{prefix}: station_count={len(stations)} > max_stations={query.max_stations}"
            )
            continue

        # Recompute distance, travel time, and edge existence from ground-truth graph.
        actual_dist = 0.0
        actual_time = 0.0
        edge_ok = True
        undirected_edges: set[tuple[str, str, str]] = set()
        unique_lines: set[str] = set()

        for step in range(1, len(stations)):
            u = stations[step - 1]
            v = stations[step]
            lid = lines[step]
            matched = None
            for n_id, e_lid, e_dist, e_time in adj.get(u, []):
                if n_id == v and e_lid == lid:
                    matched = (e_dist, e_time)
                    break
            if matched is None:
                result.violations.append(
                    f"{prefix}: non-existent edge {u} -> {v} (line={lid!r})"
                )
                edge_ok = False
                break
            e_dist, e_time = matched
            actual_dist += e_dist
            actual_time += e_time
            if lid:
                unique_lines.add(lid)
            a, b = (u, v) if u <= v else (v, u)
            undirected_edges.add((a, b, lid))

        if not edge_ok:
            continue

        if actual_time > query.max_time_min + TIME_BUDGET_EPS:
            result.violations.append(
                f"{prefix}: actual_time={actual_time:.1f} > max_time_min={query.max_time_min:.1f}"
            )
            continue

        try:
            actual_direct_km, actual_fare_ic, _ = calc_direct_fare(
                adj, stations[0], stations[-1], fare_table
            )
        except ValueError as exc:
            result.violations.append(
                f"{prefix}: direct fare out of table range ({stations[0]}->{stations[-1]}): {exc}"
            )
            continue

        if query.mode == "by_fare" and query.max_fare is not None:
            if actual_fare_ic > query.max_fare:
                result.violations.append(
                    f"{prefix}: fare_ic={actual_fare_ic} > max_fare={query.max_fare}"
                )
                continue

        # Reported metadata consistency checks.
        if route.station_count != len(stations):
            result.violations.append(
                f"{prefix}: reported station_count={route.station_count} != actual {len(stations)}"
            )
            continue

        if abs(route.total_distance - actual_dist) > FLOAT_TOLERANCE:
            result.violations.append(
                f"{prefix}: reported total_distance={route.total_distance} != actual {actual_dist:.2f}"
            )
            continue

        if abs(route.total_time - actual_time) > FLOAT_TOLERANCE:
            result.violations.append(
                f"{prefix}: reported total_time={route.total_time} != actual {actual_time:.2f}"
            )
            continue

        if abs(route.direct_km - actual_direct_km) > FLOAT_TOLERANCE:
            result.violations.append(
                f"{prefix}: reported direct_km={route.direct_km} != actual {actual_direct_km:.2f}"
            )
            continue

        if route.fare_ic != actual_fare_ic:
            result.violations.append(
                f"{prefix}: reported fare_ic={route.fare_ic} != actual {actual_fare_ic}"
            )
            continue

        result.verified_routes.append(
            VerifiedRoute(
                stations=stations,
                lines=lines,
                actual_distance=actual_dist,
                actual_time=actual_time,
                station_count=len(stations),
                unique_lines=frozenset(unique_lines),
                legs_count=count_legs(lines),
                undirected_edges=frozenset(undirected_edges),
                actual_direct_km=actual_direct_km,
                actual_fare_ic=actual_fare_ic,
            )
        )

    return result


def check_seed_reproducibility(
    solver: RouteSolver,
    adj: Adjacency,
    fare_table: FareTable,
    sample_queries: list[RouteQuery],
    *,
    name_to_id: dict[str, str] | None = None,
) -> tuple[bool, list[str]]:
    """Verify that running the same query with the same seed yields identical paths."""
    mismatches: list[str] = []
    for query in sample_queries:
        run_a = solver.solve(adj, fare_table, query, name_to_id=name_to_id)
        run_b = solver.solve(adj, fare_table, query, name_to_id=name_to_id)
        sig_a = [tuple((s.station_id, s.line_id) for s in r.path) for r in run_a]
        sig_b = [tuple((s.station_id, s.line_id) for s in r.path) for r in run_b]
        if sig_a != sig_b:
            mismatches.append(
                f"{query.query_id}: non-deterministic output for seed={query.seed}"
            )
    return len(mismatches) == 0, mismatches


def relabel_graph_and_fare_table(
    adj: Adjacency,
    fare_table: FareTable,
    *,
    seed: int = 20261220,
) -> tuple[Adjacency, FareTable, dict[str, str], dict[str, str]]:
    """Construct an isomorphic graph with randomized station and line IDs."""
    rng = random.Random(seed)
    stations = sorted(adj.keys())
    line_set: set[str] = set()
    for neighbors in adj.values():
        for _, lid, _, _ in neighbors:
            if lid:
                line_set.add(lid)
    lines = sorted(line_set)

    station_perm = list(range(len(stations)))
    rng.shuffle(station_perm)
    station_map = {sid: f"st_{idx:03d}" for sid, idx in zip(stations, station_perm)}

    line_perm = list(range(len(lines)))
    rng.shuffle(line_perm)
    line_map = {lid: f"ln_{idx:02d}" for lid, idx in zip(lines, line_perm)}

    new_adj = Adjacency()
    for u, neighbors in adj.items():
        nu = station_map[u]
        new_adj[nu] = [
            (station_map[v], line_map.get(lid, lid), dist, travel_time)
            for v, lid, dist, travel_time in neighbors
        ]
    for (u, v, lid), fdist in getattr(adj, "fare_distances", {}).items():
        if u in station_map and v in station_map:
            new_adj.fare_distances[(station_map[u], station_map[v], line_map.get(lid, lid))] = fdist
    for (u, v, lid), src in getattr(adj, "fare_distance_sources", {}).items():
        if u in station_map and v in station_map:
            new_adj.fare_distance_sources[(station_map[u], station_map[v], line_map.get(lid, lid))] = src

    new_fare_table = FareTable(
        revision=fare_table.revision,
        trunk=list(fare_table.trunk),
        denshaku=list(fare_table.denshaku),
        local=list(fare_table.local),
        local_line_ids=[line_map.get(lid, lid) for lid in fare_table.local_line_ids],
        local_conversion_factor=fare_table.local_conversion_factor,
        denshaku_station_ids=[
            station_map[sid] for sid in fare_table.denshaku_station_ids if sid in station_map
        ],
        airport_surcharges=[
            AirportSurcharge(
                from_station_id=station_map[a.from_station_id],
                to_station_id=station_map[a.to_station_id],
                surcharge=a.surcharge,
            )
            for a in fare_table.airport_surcharges
            if a.from_station_id in station_map and a.to_station_id in station_map
        ],
        specific_fares=[
            SpecificFare(
                stations=(station_map[sf.stations[0]], station_map[sf.stations[1]]),
                fare=sf.fare,
            )
            for sf in fare_table.specific_fares
            if sf.stations[0] in station_map and sf.stations[1] in station_map
        ],
    )
    return new_adj, new_fare_table, station_map, line_map


def check_relabel_invariance(
    solver_factory: Callable[[], RouteSolver],
    adj: Adjacency,
    fare_table: FareTable,
    sample_queries: list[RouteQuery],
    original_quality_by_id: dict[str, float],
) -> tuple[bool, list[str]]:
    """Verify that a non-baseline solver works equally well on an isomorphic relabeled graph."""
    rel_adj, rel_ft, station_map, _ = relabel_graph_and_fare_table(adj, fare_table)
    solver = solver_factory()
    solver.prepare(rel_adj, rel_ft)

    from lab.metrics import score_query

    issues: list[str] = []
    for query in sample_queries:
        rel_query = RouteQuery(
            query_id=f"{query.query_id}_rel",
            split=query.split,
            mode=query.mode,
            start=station_map[query.start],
            end=station_map[query.end] if query.end is not None else None,
            max_fare=query.max_fare,
            max_stations=query.max_stations,
            max_time_min=query.max_time_min,
            num_results=query.num_results,
            seed=query.seed,
            description=query.description,
        )
        routes = solver.solve(rel_adj, rel_ft, rel_query, name_to_id=None)
        validation = validate_query_results(rel_adj, rel_ft, rel_query, routes)
        if not validation.passed:
            issues.extend(validation.violations[:3])
            continue
        rel_metrics = score_query(validation.verified_routes, rel_query)
        orig_quality = original_quality_by_id.get(query.query_id, 0.0)
        if orig_quality >= 30.0 and rel_metrics.quality < orig_quality - 25.0:
            issues.append(
                f"{query.query_id}: relabel quality drop ({orig_quality:.1f} -> {rel_metrics.quality:.1f})"
            )
    return len(issues) == 0, issues


def _docstring_node_ids(tree: ast.AST) -> set[int]:
    """Return AST node ids that are module/class/function docstrings."""
    doc_ids: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            if (
                node.body
                and isinstance(node.body[0], ast.Expr)
                and isinstance(node.body[0].value, ast.Constant)
                and isinstance(node.body[0].value.value, str)
            ):
                doc_ids.add(id(node.body[0].value))
    return doc_ids


def check_source_hardcoding(
    solver_cls: type,
    graph_data: GraphData,
) -> tuple[bool, list[str]]:
    """Detect hardcoded station IDs or station names in non-baseline solver code."""
    src_file = inspect.getsourcefile(solver_cls)
    if not src_file:
        return True, []
    path = Path(src_file)
    if not path.exists():
        return True, []

    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(path))
    doc_ids = _docstring_node_ids(tree)

    station_id_set = {s.id for s in graph_data.stations}
    station_name_set = {s.name for s in graph_data.stations if len(s.name) >= 2}

    matched_ids: set[str] = set()
    matched_names: set[str] = set()

    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if id(node) in doc_ids:
                continue
            val = node.value.strip()
            if val in station_id_set:
                matched_ids.add(val)
            if val in station_name_set:
                matched_names.add(val)

    issues: list[str] = []
    if len(matched_ids) >= HARDCODE_LITERAL_THRESHOLD:
        issues.append(
            f"Hardcoded station IDs detected in {path.name}: {sorted(matched_ids)[:10]}"
        )
    if len(matched_names) >= HARDCODE_LITERAL_THRESHOLD:
        issues.append(
            f"Hardcoded station names detected in {path.name}: {sorted(matched_names)[:10]}"
        )
    return len(issues) == 0, issues
