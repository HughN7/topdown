"""Stop budget: this turn's files first, cached verdicts, and no silent pass past the budget."""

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
NAMES = ("a.py", "b.py", "c.py", "z.py")
BUDGET = "topdown.shell.stop_judge.STOP_TOTAL_BUDGET_S"


class StopBudgetTests(GitRepoCase):
    def _stop(self, *, active: bool = False) -> tuple[int, str, str]:
        out, err = StringIO(), StringIO()
        payload = json.dumps({"cwd": str(self.root), "stop_hook_active": active})
        with redirect_stdout(out), redirect_stderr(err):
            code = run_stop_check(payload)
        return code, out.getvalue(), err.getvalue()

    def _commit_new_files(self, extra: dict[str, str] | None = None) -> None:
        """A trust point on an empty tree, then every file committed: all are new to the base."""
        self.write("topdown.toml", T)
        self.commit_all("config")
        write_trust(self.root)
        for position, name in enumerate(NAMES):
            self.write(name, CLEAN.replace("f(", f"f{position}("))
        for name, text in (extra or {}).items():
            self.write(name, text)
        self.commit_all("files")

    def _judged_order(self, *, active: bool = False) -> list[str]:
        real = stop_judge.judge_target
        seen: list[str] = []

        def spy(target: Path, *args: object, **kwargs: object) -> object:
            seen.append(target.name)
            return real(target, *args, **kwargs)  # type: ignore[arg-type]

        with mock.patch("topdown.shell.stop_judge.judge_target", spy):
            self._stop(active=active)
        return seen

    def test_files_differing_from_head_are_judged_first(self) -> None:
        self._commit_new_files()
        self.write("z.py", CLEAN.replace("f3(", "f9("))
        self.assertEqual(self._judged_order()[0], "z.py")

    def test_warm_stop_rejudges_only_changed_files(self) -> None:
        self._commit_new_files()
        self.assertEqual(sorted(self._judged_order()), sorted(NAMES))
        self.assertEqual(self._judged_order(), [])
        self.write("b.py", CLEAN.replace("f(", "h("))
        self.assertEqual(self._judged_order(), ["b.py"])

    def test_warm_stop_gives_the_same_findings(self) -> None:
        self._commit_new_files({"c.py": NESTED})
        cold = self._stop()
        warm = self._stop()
        self.assertEqual(cold[0], 2)
        self.assertEqual(warm, cold)

    def test_a_config_change_misses_the_cache(self) -> None:
        self._commit_new_files()
        self._stop()
        self.write("topdown.toml", T + "max_function_lines = 40\n")
        self.assertEqual(sorted(self._judged_order()), sorted(NAMES))

    def test_corrupt_cache_is_a_miss_not_a_failure(self) -> None:
        self._commit_new_files({"c.py": NESTED})
        self._stop()
        self.write(".topdown/cache/stop-verdicts.json", "{not json")
        code, _out, err = self._stop()
        self.assertEqual(code, 2)
        self.assertIn("nested-ternary", err)

    def test_tampered_entry_shape_is_a_miss(self) -> None:
        self._commit_new_files({"c.py": NESTED})
        self._stop()
        path = self.root / ".topdown" / "cache" / "stop-verdicts.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["files"]["c.py"]["outcome"] = {"blocking": "oops"}
        path.write_text(json.dumps(data), encoding="utf-8")
        code, _out, err = self._stop()
        self.assertEqual(code, 2)
        self.assertIn("nested-ternary", err)

    def test_many_new_files_ask_a_human_to_review(self) -> None:
        self.write("topdown.toml", T)
        self.commit_all("config")
        write_trust(self.root)
        for number in range(51):
            self.write(f"m{number:02d}.py", CLEAN.replace("f(", f"f{number}("))
        self.commit_all("many")
        _code, out, _err = self._stop()
        self.assertIn(
            "Topdown: 51 files changed since the trust point; "
            "a human should review and run topdown trust.",
            json.loads(out)["systemMessage"],
        )
