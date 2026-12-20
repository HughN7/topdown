"""Phase 1 review fixes for the hook: syntax errors, Rust names, renames, git errors (Task 1.14)."""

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
from topdown.shell import git as git_module
from topdown.shell.hook import run_hook_payload
from topdown.shell.hook_diff import HEAD_ERROR_NOTICE, SYNTAX_PARTIAL_NOTICE

DEEP_BODY = "if v>0 { if v>1 { if v>2 { if v>3 { return v; } } } } 0"
RUST_MOD = "pub mod inner {\n    fn NAME(v: i32) -> i32 { " + DEEP_BODY + " }\n}\n"
RUST_TRAIT_IMPL = (
    "trait Tr { fn NAME(&self, v: i32) -> i32; }\nstruct S;\n"
    "impl Tr for S {\n    fn NAME(&self, v: i32) -> i32 { " + DEEP_BODY + " }\n}\n"
)
PY_CLEAN = "def leaf() -> int:\n    return 1\n"
PY_BROKEN = PY_CLEAN + "\n\ndef broken(:\n"
SWIFT_CLEAN = "func leaf() -> Int {\n    return 1\n}\n"
SWIFT_BROKEN = SWIFT_CLEAN + "func broken( {\n"
GPUI_DYN_STATIC = (
    "pub struct Menu {\n"
    "    pub on_open: Option<Box<dyn 'static + Fn(&mut Menu, usize) -> Option<usize>>>,\n}\n"
)
SWIFT_NONISOLATED = (
    "func shared() -> Int {\n    nonisolated(unsafe) let cache = 1\n    return cache\n}\n"
)
NESTED = (
    "def deep(value: int) -> int:\n    if value > 0:\n        if value > 1:\n"
    "            if value > 2:\n                if value > 3:\n                    return value\n"
    "    return 0\n"
)


