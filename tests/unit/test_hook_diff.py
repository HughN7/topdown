"""Differential hook: block only on new findings against HEAD (Task 1.4, spec 7.1.1)."""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.conformance.test_conformance import GIT_IDENTITY
from tests.unit._oracle import parse
from topdown.core.config import TopdownConfig
from topdown.core.hook_config import HookConfig
from topdown.core.models import ParsedFile, Violation
from topdown.shell.git import HeadBlob
from topdown.shell.hook import run_hook_payload
from topdown.shell.hook_diff import judge_edit

ORDER_BAD = (
    "def leaf_step(value: int) -> int:\n    return value + 1\n\n\n"
    "def orchestrate(value: int) -> int:\n    return leaf_step(value)\n"
)
ORDER_GOOD = (
    "def orchestrate(value: int) -> int:\n    return leaf_step(value)\n\n\n"
    "def leaf_step(value: int) -> int:\n    return value + 1\n"
)
LONG_BODY = "".join(f"    step_{index} = {index}\n" for index in range(60))
WARN_ONLY = f"def big() -> int:\n{LONG_BODY}    return step_1\n"
NESTED_PAIR = (
    "def deep(value: int) -> int:\n"
    "    if value > 0:\n"
    "        if value > 1:\n"
    "            if value > 2:\n"
    "                if value > 3:\n"
    "                    return value\n"
    "    return 0\n"
    "\n\n"
    "def leaf() -> int:\n"
    "    return 1\n"
)
NESTED_WITH_SPARE = NESTED_PAIR.replace(
    "    if value > 0:\n", "    if value > 0:\n        spare = value\n", 1
)
TOUCHED_TOML = 'require_tier_tags = false\n\n[hook]\nblock_on = "touched"\n'
SPLIT_HEAD = (
    "def f(value: int) -> int:\n"
    + "".join(f"    step_{index} = {index}\n" for index in range(89))
    + "    return value\n"
)
SPLIT_AFTER = (
    "def f(value: int) -> int:\n"
    + "".join(f"    step_{index} = {index}\n" for index in range(74))
    + "    return _g(value)\n\n\n"
    + "def _g(value: int) -> int:\n    spare = value + 1\n    spare += 2\n    return spare\n"
)
PLAIN_HEAD = "def h(value: int) -> int:\n    return value + 1\n"
PLAIN_AFTER = (
    "def h(value: int) -> int:\n    return _g(value) + 1\n\n\n"
    "def _g(value: int) -> int:\n    spare = value + 1\n    spare += 2\n    return spare\n"
)
METHOD_HEAD = (
    "class Runner:\n    def run(self, value: int) -> int:\n"
    + "".join(f"        step_{index} = {index}\n" for index in range(89))
    + "        return value\n"
)
METHOD_AFTER = (
    "class Runner:\n    def run(self, value: int) -> int:\n"
    + "".join(f"        step_{index} = {index}\n" for index in range(74))
    + "        return self._g(value)\n\n"
    "    def _g(self, value: int) -> int:\n"
    "        spare = value + 1\n        spare += 2\n        return spare\n"
)


