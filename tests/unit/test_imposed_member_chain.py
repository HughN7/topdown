"""F12: a member entered from outside its type (unresolved framework conformance, never called
in the file) is still a node and a caller, so the chain below it is measured. Only its own
missing tier tag is waived.
"""

from __future__ import annotations

import unittest

from tests.unit._oracle import check_source

SWIFT_CHAIN = """
final class FeedViewModel: ObservableObject {
    func refresh() { reload() }
    private func reload() { print("r"); fetch() }
    private func fetch() { print("f"); normalize() }
    private func normalize() { print("n"); dedupe() }
    private func dedupe() { print("a"); print("b"); print("c"); print("d") }
}
"""

RUST_CHAIN = """
struct Feed { items: Vec<u32> }

impl ExternalTrait for Feed {
    fn refresh(&self) { self.reload(); }
}

impl Feed {
    fn reload(&self) { println!("r"); self.fetch(); }
    fn fetch(&self) { println!("f"); self.normalize(); }
    fn normalize(&self) { println!("n"); self.dedupe(); }
    fn dedupe(&self) { println!("a"); println!("b"); println!("c"); println!("d"); }
}
"""

SWIFT_SHORT = """
final class FeedViewModel: ObservableObject {
    // [entry]
    func refresh() { reload() }
    private func reload() { fetch() }
    private func fetch() { print("x") }
}
"""

SWIFT_UNTAGGED_ROOT = SWIFT_SHORT.replace("    // [entry]\n", "")


def _depth(source: str, path: str) -> list[str]:
    return [v.message for v in check_source(source, path) if v.category == "call-depth"]


def _tier_tag_lines(source: str, path: str) -> list[int]:
    found = check_source(source, path)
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
        tagged_callee = SWIFT_UNTAGGED_ROOT.replace(
            "    private func reload()", "    // [entry]\n    private func reload()"
        )
        self.assertEqual(len(_tier_tag_lines(tagged_callee, "Feed.swift")), 1)

    def test_short_chain_stays_clean(self) -> None:
        self.assertEqual(_depth(SWIFT_SHORT, "Feed.swift"), [])


if __name__ == "__main__":
    unittest.main()
