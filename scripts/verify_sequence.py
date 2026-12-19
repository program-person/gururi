#!/usr/bin/env python3
"""graph.json の駅順・駅の存在・路線所属を、駅データ.jp と突合して差分を報告する。

背景
----
`backend/data/graph.json` の駅リストは当初 LLM が生成したもので、駅順の入れ替わり・
駅の欠落・存在しない駅の捏造・路線の取り違えが手作業で 19 件見つかっている（`wrong.md`）。
大回り乗車は「同一駅を二度通らない」が制約の中核なので、駅が 1 つ欠けるだけで
ルートの正当性判定が狂う。また `scripts/sync_geo_from_n02.py` は線路ジオメトリから
距離を再計算するため、駅が欠落していても区間の合計距離は変わらず距離検証では
検出できない。だから駅順・駅の存在は独立に検証する必要がある。

照合データ
----------
駅データ.jp（株式会社バリューアンドビジョン） https://ekidata.jp/
  - 事業者データ  company*.csv  … JR西日本の事業者コード特定
  - 路線データ    line*free.csv … 路線名・路線コード
  - 駅データ      station*free.csv … 駅名・緯度経度・所属路線
  - 接続駅データ  join*.csv     … 隣接リスト（本命）

このデータは無保証（利用規約 4 条・5 条）。**駅データ.jp は「正解」ではない。**
不一致は「gururi が間違っている」ではなく「2 つのデータが食い違っている」という
事実にすぎない。どちらが正しいかの判断は人間に残すため、本スクリプトは
graph.json を一切書き換えない（`--write` 相当のオプションは意図的に持たない）。

設計メモ
--------
* 路線 ID の対応付けはしない。graph.json の lineId は運転系統ベース
  （A = JR京都線＋琵琶湖線＋JR神戸線＋北陸本線、H = JR東西線＋学研都市線）で、
  駅データ.jp 側の路線区分と 1 対 1 に対応しない。路線名でマッチさせると
  対応表の保守が破綻するので、**隣接関係そのもの**を突き合わせる。
  路線所属は、実際に一致したエッジから lineId → 駅データ.jp 路線の対応を
  逆算し、そこから外れたエッジだけを別枠で報告する（自己較正）。
* 経路探索は駅データ.jp の路線単位の部分グラフに閉じて行う。接続駅データは
  路線ごとに線形（環状線のみ閉路）なので、路線をまたいだ迂回で偽の隣接が
  成立するのを防げる。
* 駅の同定は「正規化した駅名の一致」かつ「緯度経度が近いこと」の AND。
  JR西日本内にも同名駅（大久保など）があるため、名前だけでは同定できない。

使い方
------
  python scripts/verify_sequence.py --data-dir data/ekidata
  python scripts/verify_sequence.py --data-dir data/ekidata --out docs/sequence_report.csv

  # PowerShell で複数オプションを付ける場合（&& は使えない）
  python scripts/verify_sequence.py --data-dir data/ekidata --out report.csv --no-fail

終了コード
----------
  0: 不一致なし（または --no-fail 指定時）
  1: 不一致あり
  2: 入力エラー
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import math
import sys
import unicodedata
from collections import Counter, defaultdict, deque
from pathlib import Path

# Windows(cp932)コンソールでも UTF-8 で出力する
if sys.stdout.encoding and sys.stdout.encoding.lower() not in ("utf-8", "utf8"):
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
if sys.stderr.encoding and sys.stderr.encoding.lower() not in ("utf-8", "utf8"):
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parent.parent

JRW_COMPANY_NAME = "JR西日本"

# 駅データ.jp の e_status: 0=運用中 / 1=運用前 / 2=廃止
STATUS_ACTIVE = "0"

# 駅名正規化で吸収しきれない表記ゆれの手動対応表（graph.json 表記 → 駅データ.jp 表記）。
# 正規化後の文字列同士で引く。実データで偽陽性が出たものだけを、根拠を添えて足すこと。
MANUAL_NAME_ALIASES: dict[str, str] = {}

# 種別（レポートの分類キー）
KIND_MISSING_STATION = "駅欠落疑い"
KIND_NO_ADJACENCY = "隣接関係なし"
KIND_EXTRA_STATION = "余分な駅疑い"
KIND_UNKNOWN_STATION = "未同定駅"
KIND_LINE_MISMATCH = "路線所属相違"

EARTH_RADIUS_KM = 6371.0088


# ---------------------------------------------------------------- 共通ユーティリティ


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """2 点間の大円距離[km]。shapely 等に依存しないため自前で持つ。"""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = phi2 - phi1
    d_lambda = math.radians(lng2 - lng1)
    a = math.sin(d_phi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(a))


# 小書き仮名・異体仮名の統一。NFKC では「ヶ」は「ケ」にならないので明示的に潰す。
# 「忍ケ丘 / 忍ヶ丘」「島ケ原 / 島ヶ原」「三ノ宮 / 三の宮」対策。
_KANA_UNIFY = str.maketrans({
    "ヶ": "ケ",
    "ヵ": "カ",
    "之": "ノ",
    "の": "ノ",
})

# 駅名から落とす記号（中点・括弧・空白）。長音記号「ー」は
# 「ユニバーサルシティ」等で意味を持つので落とさない。
_DROP_CHARS = set(" 　\t・（）()［］[]「」")


def normalize_name(name: str) -> str:
    """駅名を突合用に正規化する。

    NFKC（全角英数→半角、半角カナ→全角カナ）→ 仮名統一 → 記号除去 の順。
    「ＪＲ総持寺」→「JR総持寺」、「忍ヶ丘」→「忍ケ丘」、「田井ノ瀬」→「田井ノ瀬」。
    """
    s = unicodedata.normalize("NFKC", name).strip()
    s = s.translate(_KANA_UNIFY)
    s = "".join(ch for ch in s if ch not in _DROP_CHARS)
    return MANUAL_NAME_ALIASES.get(s, s)


def read_csv_rows(path: Path, required_column: str) -> tuple[list[dict[str, str]], str]:
    """CSV を dict のリストで読む。BOM の有無が版によって変わりうるため
    utf-8-sig → utf-8 → cp932 の順にフォールバックする。"""
    last_err: Exception | None = None
    for enc in ("utf-8-sig", "utf-8", "cp932"):
        try:
            with path.open(encoding=enc, newline="") as f:
                rows = list(csv.DictReader(f))
        except (UnicodeDecodeError, LookupError) as e:
            last_err = e
            continue
        if rows and required_column in rows[0]:
            return rows, enc
        last_err = ValueError(f"列 '{required_column}' が見つかりません")
    raise ValueError(f"CSV を読めません: {path} / {last_err}")


def pick_file(data_dir: Path, prefix: str) -> Path:
    """data_dir から prefix で始まる CSV を選ぶ。

    ファイル名に版の日付が入っている（station20260731free.csv 等）ので
    固定名では引けない。複数あれば名前順で最後＝最新版を採る。
    """
    matches = sorted(p for p in data_dir.glob(f"{prefix}*.csv") if p.is_file())
    if not matches:
        raise ValueError(f"{data_dir} に {prefix}*.csv がありません")
    return matches[-1]


# ---------------------------------------------------------------- 読み込み


def load_graph(path: Path) -> dict:
    with path.open(encoding="utf-8") as f:
        graph = json.load(f)
    for key in ("stations", "lines", "edges"):
        if key not in graph:
            raise ValueError(f"graph.json に '{key}' がありません: {path}")
    return graph


class EkidataSet:
    """駅データ.jp の 4 ファイルを読み、JR西日本の在来線だけを保持する。"""

    def __init__(self, data_dir: Path):
        company_path = pick_file(data_dir, "company")
        line_path = pick_file(data_dir, "line")
        station_path = pick_file(data_dir, "station")
        join_path = pick_file(data_dir, "join")

        companies, self.enc_company = read_csv_rows(company_path, "company_cd")
        lines, self.enc_line = read_csv_rows(line_path, "line_cd")
        stations, self.enc_station = read_csv_rows(station_path, "station_cd")
        joins, self.enc_join = read_csv_rows(join_path, "line_cd")

        self.files = {
            "company": company_path,
            "line": line_path,
            "station": station_path,
            "join": join_path,
        }

        jrw = [c for c in companies if c["company_name"] == JRW_COMPANY_NAME]
        if not jrw:
            raise ValueError(f"事業者データに '{JRW_COMPANY_NAME}' がありません: {company_path}")
        self.company_cd = jrw[0]["company_cd"]

        # 新幹線は駅データ.jp 無償版に駅が収録されていない（接続駅データだけ残る）。
        # 大阪近郊区間に新幹線は含まれないので路線ごと除外する。
        self.line_name: dict[str, str] = {}
        self.shinkansen_lines: set[str] = set()
        self.inactive_lines: set[str] = set()
        for line in lines:
            if line["company_cd"] != self.company_cd:
                continue
            if "新幹線" in line["line_name"]:
                self.shinkansen_lines.add(line["line_cd"])
                continue
            if line["e_status"] != STATUS_ACTIVE:
                self.inactive_lines.add(line["line_cd"])
                continue
            self.line_name[line["line_cd"]] = line["line_name"]

        # 駅（運用中のみ）。同一駅でも路線ごとに station_cd が別に振られる。
        self.stations: dict[str, dict] = {}
        self.retired_station_cds: set[str] = set()
        self.all_station_cds: set[str] = set()
        for s in stations:
            self.all_station_cds.add(s["station_cd"])
            if s["line_cd"] not in self.line_name:
                continue
            if s["e_status"] != STATUS_ACTIVE:
                self.retired_station_cds.add(s["station_cd"])
                continue
            self.stations[s["station_cd"]] = {
                "cd": s["station_cd"],
                "g_cd": s["station_g_cd"],
                "name": s["station_name"],
                "norm": normalize_name(s["station_name"]),
                "line_cd": s["line_cd"],
                "lat": float(s["lat"]),
                "lng": float(s["lon"]),
            }

        # 隣接（路線ごとの部分グラフ）
        self.adj: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
        self.pairs: list[tuple[str, str, str]] = []  # (line_cd, cd1, cd2)
        self.skew_unknown_cd: list[tuple[str, str, str]] = []
        self.skew_retired_cd: list[tuple[str, str, str]] = []
        for j in joins:
            line_cd = j["line_cd"]
            if line_cd not in self.line_name:
                continue  # 新幹線・他社・廃線
            a, b = j["station_cd1"], j["station_cd2"]
            bad = [cd for cd in (a, b) if cd not in self.stations]
            if bad:
                # 駅データと接続駅データで版がずれていると起きうる。握りつぶさず記録する。
                unknown = [cd for cd in bad if cd not in self.all_station_cds]
                if unknown:
                    self.skew_unknown_cd.append((line_cd, a, b))
                else:
                    self.skew_retired_cd.append((line_cd, a, b))
                continue
            self.adj[line_cd][a].add(b)
            self.adj[line_cd][b].add(a)
            self.pairs.append((line_cd, a, b))

        # 接続駅データに 1 度も現れない駅（＝新設駅で接続情報が未反映の疑い）
        connected = {cd for line in self.adj.values() for cd in line}
        self.skew_isolated = sorted(set(self.stations) - connected)

        # 正規化駅名 → 駅レコード
        self.by_norm_name: dict[str, list[dict]] = defaultdict(list)
        for s in self.stations.values():
            self.by_norm_name[s["norm"]].append(s)

        # station_cd → その駅が属する line_cd（探索の枝刈り用）
        self.lines_of_cd: dict[str, str] = {cd: s["line_cd"] for cd, s in self.stations.items()}


# ---------------------------------------------------------------- 駅の同定


def match_stations(graph: dict, eki: EkidataSet, max_dist_km: float):
    """graph.json の駅を駅データ.jp の駅に対応づける。

    同名別駅があるので「正規化名一致」だけでは足りない。緯度経度が
    max_dist_km 以内であることを AND 条件にして絞り込む。
    """
    cd_by_gid: dict[str, set[str]] = defaultdict(set)
    gid_by_cd: dict[str, str] = {}
    unknown: list[dict] = []
    ambiguous: list[dict] = []

    for st in graph["stations"]:
        gid, name = st["id"], st["name"]
        norm = normalize_name(name)
        candidates = eki.by_norm_name.get(norm, [])
        scored = [(haversine_km(st["lat"], st["lng"], c["lat"], c["lng"]), c) for c in candidates]
        near = [(d, c) for d, c in scored if d <= max_dist_km]

        if not near:
            nearest = min(scored, key=lambda x: x[0]) if scored else None
            unknown.append({
                "id": gid,
                "name": name,
                "note": (
                    f"同名駅はあるが最寄でも {nearest[0]:.1f}km 離れている"
                    f"（{eki.line_name[nearest[1]['line_cd']]}）"
                    if nearest else "駅データ.jp に同名の JR西日本の駅が無い"
                ),
            })
            continue

        # 同名かつ近接した別駅（station_g_cd が割れる）は同定できていない可能性がある
        groups = {c["g_cd"] for _, c in near}
        if len(groups) > 1:
            ambiguous.append({
                "id": gid,
                "name": name,
                "note": f"{max_dist_km}km 以内に station_g_cd の異なる同名駅が {len(groups)} 件",
            })

        for _, c in near:
            cd_by_gid[gid].add(c["cd"])
            gid_by_cd[c["cd"]] = gid

    return dict(cd_by_gid), gid_by_cd, unknown, ambiguous


# ---------------------------------------------------------------- 探索


def bfs_path(adj: dict[str, set[str]], starts: set[str], goals: set[str], max_hops: int):
    """adj 上で starts から goals への最短経路（ノード列）を返す。無ければ None。"""
    if not starts or not goals:
        return None
    prev: dict[str, str | None] = {s: None for s in starts}
    queue = deque((s, 0) for s in starts)
    while queue:
        node, hops = queue.popleft()
        if hops >= max_hops:
            continue
        for nxt in adj.get(node, ()):
            if nxt in prev:
                continue
            prev[nxt] = node
            if nxt in goals:
                path = [nxt]
                while prev[path[-1]] is not None:
                    path.append(prev[path[-1]])
                return list(reversed(path))
            queue.append((nxt, hops + 1))
    return None


def build_graph_adjacency(graph: dict) -> dict[str, set[str]]:
    adj: dict[str, set[str]] = defaultdict(set)
    for e in graph["edges"]:
        adj[e["fromStationId"]].add(e["toStationId"])
        adj[e["toStationId"]].add(e["fromStationId"])
    return adj


# ---------------------------------------------------------------- 検証本体


def verify(graph: dict, eki: EkidataSet, cd_by_gid, gid_by_cd, max_hops: int):
    """3 項目の検証を行い、findings のリストと路線対応の集計を返す。"""
    station_name = {s["id"]: s["name"] for s in graph["stations"]}
    graph_line_name = {l["id"]: l["name"] for l in graph["lines"]}
    graph_adj = build_graph_adjacency(graph)
    graph_edge_set = {frozenset((e["fromStationId"], e["toStationId"])) for e in graph["edges"]}

    findings: list[dict] = []
    # lineId → 一致した駅データ.jp 路線の出現回数（路線所属の自己較正に使う）
    matched_lines: dict[str, Counter] = defaultdict(Counter)
    edge_match_lines: dict[int, list[str]] = {}
    ok_edges = 0

    # --- 検証1・2a: graph のエッジが駅データ.jp 側で何ホップ離れているか
    for idx, e in enumerate(graph["edges"]):
        u, v, line_id = e["fromStationId"], e["toStationId"], e["lineId"]
        cds_u, cds_v = cd_by_gid.get(u, set()), cd_by_gid.get(v, set())
        if not cds_u or not cds_v:
            continue  # 未同定駅は検証3で別途報告する

        # 両端が同居する路線だけを探索対象にする
        lines_u = {eki.lines_of_cd[cd] for cd in cds_u}
        lines_v = {eki.lines_of_cd[cd] for cd in cds_v}
        best: tuple[int, str, list[str]] | None = None
        for line_cd in lines_u & lines_v:
            adj = eki.adj.get(line_cd)
            if not adj:
                continue
            path = bfs_path(adj, cds_u & set(adj), cds_v & set(adj), max_hops)
            if path is None:
                continue
            hops = len(path) - 1
            if best is None or hops < best[0]:
                best = (hops, line_cd, path)

        if best is None:
            findings.append({
                "種別": KIND_NO_ADJACENCY,
                "lineId": line_id,
                "駅A": station_name[u],
                "駅B": station_name[v],
                "ekidata路線": "",
                "詳細": f"駅データ.jp の同一路線上で {max_hops} ホップ以内に隣接関係が見つからない",
            })
            continue

        hops, line_cd, path = best
        if hops == 1:
            ok_edges += 1
            hit = [lc for lc in lines_u & lines_v
                   if eki.adj.get(lc) and any(
                       b in eki.adj[lc].get(a, set()) for a in cds_u for b in cds_v)]
            edge_match_lines[idx] = hit
            for lc in hit:
                matched_lines[line_id][lc] += 1
        else:
            inter = [eki.stations[cd] for cd in path[1:-1]]
            labels = []
            for s in inter:
                mapped = gid_by_cd.get(s["cd"])
                labels.append(f"{s['name']}{'(graphにも存在)' if mapped else ''}")
            findings.append({
                "種別": KIND_MISSING_STATION,
                "lineId": line_id,
                "駅A": station_name[u],
                "駅B": station_name[v],
                "ekidata路線": eki.line_name[line_cd],
                "詳細": f"間に {len(inter)} 駅ある: " + " / ".join(labels),
            })

    # --- 検証2b: 駅データ.jp で隣接する 2 駅が graph で直結されているか
    seen_pairs: set[tuple[str, str]] = set()
    for line_cd, a, b in eki.pairs:
        ga, gb = gid_by_cd.get(a), gid_by_cd.get(b)
        if ga is None or gb is None or ga == gb:
            continue  # 片方でも graph に無い＝その区間は収録範囲外
        key = tuple(sorted((ga, gb)))
        if key in seen_pairs:
            continue
        seen_pairs.add(key)
        if frozenset((ga, gb)) in graph_edge_set:
            continue
        path = bfs_path(graph_adj, {ga}, {gb}, max_hops)
        if path and len(path) > 2:
            inter = " / ".join(station_name[p] for p in path[1:-1])
            detail = f"graph では間に {len(path)-2} 駅を挟む: {inter}"
        elif path:
            detail = "graph では直結（重複検出）"
        else:
            detail = f"graph では {max_hops} ホップ以内に経路が無い"
        findings.append({
            "種別": KIND_EXTRA_STATION,
            "lineId": "",
            "駅A": station_name[ga],
            "駅B": station_name[gb],
            "ekidata路線": eki.line_name[line_cd],
            "詳細": detail,
        })

    # --- 検証3: graph にあって駅データ.jp のどの駅とも同定できない駅は呼び出し側で付与

    # --- 路線所属: 一致したエッジから lineId → 路線の主従を逆算し、外れ値を報告
    major: dict[str, set[str]] = {}
    for line_id, counter in matched_lines.items():
        strong = {lc for lc, n in counter.items() if n >= 2}
        # エッジ数が 1〜2 本しかない lineId（羽衣支線など）では全件が主要扱い
        major[line_id] = strong if strong else set(counter)
    for idx, e in enumerate(graph["edges"]):
        hit = edge_match_lines.get(idx)
        if not hit:
            continue
        line_id = e["lineId"]
        if major.get(line_id) and not (set(hit) & major[line_id]):
            findings.append({
                "種別": KIND_LINE_MISMATCH,
                "lineId": line_id,
                "駅A": station_name[e["fromStationId"]],
                "駅B": station_name[e["toStationId"]],
                "ekidata路線": " / ".join(eki.line_name[lc] for lc in hit),
                "詳細": f"lineId {line_id}（{graph_line_name.get(line_id, '')}）の"
                        f"他のエッジが属する路線と一致しない",
            })

    return findings, matched_lines, ok_edges


# ---------------------------------------------------------------- 出力


def print_line_mapping(matched_lines, eki: EkidataSet, graph: dict) -> None:
    graph_line_name = {l["id"]: l["name"] for l in graph["lines"]}
    print("\n■ lineId ⇔ 駅データ.jp 路線の対応（一致したエッジから逆算）")
    print(f"{'lineId':<8}{'graph路線名':<34}駅データ.jp 路線（エッジ数）")
    print("-" * 100)
    for line_id in sorted(matched_lines):
        counter = matched_lines[line_id]
        detail = ", ".join(
            f"{eki.line_name[lc]}({n})" for lc, n in counter.most_common()
        )
        print(f"{line_id:<8}{graph_line_name.get(line_id, ''):<34}{detail}")


def main() -> int:
    p = argparse.ArgumentParser(
        description="graph.json の駅順・駅の存在・路線所属を駅データ.jp と突合する")
    p.add_argument("--graph", type=Path, default=ROOT / "backend" / "data" / "graph.json")
    p.add_argument("--data-dir", type=Path, default=ROOT / "data" / "ekidata",
                   help="駅データ.jp の CSV 4 ファイルを置いたディレクトリ")
    p.add_argument("--max-dist", type=float, default=2.0,
                   help="駅同定に許す緯度経度の距離[km]。既定 2.0")
    p.add_argument("--max-hops", type=int, default=6,
                   help="隣接探索の最大ホップ数。既定 6")
    p.add_argument("--station-detail", action="append", default=None,
                   help="同定結果を詳細表示する駅名（既定: 新大阪／新幹線との取り違え確認用）")
    p.add_argument("--out", type=Path, default=None, help="差分レポートのCSV出力先")
    p.add_argument("--no-fail", action="store_true", help="不一致があっても終了コード0を返す")
    p.add_argument("--quiet", action="store_true", help="路線対応表を表示しない")
    args = p.parse_args()

    if not args.graph.exists():
        print(f"ERROR: graph.json が見つかりません: {args.graph}", file=sys.stderr)
        return 2
    if not args.data_dir.is_dir():
        print(f"ERROR: 駅データ.jp の CSV ディレクトリがありません: {args.data_dir}", file=sys.stderr)
        print("       https://ekidata.jp/ から 事業者/路線/駅/接続駅 の 4 データを取得し、", file=sys.stderr)
        print("       CSV をこのディレクトリに置いてください（ファイル名は版の日付入りのままでよい）",
              file=sys.stderr)
        return 2

    try:
        graph = load_graph(args.graph)
        eki = EkidataSet(args.data_dir)
    except (ValueError, KeyError, json.JSONDecodeError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2

    cd_by_gid, gid_by_cd, unknown, ambiguous = match_stations(graph, eki, args.max_dist)
    findings, matched_lines, ok_edges = verify(graph, eki, cd_by_gid, gid_by_cd, args.max_hops)

    for u in unknown:
        findings.append({
            "種別": KIND_UNKNOWN_STATION,
            "lineId": "",
            "駅A": u["name"],
            "駅B": "",
            "ekidata路線": "",
            "詳細": u["note"],
        })

    # --- ヘッダ
    print("照合データ: 駅データ.jp")
    for key in ("company", "line", "station", "join"):
        print(f"  {key:<8}: {eki.files[key].name}")
    print(f"グラフ    : {args.graph}")
    print(f"駅同定閾値: {args.max_dist} km / 探索上限: {args.max_hops} ホップ")
    print(f"対象      : JR西日本 在来線 {len(eki.line_name)} 路線 / "
          f"{len(eki.stations)} 駅 / {len(eki.pairs)} 隣接ペア")
    print(f"graph     : {len(graph['stations'])} 駅 / {len(graph['edges'])} エッジ / "
          f"{len(graph['lines'])} 路線ID")
    print()

    # --- 差分テーブル
    order = {KIND_MISSING_STATION: 0, KIND_UNKNOWN_STATION: 1, KIND_NO_ADJACENCY: 2,
             KIND_EXTRA_STATION: 3, KIND_LINE_MISMATCH: 4}
    findings.sort(key=lambda f: (order.get(f["種別"], 9), f["lineId"], f["駅A"]))

    print(f"{'種別':<10}{'line':<6}{'区間':<26}{'ekidata路線':<22}詳細")
    print("-" * 118)
    for f in findings:
        seg = f"{f['駅A']}→{f['駅B']}" if f["駅B"] else f["駅A"]
        print(f"{f['種別']:<10}{f['lineId']:<6}{seg:<26}{f['ekidata路線']:<22}{f['詳細']}")
    if not findings:
        print("（不一致なし）")
    print("-" * 118)

    counts = Counter(f["種別"] for f in findings)
    print(f"隣接一致エッジ    : {ok_edges} / {len(graph['edges'])}")
    for kind in (KIND_MISSING_STATION, KIND_UNKNOWN_STATION, KIND_NO_ADJACENCY,
                 KIND_EXTRA_STATION, KIND_LINE_MISMATCH):
        print(f"{kind:<18}: {counts.get(kind, 0)}")

    # --- 版ズレ警告（黙って握りつぶさない）
    skew_total = len(eki.skew_unknown_cd) + len(eki.skew_retired_cd) + len(eki.skew_isolated)
    if skew_total:
        print("\n[warn] 版ズレの可能性あり（駅データと接続駅データの版が異なるため起こりうる）")
        if eki.skew_unknown_cd:
            print(f"  接続駅データが参照する station_cd が駅データに無い: "
                  f"{len(eki.skew_unknown_cd)} ペア")
            for line_cd, a, b in eki.skew_unknown_cd[:5]:
                print(f"    {eki.line_name.get(line_cd, line_cd)} {a}-{b}")
        if eki.skew_retired_cd:
            print(f"  接続駅データが廃止/運用前の駅を参照: {len(eki.skew_retired_cd)} ペア")
            for line_cd, a, b in eki.skew_retired_cd[:5]:
                print(f"    {eki.line_name.get(line_cd, line_cd)} {a}-{b}")
        if eki.skew_isolated:
            print(f"  接続駅データに現れない駅（新設駅の疑い）: {len(eki.skew_isolated)} 駅")
            for cd in eki.skew_isolated[:5]:
                s = eki.stations[cd]
                print(f"    {s['name']}（{eki.line_name[s['line_cd']]}）")

    if ambiguous:
        print(f"\n[warn] 同名近接駅で同定が一意でない: {len(ambiguous)} 駅")
        for a in ambiguous:
            print(f"  {a['name']}: {a['note']}")

    # --- 新幹線の扱い（駅データ.jp 無償版に新幹線の駅は無い）
    print(f"\n[info] 除外した新幹線路線: {len(eki.shinkansen_lines)} / "
          f"廃線・運用前路線: {len(eki.inactive_lines)}")
    for name in (args.station_detail or ["新大阪"]):
        target = [s for s in graph["stations"] if s["name"] == name]
        if not target:
            print(f"[info] {name}: graph.json に存在しない")
            continue
        cds = sorted(cd_by_gid.get(target[0]["id"], set()))
        if not cds:
            print(f"[info] {name}: 駅データ.jp と同定できていない")
            continue
        detail = ", ".join(f"{cd}({eki.line_name[eki.stations[cd]['line_cd']]})" for cd in cds)
        print(f"[info] {name}: 在来線側の駅コードで同定 → {detail}")

    if not args.quiet:
        print_line_mapping(matched_lines, eki, graph)

    # --- CSV
    if args.out and findings:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(findings[0].keys()))
            w.writeheader()
            w.writerows(findings)
        print(f"\nレポート出力: {args.out}")
    elif args.out:
        print(f"\n不一致が無いためレポートは出力しませんでした: {args.out}")

    print("\n出典: 駅データ.jp（株式会社バリューアンドビジョン） https://ekidata.jp/")
    print("注意: 駅データ.jp は無保証データであり「正解」ではありません。"
          "不一致はどちらが誤りかの判断材料であって、修正指示ではありません。")

    if findings and not args.no_fail:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
