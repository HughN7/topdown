"""F2: which members form the accessor set over the member call graph.

An accessor calls only other accessors, so a getter that reaches a writer or a cycle is not one.
Per-member shape, call-depth and tier-tag rows live in the test_imposition_table_*.py modules;
the graph-level keys checked here stay ordinary tests.
"""

from __future__ import annotations

import unittest

from tests.unit._oracle import parse
from topdown.core.rules.canon01_order import member_call_edges, order_domains
from topdown.core.rules.member_exemptions import accessor_keys

RUST_GETTERS = (
    "struct Bag { items: Vec<u32> }\n"
    "\n"
    "impl Bag {\n"
    "    fn len(&self) -> usize { self.items.len() }\n"
    "    fn total(&self) -> usize { self.len() + 1 }\n"
    "}\n"
)

RUST_CALLS_WRITER = (
    "struct Bag { n: u32 }\n"
    "\n"
    "impl Bag {\n"
    "    fn size(&self) -> u32 { self.grow() }\n"
    "    fn grow(&mut self) -> u32 { self.n += 1; self.n }\n"
    "    fn total(&self) -> u32 { self.size() + 1 }\n"
    "}\n"
)

RUST_CYCLE = (
    "struct Bag { n: u32 }\n"
    "\n"
    "impl Bag {\n"
    "    fn ping(&self) -> u32 { self.pong() }\n"
    "    fn pong(&self) -> u32 { self.ping() }\n"
    "}\n"
)


# [L0] The Members Of A Source's First Type, Keyed By Name, And Their Call Edges
def type_members(source: str, path: str):
    block = parse(source, path).blocks[0]
    domain = order_domains(block)[1]
    members = {entry.name: entry for entry in domain.members}
    return block, domain, members


class AccessorGraphTests(unittest.TestCase):
    def test_getter_calling_a_non_accessor_is_not_an_accessor(self) -> None:
        block, domain, members = type_members(RUST_CALLS_WRITER, "src/bag.rs")
        keys = accessor_keys(block, domain.members, member_call_edges(block, domain))
        self.assertNotIn((members["size"].name, members["size"].start_line), keys)
        self.assertNotIn((members["grow"].name, members["grow"].start_line), keys)

    def test_getter_calling_only_accessors_stays_an_accessor(self) -> None:
        block, domain, members = type_members(RUST_GETTERS, "src/bag.rs")
        keys = accessor_keys(block, domain.members, member_call_edges(block, domain))
        self.assertIn((members["total"].name, members["total"].start_line), keys)
        self.assertIn((members["len"].name, members["len"].start_line), keys)

    def test_mutual_recursion_between_getters_is_not_an_accessor(self) -> None:
        block, domain, members = type_members(RUST_CYCLE, "src/bag.rs")
        keys = accessor_keys(block, domain.members, member_call_edges(block, domain))
        self.assertEqual(keys, frozenset())


if __name__ == "__main__":
    unittest.main()
