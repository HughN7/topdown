import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
FIXTURES_DIR = ROOT_DIR / "examples" / "fixtures"
EXAMPLE_PAIRS: tuple[tuple[str, str, str], ...] = (
    ("Python", "python_before.py", "python_after.py"),
    ("TypeScript", "ts_before.ts", "ts_after.ts"),
    ("Rust", "rust_before.rs", "rust_after.rs"),
)
sys.path.insert(0, str(ROOT_DIR / "examples"))


def run_topdown(*args: str) -> subprocess.CompletedProcess[str]:
    """Run `python -m topdown ...` from the repo root (this checkout's package)."""
    env = {**os.environ, "PYTHONPATH": str(ROOT_DIR), "PYTHONIOENCODING": "utf-8"}
    return subprocess.run(
        [sys.executable, "-m", "topdown", *args],
        cwd=str(ROOT_DIR),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def count_topdown_violations(target: Path) -> int:
    proc = run_topdown("--json", str(target))
    if proc.returncode not in (0, 1):
        raise AssertionError(
            f"topdown --json {target.name} exited {proc.returncode}: {proc.stderr}"
        )
    return len(json.loads(proc.stdout)["violations"])


class TestVerifyExamples(unittest.TestCase):
    def test_format_summary_table_renders_markdown(self) -> None:
        import verify_examples

        rows = [
            verify_examples.ExampleRow(
                language="Python", before_count=6, after_count=0, status="PASS"
            ),
            verify_examples.ExampleRow(
                language="TypeScript", before_count=4, after_count=0, status="PASS"
            ),
        ]
        table = verify_examples.format_summary_table(rows)
        self.assertIn("| Language | Before Violations | After Violations | Delta | Status |", table)
        self.assertIn("| Python | 6 | 0 | -6 | PASS |", table)

    def test_verify_examples_cli_passes_on_repo_fixtures(self) -> None:
        script = ROOT_DIR / "examples" / "verify_examples.py"
        proc = subprocess.run(
            [sys.executable, str(script)],
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr + proc.stdout)
        self.assertIn("| Python |", proc.stdout)
        self.assertIn("| Rust |", proc.stdout)
        self.assertIn("| TypeScript |", proc.stdout)

    def test_build_example_row_is_pure(self) -> None:
        import verify_examples

        self.assertEqual(
            verify_examples.build_example_row("Python", 6, 0),
            verify_examples.ExampleRow(
                language="Python", before_count=6, after_count=0, status="PASS"
            ),
        )
        self.assertEqual(verify_examples.build_example_row("Python", 0, 0).status, "FAIL")
        self.assertEqual(verify_examples.build_example_row("Python", None, 0).status, "FAIL")

    def test_verify_examples_script_is_clean_under_topdown(self) -> None:
        script = ROOT_DIR / "examples" / "verify_examples.py"
        cli_proc = run_topdown(str(script))
        self.assertEqual(cli_proc.returncode, 0, msg=cli_proc.stderr + cli_proc.stdout)
        self.assertIn("0 blocking, 0 advisory", cli_proc.stderr)

    def test_example_fixtures_go_from_violations_to_zero_via_topdown(self) -> None:
        for language, before_name, after_name in EXAMPLE_PAIRS:
            before_count = count_topdown_violations(FIXTURES_DIR / before_name)
            after_count = count_topdown_violations(FIXTURES_DIR / after_name)
            self.assertGreater(
                before_count, 0, msg=f"{language}: expected violations in {before_name}"
            )
            self.assertEqual(
                after_count, 0, msg=f"{language}: expected 0 violations in {after_name}"
            )


if __name__ == "__main__":
    unittest.main()
