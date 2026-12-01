"""Stop verdict cache and renames: a new file's cached verdict follows the base it matched (E3)."""

from __future__ import annotations

import json
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

from tests.unit._gitrepo import GitRepoCase
from topdown.shell import stop_judge
from topdown.shell.stop_check import run_stop_check
from topdown.shell.trust import write_trust

T = "require_tier_tags = false\n"
CLEAN = "def f(a: int) -> int:\n    return a\n"
NESTED = "def f(a: int) -> int:\n    return (1 if a else 2) if a else 3\n"


class VerdictMatchTests(GitRepoCase):
    def _start(self) -> None:
        self.write("topdown.toml", T)
        self.write("a.py", NESTED)  # an approved legacy file: its finding is not new
        self.commit_all()
        write_trust(self.root)

    def _judged(self) -> list[str]:
        seen: list[str] = []
        real = stop_judge.judge_target

        def spy(target: Path, *args: object, **kwargs: object) -> object:
            seen.append(target.name)
            return real(target, *args, **kwargs)  # type: ignore[arg-type]

        payload = json.dumps({"cwd": str(self.root), "stop_hook_active": False})
        with mock.patch("topdown.shell.stop_judge.judge_target", spy):
            with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
                run_stop_check(payload)
        return seen

    def test_a_restored_old_file_is_judged_again_after_a_move(self) -> None:
        self._start()
        self.git("mv", "a.py", "b.py")
        self.assertEqual(self.stop().returncode, 0)  # the moved legacy file passes
        self.git("checkout", "HEAD", "--", "a.py")  # the old file is back beside b.py
        result = self.stop()  # warm cache: must not reuse the moved file's pass
        self.assertEqual(result.returncode, 2)
        self.assertIn("b.py", result.stdout + result.stderr)

    def test_an_unrelated_edit_keeps_a_new_files_cached_verdict(self) -> None:
        self._start()
        self.write("c.py", NESTED)  # new to the base and not a rename of anything
        self.assertIn("c.py", self._judged())
        self.write("a.py", CLEAN)  # an unrelated edit must not re-judge c.py
        self.assertEqual(self._judged(), ["a.py"])
