"""Tests for local-import DAG, Tarjan SCC cycles, and `topdown --refactor-plan`."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

HAS_TREE_SITTER = (
    importlib.util.find_spec("tree_sitter") is not None
    and importlib.util.find_spec("tree_sitter_language_pack") is not None
)


def _git_run(cwd_dir: Path, *args: str) -> None:
    proc = subprocess.run(
        ["git", *args],
        cwd=str(cwd_dir),
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {proc.stderr or proc.stdout}")


@unittest.skipUnless(HAS_TREE_SITTER, "Optional tree-sitter engine dependencies not installed")
class TestRefactorPlan(unittest.TestCase):
    def test_multi_language_local_import_dag_and_tarjan_cycles(self) -> None:
        from engine.refactor_plan import build_local_import_graph, compute_tarjan_sccs

        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir).resolve()

            # Python package with relative and dotted imports + 2-node cycle
            pkg = root / "pypkg"
            pkg.mkdir()
            (pkg / "__init__.py").write_text("", encoding="utf-8")
            py_leaf = pkg / "leaf.py"
            py_leaf.write_text("# [L3]\ndef base() -> int:\n    return 1\n", encoding="utf-8")
            py_cyc_a = pkg / "cyc_a.py"
            py_cyc_a.write_text(
                "from . import cyc_b, leaf\n\ndef a() -> int:\n    return 1\n", encoding="utf-8"
            )
            py_cyc_b = pkg / "cyc_b.py"
            py_cyc_b.write_text(
                "from pypkg.cyc_a import a\n\ndef b() -> int:\n    return 2\n", encoding="utf-8"
            )
            py_entry = pkg / "entry.py"
            py_entry.write_text(
                "import pypkg.cyc_a\n\ndef run() -> int:\n    return 3\n", encoding="utf-8"
            )

            # TS + Svelte ($lib + relative)
            web_lib = root / "src" / "lib"
            web_lib.mkdir(parents=True)
            ts_leaf = web_lib / "util.ts"
            ts_leaf.write_text(
                "export function clean(val: string): string { return val.trim(); }\n",
                encoding="utf-8",
            )
            svelte_cmp = root / "src" / "App.svelte"
            svelte_cmp.write_text(
                '<script lang="ts">\n  import { clean } from "$lib/util";\n'
                "  export function label(): string { return clean('ok'); }\n</script>\n<p>hi</p>\n",
                encoding="utf-8",
            )

            # Rust crate (src/lib.rs, mod, use crate::, use super::)
            rs_src = root / "rs_app" / "src"
            rs_src.mkdir(parents=True)
            (root / "rs_app" / "Cargo.toml").write_text(
                '[package]\nname = "rs_app"\nversion = "0.1.0"\n', encoding="utf-8"
            )
            rs_leaf = rs_src / "leaf.rs"
            rs_leaf.write_text("pub fn val() -> i32 { 1 }\n", encoding="utf-8")
            rs_mid = rs_src / "mid.rs"
            rs_mid.write_text(
                "use crate::leaf::val;\npub fn mid_val() -> i32 { val() }\n", encoding="utf-8"
            )
            rs_lib = rs_src / "lib.rs"
            rs_lib.write_text(
                "mod leaf;\nmod mid;\nmod inline_ok { fn hidden() {} }\n", encoding="utf-8"
            )

            # Go module (go.mod + non-test package files)
            go_dir = root / "go_app"
            (go_dir / "internal" / "store").mkdir(parents=True)
            (go_dir / "cmd").mkdir(parents=True)
            (go_dir / "go.mod").write_text("module example.com/demo\n\ngo 1.22\n", encoding="utf-8")
            go_leaf = go_dir / "internal" / "store" / "repo.go"
            go_leaf.write_text("package store\nfunc Load() int { return 1 }\n", encoding="utf-8")
            go_leaf_test = go_dir / "internal" / "store" / "repo_test.go"
            go_leaf_test.write_text("package store\n", encoding="utf-8")
            go_cmd = go_dir / "cmd" / "main.go"
            go_cmd.write_text(
                'package main\nimport "example.com/demo/internal/store"\n'
                "func main() { _ = store.Load() }\n",
                encoding="utf-8",
            )

            scanned = (
                pkg / "__init__.py",
                py_leaf,
                py_cyc_a,
                py_cyc_b,
                py_entry,
                ts_leaf,
                svelte_cmp,
                rs_leaf,
                rs_mid,
                rs_lib,
                go_leaf,
                go_leaf_test,
                go_cmd,
            )
            deps = build_local_import_graph(scanned, root, None)

            self.assertEqual(deps[py_leaf], ())
            self.assertEqual(set(deps[py_cyc_a]), {py_cyc_b, py_leaf, pkg / "__init__.py"})
            self.assertEqual(deps[py_cyc_b], (py_cyc_a,))
            self.assertEqual(deps[py_entry], (py_cyc_a,))
            self.assertEqual(deps[ts_leaf], ())
            self.assertEqual(deps[svelte_cmp], (ts_leaf,))
            self.assertEqual(deps[rs_leaf], ())
            self.assertEqual(deps[rs_mid], (rs_leaf,))
            self.assertEqual(set(deps[rs_lib]), {rs_leaf, rs_mid})
            self.assertEqual(deps[go_leaf], ())
            self.assertEqual(deps[go_cmd], (go_leaf,))

            sccs, phases, cycle_ids = compute_tarjan_sccs(scanned, deps)
            multi_sccs = [group for group in sccs if len(group) > 1]
            self.assertEqual(multi_sccs, [(py_cyc_a, py_cyc_b)])
            self.assertEqual(cycle_ids[py_cyc_a], "cycle-1")
            self.assertEqual(cycle_ids[py_cyc_b], "cycle-1")
            self.assertIsNone(cycle_ids[py_leaf])
            self.assertEqual(phases[py_leaf], 0)
            self.assertEqual(phases[py_cyc_a], 1)
            self.assertEqual(phases[py_cyc_b], 1)
            self.assertEqual(phases[py_entry], 2)
            self.assertEqual(phases[ts_leaf], 0)
            self.assertEqual(phases[svelte_cmp], 1)
            self.assertEqual(phases[rs_leaf], 0)
            self.assertEqual(phases[rs_mid], 1)
            self.assertEqual(phases[rs_lib], 2)
            self.assertEqual(phases[go_leaf], 0)
            self.assertEqual(phases[go_cmd], 1)

    def test_refactor_plan_json_schema_annotations_sorting_and_text_output(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir).resolve()
            (root / "pyproject.toml").write_text(
                "[tool.vulture]\nmin_confidence = 80\n", encoding="utf-8"
            )
            (root / "topdown.toml").write_text(
                '[boundaries]\npure_dirs = ["pure"]\nshell_dirs = ["shell"]\n',
                encoding="utf-8",
            )
            (root / "pure").mkdir()
            (root / "shell").mkdir()

            # Leaf with CC > 10 hotspot and TODO violation
            leaf = root / "pure" / "heavy_leaf.py"
            leaf.write_text(
                "# TODO: split me\n"
                "def branchy(\n"
                "    flag_1: bool, flag_2: bool, flag_3: bool, flag_4: bool,\n"
                "    flag_5: bool, flag_6: bool, flag_7: bool, flag_8: bool,\n"
                "    flag_9: bool, flag_10: bool, flag_11: bool,\n"
                ") -> int:\n"
                + "\n".join(f"    if flag_{idx}:\n        return {idx}" for idx in range(1, 12))
                + "\n    return 0\n",
                encoding="utf-8",
            )

            # Clean leaf in pure/
            clean_leaf = root / "pure" / "clean_leaf.py"
            clean_leaf.write_text(
                "# [L3]\ndef add_one(val: int) -> int:\n    return val + 1\n", encoding="utf-8"
            )

            # Async shell caller importing pure.heavy_leaf + httpx
            shell_app = root / "shell" / "runner.py"
            shell_app.write_text(
                "import httpx\n"
                "from pure.heavy_leaf import branchy\n\n"
                "# [L0]\n"
                "async def run_task(url: str) -> int:\n"
                "    try:\n"
                "        await httpx.get(url)\n"
                "    except RuntimeError:\n"
                "        return 0\n"
                " "
                " "
                " "
                " "
                "return "
                "branchy(True, "
                "False, False, False, False, False, False, False, False, False, False)\n",
                encoding="utf-8",
            )

            json_proc = subprocess.run(
                [sys.executable, "-m", "engine.cli", "--refactor-plan", "--json", str(root)],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
            )
            self.assertEqual(json_proc.returncode, 0, msg=json_proc.stderr + json_proc.stdout)
            payload = json.loads(json_proc.stdout)
            self.assertEqual(payload["backend"], "tree-sitter")
            self.assertNotIn("baseline_suppressed", payload)
            self.assertNotIn("changed_filter", payload)
            self.assertEqual(payload["suggested_dead_code_commands"], ["vulture ."])
            self.assertEqual(payload["cycles"], [])
            self.assertEqual(payload["summary"]["files"], 3)
            self.assertEqual(payload["summary"]["phases"], 2)
            self.assertEqual(payload["summary"]["cycles"], 0)
            self.assertGreater(payload["summary"]["total_violations"], 0)
            self.assertEqual(payload["summary"]["cc_hotspots"], 1)

            queue = payload["queue"]
            # Phase 0 heavy_leaf comes before clean_leaf (higher violations_count), both before
            # Phase 1 runner
            self.assertEqual(
                [entry["path"] for entry in queue],
                ["pure/heavy_leaf.py", "pure/clean_leaf.py", "shell/runner.py"],
            )
            for entry in queue:
                self.assertNotIn("\\", entry["path"])

            heavy_node = queue[0]
            self.assertEqual(heavy_node["phase"], 0)
            self.assertFalse(heavy_node["in_cycle"])
            self.assertIsNone(heavy_node["cycle_id"])
            self.assertEqual(heavy_node["local_deps"], [])
            self.assertEqual(heavy_node["local_dependents"], ["shell/runner.py"])
            self.assertGreaterEqual(heavy_node["violations_count"], 1)
            self.assertIn("LLM-06", heavy_node["violations_by_rule"])
            self.assertEqual(len(heavy_node["cc_hotspots"]), 1)
            self.assertEqual(heavy_node["cc_hotspots"][0]["name"], "branchy")
            self.assertGreater(heavy_node["cc_hotspots"][0]["cc"], 10)
            self.assertGreater(heavy_node["complexity_mass"], 0.0)
            self.assertEqual(heavy_node["verification_surface"], "pure")

            runner_node = queue[2]
            self.assertEqual(runner_node["phase"], 1)
            self.assertEqual(runner_node["local_deps"], ["pure/heavy_leaf.py"])
            self.assertEqual(runner_node["local_dependents"], [])
            self.assertEqual(runner_node["verification_surface"], "executable-required")
            self.assertEqual(
                runner_node["xray_summary"],
                {
                    "is_async_count": 1,
                    "await_count": 1,
                    "error_site_count": 2,
                    "unknown_edge_count": 0,
                    "io_import_count": 1,
                },
            )

            text_proc = subprocess.run(
                [sys.executable, "-m", "engine.cli", "--refactor-plan", str(root)],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
            )
            self.assertEqual(text_proc.returncode, 0, msg=text_proc.stderr + text_proc.stdout)
            self.assertIn("[Phase 0]", text_proc.stdout)
            self.assertIn("[Phase 1]", text_proc.stdout)
            self.assertIn("[pure] pure/heavy_leaf.py", text_proc.stdout)
            self.assertIn("[executable-required] shell/runner.py", text_proc.stdout)
            self.assertIn("deps=[pure/heavy_leaf.py]", text_proc.stdout)
            self.assertIn("vulture .", text_proc.stdout)
            self.assertIn("topdown [tree-sitter]:", text_proc.stderr)

    def test_refactor_plan_baseline_composition(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir).resolve()
            src = root / "src"
            src.mkdir()
            legacy = src / "legacy.py"
            legacy.write_text(
                "# TODO: pre-existing debt\ndef ok() -> int:\n    return 1\n", encoding="utf-8"
            )
            baseline_file = root / ".topdown-baseline.json"

            write_proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "engine.cli",
                    "--write-baseline",
                    str(baseline_file),
                    str(src),
                ],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
            )
            self.assertEqual(write_proc.returncode, 0, msg=write_proc.stderr)

            suppressed_proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "engine.cli",
                    "--refactor-plan",
                    "--baseline",
                    str(baseline_file),
                    "--json",
                    str(src),
                ],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
            )
            self.assertEqual(
                suppressed_proc.returncode, 0, msg=suppressed_proc.stderr + suppressed_proc.stdout
            )
            suppressed_json = json.loads(suppressed_proc.stdout)
            self.assertEqual(suppressed_json["baseline_suppressed"], 1)
            self.assertEqual(suppressed_json["summary"]["total_violations"], 0)
            self.assertEqual(suppressed_json["queue"][0]["violations_count"], 0)

            legacy.write_text(
                legacy.read_text(encoding="utf-8") + "\n# FIXME: new issue\n", encoding="utf-8"
            )
            new_debt_text = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "engine.cli",
                    "--refactor-plan",
                    "--baseline",
                    str(baseline_file),
                    str(src),
                ],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
            )
            self.assertEqual(new_debt_text.returncode, 0, msg=new_debt_text.stderr)
            self.assertIn("1 violations", new_debt_text.stdout)
            self.assertIn("1 baseline-suppressed", new_debt_text.stderr)

    def test_refactor_plan_changed_preserves_full_repo_dag_and_cycles(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir).resolve()
            _git_run(root, "init")
            _git_run(root, "config", "user.email", "test@example.com")
            _git_run(root, "config", "user.name", "Test User")

            leaf = root / "leaf.py"
            leaf.write_text("# [L3]\ndef base_val() -> int:\n    return 1\n", encoding="utf-8")
            cyc_a = root / "cyc_a.py"
            cyc_a.write_text(
                "import cyc_b\nimport leaf\n\ndef fn_a() -> int:\n    return 1\n", encoding="utf-8"
            )
            cyc_b = root / "cyc_b.py"
            cyc_b.write_text("import cyc_a\n\ndef fn_b() -> int:\n    return 2\n", encoding="utf-8")
            entry = root / "entry.py"
            entry.write_text(
                "import leaf\n\n# [L0]\ndef main_entry() -> int:\n    return 0\n", encoding="utf-8"
            )

            _git_run(root, "add", ".")
            _git_run(root, "commit", "-m", "initial commit")

            # Case 1: modify ONLY L0 entry.py while leaf.py is unchanged -> phase must stay 1
            entry.write_text(
                "import leaf\n\n# [L0]\ndef main_entry() -> int:\n    return 42\n", encoding="utf-8"
            )
            proc_caller = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "engine.cli",
                    "--refactor-plan",
                    "--changed",
                    "--json",
                    str(root),
                ],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc_caller.returncode, 0, msg=proc_caller.stderr + proc_caller.stdout)
            caller_json = json.loads(proc_caller.stdout)
            self.assertEqual(caller_json["changed_filter"], "HEAD")
            self.assertEqual([item["path"] for item in caller_json["queue"]], ["entry.py"])
            self.assertEqual(caller_json["summary"]["files"], 1)
            self.assertEqual(caller_json["queue"][0]["phase"], 1)
            self.assertEqual(caller_json["queue"][0]["local_deps"], ["leaf.py"])

            # Case 2: restore entry.py, modify ONLY cyc_a.py -> cycle_id, phase, and
            # summary.cycles preserved
            _git_run(root, "checkout", "--", "entry.py")
            cyc_a.write_text(
                "import cyc_b\nimport leaf\n\ndef fn_a() -> int:\n    return 99\n", encoding="utf-8"
            )
            proc_cycle = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "engine.cli",
                    "--refactor-plan",
                    "--changed",
                    "--json",
                    str(root),
                ],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc_cycle.returncode, 0, msg=proc_cycle.stderr + proc_cycle.stdout)
            cycle_json = json.loads(proc_cycle.stdout)
            self.assertEqual([item["path"] for item in cycle_json["queue"]], ["cyc_a.py"])
            self.assertEqual(cycle_json["summary"]["cycles"], 1)
            self.assertEqual(
                cycle_json["cycles"], [{"id": "cycle-1", "files": ["cyc_a.py", "cyc_b.py"]}]
            )
            node = cycle_json["queue"][0]
            self.assertTrue(node["in_cycle"])
            self.assertEqual(node["cycle_id"], "cycle-1")
            self.assertEqual(node["phase"], 1)
            self.assertEqual(node["local_deps"], ["cyc_b.py", "leaf.py"])
            self.assertEqual(node["local_dependents"], ["cyc_b.py"])

    def test_refactor_plan_mutual_exclusion_errors_and_lazy_import(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            py_file = root / "sample.py"
            py_file.write_text("def ok() -> int:\n    return 1\n", encoding="utf-8")
            bad_svelte = root / "Broken.svelte"
            bad_svelte.write_text('<script lang="ts">\nconst broken = 1;\n', encoding="utf-8")

            for conflict_flag in ("--outline", "--receipt", "--xray"):
                proc = subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "engine.cli",
                        "--refactor-plan",
                        conflict_flag,
                        str(py_file),
                    ],
                    cwd=str(ROOT_DIR),
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(proc.returncode, 2, msg=conflict_flag)
                self.assertIn("Usage:", proc.stderr)

            wb_proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "engine.cli",
                    "--refactor-plan",
                    "--write-baseline",
                    str(root / "base.json"),
                    str(py_file),
                ],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
            )
            self.assertEqual(wb_proc.returncode, 2)
            self.assertIn("Usage:", wb_proc.stderr)

            svelte_proc = subprocess.run(
                [sys.executable, "-m", "engine.cli", "--refactor-plan", str(bad_svelte)],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
            )
            self.assertEqual(svelte_proc.returncode, 2)
            self.assertIn("Broken.svelte", svelte_proc.stderr)

        with mock.patch.dict(sys.modules, {"tree_sitter_language_pack": None}):
            sys.modules.pop("engine.cli", None)
            sys.modules.pop("engine.refactor_plan", None)
            import engine.cli

            self.assertTrue(callable(engine.cli.main))
            self.assertNotIn("engine.refactor_plan", sys.modules)


if __name__ == "__main__":
    unittest.main()
