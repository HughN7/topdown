"""M1.7: CANON-01/tier-tag covers type members (R8)."""

from __future__ import annotations

import unittest

from tests.unit._oracle import check_source
from tests.unit.test_member_tier_graph import PYTHON, RUST

ON = "[thresholds]\nrequire_tier_tags = true\n"

LOADER = """final class Loader {
    func run(_ seed: Int) -> Int {
        let start = seed + 1
        let next = start * 2
        return load(next)
    }

    func load(_ seed: Int) -> Int {
        let raw = seed + 1
        let next = raw * 2
        return parse(next)
    }

    func parse(_ raw: Int) -> Int {
        let value = raw + 1
        let next = value * 2
        return next
    }
}
"""

TAGGED = (
    LOADER.replace("    func run", "    // [L0] Run\n    func run")
    .replace("    func load", "    // [L1] Load\n    func load")
    .replace("    func parse", "    // [L2] Parse\n    func parse")
)

VIEW = (
    "struct V: View {\n    var body: some View {\n        Text(title(1))\n    }\n\n"
    "    func title(_ n: Int) -> String {\n        let a = String(n)\n"
    '        let b = a + "!"\n        return b\n    }\n}\n'
)


def tag_lines(src: str, path: str) -> list[int]:
    return sorted(v.line for v in check_source(src, path, ON) if v.category == "tier-tag")


class MemberTierTagTests(unittest.TestCase):
    def test_untagged_members_are_flagged(self) -> None:
        self.assertEqual(tag_lines(LOADER, "Loader.swift"), [2, 8, 14])

    def test_tagged_members_are_clean(self) -> None:
        self.assertEqual(tag_lines(TAGGED, "Loader.swift"), [])

    def test_contradicting_member_tag_is_flagged(self) -> None:
        bad = TAGGED.replace("// [L2] Parse", "// [L1] Parse")
        self.assertIn(17, tag_lines(bad, "Loader.swift"))

    def test_rust_exempt_members_need_no_tag(self) -> None:
        self.assertEqual(tag_lines(RUST, "src/list.rs"), [8, 14])

    def test_python_property_needs_no_tag(self) -> None:
        self.assertEqual(tag_lines(PYTHON, "store.py"), [6, 11])

    def test_single_member_after_exemptions_needs_no_tag(self) -> None:
        self.assertEqual(tag_lines(VIEW, "V.swift"), [])

    def test_test_files_are_exempt(self) -> None:
        self.assertEqual(tag_lines(LOADER, "Tests/LoaderTests.swift"), [])


if __name__ == "__main__":
    unittest.main()
