"""Fixed solver interface and query model for the Route Architecture Lab."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol

from app.graph import Adjacency
from app.models import FareTable, OmawariRoute

QueryMode = Literal["free", "end", "by_fare"]

BENCHMARK_VERSION = "v1"


@dataclass(frozen=True)
class RouteQuery:
    """Single fixed evaluation query."""

    query_id: str
    split: str
    mode: QueryMode
    start: str
    end: str | None = None
    max_fare: int | None = None
    max_stations: int = 120
    max_time_min: float = 480.0
    num_results: int = 5
    seed: int = 42
    description: str = ""


class RouteSolver(Protocol):
    """Protocol implemented by every experimental omawari solver."""

    name: str
    version: str
    is_baseline: bool
    description: str

    def prepare(self, adj: Adjacency, fare_table: FareTable) -> None:
        """Optional one-time preprocessing on the given graph (like FastAPI lifespan)."""
        ...

    def solve(
        self,
        adj: Adjacency,
        fare_table: FareTable,
        query: RouteQuery,
        *,
        name_to_id: dict[str, str] | None = None,
    ) -> list[OmawariRoute]:
        """Run omawari route search for the given query."""
        ...
