"""R8: per-type member call graphs for method tier tags and call depth. Only calls through the
same type count; UI elements and accessors are not nodes. Requirement members (entered from
outside the type) stay nodes and callers, so the chain below them is measured; only their own
missing tier tag is waived (MemberGraph.tag_exempt).
"""

from __future__ import annotations

from typing import NamedTuple

from topdown.core.models import CallGraph, FnKey, FunctionEntry, ParsedBlock
from topdown.core.rules.canon01_order import OrderDomain, member_call_edges, order_domains
from topdown.core.rules.member_exemptions import (
    accessor_keys,
    requirement_member_keys,
    ui_element_keys,
)

# Role MEMBER_TIER_LANGUAGES: every language with type members. The only switch for R8's scope.
MEMBER_TIER_LANGUAGES: frozenset[str] = frozenset(
    {"python", "typescript", "tsx", "javascript", "rust", "swift", "zig"}
)


class MemberGraph(NamedTuple):
    """One type's graph members in file order, the calls among them, and the members whose own
    missing tier tag is waived."""

    domain: str
    members: tuple[FunctionEntry, ...]
    call_graph: CallGraph
    tag_exempt: frozenset[FnKey] = frozenset()


# [L0] One Member Graph Per Type In Languages With R8 Member Tiers, Else Nothing
def member_tier_graphs(block: ParsedBlock) -> tuple[MemberGraph, ...]:
    if block.spec.name not in MEMBER_TIER_LANGUAGES:
        return ()
    return tuple(
        _type_graph(block, domain) for domain in order_domains(block, with_conformances=True)[1:]
    )


# [L1] The Graph Of One Type: Hidden Members Removed As Nodes, Requirement Members Kept
def _type_graph(block: ParsedBlock, domain: OrderDomain) -> MemberGraph:
    raw = member_call_edges(block, domain)
    hidden = ui_element_keys(block, domain.members) | accessor_keys(block, domain.members, raw)
    kept = tuple(entry for entry in domain.members if (entry.name, entry.start_line) not in hidden)
    required = requirement_member_keys(block, domain.members, raw) - hidden
    return MemberGraph(domain.name, kept, _restrict(raw, hidden), required)


# [L2] Edges Between Non-Exempt Members Only
def _restrict(edges: CallGraph, exempt: frozenset[FnKey]) -> CallGraph:
    kept: CallGraph = {}
    for caller, callees in edges.items():
        if caller not in exempt:
            kept[caller] = set(callees - exempt)
    return kept


# [L1] Whether A Member Is An Accessor Of Its Type: Short Getter Shape, Calls Only Other Accessors
def is_accessor_member(block: ParsedBlock, entry: FunctionEntry) -> bool:
    key = (entry.name, entry.start_line)
    for domain in order_domains(block)[1:]:
        if any((member.name, member.start_line) == key for member in domain.members):
            edges = member_call_edges(block, domain)
            return key in accessor_keys(block, domain.members, edges)
    return False
