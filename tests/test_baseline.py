import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent


class TestBaselineRatchet(unittest.TestCase):
    def test_line_shift_resilience_duplicate_multiset_and_windows_paths(self) -> None:
        from engine.baseline import filter_with_baseline, normalize_baseline_path
        from engine.models import Violation

        root = ROOT_DIR
        self.assertEqual(
            normalize_baseline_path(str(root / "src" / "legacy.py"), root), "src/legacy.py"
        )
        self.assertEqual(normalize_baseline_path("src\\legacy.py", root), "src/legacy.py")

        counts = {("src/legacy.py", "LLM-06", "unlinked-todo", "msg"): 1}
        shifted = [
            Violation(
                str(root / "src" / "legacy.py"), 42, "LLM-06", "msg", category="unlinked-todo"
            ),
            Violation(
                str(root / "src" / "legacy.py"), 99, "LLM-06", "msg", category="unlinked-todo"
            ),
        ]
        res = filter_with_baseline(shifted, counts, root)
        self.assertEqual(res.suppressed_count, 1)
        self.assertEqual([(v.line, v.message) for v in res.remaining], [(99, "msg")])

    def test_baseline_root_payload_sorting_and_validation(self) -> None:
        from engine.baseline import (
            build_baseline_payload,
            load_baseline_counts,
            resolve_baseline_root,
            write_baseline_file,
        )
        from engine.boundaries import BoundaryConfig
        from engine.models import Violation

        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir).resolve()
            src_file = root / "src" / "app.py"
            src_file.parent.mkdir(parents=True)
            src_file.write_text("", encoding="utf-8")

            self.assertEqual(resolve_baseline_root(root, None), root)
            self.assertEqual(resolve_baseline_root(src_file, None), src_file.parent)
            cfg = BoundaryConfig(
                root_dir=root,
                pure_dirs=("src",),
                shell_dirs=(),
                extra_io_imports=(),
                use_default_io_imports=True,
            )
            self.assertEqual(resolve_baseline_root(src_file, cfg), root)

            violations = [
                Violation(str(root / "z.py"), 10, "LLM-06", "later", category=None),
                Violation(str(root / "a.py"), 2, "LLM-06", "dup", category="unlinked-todo"),
                Violation(str(root / "a.py"), 9, "LLM-06", "dup", category="unlinked-todo"),
            ]
            payload = build_baseline_payload(violations, root)
            self.assertEqual(payload["version"], 1)
            self.assertEqual(payload["generated_by"], "topdown")
            self.assertEqual(
                payload["entries"],
                [
                    {
                        "path": "a.py",
                        "rule": "LLM-06",
                        "category": "unlinked-todo",
                        "message": "dup",
                        "count": 2,
                    },
                    {
                        "path": "z.py",
                        "rule": "LLM-06",
                        "category": "",
                        "message": "later",
                        "count": 1,
                    },
                ],
            )

            out_path = root / ".topdown-baseline.json"
            written = write_baseline_file(out_path, violations, root)
            self.assertEqual(written, 2)
            loaded, err = load_baseline_counts(out_path)
            self.assertIsNone(err)
            self.assertEqual(
                loaded,
                {
                    ("a.py", "LLM-06", "unlinked-todo", "dup"): 2,
                    ("z.py", "LLM-06", "", "later"): 1,
                },
            )

            for bad_content in (
                "{not-json",
                json.dumps({"version": 2, "entries": []}),
                json.dumps({"version": True, "entries": []}),
                json.dumps({"version": 1, "entries": "nope"}),
                json.dumps(
                    {
                        "version": 1,
                        "entries": [
                            {
                                "path": "a.py",
                                "rule": "R",
                                "category": "",
                                "message": "m",
                                "count": True,
                            }
                        ],
                    }
                ),
                json.dumps(
                    {
                        "version": 1,
                        "entries": [
                            {
                                "path": "a.py",
                                "rule": "R",
                                "category": "",
                                "message": "m",
                                "count": 0,
                            }
                        ],
                    }
                ),
                json.dumps(
                    {
                        "version": 1,
                        "entries": [
                            {"path": "a.py", "rule": "R", "category": 1, "message": "m", "count": 1}
                        ],
                    }
                ),
            ):
                bad_file = root / "bad.json"
                bad_file.write_text(bad_content, encoding="utf-8")
                counts, load_err = load_baseline_counts(bad_file)
                self.assertIsNone(counts)
                self.assertIsNotNone(load_err)

    def test_cli_write_baseline_and_baseline_ratchet_exit_codes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            src = root / "src"
            src.mkdir()
            legacy = src / "legacy.py"
            legacy.write_text(
                "# TODO: pre-existing\ndef f(a, b, c) -> int:\n    if a:\n        if b:\n"
                "            if c:\n                return 1\n    return 0\n",
                encoding="utf-8",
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
            payload = json.loads(baseline_file.read_text(encoding="utf-8"))
            self.assertEqual(payload["version"], 1)

            # Insert blank lines above -> violations shift lines but stay suppressed (exit 0)
            legacy.write_text("\n\n" + legacy.read_text(encoding="utf-8"), encoding="utf-8")
            ok_proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "engine.cli",
                    "--baseline",
                    str(baseline_file),
                    "--json",
                    str(src),
                ],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
            )
            self.assertEqual(ok_proc.returncode, 0, msg=ok_proc.stderr + ok_proc.stdout)
            ok_json = json.loads(ok_proc.stdout)
            self.assertGreater(ok_json["baseline_suppressed"], 0)
            self.assertEqual(ok_json["violations"], [])

            # Text output with --baseline includes baseline-suppressed count on stderr
            ok_text_proc = subprocess.run(
                [sys.executable, "-m", "engine.cli", f"--baseline={baseline_file}", str(src)],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
            )
            self.assertEqual(
                ok_text_proc.returncode, 0, msg=ok_text_proc.stderr + ok_text_proc.stdout
            )
            self.assertEqual(ok_text_proc.stdout, "")
            self.assertIn("baseline-suppressed", ok_text_proc.stderr)

            # Without --baseline, preserve Wave 1-4 JSON & receipt schemas verbatim
            no_base_proc = subprocess.run(
                [sys.executable, "-m", "engine.cli", "--json", str(src)],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
            )
            self.assertEqual(no_base_proc.returncode, 1)
            self.assertNotIn("baseline_suppressed", json.loads(no_base_proc.stdout))

            # Add new violation -> exit 1
            legacy.write_text(
                legacy.read_text(encoding="utf-8") + "\n# TODO: brand new\n", encoding="utf-8"
            )
            fail_proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "engine.cli",
                    "--baseline",
                    str(baseline_file),
                    "--receipt",
                    str(src),
                ],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
            )
            self.assertEqual(fail_proc.returncode, 1, msg=fail_proc.stderr + fail_proc.stdout)
            self.assertIn("| **Baseline Ratchet** | Active |", fail_proc.stdout)

            # Malformed / missing baseline -> exit 2 BEFORE printing violations
            bad_proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "engine.cli",
                    "--baseline",
                    str(root / "missing.json"),
                    str(src),
                ],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
            )
            self.assertEqual(bad_proc.returncode, 2)
            self.assertEqual(bad_proc.stdout, "")
            self.assertTrue(bad_proc.stderr.strip())

            # Conflicting CLI flags -> exit 2
            conflict_proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "engine.cli",
                    "--write-baseline",
                    str(baseline_file),
                    "--baseline",
                    str(baseline_file),
                    str(src),
                ],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
            )
            self.assertEqual(conflict_proc.returncode, 2)

            for unsupported_mode in ("--outline", "--xray"):
                mode_conflict_proc = subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "engine.cli",
                        "--baseline",
                        str(baseline_file),
                        unsupported_mode,
                        str(src),
                    ],
                    cwd=str(ROOT_DIR),
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(mode_conflict_proc.returncode, 2, msg=unsupported_mode)

    def test_baseline_relative_vs_absolute_paths_and_subdirectory_cwd(self) -> None:
        import os

        env = {
            **os.environ,
            "PYTHONPATH": f"{ROOT_DIR}{os.pathsep}{os.environ.get('PYTHONPATH', '')}",
        }
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir).resolve()
            src = root / "src"
            src.mkdir()
            legacy = src / "legacy.py"
            legacy.write_text(
                "# TODO: pre-existing\ndef f(a, b, c) -> int:\n    if a:\n        if b:\n"
                "            if c:\n                return 1\n    return 0\n",
                encoding="utf-8",
            )
            baseline_file = root / ".topdown-baseline.json"

            # Without topdown.toml: relative target "src/" vs absolute target str(src)
            write_no_toml = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "engine.cli",
                    "--write-baseline",
                    ".topdown-baseline.json",
                    "src/",
                ],
                cwd=str(root),
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(write_no_toml.returncode, 0, msg=write_no_toml.stderr)
            abs_no_toml = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "engine.cli",
                    "--baseline",
                    str(baseline_file),
                    "--json",
                    str(src),
                ],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
            )
            self.assertEqual(abs_no_toml.returncode, 0, msg=abs_no_toml.stderr + abs_no_toml.stdout)
            self.assertGreater(json.loads(abs_no_toml.stdout)["baseline_suppressed"], 0)
            self.assertEqual(json.loads(abs_no_toml.stdout)["violations"], [])

            # With topdown.toml at parent root: write relative "src/", check absolute str(src),
            # check from subdir CWD
            (root / "topdown.toml").write_text(
                '[boundaries]\npure_dirs = ["src"]\n', encoding="utf-8"
            )
            write_proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "engine.cli",
                    "--write-baseline",
                    ".topdown-baseline.json",
                    "src/",
                ],
                cwd=str(root),
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(write_proc.returncode, 0, msg=write_proc.stderr)
            payload = json.loads(baseline_file.read_text(encoding="utf-8"))
            self.assertTrue(all(entry["path"] == "src/legacy.py" for entry in payload["entries"]))

            abs_proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "engine.cli",
                    "--baseline",
                    str(baseline_file),
                    "--json",
                    str(src),
                ],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
            )
            self.assertEqual(abs_proc.returncode, 0, msg=abs_proc.stderr + abs_proc.stdout)
            abs_json = json.loads(abs_proc.stdout)
            self.assertGreater(abs_json["baseline_suppressed"], 0)
            self.assertEqual(abs_json["violations"], [])

            sub_proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "engine.cli",
                    "--baseline",
                    "../.topdown-baseline.json",
                    "--json",
                    ".",
                ],
                cwd=str(src),
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(sub_proc.returncode, 0, msg=sub_proc.stderr + sub_proc.stdout)
            sub_json = json.loads(sub_proc.stdout)
            self.assertGreater(sub_json["baseline_suppressed"], 0)
            self.assertEqual(sub_json["violations"], [])


if __name__ == "__main__":
    unittest.main()
