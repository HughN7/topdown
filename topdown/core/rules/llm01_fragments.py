"""LLM-01 fragments: a trampoline that only forwards its parameters, and a tiny single-use helper.

Relation to LLM-05/gaming-name: that rule flags a helper-suffixed name (`_helper`, `_part2`) with
one caller and a body of at most five code lines. single-use-tiny skips exactly those functions
(it reads the gaming-name findings for the block), so one function never gets both of those
findings. A function that is both a trampoline and a gaming-name hit reports both: trampoline
describes a different defect (a pure forwarder) and is never suppressed.

single-use-tiny flags only true fragments: a private helper of at most three body code lines with
one same-file caller, no branch or loop, never used as a value, not a test item, not decorated.
Helpers of four or more lines are small named steps and stay clean.
"""

from __future__ import annotations

from topdown.core.config import TopdownConfig
from topdown.core.models import FunctionEntry, ParsedBlock, RuleOutcome, RuleSpec, Violation
from topdown.core.roles.callbacks import SELF_RECEIVERS
from topdown.core.roles.fragments import DECORATED_WRAPPER, DECORATOR_NODES
from topdown.core.roles.imposed_contracts import is_contract_imposed
from topdown.core.roles.imposed_signatures import Imposition, imposition_of
from topdown.core.roles.members import returns_ui_element
from topdown.core.rules.canon01_member_graph import is_accessor_member
from topdown.core.rules.canon01_size import body_code_lines
from topdown.core.rules.fragment_forwarding import (
    forwarded_call,
    forwards_exactly_parameters,
    is_project_callee,
)
from topdown.core.rules.fragment_tree import (
    all_functions,
    call_sites,
    callee_name,
    callee_receiver,
    contains_type,
    innermost_function,
    is_referenced_as_value,
    modifier_children,
)
from topdown.core.rules.llm05_gaming import check_gaming_names
from topdown.core.rules.llm06_private import extract_python_all_exports, is_private_function
from topdown.core.rules.rule_types import BlockRule, PlainBlockRule
from topdown.core.testing_scope import is_test_item
from topdown.core.ts_node import TreeSitterNode

SINGLE_USE_MAX_CODE_LINES = 3
MODULE_CALLER = "<module>"


# [L0] LLM-01/trampoline: A Function Whose Body Only Forwards Its Own Parameters To One Callee
def check_trampoline(block: ParsedBlock, config: TopdownConfig) -> RuleOutcome:
    found: list[Violation] = []
    for entry in all_functions(block):
        call = _trampoline_call(block, entry)
        if call is None:
            continue
        callee = callee_name(block, call)
        if _is_io_adapter(block, config, callee):
            continue
        message = (
            f"'{entry.name}' only forwards its parameters to '{callee}' "
            f"-> call '{callee}' directly."
        )
        found.append(
            Violation(block.file_path, entry.start_line, "LLM-01", message, category="trampoline")
        )
    return RuleOutcome(tuple(found), frozenset())


# [L0] LLM-01/single-use-tiny: A Private Fragment Of At Most Three Lines With Exactly One Caller
def check_single_use_tiny(block: ParsedBlock) -> RuleOutcome:
    gaming_lines = {violation.line for violation in check_gaming_names(block).violations}
    found: list[Violation] = []
    for entry in all_functions(block):
        if entry.start_line in gaming_lines or _trampoline_call(block, entry) is not None:
            continue
        caller = _single_use_caller(block, entry)
        if caller is None:
            continue
        message = (
            f"'{entry.name}' is {body_code_lines(block, entry)} lines with one caller "
            f"('{caller}') -> inline it unless it names a real domain step."
        )
        found.append(
            Violation(
                block.file_path, entry.start_line, "LLM-01", message, category="single-use-tiny"
            )
        )
    return RuleOutcome(tuple(found), frozenset())


# [L0] Single-Use-Tiny Shape As A Predicate (Balance F Share; Same Detection, No Rule Dedupe)
def is_single_use_tiny(block: ParsedBlock, entry: FunctionEntry) -> bool:
    return _single_use_caller(block, entry) is not None


# [L1] The Forwarding Call Of A Trampoline, Or None When The Function Is Not One
def _trampoline_call(block: ParsedBlock, entry: FunctionEntry) -> TreeSitterNode | None:
    if _is_decorated(block, entry) or _is_imposed(block, entry):
        return None
    call = forwarded_call(block, entry)
    if call is None or not forwards_exactly_parameters(block, entry, call):
        return None
    return call if is_project_callee(block, call) else None


