# gururi Route Architecture Lab — AI 実験ガイド

この資料は、複数の AI エージェント（Antigravity / Codex / Claude Code 等）が `gururi` の大回り経路探索アーキテクチャを自律的に改良・比較するための**実務ハンドブック**です。

- 設計・公平ルールの正本：[DESIGN.md](./DESIGN.md)
- 全実験のスコア履歴・仮説・学び：[experiments/EXPERIMENT_LOG.md](./experiments/EXPERIMENT_LOG.md)
- グラフ付き比較レポート（ブラウザで開く）：[experiments/report.html](./experiments/report.html)

---

## 1. 求めること（この実験場のゴール）

単なる「最長距離スコア稼ぎ」ではなく、**人間が実際に乗りたくなる大回りルートを、どの駅からでも速く・合法に・バリエーション豊かに返せる汎用探索アーキテクチャ**を作ることが目的です。

1. **JR 大回りルールの 100% 遵守**：同一駅再訪なし（発駅＝着駅も含む）・実エッジのみ・時間/駅数/運賃上限の厳守。
2. **「選ぶ楽しさ」のある 5 本セット**：1 本目（王道の長距離・多路線）だけでなく、2〜5 本目に別エリア・別回り方・別スケールの候補が並ぶこと（1 駅違いのコピペ量産をしない）。
3. **どのモード・どの駅でも取りこぼさない**：主要駅だけでなく、中間駅・行き止まり枝駅・運賃指定（150円〜）・短時間制約でも安定して有効ルートを返すこと。
4. **手書きハードコードからの脱却**：`GOLDEN_LOOP` / `KOBE_LOOP` / `WAYPOINT_ROUTES` のような駅名・ループの固定定義を使わず、グラフ構造だけで自動発見できること（路線追加・変更に自動追従）。
5. **Web API として快適な速度**：起動時前処理（`prepare()`）を活用し、1 リクエスト `p95 <= 50〜100ms` で返すこと。

---

## 2. 現行 `baseline_v0` の問題点と改善されるべきこと

Benchmark v1（65 クエリ）で現行 `backend/app/omawari.py` を計測した結果、改善すべき課題が明確に数値化されています（Overall `60.39` / **Gate FAIL**）。

| 優先度 | 領域 | 現状（`baseline_v0`） | 改善されるべきこと |
|---|---|---|---|
| **P0** | **ルール遵守（バグ）** | **制約違反 5 件（Gate FAIL）**。`short_01`（大阪→新大阪）で 4 件が `ssin` を 2 回、`short_08`（尼崎→大阪）で 1 件が `amaz` を 2 回踏む | 探索全体で「通過済み駅の再訪」を構造的に不可能にする（本番 `/timetable` で HTTP 400 になる実害も同時に消える） |
| **P1** | **枝駅カバレッジ** | `eval_branch_edge` が **7/10 件で 0 ルート**（Coverage 23.0 / Quality 14.2）。網干・播州赤穂・福崎・亀岡・園部・りんくうタウン・和歌山市発の自由探索が全滅 | 「出発駅に戻るループ」前提をやめ、枝駅（サイクル外）からサイクル連結成分へ出て大きく回り、運賃表範囲内の別駅で着地できる統一探索にする |
| **P1** | **運賃指定（`by_fare`）** | Quality `57.2` / Diversity `27.4` / 平均距離 `94.7km`。大阪発 150 円以内が 39.5km 止まり（旧ランダムウォーク・`max_stations=60` 固定） | 指定運賃以内の着駅候補集合（`eligible_ends`）を汎用探索エンジンに直接統合し、150 円でも 200km 超の多様な大回りを安定生成する |
| **P2** | **集合の多様性** | 全体 Diversity **`38.25`**（`eval_end_short` 38.8 / `eval_by_fare` 27.4）。似た経路の微修正で 5 枠が埋まりがち | MMR・エッジ罰則付き反復探索・別サイクル展開などで、品質を保ったまま Top-5 どうしのエッジ重複を下げる |
| **P2** | **応答速度** | `p50=439.9ms` / **`p95=588.7ms`**（Speed 50.72）。377 駅のまま 600 回ランダムウォークしているため重い | グラフ実態（**377 駅中 346 駅が次数 2 の一本道、分岐駅は 23 駅のみ**）を活かし、`prepare()` で分岐駅縮約グラフを構築して `p95 <= 50ms` を狙う |
| **P3** | **汎用性・保守性** | `GOLDEN_LOOP` / `KOBE_LOOP` / `WAYPOINT_ROUTES` の手書き依存 | 駅ID・路線IDハードコードをゼロにし、AST 検査＋同型リラベルグラフ検査をパスする |

---

## 3. ルールと変更範囲（厳守）

### 変更してよいファイル
- `lab/solvers/<solver_name>.py`（新規作成：`RouteSolver` を実装、`is_baseline = False`）
- `lab/solvers/__init__.py`（`SOLVER_FACTORIES` に登録）
- `lab/experiments/EXPERIMENT_LOG.md`（結果・仮説・学びの追記）
- `lab/experiments/results.jsonl` / `lab/experiments/report.html`（`lab.run` / `lab.report` による自動更新）

