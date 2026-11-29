"""Dodge cases: a minimal violating snippet per block rule and language, plus gaming attempts.

Each case names the rule key that must fire (at any level). `kind` is `plain` (the bare violation)
or `gaming` (an edit a past exemption could have used to hide it). A case that does not fire today
carries `expected_failure` with the reason; the rule is not fixed here.
"""

from __future__ import annotations

from typing import NamedTuple

NO_TAGS = "[thresholds]\nrequire_tier_tags = false\n"
SEVEN = ("alpha", "beta", "gamma", "delta", "epsilon", "zeta", "eta")
LANGUAGE_PATHS = {
    "python": "mod.py",
    "typescript": "mod.ts",
    "tsx": "mod.tsx",
    "javascript": "mod.js",
    "swift": "mod.swift",
    "rust": "mod.rs",
    "go": "mod.go",
    "c": "mod.c",
    "zig": "mod.zig",
}
PARAMETER_STYLES = {
    "python": "{name}",
    "javascript": "{name}",
    "typescript": "{name}: number",
    "tsx": "{name}: number",
    "swift": "{name}: Int",
    "rust": "{name}: i32",
    "zig": "{name}: i32",
    "go": "{name} int",
    "c": "int {name}",
}
FUNCTION_TEMPLATES = {
    "python": "def {fn}({params}):\n    return alpha\n",
    "javascript": "export function {fn}({params}) {{\n  return alpha;\n}}\n",
    "typescript": "export function {fn}({params}): number {{\n  return alpha;\n}}\n",
    "tsx": "export function {fn}({params}): number {{\n  return alpha;\n}}\n",
    "swift": "func {fn}({params}) -> Int {{\n    return alpha\n}}\n",
    "rust": "pub fn {fn}({params}) -> i32 {{\n    alpha\n}}\n",
    "zig": "pub fn {fn}({params}) i32 {{\n    return alpha;\n}}\n",
    "go": "func {fn}({params}) int {{\n\treturn alpha\n}}\n",
    "c": "int {fn}({params}) {{\n    return alpha;\n}}\n",
}


NO_DETECTOR = "no detector for this language today (probed); rule code not changed here"
# Case id -> why it does not fire today; the test fails when one starts firing, so the list stays true.  # noqa: E501
EXPECTED_FAILURES = {
    "tuple-plain-go": "Go multi-value returns are not modelled as anonymous tuples; " + NO_DETECTOR,
    "catch-plain-go": "empty-catch " + NO_DETECTOR,
    "catch-plain-rust": "empty-catch " + NO_DETECTOR,
    "catch-plain-zig": "empty-catch "
    + NO_DETECTOR
    + " (`catch {}` yields only discarded-error warn)",
    "dead-private-plain-go": "dead-private " + NO_DETECTOR,
    "dead-private-plain-c": "dead-private " + NO_DETECTOR,
    "dead-private-plain-zig": "dead-private " + NO_DETECTOR,
}


class Case(NamedTuple):
    case_id: str
    rule_key: str
    language: str
    path: str
    source: str
    kind: str = "plain"
    toml: str | None = NO_TAGS
    expected_failure: str = ""


# [L0] Every dodge case, grouped by rule family, with the declared expected failures applied
def all_cases() -> list[Case]:
    from .cases_comprehension import comprehension_cases
    from .cases_fragments import fragment_cases
    from .cases_hygiene import hygiene_cases
    from .cases_iocall import iocall_cases
    from .cases_narration import narration_cases
    from .cases_recursion import recursion_cases
    from .cases_shape import shape_cases, size_and_order_cases
    from .cases_types import arity_cases, escape_cases, tuple_and_laundering_cases

    cases = [
        *arity_cases(),
        *escape_cases(),
        *tuple_and_laundering_cases(),
        *shape_cases(),
        *size_and_order_cases(),
        *hygiene_cases(),
        *narration_cases(),
        *comprehension_cases(),
        *recursion_cases(),
        *iocall_cases(),
        *fragment_cases(),
    ]
    return [
        case._replace(expected_failure=EXPECTED_FAILURES.get(case.case_id, case.expected_failure))
        for case in cases
    ]


# [L0] One seven-parameter function in the language (over every arity limit), no file header
def function_text(language: str, name: str, count: int = 7) -> str:
    params = ", ".join(PARAMETER_STYLES[language].format(name=item) for item in SEVEN[:count])
    return FUNCTION_TEMPLATES[language].format(fn=name, params=params)


# [L0] Go sources need a package clause; other languages pass through
def with_header(language: str, body: str) -> str:
    return "package mod\n\n" + body if language == "go" else body
