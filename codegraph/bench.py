"""Deterministic benchmark, metrics, and Markdown rendering for CodeGraph-RAG."""

from __future__ import annotations

import csv
import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from .index import build_index
from .retrieval import retrieve

METHODS = ("target", "bm25", "graph", "hybrid")
CSV_FIELDS = (
    "project",
    "target",
    "issue",
    "reason",
    "gold",
    "method",
    "retrieved",
    "chars",
    "precision",
    "recall",
    "rr",
)
_CPP_SUFFIXES = {
    ".c",
    ".cc",
    ".cpp",
    ".cxx",
    ".h",
    ".hh",
    ".hpp",
    ".hxx",
    ".inl",
    ".ipp",
    ".tpp",
}


def validate_limits(k: int, budget: int) -> None:
    """Require a positive integer k and a nonnegative integer budget."""
    if isinstance(k, bool) or not isinstance(k, int) or k <= 0:
        raise ValueError("k must be a positive integer")
    if isinstance(budget, bool) or not isinstance(budget, int) or budget < 0:
        raise ValueError("budget must be a nonnegative integer")


def load_cases(path: str | Path) -> list[dict[str, Any]]:
    """Load a UTF-8 cases.json array."""
    path = Path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"{path}: invalid JSON: {exc}") from exc
    if not isinstance(data, list):
        raise ValueError(f"{path}: cases must be a JSON array")
    if any(not isinstance(item, dict) for item in data):
        raise ValueError(f"{path}: every case must be a JSON object")
    return data


def _text_field(case: Mapping[str, Any], field: str, where: str) -> str:
    value = case.get(field)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{where}: {field} must be a nonempty string")
    return value


def _resolve(index: Any, selector: str, role: str, where: str) -> str:
    try:
        function_id = index.resolve(selector)
    except ValueError as exc:
        raise ValueError(
            f"{where}: cannot resolve {role} {selector!r}: {exc}"
        ) from exc
    if function_id not in index.functions:
        raise ValueError(
            f"{where}: {role} {selector!r} resolved to unknown ID {function_id!r}"
        )
    return function_id


def _prepare_case(index: Any, raw: Any, where: str) -> dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise ValueError(f"{where}: case must be an object")
    target_selector = _text_field(raw, "target", where)
    issue = _text_field(raw, "issue", where)
    reason = _text_field(raw, "reason", where)
    gold_selectors = raw.get("gold")
    if not isinstance(gold_selectors, list) or not gold_selectors:
        raise ValueError(f"{where}: gold must be a nonempty array")
    if any(
        not isinstance(selector, str) or not selector.strip()
        for selector in gold_selectors
    ):
        raise ValueError(f"{where}: gold entries must be nonempty strings")
    if len(set(gold_selectors)) != len(gold_selectors):
        raise ValueError(f"{where}: gold entries must be distinct")
    if target_selector in gold_selectors:
        raise ValueError(f"{where}: gold must exclude the target")

    target_id = _resolve(index, target_selector, "target", where)
    gold_ids: list[str] = []
    for selector in gold_selectors:
        gold_id = _resolve(index, selector, "gold", where)
        if gold_id == target_id:
            raise ValueError(f"{where}: gold must exclude the target")
        gold_ids.append(gold_id)
    if len(set(gold_ids)) != len(gold_ids):
        raise ValueError(f"{where}: gold entries must resolve to distinct functions")

    return {
        "target_id": target_id,
        "target": index.functions[target_id].name,
        "issue": issue,
        "reason": reason,
        "gold_ids": tuple(gold_ids),
        "gold": [index.functions[gold_id].name for gold_id in gold_ids],
    }


def discover_projects(examples: str | Path) -> list[tuple[str, Path]]:
    """Return (project name, root) pairs in deterministic name order."""
    examples_path = Path(examples)
    if not examples_path.exists():
        raise FileNotFoundError(f"examples directory not found: {examples_path}")
    if not examples_path.is_dir():
        raise NotADirectoryError(f"examples path is not a directory: {examples_path}")
    return [
        (child.name, child)
        for child in sorted(examples_path.iterdir(), key=lambda item: item.name)
        if child.is_dir() and (child / "cases.json").is_file()
    ]


def _support_chars(index: Any, function_ids: Sequence[str]) -> int:
    return sum(
        len(index.functions[function_id].code) for function_id in function_ids
    )


def _checked_retrieval(
    index: Any,
    target_id: str,
    issue: str,
    method: str,
    k: int,
    budget: int,
) -> tuple[list[str], int]:
    if method not in METHODS:
        raise ValueError(f"unknown method: {method!r}")
    function_ids = list(
        retrieve(index, target_id, issue, method, k=k, budget=budget)
    )
    if len(function_ids) > k:
        raise ValueError(f"retrieve returned {len(function_ids)} IDs for k={k}")
    if len(set(function_ids)) != len(function_ids):
        raise ValueError("retrieve returned duplicate IDs")
    for function_id in function_ids:
        if function_id == target_id:
            raise ValueError("retrieve returned the target as support")
        if function_id not in index.functions:
            raise ValueError(
                f"retrieve returned unknown function ID: {function_id!r}"
            )
    chars = _support_chars(index, function_ids)
    if chars > budget:
        raise ValueError(
            f"retrieve returned {chars} support characters over budget {budget}"
        )
    return function_ids, chars


