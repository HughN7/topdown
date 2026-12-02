"""Tests for local-import DAG, Tarjan SCC cycles, and `topdown --refactor-plan`."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
# Temp dirs must never resolve to an enclosing repo
os.environ.setdefault("GIT_CEILING_DIRECTORIES", tempfile.gettempdir())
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

            # Leaf with cognitive complexity > 15 hotspot and TODO violation
            leaf = root / "pure" / "heavy_leaf.py"
            leaf.write_text(
                "# TODO: split me\n"
                "def branchy(\n"
                "    flag_1: bool, flag_2: bool, flag_3: bool, flag_4: bool,\n"
                "    flag_5: bool, flag_6: bool, flag_7: bool, flag_8: bool,\n"
                "    flag_9: bool, flag_10: bool, flag_11: bool,\n"
                ") -> int:\n"
                + "\n".join(
                    f"    if flag_{idx} or flag_1:\n        return {idx}" for idx in range(1, 12)
                )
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
                [sys.executable, "-m", "topdown", "--refactor-plan", "--json", str(root)],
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
            self.assertGreater(heavy_node["cc_hotspots"][0]["cc"], 15)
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
                [sys.executable, "-m", "topdown", "--refactor-plan", str(root)],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
            )
            self.assertEqual(text_proc.returncode, 0, msg=text_proc.stderr + text_proc.stdout)
            self.assertIn("[Phase 0]", text_proc.stdout)
            self.assertIn("[Phase 1]", text_proc.stdout)
            self.assertIn("[pure] pure/heavy_leaf.py", text_proc.stdout)
            self.assertIn("[executable-required]", text_proc.stdout)
            self.assertIn("shell/runner.py", text_proc.stdout)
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
                    "topdown",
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
                    "topdown",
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
                    "topdown",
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
                    "topdown",
                    "--refactor-plan",
                    "--changed",
                    "--json",
                    str(root),
                ],
                cwd=str(root),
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
                    "topdown",
                    "--refactor-plan",
                    "--changed",
                    "--json",
                    str(root),
                ],
                cwd=str(root),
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
                        "topdown",
                        "--refactor-plan",
                        conflict_flag,
                        str(py_file),
                    ],
                    cwd=str(ROOT_DIR),
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(proc.returncode, 2, msg=conflict_flag)
                self.assertIn("Choose one mode per run", proc.stderr)

            wb_proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "topdown",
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
            self.assertIn("Choose one mode per run", wb_proc.stderr)

            svelte_proc = subprocess.run(
                [sys.executable, "-m", "topdown", "--refactor-plan", str(bad_svelte)],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
            )
            self.assertEqual(svelte_proc.returncode, 2)
            self.assertIn("Broken.svelte", svelte_proc.stderr)

        probe = (
            "import sys; sys.modules['tree_sitter_language_pack'] = None; "
            "import topdown.shell.cli as cli; "
            "assert callable(cli.main_entry)"
        )
        lazy_proc = subprocess.run(
            [sys.executable, "-c", probe], cwd=str(ROOT_DIR), capture_output=True, text=True
        )
        self.assertEqual(lazy_proc.returncode, 0, msg=lazy_proc.stderr)


if __name__ == "__main__":
    unittest.main()
