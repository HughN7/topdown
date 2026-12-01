"""Unit tests for Wave 5 AST debt checks and cognitive complexity."""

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


from topdown.core.config import TopdownConfig, load_config_from_toml  # noqa: E402
from topdown.core.ir.builder import build_parsed_file  # noqa: E402
from topdown.core.models import CcHotspot, ParsedFile, Violation  # noqa: E402
from topdown.core.rules import canon05_flow  # noqa: E402
from topdown.core.rules.registry import evaluate_parsed_file  # noqa: E402


def _build(source: str, path: str) -> tuple[ParsedFile, TopdownConfig]:
    parsed = build_parsed_file(source, path, "/repo/" + path)
    assert not parsed.parse_errors, parsed.parse_errors
    return parsed, load_config(None)


def load_config(toml_text: str | None) -> TopdownConfig:
    config, error = load_config_from_toml(toml_text, "/repo")
    assert error is None, error
    return config


def analyze_source(source: str, path: str, toml_text: str | None = None) -> list[Violation]:
    parsed, _ = _build(source, path)
    return list(evaluate_parsed_file(parsed, load_config(toml_text)))


def check_file_boundaries(source: str, path: str, toml_text: str | None) -> list[Violation]:
    return [
        entry
        for entry in analyze_source(source, path, toml_text)
        if entry.rule in {"CANON-02", "CANON-08"}
    ]


def collect_file_cc_hotspots(source: str, path: str) -> tuple[tuple[CcHotspot, ...], float]:
    parsed, config = _build(source, path)
    return canon05_flow.collect_cc_hotspots(parsed, config), canon05_flow.complexity_mass(parsed)


