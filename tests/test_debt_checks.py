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
        from engine.analyzer import analyze_source
        from engine.boundaries import BoundaryConfig, check_file_boundaries

        stale_py = (
            '# topdown-ignore(CANON-01, reason="small file")\n'
            '# topdown-ignore(CANON-05, reason="old")\n'
            "def clean_fn(x: int) -> int:\n"
            "    return x + 1\n\n"
            '# topdown-ignore(LLM-08, reason="old")\n'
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
            '# topdown-ignore(CANON-03, reason="manual")\n'
            '# topdown-ignore(CANON-03/arity, reason="manual")\n'
            '# topdown-ignore(LLM-02, reason="manual")\n'
            '# topdown-ignore(LLM-03, reason="manual")\n'
            '# topdown-ignore(LLM-07, reason="manual")\n'
            '# topdown-ignore(CANON-02/bogus, reason="manual")\n'
            '# topdown-ignore(reason="wildcard")\n'
            "def clean_fn(x: int) -> int:\n"
            "    return x + 1\n"
        )
        self.assertEqual(analyze_source(unscoped_py, "src/unscoped.py"), [])

        import tempfile

        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir).resolve()
            pure_file = root / "src" / "domain" / "calc.py"
            shell_file = root / "src" / "adapters" / "io.py"
            other_file = root / "src" / "misc" / "helper.py"
            for path in (pure_file, shell_file, other_file):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("", encoding="utf-8")
            cfg = BoundaryConfig(
                root_dir=root,
                pure_dirs=("src/domain",),
                shell_dirs=("src/adapters",),
                extra_io_imports=(),
                use_default_io_imports=True,
            )
            benign_pure = '# topdown-ignore(CANON-02, reason="benign")\nimport math\n'
            active_pure = '# topdown-ignore(CANON-02, reason="adapter")\nimport httpx\n'
            bogus_pure = '# topdown-ignore(CANON-02/bogus, reason="bogus")\nimport math\n'
            outside_src = '# topdown-ignore(CANON-02, reason="outside pure")\nimport math\n'

            benign_viols = check_file_boundaries(benign_pure, pure_file, cfg)
            self.assertEqual(
                [(v.line, v.rule, v.category) for v in benign_viols],
                [(1, "CANON-08", "stale-waiver")],
            )
            self.assertEqual(check_file_boundaries(active_pure, pure_file, cfg), [])
            self.assertEqual(check_file_boundaries(bogus_pure, pure_file, cfg), [])
            self.assertEqual(check_file_boundaries(outside_src, shell_file, cfg), [])
            self.assertEqual(check_file_boundaries(outside_src, other_file, cfg), [])

    def test_exhaustive_dirs_opt_in_and_receipt_hotspots(self) -> None:
        import subprocess
        import tempfile

        from engine.boundaries import BoundaryConfig, check_file_boundaries, load_boundary_config

        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir).resolve()
            (root / "topdown.toml").write_text(
                '[boundaries]\npure_dirs = ["src/domain"]\nshell_dirs = ["src/adapters"]\n',
                encoding="utf-8",
            )
            setup_py = root / "setup.py"
            test_py = root / "tests" / "test_foo.py"
            domain_py = root / "src" / "domain" / "ok.py"
            adapter_py = root / "src" / "adapters" / "ok.py"
            rogue_py = root / "src" / "rogue" / "file.py"
            waived_py = root / "src" / "rogue" / "waived.py"
            waived_rule_py = root / "src" / "rogue" / "waived_rule.py"
            stale_mapped_py = root / "src" / "domain" / "stale_unmapped.py"
            for path in (
                setup_py,
                test_py,
                domain_py,
                adapter_py,
                rogue_py,
                waived_py,
                waived_rule_py,
                stale_mapped_py,
            ):
                path.parent.mkdir(parents=True, exist_ok=True)

            clean_fn = "def add_one(x: int) -> int:\n    return x + 1\n"
            setup_py.write_text(clean_fn, encoding="utf-8")
            test_py.write_text(clean_fn, encoding="utf-8")
            domain_py.write_text(clean_fn, encoding="utf-8")
            adapter_py.write_text(clean_fn, encoding="utf-8")
            rogue_py.write_text(clean_fn, encoding="utf-8")
            waived_py.write_text(
                '# topdown-ignore(CANON-02/unmapped-dir, reason="legacy")\n' + clean_fn,
                encoding="utf-8",
            )
            waived_rule_py.write_text(
                '# topdown-ignore(CANON-02, reason="legacy")\n' + clean_fn, encoding="utf-8"
            )
            stale_mapped_py.write_text(
                '# topdown-ignore(CANON-02/unmapped-dir, reason="stale")\n' + clean_fn,
                encoding="utf-8",
            )

            default_cfg, err = load_boundary_config(root, None)
            self.assertIsNone(err)
            assert default_cfg is not None
            self.assertFalse(default_cfg.exhaustive_dirs)
            self.assertEqual(check_file_boundaries(clean_fn, rogue_py, default_cfg), [])

            (root / "topdown.toml").write_text(
                '[boundaries]\nexhaustive_dirs = true\npure_dirs = ["src/domain"]\n'
                'shell_dirs = ["src/adapters"]\n',
                encoding="utf-8",
            )
            ex_cfg, ex_err = load_boundary_config(root, None)
            self.assertIsNone(ex_err)
            assert isinstance(ex_cfg, BoundaryConfig)
            self.assertTrue(ex_cfg.exhaustive_dirs)
            self.assertEqual(check_file_boundaries(clean_fn, setup_py, ex_cfg), [])
            self.assertEqual(check_file_boundaries(clean_fn, test_py, ex_cfg), [])
            self.assertEqual(check_file_boundaries(clean_fn, domain_py, ex_cfg), [])
            self.assertEqual(check_file_boundaries(clean_fn, adapter_py, ex_cfg), [])
            self.assertEqual(
                [
                    (v.line, v.rule, v.category)
                    for v in check_file_boundaries(clean_fn, rogue_py, ex_cfg)
                ],
                [(1, "CANON-02", "unmapped-dir")],
            )
            self.assertEqual(
                check_file_boundaries(waived_py.read_text(encoding="utf-8"), waived_py, ex_cfg),
                [],
            )
            self.assertEqual(
                check_file_boundaries(
                    waived_rule_py.read_text(encoding="utf-8"), waived_rule_py, ex_cfg
                ),
                [],
            )
            self.assertEqual(
                [
                    (v.line, v.rule, v.category)
                    for v in check_file_boundaries(
                        stale_mapped_py.read_text(encoding="utf-8"), stale_mapped_py, ex_cfg
                    )
                ],
                [(1, "CANON-08", "stale-waiver")],
            )

            bad_toml = root / "bad_exhaustive.toml"
            bad_toml.write_text('[boundaries]\nexhaustive_dirs = "true"\n', encoding="utf-8")
            bad_cfg, bad_err = load_boundary_config(root, bad_toml)
            self.assertIsNone(bad_cfg)
            self.assertIsNotNone(bad_err)
            assert bad_err is not None
            self.assertIn("exhaustive_dirs", bad_err)
            self.assertIn("boolean", bad_err)

            clean_receipt = subprocess.run(
                [sys.executable, "-m", "engine.cli", "--receipt", str(domain_py)],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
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
                [sys.executable, "-m", "engine.cli", "--receipt", str(adapter_py)],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
            )
            self.assertEqual(
                ex_only_receipt.returncode, 0, msg=ex_only_receipt.stderr + ex_only_receipt.stdout
            )
            self.assertIn(
                "| **Boundary Integrity (`CANON-02`)** | PASS | 0 CANON-02 violations |",
                ex_only_receipt.stdout,
            )

            branches = "\n".join(
                f"    if x == {i} and y > {i}:\n        return {i}" for i in range(6)
            )
            branchy_py = root / "src" / "adapters" / "branchy.py"
            branchy_py.write_text(
                f"# [L2] Branchy\ndef branchy(x: int, y: int) -> int:\n{branches}\n    return 0\n",
                encoding="utf-8",
            )
            hotspot_receipt = subprocess.run(
                [sys.executable, "-m", "engine.cli", "--receipt", str(branchy_py)],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
            )
            self.assertEqual(
                hotspot_receipt.returncode, 0, msg=hotspot_receipt.stderr + hotspot_receipt.stdout
            )
            hotspot_lines = hotspot_receipt.stdout.splitlines()
            surf_idx = next(
                idx for idx, line in enumerate(hotspot_lines) if "**Verification Surface**" in line
            )
            self.assertEqual(
                hotspot_lines[surf_idx + 1],
                "| "
                "**Complexity "
                "Hotspots (`CC > 10`)** | Advisory | 1 functions across 1 files (max CC=13) |",
            )


if __name__ == "__main__":
    unittest.main()
