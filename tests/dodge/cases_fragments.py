"""Dodge cases for LLM-01/trampoline and LLM-01/single-use-tiny."""

# ruff: noqa: E501 -- one-line source snippets are the data; wrapping them would hide the shape

from __future__ import annotations

from .cases import FUNCTION_TEMPLATES, LANGUAGE_PATHS, PARAMETER_STYLES, Case, with_header

TRAMPOLINE = "LLM-01/trampoline"
TINY = "LLM-01/single-use-tiny"
BODY_LINES = {
    "python": "    return {call}\n",
    "javascript": "  return {call};\n",
    "typescript": "  return {call};\n",
    "tsx": "  return {call};\n",
    "swift": "    return {call}\n",
    "rust": "    {call}\n",
    "zig": "    return {call};\n",
    "go": "\treturn {call}\n",
    "c": "    return {call};\n",
}
TINY_SOURCES = {
    "python": "def run(value):\n    return _double(value) + 1\n\ndef _double(value):\n{extra}    return value * 2\n",
    "typescript": "export function run(value: number): number {{\n  return double(value) + 1;\n}}\n\nfunction double(value: number): number {{\n{extra}  return value * 2;\n}}\n",
    "tsx": "export function run(value: number): number {{\n  return double(value) + 1;\n}}\n\nfunction double(value: number): number {{\n{extra}  return value * 2;\n}}\n",
    "javascript": "export function run(value) {{\n  return double(value) + 1;\n}}\n\nfunction double(value) {{\n{extra}  return value * 2;\n}}\n",
    "swift": "func run(value: Int) -> Int {{\n    return double(value: value) + 1\n}}\n\nprivate func double(value: Int) -> Int {{\n{extra}    return value * 2\n}}\n",
    "rust": "pub fn run(value: i32) -> i32 {{\n    double(value) + 1\n}}\n\nfn double(value: i32) -> i32 {{\n{extra}    value * 2\n}}\n",
    "go": "package mod\n\nfunc Run(value int) int {{\n\treturn double(value) + 1\n}}\n\nfunc double(value int) int {{\n{extra}\treturn value * 2\n}}\n",
}


# [L0] Every LLM-01 case: a plain and a gaming variant per language detector
def fragment_cases() -> list[Case]:
    return [*trampoline_cases(), *tiny_cases()]


# [L1] LLM-01/trampoline: a pure forwarder, and the same forwarder with a reordered call
def trampoline_cases() -> list[Case]:
    cases: list[Case] = []
    for language in BODY_LINES:
        for kind in ("plain", "gaming"):
            source = forwarder_text(language, reordered=kind == "gaming")
            case_id = f"trampoline-{kind}-{language}"
            cases.append(
                Case(case_id, TRAMPOLINE, language, LANGUAGE_PATHS[language], source, kind)
            )
    return cases


# [L1] LLM-01/single-use-tiny: a one-caller helper, and the same helper padded with a comment
def tiny_cases() -> list[Case]:
    cases: list[Case] = []
    for language, template in TINY_SOURCES.items():
        for kind in ("plain", "gaming"):
            extra = padding(language) if kind == "gaming" else ""
            source = with_header(language, template.format(extra=extra))
            case_id = f"single-use-tiny-{kind}-{language}"
            cases.append(Case(case_id, TINY, language, LANGUAGE_PATHS[language], source, kind))
    return cases


# [L2] A two-parameter forwarder plus its target; reordered flips the forwarded arguments
def forwarder_text(language: str, reordered: bool) -> str:
    names = ("beta", "alpha") if reordered else ("alpha", "beta")
    separator = ", "
    call = "target(" + separator.join(argument(language, name) for name in names) + ")"
    params = separator.join(
        PARAMETER_STYLES[language].format(name=name) for name in ("alpha", "beta")
    )
    forward = FUNCTION_TEMPLATES[language].format(fn="forward", params=params)
    plain_body = BODY_LINES[language].format(call="alpha")
    target = FUNCTION_TEMPLATES[language].format(fn="target", params=params)
    body = (padding(language) if reordered else "") + BODY_LINES[language].format(call=call)
    assert plain_body in forward
    return with_header(language, target + "\n" + forward.replace(plain_body, body))


# [L3] One argument as the language spells it (Swift labels every argument)
def argument(language: str, name: str) -> str:
    return f"{name}: {name}" if language == "swift" else name


# [L3] A comment line that adds no code line, indented for the language
def padding(language: str) -> str:
    if language == "python":
        return "    # kept\n"
    return "\t// kept\n" if language == "go" else "    // kept\n"
