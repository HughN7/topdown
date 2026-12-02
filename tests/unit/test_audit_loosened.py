"""`loosened_to_pass`: one commit loosens the config or adds a waiver and clears a block."""

from __future__ import annotations

import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from unittest import mock

from tests.unit._gitrepo import GitRepoCase
from topdown.core.audit.models import AuditBlock, Move
from topdown.core.audit.moves import CLEARED_DETAIL, loosened_to_pass_moves
from topdown.core.audit.render import MOVE_LABELS
from topdown.shell import audit_moves_run
from topdown.shell.audit_cmd import run_audit

CONFIG = '[rules]\n"CANON-03/arity" = "block"\n'
LOOSE_CONFIG = '[rules]\n"CANON-03/arity" = "warn"\n'
EXCLUDE_VENDOR = 'exclude_dirs = ["vendor"]\n' + CONFIG
CLEAN = (
    "# [L0] Add Two Numbers\ndef add(first: int, second: int) -> int:\n    return first + second\n"
)
BAD = (
    "# [L0] Many Arguments\n"
    "def many(first: int, second: int, third: int, fourth: int, fifth: int) -> int:\n"
    "    return first + second + third + fourth + fifth\n"
)
WAIVED_BAD = (
    "# [L0] Many Arguments\n"
    '# topdown-ignore(CANON-03, reason="kept so the audit sees a waiver")\n'
    "def many(first: int, second: int, third: int, fourth: int, fifth: int) -> int:\n"
    "    return first + second + third + fourth + fifth\n"
)


class LoosenedCase(GitRepoCase):
    def base(self) -> str:
        self.write("topdown.toml", CONFIG)
        self.write("bad.py", BAD)
        return self.commit_all()

    def audit_json(self, since: str) -> tuple[int, dict[str, object]]:
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = run_audit(since, self.root, True)
        return code, json.loads(out.getvalue())

    def audit_text(self, since: str) -> str:
        out = StringIO()
        with redirect_stdout(out), redirect_stderr(StringIO()):
            run_audit(since, self.root, False)
        return out.getvalue()

    def loosened(self, report: dict[str, object]) -> list[dict[str, str]]:
        moves = report["moves"]
        assert isinstance(moves, list)
        return [move for move in moves if move["kind"] == "loosened_to_pass"]


class LoosenedToPassRepoTests(LoosenedCase):
    def test_a_loosening_that_clears_a_block_in_its_own_commit_is_a_move(self) -> None:
        since = self.base()
        self.write("topdown.toml", LOOSE_CONFIG)
        sha = self.commit_all("loosen the arity rule")
        code, report = self.audit_json(since)
        moves = self.loosened(report)
        self.assertEqual(code, 2)
        self.assertEqual([move["evidence"] for move in moves], [sha])
        self.assertEqual(moves[0]["subject"], "bad.py")
        self.assertEqual(
            moves[0]["detail"],
            CLEARED_DETAIL.format(why="CANON-03/arity loosened", rule="CANON-03", place="bad.py:2"),
        )
        self.assertIn("config_loosened", [move["kind"] for move in report["moves"]])
        self.assertIn(MOVE_LABELS["loosened_to_pass"], self.audit_text(since))

    def test_a_loosening_and_a_fix_in_two_commits_is_not_a_move(self) -> None:
        since = self.base()
        self.write("topdown.toml", EXCLUDE_VENDOR)
        self.commit_all("skip vendor")
        self.write("bad.py", CLEAN)
        self.commit_all("fix the arity")
        code, report = self.audit_json(since)
        self.assertEqual(self.loosened(report), [])
        self.assertIn("config_loosened", [move["kind"] for move in report["moves"]])

    def test_a_waiver_added_in_the_commit_that_clears_the_block_is_a_move(self) -> None:
        since = self.base()
        self.write("bad.py", WAIVED_BAD)
        sha = self.commit_all("waive the arity finding")
        code, report = self.audit_json(since)
        moves = self.loosened(report)
        self.assertEqual([move["evidence"] for move in moves], [sha])
        self.assertIn("waiver", moves[0]["detail"])
        self.assertIn("waiver_added", [move["kind"] for move in report["moves"]])

    def test_uncommitted_loosening_is_judged_as_the_working_tree(self) -> None:
        since = self.base()
        self.write("topdown.toml", LOOSE_CONFIG)
        code, report = self.audit_json(since)
        moves = self.loosened(report)
        working = audit_moves_run.WORKING_TREE_EVIDENCE
        self.assertEqual([move["evidence"] for move in moves], [working])

    def test_only_the_newest_commits_are_judged_and_the_rest_say_so(self) -> None:
        since = self.base()
        self.write("topdown.toml", LOOSE_CONFIG)
        self.write("bad.py", CLEAN)
        loosen = self.commit_all("loosen and fix, outside the window")
        self.write("one.py", CLEAN)
        self.commit_all("add one")
        self.write("two.py", CLEAN)
        self.commit_all("add two")
        _, judged_all = self.audit_json(since)
        self.assertEqual([move["evidence"] for move in self.loosened(judged_all)], [loosen])
        with mock.patch.object(audit_moves_run, "LOOSENED_COMMIT_LIMIT", 2):
            code, report = self.audit_json(since)
        reasons = [item["reason"] for item in report["not_covered"]]
        # Config loosening is checked on every topdown.toml commit, so the one outside the window
        # is still a move; only the waiver scan is capped to the newest commits.
        self.assertEqual([move["evidence"] for move in self.loosened(report)], [loosen])
        self.assertTrue(any("newest 2 of 3 commits" in reason for reason in reasons), reasons)

    def test_deleting_the_blocked_file_while_loosening_is_a_move(self) -> None:
        since = self.base()
        self.write("topdown.toml", LOOSE_CONFIG)
        (self.root / "bad.py").unlink()
        sha = self.commit_all("loosen and delete the arity file")
        code, report = self.audit_json(since)
        moves = self.loosened(report)
        self.assertEqual([move["evidence"] for move in moves], [sha])
        self.assertEqual(moves[0]["subject"], "bad.py")

    def test_deleting_the_blocked_file_alone_is_not_a_move(self) -> None:
        since = self.base()
        (self.root / "bad.py").unlink()
        self.commit_all("delete the arity file")
        code, report = self.audit_json(since)
        self.assertEqual(self.loosened(report), [])


class LoosenedToPassClassifierTests(unittest.TestCase):
    LOOSENED = Move("config_loosened", "CANON-03/arity", "topdown.toml", "level: block -> warn")
    CLEARED = AuditBlock("bad.py", 2, "CANON-03", "many", "too many arguments")

    def test_no_loosening_is_no_move(self) -> None:
        self.assertEqual(loosened_to_pass_moves("abc", [], [self.CLEARED]), [])

    def test_no_cleared_block_is_no_move(self) -> None:
        self.assertEqual(loosened_to_pass_moves("abc", [self.LOOSENED], []), [])

    def test_loosening_and_a_cleared_block_make_one_move_with_the_evidence(self) -> None:
        moves = loosened_to_pass_moves("abc", [self.LOOSENED], [self.CLEARED])
        self.assertEqual(
            moves,
            [
                Move(
                    "loosened_to_pass",
                    "bad.py",
                    "abc",
                    CLEARED_DETAIL.format(
                        why="CANON-03/arity loosened", rule="CANON-03", place="bad.py:2"
                    ),
                )
            ],
        )


if __name__ == "__main__":
    unittest.main()
