"""Retrieval baselines for CodeGraph-RAG."""

from __future__ import annotations

from collections import Counter, deque
import math
import re
from typing import Any

_BM25_K1 = 1.5
_BM25_B = 0.75
_RRF_K = 60

_WORD_RE = re.compile(r"[A-Za-z0-9]+")
_CAMEL_RE = re.compile(
    r"[A-Z]+(?=[A-Z][a-z]|[0-9]|$)|[A-Z]?[a-z]+|[0-9]+"
)


def _words(text: str) -> list[str]:
    """Split snake_case and camelCase text into lowercase words."""
    words: list[str] = []
    for chunk in _WORD_RE.findall(text):
        words.extend(part.lower() for part in _CAMEL_RE.findall(chunk))
    return words


def _target(index: Any, selector: str) -> tuple[str, Any]:
    function = index.functions.get(selector)
    if function is not None:
        return selector, function

    resolve = getattr(index, "resolve", None)
    if callable(resolve):
        resolved = resolve(selector)
        function = index.functions.get(resolved)
        if function is not None:
            return resolved, function

    raise ValueError(f"unknown function: {selector!r}")


def _tie_key(function: Any) -> tuple[str, int, str]:
    return (function.path, function.line, function.id)


def _bm25_ranking(
    index: Any, target_key: str, target: Any, issue: str
) -> list[str]:
    documents: list[tuple[str, Counter[str]]] = []
    for function_id, function in index.functions.items():
        if function_id == target_key or function.id == target.id:
            continue
        documents.append((function_id, Counter(_words(function.code))))

    if not documents:
        return []

    total_length = sum(sum(counts.values()) for _, counts in documents)
    if total_length == 0:
        return []

    document_frequency: Counter[str] = Counter()
    for _, counts in documents:
        document_frequency.update(counts.keys())

    query_terms = sorted(set(_words(issue)) | set(_words(target.code)))
    if not query_terms:
        return []

    document_count = len(documents)
    average_length = total_length / document_count
    scored: list[tuple[str, float]] = []

    for function_id, counts in documents:
        length = sum(counts.values())
        normalization = _BM25_K1 * (
            1.0 - _BM25_B + _BM25_B * length / average_length
        )
        score = 0.0
        for term in query_terms:
            frequency = counts.get(term, 0)
            if frequency == 0:
                continue
            frequency_in_documents = document_frequency[term]
            idf = math.log(
                1.0
                + (document_count - frequency_in_documents + 0.5)
                / (frequency_in_documents + 0.5)
            )
            score += (
                idf
                * (frequency * (_BM25_K1 + 1.0))
                / (frequency + normalization)
            )
        if score > 0.0:
            scored.append((function_id, score))

    scored.sort(
        key=lambda item: (-item[1], *_tie_key(index.functions[item[0]]))
    )
    return [function_id for function_id, _ in scored]


def _graph_ranking(index: Any, target_key: str) -> list[str]:
    functions = index.functions
    edges = index.edges or {}
    callers: dict[str, set[str]] = {}

    for caller_id, callees in edges.items():
        if caller_id not in functions:
            continue
        for callee_id in callees:
            if callee_id in functions:
                callers.setdefault(callee_id, set()).add(caller_id)

    distances = {target_key: 0}
    queue = deque([target_key])

    while queue:
        current = queue.popleft()
        neighbors = set(edges.get(current, ())) | callers.get(current, set())
        fresh = [
            function_id
            for function_id in neighbors
            if function_id in functions and function_id not in distances
        ]
        fresh.sort(key=lambda function_id: _tie_key(functions[function_id]))
        for function_id in fresh:
            distances[function_id] = distances[current] + 1
            queue.append(function_id)

    ranked = [
        function_id
        for function_id in distances
        if function_id != target_key
    ]
    ranked.sort(
        key=lambda function_id: (
            distances[function_id],
            *_tie_key(functions[function_id]),
        )
    )
    return ranked


def _hybrid_ranking(
    index: Any, bm25_ids: list[str], graph_ids: list[str]
) -> list[str]:
    fused: dict[str, float] = {}
    for ranked_ids in (bm25_ids, graph_ids):
        for rank, function_id in enumerate(ranked_ids, start=1):
            fused[function_id] = fused.get(function_id, 0.0) + 1.0 / (
                _RRF_K + rank
            )

    ranked = list(fused)
    ranked.sort(
        key=lambda function_id: (
            -fused[function_id],
            *_tie_key(index.functions[function_id]),
        )
    )
    return ranked


def _select(
    index: Any,
    ranked_ids: list[str],
    target_key: str,
    target_id: str,
    k: int,
    budget: int,
) -> list[str]:
    if k <= 0:
        return []

    chosen: list[str] = []
    seen: set[str] = set()
    used = 0

    for function_id in ranked_ids:
        if len(chosen) >= k:
            break
        if function_id in seen or function_id == target_key:
            continue
        function = index.functions.get(function_id)
        if function is None or function.id == target_id:
            continue

        size = len(function.code)
        if used + size > budget:
            continue

        chosen.append(function_id)
        seen.add(function_id)
        used += size

    return chosen


def retrieve(
    idx: Any,
    target_id: str,
    issue: str,
    method: str,
    k: int = 3,
    budget: int = 1600,
) -> list[str]:
    """Return up to k other function IDs under the requested budget."""
    if method not in {"target", "bm25", "graph", "hybrid"}:
        raise ValueError(f"unknown retrieval method: {method!r}")

    target_key, target = _target(idx, target_id)
    if method == "target" or k <= 0:
        return []

    if method == "bm25":
        ranked = _bm25_ranking(idx, target_key, target, issue)
    elif method == "graph":
        ranked = _graph_ranking(idx, target_key)
    else:
        ranked = _hybrid_ranking(
            idx,
            _bm25_ranking(idx, target_key, target, issue),
            _graph_ranking(idx, target_key),
        )

    return _select(idx, ranked, target_key, target.id, k, budget)
