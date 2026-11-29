"""M1.8: CANON-01/call-depth follows same-type member calls and names the orchestrator fix."""

from __future__ import annotations

import unittest

from tests.unit._oracle import check_source
from topdown.core.rules.canon01_tiers import deepest_chain

CHAIN_RS = (
    "fn step1() -> u32 { step2() + 1 }\nfn step2() -> u32 { step3() + 1 }\n"
    "fn step3() -> u32 { step4() + 1 }\nfn step4() -> u32 { step5() + 1 }\n"
    "fn step5() -> u32 { step6() + 1 }\nfn step6() -> u32 { 1 }\n"
)

SWIFT = """final class Pipeline {
    func run(_ seed: Int) -> Int {
        let start = seed + 1
        let next = start * 2
        return self.load(next)
    }

    func load(_ seed: Int) -> Int {
        let raw = seed + 1
        let next = raw * 2
        return parse(next)
    }

    func parse(_ raw: Int) -> Int {
        let value = raw + 1
        let next = value * 2
        return validate(next)
    }

    func validate(_ value: Int) -> Int {
        let checked = value + 1
        let next = checked * 2
        return store(next)
    }

    func store(_ value: Int) -> Int {
        let saved = value + 1
        let next = saved * 2
        return next
    }
}
"""

RUST_JOB = """struct Job { n: u32 }

impl Job {
    pub fn run(&self, seed: u32) -> u32 {
        let start = seed + 1;
        let next = start * 2;
        self.load(next)
    }

    fn load(&self, seed: u32) -> u32 {
        let raw = seed + 1;
        let next = raw * 2;
        Self::parse(next)
    }
}

impl Job {
    fn parse(raw: u32) -> u32 {
        let value = raw + 1;
        let next = value * 2;
        Self::check(next)
    }

    fn check(value: u32) -> u32 {
        let checked = value + 1;
        let next = checked * 2;
        Self::store(next)
    }

    fn store(value: u32) -> u32 {
        let saved = value + 1;
        let next = saved * 2;
        next
    }
}
"""


def depth_msgs(src: str, path: str) -> list[str]:
    found = sorted(check_source(src, path), key=lambda v: v.line)
    return [v.message for v in found if v.category == "call-depth"]


def _msg(name: str, depth: int, chain: str) -> str:
    return (
        f"'{name}' reaches call depth {depth} ({chain}; max L0->L1->L2 + L3 leaf) "
        f"-> call these steps from '{name}' instead of chaining them."
    )


class MemberCallDepthTests(unittest.TestCase):
    def test_free_chain_message_shows_the_fix(self) -> None:
        got = depth_msgs(CHAIN_RS, "src/chain.rs")
        self.assertEqual(
            got,
            [
                _msg("step1", 5, "step1 -> step2 -> step3 -> step4 -> step5 -> step6"),
                _msg("step2", 4, "step2 -> step3 -> step4 -> step5 -> step6"),
            ],
        )

    def test_swift_member_chain_is_counted(self) -> None:
        got = depth_msgs(SWIFT, "Pipeline.swift")
        self.assertEqual(got, [_msg("run", 4, "run -> load -> parse -> validate -> store")])

    def test_calls_into_other_types_are_not_followed(self) -> None:
        src = SWIFT.replace("return parse(next)", "return Parser().parse(next)")
        self.assertEqual(depth_msgs(src, "Pipeline.swift"), [])

    def test_rust_chain_across_two_inherent_impls(self) -> None:
        got = depth_msgs(RUST_JOB, "src/job.rs")
        self.assertEqual(got, [_msg("run", 4, "run -> load -> parse -> check -> store")])

    def test_exempt_start_is_not_reported(self) -> None:
        src = SWIFT.replace(
            "func run(_ seed: Int) -> Int {\n        let start = seed + 1",
            "var body: Int {\n        let start = 1",
        )
        self.assertNotEqual(src, SWIFT)
        self.assertEqual(depth_msgs(src, "Pipeline.swift"), [])

    def test_deepest_chain_is_deterministic(self) -> None:
        graph = {
            ("a", 1): {("c", 3), ("b", 2)},
            ("b", 2): {("d", 4)},
            ("c", 3): {("d", 4)},
            ("d", 4): set(),
        }
        self.assertEqual(deepest_chain(("a", 1), graph), (("a", 1), ("b", 2), ("d", 4)))


if __name__ == "__main__":
    unittest.main()
