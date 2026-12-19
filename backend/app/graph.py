import json
from pathlib import Path

from app.models import Edge, FareDistanceData, GraphData

# (neighbor_id, line_id, distance, travel_time)
AdjacentEdge = tuple[str, str, float, float]
FareDistanceKey = tuple[str, str, str]


class Adjacency(dict[str, list[AdjacentEdge]]):
    """探索用の隣接リストと、運賃専用距離を分離して保持する。"""

    def __init__(self) -> None:
        super().__init__()
        self.fare_distances: dict[FareDistanceKey, float] = {}
        self.fare_distance_sources: dict[FareDistanceKey, str] = {}


def _directed_edge_key(from_station_id: str, to_station_id: str, line_id: str) -> FareDistanceKey:
    return from_station_id, to_station_id, line_id


def _undirected_edge_key(from_station_id: str, to_station_id: str, line_id: str) -> FareDistanceKey:
    first, second = sorted((from_station_id, to_station_id))
    return first, second, line_id


def _apply_fare_distances(data: GraphData, path: Path) -> None:
    raw = json.loads(path.read_text(encoding="utf-8"))
    overrides = FareDistanceData.model_validate(raw)
    edges_by_key: dict[FareDistanceKey, Edge] = {}
    for edge in data.edges:
        key = _undirected_edge_key(
            edge.from_station_id, edge.to_station_id, edge.line_id
        )
        if key in edges_by_key:
            raise ValueError(f"Duplicate graph edge for fare distance: {key}")
        edges_by_key[key] = edge

    seen: set[FareDistanceKey] = set()
    for override in overrides.edges:
        key = _undirected_edge_key(
            override.from_station_id, override.to_station_id, override.line_id
        )
        if key in seen:
            raise ValueError(f"Duplicate fare distance override: {key}")
        seen.add(key)
        edge = edges_by_key.get(key)
        if edge is None:
            raise ValueError(f"Fare distance override has no matching graph edge: {key}")
        edge.fare_distance = override.fare_distance
        edge.fare_distance_source = overrides.source


def load_graph_data(path: Path, fare_distance_path: Path | None = None) -> GraphData:
    raw = json.loads(path.read_text(encoding="utf-8"))
    data = GraphData.model_validate(raw)
    overlay_path = fare_distance_path or path.with_name("fare_distances.json")
    if overlay_path.exists():
        _apply_fare_distances(data, overlay_path)
    return data


def station_ids(data: GraphData) -> set[str]:
    return {s.id for s in data.stations}


def build_adjacency(edges: list[Edge]) -> Adjacency:
    adj = Adjacency()
    for e in edges:
        tup = (e.line_id, e.distance, e.travel_time)
        adj.setdefault(e.from_station_id, []).append((e.to_station_id, *tup))
        adj.setdefault(e.to_station_id, []).append((e.from_station_id, *tup))
        if e.fare_distance is not None:
            for from_id, to_id in (
                (e.from_station_id, e.to_station_id),
                (e.to_station_id, e.from_station_id),
            ):
                key = _directed_edge_key(from_id, to_id, e.line_id)
                adj.fare_distances[key] = e.fare_distance
                if e.fare_distance_source:
                    adj.fare_distance_sources[key] = e.fare_distance_source
    return adj
