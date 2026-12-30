# CodeGraph-RAG

**Which C++ functions should a coding assistant see alongside the one it needs to change?** Given an existing function and a maintenance question, this project extracts related definitions using lexical search, a call graph or both. It produces a Markdown context you can inspect before using with a coding assistant.

[中文 README](README.zh-CN.md) · [中文快速上手](快速上手.md) · [Experiment design](docs/protocol.md) · [Case-level results](results/metrics.csv) · [Offline HTML report](results/report.html)

## Try it

On the prepared Windows machine, double-click **run_demo.cmd**. It uses the local virtual environment, repeats the benchmark and opens the offline report. Use `run_demo.cmd --no-open` to generate it without opening a browser.

For a fresh copy, run these PowerShell commands from the project root using Python 3.11+ (tested with 3.13):

```powershell
python -m venv .venv
$py = ".\.venv\Scripts\python.exe"
& $py -m pip install -r requirements.txt
& $py -m unittest discover -s tests -v
& $py -m codegraph benchmark
& $py -m codegraph.report
```

On Linux or macOS, create the environment with `python3 -m venv .venv` and use `.venv/bin/python` for the module commands. The retriever reads C++ files without compiling or executing them. The experiment runs offline after installation and needs no GPU or API key.

## One query


```powershell
$py = ".\.venv\Scripts\python.exe"
& $py -m codegraph list examples/shipping
& $py -m codegraph query examples/shipping total_price --issue "Which functions set the subtotal and the remote fee?" --method hybrid --k 3 --budget 1600
```

Open [the actual query output](results/example-query.md) and [shipping.cpp](examples/shipping/shipping.cpp) side by side. A pricing change starts at `total_price`, but the remote fee is set two calls away:

```text
total_price
├── subtotal_price
│   ├── billable_weight ── dim_weight
│   ├── remote_fee
│   └── pickup_fee
└── tax_amount
    ├── subtotal_price
    └── tax_rate
```

The query returns the definitions for `subtotal_price`, `tax_amount` and `remote_fee`, with source locations. Point `list` and `query` at a local source directory to inspect a different project. No labels are required for a single query.

## How it works

- [Index](codegraph/index.py) uses Tree-sitter C++ to extract free functions from sources and headers. It resolves unambiguous direct calls within namespace scopes, including across files. You can inspect IDs with the `list` command.
- [Retrieval](codegraph/retrieval.py) always retains the target. **BM25** searches source text using the issue and target, splitting camelCase and snake_case. **Graph** performs breadth-first search along both incoming and outgoing calls. Shorter paths rank first. **Hybrid** adds 1 / (60 + rank) for every list where a candidate appears, starting at rank 1. Ties use source path, line and ID.
- **Selection** takes up to k complete support functions in rank order, skipping candidates that no longer fit. The target, file labels and Markdown fences are outside the budget. Source characters are a proxy for size. Model token counts vary by tokenizer.
- [Evaluation](codegraph/bench.py) compares the selected functions with a fixed relevance set. The target-only control always has zero support hits. No LLM is called, and recall does not measure whether a generated patch works.

## What the pilot found

Three synthetic C++ projects contain 30 definitions and 28 directed call edges. The same 15 questions were evaluated at each setting. Each method gets the target and up to three extra functions. Values below are **mean Recall@3**.

| Support budget (characters) | BM25 | Call graph | Hybrid | Per-case data |
|---:|---:|---:|---:|---|
| 400 | **68.9%** | 60.0% | 67.8% | [CSV](results/400/metrics.csv) |
| 800 | 75.6% | 66.7% | **82.2%** | [CSV](results/800/metrics.csv) |
| 1,600 | 75.6% | 66.7% | **82.2%** | [CSV](results/metrics.csv) |

The largest selected context in the default run used 668 extra characters, so the 800 and 1,600 settings agree. At the default budget, BM25 found the first reference slightly earlier on average (MRR 0.867 vs. 0.856 for hybrid), while hybrid retrieved more of the labeled set. The small sample is illustrative.

Two cases worth inspecting in the [local report](results/report.html):

- **Library · daily_fee** — a change to the daily price affects three callers. Graph search and hybrid find all three. BM25 finds one.
- **Shipping · pickup_fee** — the useful analogies live in a disconnected express-pricing component. BM25 finds both. Graph search misses them, and fusion also ranks them below the cutoff.

Reproduce the tighter budgets in separate output directories:

```powershell
$py = ".\.venv\Scripts\python.exe"
& $py -m codegraph benchmark --budget 400 --out results/400
& $py -m codegraph benchmark --budget 800 --out results/800
```

## Scope and limitations

These are small synthetic tasks with hand-specified reference sets. The retriever sees an existing body, so names of callees may already be visible. Equivalent neighbors may swap ranks if source order changes. BM25 can favor questions that reuse identifier words. Test these trade-offs on new projects before drawing broader conclusions.

The parser handles a subset of C++. It does not perform full type resolution, macro expansion or dynamic dispatch. Avoid ambiguous overloads and use distinct short names in benchmark projects. For your own tasks, copy one project under `examples/` and write a UTF-8 `cases.json` array with a target, issue, gold support names and reason for each case. Keep references separate from the text sent to retrieval.

**Development note.** Codex and DeepSeek Harness collaborated on the implementation, synthetic cases and verification. The project tests code retrieval. It does not implement a trained language model or claim to reproduce a research paper.
