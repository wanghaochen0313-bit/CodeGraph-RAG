"""Unit tests for retrieval baselines using in-memory stand-ins."""

from types import SimpleNamespace
import unittest

from codegraph.retrieval import retrieve


def make_function(function_id, code, *, path=None, line=1):
    return SimpleNamespace(
        id=function_id,
        name=function_id,
        qualified=function_id,
        code=code,
        path=path if path is not None else f"{function_id}.cpp",
        line=line,
    )


class StandInIndex:
    def __init__(self, functions, edges=None):
        self.functions = {function.id: function for function in functions}
        self.edges = {
            caller: set(callees)
            for caller, callees in (edges or {}).items()
        }


class RetrievalTests(unittest.TestCase):
    def test_target_control_returns_nothing_and_target_is_never_support(self):
        index = StandInIndex(
            [
                make_function("target", "needle", path="target.cpp"),
                make_function("helper", "needle", path="helper.cpp"),
            ],
            {"target": {"target", "helper"}, "helper": {"target"}},
        )

        self.assertEqual(
            retrieve(index, "target", "needle", "target", k=5, budget=1000),
            [],
        )
        for method in ("bm25", "graph", "hybrid"):
            with self.subTest(method=method):
                self.assertEqual(
                    retrieve(
                        index, "target", "needle", method, k=5, budget=1000
                    ),
                    ["helper"],
                )

    def test_bm25_splits_camel_case_and_snake_case_identifiers(self):
        index = StandInIndex(
            [
                make_function("target", "void main() {}", path="target.cpp"),
                make_function(
                    "camel", "int parseUserProfile() { return 1; }",
                    path="camel.cpp",
                ),
                make_function(
                    "snake", "int parse_user_profile() { return 1; }",
                    path="snake.cpp",
                ),
                make_function(
                    "unrelated", "int other() { return 0; }",
                    path="unrelated.cpp",
                ),
            ]
        )

        ranked = retrieve(
            index, "target", "user profile", "bm25", k=3, budget=1000
        )
        self.assertEqual(set(ranked), {"camel", "snake"})
        self.assertEqual(len(ranked), 2)

    def test_bm25_length_normalization_favors_the_shorter_match(self):
        index = StandInIndex(
            [
                make_function("target", "void control() {}", path="target.cpp"),
                make_function("short", "alpha beta", path="short.cpp"),
                make_function(
                    "long",
                    "alpha beta gamma delta epsilon zeta eta theta",
                    path="long.cpp",
                ),
            ]
        )

        ranked = retrieve(
            index, "target", "alpha", "bm25", k=2, budget=1000
        )
        self.assertEqual(ranked, ["short", "long"])

    def test_bm25_query_includes_target_source(self):
        index = StandInIndex(
            [
                make_function(
                    "target", "void emitMarker() { marker(); }",
                    path="target.cpp",
                ),
                make_function("closest", "common marker", path="z.cpp"),
                make_function("distant", "common other", path="a.cpp"),
            ]
        )

        ranked = retrieve(
            index, "target", "common", "bm25", k=2, budget=1000
        )
        self.assertEqual(ranked, ["closest", "distant"])

    def test_graph_skips_oversize_candidate_and_keeps_searching(self):
        index = StandInIndex(
            [
                make_function("target", "t", path="target.cpp"),
                make_function("big", "x" * 50, path="a.cpp"),
                make_function("small", "s" * 4, path="b.cpp"),
                make_function("deep", "d" * 4, path="c.cpp"),
            ],
            {
                "target": {"big"},
                "big": {"deep"},
                "small": {"target"},
            },
        )

        ranked = retrieve(index, "target", "", "graph", k=2, budget=8)
        self.assertEqual(ranked, ["small", "deep"])

    def test_graph_is_cycle_safe_and_breaks_ties_by_path_line_id(self):
        index = StandInIndex(
            [
                make_function("target", "target", path="src/z.cpp", line=99),
                make_function("caller", "caller", path="src/0.cpp", line=50),
                make_function(
                    "line_two", "line_two", path="src/a.cpp", line=2
                ),
                make_function(
                    "a_early", "a_early", path="src/a.cpp", line=10
                ),
                make_function("z_late", "z_late", path="src/a.cpp", line=10),
                make_function("path_b", "path_b", path="src/b.cpp", line=1),
                make_function("deep", "deep", path="src/0.cpp", line=1),
            ],
            {
                "target": {
                    "target",
                    "z_late",
                    "a_early",
                    "line_two",
                    "path_b",
                },
                "caller": {"target"},
                "a_early": {"deep"},
                "deep": {"caller"},
                "z_late": {"a_early", "target"},
                "line_two": {"line_two"},
            },
        )

        ranked = retrieve(index, "target", "", "graph", k=10, budget=1000)
        self.assertEqual(
            ranked,
            ["caller", "line_two", "a_early", "z_late", "path_b", "deep"],
        )

    def test_hybrid_uses_reciprocal_rank_fusion_of_both_rankings(self):
        index = StandInIndex(
            [
                make_function(
                    "target", "void needle() {}", path="target.cpp"
                ),
                make_function("alpha", "needle needle", path="a.cpp"),
                make_function("beta", "needle filler", path="b.cpp"),
                make_function("gamma", "omega", path="c.cpp"),
            ],
            {"target": {"beta"}, "beta": {"gamma"}},
        )

        self.assertEqual(
            retrieve(index, "target", "needle", "bm25", k=3, budget=1000),
            ["alpha", "beta"],
        )
        self.assertEqual(
            retrieve(index, "target", "needle", "graph", k=3, budget=1000),
            ["beta", "gamma"],
        )
        self.assertEqual(
            retrieve(index, "target", "needle", "hybrid", k=3, budget=1000),
            ["beta", "alpha", "gamma"],
        )

    def test_unknown_method_raises_value_error(self):
        index = StandInIndex([make_function("target", "x")])

        with self.assertRaises(ValueError):
            retrieve(index, "target", "", "dense")


if __name__ == "__main__":
    unittest.main()
