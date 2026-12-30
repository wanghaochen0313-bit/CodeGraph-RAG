# How to read the experiment

## Question

Given an existing C++ function and a maintenance request, which other functions would you put into the context of a code assistant?

We measure whether the selected snippets include the reference functions. All tasks are synthetic and use the original, visible target body. That makes calls in the body available for retrieval. The results do not measure whether an LLM would produce a successful patch.

## Evaluation plan

1. Index each example project separately. Never pass the reference list or its rationale to a retriever. Use all included tasks and keep their labels fixed before examining rankings.
2. Compare a target-only control with BM25 identifier search, bidirectional breadth-first search over the call graph, and reciprocal rank fusion of the two rankings.
3. Keep up to **three** complete support functions per request. Run first at a **1,600-character** cap, then at 800 and 400. A function that no longer fits is skipped. Count only the additional function bodies including signatures, without the target, issue, code fences or headings. Character counts depend on source formatting. They do not measure model tokens or cost.
4. Score every case independently, then take the arithmetic mean across cases. Compare the same cases between methods. Retain misses and partial hits.

## Measures

Let G be the nonempty set of reference functions, R the ranked support list and k the number of slots. Each candidate can appear at most once.

- **Precision@k** = number of hits divided by k. Empty slots count as misses. With only one labeled reference, the best possible Precision@3 is 1/3.
- **Recall@k** = number of hits divided by the number of references. Retrieving both helpers when two are required scores 1.
- **RR@k** = 1 divided by the one-based rank of the first hit, or 0 for no hit. **MRR@k** averages this score.
- **Extra characters** = sum of source lengths over R. Smaller snippets can make room for more evidence.

The target-only control inevitably scores zero for support retrieval. It would serve as the unchanged reference prompt for a future generation experiment.

## Relevance and bias

Cases reference callers, helpers, transitive dependencies and analogous functions. Labels are judgments about useful context, not an exhaustive set of all relevant code. Human reviewers may select other definitions. The same identifiers can appear in the task and code, and the graph depends on the current implementation. Treat a small difference as a reason to investigate individual tasks.

A stronger follow-up would use independently annotated maintenance requests from held-out projects, vary the order of equal-distance nodes and compare matched token budgets under a fixed tokenizer. A repair study would also require a fixed model, decoding settings and isolated tests on held-out patches.

## Provenance

Codex coordinated the interface, review and execution. DeepSeek Harness was assigned the implementation, unit tests and synthetic cases in separate work sessions. No user repositories or private datasets were needed. Review the generated code and record your own changes before describing personal contributions.
