#!/usr/bin/env python3
"""graph.json の駅間距離を、公式の営業キロと突合して差分を報告する。

背景
----
`scripts/sync_geo_from_n02.py` は国土数値情報 N02 の線路ジオメトリから
「線路沿いの実測距離」を算出して `graph.json` の `edges[].distance` に入れている。
一方 `backend/app/fare.py` / `docs/fare_calculation.md` は運賃計算に
「営業キロ」を前提としている。営業キロは実測値ではなく公示値のため、
両者は一致しない。このスクリプトはそのズレを定量化する。

照合データ
----------
全国鉄道運行本数データ（2026年版）／西澤明（地域・交通データ研究所代表、
東京大学空間情報科学研究センター客員研究員）
https://gtfs-gis.jp/railway_honsu/
ライセンス: CC-BY 4.0 / ODbL

このデータの区間は「列車の起点・終点となる駅で区切った区間」単位のため、
駅間単位ではない。graph.json 側は区間内の駅間距離を合計して比較する。

使い方
------
  python verify_fare_km.py --graph backend/data/graph.json --honsu honsu2026.csv
  python verify_fare_km.py --graph ... --honsu ... --out report.csv --tolerance 0.05

終了コード
----------
  0: 許容誤差内（または --no-fail 指定時）
  1: 許容誤差を超える区間あり
  2: 入力エラー
"""

from __future__ import annotations

import argparse
import csv
import heapq
import io
import json
import math
import sys
from collections import defaultdict
from pathlib import Path

# Windows(cp932)コンソールでも UTF-8 で出力する
if sys.stdout.encoding and sys.stdout.encoding.lower() not in ("utf-8", "utf8"):
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
if sys.stderr.encoding and sys.stderr.encoding.lower() not in ("utf-8", "utf8"):
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

# 照合データの路線名 -> graph.json の lineId 候補（先に一致したものを採用）
LINE_MAP: dict[str, list[str]] = {
    "東海道線": ["A"],
    "山陽線": ["A"],
    "北陸線": ["A"],
    "赤穂線": ["A"],
    "大阪環状線": ["O"],
    "福知山線": ["G"],
    "片町線": ["H"],
    "JR東西線": ["H"],
    "関西線": ["Q", "V"],       # 大和路線(Q) と 関西本線(V) に分割されている
    "おおさか東線": ["F"],
    "阪和線": ["R"],
    "阪和線（支線）": ["HA"],
    "奈良線": ["D"],
    "湖西線": ["B"],
    "草津線": ["C"],
    "山陰線": ["E"],            # 嵯峨野線
    "桜井線": ["U"],            # 万葉まほろば線
    "和歌山線": ["T"],
    "関西空港線": ["S"],
    "播但線": ["J"],
    "紀勢線": ["W"],
    "桜島線": ["P"],            # JRゆめ咲線
    "加古川線": ["I"],
}

OPERATOR = "JR西日本"


def load_graph(path: Path):
    with path.open(encoding="utf-8") as f:
        g = json.load(f)
    for key in ("stations", "lines", "edges"):
        if key not in g:
            raise ValueError(f"graph.json に '{key}' がありません: {path}")

    name_to_ids: dict[str, list[str]] = defaultdict(list)
    for s in g["stations"]:
        name_to_ids[s["name"]].append(s["id"])

    # (lineId, stationId) -> [(隣駅Id, 距離)]
    adj: dict[tuple[str, str], list[tuple[str, float]]] = defaultdict(list)
    for e in g["edges"]:
        a, b, ln = e["fromStationId"], e["toStationId"], e["lineId"]
        d = float(e["distance"])
        adj[(ln, a)].append((b, d))
        adj[(ln, b)].append((a, d))

    line_names = {l["id"]: l["name"] for l in g["lines"]}
    return g, dict(name_to_ids), adj, line_names


def shortest_within_line(adj, line_id: str, start_ids, goal_ids) -> float | None:
    """同一 lineId 内だけを辿って最短距離を返す。到達不能なら None。"""
    goal = set(goal_ids)
    dist: dict[str, float] = {}
    pq: list[tuple[float, str]] = []
    for sid in start_ids:
        dist[sid] = 0.0
        heapq.heappush(pq, (0.0, sid))
    while pq:
        d, u = heapq.heappop(pq)
        if d > dist.get(u, math.inf) + 1e-9:
            continue
        if u in goal:
            return round(d, 1)
        for v, w in adj[(line_id, u)]:
            nd = d + w
            if nd < dist.get(v, math.inf) - 1e-9:
                dist[v] = nd
                heapq.heappush(pq, (nd, v))
    return None


def load_honsu(path: Path):
    """営業キロデータを読む。Shift-JIS(cp932) と UTF-8 の両方を試す。"""
    last_err = None
    for enc in ("cp932", "utf-8-sig", "utf-8"):
        try:
            with path.open(encoding=enc, newline="") as f:
                rows = list(csv.reader(f))
            if rows and "営業キロ" in rows[0]:
                return rows, enc
        except (UnicodeDecodeError, LookupError) as e:
            last_err = e
    raise ValueError(f"営業キロCSVを読めません（列 '営業キロ' が見つからない）: {path} / {last_err}")


