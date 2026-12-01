"""F12: a member entered from outside its type (unresolved framework conformance, never called
in the file) is still a node and a caller, so the chain below it is measured. Only its own
missing tier tag is waived.
"""

from __future__ import annotations

import unittest

from tests.unit._oracle import check_source

TIER_TAGS_ON_TOML = "[thresholds]\nrequire_tier_tags = true\n"

SWIFT_CHAIN = """
final class FeedViewModel: ObservableObject {
    func refresh() { reload() }
    private func reload() { fetch() }
    private func fetch() { normalize() }
    private func normalize() { dedupe() }
    private func dedupe() { print("x") }
}
"""

RUST_CHAIN = """
struct Feed { items: Vec<u32> }

impl ExternalTrait for Feed {
    fn refresh(&self) { self.reload(); }
}

impl Feed {
    fn reload(&self) { self.fetch(); }
    fn fetch(&self) { self.normalize(); }
    fn normalize(&self) { self.dedupe(); }
    fn dedupe(&self) { println!("x"); }
}
"""

SWIFT_SHORT = """
final class FeedViewModel: ObservableObject {
    // [L0]
    func refresh() { reload() }
    // [L1]
    private func reload() { fetch() }
    // [L2]
    private func fetch() { print("x") }
}
"""

SWIFT_UNTAGGED_ROOT = SWIFT_SHORT.replace("    // [L0]\n", "")


def _depth(source: str, path: str) -> list[str]:
    return [v.message for v in check_source(source, path) if v.category == "call-depth"]


def _tier_tag_lines(source: str, path: str) -> list[int]:
    found = check_source(source, path, TIER_TAGS_ON_TOML)
    return [v.line for v in found if v.category == "tier-tag"]


class ImposedMemberChainTests(unittest.TestCase):
    def test_swift_unresolved_conformance_chain_fires_call_depth(self) -> None:
        messages = _depth(SWIFT_CHAIN, "Feed.swift")
        self.assertTrue(any("'refresh' reaches call depth" in text for text in messages), messages)

    def test_rust_external_trait_impl_chain_fires_call_depth(self) -> None:
        messages = _depth(RUST_CHAIN, "src/feed.rs")
        self.assertTrue(any("'refresh' reaches call depth" in text for text in messages), messages)

    def test_imposed_member_own_missing_tier_tag_stays_exempt(self) -> None:
        self.assertEqual(_tier_tag_lines(SWIFT_UNTAGGED_ROOT, "Feed.swift"), [])

    def test_callee_below_imposed_member_is_still_tag_checked(self) -> None:
        untagged = SWIFT_SHORT.replace("    // [L1]\n", "")
        self.assertEqual(len(_tier_tag_lines(untagged, "Feed.swift")), 1)

    def test_short_chain_stays_clean(self) -> None:
        self.assertEqual(_depth(SWIFT_SHORT, "Feed.swift"), [])


if __name__ == "__main__":
    unittest.main()
