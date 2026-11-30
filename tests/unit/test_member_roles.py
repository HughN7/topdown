"""Member roles: UI-element members, computed properties and receiver-only parameters."""

from __future__ import annotations

import unittest

from tests.unit._oracle import parse
from topdown.core.models import FunctionEntry, ParsedBlock
from topdown.core.roles.members import (
    has_only_receiver_parameters,
    is_computed_property,
    is_ui_element_member,
    returns_ui_element,
)
from topdown.core.rules import llm01_fragments

SHELF = (
    "struct Shelf: View {\n"
    "    var count: Int {\n"
    "        items.count\n"
    "    }\n"
    "\n"
    "    var body: some View {\n"
    '        Text("a")\n'
    "    }\n"
    "\n"
    "    func badge() -> some View {\n"
    '        Text("n")\n'
    "    }\n"
    "\n"
    "    func title(_ n: Int) -> String {\n"
    '        return "t"\n'
    "    }\n"
    "}\n"
)
RUST = (
    "struct L { n: u32 }\n"
    "\n"
    "impl L {\n"
    "    fn len(&self) -> u32 { self.n }\n"
    "    fn at(&self, i: u32) -> u32 { i }\n"
    "    fn view(&self) -> impl IntoElement { div() }\n"
    "}\n"
)
PY = (
    "class K:\n"
    "    @property\n"
    "    def size(self):\n"
    "        return 1\n"
    "\n"
    "    def at(self, i):\n"
    "        return i\n"
)
UI_HELPER = (
    "struct Shelf: View {\n"
    "    var body: some View {\n"
    "        Text(badge())\n"
    "    }\n"
    "\n"
    "    private func badge() -> some View {\n"
    '        Text("n")\n'
    "    }\n"
    "}\n"
)
PLAIN_HELPER = (
    "struct Shelf: View {\n"
    "    var body: some View {\n"
    "        Text(label(1))\n"
    "    }\n"
    "\n"
    "    private func label(_ n: Int) -> String {\n"
    '        return "n"\n'
    "    }\n"
    "}\n"
)


# [L0] The Parsed Block And Its Member Functions Keyed By Name
def members_of(src: str, path: str) -> tuple[ParsedBlock, dict[str, FunctionEntry]]:
    block = parse(src, path).blocks[0]
    return block, {entry.name: entry for entry in block.member_functions}


# [L0] Start Lines That single-use-tiny Flags In One Source
def single_use_flagged_lines(src: str, path: str) -> set[int]:
    block = parse(src, path).blocks[0]
    return {violation.line for violation in llm01_fragments.check_single_use_tiny(block).violations}


class MemberRoleTests(unittest.TestCase):
    def test_swift_ui_element_members(self) -> None:
        block, members = members_of(SHELF, "Shelf.swift")
        self.assertTrue(is_ui_element_member(block, members["body"]))
        self.assertTrue(is_ui_element_member(block, members["badge"]))
        self.assertFalse(is_ui_element_member(block, members["count"]))
        self.assertFalse(is_ui_element_member(block, members["title"]))

    def test_swift_returns_ui_element_reads_the_computed_property_header(self) -> None:
        block, members = members_of(SHELF, "Shelf.swift")
        self.assertTrue(returns_ui_element(block, members["body"]))
        self.assertTrue(returns_ui_element(block, members["badge"]))
        self.assertFalse(returns_ui_element(block, members["count"]))

    def test_swift_computed_property(self) -> None:
        block, members = members_of(SHELF, "Shelf.swift")
        self.assertTrue(is_computed_property(block, members["count"]))
        self.assertTrue(is_computed_property(block, members["body"]))
        self.assertFalse(is_computed_property(block, members["title"]))

    def test_swift_receiver_only_parameters(self) -> None:
        block, members = members_of(SHELF, "Shelf.swift")
        self.assertTrue(has_only_receiver_parameters(block, members["count"].node))
        self.assertTrue(has_only_receiver_parameters(block, members["badge"].node))
        self.assertFalse(has_only_receiver_parameters(block, members["title"].node))

    def test_rust_receiver_only_parameters(self) -> None:
        block, members = members_of(RUST, "lib.rs")
        self.assertTrue(has_only_receiver_parameters(block, members["len"].node))
        self.assertFalse(has_only_receiver_parameters(block, members["at"].node))

    def test_rust_ui_element_member(self) -> None:
        block, members = members_of(RUST, "lib.rs")
        self.assertTrue(is_ui_element_member(block, members["view"]))

    def test_python_receiver_only_and_no_computed_property(self) -> None:
        block, members = members_of(PY, "k.py")
        self.assertTrue(has_only_receiver_parameters(block, members["size"].node))
        self.assertFalse(has_only_receiver_parameters(block, members["at"].node))
        self.assertFalse(is_computed_property(block, members["size"]))

    def test_single_use_tiny_still_exempts_ui_helpers(self) -> None:
        ui_flagged = single_use_flagged_lines(UI_HELPER, "Shelf.swift")
        _, ui_members = members_of(UI_HELPER, "Shelf.swift")
        self.assertNotIn(ui_members["badge"].start_line, ui_flagged)
        plain_flagged = single_use_flagged_lines(PLAIN_HELPER, "Shelf.swift")
        _, plain_members = members_of(PLAIN_HELPER, "Shelf.swift")
        self.assertIn(plain_members["label"].start_line, plain_flagged)
