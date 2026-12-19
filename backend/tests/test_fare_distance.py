"""探索用距離と運賃用営業キロを分離する移行の回帰テスト。"""
import json
from pathlib import Path

import pytest

from app.fare import (
    calc_direct_fare,
    compare_fare_calculations,
    compute_fare,
    fare_distance_for_path,
)
from app.graph import build_adjacency, load_graph_data
from app.models import Edge, FareTable, OptimizeBy
from app.routing import shortest_route


DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def _table() -> FareTable:
    bands = [
        {"toKm": 3, "fare": 150},
        {"toKm": 6, "fare": 190},
        {"toKm": 10, "fare": 200},
    ]
    return FareTable.model_validate(
        {
            "revision": "test",
            "trunk": bands,
            "denshaku": bands,
            "local": bands,
            "localLineIds": [],
            "localConversionFactor": 1.1,
            "denshakuStationIds": ["A", "B", "C"],
            "airportSurcharges": [],
            "specificFares": [],
        }
    )


def _adjacency():
    return build_adjacency(
        [
            Edge.model_validate(
                {
                    "fromStationId": "A",
                    "toStationId": "B",
                    "lineId": "L",
                    "distance": 1.0,
                    "fareDistance": 3.1,
                    "fareDistanceSource": "official-test",
                    "travelTime": 1,
                }
            ),
            Edge.model_validate(
                {
                    "fromStationId": "B",
                    "toStationId": "C",
                    "lineId": "L",
                    "distance": 1.0,
                    "travelTime": 1,
                }
            ),
            Edge.model_validate(
                {
                    "fromStationId": "A",
                    "toStationId": "C",
                    "lineId": "X",
                    "distance": 2.5,
                    "fareDistance": 0.5,
                    "travelTime": 1,
                }
            ),
        ]
    )


def test_routing_and_display_distance_remain_geometric() -> None:
    adj = _adjacency()
    result = shortest_route(adj, "A", "C", OptimizeBy.distance)
    assert result is not None
    path, total_distance, _total_time = result
    assert path == [("A", ""), ("B", "L"), ("C", "L")]
    assert total_distance == 2.0

    direct_km, fare, _ticket = calc_direct_fare(adj, "A", "C", _table())
    assert direct_km == 2.0
    assert fare == 190


def test_missing_fare_distance_falls_back_to_geometric_distance() -> None:
    adj = _adjacency()
    path = [("B", ""), ("C", "L")]
    assert fare_distance_for_path(adj, path) == 1.0


def test_shadow_comparison_detects_band_change() -> None:
    adj = _adjacency()
    path = [("A", ""), ("B", "L"), ("C", "L")]
    table = _table()

    assert compute_fare(adj, path, table, use_fare_distance=False) == 150
    assert compute_fare(adj, path, table, use_fare_distance=True) == 190
    comparison = compare_fare_calculations(adj, path, table)
    assert comparison.geometric_km == 2.0
    assert comparison.fare_km == 4.1
    assert comparison.old_fare == 150
    assert comparison.new_fare == 190
    assert comparison.overridden_edges == 1
    assert comparison.total_edges == 2


def test_sibling_overlay_is_applied_without_modifying_graph_json(tmp_path: Path) -> None:
    graph_path = tmp_path / "graph.json"
    graph_path.write_text(
        json.dumps(
            {
                "stations": [{"id": "A", "name": "A"}, {"id": "B", "name": "B"}],
                "lines": [{"id": "L", "name": "L"}],
                "edges": [
                    {
                        "fromStationId": "A",
                        "toStationId": "B",
                        "lineId": "L",
                        "distance": 1.0,
                        "travelTime": 1,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "fare_distances.json").write_text(
        json.dumps(
            {
                "revision": "test",
                "source": "official-test",
                "edges": [
                    {
                        "fromStationId": "A",
                        "toStationId": "B",
                        "lineId": "L",
                        "fareDistance": 1.2,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    data = load_graph_data(graph_path)
    assert data.edges[0].distance == 1.0
    assert data.edges[0].fare_distance == 1.2
    assert data.edges[0].fare_distance_source == "official-test"
    raw_graph = json.loads(graph_path.read_text(encoding="utf-8"))
    assert "fareDistance" not in raw_graph["edges"][0]


def test_stale_overlay_fails_fast(tmp_path: Path) -> None:
    graph_path = tmp_path / "graph.json"
    graph_path.write_text(
        json.dumps({"stations": [], "lines": [], "edges": []}), encoding="utf-8"
    )
    (tmp_path / "fare_distances.json").write_text(
        json.dumps(
            {
                "revision": "test",
                "source": "official-test",
                "edges": [
                    {
                        "fromStationId": "A",
                        "toStationId": "B",
                        "lineId": "L",
                        "fareDistance": 1.2,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="no matching graph edge"):
        load_graph_data(graph_path)


def test_current_official_overlay_contains_only_direct_edges() -> None:
    data = load_graph_data(DATA_DIR / "graph.json")
    overridden = [edge for edge in data.edges if edge.fare_distance is not None]
    assert len(overridden) == 11
    assert all(edge.fare_distance_source for edge in overridden)
