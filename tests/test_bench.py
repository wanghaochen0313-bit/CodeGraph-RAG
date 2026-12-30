"""Integration tests for the benchmark and CLI using real temp C++ projects."""

from __future__ import annotations

import csv
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import Any

from codegraph.__main__ import main
from codegraph.bench import CSV_FIELDS, METHODS, run_benchmark, validate_limits
from codegraph.index import build_index
from codegraph.retrieval import retrieve

SOURCE = """\
int normalize(int value) {
    return value < 0 ? -value : value;
}

int checksum(int value) {
    return normalize(value) ^ 0x5A;
}

int parse_packet(int value) {
    return checksum(value) + 1;
}

int format_report(int value) {
    return normalize(value) * 2;
}

int render_report(int value) {
    return format_report(value) + 7;
}

int unrelated(int value) {
    return value - 3;
}
"""

CASES = [
    {
        "target": "parse_packet",
        "issue": "checksum validation fails: the packet checksum must be checked before parsing.",
        "gold": ["checksum"],
        "reason": "parse_packet directly calls checksum.",
    },
    {
        "target": "render_report",
        "issue": "format_report output is wrong when render_report formats the report.",
        "gold": ["format_report"],
        "reason": "render_report directly calls format_report.",
    },
]

AMBIGUOUS_SOURCE = """\
namespace alpha {
int work(int value) {
    return value + 1;
}
}

namespace beta {
int work(int value) {
    return value + 2;
}
}

int use_work(int value) {
    return alpha::work(value);
}
"""