def main() -> int:
    p = argparse.ArgumentParser(description="graph.json の距離を公式営業キロと突合する")
    p.add_argument("--graph", type=Path, default=Path("backend/data/graph.json"))
    p.add_argument("--honsu", type=Path, default=Path("data/honsu2026.csv"),
                   help="全国鉄道運行本数データの 路線別・区間別 CSV")
    p.add_argument("--tolerance", type=float, default=0.05,
                   help="許容誤差[km]。既定 0.05（=表示上0.1km未満のズレは許す）")
    p.add_argument("--out", type=Path, default=None, help="差分レポートのCSV出力先")
    p.add_argument("--no-fail", action="store_true", help="ズレがあっても終了コード0を返す")
    p.add_argument("--quiet", action="store_true", help="一致した区間を表示しない")
    args = p.parse_args()

    if not args.graph.exists():
        print(f"ERROR: graph.json が見つかりません: {args.graph}", file=sys.stderr)
        return 2
    if not args.honsu.exists():
        print(f"ERROR: 営業キロCSVが見つかりません: {args.honsu}", file=sys.stderr)
        print("       https://gtfs-gis.jp/railway_honsu/ から", file=sys.stderr)
        print("       unkohonsu2026_rosen_kukan_sjis.csv を取得してください", file=sys.stderr)
        return 2

    try:
        _, name_to_ids, adj, line_names = load_graph(args.graph)
        rows, enc = load_honsu(args.honsu)
    except ValueError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2

    header = rows[0]
    try:
        i_op, i_line = header.index("事業者名"), header.index("路線名")
        i_from, i_to = header.index("起点駅"), header.index("終点駅")
        i_km = header.index("営業キロ")
    except ValueError as e:
        print(f"ERROR: 想定した列が見つかりません: {e}", file=sys.stderr)
        return 2

    results = []
    skipped_line: set[str] = set()
    skipped_station: list[tuple[str, str, str]] = []

    for r in rows[1:]:
        if len(r) <= i_km or r[i_op] != OPERATOR:
            continue
        csv_line = r[i_line]
        candidates = LINE_MAP.get(csv_line)
        if not candidates:
            skipped_line.add(csv_line)
            continue
        a, b = r[i_from], r[i_to]
        if a not in name_to_ids or b not in name_to_ids:
            skipped_station.append((csv_line, a, b))
            continue
        try:
            official = float(r[i_km])
        except ValueError:
            continue

        got = None
        used = None
        for lid in candidates:
            got = shortest_within_line(adj, lid, name_to_ids[a], name_to_ids[b])
            if got is not None:
                used = lid
                break
        if got is None:
            skipped_station.append((csv_line, a, b))
            continue

        diff = round(got - official, 2)
        ceil_official, ceil_got = math.ceil(official - 1e-9), math.ceil(got - 1e-9)
        results.append({
            "路線名": csv_line,
            "lineId": used,
            "起点駅": a,
            "終点駅": b,
            "公式営業キロ": official,
            "graph距離": got,
            "差": diff,
            "切上後_公式": ceil_official,
            "切上後_graph": ceil_got,
            "運賃帯変化": "YES" if ceil_official != ceil_got else "",
        })

    if not results:
        print("比較できる区間がありませんでした。LINE_MAP と駅名表記を確認してください。", file=sys.stderr)
        return 2

    over = [r for r in results if abs(r["差"]) > args.tolerance]
    band = [r for r in results if r["運賃帯変化"] == "YES"]
    results.sort(key=lambda r: -abs(r["差"]))

    print(f"照合データ: {args.honsu.name} (encoding={enc})")
    print(f"グラフ    : {args.graph}")
    print(f"許容誤差  : ±{args.tolerance} km")
    print()
    print(f"{'路線':<12}{'区間':<26}{'営業キロ':>9}{'graph':>8}{'差':>8}  帯")
    print("-" * 72)
    for r in results:
        if args.quiet and abs(r["差"]) <= args.tolerance:
            continue
        seg = f"{r['起点駅']}→{r['終点駅']}"
        flag = " ★運賃帯が変わる" if r["運賃帯変化"] else ""
        print(f"{r['路線名']:<12}{seg:<26}{r['公式営業キロ']:>9.1f}{r['graph距離']:>8.1f}{r['差']:>+8.2f}{flag}")

    print("-" * 72)
    print(f"比較区間数        : {len(results)}")
    print(f"許容誤差超過      : {len(over)} ({len(over)/len(results)*100:.0f}%)")
    print(f"運賃帯が変わる区間: {len(band)}")
    if results:
        worst = max(results, key=lambda r: abs(r["差"]))
        print(f"最大誤差          : {worst['差']:+.2f} km ({worst['路線名']} {worst['起点駅']}→{worst['終点駅']})")

    if skipped_line:
        print(f"\n[skip] LINE_MAP 未定義の路線: {', '.join(sorted(skipped_line))}")
    if skipped_station:
        print(f"[skip] 駅名不一致 or 経路なし: {len(skipped_station)} 区間")
        for ln, a, b in skipped_station[:10]:
            print(f"        {ln} {a}→{b}")
        if len(skipped_station) > 10:
            print(f"        … 他 {len(skipped_station)-10} 件")

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(results[0].keys()))
            w.writeheader()
            w.writerows(results)
        print(f"\nレポート出力: {args.out}")

    print("\n出典: 全国鉄道運行本数データ2026 / 西澤明（地域・交通データ研究所）, CC-BY 4.0")

    if over and not args.no_fail:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
