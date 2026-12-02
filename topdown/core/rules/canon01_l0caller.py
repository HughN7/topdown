"""CANON-01/l0-caller: an ordinary function calling a written [L0] in the same file (warn)."""

from __future__ import annotations

from collections.abc import Callable, Sequence

from topdown.core.config import TopdownConfig
from topdown.core.models import CallGraph, FnKey, FunctionEntry, ParsedBlock, Violation
from topdown.core.rules.canon01_member_graph import member_tier_graphs
from topdown.core.testing_scope import is_test_path

L0_CALLER_MESSAGE = (
    "'{caller}' calls '{callee}', which is tagged [L0]: an [L0] is an entry point, or is called "
    "only by [L0]s -> call it from [L0] code, or remove the [L0] tag if '{callee}' is not an "
    "entry point."
)
RecursionGroups = Callable[[Sequence[FnKey], CallGraph], tuple[frozenset[FnKey], ...]]


# [L0] One Finding Per (Untagged Caller, Written [L0] Callee) Pair, Free Functions And Type Members
def l0_caller_violations(
    block: ParsedBlock, config: TopdownConfig, recursion_groups: RecursionGroups
) -> list[Violation]:
    # Why: a tagged caller is already a tier-tag block, and with tags required the caller is
    # already a missing-tag block; this row covers only the case that nothing else reports.
    if config.thresholds.require_tier_tags or is_test_path(block.file_path, config):
        return []
    found = _graph_findings(block, block.top_functions, block.call_graph, recursion_groups)
    for graph in member_tier_graphs(block):
        found.extend(
            _graph_findings(
                block, graph.members, graph.call_graph, recursion_groups, waived=graph.tag_exempt
            )
        )
    return found


# [L1] The Pairs Of One Call Graph, In Source Order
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
    names = {key: key[0] for key in keys}
    found: list[Violation] = []
    for entry, key in zip(functions, keys, strict=True):
        if key in waived or key in block.multi_tag_keys or block.declared_tags.get(key) is not None:
            continue
        for callee in sorted(call_graph.get(key, ()), key=lambda item: item[1]):
            if block.declared_tags.get(callee) != 0 or _same_cycle(key, callee, cycles):
                continue
            message = L0_CALLER_MESSAGE.format(caller=names[key], callee=callee[0])
            found.append(
                Violation(block.file_path, entry.start_line, "CANON-01", message, "l0-caller")
            )
    return found


# [L3] Whether Two Functions Sit In One Mutual-Recursion Cycle
def _same_cycle(left: FnKey, right: FnKey, cycles: tuple[frozenset[FnKey], ...]) -> bool:
    return any(left in cycle and right in cycle for cycle in cycles)