def write_cases(project: Path, cases: Any) -> None:
    (project / "cases.json").write_text(
        json.dumps(cases, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def write_project(examples: Path, name: str, source: str, cases: Any) -> Path:
    project = examples / name
    (project / "src").mkdir(parents=True)
    (project / "src" / "packet.cpp").write_text(source, encoding="utf-8")
    write_cases(project, cases)
    return project


class BenchIntegrationTests(unittest.TestCase):
    def test_benchmark_scores_chars_and_outputs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            examples = base / "examples"
            project = write_project(examples, "shipping", SOURCE, CASES)
            out = base / "nested" / "results"

            result = run_benchmark(examples, out, k=3, budget=1600)

            self.assertEqual(result["k"], 3)
            self.assertEqual(result["budget"], 1600)
            expected_pairs = [
                (case["target"], method)
                for case in CASES
                for method in METHODS
            ]
            rows = result["rows"]
            self.assertEqual(
                [(row["target"], row["method"]) for row in rows],
                expected_pairs,
            )
            self.assertEqual(len(rows), 8)

            index = build_index(project)
            by_name = {
                function.name: function for function in index.functions.values()
            }
            self.assertEqual(len(by_name), len(index.functions))
            cases_by_target = {case["target"]: case for case in CASES}
            expected_row_keys = [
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
            ]

            for row in rows:
                self.assertEqual(list(row), expected_row_keys)
                case = cases_by_target[row["target"]]
                self.assertEqual(row["project"], "shipping")
                self.assertEqual(row["issue"], case["issue"])
                self.assertEqual(row["reason"], case["reason"])
                self.assertEqual(row["gold"], case["gold"])
                self.assertNotIn(row["target"], row["retrieved"])
                self.assertEqual(
                    len(row["retrieved"]), len(set(row["retrieved"]))
                )
                self.assertLessEqual(len(row["retrieved"]), 3)

                target_id = index.resolve(row["target"])
                gold_ids = [index.resolve(name) for name in row["gold"]]
                retrieved_ids = [index.resolve(name) for name in row["retrieved"]]
                self.assertNotIn(target_id, retrieved_ids)
                hits = sum(
                    1 for function_id in retrieved_ids if function_id in gold_ids
                )
                first_rank = next(
                    (
                        rank
                        for rank, function_id in enumerate(retrieved_ids, start=1)
                        if function_id in gold_ids
                    ),
                    None,
                )
                expected_chars = sum(
                    len(by_name[name].code) for name in row["retrieved"]
                )
                self.assertEqual(row["chars"], expected_chars)
                self.assertLessEqual(row["chars"], 1600)
                self.assertEqual(row["precision"], hits / 3)
                self.assertEqual(row["recall"], hits / len(gold_ids))
                self.assertEqual(
                    row["rr"],
                    0.0 if first_rank is None else 1 / first_rank,
                )

                if row["method"] == "target":
                    self.assertEqual(row["retrieved"], [])
                    self.assertEqual(row["precision"], 0.0)
                    self.assertEqual(row["recall"], 0.0)
                    self.assertEqual(row["rr"], 0.0)
                else:
                    self.assertEqual(hits, 1)
                    self.assertEqual(row["precision"], 1 / 3)
                    self.assertEqual(row["recall"], 1.0)
                    self.assertGreater(row["rr"], 0.0)

            expected_summary = []
            for method in METHODS:
                selected = [row for row in rows if row["method"] == method]
                expected_summary.append(
                    {
                        "method": method,
                        "precision": sum(row["precision"] for row in selected)
                        / len(selected),
                        "recall": sum(row["recall"] for row in selected)
                        / len(selected),
                        "rr": sum(row["rr"] for row in selected) / len(selected),
                        "chars": sum(row["chars"] for row in selected)
                        / len(selected),
                    }
                )
            self.assertEqual(result["summary"], expected_summary)

            self.assertEqual(
                sorted(path.name for path in out.iterdir()),
                ["benchmark.json", "metrics.csv"],
            )
            self.assertEqual(
                json.loads((out / "benchmark.json").read_text(encoding="utf-8")),
                result,
            )
            with (out / "metrics.csv").open(
                encoding="utf-8", newline=""
            ) as handle:
                reader = csv.DictReader(handle)
                self.assertEqual(reader.fieldnames, list(CSV_FIELDS))
                csv_rows = list(reader)
            self.assertEqual(len(csv_rows), len(rows))
            for csv_row, row in zip(csv_rows, rows):
                self.assertEqual(csv_row["project"], row["project"])
                self.assertEqual(csv_row["target"], row["target"])
                self.assertEqual(csv_row["issue"], row["issue"])
                self.assertEqual(csv_row["reason"], row["reason"])
                self.assertEqual(json.loads(csv_row["gold"]), row["gold"])
                self.assertEqual(csv_row["method"], row["method"])
                self.assertEqual(
                    json.loads(csv_row["retrieved"]), row["retrieved"]
                )
                self.assertEqual(int(csv_row["chars"]), row["chars"])
                self.assertEqual(
                    float(csv_row["precision"]), row["precision"]
                )
                self.assertEqual(float(csv_row["recall"]), row["recall"])
                self.assertEqual(float(csv_row["rr"]), row["rr"])

            stdout = io.StringIO()
            with redirect_stdout(stdout):
                status = main(
                    [
                        "benchmark",
                        "--examples",
                        str(examples),
                        "--out",
                        str(out),
                        "--k",
                        "3",
                        "--budget",
                        "1600",
                    ]
                )
            self.assertEqual(status, 0)
            table = stdout.getvalue()
            for heading in ("method", "P@k", "Recall", "MRR", "Chars"):
                self.assertIn(heading, table)
            for item in result["summary"]:
                self.assertIn(f"{item['precision']:.3f}", table)
                self.assertIn(f"{item['recall']:.3f}", table)
                self.assertIn(f"{item['rr']:.3f}", table)
                self.assertIn(f"{item['chars']:.1f}", table)
            self.assertNotIn("0.3333333333333333", table)
            for method in METHODS:
                self.assertIn(method, table)
            self.assertEqual(
                (out / "benchmark.json").read_text(encoding="utf-8"),
                json.dumps(result, ensure_ascii=False, indent=2) + "\n",
            )

    def test_cli_list_query_and_selector_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "ambiguous"
            project.mkdir()
            (project / "sample.cpp").write_text(
                AMBIGUOUS_SOURCE, encoding="utf-8"
            )
            index = build_index(project)

            for selector in ("missing", "work"):
                with self.assertRaises(ValueError):
                    index.resolve(selector)

            listed = io.StringIO()
            with redirect_stdout(listed):
                status = main(["list", str(project)])
            self.assertEqual(status, 0)
            for function in index.functions.values():
                self.assertIn(function.id, listed.getvalue())
                self.assertIn(function.qualified, listed.getvalue())
                self.assertIn(
                    f"{function.path}:{function.line}", listed.getvalue()
                )

            alpha = next(
                function
                for function in index.functions.values()
                if function.qualified == "alpha::work"
            )

            for selector in ("missing", "work"):
                stderr = io.StringIO()
                with redirect_stderr(stderr), self.assertRaises(
                    SystemExit
                ) as caught:
                    main(
                        [
                            "query",
                            str(project),
                            selector,
                            "--issue",
                            "anything",
                        ]
                    )
                self.assertEqual(caught.exception.code, 2)
                self.assertTrue(stderr.getvalue().strip())

            missing = project / "does_not_exist"
            for argv in (
                ["list", str(missing)],
                ["query", str(missing), "alpha::work", "--issue", "x"],
            ):
                stderr = io.StringIO()
                with redirect_stderr(stderr), self.assertRaises(
                    SystemExit
                ) as caught:
                    main(argv)
                self.assertEqual(caught.exception.code, 2)
                self.assertIn("does not exist", stderr.getvalue())

            for flag, value in (("--k", "0"), ("--budget", "-1")):
                stderr = io.StringIO()
                with redirect_stderr(stderr), self.assertRaises(
                    SystemExit
                ) as caught:
                    main(
                        [
                            "query",
                            str(project),
                            "alpha::work",
                            "--issue",
                            "x",
                            flag,
                            value,
                        ]
                    )
                self.assertEqual(caught.exception.code, 2)

            stdout = io.StringIO()
            with redirect_stdout(stdout):
                status = main(
                    [
                        "query",
                        str(project),
                        "alpha::work",
                        "--issue",
                        "alpha work",
                        "--method",
                        "target",
                        "--k",
                        "2",
                        "--budget",
                        "100",
                    ]
                )
            self.assertEqual(status, 0)
            target_text = stdout.getvalue()
            self.assertTrue(target_text.startswith("# CodeGraph-RAG Query\n"))
            self.assertIn("**Issue:** alpha work", target_text)
            self.assertIn("## Target", target_text)
            self.assertIn(f"### `{alpha.qualified}`", target_text)
            self.assertIn(
                f"- **Location:** `{alpha.path}:{alpha.line}`", target_text
            )
            self.assertIn(alpha.code, target_text)
            self.assertIn("No supporting snippets.", target_text)

            issue = "alpha work helper"
            target_id = index.resolve("alpha::work")
            supports = retrieve(
                index, target_id, issue, "bm25", k=2, budget=1600
            )
            self.assertNotIn(target_id, supports)
            stdout = io.StringIO()
            with redirect_stdout(stdout):
                status = main(
                    [
                        "query",
                        str(project),
                        "alpha::work",
                        "--issue",
                        issue,
                        "--method",
                        "bm25",
                        "--k",
                        "2",
                        "--budget",
                        "1600",
                    ]
                )
            self.assertEqual(status, 0)
            support_text = stdout.getvalue()
            self.assertIn("## Ranked support", support_text)
            if supports:
                positions = []
                for rank, function_id in enumerate(supports, start=1):
                    function = index.functions[function_id]
                    heading = f"### {rank}. `{function.qualified}`"
                    self.assertIn(heading, support_text)
                    self.assertIn(
                        f"- **Location:** `{function.path}:{function.line}`",
                        support_text,
                    )
                    positions.append(support_text.index(heading))
                self.assertEqual(positions, sorted(positions))
            else:
                self.assertIn("No supporting snippets.", support_text)

    def test_empty_benchmark_rejected_before_writing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            examples = base / "examples"
            project = examples / "empty"
            project.mkdir(parents=True)
            write_cases(project, [])
            out = base / "results"

            with self.assertRaisesRegex(ValueError, "no benchmark cases"):
                run_benchmark(examples, out, k=1, budget=100)
            self.assertFalse(out.exists())

            no_cases = base / "no_cases"
            no_cases.mkdir()
            with self.assertRaisesRegex(ValueError, "no benchmark cases"):
                run_benchmark(no_cases, out, k=1, budget=100)
            self.assertFalse(out.exists())

    def test_limits_and_case_validation(self) -> None:
        validate_limits(1, 0)
        for k, budget in ((0, 10), (-1, 10), (1, -1)):
            with self.assertRaises(ValueError):
                validate_limits(k, budget)

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            examples = base / "examples"
            project = examples / "pkg"
            project.mkdir(parents=True)
            (project / "sample.cpp").write_text(
                "int helper(int x) { return x + 1; }\n"
                "int compute(int x) { return helper(x); }\n",
                encoding="utf-8",
            )
            out = base / "results"
            for k, budget in ((0, 10), (1, -1)):
                with self.assertRaises(ValueError):
                    run_benchmark(examples, out, k=k, budget=budget)
            self.assertFalse(out.exists())

            valid = {
                "target": "compute",
                "issue": "helper is called by compute",
                "reason": "compute directly calls helper.",
                "gold": ["helper"],
            }
            invalid_cases = [
                {**valid, "gold": []},
                {**valid, "gold": ["helper", "helper"]},
                {**valid, "gold": ["compute"]},
                {**valid, "gold": ["missing"]},
                {**valid, "target": "missing"},
            ]
            for case in invalid_cases:
                write_cases(project, [case])
                with self.assertRaises(ValueError):
                    run_benchmark(examples, out, k=1, budget=100)
            self.assertFalse(out.exists())


if __name__ == "__main__":
    unittest.main()