def _evaluate(
    index: Any,
    project: str,
    case: Mapping[str, Any],
    method: str,
    k: int,
    budget: int,
) -> dict[str, Any]:
    function_ids, chars = _checked_retrieval(
        index,
        case["target_id"],
        case["issue"],
        method,
        k,
        budget,
    )
    gold_ids = set(case["gold_ids"])
    hits = sum(1 for function_id in function_ids if function_id in gold_ids)
    first_rank = next(
        (
            rank
            for rank, function_id in enumerate(function_ids, start=1)
            if function_id in gold_ids
        ),
        None,
    )
    return {
        "project": project,
        "target": case["target"],
        "issue": case["issue"],
        "reason": case["reason"],
        "gold": list(case["gold"]),
        "method": method,
        "retrieved": [
            index.functions[function_id].name for function_id in function_ids
        ],
        "chars": chars,
        "precision": hits / k,
        "recall": hits / len(gold_ids),
        "rr": 0.0 if first_rank is None else 1 / first_rank,
    }


def _summarize(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    summary: list[dict[str, Any]] = []
    for method in METHODS:
        selected = [row for row in rows if row["method"] == method]
        if not selected:
            continue
        count = len(selected)
        summary.append(
            {
                "method": method,
                "precision": sum(row["precision"] for row in selected) / count,
                "recall": sum(row["recall"] for row in selected) / count,
                "rr": sum(row["rr"] for row in selected) / count,
                "chars": sum(row["chars"] for row in selected) / count,
            }
        )
    return summary


def _write_metrics_csv(path: Path, rows: Sequence[Mapping[str, Any]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=CSV_FIELDS,
            lineterminator="\n",
        )
        writer.writeheader()
        for row in rows:
            record = dict(row)
            record["gold"] = json.dumps(row["gold"], ensure_ascii=False)
            record["retrieved"] = json.dumps(row["retrieved"], ensure_ascii=False)
            writer.writerow(record)


def run_benchmark(
    examples: str | Path = "examples",
    out: str | Path = "results",
    k: int = 3,
    budget: int = 1600,
) -> dict[str, Any]:
    """Run every case with all four methods and write JSON/CSV results."""
    validate_limits(k, budget)
    rows: list[dict[str, Any]] = []
    case_count = 0
    for project_name, project_dir in discover_projects(examples):
        index = build_index(project_dir)
        cases_path = project_dir / "cases.json"
        prepared_cases = [
            _prepare_case(index, raw_case, f"{cases_path}: case {position}")
            for position, raw_case in enumerate(load_cases(cases_path), start=1)
        ]
        case_count += len(prepared_cases)
        for case in prepared_cases:
            for method in METHODS:
                rows.append(_evaluate(index, project_name, case, method, k, budget))

    if case_count == 0:
        raise ValueError(f"no benchmark cases found in {Path(examples)}")
    result = {
        "k": k,
        "budget": budget,
        "rows": rows,
        "summary": _summarize(rows),
    }
    out_path = Path(out)
    out_path.mkdir(parents=True, exist_ok=True)
    (out_path / "benchmark.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    _write_metrics_csv(out_path / "metrics.csv", rows)
    return result


benchmark = run_benchmark


def format_summary_table(summary: Sequence[Mapping[str, Any]]) -> str:
    headers = ("method", "P@k", "Recall", "MRR", "Chars")
    body = [
        (
            str(item["method"]),
            f"{item['precision']:.3f}",
            f"{item['recall']:.3f}",
            f"{item['rr']:.3f}",
            f"{item['chars']:.1f}",
        )
        for item in summary
    ]
    widths = [
        max(len(headers[column]), max((len(row[column]) for row in body), default=0))
        for column in range(len(headers))
    ]

    def format_row(cells: Sequence[str]) -> str:
        return "  ".join(
            cell.ljust(widths[index]) if index == 0 else cell.rjust(widths[index])
            for index, cell in enumerate(cells)
        ).rstrip()

    lines = [format_row(headers), "  ".join("-" * width for width in widths)]
    lines.extend(format_row(row) for row in body)
    return "\n".join(lines)


def _code_block(code: str, path: str) -> str:
    longest = 0
    run = 0
    for char in code:
        if char == "`":
            run += 1
            if run > longest:
                longest = run
        else:
            run = 0
    fence = "`" * max(3, longest + 1)
    language = "cpp" if Path(path).suffix.lower() in _CPP_SUFFIXES else ""
    body = code if code.endswith("\n") else code + "\n"
    return f"{fence}{language}\n{body}{fence}"


def format_query_markdown(
    index: Any,
    target_id: str,
    issue: str,
    method: str,
    support_ids: Sequence[str],
    *,
    k: int,
    budget: int,
) -> str:
    """Render a copy-ready Markdown query result."""
    target = index.functions[target_id]
    lines = [
        "# CodeGraph-RAG Query",
        "",
        f"**Issue:** {issue}",
        "",
        f"**Method:** `{method}` | **k:** {k} | **Budget:** {budget}",
        "",
        "## Target",
        "",
        f"### `{target.qualified}`",
        "",
        f"- **Name:** `{target.name}`",
        f"- **ID:** `{target.id}`",
        f"- **Location:** `{target.path}:{target.line}`",
        "",
        _code_block(target.code, target.path),
        "",
        "## Ranked support",
        "",
    ]
    if not support_ids:
        lines.append("_No supporting snippets._")
    else:
        for rank, function_id in enumerate(support_ids, start=1):
            function = index.functions[function_id]
            lines.extend(
                [
                    f"### {rank}. `{function.qualified}`",
                    "",
                    f"- **Name:** `{function.name}`",
                    f"- **ID:** `{function.id}`",
                    f"- **Location:** `{function.path}:{function.line}`",
                    "",
                    _code_block(function.code, function.path),
                    "",
                ]
            )
    return "\n".join(lines).rstrip("\n") + "\n"


__all__ = [
    "CSV_FIELDS",
    "METHODS",
    "benchmark",
    "discover_projects",
    "format_query_markdown",
    "format_summary_table",
    "load_cases",
    "run_benchmark",
    "validate_limits",
]
