"""A finding whose measured value grew since HEAD counts as new, not pre-existing (Wave 8 E.2,
spec R5, audit I1)."""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

from tests.conformance.test_conformance import GIT_IDENTITY
from topdown.core.models import Violation
from topdown.core.report.diff_findings import new_findings
from topdown.shell.hook import run_hook_payload

NO_TIER_TAGS_TOML = "require_tier_tags = false\n"
ARITY_HEAD = "def process(a, b, c, d, e, g):\n    return a\n"
ARITY_GROWN = "def process(a, b, c, d, e, g, h, i, j):\n    return a\n"
# 85 code lines at HEAD (over the 80 cap); the reflow adds 11 code lines and no tokens.
LONG_BODY = "".join(f"    x = x + {step}\n" for step in range(1, 84))
ONE_CALL = "    y = max(x, 1, 2, 3, 4, 5, 6, 7, 8, 9)\n"
REFLOWED_CALL = (
    "    y = max(\n        x,\n        1,\n        2,\n        3,\n        4,\n        5,\n"
    "        6,\n        7,\n        8,\n        9\n    )\n"
)
LONG_HEAD = f"def run(x):\n{LONG_BODY}{ONE_CALL}    return x\n"
LONG_REFLOWED = f"def run(x):\n{LONG_BODY}{REFLOWED_CALL}    return x\n"


def arity(measure: int | None) -> Violation:
    return Violation("a.py", 1, "CANON-03", "m", "arity", symbol="process", measure=measure)


def fn_lines(measure: int) -> Violation:
    return Violation("a.py", 1, "CANON-01", "m", "fn-lines", symbol="run", measure=measure)


class GrownFindingPureTests(unittest.TestCase):
    def _new(self, current: Violation, head: Violation) -> tuple[Violation, ...]:
        return new_findings([current], [head], current_prints={}, head_prints={})

    def test_larger_measure_than_head_is_new(self) -> None:
        cur = arity(9)
        self.assertEqual(self._new(cur, replace(cur, measure=6)), (cur,))

    def test_grown_measure_with_unchanged_fingerprint_is_new(self) -> None:
        # A reflow keeps the whitespace-free fingerprint but adds code lines: still grown.
        cur = fn_lines(96)
        fresh = new_findings(
            [cur], [replace(cur, measure=85)], current_prints={"run": "h"}, head_prints={"run": "h"}
        )
        self.assertEqual(fresh, (cur,))

    def test_unchanged_fingerprint_without_growth_is_preexisting(self) -> None:
        cur = fn_lines(85)
        fresh = new_findings(
            [cur], [replace(cur, measure=85)], current_prints={"run": "h"}, head_prints={"run": "h"}
        )
        self.assertEqual(fresh, ())

    def test_equal_measure_is_preexisting(self) -> None:
        cur = arity(6)
        self.assertEqual(self._new(cur, replace(cur, measure=6)), ())

    def test_smaller_measure_than_head_is_preexisting(self) -> None:
        cur = arity(5)
        self.assertEqual(self._new(cur, replace(cur, measure=6)), ())

    def test_missing_current_measure_is_preexisting(self) -> None:
        cur = arity(None)
        self.assertEqual(self._new(cur, replace(cur, measure=6)), ())

    def test_missing_head_measure_is_preexisting(self) -> None:
        cur = arity(9)
        self.assertEqual(self._new(cur, replace(cur, measure=None)), ())


class GrownArityHookTests(unittest.TestCase):
    def setUp(self) -> None:
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.root = Path(temp_dir.name)
        ceiling = mock.patch.dict(os.environ, {"GIT_CEILING_DIRECTORIES": tempfile.gettempdir()})
        ceiling.start()
        self.addCleanup(ceiling.stop)

    def _git(self, *git_args: str) -> None:
        subprocess.run(
            ["git", *GIT_IDENTITY, *git_args], cwd=str(self.root), check=True, capture_output=True
        )

    def _edit_against_head(self, head_text: str, edited_text: str) -> tuple[int, str]:
        """Commit `head_text` as HEAD, write `edited_text` to the working copy, run the hook."""
        (self.root / "topdown.toml").write_text(NO_TIER_TAGS_TOML, encoding="utf-8")
        target = self.root / "a.py"
        target.write_text(head_text, encoding="utf-8")
        self._git("init", "-q")
        self._git("add", "-A")
        self._git("commit", "-q", "-m", "base")
        target.write_text(edited_text, encoding="utf-8")
        payload = json.dumps(
            {"tool_input": {"file_path": str(target)}, "hookEventName": "PostToolUse"}
        )
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = run_hook_payload(payload)
        return code, err.getvalue()

    def test_hook_blocks_grown_arity(self) -> None:
        code, err = self._edit_against_head(ARITY_HEAD, ARITY_GROWN)
        self.assertEqual(code, 2)
        self.assertIn("CANON-03/arity", err)

    def test_hook_blocks_reflow_that_grows_fn_lines(self) -> None:
        code, err = self._edit_against_head(LONG_HEAD, LONG_REFLOWED)
        self.assertEqual(code, 2)
        self.assertIn("CANON-01/fn-lines", err)


if __name__ == "__main__":
    unittest.main()
