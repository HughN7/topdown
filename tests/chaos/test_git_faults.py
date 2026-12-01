"""Chaos 1: git is missing, fails for one subcommand, prints garbage, or hangs.

Real subprocesses in a real temp repo. A fake `git` first on PATH misbehaves on request; for
"missing" the PATH holds no git at all. Every command must name the problem or block.
"""

from __future__ import annotations

import unittest

from tests.chaos import _world as world
from tests.chaos._cases import POSIX_ONLY, ChaosCase, slow

FAILING_SUBCOMMANDS = ("rev-parse", "cat-file --batch", "diff", "show", "for-each-ref", "all")


@POSIX_ONLY
class GitMissingTests(ChaosCase):
    def test_smoke_git_missing_never_passes_silently(self) -> None:
        results = self.run_all(world.no_git_env(self.root))
        self.assert_rule_holds(list(results.values()))

    def test_smoke_git_missing_edit_hook_still_blocks(self) -> None:
        # The edit hook judges the file itself and needs no git to name the finding.
        self.assert_blocks(world.run_edit(self.repo, world.no_git_env(self.root)))

    def test_smoke_git_missing_check_still_blocks(self) -> None:
        result = world.run_check(self.repo, world.no_git_env(self.root))
        self.assertEqual(result.code, 1, result.text)
        self.assertIn(world.FINDING_ID, result.text)

    def test_smoke_git_missing_audit_names_it(self) -> None:
        result = world.run(
            ["audit", "--since", self.base], self.repo, env=world.no_git_env(self.root)
        )
        self.assertEqual(result.code, 2, result.text)
        self.assertIn("git", result.text)


@POSIX_ONLY
class GitSubcommandFailsTests(ChaosCase):
    """git exits 128 for one subcommand while everything else works."""

    def run_failing(self, subcommand: str) -> dict[str, world.Result]:
        shim = world.install_shim(self.root)
        return self.run_all(world.shim_env(shim, CHAOS_GIT_FAIL=subcommand))

    def test_smoke_rev_parse_fails(self) -> None:
        self.assert_rule_holds(list(self.run_failing("rev-parse").values()))

    @slow
    def test_every_subcommand_failure_is_named_or_blocks(self) -> None:
        for subcommand in FAILING_SUBCOMMANDS:
            with self.subTest(subcommand=subcommand):
                results = self.run_failing(subcommand)
                self.assert_rule_holds(list(results.values()))

    @slow
    def test_failure_exit_codes_other_than_128(self) -> None:
        shim = world.install_shim(self.root)
        env = world.shim_env(shim, CHAOS_GIT_FAIL="all", CHAOS_GIT_CODE="1")
        self.assert_rule_holds(list(self.run_all(env).values()))

    @slow
    def test_stop_never_exits_zero_silently_when_cat_file_fails(self) -> None:
        results = self.run_failing("cat-file --batch")
        self.assert_blocks(results["stop"])


@POSIX_ONLY
class GitGarbageTests(ChaosCase):
    @slow
    def test_garbage_output_gives_named_line_not_traceback(self) -> None:
        shim = world.install_shim(self.root)
        results = self.run_all(world.shim_env(shim, CHAOS_GIT_MODE="garbage"))
        self.assert_rule_holds(list(results.values()))

    @slow
    def test_garbage_output_stop_blocks_on_the_first_attempt(self) -> None:
        shim = world.install_shim(self.root)
        stop = world.run_stop(self.repo, world.shim_env(shim, CHAOS_GIT_MODE="garbage"))
        self.assertEqual(stop.code, 2, stop.text)
        self.assertNotIn("Traceback", stop.text)

    @slow
    def test_garbage_output_edit_hook_names_the_failure(self) -> None:
        shim = world.install_shim(self.root)
        edit = world.run_edit(self.repo, world.shim_env(shim, CHAOS_GIT_MODE="garbage"))
        self.assertNotEqual(edit.code, 0, edit.text)


@POSIX_ONLY
class GitHangTests(ChaosCase):
    """git sleeps far longer than the hook budget. Run once; each test reads the same results."""

    def setUp(self) -> None:
        super().setUp()
        shim = world.install_shim(self.root)
        env = world.shim_env(shim, CHAOS_GIT_MODE="hang", CHAOS_GIT_HANG="45")
        self.env = env

    @slow
    def test_hang_is_named_or_blocks_and_never_a_traceback(self) -> None:
        results = {
            "edit": world.run_edit(self.repo, self.env, 80),
            "stop": world.run_stop(self.repo, self.env, 80),
            "audit": world.run(
                ["audit", "--since", self.base], self.repo, env=self.env, timeout=80
            ),
        }
        self.assert_rule_holds(list(results.values()))

    # chaos-1: the harness kills a hook after 15s and a kill reads as a pass, so both hooks must
    # print their verdict inside the budget even when git never answers.
    @slow
    def test_hang_edit_hook_finishes_inside_the_harness_budget(self) -> None:
        edit = world.run_edit(self.repo, self.env, 80)
        self.assertLessEqual(edit.seconds, world.HOOK_BUDGET_SECONDS, edit.text)

    @slow
    def test_hang_edit_hook_names_the_silent_git_and_keeps_the_finding(self) -> None:
        edit = world.run_edit(self.repo, self.env, 80)
        self.assertIn("could not check", edit.text)
        self.assertIn("git did not respond within", edit.text)
        self.assertIn(
            world.FINDING_ID, edit.text
        )  # Why: the edit stays allowed, as for any unproven HEAD
        self.assertNotIn("not in a git repository", edit.text)

    # FINDING (chaos-1, same cause): Stop also runs ~30s against a 15s harness budget.
    @slow
    def test_hang_stop_hook_finishes_inside_the_harness_budget(self) -> None:
        stop = world.run_stop(self.repo, self.env, 80)
        self.assertLessEqual(stop.seconds, world.HOOK_BUDGET_SECONDS, stop.text)

    @slow
    def test_hang_stop_hook_fails_closed_and_names_the_silent_git(self) -> None:
        stop = world.run_stop(self.repo, self.env, 80)
        self.assertEqual(stop.code, 2, stop.text)
        self.assertIn("git did not respond within", stop.text)
        self.assertNotIn("not a git repository", stop.text)

    @slow
    def test_hang_audit_names_the_silent_git_not_a_missing_repo(self) -> None:
        audit = world.run(["audit", "--since", self.base], self.repo, env=self.env, timeout=80)
        self.assertEqual(audit.code, 2, audit.text)
        self.assertIn("git did not respond", audit.text)
        self.assertNotIn("not inside a git repository", audit.text)


if __name__ == "__main__":
    unittest.main()
