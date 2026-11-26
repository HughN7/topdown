import subprocess
import sys
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "examples"))


class TestVerifyExamples(unittest.TestCase):
    def test_format_summary_table_renders_markdown(self) -> None:
        import verify_examples

        rows = [
            verify_examples.ExampleRow(language="Python", before_count=6, after_count=0, status="PASS"),
            verify_examples.ExampleRow(language="TypeScript", before_count=4, after_count=0, status="PASS"),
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

    def test_build_example_row_is_pure_and_passes_engine_cli(self) -> None:
        import importlib.util
        import verify_examples

        self.assertEqual(
            verify_examples.build_example_row("Python", 6, 0),
            verify_examples.ExampleRow(language="Python", before_count=6, after_count=0, status="PASS"),
        )
        self.assertEqual(verify_examples.build_example_row("Python", 0, 0).status, "FAIL")
        self.assertEqual(verify_examples.build_example_row("Python", None, 0).status, "FAIL")

        if importlib.util.find_spec("tree_sitter_language_pack") is None:
            self.skipTest("Optional tree-sitter engine not installed")
        script = ROOT_DIR / "examples" / "verify_examples.py"
        cli_proc = subprocess.run(
            [sys.executable, "-m", "engine.cli", str(script)],
            cwd=str(ROOT_DIR),
            capture_output=True,
            text=True,
        )
        self.assertEqual(cli_proc.returncode, 0, msg=cli_proc.stderr + cli_proc.stdout)
        self.assertIn("0 violations", cli_proc.stderr)


if __name__ == "__main__":
    unittest.main()