@unittest.skipUnless(HAS_TREE_SITTER, "Optional tree-sitter engine dependencies not installed")
class TestDebtChecks(unittest.TestCase):
    def test_cognitive_complexity_hotspots_and_mass(self) -> None:
        branches = "\n".join(f"    if x == {i} and y > {i}:\n        return {i}" for i in range(8))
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
        self.assertEqual(hotspots[0].complexity, 16)  # 8*(if + and run); stops at nested fn
        self.assertGreater(mass, 0.0)

        svelte_branchy = (
            '<script lang="ts">\n'
            "  export function runMany(x: number, y: number): number {\n"
            + "\n".join(f"    if (x === {i} && y > {i}) {{ return {i}; }}" for i in range(8))
            + "\n    return 0;\n  }\n</script>\n"
        )
        sv_hotspots, sv_mass = collect_file_cc_hotspots(svelte_branchy, "src/Calc.svelte")
        self.assertEqual(len(sv_hotspots), 1)
        self.assertEqual(sv_hotspots[0].name, "runMany")
        self.assertEqual(sv_hotspots[0].complexity, 16)
        self.assertGreater(sv_mass, 0.0)

    def test_type_laundering_and_unlinked_todo(self) -> None:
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
            [
                (v.line, v.rule, v.category)
                for v in viols
                if v.category in {"unlinked-todo", "type-laundering"}
            ],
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
            [
                (v.line, v.rule, v.category)
                for v in sv_viols
                if v.category in {"unlinked-todo", "type-laundering"}
            ],
            [
                (2, "LLM-06", "unlinked-todo"),
                (4, "CANON-03", "type-laundering"),
                (5, "CANON-03", "type-laundering"),
            ],
        )

    def test_dead_private_flags_and_strict_false_positive_guards(self) -> None:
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
        # Python module-level `_name` is a warn; only `_unused_helper` survives the guards.
        py_dead = [v for v in analyze_source(py_src, "src/mod.py") if v.category == "dead-private"]
        self.assertEqual(
            [(v.message.split("'")[1], v.level) for v in py_dead], [("_unused_helper", "warn")]
        )

        svelte_src = (
            '<script lang="ts">\n'
            "  function handleClick(): number { return 1; }\n"
            "  function deadLocal(): number { return 2; }\n"
            "</script>\n"
            "<button onclick={handleClick}>Go</button>\n"
        )
        sv_dead = [
            v for v in analyze_source(svelte_src, "src/Btn.svelte") if v.category == "dead-private"
        ]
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
        sv_cross_dead = [
            v
            for v in analyze_source(svelte_cross_script, "src/Cross.svelte")
            if v.category == "dead-private"
        ]
        self.assertEqual([v.message.split("'")[1] for v in sv_cross_dead], ["unusedModuleHelper"])

        rust_src = (
            "// [L0] Entry\n"
            "fn main() {}\n"
            "#[test]\nfn helper_test() {}\n"
            "#[inline]\nfn attr_helper() {}\n"
            "// [L3] Dead\n"
            "fn unused_rust() -> i32 { 1 }\n"
        )
        rs_dead = [
            v for v in analyze_source(rust_src, "src/lib.rs") if v.category == "dead-private"
        ]
        self.assertEqual([v.message.split("'")[1] for v in rs_dead], ["unused_rust"])

        swift_src = (
            "// [L3] Internal\n"
            "func internalHelper() -> Int { 1 }\n"
            "// [L3] Dead\n"
            "private func unusedSwift() -> Int { 2 }\n"
        )
        sw_dead = [
            v
            for v in analyze_source(swift_src, "Sources/App.swift")
            if v.category == "dead-private"
        ]
        self.assertEqual([v.message.split("'")[1] for v in sw_dead], ["unusedSwift"])

        go_src = "package demo\n// [L3] Package local\nfunc pkgHelper() int { return 1 }\n"
        self.assertEqual(
            [v for v in analyze_source(go_src, "pkg/util.go") if v.category == "dead-private"], []
        )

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
        ts_dead = [
            v for v in analyze_source(ts_src, "src/mapper.ts") if v.category == "dead-private"
        ]
        self.assertEqual([v.message.split("'")[1] for v in ts_dead], ["_deadTs"])

    def test_stale_waiver_strict_scoping_and_boundary_order(self) -> None:
        stale_py = (
            '# topdown-ignore(CANON-01, reason="small file for tests")\n'
            '# topdown-ignore(CANON-05, reason="old for tests")\n'
            "def clean_fn(x: int) -> int:\n"
            "    return x + 1\n\n"
            '# topdown-ignore(LLM-08, reason="old for tests")\n'
            "def other_fn(x: int) -> int:\n"
            "    return x + 2\n"
        )
        stale_viols = [v for v in analyze_source(stale_py, "src/stale.py") if v.rule == "CANON-08"]
        self.assertEqual(
            [(v.line, v.rule, v.category) for v in stale_viols],
            [
                (1, "CANON-08", "stale-waiver"),
                (2, "CANON-08", "stale-waiver"),
                (6, "CANON-08", "stale-waiver"),
            ],
        )

        unscoped_py = (
            '# topdown-ignore(CANON-03, reason="manual for tests")\n'
            '# topdown-ignore(CANON-03/arity, reason="manual for tests")\n'
            '# topdown-ignore(LLM-02, reason="manual for tests")\n'
            '# topdown-ignore(LLM-03, reason="manual for tests")\n'
            '# topdown-ignore(LLM-07, reason="manual for tests")\n'
            '# topdown-ignore(CANON-02/bogus, reason="manual for tests")\n'
            '# topdown-ignore(reason="wildcard for tests")\n'
            "def clean_fn(q: int) -> int:\n"
            "    return q + 1\n"
        )
        # Wave 6: Tier-1 rules (CANON-03, LLM-02, LLM-07) now run in-engine, so their unused
        # waivers are reported stale like every other evaluated rule. Unknown categories and the
        # bare wildcard never match, and the LLM-03 waiver is consumed by the real finding.
        self.assertEqual(
            [(v.line, v.rule, v.category) for v in analyze_source(unscoped_py, "src/unscoped.py")],
            [(line_no, "CANON-08", "stale-waiver") for line_no in (1, 2, 3, 5)],
        )

        boundary_toml = (
            "[boundaries]\n"
            'pure_dirs = ["src/domain"]\n'
            'shell_dirs = ["src/adapters"]\n'
            "exhaustive_dirs = false\n"
        )
        pure_file = "src/domain/calc.py"
        shell_file = "src/adapters/io.py"
        other_file = "src/misc/helper.py"
        benign_pure = '# topdown-ignore(CANON-02, reason="benign for tests")\nimport math\n'
        active_pure = '# topdown-ignore(CANON-02, reason="adapter for tests")\nimport httpx\n'
        bogus_pure = '# topdown-ignore(CANON-02/bogus, reason="bogus for tests")\nimport math\n'
        outside_src = '# topdown-ignore(CANON-02, reason="outside pure for tests")\nimport math\n'

        benign_viols = check_file_boundaries(benign_pure, pure_file, boundary_toml)
        self.assertEqual(
            [(v.line, v.rule, v.category) for v in benign_viols],
            [(1, "CANON-08", "stale-waiver")],
        )
        self.assertEqual(check_file_boundaries(active_pure, pure_file, boundary_toml), [])
        # Wave 6 (spec: unify CANON-08/stale-waiver across ALL rules): a CANON-02 waiver that
        # suppresses nothing is stale wherever it sits, including shell and unmapped files.
        for unwaivable in (shell_file, other_file):
            self.assertEqual(
                [
                    (v.line, v.rule, v.category)
                    for v in check_file_boundaries(outside_src, unwaivable, boundary_toml)
                ],
                [(1, "CANON-08", "stale-waiver")],
                unwaivable,
            )
        self.assertEqual(check_file_boundaries(bogus_pure, pure_file, boundary_toml), [])

    def test_exhaustive_dirs_opt_in_and_receipt_hotspots(self) -> None:
        import subprocess
        import tempfile

        base_toml = '[boundaries]\npure_dirs = ["src/domain"]\nshell_dirs = ["src/adapters"]\n'
        clean_fn = "def add_one(value: int) -> int:\n    return value + 1\n"
        default_cfg = load_config(base_toml)
        self.assertTrue(default_cfg.boundaries.exhaustive_dirs)  # Wave 6: defaults true
        opt_out_toml = base_toml + "exhaustive_dirs = false\n"
        self.assertFalse(load_config(opt_out_toml).boundaries.exhaustive_dirs)
        self.assertEqual(check_file_boundaries(clean_fn, "src/rogue/file.py", opt_out_toml), [])

        ex_toml = "[boundaries]\nexhaustive_dirs = true\n" + base_toml.split("\n", 1)[1]
        for mapped in ("setup.py", "tests/test_foo.py", "src/domain/ok.py", "src/adapters/ok.py"):
            self.assertEqual(check_file_boundaries(clean_fn, mapped, ex_toml), [], mapped)
        rogue = check_file_boundaries(clean_fn, "src/rogue/file.py", ex_toml)
        self.assertEqual(
            [(v.line, v.rule, v.category) for v in rogue], [(1, "CANON-02", "unmapped-dir")]
        )
        waived_dir = (
            '# topdown-ignore(CANON-02/unmapped-dir, reason="legacy for tests")\n' + clean_fn
        )
        self.assertEqual(check_file_boundaries(waived_dir, "src/rogue/waived.py", ex_toml), [])
        waived_rule = '# topdown-ignore(CANON-02, reason="legacy for tests")\n' + clean_fn
        self.assertEqual(check_file_boundaries(waived_rule, "src/rogue/w_rule.py", ex_toml), [])
        stale_mapped = (
            '# topdown-ignore(CANON-02/unmapped-dir, reason="stale for tests")\n' + clean_fn
        )
        stale = check_file_boundaries(stale_mapped, "src/domain/stale_unmapped.py", ex_toml)
        self.assertEqual(
            [(v.line, v.rule, v.category) for v in stale], [(1, "CANON-08", "stale-waiver")]
        )

        _, bad_error = load_config_from_toml('[boundaries]\nexhaustive_dirs = "true"\n', "/repo")
        self.assertIsNotNone(bad_error)
        assert bad_error is not None
        self.assertIn("exhaustive_dirs", bad_error)
        self.assertIn("boolean", bad_error)

        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir).resolve()
            domain_py = root / "src" / "domain" / "ok.py"
            adapter_py = root / "src" / "adapters" / "ok.py"
            for path in (domain_py, adapter_py):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(clean_fn, encoding="utf-8")
            (root / "topdown.toml").write_text(ex_toml, encoding="utf-8")
            clean_receipt = subprocess.run(
                [sys.executable, "-m", "topdown", "--receipt", str(domain_py)],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(
                clean_receipt.returncode, 0, msg=clean_receipt.stderr + clean_receipt.stdout
            )
            self.assertNotIn("Complexity Hotspots", clean_receipt.stdout)

            (root / "topdown.toml").write_text(
                '[boundaries]\nexhaustive_dirs = true\nshell_dirs = ["src/adapters"]\n',
                encoding="utf-8",
            )
            ex_only_receipt = subprocess.run(
                [sys.executable, "-m", "topdown", "--receipt", str(adapter_py)],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(
                ex_only_receipt.returncode, 0, msg=ex_only_receipt.stderr + ex_only_receipt.stdout
            )
            boundary_row = next(
                line for line in ex_only_receipt.stdout.splitlines() if "Boundary Integrity" in line
            )
            self.assertIn("| PASS |", boundary_row)
            self.assertIn("0 CANON-02 violations", boundary_row)

            branches = "\n".join(
                f"    if left == {i} and right > {i}:\n        return {i}" for i in range(8)
            )
            branchy_py = root / "src" / "adapters" / "branchy.py"
            branchy_py.write_text(
                "# [L2] Branchy\ndef branchy(left: int, right: int) -> int:\n"
                f"{branches}\n    return 0\n",
                encoding="utf-8",
            )
            hotspot_receipt = subprocess.run(
                [sys.executable, "-m", "topdown", "--receipt", str(branchy_py)],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(
                hotspot_receipt.returncode, 0, msg=hotspot_receipt.stderr + hotspot_receipt.stdout
            )
            hotspot_lines = hotspot_receipt.stdout.splitlines()
            surf_idx = next(
                idx for idx, line in enumerate(hotspot_lines) if "**Verification Surface**" in line
            )
            hotspot_row = hotspot_lines[surf_idx + 1]
            self.assertIn("Complexity Hotspots", hotspot_row)
            self.assertIn("| Advisory |", hotspot_row)
            self.assertIn("1 functions across 1 files", hotspot_row)
            self.assertIn("max cognitive=16", hotspot_row)


if __name__ == "__main__":
    unittest.main()
