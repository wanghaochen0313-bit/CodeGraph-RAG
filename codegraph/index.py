"""Tree-sitter based C++ free-function index."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import tree_sitter_cpp
from tree_sitter import Language, Node, Parser

_SUFFIXES = {".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp", ".hxx"}
_SKIP_DIRS = {".git", ".venv", "build"}
_WRAPPERS = {"pointer_declarator", "reference_declarator", "parenthesized_declarator"}
_CONTAINERS = {
    "translation_unit", "declaration_list", "linkage_specification", "template_declaration",
    "preproc_if", "preproc_ifdef", "preproc_else", "preproc_elif", "preproc_elifdef",
}


@dataclass(frozen=True)
class Function:
    id: str
    name: str
    qualified: str
    code: str
    path: str
    line: int


@dataclass
class _Draft:
    path: str
    name: str
    qualified: str
    scope: tuple[str, ...]
    code: str
    line: int
    calls: list[tuple[tuple[str, ...], bool]]
    id: str = ""


class Index:
    def __init__(self, functions: dict[str, Function], edges: dict[str, set[str]]) -> None:
        self.functions = functions
        self.edges = edges

    def resolve(self, selector: str) -> str:
        """Resolve an exact ID or a unique qualified/short function name."""
        if selector in self.functions:
            return selector
        matches = [
            fid
            for fid, fn in self.functions.items()
            if selector in (fn.qualified, fn.name)
        ]
        if len(matches) == 1:
            return matches[0]
        if not matches:
            raise ValueError(f"unknown function: {selector!r}")
        raise ValueError(f"ambiguous function: {selector!r}")


def _text(node: Node) -> str:
    return (node.text or b"").decode("utf-8")


def _sources(root: Path) -> list[Path]:
    files: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        current = Path(dirpath)
        dirnames[:] = sorted(
            name
            for name in dirnames
            if name not in _SKIP_DIRS and not (current / name).is_symlink()
        )
        files.extend(
            current / name
            for name in filenames
            if Path(name).suffix.lower() in _SUFFIXES
            and not (current / name).is_symlink()
        )
    return sorted(files, key=lambda path: path.relative_to(root).as_posix())


def _namespace_parts(node: Node | None) -> tuple[str, ...]:
    if node is None:
        return ()
    if node.type in {"namespace_identifier", "identifier"}:
        return (_text(node),)
    return tuple(part for child in node.named_children for part in _namespace_parts(child))


def _function_name(node: Node) -> str | None:
    declarator = node.child_by_field_name("declarator")
    while declarator is not None and declarator.type != "function_declarator":
        if declarator.type not in _WRAPPERS:
            return None
        declarator = declarator.child_by_field_name("declarator")
    if declarator is None:
        return None
    name = declarator.child_by_field_name("declarator")
    return _text(name) if name is not None and name.type == "identifier" else None


def _callee_parts(node: Node | None) -> tuple[str, ...] | None:
    if node is None:
        return None
    if node.type in {"identifier", "namespace_identifier"}:
        return (_text(node),)
    if node.type == "template_function":
        return _callee_parts(node.child_by_field_name("name"))
    if node.type != "qualified_identifier":
        return None
    left_node = node.child_by_field_name("scope")
    right = _callee_parts(node.child_by_field_name("name"))
    if right is None:
        return None
    if left_node is None:
        return right
    left = _callee_parts(left_node)
    return None if left is None else left + right


def _calls(body: Node | None) -> list[tuple[tuple[str, ...], bool]]:
    if body is None:
        return []
    calls: list[tuple[tuple[str, ...], bool]] = []
    stack = [body]
    while stack:
        node = stack.pop()
        if node.type == "call_expression":
            function = node.child_by_field_name("function")
            parts = _callee_parts(function)
            if parts is not None:
                absolute = bool(
                    function.type == "qualified_identifier"
                    and _text(function).lstrip().startswith("::")
                )
                calls.append((parts, absolute))
        stack.extend(reversed(node.named_children))
    return calls


def _collect(node: Node, scope: tuple[str, ...], path: str, drafts: list[_Draft]) -> None:
    kind = node.type
    if kind == "function_definition":
        name = _function_name(node)
        if name is not None:
            drafts.append(
                _Draft(
                    path=path,
                    name=name,
                    qualified="::".join((*scope, name)),
                    scope=scope,
                    code=_text(node),
                    line=node.start_point.row + 1,
                    calls=_calls(node.child_by_field_name("body")),
                )
            )
        return
    if kind == "namespace_definition":
        nested = scope + _namespace_parts(node.child_by_field_name("name"))
        body = node.child_by_field_name("body")
        if body is not None:
            _collect(body, nested, path, drafts)
        return
    if kind in _CONTAINERS:
        for child in node.named_children:
            _collect(child, scope, path, drafts)


def _resolve_callee(
    scope: tuple[str, ...],
    parts: tuple[str, ...],
    absolute: bool,
    by_qualified: dict[str, list[str]],
) -> str | None:
    if absolute:
        candidates = ("::".join(parts),)
    else:
        candidates = tuple(
            "::".join((*scope[:depth], *parts))
            for depth in range(len(scope), -1, -1)
        )
    for candidate in candidates:
        matches = by_qualified.get(candidate)
        if matches:
            return matches[0] if len(matches) == 1 else None
    return None


def build_index(root: Path) -> Index:
    """Parse C++ files under *root* and build a deterministic call index."""
    root = Path(root)
    parser = Parser(Language(tree_sitter_cpp.language()))
    drafts: list[_Draft] = []
    for path in _sources(root):
        rel = path.relative_to(root).as_posix()
        text = path.read_bytes().decode("utf-8-sig", errors="replace")
        source = text.replace("\r\n", "\n").replace("\r", "\n").encode("utf-8")
        _collect(parser.parse(source).root_node, (), rel, drafts)

    counts: dict[tuple[str, str], int] = {}
    for draft in drafts:
        key = (draft.path, draft.qualified)
        counts[key] = counts.get(key, 0) + 1
        suffix = "" if counts[key] == 1 else f"#{counts[key]}"
        draft.id = f"{draft.path}::{draft.qualified}{suffix}"

    functions: dict[str, Function] = {}
    by_qualified: dict[str, list[str]] = {}
    for draft in drafts:
        functions[draft.id] = Function(
            id=draft.id,
            name=draft.name,
            qualified=draft.qualified,
            code=draft.code,
            path=draft.path,
            line=draft.line,
        )
        by_qualified.setdefault(draft.qualified, []).append(draft.id)

    edges: dict[str, set[str]] = {fid: set() for fid in functions}
    for draft in drafts:
        for parts, absolute in draft.calls:
            target = _resolve_callee(draft.scope, parts, absolute, by_qualified)
            if target is not None:
                edges[draft.id].add(target)
    return Index(functions, edges)
