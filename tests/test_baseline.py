import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent


class TestBaselineRatchet(unittest.TestCase):
    def test_baseline_file_roundtrip_sorting_and_validation(self) -> None:
        from topdown.core.models import Violation
        from topdown.shell.check_options import load_baseline, write_baseline_file

        violations = (
            Violation("z.py", 10, "LLM-06", "later"),
            Violation("a.py", 2, "LLM-06", "dup", category="unlinked-todo"),
            Violation("a.py", 9, "LLM-06", "dup", category="unlinked-todo"),
        )
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir).resolve()
            out_path = root / "nested" / ".topdown-baseline.json"
            written, write_err = write_baseline_file(out_path, violations)
            self.assertIsNone(write_err)
            self.assertEqual(written, 2)
            payload = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(payload["version"], 2)
            self.assertEqual(payload["generated_by"], "topdown")
            self.assertEqual(
                payload["entries"],
                [
                    {
                        "path": "a.py",
                        "rule": "LLM-06",
                        "category": "unlinked-todo",
                        "symbol": "",
                        "message": "dup",
                        "count": 2,
                    },
                    {
                        "path": "z.py",
                        "rule": "LLM-06",
                        "category": "",
                        "symbol": "",
                        "message": "later",
                        "count": 1,
                    },
                ],
            )
            loaded, err = load_baseline(out_path)
            self.assertIsNone(err)
            self.assertEqual(
                loaded,
                {
                    ("a.py", "LLM-06", "unlinked-todo", "message:dup"): 2,
                    ("z.py", "LLM-06", "", "message:later"): 1,
                },
            )

            missing_counts, missing_err = load_baseline(root / "absent.json")
            self.assertIsNone(missing_counts)
            self.assertIn("not found", missing_err or "")

            entry = {"path": "a.py", "rule": "R", "category": "", "message": "m", "count": 1}
            for bad_content in (
                "{not-json",
                json.dumps({"version": 3, "entries": []}),
                json.dumps({"version": True, "entries": []}),
                json.dumps({"version": 1, "entries": "nope"}),
                json.dumps({"version": 1, "entries": [{**entry, "count": True}]}),
                json.dumps({"version": 1, "entries": [{**entry, "count": 0}]}),
                json.dumps({"version": 1, "entries": [{**entry, "category": 1}]}),
            ):
                bad_file = root / "bad.json"
                bad_file.write_text(bad_content, encoding="utf-8")
                counts, load_err = load_baseline(bad_file)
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
            payload = json.loads(baseline_file.read_text(encoding="utf-8"))
            self.assertEqual(payload["version"], 2)

            # Insert blank lines above -> violations shift lines but stay suppressed (exit 0)
            legacy.write_text("\n\n" + legacy.read_text(encoding="utf-8"), encoding="utf-8")
            ok_proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "topdown",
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
                [sys.executable, "-m", "topdown", f"--baseline={baseline_file}", str(src)],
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
                [sys.executable, "-m", "topdown", "--json", str(src)],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
            )
            # Ruling C (Task 0.4): the vague-name finding is warn-level, so warn-only exits 0
            self.assertEqual(no_base_proc.returncode, 0)
            self.assertNotIn("baseline_suppressed", json.loads(no_base_proc.stdout))

            # Add new violation -> still reported; LLM-06/unlinked-todo is warn-level, so exit 0
            legacy.write_text(
                legacy.read_text(encoding="utf-8") + "\n# TODO: brand new\n", encoding="utf-8"
            )
            fail_proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "topdown",
                    "--baseline",
                    str(baseline_file),
                    "--receipt",
                    str(src),
                ],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
            )
            # Ruling C (Task 0.4): warn-only new finding exits 0; the ratchet still counts it
            self.assertEqual(fail_proc.returncode, 0, msg=fail_proc.stderr + fail_proc.stdout)
            ratchet_row = next(
                line for line in fail_proc.stdout.splitlines() if "Baseline Ratchet" in line
            )
            self.assertIn("| Active |", ratchet_row)
            self.assertIn("1 new", fail_proc.stdout)

            # Malformed / missing baseline -> exit 2 BEFORE printing violations
            bad_proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "topdown",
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
                    "topdown",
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
                        "topdown",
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

    def test_cli_reads_real_v1_baseline_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            legacy = root / "legacy.py"
            legacy.write_text(
                "def f(a, b, c) -> int:\n    if a:\n        if b:\n"
                "            if c:\n                return 1\n    return 0\n",
                encoding="utf-8",
            )
            command = [sys.executable, "-m", "topdown"]
            found = subprocess.run(
                [*command, "--json", str(legacy)],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
            )
            rows = json.loads(found.stdout)["violations"]
            self.assertTrue(rows)
            v1_entries = [
                {
                    "path": row["path"],
                    "rule": row["rule"],
                    "category": row.get("category") or "",
                    "message": row["message"],
                    "count": 1,
                }
                for row in rows
            ]
            v1_file = root / "v1-baseline.json"
            v1_file.write_text(
                json.dumps({"version": 1, "generated_by": "topdown", "entries": v1_entries}),
                encoding="utf-8",
            )
            result = subprocess.run(
                [*command, "--baseline", str(v1_file), "--json", str(legacy)],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, msg=result.stderr + result.stdout)
            report = json.loads(result.stdout)
            self.assertEqual(report["violations"], [])
            self.assertEqual(report["baseline_suppressed"], len(rows))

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
                    "topdown",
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
                    "topdown",
                    "--baseline",
                    str(baseline_file),
                    "--json",
                    str(src),
                ],
                cwd=str(root),  # zero-config keys are CWD-relative, so read from the same CWD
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
                    "topdown",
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
                    "topdown",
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
                    "topdown",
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
