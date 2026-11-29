"""Single rule table: rule keys, default levels, honesty labels, summaries (leaf module)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

Level = Literal["block", "warn", "off"]
Label = Literal["checked", "partial", "taught"]


# Spec 11.12: C v1 runs no type-complexity or escape-bag rules; rows list who does.
TYPED_LANGUAGES: tuple[str, ...] = (
    "python",
    "typescript",
    "tsx",
    "javascript",
    "swift",
    "rust",
    "go",
)

# Languages whose annotations can carry an escape type (`any`, `Any`, `interface{}`). JavaScript has
# no type annotations, so the escape-bag and type-laundering rows leave it out.
ANNOTATED_LANGUAGES: tuple[str, ...] = (
    "python",
    "typescript",
    "tsx",
    "swift",
    "rust",
    "go",
)

# Every supported language (the spec registry: topdown/core/specs.py NAME_TO_SPEC).
ALL_LANGUAGES: tuple[str, ...] = (
    "python",
    "typescript",
    "tsx",
    "javascript",
    "rust",
    "swift",
    "go",
    "c",
    "zig",
)
# Languages whose declarations carry type nodes (canon01_types.TYPE_LANGUAGES).
TYPE_LANGUAGES: tuple[str, ...] = (
    "python",
    "typescript",
    "tsx",
    "javascript",
    "swift",
    "rust",
    "zig",
)


@dataclass(frozen=True)
class RuleRow:
    key: str
    default_level: Level
    label: Label
    summary: str
    scope: str = ""
    languages: tuple[str, ...] = ()
    promotable: bool = True
    demote_review_candidates: bool = False

    # [L0] Rule Id Part Of The Key (Text Before The Slash)
    @property
    def rule(self) -> str:
        return self.key.partition("/")[0]

    # [L0] Category Part Of The Key (Text After The Slash; None For A Bare Rule Id)
    @property
    def category(self) -> str | None:
        _, sep, category = self.key.partition("/")
        return category if sep else None


RULE_TABLE: tuple[RuleRow, ...] = (
    RuleRow(
        "CANON-01/order",
        "block",
        "checked",
        "Function calls a callee defined above it (newspaper order).",
        languages=ALL_LANGUAGES,
    ),
    RuleRow(
        "CANON-01/tier-tag",
        "block",
        "checked",
        "Tier tag missing, out of range, contradictory, or multiple on one function.",
        languages=ALL_LANGUAGES,
    ),
    RuleRow(
        "CANON-01/call-depth",
        "block",
        "checked",
        "Call chain deeper than L0->L1->L2 plus one leaf.",
        languages=ALL_LANGUAGES,
    ),
    RuleRow(
        "CANON-01/fn-lines",
        "block",
        "checked",
        "Function body code lines over the function_lines max (test units: test_function_lines).",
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
        "Chained casts through unknown or any (x as unknown as T, <T><any>x).",
        # Ruling H6 (Task 0.31): a cast whose target is a type parameter of an enclosing function or
        # class is a review-candidate and warns; a concrete target stays structural and blocks.
        demote_review_candidates=True,
        languages=ANNOTATED_LANGUAGES,
    ),
    RuleRow(
        "CANON-03/escape-bag",
        "block",
        "checked",
        "Untyped map or wildcard type (Any, any, interface{}, [String: Any]) in a parameter or "
        "return annotation. Type erasure only: typed sums such as serde_json::Value are not "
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
    RuleRow(
        "LLM-02/empty-catch",
        "block",
        "checked",
        "Exception handler that swallows the error without acting on it.",
        languages=("python", "typescript", "tsx", "javascript", "swift"),
    ),
    RuleRow(
        "LLM-02/panic-unwrap",
        "warn",
        "checked",
        "Rust .unwrap() outside tests.",
        languages=("rust",),
    ),
    RuleRow(
        "LLM-02/default-fallback",
        "warn",
        "checked",
        "Result error swallowed by a default fallback: Rust .unwrap_or_default() / .unwrap_or(..) "
        "on a Result, Swift try? discarded or defaulted, or a catch-all whose only statement "
        "returns a typed sentinel (null/undefined/nil/None/false/[]/{}), outside tests. "
        "Option is not flagged.",
        languages=("rust", "swift", "python", "typescript", "tsx", "javascript"),
    ),
    RuleRow(
        "LLM-02/discarded-error",
        "warn",
        "checked",
        "Fallible result thrown away: Rust let _ = <Result>, <Result>.ok(); and Err(_) => {}, "
        "Go _ = f() where f returns error, Zig catch {}. Outside tests.",
        languages=("rust", "go", "zig"),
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
        "One-letter parameter or local name.",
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
        scope="same file, leaf functions, exact shape",
        languages=ALL_LANGUAGES,
    ),
    RuleRow(
        "CANON-07/edit-narration",
        "warn",
        "partial",
        "Comment that narrates the edit ('now uses', 'changed X to Y', 'added for') instead of "
        "why the code is this way.",
        scope="comments that narrate the edit",
        languages=ALL_LANGUAGES,
    ),
    RuleRow(
        "LLM-06/dead-param",
        "warn",
        "partial",
        "Named parameter its function body never reads. Discards, bare statements and `del` do "
        "not count as reads; `_`-prefixed names, receivers, imposed signatures, methods of a class "
        "with a base, decorated functions and stub bodies are exempt.",
        scope="unread params of one function body; signature-fixed functions exempt",
        languages=("python", "typescript", "tsx", "javascript", "rust", "swift"),
    ),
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
    RuleRow(
        "LLM-08/duplicate-function",
        "warn",
        "partial",
        "Function of 6+ statements whose alpha-renamed shape matches one in another file; "
        "check and stop only, never the per-edit hook.",
        scope="cross-file, top-level functions, exact shape; project calls stay named",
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
        "Private fragment of at most three code lines with exactly one same-file caller.",
        languages=("python", "typescript", "tsx", "javascript", "rust", "go", "swift"),
    ),
)

ROWS_BY_KEY: dict[str, RuleRow] = {row.key: row for row in RULE_TABLE}
RULE_IDS: frozenset[str] = frozenset({row.rule for row in RULE_TABLE})
RULE_CATEGORIES: frozenset[str] = frozenset(ROWS_BY_KEY)


# [L0] Default Level For A Rule Key (Unknown Keys And Bare Rule Ids Fall Back To block)
def default_level(key: str) -> Level:
    row = ROWS_BY_KEY.get(key)
    return "block" if row is None else row.default_level
