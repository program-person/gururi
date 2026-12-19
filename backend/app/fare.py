import json
import logging
import math
from dataclasses import dataclass
from pathlib import Path

from app.graph import Adjacency
from app.models import FareTable, OptimizeBy
from app.routing import shortest_route

_DEFAULT_TABLE_PATH = Path(__file__).resolve().parent.parent / "data" / "fare_table.json"

# 幹線と地方交通線にまたがる場合、合計営業キロがこれ以下なら換算キロを使わず
# 営業キロ合計で地方交通線表(B表)を引く（JRの運賃計算規則）。これを超える場合は
# 運賃計算キロ（幹線の営業キロ + 地方交通線の換算キロ）で幹線表を引く。
_SHORT_MIXED_KM_THRESHOLD = 10.0

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class FareComparison:
    geometric_km: float
    fare_km: float
    old_fare: int | None
    new_fare: int | None
    overridden_edges: int
    total_edges: int


@dataclass(frozen=True)
class _FareEdge:
    from_station_id: str
    to_station_id: str
    line_id: str
    geometric_distance: float
    fare_distance: float
    has_override: bool


def load_fare_table(path: Path = _DEFAULT_TABLE_PATH) -> FareTable:
    raw = json.loads(path.read_text(encoding="utf-8"))
    return FareTable.model_validate(raw)


def _lookup_fare(km: float, bands: list) -> int:
    """営業キロ(または運賃計算キロ)からキロ地帯を引いて運賃を返す。

    1km未満は切り上げてから帯を昇順に走査する（3.5km等の端数が最終帯に
    落ちてしまう旧実装のバグを修正）。表の最大キロを超えた場合はValueError。
    """
    # 浮動小数の誤差で 3.0000000001 のようになるケースを吸収してから切り上げる
    km_ceiled = math.ceil(round(km, 6) - 1e-9)
    km_ceiled = max(km_ceiled, 0)
    for band in bands:
        if km_ceiled <= band.to_km:
            return band.fare
    raise ValueError(
        f"Fare table exceeded: {km_ceiled}km (table max {bands[-1].to_km}km)"
    )


def _edge_details(
    adj: Adjacency, path: list[tuple[str, str]]
) -> list[_FareEdge]:
    """shortest_route の path (station_id, line_id) 列から、各区間の
    (from_station_id, to_station_id, line_id, distance) を隣接リストから復元する。
    """
    edges: list[_FareEdge] = []
    for i in range(1, len(path)):
        u = path[i - 1][0]
        v, line_id = path[i]
        distance = 0.0
        matched_line_id = line_id
        found = False
        for n_id, lid, dist, _time in adj.get(u, []):
            if n_id == v and lid == line_id:
                distance = dist
                found = True
                break
        else:
            # 完全一致が見つからない場合は駅ペアのみで代替（理論上発生しない想定）
            for n_id, lid, dist, _time in adj.get(u, []):
                if n_id == v:
                    distance = dist
                    matched_line_id = lid
                    found = True
                    break
        if not found:
            # 距離を黙って0加算すると運賃が過小になるため痕跡を残す
            logger.warning(
                "edge not found: %s -> %s (line %s); distance treated as 0", u, v, line_id
            )
        key = (u, v, matched_line_id)
        fare_distances = getattr(adj, "fare_distances", {})
        fare_distance = fare_distances.get(key, distance)
        edges.append(
            _FareEdge(
                from_station_id=u,
                to_station_id=v,
                line_id=matched_line_id,
                geometric_distance=distance,
                fare_distance=fare_distance,
                has_override=key in fare_distances,
            )
        )
    return edges


def fare_distance_for_path(
    adj: Adjacency,
    path: list[tuple[str, str]],
    *,
    use_fare_distance: bool = True,
) -> float:
    edges = _edge_details(adj, path)
    return sum(
        edge.fare_distance if use_fare_distance else edge.geometric_distance
        for edge in edges
    )


def fare_distance_override_count(
    adj: Adjacency, path: list[tuple[str, str]]
) -> int:
    fare_distances = getattr(adj, "fare_distances", {})
    return sum(
        (path[index - 1][0], path[index][0], path[index][1]) in fare_distances
        for index in range(1, len(path))
    )