class HookReviewFixTests(unittest.TestCase):
    def setUp(self) -> None:
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.root = Path(temp_dir.name).resolve()
        ceiling = mock.patch.dict(os.environ, {"GIT_CEILING_DIRECTORIES": tempfile.gettempdir()})
        ceiling.start()
        self.addCleanup(ceiling.stop)
        (self.root / "topdown.toml").write_text("require_tier_tags = false\n", encoding="utf-8")

    def _git(self, *git_args: str) -> None:
        subprocess.run(
            ["git", *GIT_IDENTITY, *git_args], cwd=str(self.root), check=True, capture_output=True
        )

    def _commit_all(self) -> None:
        self._git("add", "-A")
        self._git("commit", "-q", "-m", "snapshot")

    def _init_with(self, name: str, text: str) -> Path:
        path = self.root / name
        path.write_text(text, encoding="utf-8")
        self._git("init", "-q")
        self._commit_all()
        return path

    def _hook(self, target: Path) -> tuple[int, str, str]:
        payload = json.dumps(
            {
                "session_id": "abc123",
                "transcript_path": str(self.root / "transcript.jsonl"),
                "cwd": str(self.root),
                "hook_event_name": "PostToolUse",
                "tool_name": "Edit",
                "tool_input": {"file_path": str(target), "old_string": "a", "new_string": "b"},
                "tool_response": {"filePath": str(target), "success": True},
            }
        )
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = run_hook_payload(payload)
        return code, out.getvalue(), err.getvalue()

    def _context(self, out: str) -> str:
        return json.loads(out)["hookSpecificOutput"]["additionalContext"]

    def _last_outcome(self) -> str:
        lines = (self.root / ".topdown" / "events.jsonl").read_text(encoding="utf-8").splitlines()
        return json.loads(lines[-1])["outcome"]

    def test_syntax_error_introduced_by_edit_is_a_notice_not_a_block(self) -> None:
        for name, clean, broken in (
            ("m.py", PY_CLEAN, PY_BROKEN),
            ("m.swift", SWIFT_CLEAN, SWIFT_BROKEN),
        ):
            with self.subTest(name=name):
                target = self._init_with(name, clean)
                target.write_text(broken, encoding="utf-8")
                code, out, err = self._hook(target)
                self.assertEqual(code, 0, err)
                context = self._context(out)
                self.assertIn(
                    SYNTAX_PARTIAL_NOTICE.partition("{line}")[0].format(path=name), context
                )
                self.assertIn("may be a grammar gap", context)
                self.assertEqual(self._last_outcome(), "partial")
                self._git("checkout", "-q", "--", name)
        fresh = self.root / "fresh.py"
        fresh.write_text(PY_BROKEN, encoding="utf-8")
        code, out, err = self._hook(fresh)
        self.assertEqual(code, 0, err)
        self.assertIn(
            SYNTAX_PARTIAL_NOTICE.partition("{line}")[0].format(path="fresh.py"), self._context(out)
        )

    def test_preexisting_syntax_error_is_context_not_block(self) -> None:
        target = self._init_with("m.py", PY_BROKEN)
        target.write_text(PY_BROKEN + "\n# note\n", encoding="utf-8")
        code, out, err = self._hook(target)
        self.assertEqual(code, 0, err)
        context = self._context(out)
        self.assertIn(SYNTAX_PARTIAL_NOTICE.partition("{line}")[0].format(path="m.py"), context)
        self.assertIn("rules ran on a partial tree", context)
        self.assertEqual(self._last_outcome(), "partial")

    def test_valid_grammar_gap_files_notice_without_blocking(self) -> None:
        self._init_with("base.py", PY_CLEAN)
        for name, text in (("menu.rs", GPUI_DYN_STATIC), ("shared.swift", SWIFT_NONISOLATED)):
            with self.subTest(name=name):
                target = self.root / name
                target.write_text(text, encoding="utf-8")
                code, out, err = self._hook(target)
                self.assertEqual(code, 0, err)
                context = self._context(out)
                self.assertIn(
                    SYNTAX_PARTIAL_NOTICE.partition("{line}")[0].format(path=name), context
                )
                self.assertIn("may be a grammar gap", context)
                self.assertEqual(self._last_outcome(), "partial")

    def test_rust_mod_function_rename_is_preexisting(self) -> None:
        for name, template in (("mod.rs", RUST_MOD), ("trait_impl.rs", RUST_TRAIT_IMPL)):
            with self.subTest(name=name):
                target = self._init_with(name, template.replace("NAME", "run"))
                target.write_text(template.replace("NAME", "run_fast"), encoding="utf-8")
                code, out, err = self._hook(target)
                self.assertEqual(code, 0, err)
                self.assertIn("pre-existing", self._context(out))
                self._git("checkout", "-q", "--", name)

    def test_git_mv_plus_edit_keeps_legacy_findings_preexisting(self) -> None:
        self._init_with("old.py", NESTED)
        self._git("mv", "old.py", "new.py")
        target = self.root / "new.py"
        target.write_text(NESTED + "\n\nLIMIT = 3\n", encoding="utf-8")
        code, out, err = self._hook(target)
        self.assertEqual(code, 0, err)
        self.assertIn("pre-existing", self._context(out))

    def test_git_show_failure_is_a_partial_notice_not_untracked(self) -> None:
        target = self._init_with("n.py", NESTED)
        target.write_text(NESTED + "\n\nLIMIT = 3\n", encoding="utf-8")
        real_run = git_module._run_git

        def failing_show(cwd_dir: Path, git_args: tuple[str, ...]) -> tuple[bytes | None, int]:
            return (None, 1) if git_args[0] == "show" else real_run(cwd_dir, git_args)

        with mock.patch.object(git_module, "_run_git", failing_show):
            code, out, err = self._hook(target)
        self.assertEqual(code, 0, err)
        context = self._context(out)
        self.assertIn(HEAD_ERROR_NOTICE.format(path=target), context)
        self.assertEqual(self._last_outcome(), "partial")


if __name__ == "__main__":
    unittest.main()
