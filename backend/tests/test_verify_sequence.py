"""scripts/verify_sequence.py のテスト。

このスクリプトは FastAPI アプリの外にあるので conftest.py の TestClient fixture は使わず、
tmp_path にダミーの駅データ.jp CSV を書き出して単体で検証する。
"""

from __future__ import annotations

import csv
import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = ROOT / "scripts" / "verify_sequence.py"


def _load_module():
    spec = importlib.util.spec_from_file_location("verify_sequence", SCRIPT_PATH)
    module = importlib.util.module_from_spec(spec)
    sys.modules["verify_sequence"] = module
    spec.loader.exec_module(module)
    return module


vs = _load_module()


# ---------------------------------------------------------------- ダミーデータ生成


JRW_COMPANY_CD = "4"


def _write_csv(path: Path, fieldnames: list[str], rows: list[dict], encoding: str = "utf-8") -> None:
    with path.open("w", encoding=encoding, newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def build_ekidata_dir(
    tmp_path: Path,
    lines: list[tuple[str, str]],
    stations: list[tuple[str, str, str, float, float]],
    joins: list[tuple[str, str, str]],
    *,
    encoding: str = "utf-8",
    extra_station_rows: list[dict] | None = None,
) -> Path:
    """駅データ.jp 形式の CSV 4 点をダミーで書き出す。

    lines:    [(line_cd, line_name)]
    stations: [(station_cd, station_name, line_cd, lat, lng)]
    joins:    [(line_cd, station_cd1, station_cd2)]
    """
    data_dir = tmp_path / "ekidata"
    data_dir.mkdir(exist_ok=True)

    _write_csv(data_dir / "company20260101.csv", ["company_cd", "company_name"],
               [{"company_cd": JRW_COMPANY_CD, "company_name": "JR西日本"},
                {"company_cd": "2", "company_name": "JR東日本"}], encoding)

    _write_csv(data_dir / "line20260101free.csv",
               ["line_cd", "company_cd", "line_name", "e_status"],
               [{"line_cd": cd, "company_cd": JRW_COMPANY_CD, "line_name": name, "e_status": "0"}
                for cd, name in lines], encoding)

    station_rows = [
        {"station_cd": cd, "station_g_cd": cd, "station_name": name, "line_cd": line_cd,
         "lat": f"{lat}", "lon": f"{lng}", "e_status": "0"}
        for cd, name, line_cd, lat, lng in stations
    ]
    station_rows.extend(extra_station_rows or [])
    _write_csv(data_dir / "station20260101free.csv",
               ["station_cd", "station_g_cd", "station_name", "line_cd", "lat", "lon", "e_status"],
               station_rows, encoding)

    _write_csv(data_dir / "join20260101.csv", ["line_cd", "station_cd1", "station_cd2"],
               [{"line_cd": lc, "station_cd1": a, "station_cd2": b} for lc, a, b in joins],
               encoding)
    return data_dir


def make_graph(stations: list[tuple[str, str, float, float]],
               edges: list[tuple[str, str, str]]) -> dict:
    return {
        "stations": [{"id": sid, "name": name, "lat": lat, "lng": lng}
                     for sid, name, lat, lng in stations],
        "lines": [{"id": line_id, "name": f"路線{line_id}"}
                  for line_id in sorted({e[2] for e in edges})],
        "edges": [{"fromStationId": a, "toStationId": b, "lineId": line_id,
                   "distance": 1.0, "travelTime": 2}
                  for a, b, line_id in edges],
    }


def run_verify(graph: dict, data_dir: Path, max_dist: float = 2.0):
    eki = vs.EkidataSet(data_dir)
    cd_by_gid, gid_by_cd, unknown, ambiguous = vs.match_stations(graph, eki, max_dist)
    findings, matched_lines, ok_edges = vs.verify(graph, eki, cd_by_gid, gid_by_cd, max_hops=6)
    return {
        "eki": eki,
        "cd_by_gid": cd_by_gid,
        "unknown": unknown,
        "ambiguous": ambiguous,
        "findings": findings,
        "ok_edges": ok_edges,
    }


def kinds(findings: list[dict]) -> list[str]:
    return [f["種別"] for f in findings]


# ---------------------------------------------------------------- 正規化


@pytest.mark.parametrize(("raw", "expected"), [
    ("忍ヶ丘", "忍ケ丘"),          # 小書きヶ → ケ
    ("忍ケ丘", "忍ケ丘"),
    ("島ヶ原", "島ケ原"),
    ("ＪＲ総持寺", "JR総持寺"),      # NFKC: 全角英字 → 半角
    ("ＪＲ難波", "JR難波"),
    ("ｱｲﾉ", "アイノ"),            # NFKC: 半角カナ → 全角カナ
    ("三の宮", "三ノ宮"),           # の/ノ/之 の統一
    ("三之宮", "三ノ宮"),
    ("田井ノ瀬", "田井ノ瀬"),
    ("大阪 ", "大阪"),             # 前後の空白
    ("新　大阪", "新大阪"),          # 全角空白
    ("大阪（仮）", "大阪仮"),         # 括弧の除去
    ("ユニバーサルシティ", "ユニバーサルシティ"),  # 長音は残す
])
def test_normalize_name(raw: str, expected: str) -> None:
    assert vs.normalize_name(raw) == expected


def test_normalize_name_unifies_variants() -> None:
    """表記が違っても正規化後は一致すること。"""
    assert vs.normalize_name("忍ヶ丘") == vs.normalize_name("忍ケ丘")
    assert vs.normalize_name("ＪＲ三山木") == vs.normalize_name("JR三山木")


def test_haversine_km() -> None:
    # 大阪駅〜新大阪駅は約 3.6km
    assert vs.haversine_km(34.702398, 135.495188, 34.734136, 135.501852) == pytest.approx(3.6, abs=0.3)
    assert vs.haversine_km(35.0, 135.0, 35.0, 135.0) == 0.0


# ---------------------------------------------------------------- 同名別駅


def test_same_name_stations_disambiguated_by_coordinates(tmp_path: Path) -> None:
    """同名別駅（阪和線の下松 / 山陽本線の下松）が緯度経度で正しく分かれること。"""
    data_dir = build_ekidata_dir(
        tmp_path,
        lines=[("100", "阪和線"), ("200", "JR山陽本線")],
        stations=[
            ("10001", "東岸和田", "100", 34.4676, 135.3860),
            ("10002", "下松", "100", 34.4577, 135.3931),      # 大阪府岸和田市
            ("10003", "久米田", "100", 34.4498, 135.4025),
            ("20001", "下松", "200", 34.0154, 131.8703),      # 山口県下松市
            ("20002", "櫛ケ浜", "200", 34.0289, 131.8250),
        ],
        joins=[("100", "10001", "10002"), ("100", "10002", "10003"),
               ("200", "20001", "20002")],
    )
    graph = make_graph(
        stations=[("higa", "東岸和田", 34.4676, 135.3860),
                  ("kdmt", "下松", 34.4577, 135.3931),
                  ("kume", "久米田", 34.4498, 135.4025)],
        edges=[("higa", "kdmt", "R"), ("kdmt", "kume", "R")],
    )
    result = run_verify(graph, data_dir)

    # 岸和田の下松だけに対応づき、山口県側の 20001 は拾わない
    assert result["cd_by_gid"]["kdmt"] == {"10002"}
    assert result["ambiguous"] == []
    assert result["findings"] == []
    assert result["ok_edges"] == 2


def test_same_name_far_station_is_not_matched(tmp_path: Path) -> None:
    """同名駅が閾値より遠くにしか無い場合は同定せず、理由を添えて未同定にする。"""
    data_dir = build_ekidata_dir(
        tmp_path,
        lines=[("200", "JR山陽本線")],
        stations=[("20001", "下松", "200", 34.0154, 131.8703),
                  ("20002", "櫛ケ浜", "200", 34.0289, 131.8250)],
        joins=[("200", "20001", "20002")],
    )
    graph = make_graph(
        stations=[("kdmt", "下松", 34.4577, 135.3931)],  # 岸和田の下松
        edges=[],
    )
    result = run_verify(graph, data_dir)
    assert result["cd_by_gid"] == {}
    assert len(result["unknown"]) == 1
    assert "離れている" in result["unknown"][0]["note"]


# ---------------------------------------------------------------- 駅欠落


def test_detects_missing_station(tmp_path: Path) -> None:
    """駅データ.jp では A-B-C なのに graph が A-C を直結している＝駅の欠落。"""
    data_dir = build_ekidata_dir(
        tmp_path,
        lines=[("300", "嵯峨野線")],
        stations=[("30001", "二条", "300", 35.0106, 135.7395),
                  ("30002", "円町", "300", 35.0180, 135.7332),
                  ("30003", "花園", "300", 35.0180, 135.7207)],
        joins=[("300", "30001", "30002"), ("300", "30002", "30003")],
    )
    graph = make_graph(
        stations=[("nijo", "二条", 35.0106, 135.7395),
                  ("hana", "花園", 35.0180, 135.7207)],
        edges=[("nijo", "hana", "E")],
    )
    result = run_verify(graph, data_dir)

    assert kinds(result["findings"]) == [vs.KIND_MISSING_STATION]
    finding = result["findings"][0]
    assert finding["駅A"] == "二条" and finding["駅B"] == "花園"
    assert "円町" in finding["詳細"]
    assert finding["ekidata路線"] == "嵯峨野線"
    assert result["ok_edges"] == 0


def test_detects_two_missing_stations(tmp_path: Path) -> None:
    """2 駅まとめて欠けている場合も 1 件の差分として間の駅名を全部出す。"""
    data_dir = build_ekidata_dir(
        tmp_path,
        lines=[("400", "学研都市線")],
        stations=[("40001", "放出", "400", 34.7005, 135.5620),
                  ("40002", "徳庵", "400", 34.7057, 135.5769),
                  ("40003", "鴻池新田", "400", 34.7079, 135.5934),
                  ("40004", "住道", "400", 34.7069, 135.6202)],
        joins=[("400", "40001", "40002"), ("400", "40002", "40003"),
               ("400", "40003", "40004")],
    )
    graph = make_graph(
        stations=[("hana", "放出", 34.7005, 135.5620),
                  ("sumi", "住道", 34.7069, 135.6202)],
        edges=[("hana", "sumi", "H")],
    )
    result = run_verify(graph, data_dir)

    assert kinds(result["findings"]) == [vs.KIND_MISSING_STATION]
    detail = result["findings"][0]["詳細"]
    assert "徳庵" in detail and "鴻池新田" in detail
    assert "2 駅" in detail


# ---------------------------------------------------------------- 捏造駅


def test_detects_fabricated_station(tmp_path: Path) -> None:
    """駅データ.jp のどの駅とも同定できない駅（捏造駅）を検出する。

    捏造駅が実在駅の間に挟まっていると、隣接関係の側からも「余分な駅」として出る。
    """
    data_dir = build_ekidata_dir(
        tmp_path,
        lines=[("500", "学研都市線")],
        stations=[("50001", "大住", "500", 34.8194, 135.7519),
                  ("50002", "京田辺", "500", 34.8148, 135.7703)],
        joins=[("500", "50001", "50002")],
    )
    graph = make_graph(
        stations=[("osum", "大住", 34.8194, 135.7519),
                  ("ymgw", "山田川", 34.8170, 135.7610),   # 実在しない駅
                  ("kyot", "京田辺", 34.8148, 135.7703)],
        edges=[("osum", "ymgw", "H"), ("ymgw", "kyot", "H")],
    )
    result = run_verify(graph, data_dir)
    findings = result["findings"]
    unknown_names = [u["name"] for u in result["unknown"]]

    assert unknown_names == ["山田川"]
    extra = [f for f in findings if f["種別"] == vs.KIND_EXTRA_STATION]
    assert len(extra) == 1
    assert extra[0]["駅A"] == "大住" and extra[0]["駅B"] == "京田辺"
    assert "山田川" in extra[0]["詳細"]


def test_detects_swapped_order(tmp_path: Path) -> None:
    """駅順の入れ替わり（大阪→東淀川→新大阪→吹田）を検出する。"""
    data_dir = build_ekidata_dir(
        tmp_path,
        lines=[("600", "JR京都線")],
        stations=[("60001", "大阪", "600", 34.702398, 135.495188),
                  ("60002", "新大阪", "600", 34.734136, 135.501852),
                  ("60003", "東淀川", "600", 34.7449, 135.5030),
                  ("60004", "吹田", "600", 34.7639, 135.5170)],
        joins=[("600", "60001", "60002"), ("600", "60002", "60003"),
               ("600", "60003", "60004")],
    )
    graph = make_graph(
        stations=[("osak", "大阪", 34.702398, 135.495188),
                  ("shin", "新大阪", 34.734136, 135.501852),
                  ("hhyd", "東淀川", 34.7449, 135.5030),
                  ("suit", "吹田", 34.7639, 135.5170)],
        edges=[("osak", "hhyd", "A"), ("hhyd", "shin", "A"), ("shin", "suit", "A")],
    )
    result = run_verify(graph, data_dir)
    assert vs.KIND_MISSING_STATION in kinds(result["findings"])
    assert vs.KIND_EXTRA_STATION in kinds(result["findings"])


# ---------------------------------------------------------------- 支線・分岐


def test_branch_line_is_not_a_false_positive(tmp_path: Path) -> None:
    """支線（羽衣支線のような分岐）で誤検出しないこと。"""
    data_dir = build_ekidata_dir(
        tmp_path,
        lines=[("700", "阪和線(天王寺～和歌山)"), ("701", "羽衣線")],
        stations=[("70001", "津久野", "700", 34.5490, 135.4553),
                  ("70002", "鳳", "700", 34.5326, 135.4470),
                  ("70003", "富木", "700", 34.5225, 135.4300),
                  ("70101", "鳳", "701", 34.5326, 135.4470),
                  ("70102", "東羽衣", "701", 34.5390, 135.4197)],
        joins=[("700", "70001", "70002"), ("700", "70002", "70003"),
               ("701", "70101", "70102")],
    )
    graph = make_graph(
        stations=[("tsuk", "津久野", 34.5490, 135.4553),
                  ("otor", "鳳", 34.5326, 135.4470),
                  ("tono", "富木", 34.5225, 135.4300),
                  ("hgsh", "東羽衣", 34.5390, 135.4197)],
        edges=[("tsuk", "otor", "R"), ("otor", "tono", "R"), ("otor", "hgsh", "HA")],
    )
    result = run_verify(graph, data_dir)
    assert result["findings"] == []
    assert result["ok_edges"] == 3
    # 鳳は路線ごとに別の station_cd を持つので、両方に対応づくのが正しい
    assert result["cd_by_gid"]["otor"] == {"70002", "70101"}


def test_no_findings_for_consistent_data(tmp_path: Path) -> None:
    data_dir = build_ekidata_dir(
        tmp_path,
        lines=[("800", "JR草津線")],
        stations=[("80001", "三雲", "800", 34.9673, 136.0397),
                  ("80002", "貴生川", "800", 34.9317, 136.1049),
                  ("80003", "甲南", "800", 34.9147, 136.1361)],
        joins=[("800", "80001", "80002"), ("800", "80002", "80003")],
    )
    graph = make_graph(
        stations=[("miku", "三雲", 34.9673, 136.0397),
                  ("kibu", "貴生川", 34.9317, 136.1049),
                  ("kona", "甲南", 34.9147, 136.1361)],
        edges=[("miku", "kibu", "C"), ("kibu", "kona", "C")],
    )
    result = run_verify(graph, data_dir)
    assert result["findings"] == []
    assert result["unknown"] == []
    assert result["ok_edges"] == 2


# ---------------------------------------------------------------- 版ズレ・入出力


def test_version_skew_is_reported_not_swallowed(tmp_path: Path) -> None:
    """接続駅データが駅データに無い station_cd を参照していたら記録する。"""
    data_dir = build_ekidata_dir(
        tmp_path,
        lines=[("900", "奈良線")],
        stations=[("90001", "宇治", "900", 34.8894, 135.7996),
                  ("90002", "JR小倉", "900", 34.8828, 135.7742)],
        joins=[("900", "90001", "90002"), ("900", "90002", "99999")],
    )
    eki = vs.EkidataSet(data_dir)
    assert len(eki.skew_unknown_cd) == 1
    assert eki.skew_unknown_cd[0] == ("900", "90002", "99999")
    assert len(eki.pairs) == 1


def test_isolated_station_is_reported(tmp_path: Path) -> None:
    """接続駅データに現れない駅（新設駅の疑い）も版ズレとして報告する。"""
    data_dir = build_ekidata_dir(
        tmp_path,
        lines=[("910", "嵯峨野線")],
        stations=[("91001", "二条", "910", 35.0106, 135.7395),
                  ("91002", "花園", "910", 35.0180, 135.7207),
                  ("91003", "新駅", "910", 35.0150, 135.7300)],
        joins=[("910", "91001", "91002")],
    )
    eki = vs.EkidataSet(data_dir)
    assert eki.skew_isolated == ["91003"]


def test_shinkansen_lines_are_excluded(tmp_path: Path) -> None:
    """無償版に駅が無い新幹線は路線ごと除外し、在来線側で同定する。"""
    data_dir = build_ekidata_dir(
        tmp_path,
        lines=[("920", "JR京都線"), ("921", "山陽新幹線")],
        stations=[("92001", "新大阪", "920", 34.734136, 135.501852),
                  ("92002", "大阪", "920", 34.702398, 135.495188)],
        joins=[("920", "92001", "92002"), ("921", "92101", "92102")],
    )
    eki = vs.EkidataSet(data_dir)
    assert eki.shinkansen_lines == {"921"}
    assert "921" not in eki.line_name
    # 新幹線の join は除外対象なので版ズレとしてカウントしない
    assert eki.skew_unknown_cd == []

    graph = make_graph(
        stations=[("shin", "新大阪", 34.734136, 135.501852),
                  ("osak", "大阪", 34.702398, 135.495188)],
        edges=[("shin", "osak", "A")],
    )
    cd_by_gid, _, unknown, _ = vs.match_stations(graph, eki, 2.0)
    assert cd_by_gid["shin"] == {"92001"}
    assert unknown == []


def test_csv_encoding_fallback_cp932(tmp_path: Path) -> None:
    """BOM の有無や cp932 で保存された版でも読めること。"""
    data_dir = build_ekidata_dir(
        tmp_path,
        lines=[("930", "JR草津線")],
        stations=[("93001", "甲賀", "930", 34.9004, 136.1858),
                  ("93002", "油日", "930", 34.8843, 136.2151)],
        joins=[("930", "93001", "93002")],
        encoding="cp932",
    )
    eki = vs.EkidataSet(data_dir)
    assert eki.line_name["930"] == "JR草津線"
    assert eki.stations["93001"]["name"] == "甲賀"


def test_pick_file_selects_latest_version(tmp_path: Path) -> None:
    data_dir = tmp_path / "d"
    data_dir.mkdir()
    for name in ("station20250101free.csv", "station20260731free.csv"):
        (data_dir / name).write_text("station_cd\n1\n", encoding="utf-8")
    assert vs.pick_file(data_dir, "station").name == "station20260731free.csv"

    with pytest.raises(ValueError):
        vs.pick_file(data_dir, "join")
