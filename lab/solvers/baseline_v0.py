"""Reference baseline_v0 wrapping the current production backend/app/omawari.py.

DO NOT MODIFY. This serves as the fixed reference baseline for all v1+ experiments.
"""

from __future__ import annotations

from app.graph import Adjacency
from app.models import FareTable, OmawariRoute
from app.omawari import find_omawari_by_fare, find_omawari_routes
from lab.solvers.base import RouteQuery


class BaselineV0Solver:
    """Wrapper around current production omawari.py (waypoints + golden loop + FSA)."""

    name = "baseline_v0"
    version = "v0"
    is_baseline = True
    description = (
        "現行本番 backend/app/omawari.py（ウェイポイント + ゴールデンループ + FSAランダムウォーク / "
        "by-fare は旧ランダムウォーク）"
    )

    def prepare(self, adj: Adjacency, fare_table: FareTable) -> None:
        # Production omawari.py performs no upfront preprocessing.
        return None

    def solve(
        self,
        adj: Adjacency,
        fare_table: FareTable,
        query: RouteQuery,
        *,
        name_to_id: dict[str, str] | None = None,
    ) -> list[OmawariRoute]:
        if query.mode == "by_fare":
            assert query.max_fare is not None
            return find_omawari_by_fare(
                adj,
                query.start,
                fare_table,
                max_fare=query.max_fare,
                max_time_min=query.max_time_min,
                num_results=query.num_results,
                seed=query.seed,
            )

        return find_omawari_routes(
            adj,
            query.start,
            fare_table,
            end=query.end if query.mode == "end" else None,
            max_stations=query.max_stations,
            max_time_min=query.max_time_min,
            num_results=query.num_results,
            seed=query.seed,
            name_to_id=name_to_id,
        )
