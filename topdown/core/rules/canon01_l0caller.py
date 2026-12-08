"""CANON-01/l0-caller: an ordinary function calling a written [entry] (or [L0]) in its file."""

from __future__ import annotations

from collections.abc import Callable, Sequence

from topdown.core.config import TopdownConfig
from topdown.core.models import CallGraph, FnKey, FunctionEntry, ParsedBlock, Violation
from topdown.core.rules.canon01_member_graph import member_tier_graphs
from topdown.core.testing_scope import is_test_path

L0_CALLER_MESSAGE = (
    "'{caller}' calls '{callee}', which is tagged [entry]: an [entry] is an entry point, "
    "or is called only by [entry]s -> call it from [entry] code, or remove the [entry] tag "
    "if '{callee}' is not an entry point."
)
RecursionGroups = Callable[[Sequence[FnKey], CallGraph], tuple[frozenset[FnKey], ...]]


# One Finding Per (Untagged Caller, Written [entry] Callee) Pair, Free Functions And Members
def l0_caller_violations(
    block: ParsedBlock, config: TopdownConfig, recursion_groups: RecursionGroups
) -> list[Violation]:
    if is_test_path(block.file_path, config):
        return []
    found = _graph_findings(block, block.top_functions, block.call_graph, recursion_groups)
    for graph in member_tier_graphs(block):
        found.extend(
            _graph_findings(
                block, graph.members, graph.call_graph, recursion_groups, waived=graph.tag_exempt
            )
        )
    return found


# The Pairs Of One Call Graph, In Source Order
def _graph_findings(
    block: ParsedBlock,
    functions: Sequence[FunctionEntry],
    call_graph: CallGraph,
    recursion_groups: RecursionGroups,
    *,
    waived: frozenset[FnKey] = frozenset(),
) -> list[Violation]:
    keys = [(entry.name, entry.start_line) for entry in functions]
    cycles = recursion_groups(keys, call_graph)
    untagged = [
        (entry, key)
        for entry, key in zip(functions, keys, strict=True)
        if key not in waived
        and key not in block.multi_tag_keys
        and block.declared_tags.get(key) is None
    ]
    found: list[Violation] = []
    for entry, key in untagged:
        for callee in _l0_callees(block, key, call_graph, cycles):
            message = L0_CALLER_MESSAGE.format(caller=key[0], callee=callee[0])
            found.append(
                Violation(block.file_path, entry.start_line, "CANON-01", message, "l0-caller")
            )
    return found


# The Written [L0] Callees Of One Function That Are Not In Its Mutual-Recursion Cycle
def _l0_callees(
    block: ParsedBlock, key: FnKey, call_graph: CallGraph, cycles: tuple[frozenset[FnKey], ...]
) -> list[FnKey]:
    found: list[FnKey] = []
    for callee in sorted(call_graph.get(key, ()), key=lambda item: item[1]):
        if block.declared_tags.get(callee) != 0:
            continue
        if any(key in cycle and callee in cycle for cycle in cycles):
            continue  # Why: recursion is not a caller leaving the [L0] set
        found.append(callee)
    return found