def _airport_surcharge(stations: list[str], table: FareTable) -> int:
    """関西空港線区間の加算運賃を1回だけ適用する。

    加算運賃はJRの規則上、乗車券のO-D（区間の両端）ごとに定まる。
    りんくうタウンを経由しても日根野～関西空港が1本の加算運賃(220円)で
    あり、日根野～りんくうタウン(160円)とりんくうタウン～関西空港(170円)
    を separately 合算するわけではない。そのため、経路のうち加算運賃
    区間（airport_surcharges に登場する駅群）に触れた最初と最後の駅を
    実際のO-Dとみなし、その組み合わせに一致する加算運賃を1件だけ適用する。
    """
    zone_stations: set[str] = set()
    for entry in table.airport_surcharges:
        zone_stations.add(entry.from_station_id)
        zone_stations.add(entry.to_station_id)

    touched = [sid for sid in stations if sid in zone_stations]
    if len(touched) < 2:
        return 0

    pair = {touched[0], touched[-1]}
    if len(pair) < 2:
        return 0

    for entry in table.airport_surcharges:
        if {entry.from_station_id, entry.to_station_id} == pair:
            return entry.surcharge
    return 0


def _compute_fare_from_details(
    stations: list[str],
    edges: list[_FareEdge],
    table: FareTable,
    *,
    use_fare_distance: bool = True,
) -> int:
    if not edges:
        return 0

    # 特定運賃（競合私鉄対抗の特定区間運賃）は発着駅ペアで決まり、
    # キロ地帯の表引きより優先される（常に表引きより安い額が設定されている）
    specific_fare = table.specific_fare_for(stations[0], stations[-1])
    if specific_fare is not None:
        return specific_fare

    def edge_distance(edge: _FareEdge) -> float:
        return edge.fare_distance if use_fare_distance else edge.geometric_distance

    total_km = sum(edge_distance(edge) for edge in edges)
    surcharge = _airport_surcharge(stations, table)

    if all(sid in table.denshaku_station_ids for sid in stations):
        return _lookup_fare(total_km, table.denshaku) + surcharge

    local_km = sum(
        edge_distance(edge) for edge in edges if edge.line_id in table.local_line_ids
    )
    trunk_km = total_km - local_km

    if local_km <= 0:
        return _lookup_fare(total_km, table.trunk) + surcharge

    if trunk_km <= 0:
        # 全区間が地方交通線: 営業キロで地方交通線表(B表)を引く
        return _lookup_fare(total_km, table.local) + surcharge

    if total_km <= _SHORT_MIXED_KM_THRESHOLD:
        # 幹線と地方交通線にまたがり合計10km以下: 営業キロ合計でB表
        fare = _lookup_fare(total_km, table.local)
    else:
        # 運賃計算キロ（幹線の営業キロ + 地方交通線の換算キロ）で幹線表
        fare = _lookup_fare(
            trunk_km + local_km * table.local_conversion_factor, table.trunk
        )

    return fare + surcharge


def compute_fare(
    adj: Adjacency,
    path: list[tuple[str, str]],
    table: FareTable,
    *,
    use_fare_distance: bool = True,
) -> int:
    """経路(shortest_route の戻り値のpath)から片道普通運賃を計算する。"""
    return _compute_fare_from_details(
        [station_id for station_id, _line_id in path],
        _edge_details(adj, path),
        table,
        use_fare_distance=use_fare_distance,
    )


def compare_fare_calculations(
    adj: Adjacency,
    path: list[tuple[str, str]],
    table: FareTable,
) -> FareComparison:
    """同じ探索経路について、移行前後の距離と運賃を比較する。"""
    edges = _edge_details(adj, path)
    stations = [station_id for station_id, _line_id in path]
    geometric_km = sum(edge.geometric_distance for edge in edges)
    fare_km = sum(edge.fare_distance for edge in edges)

    def calculate(*, use_fare_distance: bool) -> int | None:
        try:
            return _compute_fare_from_details(
                stations,
                edges,
                table,
                use_fare_distance=use_fare_distance,
            )
        except ValueError:
            # 運賃表の収録上限を超えるO-Dも距離差分の監査対象には残す。
            return None

    return FareComparison(
        geometric_km=geometric_km,
        fare_km=fare_km,
        old_fare=calculate(use_fare_distance=False),
        new_fare=calculate(use_fare_distance=True),
        overridden_edges=sum(edge.has_override for edge in edges),
        total_edges=len(edges),
    )


def calc_direct_fare(
    adj: Adjacency,
    start: str,
    end: str,
    table: FareTable,
) -> tuple[float, int, int]:
    """出発〜終着の最短キロ程とIC・きっぷ運賃を返す。(km, ic, ticket)

    JR西日本はICOCA運賃ときっぷ運賃が同額（1円単位運賃は未導入）のため、
    ic/ticketは常に同じ値を返す。
    """
    result = shortest_route(adj, start, end, OptimizeBy.distance)
    if result is None:
        return 0.0, 0, 0
    path, total_km, _ = result
    fare = compute_fare(adj, path, table)
    return total_km, fare, fare
