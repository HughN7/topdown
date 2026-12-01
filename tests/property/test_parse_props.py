"""Property 3: parse plus every rule returns without raising, for any bytes in any language."""

from __future__ import annotations

import unittest

from tests.property._runs import config_from, findings_of
from tests.support.hypothesis_profiles import require_hypothesis

require_hypothesis()

from hypothesis import given  # noqa: E402
from hypothesis import strategies as st  # noqa: E402

from topdown.core.specs import EXTENSION_TO_SPEC  # noqa: E402

SUFFIXES = [*sorted(EXTENSION_TO_SPEC), ".svelte"]
SNIPPETS = {
    ".svelte": (
        '<script lang="ts">\n  let count = 0;\n  function bump() { count += 1; }\n</script>\n'
        "<button on:click={bump}>{count}</button>\n"
    ),
    ".py": (
        "import os\n\n\ndef run(a, b):\n    if a:\n"
        "        return [x for x in b if x]\n    return None\n"
    ),
    ".ts": "export function run(a: number, b: string[]): number {\n  return a + b.length;\n}\n",
    ".rs": "fn run(a: i32, b: &[i32]) -> i32 {\n    match a { 0 => 1, _ => b.len() as i32 }\n}\n",
    ".swift": (
        "func run(_ a: Int, b: [Int]) -> Int {\n"
        "    guard a > 0 else { return 0 }\n    return b.count\n}\n"
    ),
    ".go": (
        "package main\n\nfunc run(a int, b []int) int {\n"
        "\tif a > 0 {\n\t\treturn len(b)\n\t}\n\treturn 0\n}\n"
    ),
    ".c": "int run(int a, const int *b) {\n  if (a) { return b[0]; }\n  return 0;\n}\n",
    ".zig": (
        "pub fn run(a: i32, b: []const i32) i32 {\n"
        "    if (a > 0) return @intCast(b.len);\n    return 0;\n}\n"
    ),
}
SNIPPET_FOR = {".js": ".ts", ".jsx": ".ts", ".tsx": ".ts", ".mjs": ".ts", ".cjs": ".ts", ".h": ".c"}
CONFIGS = ("", 'order = "callees-first"\n', "[thresholds]\nrequire_tier_tags = false\n")


# [L0] A Valid Snippet Of The File's Language With Random Bytes Spliced In Or Cut Out
def damaged(suffix: str, junk: bytes, start: int, width: int) -> str:
    snippet = SNIPPETS[SNIPPET_FOR.get(suffix, suffix)].encode()
    cut = start % (len(snippet) + 1)
    return (snippet[:cut] + junk + snippet[cut + width :]).decode("utf-8", errors="replace")


class ParseAndRulesNeverRaise(unittest.TestCase):
    @given(st.sampled_from(SUFFIXES), st.binary(max_size=300), st.sampled_from(CONFIGS))
    def test_any_bytes(self, suffix: str, raw: bytes, toml_text: str) -> None:
        source = raw.decode("utf-8", errors="replace")
        findings_of(source, f"pkg/mod{suffix}", config_from(toml_text))

    @given(
        st.sampled_from(SUFFIXES),
        st.binary(max_size=12),
        st.integers(min_value=0, max_value=400),
        st.integers(min_value=0, max_value=40),
    )
    def test_damaged_valid_code(self, suffix: str, junk: bytes, start: int, width: int) -> None:
        findings_of(damaged(suffix, junk, start, width), f"pkg/mod{suffix}")


if __name__ == "__main__":
    unittest.main()
