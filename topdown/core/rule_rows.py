"""Checked rule rows: every row with a checker. The registry and config derive from these.

Taught rows (no checker) live in rule_taught.py. The row record is in rule_model.py.
"""

from __future__ import annotations

from topdown.core.rule_model import (
    ALL_LANGUAGES,
    ANNOTATED_LANGUAGES,
    TYPE_LANGUAGES,
    TYPED_LANGUAGES,
    RuleRow,
)
from topdown.core.rule_rows_llm import LLM_CORE_ROWS, LLM_DEAD_PARAM_ROW, LLM_TAIL_ROWS
from topdown.core.rule_rows_tags import TAG_ROWS

CHECKED_ROWS: tuple[RuleRow, ...] = (
    RuleRow(
        "CANON-01/order",
        "block",
        "checked",
        "Callee on the wrong side of its caller for the project's order (default: callers first).",
        languages=ALL_LANGUAGES,
    ),
    RuleRow(
        "CANON-01/tier-tag",
        "block",
        "checked",
        "Written [entry] (or legacy [L0]) tag outside the outer layer or over depth 3.",
        languages=ALL_LANGUAGES,
    ),
    *TAG_ROWS,
    RuleRow(
        "CANON-01/call-depth",
        "block",
        "checked",
        "Call chain deeper than 3 business hops plus one leaf, counted per file (or per type); "
        "[entry] (or legacy [L0]) never exempts call depth.",
        languages=ALL_LANGUAGES,
    ),
    RuleRow(
        "CANON-01/fn-lines",
        "block",
        "checked",
        "Body lines over function_lines (tests: test_function_lines); split by domain name only.",
        languages=ALL_LANGUAGES,
    ),
    RuleRow(
        "CANON-01/fn-target",
        "warn",
        "checked",
        "Function body code lines over the function_lines target; warn only, never promoted.",
        promotable=False,
        languages=ALL_LANGUAGES,
    ),
    RuleRow(
        "CANON-01/file-target",
        "warn",
        "checked",
        "Module code lines over the file_lines target; warn only, never promoted.",
        promotable=False,
        languages=ALL_LANGUAGES,
    ),
    RuleRow(
        "CANON-01/file-lines",
        "warn",
        "checked",
        "Module code lines over the file_lines max; split by responsibility.",
        languages=ALL_LANGUAGES,
    ),
    RuleRow(
        "CANON-01/type-lines",
        "block",
        "checked",
        "Type code lines (declaration plus same-file extensions/impls) over the type_lines max.",
        languages=TYPE_LANGUAGES,
    ),
    RuleRow(
        "CANON-01/type-target",
        "warn",
        "partial",
        "Type code lines over the type_lines target; warn only, never promoted.",
        scope="provisional numbers; Python/TS/Swift/Rust",
        promotable=False,
        languages=TYPE_LANGUAGES,
    ),
    RuleRow(
        "CANON-02/io-import",
        "block",
        "checked",
        "Pure-core file imports an I/O module.",
        languages=ALL_LANGUAGES,
    ),
    RuleRow(
        "CANON-02/shell-import",
        "block",
        "checked",
        "Pure-core file imports a module from a shell directory.",
        languages=ALL_LANGUAGES,
    ),
    RuleRow(
        "CANON-02/unmapped-dir",
        "block",
        "checked",
        "File sits under a directory that no boundary list mentions.",
        languages=ALL_LANGUAGES,
    ),
    RuleRow(
        "CANON-02/layer-import",
        "warn",
        "partial",
        "Import against a `layers` order or `[[boundaries.forbid]]` edge written in topdown.toml; "
        "runs only in `topdown check .`/`--changed`; not hooks, Stop, single-file check, audit.",
        scope="resolved local imports only; Swift needs folder named after module; no C or Zig",
        languages=TYPED_LANGUAGES,
    ),
    RuleRow(
        "CANON-03/arity",
        "block",
        "checked",
        "Function has more positional or total parameters than the maximum.",
        # Ruling A (Task 0.14): every finding is structural except Swift initializers.
        demote_review_candidates=True,
        languages=ALL_LANGUAGES,
    ),
    RuleRow(
        "CANON-03/state-candidate",
        "warn",
        "checked",
        "Parallel lifecycle booleans that should be one explicit state.",
        languages=("python", "typescript", "tsx", "javascript", "rust", "swift", "go"),
    ),
    RuleRow(
        "CANON-03/tuple-width",
        "block",
        "checked",
        "Anonymous tuple wider than 3 elements.",
        languages=TYPED_LANGUAGES,
    ),
    RuleRow(
        "CANON-03/generic-depth",
        "warn",
        "checked",
        "Inline generic nested deeper than 3 levels.",
        languages=TYPED_LANGUAGES,
    ),
    RuleRow(
        "CANON-03/type-laundering",
        "block",
        "checked",
        "Chained casts through unknown or any (x as unknown as T, <T><any>x). "
        "TypeScript and TSX only.",
        # Ruling H6 (Task 0.31): a cast whose target is a type parameter of an enclosing function or
        # class is a review-candidate and warns; a concrete target stays structural and blocks.
        demote_review_candidates=True,
        # Only the TS/TSX cast detector exists (canon03_types.py); no other language has one.
        languages=("typescript", "tsx"),
    ),
    RuleRow(
        "CANON-03/escape-bag",
        "block",
        "checked",
        "Untyped map or wildcard type (Any, any, interface{}, [String: Any]) in a parameter or "
        "return annotation, or a stored property/field type (Swift, Rust; same-file aliases "
        "resolved). Type erasure only: typed sums such as serde_json::Value are not "
        "flagged, and signatures a supertype imposes are exempt.",
        languages=ANNOTATED_LANGUAGES,
        # Ruling P3 (Task 0.29): a signature whose supertype cannot be resolved in this file is a
        # review-candidate and warns; every other escape-bag finding is structural and blocks.
        demote_review_candidates=True,
    ),
    RuleRow(
        "CANON-05/complexity",
        "warn",
        "checked",
        "Cognitive complexity above max_complexity (default limit 15; block when "
        "complexity_mode is error).",
        languages=ALL_LANGUAGES,
    ),
    RuleRow(
        "CANON-05/nesting-depth",
        "warn",
        "checked",
        "Control-flow nesting above the nesting_depth target (up to its max).",
        languages=ALL_LANGUAGES,
    ),
    RuleRow(
        "CANON-05/nesting-max",
        "block",
        "checked",
        "Control-flow nesting above the nesting_depth max.",
        languages=ALL_LANGUAGES,
    ),
    RuleRow(
        "CANON-05/nested-fn",
        "warn",
        "checked",
        "Function declared inside another function.",
        languages=("python", "typescript", "tsx", "javascript", "rust", "swift", "zig"),
    ),
    RuleRow(
        "CANON-05/nested-ternary",
        "block",
        "checked",
        "Conditional expression directly containing another conditional.",
        languages=("python", "typescript", "tsx", "javascript", "swift", "c"),
    ),
    RuleRow(
        "CANON-05/complex-comprehension",
        "warn",
        "checked",
        "Python comprehension with more than one for or if clause, or nested in another; "
        "Rust, TypeScript, JavaScript or Swift iterator chain of 5 or more adapter calls "
        "(map, filter, fold, ...) in one expression.",
        languages=("python", "typescript", "tsx", "javascript", "rust", "swift"),
    ),
    RuleRow(
        "CANON-05/guard-clause",
        "warn",
        "checked",
        "else after a branch that always exits, or a function body that is one wrapping if with "
        "no else; else-if chains are not checked.",
        languages=ALL_LANGUAGES,
    ),
    RuleRow(
        "CANON-08/missing-reason",
        "block",
        "checked",
        "topdown-ignore waiver given without a reason.",
        languages=ALL_LANGUAGES,
    ),
    RuleRow(
        "CANON-08/stale-waiver",
        "block",
        "checked",
        "topdown-ignore waiver that suppresses nothing.",
        languages=ALL_LANGUAGES,
    ),
    *LLM_CORE_ROWS,
    RuleRow(
        "CANON-07/edit-narration",
        "warn",
        "partial",
        "Comment that narrates the edit ('now uses', 'changed X to Y', 'added for') instead of "
        "why the code is this way.",
        scope="comments that narrate the edit",
        languages=ALL_LANGUAGES,
    ),
    LLM_DEAD_PARAM_ROW,
    RuleRow(
        "CANON-05/recursion",
        "warn",
        "checked",
        "Direct or mutual recursion with no depth or limit parameter read by the recursive call; "
        "prefer a loop with an explicit stack.",
        languages=ALL_LANGUAGES,
    ),
    RuleRow(
        "CANON-02/io-call",
        "warn",
        "partial",
        "Pure-directory call to an I/O name, after import aliases resolve.",
        scope="callee names from lang_adapters.io_calls; calls only, not attribute reads",
        languages=ALL_LANGUAGES,
    ),
    *LLM_TAIL_ROWS,
)
