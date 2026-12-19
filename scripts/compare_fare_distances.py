#!/usr/bin/env python3
"""運賃専用営業キロの適用前後を、同じ最短経路で比較する。

既定では fareDistance を1区間以上通るO-Dだけを出力する。`--all` を付けると
到達可能な全O-Dを出力する。経路探索と画面表示に使う distance は変更しない。
"""
from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.fare import (  # noqa: E402
    compare_fare_calculations,
    fare_distance_override_count,
    load_fare_table,
)
from app.graph import build_adjacency, load_graph_data  # noqa: E402
from app.models import OptimizeBy  # noqa: E402
from app.routing import shortest_routes_from  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(
        description="fareDistance 適用前後の距離・運賃差分をCSV化する"
    )
    parser.add_argument(
        "--graph",
        type=Path,
        default=ROOT / "backend" / "data" / "graph.json",
    )
    parser.add_argument(
        "--fare-table",
        type=Path,
        default=ROOT / "backend" / "data" / "fare_table.json",
    )
    parser.add_argument("--out", type=Path, help="CSV出力先。省略時は集計だけ表示")
    parser.add_argument(
        "--all",
        action="store_true",
        help="fareDistanceを通らないO-Dも含める",
    )
    args = parser.parse_args()

    data = load_graph_data(args.graph)
    adj = build_adjacency(data.edges)
    table = load_fare_table(args.fare_table)
    stations = sorted(data.stations, key=lambda station: station.id)

    rows: list[dict[str, object]] = []
    reachable_pairs = 0
    changed_fares = 0
    outside_fare_table = 0
    for index, origin in enumerate(stations):
        routes = shortest_routes_from(adj, origin.id, OptimizeBy.distance)
        for destination in stations[index + 1 :]:
            result = routes.get(destination.id)
            if result is None:
                continue
            reachable_pairs += 1
            path, _distance, _time = result
            if not args.all and fare_distance_override_count(adj, path) == 0:
                continue
            comparison = compare_fare_calculations(adj, path, table)
            if comparison.old_fare is None or comparison.new_fare is None:
                outside_fare_table += 1
            fare_changed = (
                comparison.old_fare is not None
                and comparison.new_fare is not None
                and comparison.old_fare != comparison.new_fare
            )
            changed_fares += int(fare_changed)
            rows.append(
                {
                    "fromStationId": origin.id,
                    "fromStationName": origin.name,
                    "toStationId": destination.id,
                    "toStationName": destination.name,
                    "geometricKm": round(comparison.geometric_km, 3),
                    "fareKm": round(comparison.fare_km, 3),
                    "oldFare": comparison.old_fare,
                    "newFare": comparison.new_fare,
                    "fareChanged": "YES" if fare_changed else "",
                    "overriddenEdges": comparison.overridden_edges,
                    "totalEdges": comparison.total_edges,
                }
            )

    rows.sort(
        key=lambda row: (
            row["fareChanged"] != "YES",
            -abs(float(row["fareKm"]) - float(row["geometricKm"])),
            str(row["fromStationId"]),
            str(row["toStationId"]),
        )
    )

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        fieldnames = [
            "fromStationId",
            "fromStationName",
            "toStationId",
            "toStationName",
            "geometricKm",
            "fareKm",
            "oldFare",
            "newFare",
            "fareChanged",
            "overriddenEdges",
            "totalEdges",
        ]
        with args.out.open("w", encoding="utf-8-sig", newline="") as file:
            writer = csv.DictWriter(file, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)

    print(f"到達可能O-D: {reachable_pairs}")
    print(f"fareDistance影響O-D: {len(rows)}")
    print(f"運賃変更O-D: {changed_fares}")
    print(f"運賃表上限外O-D: {outside_fare_table}")
    if args.out:
        print(f"レポート: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
