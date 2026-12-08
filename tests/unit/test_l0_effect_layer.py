"""CANON-01 effect layer: [entry] under all-[entry] callers stays in the outer layer."""

from __future__ import annotations

import unittest

from tests.unit._oracle import check_source, outline_rows, parse
from topdown.core.rules.canon01_chains import compute_all_pairs_longest_paths
from topdown.core.rules.canon01_effect_layer import depth_below_effect_layer, effect_layer_of

CHAIN = """// [entry] Connect And Recover
export async function startPort(name: string): Promise<boolean> {
  const ok = await connect(name);
  console.info("connected", ok);
  return ok;
}

// [entry] Open The Port
async function connect(name: string): Promise<boolean> {
  const port = await fetch(name);
  console.info("opened", port.status);
  return isHealthy(port.status);
}

// Pure Status Rule
function isHealthy(status: number): boolean {
  if (status < 200) return false;
  if (status >= 300) return false;
  return true;
}
"""


def canon01_pairs(source: str, path: str = "chain.ts") -> list[tuple[str, str]]:
    found = check_source(source, path)
    return [(item.symbol, item.category) for item in found if item.rule == "CANON-01"]


class EffectLayerTests(unittest.TestCase):
    def test_entry_chain_and_untagged_leaf_are_clean(self) -> None:
        self.assertEqual(check_source(CHAIN, "chain.ts"), [])

    def test_leaf_under_entry_chain_accepts_entry_or_untagged(self) -> None:
        tagged = CHAIN.replace("// Pure Status Rule", "// [entry] Status Probe")
        self.assertEqual(check_source(tagged, "chain.ts"), [])

    def test_entry_under_untagged_caller_flags_caller_and_callee(self) -> None:
        source = CHAIN.replace("// [entry] Connect And Recover\n", "")
        self.assertEqual(
            canon01_pairs(source),
            [("startPort", "l0-caller"), ("connect", "tier-tag")],
        )

    def test_direct_edge_masked_by_longer_path_still_flags_both_entries(self) -> None:
        source = (
            "def entry_a(count: int) -> int:\n"
            "    return mid_b(count) + leaf_c(count)\n\n"
            "# [entry] Middle\n"
            "def mid_b(count: int) -> int:\n"
            "    return leaf_c(count)\n\n"
            "# [entry] Leaf\n"
            "def leaf_c(count: int) -> int:\n"
            "    return count + 1\n"
        )
        self.assertEqual(
            canon01_pairs(source, "masked.py"),
            [
                ("entry_a", "l0-caller"),
                ("entry_a", "l0-caller"),
                ("mid_b", "tier-tag"),
                ("leaf_c", "tier-tag"),
            ],
        )

    def test_effect_layer_is_transitive_below_untagged_caller(self) -> None:
        source = (
            "def untagged_top(count: int) -> int:\n"
            "    return first_entry(count)\n\n"
            "# [entry] First\n"
            "def first_entry(count: int) -> int:\n"
            "    return second_entry(count)\n\n"
            "# [entry] Second\n"
            "def second_entry(count: int) -> int:\n"
            "    return pure_leaf(count)\n\n"
            "def pure_leaf(count: int) -> int:\n"
            "    return count + 1\n"
        )
        self.assertEqual(
            canon01_pairs(source, "transitive.py"),
            [
                ("untagged_top", "l0-caller"),
                ("first_entry", "tier-tag"),
                ("second_entry", "tier-tag"),
            ],
        )

    def test_mutual_entry_cycle_preserves_depth_below_effect_layer(self) -> None:
        source = (
            "# [entry] Alpha\n"
            "def alpha(flag: bool) -> int:\n"
            "    return beta(False) if flag else 0\n\n"
            "# [entry] Beta\n"
            "def beta(flag: bool) -> int:\n"
            "    return alpha(True) if flag else helper()\n\n"
            "def helper() -> int:\n"
            "    return 1\n"
        )
        block = parse(source, "cycle.py").blocks[0]
        keys = [(fn.name, fn.start_line) for fn in block.top_functions]
        dist = compute_all_pairs_longest_paths(keys, block.call_graph)
        layer = effect_layer_of(keys, dist, block.declared_tags, block.call_graph)
        helper_key = next(key for key in keys if key[0] == "helper")
        self.assertGreater(depth_below_effect_layer(helper_key, layer), 0)
        rows = {row["name"]: row for row in outline_rows(source, "cycle.py")}
        self.assertNotIn("L0", rows["helper"]["valid_tiers"])


if __name__ == "__main__":
    unittest.main()
