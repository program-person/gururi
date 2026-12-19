# gururi Route Architecture Lab 実験記録（正本）

このドキュメントは `gururi/lab/` の全実験ログと設計知見の正本です。複数の AI エージェント（Antigravity / Claude Code / Codex 等）が同じ固定ベンチマーク・公平ルールの下で汎用的な大回り経路探索アーキテクチャを比較・改良できるよう、環境・ルール・結果・学びを記録します。

> 見た目の版：[report.html](./report.html)（`lab/report.py` でこの Markdown と `results.jsonl` から自動生成）  
> 機械可読ログ：[results.jsonl](./results.jsonl)  
> 設計・公平ルールの正本：[../DESIGN.md](../DESIGN.md)

---

## 1. 実験環境と共通ルール

- **対象グラフ**：`backend/data/graph.json`（JR西日本 大阪近郊区間：377駅・390エッジ・20路線、うち次数2の中間駅346駅・次数3以上の分岐駅23駅・末端駅8駅）
- **実行環境**：Python 3.14.3（`backend/venv`）、Windows 11、CPU のみ
- **変更禁止ファイル（固定基盤）**：
  - `lab/queries.py`、`lab/validator.py`、`lab/metrics.py`、`lab/benchmark.py`、`lab/report.py`、`lab/solvers/base.py`、`lab/solvers/baseline_v0.py`
  - `backend/`・`frontend/`・`backend/data/` の本体ファイル
- **公平ルール（v1 以降の AI 実験）**：
  - 駅ID・駅名・路線ID・定型ループ（`GOLDEN_LOOP` / `WAYPOINT_ROUTES` 相当）のハードコード禁止（AST 静的検査＋同型リラベルグラフ検査で自動検証）
  - 必須ゲート（再訪禁止・実エッジ・上限遵守・申告値整合・`seed`再現性・前処理/単一クエリ各 `<= 5,000ms`）を全件通過すること
- **固定テスト（Benchmark v1：5 スプリット・計 65 クエリ）**：
  - `eval_free_core`（15件）：ループ網内の主要ハブ・中間駅発の自由探索
  - `eval_end_short`（15件）：近〜中距離 O-D（安価な運賃での王道大回り）
  - `eval_end_wide`（15件）：広域・異エリア O-D および時間制約タイト条件
  - `eval_by_fare`（10件）：運賃上限指定（150円〜420円）
  - `eval_branch_edge`（10件）：行き止まり枝駅発（姫路以西・播但線・嵯峨野線・関空線・紀勢支線）および 90分/25駅 の短時間境界

---

## 2. スコア一覧（Benchmark v1・正式比較）

| Ver | 探索器名 | ゲート | 担当 AI | 推論 effort | 前処理 | **Overall** | Coverage | Quality | Diversity | Speed | p95 (ms) | 0件数 |
| --- | --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **v0** | **`baseline_v0`** (参考) | **FAIL (違反5)** | Antigravity (Gemini) | `high` | 0.0ms | **60.39** | 85.08 | 62.72 | 38.25 | 50.72 | 588.7 | 7/65 |

### 各実験の仮説・結果・学び（Benchmark v1）

#### v0：`baseline_v0`（現行本番 `backend/app/omawari.py`・参考基準）
- **構成**：ウェイポイント（手書き2ペア）＋ゴールデンループ（手書き `GOLDEN_LOOP` / `KOBE_LOOP`）＋377駅上でのマルチアトラクター FSA ランダムウォーク（600試行）。`by_fare` のみ旧ランダムウォーク（`max_stations=60` 固定）。駅名・定型ループのハードコードありのため参考扱い。
- **結果**：Overall **60.39**（Coverage 85.08 / Quality 62.72 / Diversity 38.25 / Speed 50.72）、レイテンシ `p50=439.9ms` / `p95=588.7ms` / `mean=416.3ms`、0件クエリ **7/65**、**ゲート FAIL（制約違反 5 件）**。
  - `eval_free_core`：Cov 96.0 / Qual 81.3 / Div 47.2 / 平均 212.3km・6.1路線 / 0件 0/15
  - `eval_end_short`：Cov 90.7 / Qual 71.4 / Div 38.8 / 平均 172.2km・5.3路線 / 0件 0/15
  - `eval_end_wide`：Cov 100.0 / Qual 71.5 / Div 56.8 / 平均 235.6km・6.7路線 / 0件 0/15
  - `eval_by_fare`：Cov 100.0 / Qual 57.2 / Div 27.4 / 平均 **94.7km**・4.7路線 / 0件 0/10
  - `eval_branch_edge`：Cov **23.0** / Qual **14.2** / Div **7.0** / 0件 **7/10**