# [L1] Name Of The One Function (Or The Module) That Calls This Tiny Private Helper, Or None
def _single_use_caller(block: ParsedBlock, entry: FunctionEntry) -> str | None:
    if not _is_shape_candidate(block, entry) or _is_imposed(block, entry):
        return None
    if _is_member(block, entry) and is_accessor_member(block, entry):
        return None
    sites = _counted_sites(block, entry)
    if len(sites) != 1 or is_referenced_as_value(block, entry, sites):
        return None
    caller = innermost_function(block, sites[0].start_byte)
    if caller is entry:
        return None
    return MODULE_CALLER if caller is None else caller.name


# [L1] A Shell-Directory Function Whose Callee Is Not Defined In This File (I/O boundary adapter)
def _is_io_adapter(block: ParsedBlock, config: TopdownConfig, callee: str) -> bool:
    if not _in_shell_dirs(block.file_path, config):
        return False
    return callee not in {entry.name for entry in all_functions(block)}


# [L2] Call Sites That Count For A Helper: Any For A Free Function, Self-Receiver Calls For A Member
def _counted_sites(block: ParsedBlock, entry: FunctionEntry) -> list[TreeSitterNode]:
    sites = call_sites(block, entry.name)
    if not _is_member(block, entry):
        return sites
    bare_is_self = block.spec.name == "swift"
    receivers = [callee_receiver(block, site) for site in sites]
    return [
        site
        for site, receiver in zip(sites, receivers, strict=True)
        if (bare_is_self if receiver is None else receiver in SELF_RECEIVERS)
    ]


# [L3] Whether The Function Is A Member (Method) Of A Type In This Block
def _is_member(block: ParsedBlock, entry: FunctionEntry) -> bool:
    return entry.node.start_byte in {member.node.start_byte for member in block.member_functions}


# [L2] Non-Exported, Not A Test Item Or Decorated, No Branch Or Loop, At Most Three Code Lines
def _is_shape_candidate(block: ParsedBlock, entry: FunctionEntry) -> bool:
    if not _is_non_exported(block, entry) or is_test_item(block, entry):
        return False
    if _is_decorated(block, entry) or body_code_lines(block, entry) > SINGLE_USE_MAX_CODE_LINES:
        return False
    body = entry.node.child_by_field_name("body")
    if body is not None and returns_ui_element(block, entry):
        return False
    return body is not None and not contains_type(body, block.spec.control_nodes)


# [L2] Imposed Signature: Something Other Than The Author Fixes It (trait/interface impl, callback)
def _is_imposed(block: ParsedBlock, entry: FunctionEntry) -> bool:
    if imposition_of(block, entry.node) is not Imposition.NONE:
        return True
    return is_contract_imposed(block, entry.node)


# [L3] Not Exported: Python `_name` (not in __all__), TS/JS, Rust (not pub), Swift private
def _is_non_exported(block: ParsedBlock, entry: FunctionEntry) -> bool:
    if block.spec.name == "go":
        return entry.name[:1].islower()
    exported = (
        extract_python_all_exports(block.root_node, block.source_bytes)
        if block.spec.name == "python"
        else frozenset()
    )
    return is_private_function(entry, spec=block.spec, exported_all=exported)


# [L3] Decorated Or Attributed: A Python decorated_definition parent, or a decorator on the function
def _is_decorated(block: ParsedBlock, entry: FunctionEntry) -> bool:
    parent = entry.node.parent
    if parent is not None and parent.type == DECORATED_WRAPPER:
        return True
    decorators = DECORATOR_NODES[block.spec.name]
    scanned = (*entry.node.named_children, *modifier_children(entry.node))
    return any(child.type in decorators for child in scanned)


# [L3] Whether A Workspace-Relative Posix Path Lies Under A Configured shell_dirs Prefix
def _in_shell_dirs(rel_posix: str, config: TopdownConfig) -> bool:
    return any(
        rel_posix == prefix or rel_posix.startswith(f"{prefix}/")
        for prefix in config.boundaries.shell_dirs
    )


BLOCK_RULES: tuple[BlockRule | PlainBlockRule, ...] = (
    BlockRule(RuleSpec("LLM-01", "trampoline"), check_trampoline),
    PlainBlockRule(RuleSpec("LLM-01", "single-use-tiny"), check_single_use_tiny),
)
