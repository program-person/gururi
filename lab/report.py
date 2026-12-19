"""Generate lab/experiments/report.html from results.jsonl and EXPERIMENT_LOG.md.

Called automatically at the end of lab.run (unless --no-log) and runnable standalone via:
    .\\backend\\venv\\Scripts\\python.exe -m lab.report
"""

from __future__ import annotations

import html
import json
import re
from pathlib import Path

from lab import PROJECT_ROOT
from lab.queries import SPLIT_LABELS, SPLIT_ORDER
from lab.solvers.base import BENCHMARK_VERSION

EXPERIMENTS_DIR = PROJECT_ROOT / "lab" / "experiments"
RESULTS_LOG_PATH = EXPERIMENTS_DIR / "results.jsonl"
EXPERIMENT_LOG_MD_PATH = EXPERIMENTS_DIR / "EXPERIMENT_LOG.md"
REPORT_HTML_PATH = EXPERIMENTS_DIR / "report.html"


def _load_results() -> list[dict]:
    records: list[dict] = []
    if not RESULTS_LOG_PATH.exists():
        return records
    for raw_line in RESULTS_LOG_PATH.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        rec = json.loads(line)
        if rec.get("benchmark_version") == BENCHMARK_VERSION:
            records.append(rec)
    return records


def _extract_timeline_entries() -> list[tuple[str, str]]:
    if not EXPERIMENT_LOG_MD_PATH.exists():
        return []
    text = EXPERIMENT_LOG_MD_PATH.read_text(encoding="utf-8")
    pattern = re.compile(r"^####\s+(.+?)\r?\n(.*?)(?=^####\s+|^##\s+|^---\s*$|\Z)", re.M | re.S)
    entries: list[tuple[str, str]] = []
    for match in pattern.finditer(text):
        title = match.group(1).strip()
        body = match.group(2).strip()
        if title:
            entries.append((title, body))
    return entries


def _render_inline_md(text: str) -> str:
    escaped = html.escape(text)
    escaped = re.sub(r"`([^`]+)`", r"<code>\1</code>", escaped)
    escaped = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", escaped)
    return escaped


def _render_timeline_html(entries: list[tuple[str, str]]) -> str:
    if not entries:
        return (
            '<div class="step"><div class="step-head">まだ実験記録がありません</div>'
            "<p><code>python -m lab.run --solver baseline_v0</code> を実行し、"
            "<code>EXPERIMENT_LOG.md</code> に知見を追記してください。</p></div>"
        )
    blocks: list[str] = []
    for title, body in entries:
        lines = [line.strip() for line in body.splitlines() if line.strip()]
        rendered_lines: list[str] = []
        for line in lines:
            if line.startswith("- "):
                rendered_lines.append(f"<li>{_render_inline_md(line[2:])}</li>")
            else:
                rendered_lines.append(f"<p>{_render_inline_md(line)}</p>")
        if any(item.startswith("<li>") for item in rendered_lines):
            list_items = [item for item in rendered_lines if item.startswith("<li>")]
            other_items = [item for item in rendered_lines if not item.startswith("<li>")]
            inner = "".join(other_items) + "<ul>" + "".join(list_items) + "</ul>"
        else:
            inner = "".join(rendered_lines)
        blocks.append(
            f'<div class="step"><div class="step-head">{_render_inline_md(title)}</div>{inner}</div>'
        )
    return "\n".join(blocks)


