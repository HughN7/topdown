"""Tier-tag comments above type members are collected like tags above top-level functions (R8)."""

from __future__ import annotations

import unittest

from tests.unit._oracle import parse


class MemberTagCollectionTests(unittest.TestCase):
    def test_python_method_tags_are_collected(self) -> None:
        src = (
            "class Runner:\n"
            "    # [L0] Run\n"
            "    def run(self, n):\n"
            "        return self._step(n)\n"
            "\n"
            "    # [L1] Step\n"
            "    def _step(self, n):\n"
            "        return n\n"
        )
        block = parse(src, "r.py").blocks[0]
        self.assertEqual(block.declared_tags[("run", 3)], 0)
        self.assertEqual(block.declared_tags[("_step", 7)], 1)

    def test_swift_method_tag_is_collected(self) -> None:
        src = (
            "final class Cart {\n"
            "    // [L1] Total\n"
            "    func total() -> Int {\n"
            "        return 1\n"
            "    }\n"
            "}\n"
        )
        block = parse(src, "Cart.swift").blocks[0]
        self.assertEqual(block.declared_tags[("total", 3)], 1)

    def test_rust_method_tag_is_collected(self) -> None:
        src = (
            "struct C;\n"
            "\n"
            "impl C {\n"
            "    // [L2] Get\n"
            "    fn get(&self) -> u32 {\n"
            "        1\n"
            "    }\n"
            "}\n"
        )
        block = parse(src, "src/c.rs").blocks[0]
        self.assertEqual(block.declared_tags[("get", 5)], 2)

    def test_untagged_method_is_a_key_with_no_tag(self) -> None:
        src = "class K:\n    def go(self):\n        return 1\n"
        block = parse(src, "k.py").blocks[0]
        self.assertIn(("go", 2), block.declared_tags)
        self.assertIsNone(block.declared_tags[("go", 2)])

    def test_multi_tag_method_is_reported_once(self) -> None:
        src = "class K:\n    # [L1] A\n    # [L2] B\n    def go(self):\n        return 1\n"
        block = parse(src, "k.py").blocks[0]
        self.assertEqual(block.multi_tag_keys, frozenset({("go", 4)}))
        self.assertEqual(len(block.multi_tag_violations), 1)
        self.assertEqual(block.multi_tag_violations[0].category, "tier-tag")

    def test_top_level_tag_is_unaffected_by_method_tags(self) -> None:
        src = (
            "class K:\n"
            "    # [L1] M\n"
            "    def m(self):\n"
            "        return 1\n"
            "\n"
            "\n"
            "# [L0] Main\n"
            "def main():\n"
            "    return K().m()\n"
        )
        block = parse(src, "k.py").blocks[0]
        self.assertEqual(block.declared_tags[("main", 8)], 0)
        self.assertEqual(block.declared_tags[("m", 3)], 1)


if __name__ == "__main__":
    unittest.main()
