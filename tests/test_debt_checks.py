"""Unit tests for Wave 5 AST debt checks and cyclomatic complexity."""

from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

HAS_TREE_SITTER = (
    importlib.util.find_spec("tree_sitter") is not None
    and importlib.util.find_spec("tree_sitter_language_pack") is not None
)


@unittest.skipUnless(HAS_TREE_SITTER, "Optional tree-sitter engine dependencies not installed")
class TestDebtChecks(unittest.TestCase):
    def test_cyclomatic_complexity_hotspots_and_mass(self) -> None:
        from engine.debt_checks import collect_file_cc_hotspots

        branches = "\n".join(f"    if x == {i} and y > {i}:\n        return {i}" for i in range(6))
        src = (
            "# [L2] Branchy\n"
            "def branchy(x: int, y: int) -> int:\n"
            f"{branches}\n"
            "    def nested(z: int) -> int:\n"
            "        if z > 0 and z < 9:\n            return z\n        return 0\n"
            "    return 0\n"
        )
        hotspots, mass = collect_file_cc_hotspots(src, "src/calc.py")
        self.assertEqual(len(hotspots), 1)
        self.assertEqual(hotspots[0].name, "branchy")
        self.assertEqual(hotspots[0].cc, 13)  # 1 + 6*(if) + 6*(and); stops at nested fn
        self.assertGreater(mass, 0.0)

        svelte_branchy = (
            '<script lang="ts">\n'
            "  export function runMany(x: number, y: number): number {\n"
            + "\n".join(f"    if (x === {i} && y > {i}) {{ return {i}; }}" for i in range(6))
            + "\n    return 0;\n  }\n</script>\n"
        )
        sv_hotspots, sv_mass = collect_file_cc_hotspots(svelte_branchy, "src/Calc.svelte")
        self.assertEqual(len(sv_hotspots), 1)
        self.assertEqual(sv_hotspots[0].name, "runMany")
        self.assertEqual(sv_hotspots[0].cc, 13)
        self.assertGreater(sv_mass, 0.0)

    def test_type_laundering_and_unlinked_todo(self) -> None:
        from engine.analyzer import analyze_source

        ts_src = (
            "// TODO: clean cast before merge\n"
            "// TODO(#123): tracked issue\n"
            "// TODO(PROJ-42): tracked jira\n"
            "export function decode(raw: unknown): number {\n"
            "  const a = raw as unknown as number;\n"
            "  const b = <number><any>raw;\n"
            "  const c = raw as number;\n"
            "  const tuple = [1, 2] as const;\n"
            "  return a + b + c + tuple[0];\n"
            "}\n"
        )
        viols = analyze_source(ts_src, "src/decode.ts")
        self.assertEqual(
            [(v.line, v.rule, v.category) for v in viols if v.category in {"unlinked-todo", "type-laundering"}],
            [
                (1, "LLM-06", "unlinked-todo"),
                (5, "CANON-03", "type-laundering"),
                (6, "CANON-03", "type-laundering"),
            ],
        )
        self.assertEqual(analyze_source("# TODO: test fixture\n", "tests/test_sample.py"), [])

        svelte_ts = (
            '<script lang="ts">\n'
            "  // FIXME: remove cast\n"
            "  export function parseItem(raw: unknown): number {\n"
            "    const first = (raw as unknown) as number;\n"
            "    const second = raw as unknown as any as number;\n"
            "    return first + second;\n"
            "  }\n"
            "</script>\n"
        )
        sv_viols = analyze_source(svelte_ts, "src/Item.svelte")
        self.assertEqual(
            [(v.line, v.rule, v.category) for v in sv_viols if v.category in {"unlinked-todo", "type-laundering"}],
            [
                (2, "LLM-06", "unlinked-todo"),
                (4, "CANON-03", "type-laundering"),
                (5, "CANON-03", "type-laundering"),
            ],
        )

    def test_dead_private_flags_and_strict_false_positive_guards(self) -> None:
        from engine.analyzer import analyze_source

        py_src = (
            "__all__ = ['_exported_private']\n\n"
            "# [L0] Runner\n"
            "def run(items: list[int]) -> int:\n"
            "    return sum(map(_callback, items))\n\n"
            "# [L3] Callback ref\n"
            "def _callback(x: int) -> int:\n    return x + 1\n\n"
            "# [L3] Decorated\n"
            "@lru_cache\n"
            "def _cached(x: int) -> int:\n    return x + 2\n\n"
            "# [L3] Dunder\n"
            "def __repr__() -> str:\n    return 'x'\n\n"
            "# [L3] Exported\n"
            "def _exported_private() -> int:\n    return 1\n\n"
            "# [L3] Dead\n"
            "def _unused_helper() -> int:\n    return 2\n"
        )
        py_dead = [v for v in analyze_source(py_src, "src/mod.py") if v.category == "dead-private"]
        self.assertEqual([v.message.split("'")[1] for v in py_dead], ["_unused_helper"])

        svelte_src = (
            '<script lang="ts">\n'
            "  function handleClick(): number { return 1; }\n"
            "  function deadLocal(): number { return 2; }\n"
            "</script>\n"
            "<button onclick={handleClick}>Go</button>\n"
        )
        sv_dead = [v for v in analyze_source(svelte_src, "src/Btn.svelte") if v.category == "dead-private"]
        self.assertEqual([v.message.split("'")[1] for v in sv_dead], ["deadLocal"])

        svelte_cross_script = (
            '<script module lang="ts">\n'
            "  function sharedModuleHelper(val: number): number { return val + 1; }\n"
            "  function unusedModuleHelper(): number { return 0; }\n"
            "</script>\n"
            '<script lang="ts">\n'
            "  function handleTap(): number { return sharedModuleHelper(1); }\n"
            "</script>\n"
            "<button onclick={handleTap}>Tap</button>\n"
        )
        sv_cross_dead = [v for v in analyze_source(svelte_cross_script, "src/Cross.svelte") if v.category == "dead-private"]
        self.assertEqual([v.message.split("'")[1] for v in sv_cross_dead], ["unusedModuleHelper"])

        rust_src = (
            "// [L0] Entry\n"
            "fn main() {}\n"
            "#[test]\nfn helper_test() {}\n"
            "#[inline]\nfn attr_helper() {}\n"
            "// [L3] Dead\n"
            "fn unused_rust() -> i32 { 1 }\n"
        )
        rs_dead = [v for v in analyze_source(rust_src, "src/lib.rs") if v.category == "dead-private"]
        self.assertEqual([v.message.split("'")[1] for v in rs_dead], ["unused_rust"])

        swift_src = (
            "// [L3] Internal\n"
            "func internalHelper() -> Int { 1 }\n"
            "// [L3] Dead\n"
            "private func unusedSwift() -> Int { 2 }\n"
        )
        sw_dead = [v for v in analyze_source(swift_src, "Sources/App.swift") if v.category == "dead-private"]
        self.assertEqual([v.message.split("'")[1] for v in sw_dead], ["unusedSwift"])

        go_src = "package demo\n// [L3] Package local\nfunc pkgHelper() int { return 1 }\n"
        self.assertEqual([v for v in analyze_source(go_src, "pkg/util.go") if v.category == "dead-private"], [])

        ts_src = (
            "// [L0] Mapper\n"
            "export function mapAll(items: number[]): number[] {\n"
            "  return items.map(_mapper);\n"
            "}\n"
            "// [L3] Callback\n"
            "function _mapper(x: number): number { return x + 1; }\n"
            "// [L3] Dead\n"
            "function _deadTs(): number { return 0; }\n"
        )
        ts_dead = [v for v in analyze_source(ts_src, "src/mapper.ts") if v.category == "dead-private"]
        self.assertEqual([v.message.split("'")[1] for v in ts_dead], ["_deadTs"])


if __name__ == "__main__":
    unittest.main()