def _format_record_for_js(index: int, rec: dict) -> dict:
    s = rec.get("summary", {})
    splits = rec.get("splits", {})
    return {
        "idx": index,
        "ver": str(rec.get("version", f"r{index}")),
        "name": str(rec.get("solver_name", "unknown")),
        "isBaseline": bool(rec.get("is_baseline", False)),
        "gatePassed": bool(rec.get("gate_passed", False)),
        "violations": int(rec.get("gates", {}).get("constraint_violations", 0)),
        "agent": str(rec.get("agent", "unknown")),
        "effort": str(rec.get("effort", "-")),
        "prepareMs": float(rec.get("prepare_ms", 0.0)),
        "overall": float(s.get("overall_score", 0.0)),
        "coverage": float(s.get("coverage", 0.0)),
        "quality": float(s.get("quality", 0.0)),
        "diversity": float(s.get("diversity", 0.0)),
        "speed": float(s.get("speed", 0.0)),
        "p95Ms": float(s.get("p95_ms", 0.0)),
        "meanMs": float(s.get("mean_ms", 0.0)),
        "zeroCount": int(s.get("zero_result_queries", 0)),
        "splits": {
            sp: {
                "coverage": float(splits.get(sp, {}).get("coverage", 0.0)),
                "quality": float(splits.get(sp, {}).get("quality", 0.0)),
                "diversity": float(splits.get(sp, {}).get("diversity", 0.0)),
                "dist": float(splits.get(sp, {}).get("mean_distance_km", 0.0)),
                "lines": float(splits.get(sp, {}).get("mean_lines", 0.0)),
                "zero": int(splits.get(sp, {}).get("zero_result_queries", 0)),
            }
            for sp in SPLIT_ORDER
        },
    }


def _render_latest_samples(records: list[dict]) -> str:
    if not records:
        return "<p>未計測です。</p>"
    latest = records[-1]
    rows: list[str] = []
    for sample in latest.get("samples", []):
        top = sample.get("top_route")
        split_label = SPLIT_LABELS.get(sample["split"], sample["split"])
        if top is None:
            route_cell = '<span class="warn">0件（ルートなし）</span>'
        else:
            lines_str = ", ".join(top["lines"])
            route_cell = (
                f"{html.escape(top['start'])} → {html.escape(top['end'])} ｜ "
                f"<strong>{top['distance_km']}km</strong> / {top['time_min']}分 / "
                f"{top['stations']}駅 / {len(top['lines'])}路線 (<code>{html.escape(lines_str)}</code>) / "
                f"{top['legs']}レッグ / 運賃 {top['fare_ic']}円"
            )
        rows.append(
            f"<tr>"
            f"<td><code>{html.escape(sample['query_id'])}</code></td>"
            f"<td>{html.escape(split_label)}</td>"
            f"<td>{html.escape(sample['description'])}</td>"
            f'<td class="num">{sample["route_count"]}件</td>'
            f"<td>{route_cell}</td>"
            f"</tr>"
        )
    return (
        f'<p class="subtitle" style="margin-bottom:10px;">対象：<code>{html.escape(latest["solver_name"])}</code>（最新実行）</p>'
        '<div style="overflow-x:auto;"><table><thead><tr>'
        "<th>ID</th><th>スプリット</th><th>条件</th><th class=\"num\">件数</th><th>Top-1 ルート概要</th>"
        "</tr></thead><tbody>"
        + "".join(rows)
        + "</tbody></table></div>"
    )