- **学び（ベンチマークで炙り出された 4 大課題）**：
  - **実在する再訪バグを検出（違反 5 件）**：`short_01`（大阪→新大阪）で 4 ルートが終着駅 `ssin` を 2 回踏み、`short_08`（尼崎→大阪）で 1 ルートが出発駅 `amaz` を 2 回踏んでいた。`_random_walk_fsa` の `close_home()` や `RETURN` 遷移が `end` の再訪を許す作りになっているため、途中で `end` を通過した後に再帰着して JR 大回りルール違反を起こしている。
  - **枝駅発の自由探索が壊滅（7/10 件が 0 ルート）**：出発駅に戻るループを前提としているため、網干・播州赤穂・福崎・亀岡・園部・りんくうタウン・和歌山市発の自由探索がすべて 0 件になる。枝を出て本線網で大回りして別駅で着地すれば合法ルートが多数存在する。
  - **`by_fare` の品質・多様性が低い（Qual 57.2 / Div 27.4）**：`max_stations=60` 固定の旧ランダムウォークのため、大阪発 150 円以内で Top-1 が 39.5km に留まった（実際は大阪→福島で 237km 以上乗れる）。
  - **応答速度と多様性の伸びしろが大きい**：377 駅のまま 600 試行するため `p95=588.7ms` かかっており、Top-5 の多様性も `38.25` と低い。次数 2 駅（346駅）を縮約した **23 分岐駅グラフ** 上で汎用探索＋多様性選択（MMR / エッジ罰則付き再探索等）を組めば、ハードコード無しで全 5 軸を大幅に更新できる見込みが高い。

---

## 3. 他の AI が実験を追加・実行する手順

### 変更してよいファイル / 禁止ファイル
- **変更禁止**：`lab/queries.py`、`lab/validator.py`、`lab/metrics.py`、`lab/benchmark.py`、`lab/report.py`、`lab/solvers/base.py`、`lab/solvers/baseline_v0.py`、`backend/` 本体
- **変更対象**：
  - `lab/solvers/<new_solver>.py` を新規作成（`RouteSolver` プロトコルを実装、`is_baseline = False`、駅ID・路線IDハードコード禁止）
  - `lab/solvers/__init__.py` の `SOLVER_FACTORIES` に登録

### 実行コマンドと実験後の必須ルール（Windows PowerShell 5.1）

本番計測を終えたら、**毎回必ず**：
1. 本書（`lab/experiments/EXPERIMENT_LOG.md`）のスコア表と「仮説・結果・学び」に今回の知見を追記する。
2. `python -X utf8 -m lab.report` を実行し、`lab/experiments/report.html` を最新化する（`lab.run` 完了時にも自動更新されるが、Markdown 追記後にもう一度実行してタイムラインを反映する）。

```powershell
Set-Location "C:\Users\hirom\dev\projects\gururi"
.\backend\venv\Scripts\python.exe -m pytest lab/tests -v
.\backend\venv\Scripts\python.exe -X utf8 -m lab.run --solver <solver_name> --agent "<担当AI（正式モデル名）>" --effort "<推論設定>" --note "<仮説メモ>"
.\backend\venv\Scripts\python.exe -X utf8 -m lab.report
```

---

## 4. 実験アイデア候補（v1 以降）

1. **v1：分岐駅グラフ縮約（23ノード化）＋統一探索エンジン**：`prepare()` で次数 2 の一本道をスーパーエッジに縮約し、自由探索・終着指定・運賃指定・枝駅発のすべてを 1 つの汎用エンジンで高速処理（目標：`p95 <= 50ms`、0件クエリ 0/65、違反 0 件）。
2. **v2：多様性最適化（MMR / エッジ罰則付き反復探索 / サイクル基底展開）**：Top-1 品質を維持しつつ、2〜5 本目に別エリア・別回り方のルートを意図的に選出して Diversity を 38 → 70+ へ引き上げる。
3. **v3：運賃指定モード（`by_fare`）の逆算エンド候補最適化**：出発駅から `max_fare` 以内の全着駅集合から、縮約グラフ上の境界ノード（ハブ付近の安価着駅）を自動抽出して大ループに直結し、150 円でも 200km 超の多様な大回りを安定生成する。
4. **v4：枝駅発・短時間境界の最適終端選択**：枝駅（サイクル外成分）を出発したらサイクル連結成分（2-core）へ抜けてから最大大回りし、運賃・時間・距離のバランスが良い着駅を選ぶ汎用ロジック。
