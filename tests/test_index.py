from __future__ import annotations

import os
from pathlib import Path
import tempfile
import unittest

from codegraph.index import build_index


def write(root: Path, rel: str, text: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))


class IndexTests(unittest.TestCase):
    def test_cross_file_calls_namespaces_and_crlf(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            math = "\r\n".join(
                [
                    "namespace math {",
                    "int add(int a, int b) {",
                    "    return a + b;",
                    "}",
                    "}",
                ]
            ) + "\r\n"
            write(root, "src/math.cpp", math)
            write(
                root,
                "src/main.cpp",
                """\
namespace math {
int twice(int x) {
    return add(x, x);
}
}
int main() {
    return math::twice(3);
}
""",
            )

            idx = build_index(root)
            add = idx.resolve("math::add")
            twice = idx.resolve("math::twice")
            main = idx.resolve("main")

            self.assertEqual(len(idx.functions), 3)
            self.assertEqual(idx.resolve("add"), add)
            self.assertEqual(idx.resolve("twice"), twice)
            self.assertEqual(idx.resolve("main"), main)
            self.assertEqual(idx.functions[add].id, add)
            self.assertEqual(idx.functions[add].name, "add")
            self.assertEqual(idx.functions[add].qualified, "math::add")
            self.assertEqual(idx.functions[add].path, "src/math.cpp")
            self.assertEqual(idx.functions[add].line, 2)
            self.assertEqual(
                idx.functions[add].code,
                "int add(int a, int b) {\n    return a + b;\n}",
            )
            self.assertNotIn("\r", idx.functions[add].code)
            self.assertEqual(idx.edges[main], {twice})
            self.assertEqual(idx.edges[twice], {add})
            self.assertEqual(idx.edges[add], set())
            self.assertEqual(set(idx.edges), set(idx.functions))

            again = build_index(root)
            self.assertEqual(again.functions, idx.functions)
            self.assertEqual(again.edges, idx.edges)

    def test_enclosing_scope_and_qualified_calls(self) -> None:
        source = """\
int pick() { return 0; }
namespace outer {
int pick() { return 1; }
namespace inner {
int pick() { return 2; }
int call_inner() { return pick(); }
}
namespace util {
int calc() { return 3; }
}
int call_util() { return util::calc(); }
int call_outer() { return pick(); }
}
namespace util {
int calc() { return 4; }
}
int call_global() { return pick(); }
int call_absolute() { return ::outer::inner::pick(); }
"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root, "scopes.cpp", source)

            idx = build_index(root)
            inner_pick = idx.resolve("outer::inner::pick")
            outer_pick = idx.resolve("outer::pick")
            global_pick = next(
                fid
                for fid, fn in idx.functions.items()
                if fn.qualified == "pick" and fn.path == "scopes.cpp"
            )
            self.assertEqual(
                idx.edges[idx.resolve("outer::inner::call_inner")], {inner_pick}
            )
            self.assertEqual(idx.edges[idx.resolve("outer::call_outer")], {outer_pick})
            self.assertEqual(idx.edges[idx.resolve("call_global")], {global_pick})
            self.assertEqual(idx.edges[idx.resolve("call_absolute")], {inner_pick})
            self.assertEqual(
                idx.edges[idx.resolve("outer::call_util")],
                {idx.resolve("outer::util::calc")},
            )
            self.assertNotEqual(
                idx.resolve("util::calc"), idx.resolve("outer::util::calc")
            )
            with self.assertRaises(ValueError):
                idx.resolve("pick")
            with self.assertRaises(ValueError):
                idx.resolve("missing")

    def test_comments_and_strings_are_ignored(self) -> None:
        source = """\
int real() { return 1; }
int other() { return 2; }
/* int fake() { return 0; } */
int caller() {
    // fake();
    const char* one = "fake() and other()";
    const char* two = R"tag(real(); fake())tag";
    (void)one;
    (void)two;
    return real();
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root, "lex.cpp", source)

            idx = build_index(root)
            self.assertEqual(
                {fn.name for fn in idx.functions.values()},
                {"real", "other", "caller"},
            )
            self.assertEqual(idx.edges[idx.resolve("caller")], {idx.resolve("real")})
            self.assertEqual(idx.edges[idx.resolve("other")], set())
            with self.assertRaises(ValueError):
                idx.resolve("fake")

    def test_overloads_and_duplicate_names_are_not_conflated(self) -> None:
        source = """\
int combine(int x) { return x; }
int combine(int x, int y) { return x + y; }
int call_ambiguous() { return combine(1); }

int shadowed(int x) { return x; }
namespace local {
int shadowed(int x) { return x + 10; }
int shadowed(int x, int y) { return x + y; }
int call_shadowed() { return shadowed(1); }
}
int call_outer() { return shadowed(1); }

namespace a { int same(int x) { return x; } }
namespace b { int same(int x) { return x; } }
"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root, "dup.cpp", source)

            idx = build_index(root)
            combines = [
                fn for fn in idx.functions.values() if fn.qualified == "combine"
            ]
            self.assertEqual(len(combines), 2)
            self.assertEqual(len({fn.id for fn in combines}), 2)
            self.assertEqual({fn.line for fn in combines}, {1, 2})
            with self.assertRaises(ValueError):
                idx.resolve("combine")
            for fn in combines:
                self.assertEqual(idx.resolve(fn.id), fn.id)
            self.assertEqual(idx.edges[idx.resolve("call_ambiguous")], set())

            self.assertEqual(idx.edges[idx.resolve("local::call_shadowed")], set())
            global_shadowed = next(
                fn for fn in idx.functions.values() if fn.qualified == "shadowed"
            )
            self.assertEqual(
                idx.edges[idx.resolve("call_outer")], {global_shadowed.id}
            )

            same_a = idx.resolve("a::same")
            same_b = idx.resolve("b::same")
            self.assertNotEqual(same_a, same_b)
            with self.assertRaises(ValueError):
                idx.resolve("same")
            self.assertEqual(idx.functions[same_a].qualified, "a::same")
            self.assertEqual(idx.functions[same_b].qualified, "b::same")

    def test_member_calls_and_member_definitions_are_skipped(self) -> None:
        source = """\
int run() { return 0; }
int helper() { return 1; }
struct Box {
    int helper() const;
    static int run();
};
int Box::helper() const { return 2; }
int Box::run() { return 3; }
int caller(Box& box) {
    box.helper();
    box.run();
    Box::run();
    return helper();
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root, "members.cpp", source)

            idx = build_index(root)
            self.assertEqual(
                {fn.name for fn in idx.functions.values()},
                {"run", "helper", "caller"},
            )
            self.assertFalse(
                any("Box" in fn.qualified for fn in idx.functions.values())
            )
            self.assertEqual(idx.edges[idx.resolve("caller")], {idx.resolve("helper")})
            self.assertEqual(idx.edges[idx.resolve("run")], set())
            self.assertEqual(idx.edges[idx.resolve("helper")], set())

    def test_skips_ignored_directories_and_symlinks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root, "src/keep.cpp", "int keep() { return 0; }\n")
            for folder in (".git", ".venv", "build", "src/build"):
                write(root, f"{folder}/ghost.cpp", "int ghost() { return 0; }\n")
            try:
                os.symlink(root / "src" / "keep.cpp", root / "src" / "linked.cpp")
            except (OSError, NotImplementedError):
                pass

            idx = build_index(root)
            self.assertEqual([fn.name for fn in idx.functions.values()], ["keep"])
            self.assertEqual(idx.functions[idx.resolve("keep")].path, "src/keep.cpp")
            with self.assertRaises(ValueError):
                idx.resolve("ghost")


if __name__ == "__main__":
    unittest.main()
