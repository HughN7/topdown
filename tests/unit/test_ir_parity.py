"""Expected-value pins for tier headers, directives, CANON-08 suppression, --changed, and git."""

from __future__ import annotations

import contextlib
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from topdown.core.config import load_config_from_toml
from topdown.core.ir.builder import build_parsed_file
from topdown.core.models import ParsedBlock, RuleOutcome, RuleSpec, Violation
from topdown.core.rules.registry import BlockRule, evaluate_parsed_file
from topdown.shell import runner
from topdown.shell.cli import main_entry
from topdown.shell.git import resolve_changed_paths

TAGGED = (
    "# [L0] Entry\n"
    "def main() -> int:\n"
    "    return helper()\n"
    "\n"
    "\n"
    "# [entry] Leaf\n"
    "# [L0] Leaf again\n"
    "def helper() -> int:\n"
    "    return 1\n"
)
SIMPLE = "def only() -> int:\n    return 1\n"


def _build(source: str, name: str):
    return build_parsed_file(source, name, f"/abs/{name}")


def _config():
    cfg, err = load_config_from_toml(None, "/repo")
    assert err is None
    return cfg


def _rule_at(line: int) -> BlockRule:
    def check(block: ParsedBlock, _cfg: object) -> RuleOutcome:
        found = Violation(block.file_path, line, "LLM-03", "m", "vague-name")
        return RuleOutcome((found,), frozenset())

    return BlockRule(RuleSpec("LLM-03", "vague-name"), check)


class IrParityTests(unittest.TestCase):
    def test_tier_tags_declared_and_multi_tag_violation(self) -> None:
        (block,) = _build(TAGGED, "t.py").blocks
        self.assertEqual(block.declared_tags[("main", 2)], 0)
        self.assertIsNone(block.declared_tags[("helper", 8)])
        self.assertEqual(block.multi_tag_keys, frozenset({("helper", 8)}))
        result = evaluate_parsed_file(_build(TAGGED, "t.py"), _config())
        self.assertEqual([(v.rule, v.line) for v in result], [("CANON-01", 8)])
        self.assertIn("multiple [entry] tags", result[0].message)

    def test_directive_parsing_variants(self) -> None:
        source = (
            '# topdown-ignore(LLM-03, CANON-05/nested-fn, reason="why for tests")\n'
            "# topdown-ignore(LLM-03)\n"
            '# topdown-ignore(reason="all for tests")\n'
            '# topdown-ignore(CANON-03/bogus_Token, reason="x for tests")\n'
            "value = 1\n"
        )
        (block,) = _build(source, "d.py").blocks
        first, second, third, fourth = (block.directives[n] for n in (1, 2, 3, 4))
        self.assertEqual(first.rules, frozenset({"LLM-03", "CANON-05/nested-fn"}))
        self.assertTrue(first.has_reason)
        self.assertFalse(first.is_wildcard)
        self.assertFalse(second.has_reason)
        self.assertTrue(third.is_wildcard and third.has_reason)
        self.assertNotIn("CANON-03/bogus_Token", fourth.rules)
        self.assertNotIn("CANON-03", fourth.rules)

    def test_suppression_hits_and_stale_waivers(self) -> None:
        source = (
            '# topdown-ignore(LLM-03, reason="used for tests")\n'
            "x = 1\n"
            '# topdown-ignore(LLM-03, reason="stale for tests")\n'
            "y = 2\n"
        )
        result = evaluate_parsed_file(_build(source, "s.py"), _config(), block_rules=(_rule_at(2),))
        self.assertEqual([(v.category, v.line) for v in result], [("stale-waiver", 3)])

    def test_waiver_above_decorator_covers_function_body_line(self) -> None:
        source = '# topdown-ignore(LLM-03, reason="x for tests")\n@deco\ndef f():\n    return 1\n'
        result = evaluate_parsed_file(_build(source, "f.py"), _config(), block_rules=(_rule_at(3),))
        self.assertEqual(result, ())


class ChangedFlagAndGitTests(unittest.TestCase):
    def test_bare_changed_does_not_swallow_the_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "ok.py").write_text(SIMPLE, encoding="utf-8")
            # Not a git repo: error is about git (exit 2), proving tmp was read as a path.
            self.assertEqual(main_entry(["--changed", tmp]), 2)
            self.assertEqual(main_entry(["check", "--changed", tmp]), 2)
            self.assertEqual(main_entry(["--changed=HEAD", tmp]), 2)

    def test_changed_filter_and_churn_in_real_repo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._git(tmp, "init", "-q")
            (root / "old.py").write_text(SIMPLE, encoding="utf-8")
            self._git(tmp, "add", ".")
            self._git(tmp, "commit", "-q", "-m", "init")
            (root / "new.py").write_text(SIMPLE, encoding="utf-8")
            with contextlib.chdir(tmp):  # zero-config path base is the CWD
                session, err = runner.scan_paths((tmp,), changed_ref="HEAD")
            self.assertIsNone(err)
            assert session is not None
            self.assertEqual([p.rel_posix_path for p in session.parsed], ["new.py"])
            self.assertEqual(runner.collect_git_churn(root), {"old.py": 1})
            self.assertEqual(main_entry(["--changed", tmp]), 0)

    def test_churn_outside_repo_is_empty(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(runner.collect_git_churn(Path(tmp)), {})

    def test_git_ceiling_fences_a_temp_dir_inside_an_enclosing_repo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            outer = Path(tmp, "outer")
            inner = outer / "inner"
            inner.mkdir(parents=True)
            self._git(str(outer), "init", "-q")
            (outer / "old.py").write_text(SIMPLE, encoding="utf-8")
            self._git(str(outer), "add", ".")
            self._git(str(outer), "commit", "-q", "-m", "init")
            with mock.patch.dict(os.environ, {"GIT_CEILING_DIRECTORIES": ""}):
                self.assertIsNone(resolve_changed_paths(inner, "HEAD")[1])
            with mock.patch.dict(os.environ, {"GIT_CEILING_DIRECTORIES": str(outer)}):
                self.assertIsNotNone(resolve_changed_paths(inner, "HEAD")[1])

    @staticmethod
    def _git(cwd: str, *args: str) -> None:
        cmd = ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args]
        subprocess.run(cmd, cwd=cwd, check=True, capture_output=True)


if __name__ == "__main__":
    unittest.main()
