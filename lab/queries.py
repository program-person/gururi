"""Fixed benchmark query suite (Benchmark v1: 5 splits, 65 queries).

DO NOT MODIFY per experiment. Any benchmark revision must increment BENCHMARK_VERSION.
"""

from __future__ import annotations

from lab.solvers.base import RouteQuery

SPLIT_ORDER: tuple[str, ...] = (
    "eval_free_core",
    "eval_end_short",
    "eval_end_wide",
    "eval_by_fare",
    "eval_branch_edge",
)

SPLIT_LABELS: dict[str, str] = {
    "eval_free_core": "自由探索（ループ網内）",
    "eval_end_short": "終着指定（近〜中距離）",
    "eval_end_wide": "終着指定（広域・異エリア）",
    "eval_by_fare": "運賃指定（by-fare）",
    "eval_branch_edge": "枝駅・境界ケース",
}


def build_benchmark_queries() -> list[RouteQuery]:
    """Return the fixed Benchmark v1 query list (65 queries)."""
    queries: list[RouteQuery] = [
        # ------------------------------------------------------------------ #
        # 1. eval_free_core (15 queries): ループ網内の自由探索
        # ------------------------------------------------------------------ #
        RouteQuery("free_01", "eval_free_core", "free", "osak", max_time_min=480.0, max_stations=120, seed=101, description="大阪発・標準8h"),
        RouteQuery("free_02", "eval_free_core", "free", "osak", max_time_min=240.0, max_stations=120, seed=102, description="大阪発・半日4h"),
        RouteQuery("free_03", "eval_free_core", "free", "osak", max_time_min=600.0, max_stations=160, seed=103, description="大阪発・ロング10h"),
        RouteQuery("free_04", "eval_free_core", "free", "tenn", max_time_min=480.0, max_stations=120, seed=104, description="天王寺発・標準8h"),
        RouteQuery("free_05", "eval_free_core", "free", "kyot", max_time_min=480.0, max_stations=120, seed=105, description="京都発・標準8h"),
        RouteQuery("free_06", "eval_free_core", "free", "kyot", max_time_min=300.0, max_stations=120, seed=106, description="京都発・5h"),
        RouteQuery("free_07", "eval_free_core", "free", "ssin", max_time_min=480.0, max_stations=120, seed=107, description="新大阪発・標準8h"),
        RouteQuery("free_08", "eval_free_core", "free", "kyob", max_time_min=360.0, max_stations=120, seed=108, description="京橋発・6h"),
        RouteQuery("free_09", "eval_free_core", "free", "amaz", max_time_min=480.0, max_stations=120, seed=109, description="尼崎発・標準8h"),
        RouteQuery("free_10", "eval_free_core", "free", "nara", max_time_min=480.0, max_stations=120, seed=110, description="奈良発・標準8h"),
        RouteQuery("free_11", "eval_free_core", "free", "waka", max_time_min=480.0, max_stations=120, seed=111, description="和歌山発・標準8h"),
        RouteQuery("free_12", "eval_free_core", "free", "kkok", max_time_min=480.0, max_stations=120, seed=112, description="加古川発・標準8h"),
        RouteQuery("free_13", "eval_free_core", "free", "kusa", max_time_min=360.0, max_stations=120, seed=113, description="草津発・6h"),
        RouteQuery("free_14", "eval_free_core", "free", "ibrk", max_time_min=480.0, max_stations=120, seed=114, description="茨木発（中間駅）・8h"),
        RouteQuery("free_15", "eval_free_core", "free", "snmy", max_time_min=480.0, max_stations=120, seed=115, description="三ノ宮発（神戸線中間）・8h"),

        # ------------------------------------------------------------------ #
        # 2. eval_end_short (15 queries): 近〜中距離 O-D（王道の大回り）
        # ------------------------------------------------------------------ #
        RouteQuery("short_01", "eval_end_short", "end", "osak", end="ssin", max_time_min=480.0, max_stations=120, seed=201, description="大阪→新大阪（隣駅・8h）"),
        RouteQuery("short_02", "eval_end_short", "end", "osak", end="tenn", max_time_min=480.0, max_stations=120, seed=202, description="大阪→天王寺（定番・8h）"),
        RouteQuery("short_03", "eval_end_short", "end", "osak", end="fuku", max_time_min=360.0, max_stations=120, seed=203, description="大阪→福島（1駅隣・6h）"),
        RouteQuery("short_04", "eval_end_short", "end", "kyot", end="yams", max_time_min=480.0, max_stations=120, seed=204, description="京都→山科（1駅隣・8h）"),
        RouteQuery("short_05", "eval_end_short", "end", "kyot", end="ootu", max_time_min=360.0, max_stations=120, seed=205, description="京都→大津（6h）"),
        RouteQuery("short_06", "eval_end_short", "end", "tenn", end="tsur", max_time_min=480.0, max_stations=120, seed=206, description="天王寺→鶴橋（環状線内・8h）"),
        RouteQuery("short_07", "eval_end_short", "end", "snmy", end="aksh", max_time_min=480.0, max_stations=120, seed=207, description="三ノ宮→明石（神戸方面・8h）"),
        RouteQuery("short_08", "eval_end_short", "end", "amaz", end="osak", max_time_min=360.0, max_stations=120, seed=208, description="尼崎→大阪（6h）"),
        RouteQuery("short_09", "eval_end_short", "end", "nara", end="kizu", max_time_min=480.0, max_stations=120, seed=209, description="奈良→木津（8h）"),
        RouteQuery("short_10", "eval_end_short", "end", "ibrk", end="takt", max_time_min=360.0, max_stations=120, seed=210, description="茨木→高槻（中間駅間・6h）"),
        RouteQuery("short_11", "eval_end_short", "end", "ssin", end="kyob", max_time_min=300.0, max_stations=120, seed=211, description="新大阪→京橋（5h）"),
        RouteQuery("short_12", "eval_end_short", "end", "kusa", end="ishi", max_time_min=480.0, max_stations=120, seed=212, description="草津→石山（琵琶湖側・8h）"),
        RouteQuery("short_13", "eval_end_short", "end", "sakm", end="otori", max_time_min=360.0, max_stations=120, seed=213, description="堺市→鳳（阪和線内・6h）"),
        RouteQuery("short_14", "eval_end_short", "end", "kkok", end="naks", max_time_min=480.0, max_stations=120, seed=214, description="加古川→西明石（8h）"),
        RouteQuery("short_15", "eval_end_short", "end", "kyob", end="hant", max_time_min=240.0, max_stations=100, seed=215, description="京橋→放出（4h）"),

        # ------------------------------------------------------------------ #
        # 3. eval_end_wide (15 queries): 広域・異エリア・タイト時間 O-D
        # ------------------------------------------------------------------ #
        RouteQuery("wide_01", "eval_end_wide", "end", "osak", end="kyot", max_time_min=480.0, max_stations=120, seed=301, description="大阪→京都（8h）"),
        RouteQuery("wide_02", "eval_end_wide", "end", "osak", end="kyot", max_time_min=240.0, max_stations=100, seed=302, description="大阪→京都（4hタイト）"),
        RouteQuery("wide_03", "eval_end_wide", "end", "osak", end="nara", max_time_min=480.0, max_stations=120, seed=303, description="大阪→奈良（8h）"),
        RouteQuery("wide_04", "eval_end_wide", "end", "osak", end="waka", max_time_min=600.0, max_stations=160, seed=304, description="大阪→和歌山（10h）"),
        RouteQuery("wide_05", "eval_end_wide", "end", "kyot", end="nara", max_time_min=480.0, max_stations=120, seed=305, description="京都→奈良（8h）"),
        RouteQuery("wide_06", "eval_end_wide", "end", "snmy", end="kyot", max_time_min=480.0, max_stations=120, seed=306, description="三ノ宮→京都（8h）"),
        RouteQuery("wide_07", "eval_end_wide", "end", "tenn", end="kyot", max_time_min=360.0, max_stations=120, seed=307, description="天王寺→京都（6h）"),
        RouteQuery("wide_08", "eval_end_wide", "end", "hime", end="osak", max_time_min=480.0, max_stations=120, seed=308, description="姫路→大阪（加古川線活用・8h）"),
        RouteQuery("wide_09", "eval_end_wide", "end", "osak", end="kkok", max_time_min=480.0, max_stations=120, seed=309, description="大阪→加古川（8h）"),
        RouteQuery("wide_10", "eval_end_wide", "end", "ootu", end="nara", max_time_min=480.0, max_stations=120, seed=310, description="大津→奈良（8h）"),
        RouteQuery("wide_11", "eval_end_wide", "end", "ibrk", end="nara", max_time_min=300.0, max_stations=110, seed=311, description="茨木→奈良（5h）"),
        RouteQuery("wide_12", "eval_end_wide", "end", "aksh", end="nara", max_time_min=540.0, max_stations=140, seed=312, description="明石→奈良（9h）"),
        RouteQuery("wide_13", "eval_end_wide", "end", "kusa", end="waka", max_time_min=600.0, max_stations=160, seed=313, description="草津→和歌山（10h）"),
        RouteQuery("wide_14", "eval_end_wide", "end", "amaz", end="kyot", max_time_min=180.0, max_stations=80, seed=314, description="尼崎→京都（3hタイト）"),
        RouteQuery("wide_15", "eval_end_wide", "end", "takt", end="snmy", max_time_min=360.0, max_stations=120, seed=315, description="高槻→三ノ宮（6h）"),

        # ------------------------------------------------------------------ #
        # 4. eval_by_fare (10 queries): 運賃指定モード
        # ------------------------------------------------------------------ #
        RouteQuery("fare_01", "eval_by_fare", "by_fare", "osak", max_fare=150, max_time_min=480.0, max_stations=120, seed=401, description="大阪発・150円以内"),
        RouteQuery("fare_02", "eval_by_fare", "by_fare", "osak", max_fare=190, max_time_min=480.0, max_stations=120, seed=402, description="大阪発・190円以内"),
        RouteQuery("fare_03", "eval_by_fare", "by_fare", "osak", max_fare=240, max_time_min=360.0, max_stations=120, seed=403, description="大阪発・240円以内・6h"),
        RouteQuery("fare_04", "eval_by_fare", "by_fare", "kyot", max_fare=190, max_time_min=480.0, max_stations=120, seed=404, description="京都発・190円以内"),
        RouteQuery("fare_05", "eval_by_fare", "by_fare", "tenn", max_fare=190, max_time_min=480.0, max_stations=120, seed=405, description="天王寺発・190円以内"),
        RouteQuery("fare_06", "eval_by_fare", "by_fare", "snmy", max_fare=240, max_time_min=480.0, max_stations=120, seed=406, description="三ノ宮発・240円以内"),
        RouteQuery("fare_07", "eval_by_fare", "by_fare", "ibrk", max_fare=240, max_time_min=480.0, max_stations=120, seed=407, description="茨木発・240円以内"),
        RouteQuery("fare_08", "eval_by_fare", "by_fare", "nara", max_fare=330, max_time_min=480.0, max_stations=120, seed=408, description="奈良発・330円以内"),
        RouteQuery("fare_09", "eval_by_fare", "by_fare", "kusa", max_fare=330, max_time_min=480.0, max_stations=120, seed=409, description="草津発・330円以内"),
        RouteQuery("fare_10", "eval_by_fare", "by_fare", "kkok", max_fare=420, max_time_min=480.0, max_stations=120, seed=410, description="加古川発・420円以内"),

        # ------------------------------------------------------------------ #
        # 5. eval_branch_edge (10 queries): 枝駅・行き止まり・境界ケース
        # ------------------------------------------------------------------ #
        RouteQuery("edge_01", "eval_branch_edge", "free", "aboshi", max_time_min=480.0, max_stations=120, seed=501, description="網干発（姫路以西枝駅）・自由"),
        RouteQuery("edge_02", "eval_branch_edge", "free", "bshako", max_time_min=480.0, max_stations=120, seed=502, description="播州赤穂発（赤穂線末端）・自由"),
        RouteQuery("edge_03", "eval_branch_edge", "free", "fukusaki", max_time_min=480.0, max_stations=120, seed=503, description="福崎発（播但線枝駅）・自由"),
        RouteQuery("edge_04", "eval_branch_edge", "free", "kameo", max_time_min=480.0, max_stations=120, seed=504, description="亀岡発（嵯峨野線枝駅）・自由"),
        RouteQuery("edge_05", "eval_branch_edge", "free", "sonob", max_time_min=480.0, max_stations=120, seed=505, description="園部発（嵯峨野線末端）・自由"),
        RouteQuery("edge_06", "eval_branch_edge", "free", "rinkuu", max_time_min=480.0, max_stations=120, seed=506, description="りんくうタウン発（関空線枝駅）・自由"),
        RouteQuery("edge_07", "eval_branch_edge", "free", "wakashi", max_time_min=480.0, max_stations=120, seed=507, description="和歌山市発（紀勢支線末端）・自由"),
        RouteQuery("edge_08", "eval_branch_edge", "end", "aioi", end="kkok", max_time_min=480.0, max_stations=120, seed=508, description="相生→加古川（枝駅発O-D）"),
        RouteQuery("edge_09", "eval_branch_edge", "end", "teramae", end="aksh", max_time_min=480.0, max_stations=120, seed=509, description="寺前→明石（播但線末端発O-D）"),
        RouteQuery("edge_10", "eval_branch_edge", "free", "osak", max_time_min=90.0, max_stations=25, seed=510, description="大阪発・超短時間90分/25駅境界"),
    ]
    return queries
