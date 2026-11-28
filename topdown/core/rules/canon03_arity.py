"""CANON-03/arity: more than 3 positional (or 6 total) parameters on project functions."""

from __future__ import annotations

import re
from typing import NamedTuple

from topdown.core.config import TopdownConfig
from topdown.core.models import FunctionEntry, ParsedBlock, RuleOutcome, RuleSpec
from topdown.core.rules.canon03_walk import block_functions, text_of, violation_at
from topdown.core.rules.rule_types import BlockRule
from topdown.core.ts_node import TreeSitterNode

MAX_POSITIONAL = 3
MAX_TOTAL = 6
SPEC = RuleSpec("CANON-03", "arity")
WAIVER_HINT = (
    'keep fixed external callbacks intact with topdown-ignore(CANON-03/arity, reason="...").'
)
PY_KEYWORD_STARTERS = frozenset({"keyword_separator", "list_splat_pattern"})
PY_IMPLICIT_FIRST = frozenset({"self", "cls"})
CLI_DECORATOR_ATTRS = frozenset({"command", "callback", "group"})
CLI_DECORATOR_PACKAGE = "click"
PY_ADVICE = {
    "positional": "use keyword-only '*' or named inputs",
    "total": "group inputs into a frozen dataclass or named structure",
}
OTHER_ADVICE = "group extras into a destructured options object or named inputs"


class ArityCount(NamedTuple):
    """Positional and total parameter counts of one function."""

    positional: int
    total: int


# [L0] CANON-03/arity For Every Function With Too Many Parameters
def check_arity(block: ParsedBlock, config: TopdownConfig) -> RuleOutcome:
    found = []
    for entry in block_functions(block):
        if _is_cli_command(block, entry):
            continue
        count = _count_parameters(block, entry.node)
        for kind, size, limit in _exceeded(block, count):
            found.append(
                violation_at(
                    block,
                    entry.start_line,
                    SPEC,
                    message=_message(block, entry, kind=kind, size=size, limit=limit),
                    confidence="review-candidate",
                )
            )
    return RuleOutcome(tuple(found), frozenset())


# [L2] Python Function Registered As A CLI Command (Framework-Mandated Parameter Surface)
# Matches `@<obj>.command|callback|group[(...)]` on any object and any `@click.<attr>[(...)]`.
def _is_cli_command(block: ParsedBlock, entry: FunctionEntry) -> bool:
    wrapper = entry.node.parent
    if block.spec.name != "python" or wrapper is None or wrapper.type != "decorated_definition":
        return False
    return any(
        _is_cli_decorator(text_of(block, deco.named_children[0]))
        for deco in wrapper.named_children
        if deco.type == "decorator" and deco.named_children
    )


# [L3] Decorator Expression Text Names A CLI Registration (`app.command()`, `click.option(..)`)
def _is_cli_decorator(expression: str) -> bool:
    head = expression.split("(", 1)[0].strip()
    owner, _, attr = head.rpartition(".")
    if not owner:
        return False
    return attr in CLI_DECORATOR_ATTRS or owner.split(".")[0] == CLI_DECORATOR_PACKAGE


# [L2] Which Limits (kind, count, limit) A Parameter Count Exceeds
def _exceeded(block: ParsedBlock, count: ArityCount) -> list[tuple[str, int, int]]:
    exceeded = []
    if count.positional > MAX_POSITIONAL:
        exceeded.append(("positional", count.positional, MAX_POSITIONAL))
    if block.spec.name == "python" and count.total > MAX_TOTAL:
        exceeded.append(("total", count.total, MAX_TOTAL))
    return exceeded


# [L2] Human-Readable Arity Message With The Waiver Hint
def _message(block: ParsedBlock, entry: FunctionEntry, *, kind: str, size: int, limit: int) -> str:
    advice = PY_ADVICE[kind] if block.spec.name == "python" else OTHER_ADVICE
    unit = "args" if block.spec.name == "python" else "params"
    label = f"{kind} {unit}" if block.spec.name == "python" else unit
    return (
        f"'{entry.name}' has {size} {label} (max {limit}) -> {advice} for project-owned APIs; "
        f"{WAIVER_HINT}"
    )


# [L1] Positional/Total Parameter Counts For One Function Node
def _count_parameters(block: ParsedBlock, fn_node: TreeSitterNode) -> ArityCount:
    params = _parameter_nodes(block, fn_node)
    if block.spec.name == "python":
        return _count_python(block, params)
    if block.spec.name == "go":
        return _uniform(sum(_go_names(param) for param in params))
    if block.spec.name in {"typescript", "tsx", "javascript"}:
        return _uniform(len([param for param in params if not _is_this_param(block, param)]))
    return _uniform(len([param for param in params if param.type != "self_parameter"]))


# [L3] Same Count For Positional And Total
def _uniform(size: int) -> ArityCount:
    return ArityCount(size, size)


# [L2] Direct Parameter Nodes Of A Function (comments excluded)
def _parameter_nodes(block: ParsedBlock, fn_node: TreeSitterNode) -> list[TreeSitterNode]:
    single = fn_node.child_by_field_name("parameter")
    if single is not None:
        return [single]
    container = fn_node.child_by_field_name("parameters")
    parent = container if container is not None else fn_node
    skip = block.spec.comment_nodes
    wanted = [kid for kid in parent.named_children if kid.type not in skip]
    if container is None:
        return [kid for kid in wanted if kid.type == "parameter"]
    return wanted


# [L2] Python Positional/Total Counts Honoring `*`, `*args`, `/`, and **kwargs
def _count_python(block: ParsedBlock, params: list[TreeSitterNode]) -> ArityCount:
    positional = 0
    keyword_only = 0
    keyword_mode = False
    for index, param in enumerate(params):
        if _is_python_implicit(block, param, index) or _is_python_ignored(param):
            continue
        if _starts_keywords(param):
            keyword_mode = True
            continue
        if keyword_mode:
            keyword_only += 1
        else:
            positional += 1
    return ArityCount(positional, positional + keyword_only)


# [L3] Leading self/cls parameter of a method
def _is_python_implicit(block: ParsedBlock, param: TreeSitterNode, index: int) -> bool:
    name = re.split(r"[:=\s]", text_of(block, param), maxsplit=1)[0]
    return index == 0 and name in PY_IMPLICIT_FIRST


# [L3] Parameters that never count: `/` marker and `**kwargs` captures
def _is_python_ignored(param: TreeSitterNode) -> bool:
    if param.type in {"positional_separator", "dictionary_splat_pattern"}:
        return True
    return param.type == "typed_parameter" and any(
        kid.type == "dictionary_splat_pattern" for kid in param.named_children
    )


# [L3] Whether A Python parameter is a bare `*` or a `*args` capture (typed or not)
def _starts_keywords(param: TreeSitterNode) -> bool:
    if param.type in PY_KEYWORD_STARTERS:
        return True
    return param.type == "typed_parameter" and any(
        kid.type == "list_splat_pattern" for kid in param.named_children
    )


# [L3] TS `this` pseudo-parameter
def _is_this_param(block: ParsedBlock, param: TreeSitterNode) -> bool:
    pattern = param.child_by_field_name("pattern")
    return pattern is not None and text_of(block, pattern) == "this"


# [L3] Number Of Names One Go parameter declaration binds (at least one)
def _go_names(param: TreeSitterNode) -> int:
    return max(1, len([kid for kid in param.named_children if kid.type == "identifier"]))


BLOCK_RULES: tuple[BlockRule, ...] = (BlockRule(SPEC, check_arity),)