def build_report() -> Path:
    """Rebuild lab/experiments/report.html from current logs and return the output path."""
    EXPERIMENTS_DIR.mkdir(parents=True, exist_ok=True)
    records = _load_results()
    timeline_entries = _extract_timeline_entries()
    js_records = [_format_record_for_js(i, rec) for i, rec in enumerate(records)]

    agents = sorted({d["agent"] for d in js_records}) if js_records else ["未計測"]
    ver_span = (
        f"{js_records[0]['ver']} – {js_records[-1]['ver']}"
        if len(js_records) >= 2
        else (js_records[0]["ver"] if js_records else f"Benchmark {BENCHMARK_VERSION} 準備完了")
    )

    valid_or_all = [r for r in js_records if r["gatePassed"]] or js_records

    def best_card(label: str, key: str, css_class: str, unit: str = "点", lower_better: bool = False) -> str:
        if not valid_or_all:
            return (
                f'<div class="card">'
                f'<div class="card-label">{html.escape(label)}</div>'
                f'<div class="card-value {css_class}">--</div>'
                f'<div class="card-note">Benchmark {BENCHMARK_VERSION} 未計測</div>'
                f"</div>"
            )
        best_row = (
            min(valid_or_all, key=lambda r: r[key])
            if lower_better
            else max(valid_or_all, key=lambda r: r[key])
        )
        ref_note = " (参考)" if best_row["isBaseline"] else ""
        gate_note = "" if best_row["gatePassed"] else " [GATE FAIL]"
        val_text = f"{best_row[key]:.1f}{unit}" if unit == "ms" else f"{best_row[key]:.2f}{unit}"
        return (
            f'<div class="card">'
            f'<div class="card-label">{html.escape(label)}</div>'
            f'<div class="card-value {css_class}">{val_text}</div>'
            f'<div class="card-note">{html.escape(best_row["ver"])} <code>{html.escape(best_row["name"])}</code>{ref_note}{gate_note}</div>'
            f"</div>"
        )

    cards_html = "\n".join(
        [
            best_card("総合スコア（Overall）", "overall", "c-overall"),
            best_card("カバレッジ（Coverage）", "coverage", "c-cov"),
            best_card("ルート品質（Quality）", "quality", "c-qual"),
            best_card("集合多様性（Diversity）", "diversity", "c-div"),
            best_card("応答速度（p95）", "p95Ms", "c-speed", unit="ms", lower_better=True),
        ]
    )

    timeline_html = _render_timeline_html(timeline_entries)
    samples_html = _render_latest_samples(records)
    data_json = json.dumps(js_records, ensure_ascii=False)
    split_order_json = json.dumps(list(SPLIT_ORDER), ensure_ascii=False)
    split_labels_json = json.dumps(SPLIT_LABELS, ensure_ascii=False)

    document = f"""<!DOCTYPE html>
<html lang="ja">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>gururi Route Lab 実験レポート ({html.escape(ver_span)})</title>
  <style>
    :root {{
      --bg: #0f172a;
      --panel: #1e293b;
      --panel-soft: #162033;
      --text: #e2e8f0;
      --muted: #94a3b8;
      --border: #334155;
      --overall: #38bdf8;
      --cov: #34d399;
      --qual: #f59e0b;
      --div: #a78bfa;
      --speed: #fb7185;
      --good: #34d399;
      --warn: #fb7185;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      padding: 32px 20px 64px;
      font-family: "Segoe UI", "Hiragino Kaku Gothic ProN", "Meiryo", sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.65;
    }}
    .container {{ max-width: 1220px; margin: 0 auto; }}
    header {{
      margin-bottom: 28px;
      padding-bottom: 18px;
      border-bottom: 1px solid var(--border);
    }}
    h1 {{ margin: 0 0 8px; font-size: 1.85rem; letter-spacing: 0.02em; }}
    .subtitle {{ color: var(--muted); font-size: 0.94rem; margin: 0; }}
    .badges {{ display: flex; flex-wrap: wrap; gap: 8px; margin-top: 14px; }}
    .badge {{
      background: var(--panel);
      border: 1px solid var(--border);
      padding: 4px 10px;
      border-radius: 999px;
      font-size: 0.82rem;
      color: var(--text);
    }}
    .cards {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
      gap: 14px;
      margin-bottom: 28px;
    }}
    .card {{
      background: var(--panel);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 16px;
    }}
    .card-label {{ font-size: 0.8rem; color: var(--muted); }}
    .card-value {{ font-size: 1.72rem; font-weight: 700; margin: 4px 0; }}
    .card-note {{ font-size: 0.8rem; color: var(--muted); }}
    .c-overall {{ color: var(--overall); }}
    .c-cov {{ color: var(--cov); }}
    .c-qual {{ color: var(--qual); }}
    .c-div {{ color: var(--div); }}
    .c-speed {{ color: var(--speed); }}
    section {{
      background: var(--panel);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 20px 22px;
      margin-bottom: 24px;
    }}
    h2 {{ margin: 0 0 14px; font-size: 1.15rem; }}
    .chart-grid {{
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 20px;
    }}
    @media (max-width: 860px) {{ .chart-grid {{ grid-template-columns: 1fr; }} }}
    .chart-box {{
      background: var(--panel-soft);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 14px;
    }}
    .chart-title {{ font-size: 0.9rem; font-weight: 600; margin-bottom: 8px; }}
    svg {{ width: 100%; height: auto; display: block; }}
    table {{ width: 100%; border-collapse: collapse; font-size: 0.84rem; }}
    th, td {{
      padding: 9px 7px;
      border-bottom: 1px solid var(--border);
      text-align: left;
      vertical-align: top;
    }}
    th {{ color: var(--muted); font-weight: 600; white-space: nowrap; }}
    td.num, th.num {{ text-align: right; white-space: nowrap; }}
    tr.highlight {{ background: rgba(56, 189, 248, 0.08); }}
    .best {{ color: var(--good); font-weight: 700; }}
    .warn {{ color: var(--warn); font-weight: 700; }}
    .pill {{
      display: inline-block;
      padding: 2px 7px;
      border-radius: 999px;
      font-size: 0.74rem;
      font-weight: 700;
    }}
    .pill-pass {{ background: rgba(52, 211, 153, 0.16); color: var(--good); }}
    .pill-fail {{ background: rgba(251, 113, 133, 0.18); color: var(--warn); }}
    .pill-ref {{ background: rgba(148, 163, 184, 0.16); color: var(--muted); }}
    code {{
      background: #0b1220;
      padding: 2px 6px;
      border-radius: 5px;
      font-family: Consolas, "Courier New", monospace;
      font-size: 0.81rem;
    }}
    .timeline {{ display: grid; gap: 12px; }}
    .step {{
      background: var(--panel-soft);
      border-left: 4px solid var(--overall);
      padding: 12px 14px;
      border-radius: 6px;
    }}
    .step-head {{ font-weight: 700; margin-bottom: 6px; }}
    .step ul {{ margin: 4px 0 0 18px; padding: 0; }}
    .step li {{ margin-bottom: 4px; }}
    .step p {{ margin: 4px 0; }}
    footer {{ color: var(--muted); font-size: 0.82rem; margin-top: 24px; }}
  </style>
</head>
<body>
  <div class="container">
    <header>
      <h1>gururi Route Architecture Lab 実験レポート（{html.escape(ver_span)}）</h1>
      <p class="subtitle">正本：<code>lab/experiments/EXPERIMENT_LOG.md</code> ／ 大阪近郊区間グラフ（377駅・390エッジ・23分岐駅）・汎用探索アルゴリズム比較</p>
      <div class="badges">
        <span class="badge">担当 AI：{html.escape(" ／ ".join(agents))}</span>
        <span class="badge">評価：Benchmark {BENCHMARK_VERSION}（5 スプリット・65 クエリ）</span>
        <span class="badge">公平ルール：v1 以降は駅ID・路線ID・定型ループのハードコード禁止（リラベル不変性検査）</span>
      </div>
    </header>

    <div class="cards">
      {cards_html}
    </div>

    <section>
      <h2>スコア推移グラフ（0〜100 点）</h2>
      <div class="chart-grid">
        <div class="chart-box">
          <div class="chart-title">総合・4軸推移：Overall（水）／ Coverage（緑）／ Quality（橙）／ Diversity（紫）／ Speed（桃）</div>
          <svg id="chart-main" viewBox="0 0 520 230"></svg>
        </div>
        <div class="chart-box">
          <div class="chart-title">スプリット別 Quality 推移：free_core（水）／ end_short（緑）／ end_wide（橙）／ by_fare（紫）／ branch_edge（桃）</div>
          <svg id="chart-splits" viewBox="0 0 520 230"></svg>
        </div>
      </div>
    </section>

    <section>
      <h2>Benchmark {BENCHMARK_VERSION} 全実験スコア比較表</h2>
      <div style="overflow-x:auto;">
        <table>
          <thead>
            <tr>
              <th>Ver</th>
              <th>探索器名</th>
              <th>ゲート</th>
              <th>担当 AI</th>
              <th class="num">Overall</th>
              <th class="num">Coverage</th>
              <th class="num">Quality</th>
              <th class="num">Diversity</th>
              <th class="num">Speed</th>
              <th class="num">p95 (ms)</th>
              <th class="num">0件数</th>
            </tr>
          </thead>
          <tbody id="score-tbody"></tbody>
        </table>
      </div>
    </section>

    <section>
      <h2>スプリット別内訳（Quality / Coverage / 0件数）</h2>
      <div style="overflow-x:auto;">
        <table>
          <thead>
            <tr id="split-thead-row">
              <th>Ver</th>
              <th>探索器名</th>
            </tr>
          </thead>
          <tbody id="split-tbody"></tbody>
        </table>
      </div>
    </section>

    <section>
      <h2>最新実行の代表ルートサンプル（各スプリット先頭クエリ）</h2>
      {samples_html}
    </section>

    <section>
      <h2>実験タイムライン（仮説・結果・学び）</h2>
      <div class="timeline">
        {timeline_html}
      </div>
    </section>

    <footer>
      自動生成：<code>python -m lab.report</code>（ソース：<code>lab/experiments/results.jsonl</code> + <code>lab/experiments/EXPERIMENT_LOG.md</code>）
    </footer>
  </div>

  <script>
    const RECORDS = {data_json};
    const SPLIT_ORDER = {split_order_json};
    const SPLIT_LABELS = {split_labels_json};

    function drawChart(svgId, series) {{
      const svg = document.getElementById(svgId);
      const W = 520, H = 230;
      const padL = 40, padR = 18, padT = 16, padB = 34;
      const plotW = W - padL - padR;
      const plotH = H - padT - padB;
      const ns = "http://www.w3.org/2000/svg";
      svg.innerHTML = "";

      const el = (tag, attrs, text) => {{
        const n = document.createElementNS(ns, tag);
        for (const [k, v] of Object.entries(attrs || {{}})) n.setAttribute(k, v);
        if (text !== undefined) n.textContent = text;
        return n;
      }};

      for (const yv of [0, 25, 50, 75, 100]) {{
        const y = padT + plotH * (1 - yv / 100);
        svg.appendChild(el("line", {{ x1: padL, y1: y, x2: W - padR, y2: y, stroke: "#334155", "stroke-width": 1, "stroke-dasharray": yv === 0 ? "" : "3,3" }}));
        svg.appendChild(el("text", {{ x: padL - 6, y: y + 4, fill: "#94a3b8", "font-size": 10, "text-anchor": "end" }}, String(yv)));
      }}

      if (!RECORDS.length) {{
        svg.appendChild(el("text", {{ x: W / 2, y: H / 2, fill: "#94a3b8", "font-size": 12, "text-anchor": "middle" }}, "未計測"));
        return;
      }}

      const xOf = (i) => RECORDS.length === 1 ? padL + plotW / 2 : padL + (plotW * i) / (RECORDS.length - 1);
      const yOf = (v) => padT + plotH * (1 - Math.max(0, Math.min(100, v)) / 100);

      RECORDS.forEach((r, i) => {{
        const x = xOf(i);
        svg.appendChild(el("text", {{ x, y: H - 12, fill: "#94a3b8", "font-size": 10, "text-anchor": "middle" }}, r.ver));
      }});

      for (const s of series) {{
        const pts = RECORDS.map((r, i) => `${{xOf(i)}},${{yOf(s.get(r))}}`).join(" ");
        if (RECORDS.length > 1) {{
          svg.appendChild(el("polyline", {{ fill: "none", stroke: s.color, "stroke-width": s.width || 2.2, points: pts }}));
        }}
        RECORDS.forEach((r, i) => {{
          const v = s.get(r);
          svg.appendChild(el("circle", {{ cx: xOf(i), cy: yOf(v), r: 4, fill: s.color }}));
        }});
      }}
    }}

    drawChart("chart-main", [
      {{ color: "#38bdf8", width: 2.8, get: r => r.overall }},
      {{ color: "#34d399", get: r => r.coverage }},
      {{ color: "#f59e0b", get: r => r.quality }},
      {{ color: "#a78bfa", get: r => r.diversity }},
      {{ color: "#fb7185", get: r => r.speed }},
    ]);

    drawChart("chart-splits", [
      {{ color: "#38bdf8", get: r => r.splits.eval_free_core.quality }},
      {{ color: "#34d399", get: r => r.splits.eval_end_short.quality }},
      {{ color: "#f59e0b", get: r => r.splits.eval_end_wide.quality }},
      {{ color: "#a78bfa", get: r => r.splits.eval_by_fare.quality }},
      {{ color: "#fb7185", get: r => r.splits.eval_branch_edge.quality }},
    ]);

    const tbody = document.getElementById("score-tbody");
    if (!RECORDS.length) {{
      tbody.innerHTML = '<tr><td colspan="11" style="color:#94a3b8;">まだ実験記録がありません</td></tr>';
    }} else {{
      const bestOverall = Math.max(...RECORDS.map(r => r.overall));
      const bestP95 = Math.min(...RECORDS.map(r => r.p95Ms));
      RECORDS.forEach((r) => {{
        const tr = document.createElement("tr");
        if (r.overall === bestOverall && r.gatePassed) tr.className = "highlight";
        const gatePill = r.gatePassed
          ? '<span class="pill pill-pass">PASS</span>'
          : `<span class="pill pill-fail">FAIL (${{r.violations}})</span>`;
        const refPill = r.isBaseline ? ' <span class="pill pill-ref">参考</span>' : "";
        tr.innerHTML = `
          <td><strong>${{r.ver}}</strong></td>
          <td><code>${{r.name}}</code>${{refPill}}</td>
          <td>${{gatePill}}</td>
          <td>${{r.agent}} (${{r.effort}})</td>
          <td class="num ${{r.overall === bestOverall ? 'best' : ''}}">${{r.overall.toFixed(2)}}</td>
          <td class="num">${{r.coverage.toFixed(2)}}</td>
          <td class="num">${{r.quality.toFixed(2)}}</td>
          <td class="num">${{r.diversity.toFixed(2)}}</td>
          <td class="num">${{r.speed.toFixed(2)}}</td>
          <td class="num ${{r.p95Ms === bestP95 ? 'best' : ''}}">${{r.p95Ms.toFixed(1)}}</td>
          <td class="num ${{r.zeroCount > 0 ? 'warn' : ''}}">${{r.zeroCount}}</td>
        `;
        tbody.appendChild(tr);
      }});
    }}

    const splitHead = document.getElementById("split-thead-row");
    for (const sp of SPLIT_ORDER) {{
      const th = document.createElement("th");
      th.className = "num";
      th.textContent = SPLIT_LABELS[sp] || sp;
      splitHead.appendChild(th);
    }}
    const splitBody = document.getElementById("split-tbody");
    if (!RECORDS.length) {{
      splitBody.innerHTML = '<tr><td colspan="7" style="color:#94a3b8;">まだ実験記録がありません</td></tr>';
    }} else {{
      RECORDS.forEach((r) => {{
        const tr = document.createElement("tr");
        let cols = `<td><strong>${{r.ver}}</strong></td><td><code>${{r.name}}</code></td>`;
        for (const sp of SPLIT_ORDER) {{
          const cell = r.splits[sp];
          const zeroHtml = cell.zero > 0 ? ` <span class="warn">(0件:${{cell.zero}})</span>` : "";
          cols += `<td class="num">Q:${{cell.quality.toFixed(1)}} / C:${{cell.coverage.toFixed(0)}} / D:${{cell.diversity.toFixed(1)}}${{zeroHtml}}</td>`;
        }}
        tr.innerHTML = cols;
        splitBody.appendChild(tr);
      }});
    }}
  </script>
</body>
</html>
"""
    REPORT_HTML_PATH.write_text(document, encoding="utf-8")
    return REPORT_HTML_PATH


if __name__ == "__main__":
    out = build_report()
    print(f"Generated {out}")