### 変更禁止ファイル（固定基盤・本番本体）
- `lab/queries.py`、`lab/validator.py`、`lab/metrics.py`、`lab/benchmark.py`、`lab/report.py`、`lab/solvers/base.py`、`lab/solvers/baseline_v0.py`、`lab/tests/`
- `backend/`・`frontend/`・`backend/data/`（勝った手法を本番反映する別フェーズまで触らない）

### 自動ゲート（1 つでも落ちたら失格）
1. **制約違反 0 件**：実エッジ・再訪禁止・発駅≠着駅・最低 3 駅・`max_stations` / `max_time_min` / `max_fare` / `num_results` 遵守・申告値と実計算値の一致・運賃表範囲内。
2. **`seed` 再現性**：代表 10 クエリで同一 `seed` の 2 回実行結果が完全一致。
3. **ハードコード禁止（AST 検査）**：ソルバー実装コード内に `graph.json` の実駅ID・実駅名リテラルを埋め込まない。
4. **同型リラベル不変性**：全駅ID・路線IDをランダム別名に置換したグラフで再 `prepare()` → 実行しても制約違反せず、品質が大きく落ちないこと。
5. **計算予算**：`prepare() <= 5,000ms`、単一クエリ `<= 5,000ms`、外部ネットワーク・新規外部パッケージ禁止。

---

## 4. 実験の実行手順（Windows PowerShell 5.1）

リポジトリルート（`C:\Users\hirom\dev\projects\gururi`）から実行します。

### ステップ 1：現状と過去の学びを確認する
- `lab/experiments/EXPERIMENT_LOG.md` を読み、最新スコアと前バージョンのボトルネックを確認する。

### ステップ 2：新しい探索器を実装して登録する
- `lab/solvers/<name>.py` に `RouteSolver` 準拠クラスを作る（`name`, `version`, `is_baseline = False`, `description`, `prepare()`, `solve()`）。
- `lab/solvers/__init__.py` の `SOLVER_FACTORIES` に登録する。

### ステップ 3：テストとベンチマーク計測を実行する
```powershell
# 1. 固定基盤テスト（壊していない確認）
.\backend\venv\Scripts\python.exe -m pytest lab/tests -v

# 2. 試行中のドライラン（ログに書かずにスコア・ゲート違反を確認）
.\backend\venv\Scripts\python.exe -X utf8 -m lab.run --solver <solver_name> --no-log

# 3. 本番計測（results.jsonl 追記 + report.html 自動更新）
.\backend\venv\Scripts\python.exe -X utf8 -m lab.run --solver <solver_name> --agent "<担当AI（モデル名）>" --effort "<推論設定>" --note "<1行の仮説メモ>"
```

### ステップ 4：実験記録と HTML レポートを最新化する（毎回必須）
1. `lab/experiments/EXPERIMENT_LOG.md` のスコア一覧表と「仮説・結果・学び」に今回の結果を追記する。
2. HTML レポートを再生成してタイムラインを反映する。

```powershell
.\backend\venv\Scripts\python.exe -X utf8 -m lab.report
```

---

## 5. 本番 `backend/app/omawari.py` への昇格（卒業）基準

実験場から本番コードへ移植してよいと判断する目安：

- [ ] **全ゲート PASS**（制約違反 0・再現性 OK・ハードコード 0・リラベル不変性 OK）
- [ ] **Overall >= 85.0**（目安：Coverage >= 98 / Quality >= 80 / Diversity >= 65 / Speed >= 90）
- [ ] **0 件クエリ = 0 / 65**（枝駅発・短時間境界を含む）
- [ ] **レイテンシ `p95 <= 100ms`**、`prepare() <= 1,000ms`
- [ ] **人間の目視確認**：`report.html` の代表ルートや主要 O-D の出力を見て「実際に乗りたい大回りルートになっている」「不自然な細かい乗り換えやゴミルートが混ざっていない」こと
- [ ] **本番回帰テスト通過**：`backend/tests` 全件通過＋フロントエンド表示（地図・乗換案内）確認

---

## 6. 他の AI に実験を依頼するときのプロンプト雛形

新しいセッションの AI（Codex / Antigravity / Claude Code）には、次の文面をそのまま渡せます。

```text
C:\Users\hirom\dev\projects\gururi の経路探索アーキテクチャ実験場（lab/）で次のバージョン（v<N>）の実験を1回進めてください。

最初に以下を読んでルールと現状を把握してください：
- lab/README.md
- lab/DESIGN.md
- lab/experiments/EXPERIMENT_LOG.md

条件：
- 変更禁止ファイル（固定ベンチマーク基盤と backend/frontend 本体）は触らない
- 新ソルバーを lab/solvers/ に追加し、lab/solvers/__init__.py に登録する
- 駅ID・駅名・路線IDのハードコード禁止（AST検査＋リラベル検査をパスすること）
- 仮説を立てて実装し、`lab.run` で本番計測、`EXPERIMENT_LOG.md` 追記、`lab.report` 再生成まで完了させる
- 終わったら、仮説・スコア変化（全5軸とスプリット別）・ゲート結果・次の改善案を報告する
```