class HookDiffTests(unittest.TestCase):
    def test_judge_edit_uses_given_evaluator_for_head(self) -> None:
        seen: list[ParsedFile] = []

        def evaluate(parsed: ParsedFile) -> tuple[Violation, ...]:
            seen.append(parsed)
            return ()

        found = Violation("a.py", 1, "CANON-05", "m", "nested-ternary", symbol="f")
        verdict = judge_edit(
            Path("a.py"),
            parse(NESTED_PAIR, "a.py"),
            (found,),
            TopdownConfig(),
            blob=HeadBlob("tracked", "X = 1\n"),
            evaluate=evaluate,
        )
        self.assertEqual(verdict.blocking, (found,))
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0].raw_source, "X = 1\n")

    def test_touched_with_no_ref_means_every_gated_finding(self) -> None:
        found = Violation("a.py", 1, "CANON-05", "m", "nested-ternary", symbol="f")
        config = TopdownConfig(hook=HookConfig(block_on="touched"))
        verdict = judge_edit(
            Path("a.py"),
            parse(NESTED_PAIR, "a.py"),
            (found,),
            config,
            blob=HeadBlob("tracked", "X = 1\n"),
            evaluate=lambda _parsed: (found,),
            ref=None,
        )
        self.assertEqual(verdict.blocking, (found,))
        self.assertEqual(verdict.preexisting, 0)

    def setUp(self) -> None:
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.root = Path(temp_dir.name)
        ceiling = mock.patch.dict(os.environ, {"GIT_CEILING_DIRECTORIES": tempfile.gettempdir()})
        ceiling.start()
        self.addCleanup(ceiling.stop)
        (self.root / "topdown.toml").write_text("require_tier_tags = false\n", encoding="utf-8")

    def _git(self, *git_args: str) -> None:
        subprocess.run(
            ["git", *GIT_IDENTITY, *git_args], cwd=str(self.root), check=True, capture_output=True
        )

    def _init_repo_with_commit(self) -> None:
        self._git("init", "-q")
        self._git("add", "topdown.toml")
        self._git("commit", "-q", "-m", "base")

    def _write(self, name: str, text: str) -> Path:
        path = self.root / name
        path.write_text(text, encoding="utf-8")
        return path

    def _commit(self, name: str) -> None:
        self._git("add", name)
        self._git("commit", "-q", "-m", f"add {name}")

    def _hook(self, target: Path) -> tuple[int, str, str]:
        payload = json.dumps(
            {"tool_input": {"file_path": str(target)}, "hookEventName": "PostToolUse"}
        )
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = run_hook_payload(payload)
        return code, out.getvalue(), err.getvalue()

    def test_preexisting_block_not_blocking(self) -> None:
        target = self._write("a.py", ORDER_BAD)
        self._init_repo_with_commit()
        self._commit("a.py")
        target.write_text(ORDER_BAD + "\n\nLIMIT = 3\n", encoding="utf-8")
        code, out, _ = self._hook(target)
        self.assertEqual(code, 0)
        context = json.loads(out)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("pre-existing", context)

    def test_new_block_blocks(self) -> None:
        target = self._write("a.py", ORDER_GOOD)
        self._init_repo_with_commit()
        self._commit("a.py")
        target.write_text(ORDER_BAD, encoding="utf-8")
        code, _, err = self._hook(target)
        self.assertEqual(code, 2)
        self.assertTrue(any(line.startswith("block ") for line in err.splitlines()), err)

    def test_untracked_everything_new(self) -> None:
        self._init_repo_with_commit()
        target = self._write("a.py", ORDER_BAD)
        code, _, err = self._hook(target)
        self.assertEqual(code, 2)
        self.assertIn("CANON-01/order", err)

    def test_not_git_notice(self) -> None:
        target = self._write("a.py", ORDER_BAD)
        code, _, err = self._hook(target)
        self.assertEqual(code, 2)
        self.assertIn("is not in a git repository; blocking on all findings", err)

    def test_warn_only_exit_zero_context(self) -> None:
        self._init_repo_with_commit()
        target = self._write("w.py", WARN_ONLY)
        code, out, err = self._hook(target)
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        context = json.loads(out)["hookSpecificOutput"]["additionalContext"]
        self.assertTrue(context.startswith("warn "), context)

    def test_grammar_failure_loud(self) -> None:
        target = self._write("a.py", ORDER_BAD)
        broken = ParsedFile(
            "a.py", str(target), ORDER_BAD, (), ("grammar missing: `topdown doctor`",)
        )
        with mock.patch("topdown.shell.hook_report.build_parsed_file", return_value=broken):
            code, out, err = self._hook(target)
        self.assertEqual(code, 0)
        self.assertIn("Topdown could not check", err)
        context = json.loads(out)["hookSpecificOutput"]["additionalContext"]
        self.assertIn(f"could not check {target}", context)

    def test_touched_blocks_legacy_in_edited_unit(self) -> None:
        (self.root / "topdown.toml").write_text(TOUCHED_TOML, encoding="utf-8")
        target = self._write("n.py", NESTED_PAIR)
        self._init_repo_with_commit()
        self._commit("n.py")
        target.write_text(
            NESTED_PAIR.replace("return value\n", "return value * 2\n"), encoding="utf-8"
        )
        code, _, err = self._hook(target)
        self.assertEqual(code, 2, err)
        self.assertIn("CANON-05/nesting-max", err)

    def test_touched_ignores_legacy_in_other_unit(self) -> None:
        (self.root / "topdown.toml").write_text(TOUCHED_TOML, encoding="utf-8")
        target = self._write("n.py", NESTED_PAIR)
        self._init_repo_with_commit()
        self._commit("n.py")
        target.write_text(NESTED_PAIR.replace("return 1\n", "return 2\n"), encoding="utf-8")
        code, _, err = self._hook(target)
        self.assertEqual(code, 0, err)

    def test_new_mode_ignores_legacy_in_edited_unit(self) -> None:
        target = self._write("n.py", NESTED_PAIR)
        self._init_repo_with_commit()
        self._commit("n.py")
        target.write_text(
            NESTED_PAIR.replace("return value\n", "return value * 2\n"), encoding="utf-8"
        )
        code, _, _ = self._hook(target)
        self.assertEqual(code, 0)

    def test_touched_deletion_only_blocks_containing_unit(self) -> None:
        (self.root / "topdown.toml").write_text(TOUCHED_TOML, encoding="utf-8")
        target = self._write("n.py", NESTED_WITH_SPARE)
        self._init_repo_with_commit()
        self._commit("n.py")
        target.write_text(NESTED_PAIR, encoding="utf-8")
        code, _, err = self._hook(target)
        self.assertEqual(code, 2, err)
        self.assertIn("CANON-05/nesting-max", err)

    def test_unreadable_config_is_loud(self) -> None:
        (self.root / "topdown.toml").write_text("[hook]\nblock_on = 'bogus'\n", encoding="utf-8")
        target = self._write("a.py", ORDER_BAD)
        code, out, err = self._hook(target)
        self.assertEqual(code, 0)
        self.assertIn("could not check", err)
        self.assertIn("could not check", json.loads(out)["hookSpecificOutput"]["additionalContext"])

    def test_hook_blocks_fragmenting_split(self) -> None:
        target = self._write("s.py", SPLIT_HEAD)
        self._init_repo_with_commit()
        self._commit("s.py")
        target.write_text(SPLIT_AFTER, encoding="utf-8")
        code, _, err = self._hook(target)
        self.assertEqual(code, 2, err)
        self.assertIn("LLM-01/single-use-tiny", err)
        self.assertIn("split off 'f' to resolve CANON-01/fn-lines", err)

    def test_hook_blocks_split_from_method(self) -> None:
        target = self._write("m.py", METHOD_HEAD)
        self._init_repo_with_commit()
        self._commit("m.py")
        target.write_text(METHOD_AFTER, encoding="utf-8")
        code, _, err = self._hook(target)
        self.assertEqual(code, 2, err)
        self.assertIn("LLM-01/single-use-tiny", err)
        self.assertIn("split off 'Runner.run' to resolve CANON-01/fn-lines", err)

    def test_hook_fragment_without_split_stays_warn(self) -> None:
        target = self._write("p.py", PLAIN_HEAD)
        self._init_repo_with_commit()
        self._commit("p.py")
        target.write_text(PLAIN_AFTER, encoding="utf-8")
        code, out, err = self._hook(target)
        self.assertEqual(code, 0, err)
        context = json.loads(out)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("LLM-01/single-use-tiny", context)
        self.assertNotIn("split off", context)


if __name__ == "__main__":
    unittest.main()
