"""Render CodeGraph-RAG's offline benchmark report with the standard library."""

from __future__ import annotations

import html
import json
import math
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

BENCHMARK_PATH = Path("results/benchmark.json")
REPORT_PATH = Path("results/report.html")


@dataclass(frozen=True)
class Row:
    project: str
    target: str
    issue: str
    reason: str
    gold: tuple[str, ...]
    method: str
    retrieved: tuple[str, ...]
    chars: float
    precision: float
    recall: float
    rr: float


@dataclass(frozen=True)
class SummaryRow:
    method: str
    precision: float
    recall: float
    rr: float
    chars: float


@dataclass
class CaseGroup:
    target: str
    issue: str
    reason: str
    gold: tuple[str, ...]
    rows: list[Row] = field(default_factory=list)


def _as_string(value: Any, name: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{name} must be a string")
    return value


def _as_string_list(value: Any, name: str) -> tuple[str, ...]:
    if not isinstance(value, list):
        raise ValueError(f"{name} must be a list of strings")
    for position, item in enumerate(value):
        if not isinstance(item, str):
            raise ValueError(f"{name}[{position}] must be a string")
    return tuple(value)


def _as_number(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a number")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{name} must be finite")
    return number


def _optional_number(raw: dict[str, Any], key: str) -> float | None:
    value = raw.get(key)
    if value is None:
        return None
    return _as_number(value, key)


def _macro_summary(rows: list[Row]) -> list[SummaryRow]:
    buckets: dict[str, list[Row]] = {}
    for row in rows:
        buckets.setdefault(row.method, []).append(row)

    summary: list[SummaryRow] = []
    for method, group in buckets.items():
        count = len(group)
        summary.append(
            SummaryRow(
                method=method,
                precision=sum(row.precision for row in group) / count,
                recall=sum(row.recall for row in group) / count,
                rr=sum(row.rr for row in group) / count,
                chars=sum(row.chars for row in group) / count,
            )
        )
    return summary


def _parse_benchmark(
    data: Any,
) -> tuple[float | None, float | None, list[Row], list[SummaryRow]]:
    if not isinstance(data, dict):
        raise ValueError("benchmark root must be a JSON object")

    raw_rows = data.get("rows")
    if not isinstance(raw_rows, list):
        raise ValueError("benchmark 'rows' must be a list")

    rows: list[Row] = []
    for index, item in enumerate(raw_rows):
        if not isinstance(item, dict):
            raise ValueError(f"rows[{index}] must be an object")
        prefix = f"rows[{index}]"
        rows.append(
            Row(
                project=_as_string(item.get("project"), f"{prefix}.project"),
                target=_as_string(item.get("target"), f"{prefix}.target"),
                issue=_as_string(item.get("issue"), f"{prefix}.issue"),
                reason=_as_string(item.get("reason"), f"{prefix}.reason"),
                gold=_as_string_list(item.get("gold"), f"{prefix}.gold"),
                method=_as_string(item.get("method"), f"{prefix}.method"),
                retrieved=_as_string_list(
                    item.get("retrieved"), f"{prefix}.retrieved"
                ),
                chars=_as_number(item.get("chars"), f"{prefix}.chars"),
                precision=_as_number(item.get("precision"), f"{prefix}.precision"),
                recall=_as_number(item.get("recall"), f"{prefix}.recall"),
                rr=_as_number(item.get("rr"), f"{prefix}.rr"),
            )
        )

    raw_summary = data.get("summary", [])
    if raw_summary is None:
        raw_summary = []
    if not isinstance(raw_summary, list):
        raise ValueError("benchmark 'summary' must be a list")

    summary: list[SummaryRow] = []
    provided: set[str] = set()
    for index, item in enumerate(raw_summary):
        if not isinstance(item, dict):
            raise ValueError(f"summary[{index}] must be an object")
        prefix = f"summary[{index}]"
        method = _as_string(item.get("method"), f"{prefix}.method")
        if method in provided:
            raise ValueError(f"duplicate summary method: {method!r}")
        provided.add(method)
        summary.append(
            SummaryRow(
                method=method,
                precision=_as_number(item.get("precision"), f"{prefix}.precision"),
                recall=_as_number(item.get("recall"), f"{prefix}.recall"),
                rr=_as_number(item.get("rr"), f"{prefix}.rr"),
                chars=_as_number(item.get("chars"), f"{prefix}.chars"),
            )
        )

    # Fill in methods omitted from the supplied summary with macro means.
    for derived in _macro_summary(rows):
        if derived.method not in provided:
            summary.append(derived)

    return _optional_number(data, "k"), _optional_number(data, "budget"), rows, summary


def _group_projects(rows: list[Row]) -> list[tuple[str, list[CaseGroup]]]:
    projects: dict[str, dict[tuple[str, str], CaseGroup]] = {}
    for row in rows:
        cases = projects.setdefault(row.project, {})
        key = (row.target, row.issue)
        case = cases.get(key)
        if case is None:
            case = CaseGroup(row.target, row.issue, row.reason, row.gold)
            cases[key] = case
        case.rows.append(row)
    return [(project, list(cases.values())) for project, cases in projects.items()]


def _esc(value: object) -> str:
    return html.escape(str(value), quote=True)


def _fmt(value: float, places: int = 3) -> str:
    return f"{value:.{places}f}"


def _fmt_chars(value: float) -> str:
    return f"{value:.1f}"


def _fmt_setting(value: float | None) -> str:
    if value is None:
        return ""
    if value.is_integer():
        return str(int(value))
    return f"{value:g}"


def _render_summary(summary: list[SummaryRow]) -> str:
    if not summary:
        return '<div class="empty-panel">No method metrics were supplied.</div>'

    body: list[str] = []
    for item in summary:
        width = max(0.0, min(1.0, item.recall)) * 100.0
        body.append(
            "<tr>"
            f'<th scope="row">{_esc(item.method)}</th>'
            '<td class="recall-td" data-label="Mean recall">'
            '<div class="recall-cell">'
            f'<div class="bar-track" role="img" aria-label="Mean recall {_esc(_fmt(item.recall))}">'
            f'<span class="bar-fill" style="width: {width:.1f}%"></span>'
            "</div>"
            f'<span class="bar-value">{_esc(_fmt(item.recall))}</span>'
            "</div>"
            "</td>"
            f'<td data-label="P@k">{_esc(_fmt(item.precision))}</td>'
            f'<td data-label="MRR">{_esc(_fmt(item.rr))}</td>'
            f'<td data-label="Mean extra chars">{_esc(_fmt_chars(item.chars))}</td>'
            "</tr>"
        )

    return (
        '<div class="table-wrap">'
        '<table class="summary-table">'
        "<thead><tr>"
        '<th scope="col">Method</th>'
        '<th scope="col">Mean recall</th>'
        '<th scope="col">P@k</th>'
        '<th scope="col">MRR</th>'
        '<th scope="col">Mean extra chars</th>'
        "</tr></thead>"
        f'<tbody>{"".join(body)}</tbody>'
        "</table>"
        "</div>"
    )


def _render_ranking(row: Row, gold: set[str]) -> str:
    entries: list[str] = []
    for index, name in enumerate(row.retrieved, start=1):
        hit = name in gold
        state = "hit" if hit else "miss"
        label = "Hit" if hit else "Miss"
        entries.append(
            f'<li class="rank-item {state}">'
            f'<span class="rank-pos">{index}</span>'
            f'<span class="rank-name">{_esc(name)}</span>'
            f'<span class="rank-tag">{label}</span>'
            "</li>"
        )

    if entries:
        listing = f'<ol class="rank-list">{"".join(entries)}</ol>'
    else:
        message = (
            "No support code — target only."
            if row.method == "target"
            else "No supports retrieved."
        )
        listing = f'<p class="rank-empty">{message}</p>'

    return (
        '<article class="ranking">'
        '<header class="ranking-head">'
        f"<h4>{_esc(row.method)}</h4>"
        f'<span class="recall-pill">Recall {_esc(_fmt(row.recall))}</span>'
        "</header>"
        f"{listing}"
        '<footer class="ranking-foot">'
        f"<span>P@k {_esc(_fmt(row.precision))}</span>"
        f"<span>RR {_esc(_fmt(row.rr))}</span>"
        f"<span>{_esc(_fmt_chars(row.chars))} chars</span>"
        "</footer>"
        "</article>"
    )


def _render_case(case: CaseGroup) -> str:
    gold_names = set(case.gold)
    rankings = "".join(_render_ranking(row, gold_names) for row in case.rows)

    if case.gold:
        gold_html = (
            '<div class="chip-row">'
            + "".join(f'<code class="gold-chip">{_esc(name)}</code>' for name in case.gold)
            + "</div>"
        )
    else:
        gold_html = '<span class="muted">No gold supports</span>'

    issue_html = _esc(case.issue) if case.issue else '<span class="muted">No issue text</span>'
    reason_html = (
        _esc(case.reason)
        if case.reason
        else '<span class="muted">No reason supplied</span>'
    )
    ranking_count = len(case.rows)
    ranking_label = f"{ranking_count} ranking" + ("" if ranking_count == 1 else "s")

    return (
        '<details class="case">'
        '<summary class="case-summary">'
        '<span class="case-title">'
        f'<span class="case-target">{_esc(case.target)}</span>'
        f'<span class="case-meta">{len(case.gold)} gold · {ranking_label}</span>'
        "</span>"
        "</summary>"
        '<div class="case-body">'
        '<div class="context-grid">'
        f'<div class="context-card"><h4>Issue</h4><p>{issue_html}</p></div>'
        f'<div class="context-card"><h4>Gold</h4>{gold_html}</div>'
        f'<div class="context-card"><h4>Reason</h4><p>{reason_html}</p></div>'
        "</div>"
        '<h4 class="rankings-title">Side-by-side rankings</h4>'
        f'<div class="rankings">{rankings}</div>'
        "</div>"
        "</details>"
    )


def _render_projects(projects: list[tuple[str, list[CaseGroup]]]) -> str:
    if not projects:
        return '<section class="panel empty-panel">No cases are present in this benchmark.</section>'

    sections: list[str] = []
    for project, cases in projects:
        count = len(cases)
        count_label = f"{count} case" + ("" if count == 1 else "s")
        sections.append(
            '<section class="panel project">'
            '<header class="project-head">'
            f"<h3>{_esc(project)}</h3>"
            f'<span class="count-pill">{count_label}</span>'
            "</header>"
            + "".join(_render_case(case) for case in cases)
            + "</section>"
        )
    return "".join(sections)


def render_report(data: Any) -> str:
    """Validate benchmark data and return a complete offline HTML document."""
    k, budget, rows, summary = _parse_benchmark(data)
    projects = _group_projects(rows)

    case_count = sum(len(cases) for _, cases in projects)
    methods = {row.method for row in rows}
    methods.update(item.method for item in summary)

    k_html = _esc(_fmt_setting(k)) if k is not None else "&mdash;"
    if budget is None:
        budget_html = "&mdash;"
    else:
        budget_html = f"{_esc(_fmt_setting(budget))} chars"

    summary_html = _render_summary(summary)
    projects_html = _render_projects(projects)

    return (
        "<!doctype html>\n"
        '<html lang="en">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        '<meta name="color-scheme" content="light">\n'
        "<title>CodeGraph-RAG · Offline report</title>\n"
        f"<style>\n{_STYLE}\n</style>\n"
        "</head>\n"
        "<body>\n"
        '<div class="page-shell">\n'
        '<header class="masthead">\n'
        '<p class="brand-line">Offline retrieval report</p>\n'
        "<h1>CodeGraph-RAG</h1>\n"
        '<p class="lede">A synthetic code-retrieval benchmark. This report compares support '
        "functions selected from the index only; no actual model was invoked.</p>\n"
        '<div class="meta-row" aria-label="Benchmark settings">\n'
        f'<span class="meta-chip"><strong>k</strong> {k_html}</span>\n'
        f'<span class="meta-chip"><strong>Budget</strong> {budget_html}</span>\n'
        f'<span class="meta-chip"><strong>Cases</strong> {case_count}</span>\n'
        f'<span class="meta-chip"><strong>Methods</strong> {len(methods)}</span>\n'
        "</div>\n"
        "</header>\n"
        "<main>\n"
        '<div class="section-head">\n'
        '<div><p class="eyebrow">Overview</p><h2>Method summary</h2></div>\n'
        '<p class="note">Macro averages across all cases. Recall bars use a 0–1 scale.</p>\n'
        "</div>\n"
        f'<section class="panel summary-panel" aria-label="Method summary">{summary_html}</section>\n'
        '<div class="section-head">\n'
        '<div><p class="eyebrow">Evidence</p><h2>Project cases</h2></div>\n'
        '<p class="note">Open a case to compare rankings. Teal marks a gold function; '
        "warm muted rows mark misses.</p>\n"
        "</div>\n"
        f'<div class="project-list">{projects_html}</div>\n'
        "</main>\n"
        '<footer class="page-foot">\n'
        "<p>Offline report generated from <code>results/benchmark.json</code>.</p>\n"
        "<p>Synthetic retrieval only · no actual model.</p>\n"
        "</footer>\n"
        "</div>\n"
        "</body>\n"
        "</html>\n"
    )


_STYLE = """
:root {
  color-scheme: light;
  --paper: #f5efe4;
  --surface: #fffdf8;
  --surface-soft: #faf5ec;
  --ink: #132b3f;
  --muted: #586b78;
  --line: #e4dbcb;
  --line-soft: #eee7dc;
  --teal: #0b756c;
  --teal-dark: #075e57;
  --teal-bright: #2b9d93;
  --teal-soft: #e2f3ef;
  --teal-line: #bfe3dc;
  --miss-bg: #f8ede5;
  --miss-line: #ead3c3;
  --miss-ink: #774a37;
  --sans: ui-sans-serif, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
  --mono: ui-monospace, "Cascadia Code", "SFMono-Regular", Consolas, "Liberation Mono", monospace;
}
*,
*::before,
*::after {
  box-sizing: border-box;
}
html {
  -webkit-text-size-adjust: 100%;
}
body {
  margin: 0;
  min-height: 100vh;
  color: var(--ink);
  background:
    radial-gradient(900px 440px at 12% -8%, #fffaf1 0%, rgba(255, 250, 241, 0) 70%),
    radial-gradient(760px 420px at 102% 0%, rgba(11, 117, 108, 0.075) 0%, rgba(11, 117, 108, 0) 72%),
    var(--paper);
  font-family: var(--sans);
  font-size: 16px;
  line-height: 1.55;
  -webkit-font-smoothing: antialiased;
}
.page-shell {
  width: min(1120px, calc(100% - 40px));
  margin: 0 auto;
  padding: 42px 0 34px;
}
.masthead {
  padding: 2px 4px;
}
.brand-line {
  display: flex;
  align-items: center;
  gap: 10px;
  margin: 0 0 10px;
  color: var(--teal-dark);
  font-size: 0.72rem;
  font-weight: 750;
  letter-spacing: 0.14em;
  text-transform: uppercase;
}
.brand-line::before {
  content: "";
  width: 24px;
  height: 2px;
  border-radius: 99px;
  background: var(--teal);
}
h1 {
  margin: 0 0 14px;
  color: var(--ink);
  font-size: clamp(2.4rem, 6vw, 3.7rem);
  font-weight: 760;
  letter-spacing: -0.045em;
  line-height: 1.02;
}
.lede {
  max-width: 720px;
  margin: 0;
  color: var(--muted);
  font-size: clamp(0.98rem, 1.5vw, 1.06rem);
  line-height: 1.65;
}
.meta-row {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 20px;
}
.meta-chip {
  padding: 5px 11px;
  border: 1px solid var(--line);
  border-radius: 999px;
  background: rgba(255, 253, 248, 0.72);
  color: var(--muted);
  font-size: 0.78rem;
  line-height: 1.4;
}
.meta-chip strong {
  margin-right: 2px;
  color: var(--ink);
  font-weight: 700;
}
.section-head {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px 22px;
  margin: 30px 4px 12px;
}
.eyebrow {
  margin: 0 0 2px;
  color: var(--teal-dark);
  font-size: 0.68rem;
  font-weight: 750;
  letter-spacing: 0.14em;
  text-transform: uppercase;
}
h2 {
  margin: 0;
  color: var(--ink);
  font-size: 1.32rem;
  font-weight: 730;
  letter-spacing: -0.018em;
  line-height: 1.3;
}
.note {
  max-width: 560px;
  margin: 0;
  color: var(--muted);
  font-size: 0.8rem;
  line-height: 1.5;
}
.panel {
  border: 1px solid var(--line);
  border-radius: 18px;
  background: var(--surface);
  box-shadow: 0 14px 36px rgba(19, 43, 63, 0.055);
}
.summary-panel {
  padding: 4px;
  overflow: hidden;
}
.table-wrap {
  overflow-x: auto;
  border-radius: 14px;
}
.summary-table {
  width: 100%;
  min-width: 680px;
  border-collapse: collapse;
  font-variant-numeric: tabular-nums;
}
.summary-table thead th {
  padding: 11px 14px;
  border-bottom: 1px solid var(--line);
  color: var(--muted);
  font-size: 0.67rem;
  font-weight: 750;
  letter-spacing: 0.095em;
  text-align: left;
  text-transform: uppercase;
  white-space: nowrap;
}
.summary-table tbody th,
.summary-table tbody td {
  padding: 13px 14px;
  border-bottom: 1px solid var(--line-soft);
  color: var(--ink);
  font-size: 0.88rem;
  text-align: left;
  vertical-align: middle;
}
.summary-table tbody tr:last-child th,
.summary-table tbody tr:last-child td {
  border-bottom: 0;
}
.summary-table tbody th {
  font-family: var(--mono);
  font-size: 0.84rem;
  font-weight: 700;
  overflow-wrap: anywhere;
}
.summary-table tbody tr:hover {
  background: #fcf8f1;
}
.recall-cell {
  display: flex;
  align-items: center;
  gap: 10px;
}
.bar-track {
  flex: 1 1 160px;
  min-width: 130px;
  max-width: 275px;
  height: 9px;
  overflow: hidden;
  border-radius: 999px;
  background: #ebe3d7;
}
.bar-fill {
  display: block;
  height: 100%;
  border-radius: inherit;
  background: linear-gradient(90deg, var(--teal) 0%, var(--teal-bright) 100%);
}
.bar-value {
  min-width: 3.5em;
  color: var(--ink);
  font-weight: 730;
}
.project-list {
  display: grid;
  gap: 16px;
}
.project {
  overflow: hidden;
}
.project-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 15px 22px;
  border-bottom: 1px solid var(--line);
  background: linear-gradient(90deg, rgba(11, 117, 108, 0.065) 0%, rgba(11, 117, 108, 0) 62%);
}
.project-head h3 {
  min-width: 0;
  margin: 0;
  color: var(--ink);
  font-size: 1.06rem;
  font-weight: 730;
  letter-spacing: -0.01em;
  overflow-wrap: anywhere;
}
.count-pill {
  flex: 0 0 auto;
  padding: 3px 9px;
  border: 1px solid var(--teal-line);
  border-radius: 999px;
  background: var(--teal-soft);
  color: var(--teal-dark);
  font-size: 0.69rem;
  font-weight: 700;
  white-space: nowrap;
}
.case + .case {
  border-top: 1px solid var(--line);
}
.case-summary {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 15px 22px;
  list-style: none;
  cursor: pointer;
  transition: background-color 140ms ease;
}
.case-summary::-webkit-details-marker {
  display: none;
}
.case-summary:hover {
  background: #fbf7f0;
}
.case-summary:focus-visible {
  outline: 3px solid rgba(11, 117, 108, 0.32);
  outline-offset: -3px;
}
.case-summary::after {
  content: "";
  flex: 0 0 auto;
  width: 8px;
  height: 8px;
  margin-right: 4px;
  border-right: 2px solid var(--muted);
  border-bottom: 2px solid var(--muted);
  transform: rotate(45deg);
  transition: transform 160ms ease;
}
.case[open] > .case-summary {
  border-bottom: 1px solid var(--line-soft);
  background: #fbf8f2;
}
.case[open] > .case-summary::after {
  transform: rotate(225deg);
}
.case-title {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}
.case-target {
  color: var(--ink);
  font-family: var(--mono);
  font-size: 0.9rem;
  font-weight: 700;
  line-height: 1.45;
  overflow-wrap: anywhere;
}
.case-meta {
  color: var(--muted);
  font-size: 0.72rem;
  line-height: 1.4;
}
.case-body {
  padding: 16px 22px 22px;
}
.context-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
}
.context-card {
  min-width: 0;
  padding: 12px 14px;
  border: 1px solid var(--line-soft);
  border-radius: 12px;
  background: var(--surface-soft);
}
.context-card h4,
.rankings-title {
  margin: 0 0 6px;
  color: var(--muted);
  font-size: 0.67rem;
  font-weight: 750;
  letter-spacing: 0.105em;
  text-transform: uppercase;
}
.context-card p {
  margin: 0;
  color: var(--ink);
  font-size: 0.9rem;
  line-height: 1.55;
  overflow-wrap: anywhere;
  white-space: pre-wrap;
}
.muted {
  color: var(--muted);
  font-size: 0.86rem;
}
.chip-row {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.gold-chip {
  display: inline-block;
  padding: 3px 7px;
  border: 1px solid var(--teal-line);
  border-radius: 6px;
  background: var(--teal-soft);
  color: var(--teal-dark);
  font-family: var(--mono);
  font-size: 0.77rem;
  font-weight: 650;
  line-height: 1.45;
  overflow-wrap: anywhere;
}
.rankings-title {
  margin: 18px 0 9px;
}
.rankings {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(190px, 1fr));
  gap: 12px;
  align-items: start;
}
.ranking {
  min-width: 0;
  padding: 12px;
  border: 1px solid var(--line-soft);
  border-radius: 12px;
  background: #fffefb;
}
.ranking-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 10px;
}
.ranking-head h4 {
  min-width: 0;
  margin: 0;
  color: var(--ink);
  font-family: var(--mono);
  font-size: 0.84rem;
  font-weight: 700;
  overflow-wrap: anywhere;
}
.recall-pill {
  flex: 0 0 auto;
  padding: 2px 7px;
  border-radius: 999px;
  background: #f0e9df;
  color: var(--ink);
  font-size: 0.63rem;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.rank-list {
  display: flex;
  flex-direction: column;
  gap: 5px;
  margin: 0;
  padding: 0;
  list-style: none;
}
.rank-item {
  display: grid;
  grid-template-columns: 1.45rem minmax(0, 1fr) auto;
  align-items: start;
  gap: 7px;
  padding: 6px 8px;
  border: 1px solid transparent;
  border-radius: 8px;
}
.rank-item.hit {
  border-color: var(--teal-line);
  background: var(--teal-soft);
}
.rank-item.miss {
  border-color: var(--miss-line);
  background: var(--miss-bg);
}
.rank-pos {
  padding-top: 2px;
  color: var(--muted);
  font-size: 0.67rem;
  font-weight: 750;
  font-variant-numeric: tabular-nums;
  text-align: right;
}
.rank-name {
  min-width: 0;
  color: var(--ink);
  font-family: var(--mono);
  font-size: 0.78rem;
  font-weight: 650;
  line-height: 1.45;
  overflow-wrap: anywhere;
}
.rank-tag {
  min-width: 2.5rem;
  padding: 2px 6px;
  border-radius: 999px;
  font-size: 0.61rem;
  font-weight: 750;
  letter-spacing: 0.045em;
  line-height: 1.5;
  text-align: center;
  text-transform: uppercase;
}
.rank-item.hit .rank-tag {
  background: var(--teal);
  color: #ffffff;
}
.rank-item.miss .rank-tag {
  background: var(--miss-line);
  color: var(--miss-ink);
}
.rank-empty {
  min-height: 64px;
  margin: 0;
  padding: 10px 2px;
  color: var(--muted);
  font-size: 0.81rem;
  line-height: 1.5;
}
.ranking-foot {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 10px;
  margin-top: 10px;
  padding-top: 8px;
  border-top: 1px dashed var(--line);
  color: var(--muted);
  font-size: 0.72rem;
  font-variant-numeric: tabular-nums;
}
.empty-panel {
  padding: 24px;
  color: var(--muted);
  font-size: 0.88rem;
}
.page-foot {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 6px 22px;
  margin: 26px 4px 0;
  padding-top: 15px;
  border-top: 1px solid var(--line);
  color: var(--muted);
  font-size: 0.74rem;
  line-height: 1.55;
}
.page-foot p {
  margin: 0;
}
.page-foot code {
  color: var(--ink);
  font-family: var(--mono);
  font-size: 0.71rem;
}
@media (max-width: 860px) {
  .context-grid {
    grid-template-columns: 1fr;
  }
}
@media (max-width: 640px) {
  .page-shell {
    width: min(100% - 24px, 1120px);
    padding: 28px 0 24px;
  }
  .masthead {
    padding-inline: 2px;
  }
  .section-head {
    margin-top: 24px;
  }
  .project-head {
    padding: 14px 16px;
  }
  .case-summary {
    padding: 14px 16px;
  }
  .case-body {
    padding: 14px 16px 18px;
  }
  .summary-table {
    min-width: 0;
  }
  .summary-table thead {
    display: none;
  }
  .summary-table,
  .summary-table tbody,
  .summary-table tr,
  .summary-table th,
  .summary-table td {
    display: block;
  }
  .summary-table tbody tr {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 12px 18px;
    padding: 14px 12px;
    border-bottom: 1px solid var(--line-soft);
  }
  .summary-table tbody tr:last-child {
    border-bottom: 0;
  }
  .summary-table tbody tr:hover {
    background: transparent;
  }
  .summary-table tbody th,
  .summary-table tbody td {
    padding: 0;
    border: 0;
  }
  .summary-table tbody th {
    font-size: 0.94rem;
  }
  .summary-table td::before {
    display: block;
    margin-bottom: 4px;
    color: var(--muted);
    content: attr(data-label);
    font-size: 0.65rem;
    font-weight: 750;
    letter-spacing: 0.085em;
    line-height: 1.4;
    text-transform: uppercase;
  }
  .summary-table td.recall-td {
    grid-column: 1 / -1;
  }
  .summary-table td.recall-td::before {
    margin-bottom: 6px;
  }
  .bar-track {
    flex: 1 1 auto;
    min-width: 0;
    max-width: none;
  }
  .rankings {
    grid-template-columns: 1fr;
  }
}
@media (prefers-reduced-motion: reduce) {
  * {
    transition: none !important;
  }
}
"""


def main() -> int:
    try:
        benchmark = json.loads(BENCHMARK_PATH.read_text(encoding="utf-8"))
        document = render_report(benchmark)
        REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
        REPORT_PATH.write_text(document, encoding="utf-8", newline="\n")
    except (OSError, ValueError, TypeError) as exc:
        print(f"codegraph.report: {exc}", file=sys.stderr)
        return 1
    print(f"Wrote {REPORT_PATH.as_posix()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
