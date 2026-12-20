"""Tests for `topdown rules --digest --max-lines N`."""

from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

from topdown.shell.assets import run_rules_cli, truncate_digest

ROOT_DIR = Path(__file__).resolve().parents[2]
DIGEST_TEXT = (ROOT_DIR / "core" / "digest.md").read_text(encoding="utf-8").rstrip("\n")
DIGEST_LINES = DIGEST_TEXT.splitlines()


def _run_rules(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "topdown", "rules", *args],
        cwd=str(ROOT_DIR),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


class TestDigestMaxLines(unittest.TestCase):
    def test_omitted_and_non_truncating_max_lines_are_byte_identical(self) -> None:
        base = _run_rules("--digest")
        self.assertEqual(base.returncode, 0, base.stderr)
        self.assertEqual(base.stdout.rstrip("\n"), DIGEST_TEXT)

        for limit in (len(DIGEST_LINES), len(DIGEST_LINES) + 5, 100):
            with self.subTest(limit=limit):
                proc = _run_rules("--digest", "--max-lines", str(limit))
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(proc.stdout, base.stdout)

    def test_truncates_keeping_heading_top_rules_and_footer(self) -> None:
        proc = _run_rules("--digest", "--max-lines", "5")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        lines = proc.stdout.rstrip("\n").splitlines()
        self.assertEqual(len(lines), 5)
        self.assertEqual(lines[0], DIGEST_LINES[0])
        self.assertEqual(lines[1:4], DIGEST_LINES[1:4])
        expected_omitted = len(DIGEST_LINES) - 1 - 3
        self.assertIn(f"+{expected_omitted} more rules omitted", lines[-1])
        self.assertIn("topdown rules", lines[-1])

    def test_one_line_below_full_omits_two_rules_for_footer_room(self) -> None:
        limit = len(DIGEST_LINES) - 1
        out = truncate_digest(DIGEST_TEXT, limit)
        lines = out.splitlines()
        self.assertEqual(len(lines), limit)
        self.assertIn("(+2 more rules omitted", lines[-1])

    def test_max_lines_one_and_two(self) -> None:
        one = _run_rules("--digest", "--max-lines", "1")
        self.assertEqual(one.returncode, 0, one.stderr)
        self.assertEqual(one.stdout.rstrip("\n").splitlines(), [DIGEST_LINES[0]])

        two = _run_rules("--digest", "--max-lines", "2")
        self.assertEqual(two.returncode, 0, two.stderr)
        two_lines = two.stdout.rstrip("\n").splitlines()
        self.assertEqual(len(two_lines), 2)
        self.assertEqual(two_lines[0], DIGEST_LINES[0])
        self.assertIn(f"+{len(DIGEST_LINES) - 1} more rules omitted", two_lines[1])

    def test_rejects_invalid_max_lines_and_missing_digest(self) -> None:
        cases = (
            ("--digest", "--max-lines", "0"),
            ("--digest", "--max-lines", "-3"),
            ("--digest", "--max-lines", "abc"),
            ("--max-lines", "5"),
        )
        for args in cases:
            with self.subTest(args=args):
                proc = _run_rules(*args)
                self.assertEqual(proc.returncode, 2, msg=f"args={args} out={proc.stdout}")
                self.assertTrue(proc.stderr.strip(), msg=f"Expected stderr for {args}")

        self.assertEqual(run_rules_cli(["--digest", "--max-lines=0"]), 2)
        self.assertEqual(run_rules_cli(["--digest", "--max-lines=5"]), 0)
        self.assertEqual(run_rules_cli(["--max-lines=5"]), 2)
        self.assertEqual(run_rules_cli(["--digest", "--max-lines", "5", "--max-lines", "6"]), 2)


if __name__ == "__main__":
    unittest.main()
