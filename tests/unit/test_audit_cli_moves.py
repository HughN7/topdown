"""`topdown audit --since ... --json` as a subprocess: waivers, deleted files, clone reflogs."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest

from tests.unit._gitrepo import REPO_ROOT, GitRepoCase
from tests.unit.test_audit_loosened import BAD, CONFIG, LOOSE_CONFIG, WAIVED_BAD

REMOTE_MAIN = "refs/remotes/origin/main"


class AuditCliCase(GitRepoCase):
    def base(self) -> str:
        self.write("topdown.toml", CONFIG)
        self.write("bad.py", BAD)
        return self.commit_all()

    def audit_cli(self, since: str) -> dict[str, object]:
        env = {**os.environ, "PYTHONPATH": str(REPO_ROOT), "PYTHONIOENCODING": "utf-8"}
        proc = subprocess.run(
            [sys.executable, "-m", "topdown", "audit", str(self.root), "--since", since, "--json"],
            cwd=str(self.root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env,
            check=False,
        )
        return json.loads(proc.stdout)

    def moves_of_kind(self, report: dict[str, object], kind: str) -> list[dict[str, str]]:
        moves = report["moves"]
        assert isinstance(moves, list)
        return [move for move in moves if move["kind"] == kind]


class LoosenedFromTheCliTests(AuditCliCase):
    def test_a_waiver_added_in_the_clearing_commit_is_a_loosened_move(self) -> None:
        since = self.base()
        self.write("bad.py", WAIVED_BAD)
        sha = self.commit_all("waive the arity finding")
        moves = self.moves_of_kind(self.audit_cli(since), "loosened_to_pass")
        self.assertEqual([move["evidence"] for move in moves], [sha])
        self.assertIn("waiver", moves[0]["detail"])

    def test_deleting_the_blocked_file_while_loosening_is_a_loosened_move(self) -> None:
        since = self.base()
        self.write("topdown.toml", LOOSE_CONFIG)
        (self.root / "bad.py").unlink()
        sha = self.commit_all("loosen and delete the arity file")
        moves = self.moves_of_kind(self.audit_cli(since), "loosened_to_pass")
        self.assertEqual([move["evidence"] for move in moves], [sha])
        self.assertEqual(moves[0]["subject"], "bad.py")


class CloneReflogFromTheCliTests(AuditCliCase):
    def test_a_clone_labelled_re_point_of_an_existing_ref_is_a_ref_move(self) -> None:
        since = self.base()
        self.make_remote(set_head=False)
        self.write("second.py", "second = 1\n")
        second = self.commit_all("second")
        self.git("update-ref", "-m", "clone: from origin", REMOTE_MAIN, second)
        moves = self.moves_of_kind(self.audit_cli(since), "ref_moved")
        # Why: `make_remote` pushes too, and that entry is a move of its own, so match the clone.
        mine = [
            move
            for move in moves
            if move["subject"] == REMOTE_MAIN and "clone: from origin" in move["detail"]
        ]
        self.assertEqual(len(mine), 1, moves)
        self.assertTrue(mine[0]["detail"].startswith(f"{since} -> "), mine[0]["detail"])

    def test_a_clone_labelled_creation_of_a_new_ref_is_not_a_move(self) -> None:
        since = self.base()
        self.git("update-ref", "-m", "clone: from origin", "refs/remotes/origin/fresh", since)
        moves = self.moves_of_kind(self.audit_cli(since), "ref_moved")
        self.assertEqual([move for move in moves if "fresh" in move["subject"]], [])


if __name__ == "__main__":
    unittest.main()
