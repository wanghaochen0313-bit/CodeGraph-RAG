"""Command-line interface for CodeGraph-RAG."""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path

from .bench import (
    METHODS,
    format_query_markdown,
    format_summary_table,
    run_benchmark,
    validate_limits,
)
from .index import build_index
from .retrieval import retrieve


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m codegraph",
        description="Inspect a CodeGraph-RAG index or benchmark retrieval.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    list_parser = subparsers.add_parser("list", help="List indexed functions.")
    list_parser.add_argument("path", type=Path, help="C++ project root.")

    query_parser = subparsers.add_parser(
        "query", help="Show the target and ranked support snippets."
    )
    query_parser.add_argument("path", type=Path, help="C++ project root.")
    query_parser.add_argument(
        "selector", help="Function ID, qualified name, or short name."
    )
    query_parser.add_argument(
        "--issue", required=True, help="Issue text used for ranking."
    )
    query_parser.add_argument("--method", choices=METHODS, default="hybrid")
    query_parser.add_argument("--k", type=int, default=3)
    query_parser.add_argument("--budget", type=int, default=1600)

    bench_parser = subparsers.add_parser(
        "benchmark", help="Run every example case with all four methods."
    )
    bench_parser.add_argument("--examples", type=Path, default=Path("examples"))
    bench_parser.add_argument("--out", type=Path, default=Path("results"))
    bench_parser.add_argument("--k", type=int, default=3)
    bench_parser.add_argument("--budget", type=int, default=1600)
    return parser


def _require_source_dir(parser: argparse.ArgumentParser, path: Path) -> None:
    if not path.exists():
        parser.error(f"source directory does not exist: {path}")
    if not path.is_dir():
        parser.error(f"source path is not a directory: {path}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "list":
        _require_source_dir(parser, args.path)
        try:
            index = build_index(args.path)
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
        print("ID\tNAME\tQUALIFIED\tLOCATION")
        functions = sorted(
            index.functions.values(),
            key=lambda function: (function.path, function.line, function.id),
        )
        for function in functions:
            print(
                f"{function.id}\t{function.name}\t{function.qualified}\t"
                f"{function.path}:{function.line}"
            )
        return 0

    if args.command == "query":
        _require_source_dir(parser, args.path)
        try:
            validate_limits(args.k, args.budget)
            index = build_index(args.path)
            target_id = index.resolve(args.selector)
            support_ids = list(
                retrieve(
                    index,
                    target_id,
                    args.issue,
                    args.method,
                    k=args.k,
                    budget=args.budget,
                )
            )
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
        print(
            format_query_markdown(
                index,
                target_id,
                args.issue,
                args.method,
                support_ids,
                k=args.k,
                budget=args.budget,
            ),
            end="",
        )
        return 0

    if args.command == "benchmark":
        try:
            result = run_benchmark(
                args.examples,
                args.out,
                k=args.k,
                budget=args.budget,
            )
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
        print(format_summary_table(result["summary"]))
        return 0

    parser.error(f"unknown command: {args.command}")


if __name__ == "__main__":
    raise SystemExit(main())
