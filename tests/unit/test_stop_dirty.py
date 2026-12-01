"""Stop on a dirty tree parses only changed files plus cached duplicate partners (E.18)."""

from __future__ import annotations

import json
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

from tests.unit._gitrepo import GitRepoCase
from topdown.core.ir.builder import build_parsed_file
from topdown.shell import stop_judge
from topdown.shell.duplicate_cache import DUPLICATES_PATH
from topdown.shell.stop_check import run_stop_check
from topdown.shell.trust import write_trust

T = "require_tier_tags = false\n"
DUP_LEVEL = '[rules]\n"LLM-08/duplicate-function" = "{level}"\n'
BLOCK = T + DUP_LEVEL.format(level="block")
SIX = (
    "def {name}({arg}):\n    first = {arg} + 1\n    second = first * 2\n"
    "    third = second - 3\n    fourth = third + first\n    fifth = fourth - second\n"
    "    return fifth\n"
)
DUP_A = SIX.format(name="alpha", arg="value")
DUP_B = SIX.format(name="beta", arg="other")
CLEAN = "def f(a: int) -> int:\n    return a\n"
NESTED = "def f(a: int) -> int:\n    return (1 if a else 2) if a else 3\n"
MODULES = ("topdown.shell.runner", "topdown.shell.skeleton_cache", "topdown.shell.stop_judge")


class StopDirtyTests(GitRepoCase):
    def _stop(self) -> tuple[int, str, str]:
        out, err = StringIO(), StringIO()
        payload = json.dumps({"hook_event_name": "Stop", "cwd": str(self.root)})
        with redirect_stdout(out), redirect_stderr(err):
            code = run_stop_check(payload)
        return code, out.getvalue(), err.getvalue()

    def _start(self, config: str, files: dict[str, str]) -> None:
        self.write("topdown.toml", config)
        for name, text in files.items():
            self.write(name, text)
        self.commit_all()
        write_trust(self.root)

    def test_parses_only_changed_and_partners(self) -> None:
        self._start(BLOCK, {"a.py": DUP_A, "b.py": CLEAN, "c.py": CLEAN.replace("f(", "g(")})
        self.write("d.py", DUP_B)
        code, _out, err = self._stop()
        self.assertEqual(code, 2)
        self.assertIn("LLM-08/duplicate-function", err)
        # Why: a cached duplicate pass parses nothing, so drop it to see what a real pass parses.
        self.root.joinpath(*DUPLICATES_PATH).unlink()
        mocks = [mock.patch(f"{m}.build_parsed_file", wraps=build_parsed_file) for m in MODULES]
        started = [patcher.start() for patcher in mocks]
        for patcher in mocks:
            self.addCleanup(patcher.stop)
        code, _out, err = self._stop()
        self.assertEqual(code, 2)
        seen = {call.args[1] for fake in started for call in fake.call_args_list}
        self.assertEqual(seen, {"d.py", "a.py"})

    def test_budget_skip_is_reported(self) -> None:
        self._start(T, {"b.py": CLEAN})
        self.write("a.py", CLEAN.replace("f(", "g("))
        with mock.patch("topdown.shell.stop_judge.STOP_BUDGET_S", 0.0):
            code, _out, err = self._stop()
        self.assertEqual(code, 2)  # a first stop never passes with the duplicate pass unfinished
        self.assertIn(stop_judge.DUPLICATES_SKIPPED, err)

    def test_unreadable_partner_reports_incomplete(self) -> None:
        self._start(T, {"b.py": CLEAN})
        self.write("a.py", CLEAN.replace("f(", "g("))
        with mock.patch("topdown.shell.skeleton_cache._read_bytes", return_value=None):
            code, out, _err = self._stop()
        self.assertEqual(code, 0)
        self.assertIn(stop_judge.DUPLICATES_INCOMPLETE, json.loads(out)["systemMessage"])

    def test_corrupt_cache_never_fails_stop(self) -> None:
        self._start(T, {"a.py": CLEAN})
        self.write(".topdown/cache/skeletons.json", "{not json")
        self.write("a.py", NESTED)
        code, _out, err = self._stop()
        self.assertEqual(code, 2)
        self.assertIn("nested-ternary", err)

    def test_config_turning_duplicates_off_does_not_silence_them(self) -> None:
        self._start(BLOCK, {"a.py": DUP_A})
        self.write("topdown.toml", T + DUP_LEVEL.format(level="off"))
        self.write("d.py", DUP_B)
        code, _out, err = self._stop()
        self.assertEqual(code, 2)
        self.assertIn("LLM-08/duplicate-function", err)

    def test_total_budget_reports_unchecked_files(self) -> None:
        self._start(T, {"a.py": CLEAN, "b.py": CLEAN.replace("f(", "g(")})
        self.write("a.py", NESTED)
        self.write("b.py", NESTED.replace("f(", "g("))
        with mock.patch("topdown.shell.stop_judge.STOP_TOTAL_BUDGET_S", 0.0):
            code, _out, err = self._stop()
        self.assertEqual(code, 2)  # a first stop never passes with files unchecked
        self.assertIn(stop_judge.UNCHECKED_BLOCK.format(count=2), err)
        self.assertIn("topdown check a.py b.py", err)

    def test_total_budget_keeps_blocks_found_so_far(self) -> None:
        self._start(T, {"a.py": CLEAN, "b.py": CLEAN.replace("f(", "g(")})
        self.write("a.py", NESTED)
        self.write("b.py", NESTED.replace("f(", "g("))
        with mock.patch("topdown.shell.stop_judge._over_total", side_effect=[False, True, True]):
            code, _out, err = self._stop()
        self.assertEqual(code, 2)
        self.assertIn("nested-ternary", err)
        self.assertIn("1 file(s) not checked yet", err)

    def test_vanished_partner_reports_incomplete(self) -> None:
        self._start(BLOCK, {"a.py": DUP_A})
        self.write("d.py", DUP_B)
        real = Path.read_text

        def vanish(path: Path, *args: object, **kwargs: object) -> str:
            if path.name == "a.py":
                raise OSError("gone")
            return real(path, *args, **kwargs)  # type: ignore[arg-type]

        with mock.patch.object(Path, "read_text", vanish):
            code, out, _err = self._stop()
        self.assertEqual(code, 0)
        self.assertIn(stop_judge.DUPLICATES_INCOMPLETE, json.loads(out)["systemMessage"])
