"""F2: an accessor returns a value, writes no receiver state, and calls only other accessors.

The audit repro (Swift and Rust): a six-stage chain of zero-argument, two-line methods that each
change self and call the next produced no call-depth finding, because each was taken for an
accessor. The getters that the exemption exists for must stay exempt.
"""

from __future__ import annotations

import unittest

from tests.unit._oracle import check_source, parse
from topdown.core.rules.canon01_order import member_call_edges, order_domains
from topdown.core.rules.member_exemptions import accessor_keys, is_short_getter

SWIFT_CHAIN = (
    "final class Pipeline {\n"
    "    var stage = 0\n"
    "\n"
    "    func run() {\n"
    "        self.stageOne()\n"
    "    }\n"
    "\n"
    "    func stageOne() {\n"
    "        self.stage = 1\n"
    "        self.stageTwo()\n"
    "    }\n"
    "\n"
    "    func stageTwo() {\n"
    "        self.stage = 2\n"
    "        self.stageThree()\n"
    "    }\n"
    "\n"
    "    func stageThree() {\n"
    "        self.stage = 3\n"
    "        self.stageFour()\n"
    "    }\n"
    "\n"
    "    func stageFour() {\n"
    "        self.stage = 4\n"
    "        self.stageFive()\n"
    "    }\n"
    "\n"
    "    func stageFive() {\n"
    "        self.stage = 5\n"
    "    }\n"
    "}\n"
)

RUST_CHAIN = (
    "struct Pipeline { stage: u32 }\n"
    "\n"
    "impl Pipeline {\n"
    "    pub fn run(&mut self) {\n"
    "        self.stage_one();\n"
    "    }\n"
    "\n"
    "    fn stage_one(&mut self) {\n"
    "        self.stage = 1;\n"
    "        self.stage_two();\n"
    "    }\n"
    "\n"
    "    fn stage_two(&mut self) {\n"
    "        self.stage = 2;\n"
    "        self.stage_three();\n"
    "    }\n"
    "\n"
    "    fn stage_three(&mut self) {\n"
    "        self.stage = 3;\n"
    "        self.stage_four();\n"
    "    }\n"
    "\n"
    "    fn stage_four(&mut self) {\n"
    "        self.stage = 4;\n"
    "        self.stage_five();\n"
    "    }\n"
    "\n"
    "    fn stage_five(&mut self) {\n"
    "        self.stage = 5;\n"
    "    }\n"
    "}\n"
)

SWIFT_GETTERS = (
    "struct Person {\n"
    "    var first: String\n"
    "    var last: String\n"
    '    var name: String { first + " " + last }\n'
    "    var label: String { name }\n"
    "    func greeting() -> String { name }\n"
    "}\n"
)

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

PY_BOX = (
    "class Box:\n"
    "    def name(self):\n"
    "        return self._name\n"
    "\n"
    "    def reset(self):\n"
    "        self._name = None\n"
    "\n"
    "    def size(self) -> int:\n"
    "        return len(self._name)\n"
)


# [L0] Call-Depth Messages For One Source, Using The Default Rule Set
def call_depth_findings(source: str, path: str) -> list[str]:
    return [v.message for v in check_source(source, path) if v.category == "call-depth"]


# [L0] The Members Of A Source's First Type, Keyed By Name, And Their Call Edges
def type_members(source: str, path: str):
    block = parse(source, path).blocks[0]
    domain = order_domains(block)[1]
    members = {entry.name: entry for entry in domain.members}
    return block, domain, members


class AccessorShapeTests(unittest.TestCase):
    def test_swift_stage_chain_members_are_not_accessors(self) -> None:
        block, _, members = type_members(SWIFT_CHAIN, "Pipeline.swift")
        for name in ("stageOne", "stageTwo", "stageThree", "stageFour", "stageFive"):
            self.assertFalse(is_short_getter(block, members[name]), name)

    def test_rust_stage_chain_members_are_not_accessors(self) -> None:
        block, _, members = type_members(RUST_CHAIN, "src/pipeline.rs")
        for name in ("stage_one", "stage_two", "stage_three", "stage_four", "stage_five"):
            self.assertFalse(is_short_getter(block, members[name]), name)

    def test_method_without_return_value_is_not_an_accessor(self) -> None:
        block, _, members = type_members(PY_BOX, "box.py")
        self.assertFalse(is_short_getter(block, members["reset"]))

    def test_rust_mut_self_method_is_not_an_accessor(self) -> None:
        block, _, members = type_members(RUST_CALLS_WRITER, "src/bag.rs")
        self.assertFalse(is_short_getter(block, members["grow"]))

    def test_python_getter_returning_a_value_is_an_accessor(self) -> None:
        block, _, members = type_members(PY_BOX, "box.py")
        self.assertTrue(is_short_getter(block, members["name"]))

    def test_python_getter_with_declared_return_is_an_accessor(self) -> None:
        block, _, members = type_members(PY_BOX, "box.py")
        self.assertTrue(is_short_getter(block, members["size"]))

    def test_rust_real_getters_are_accessors(self) -> None:
        block, _, members = type_members(RUST_GETTERS, "src/bag.rs")
        self.assertTrue(is_short_getter(block, members["len"]))

    def test_swift_real_computed_properties_are_accessors(self) -> None:
        block, _, members = type_members(SWIFT_GETTERS, "Person.swift")
        self.assertTrue(is_short_getter(block, members["name"]))
        self.assertTrue(is_short_getter(block, members["label"]))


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


class StageChainFindingTests(unittest.TestCase):
    def test_swift_six_stage_chain_reports_call_depth_again(self) -> None:
        self.assertTrue(call_depth_findings(SWIFT_CHAIN, "Pipeline.swift"))

    def test_rust_six_stage_chain_reports_call_depth_again(self) -> None:
        self.assertTrue(call_depth_findings(RUST_CHAIN, "src/pipeline.rs"))

    def test_real_getters_report_no_call_depth(self) -> None:
        self.assertEqual(call_depth_findings(SWIFT_GETTERS, "Person.swift"), [])
        self.assertEqual(call_depth_findings(RUST_GETTERS, "src/bag.rs"), [])


if __name__ == "__main__":
    unittest.main()
