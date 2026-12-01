"""CANON-01 tier tags: [L0] is the effect layer (valid under all-[L0] callers at any height)."""

from __future__ import annotations

import unittest

from tests.unit._oracle import check_source

CONFIG = 'order = "callers-first"\n[thresholds]\nrequire_tier_tags = true\n'

CHAIN = """// [L0] Connect And Recover
export async function startPort(name: string): Promise<boolean> {
  const ok = await connect(name);
  console.info("connected", ok);
  return ok;
}

// [L0] Open The Port
async function connect(name: string): Promise<boolean> {
  const port = await fetch(name);
  console.info("opened", port.status);
  return isHealthy(port.status);
}

// [L3] Pure Status Rule
function isHealthy(status: number): boolean {
  return status >= 200 && status < 300;
}
"""


def tier_messages(source: str) -> list[str]:
    found = check_source(source, "chain.ts", CONFIG)
    return [item.message for item in found if item.category == "tier-tag"]


def retag(source: str, old: str, new: str) -> str:
    return source.replace(old, new)


class EffectLayerTests(unittest.TestCase):
    def test_l0_chain_with_honest_tags_is_clean(self) -> None:
        self.assertEqual(tier_messages(CHAIN), [])

    def test_leaf_under_an_l0_chain_accepts_l1_to_l3_and_l0(self) -> None:
        for tier in ("L0", "L1", "L2", "L3"):
            with self.subTest(tier=tier):
                source = retag(CHAIN, "// [L3] Pure Status Rule", f"// [{tier}] Pure Status Rule")
                self.assertEqual(tier_messages(source), [])

    def test_l0_under_an_l1_caller_is_still_flagged(self) -> None:
        source = retag(CHAIN, "// [L0] Connect And Recover", "// [L1] Connect And Recover")
        self.assertTrue(any("'connect'" in message for message in tier_messages(source)))

    def test_l0_under_an_l3_caller_is_still_flagged(self) -> None:
        source = retag(CHAIN, "// [L0] Connect And Recover", "// [L3] Connect And Recover")
        self.assertTrue(tier_messages(source))

    def test_honest_tagging_is_never_worse_than_false_l1(self) -> None:
        lie = retag(CHAIN, "// [L0] Open The Port", "// [L1] Open The Port")
        self.assertLessEqual(len(tier_messages(CHAIN)), len(tier_messages(lie)))


if __name__ == "__main__":
    unittest.main()
