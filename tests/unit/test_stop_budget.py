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

    def test_over_budget_first_stop_blocks_and_names_the_count(self) -> None:
        self._commit_new_files()
        with mock.patch(BUDGET, 0.0):
            code, _out, err = self._stop()
        self.assertEqual(code, 2)
        self.assertIn(
            "Topdown: stop check incomplete: 4 file(s) not checked yet; "
            "they are checked first on the next stop.",
            err,
        )
        self.assertIn("topdown check a.py b.py c.py z.py", err)
        self.assertNotIn("--changed", err)

    def test_unchecked_block_finding_is_reported_on_the_next_stop(self) -> None:
        self._commit_new_files({"z.py": NESTED})
        with mock.patch(BUDGET, 0.0):
            first, _out, first_err = self._stop()
        self.assertEqual(first, 2)
        self.assertNotIn("nested-ternary", first_err)
        code, _out, err = self._stop()
        self.assertEqual(code, 2)
        self.assertIn("nested-ternary", err)
        self.assertNotIn("incomplete", err)

    def test_loop_guard_passes_with_a_notice_naming_how_many_remain(self) -> None:
        self._commit_new_files()
        with mock.patch(BUDGET, 0.0):
            code, out, _err = self._stop(active=True)
        self.assertEqual(code, 0)
        message = json.loads(out)["systemMessage"]
        self.assertIn("4 file(s) not checked", message)
        self.assertIn("run `topdown check a.py b.py c.py z.py`", message)

    def test_leftovers_are_judged_first_on_the_next_stop(self) -> None:
        self._commit_new_files()
        calls = iter([False, False, True, True, True, True])
        with mock.patch.object(stop_judge, "_over_total", lambda _start: next(calls, True)):
            self.assertEqual(self._stop()[0], 2)
        self.assertEqual(sorted(stop_judge.load_unjudged(self.root).paths), ["c.py", "z.py"])
        self.write("a.py", CLEAN.replace("f(", "g("))  # an earlier file turns dirty again
        order = self._judged_order()
        self.assertEqual(order[0], "a.py")  # this turn's edit leads
        self.assertEqual(order[1:3], ["c.py", "z.py"])  # then the files left over last time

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

    def test_over_budget_does_no_per_file_git_work(self) -> None:
        self.write("topdown.toml", T)
        self.commit_all("config")
        write_trust(self.root)
        for number in range(40):
            self.write(f"m{number:02d}.py", CLEAN.replace("f(", f"f{number}("))
        self.commit_all("many")
        with (
            mock.patch(BUDGET, 0.0),
            mock.patch("topdown.shell.stop_judge.head_blob") as blob,
            mock.patch("topdown.shell.stop_judge.basis_for") as basis,
        ):
            code, _out, err = self._stop()
        self.assertEqual(code, 2)
        self.assertIn("40 file(s) not checked yet", err)
        blob.assert_not_called()
        basis.assert_not_called()

    def test_key_costs_no_git_call_per_file(self) -> None:
        self._commit_new_files()
        with mock.patch("topdown.shell.stop_judge.head_blob") as blob:
            self._stop()
        blob.assert_not_called()

    def test_a_different_base_commit_misses_the_cache(self) -> None:
        self._commit_new_files()
        self._stop()
        self.assertEqual(self._judged_order(), [])
        with mock.patch("topdown.shell.stop_judge.resolve_commit", return_value="f" * 40):
            self.assertEqual(sorted(self._judged_order()), sorted(NAMES))

    def test_new_grammar_facts_miss_the_cache(self) -> None:
        self._commit_new_files()
        self._stop()
        real = stop_judge.probe_grammar_facts()
        changed = {name: facts._replace(pack_version="9.9.9") for name, facts in real.items()}
        with mock.patch("topdown.shell.stop_judge.probe_grammar_facts", return_value=changed):
            self.assertEqual(sorted(self._judged_order()), sorted(NAMES))

    def test_duplicate_pass_cut_for_time_blocks_then_runs_first(self) -> None:
        self._commit_new_files()
        with mock.patch("topdown.shell.stop_judge.STOP_BUDGET_S", 0.0):
            code, _out, err = self._stop()
        self.assertEqual(code, 2)
        self.assertIn(
            "Topdown: stop check incomplete: the duplicate check did not finish; "
            "it runs first on the next stop.",
            err,
        )
        self.assertTrue(stop_judge.load_unjudged(self.root).duplicates)
        code, _out, err = self._stop()
        self.assertEqual(code, 0)
        self.assertFalse(stop_judge.load_unjudged(self.root).duplicates)

    def test_duplicate_pass_cut_under_the_loop_guard_passes_with_a_notice(self) -> None:
        self._commit_new_files()
        with mock.patch("topdown.shell.stop_judge.STOP_BUDGET_S", 0.0):
            code, out, _err = self._stop(active=True)
        self.assertEqual(code, 0)
        self.assertIn("duplicate check skipped", json.loads(out)["systemMessage"])

    def test_pending_duplicate_pass_runs_before_the_files(self) -> None:
        self._commit_new_files()
        self.write(".topdown/cache/stop-unjudged.json", '{"paths": [], "duplicates": true}')
        order: list[str] = []
        real_dup = stop_judge._duplicates_for
        real_judge = stop_judge.judge_target

        def dup(*args: object, **kwargs: object) -> object:
            order.append("dup")
            return real_dup(*args, **kwargs)  # type: ignore[arg-type]

        def judge(target: Path, *args: object, **kwargs: object) -> object:
            order.append("file")
            return real_judge(target, *args, **kwargs)  # type: ignore[arg-type]

        with (
            mock.patch("topdown.shell.stop_judge._duplicates_for", dup),
            mock.patch("topdown.shell.stop_judge.judge_target", judge),
        ):
            self._stop()
        self.assertEqual(order[0], "dup")

    def test_excluded_files_do_not_count_toward_the_review_line(self) -> None:
        self.write("topdown.toml", T + "exclude_dirs = ['vendor']\n")
        self.commit_all("config")
        write_trust(self.root)
        for number in range(51):
            self.write(f"vendor/v{number:02d}.py", CLEAN.replace("f(", f"f{number}("))
        self.write("a.py", CLEAN)
        self.commit_all("vendored")
        _code, out, _err = self._stop()
        self.assertNotIn("a human should review", out)

    def test_finding_order_is_the_same_cold_and_warm(self) -> None:
        self._commit_new_files({"b.py": NESTED, "z.py": NESTED})
        cold = self._stop()
        self.write("a.py", CLEAN.replace("f(", "k("))  # one file changes; the rest are cached
        warm = self._stop()
        self.assertEqual(cold[2].index("b.py") < cold[2].index("z.py"), True)
        self.assertEqual(warm[2].index("b.py") < warm[2].index("z.py"), True)
