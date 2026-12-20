"""Checked rule rows for the LLM-* families, split from rule_rows.py to stay under target."""

from __future__ import annotations

from topdown.core.rule_model import ALL_LANGUAGES, RuleRow

LLM_CORE_ROWS: tuple[RuleRow, ...] = (
    RuleRow(
        "LLM-02/empty-catch",
        "block",
        "partial",
        "Exception handler that swallows the error without acting on it.",
        scope="catch handlers in Python, TS/JS and Swift; no Rust, Go, C or Zig detector",
        languages=("python", "typescript", "tsx", "javascript", "swift"),
    ),
    RuleRow(
        "LLM-02/panic-unwrap",
        "warn",
        "checked",
        "Rust .unwrap() outside tests; Swift try!, force-unwrap ! and forced cast as! outside "
        "tests (an all-literal call operand is a static invariant).",
        languages=("rust", "swift"),
    ),
    RuleRow(
        "LLM-02/default-fallback",
        "warn",
        "checked",
        "Result error swallowed by default fallback: Rust .unwrap_or_default()/.unwrap_or(..) on "
        "Result (not Option), Swift try?, typed-sentinel catch-all, or Rust `Err(_) => <val>`.",
        languages=("rust", "swift", "python", "typescript", "tsx", "javascript"),
    ),
    RuleRow(
        "LLM-02/discarded-error",
        "warn",
        "checked",
        "Fallible result thrown away: Rust let _ = <Result>, <Result>.ok(); and Err(_) => {}, "
        "if let Err(_) = … {}, "
        "Go _ = f() where f returns error, Zig catch {}. Outside tests. An empty catch around "
        "one best-effort cleanup call (rm, unlink, close, removeItem) is also reported here.",
        languages=("rust", "go", "zig", "python", "typescript", "tsx", "javascript", "swift"),
    ),
    RuleRow(
        "LLM-02/quiet-fallback",
        "warn",
        "checked",
        "Catch or except handler of any exception type whose body only logs (logger.*, logging.*, "
        "log.*, console.*, print) and then continues: an optional trailing pass, continue, bare "
        "return or literal return. A handler that empty-catch or default-fallback already reports "
        "is not reported again.",
        languages=("python", "typescript", "tsx", "javascript", "swift"),
    ),
    RuleRow(
        "LLM-03/vague-name",
        "warn",
        "checked",
        "Generic binding name (data, info, item, temp, result, handler). Loop-head and "
        "type-matching names are exempt; others are flagged only in a scope past 15 code lines.",
        languages=ALL_LANGUAGES,
    ),
    RuleRow(
        "LLM-03/single-char",
        "warn",
        "checked",
        "One-letter name; loop i, j, k pass if allow_loop_index_names is true (default false).",
        languages=ALL_LANGUAGES,
    ),
    RuleRow(
        "LLM-05/gaming-name",
        "block",
        "checked",
        "Function named like a mechanical split (_part2, _helper).",
        languages=ALL_LANGUAGES,
    ),
    RuleRow(
        "LLM-05/line-packing",
        "warn",
        "checked",
        "Several statements or inline conditionals packed onto one line.",
        languages=ALL_LANGUAGES,
    ),
    RuleRow(
        "LLM-06/unlinked-todo",
        "warn",
        "checked",
        "Debt-marker comment without a real issue reference.",
        languages=ALL_LANGUAGES,
    ),
    RuleRow(
        "LLM-06/dead-private",
        "block",
        "partial",
        "Private top-level function that nothing in its module references. Python module-level "
        "`_name` is a warn, since a sibling module may import it.",
        scope="unused private functions in one file; Rust files with `mod x;` skipped",
        # Python `_name` findings are review candidates; this flag demotes them to warn only.
        demote_review_candidates=True,
        languages=("python", "typescript", "tsx", "javascript", "rust", "swift"),
    ),
    RuleRow(
        "LLM-07/test-branching",
        "block",
        "checked",
        "Test-runner branching inside production runtime code.",
        languages=("python", "typescript", "tsx", "javascript", "rust"),
    ),
    RuleRow(
        "LLM-08/duplicate-leaf",
        "block",
        "partial",
        "Non-entry leaf of 6+ lines whose skeleton matches an earlier one.",
        scope="same file, leaf functions and methods, exact shape",
        languages=ALL_LANGUAGES,
    ),
)

LLM_DEAD_PARAM_ROW = RuleRow(
    "LLM-06/dead-param",
    "warn",
    "partial",
    "Named parameter its function body never reads. Discards, bare statements and `del` do "
    "not count as reads; `_`-prefixed names, receivers, imposed signatures, methods of a class "
    "with a base, decorated functions and stub bodies are exempt. "
    "A TypeScript constructor parameter with `private`, `public`, `protected`, `readonly` or "
    "`override` is a field (a parameter property), not a dead param. "
    "A Swift parameter that three or more sibling handlers declare identically at the same "
    "position (a callback family) is exempt.",
    scope="unread params of one function body; signature-fixed functions exempt",
    demote_review_candidates=True,
    languages=("python", "typescript", "tsx", "javascript", "rust", "swift"),
)

LLM_TAIL_ROWS: tuple[RuleRow, ...] = (
    RuleRow(
        "LLM-08/duplicate-function",
        "warn",
        "partial",
        "Function of 6+ statements whose alpha-renamed shape matches one in another file; "
        "check and stop only, never the per-edit hook.",
        scope="cross-file, functions and methods, exact shape; project calls stay named",
        languages=ALL_LANGUAGES,
    ),
    RuleRow(
        "LLM-01/trampoline",
        "warn",
        "checked",
        "Function whose body only forwards its own parameters to one callee.",
        languages=ALL_LANGUAGES,
    ),
    RuleRow(
        "LLM-01/single-use-tiny",
        "warn",
        "checked",
        "Private fragment of at most three code lines with one same-file caller; fold it back.",
        languages=("python", "typescript", "tsx", "javascript", "rust", "go", "swift"),
    ),
    RuleRow(
        "LLM-09/vague-name",
        "off",
        "checked",
        "Opt-in: function or method whose name is a generic placeholder "
        "(do_stuff, process_data, helper).",
        languages=ALL_LANGUAGES,
    ),
    RuleRow(
        "LLM-09/restating-comment",
        "off",
        "checked",
        "Opt-in: isolated single-line comment above a function or return that only repeats "
        "its own words.",
        languages=ALL_LANGUAGES,
    ),
    RuleRow(
        "LLM-09/dead-branch",
        "off",
        "checked",
        "Opt-in: trivial constant false branch or redundant constant true branch without "
        "elif/else.",
        languages=ALL_LANGUAGES,
    ),
)
