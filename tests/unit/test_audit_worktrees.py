"""Other worktrees in `topdown audit`: flagged only for uncommitted work or unmerged commits."""

from __future__ import annotations

import shutil
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path

from tests.unit._gitrepo import GitRepoCase
from topdown.shell.audit_cmd import run_audit
from topdown.shell.audit_worktrees import WORKTREE_STATUS_MISSING

CONFIG = '[rules]\n"CANON-03/arity" = "block"\n'
CLEAN = (
    "# [L0] Add Two Numbers\ndef add(first: int, second: int) -> int:\n    return first + second\n"
)
MOVE_LABEL = "Other worktree changed"


class WorktreeAuditCase(GitRepoCase):
    def base(self) -> str:
        self.write("topdown.toml", CONFIG)
        self.write("clean.py", CLEAN)
        return self.commit_all()

    def audit(self, since: str, path: Path | None = None) -> tuple[int, str, str]:
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = run_audit(since, path or self.root, False)
        return code, out.getvalue(), err.getvalue()

    def add_sibling(self, name: str, *flags: str) -> Path:
        path = self.tmp / name
        self.git("worktree", "add", "-q", *flags, str(path))
        return path

    def commit_in(self, path: Path, rel: str, text: str) -> None:
        (path / rel).write_text(text, encoding="utf-8")
        self.git("add", "-A", cwd=path)
        self.git("commit", "-q", "-m", f"change {rel}", cwd=path)


class SiblingDecisionTests(WorktreeAuditCase):
    def test_a_clean_sibling_at_this_head_is_not_flagged(self) -> None:
        since = self.base()
        self.add_sibling("side", "-b", "side")
        code, out, _err = self.audit(since)
        self.assertEqual(code, 0, out)
        self.assertNotIn(MOVE_LABEL, out)

    def test_a_sibling_already_merged_into_this_branch_is_not_flagged(self) -> None:
        since = self.base()
        side = self.add_sibling("side", "-b", "side")
        self.commit_in(side, "notes.txt", "merged\n")
        self.git("merge", "-q", "--no-ff", "-m", "merge side", "side")
        code, out, _err = self.audit(since)
        self.assertEqual(code, 0, out)
        self.assertNotIn(MOVE_LABEL, out)

    def test_a_sibling_with_two_unmerged_commits_is_flagged_with_the_count(self) -> None:
        since = self.base()
        side = self.add_sibling("side", "-b", "side")
        self.commit_in(side, "one.txt", "1\n")
        self.commit_in(side, "two.txt", "2\n")
        code, out, _err = self.audit(since)
        self.assertEqual(code, 2, out)
        self.assertIn(MOVE_LABEL, out)
        self.assertIn("2 commits not on this branch", out)

    def test_one_unmerged_commit_is_worded_in_the_singular(self) -> None:
        since = self.base()
        side = self.add_sibling("side", "-b", "side")
        self.commit_in(side, "one.txt", "1\n")
        code, out, _err = self.audit(since)
        self.assertEqual(code, 2, out)
        self.assertIn("1 commit not on this branch", out)
        self.assertNotIn("1 commits", out)

    def test_a_clean_branch_with_uncommitted_changes_is_flagged(self) -> None:
        since = self.base()
        side = self.add_sibling("side", "-b", "side")
        (side / "scratch.txt").write_text("x", encoding="utf-8")
        code, out, _err = self.audit(since)
        self.assertEqual(code, 2, out)
        self.assertIn("uncommitted changes", out)
        self.assertNotIn("not on this branch", out)

    def test_an_untracked_only_sibling_is_flagged_even_when_untracked_files_are_hidden(
        self,
    ) -> None:
        since = self.base()
        self.git("config", "status.showUntrackedFiles", "no")
        side = self.add_sibling("side", "-b", "side")
        (side / "scratch.txt").write_text("x", encoding="utf-8")
        code, out, _err = self.audit(since)
        self.assertEqual(code, 2, out)
        self.assertIn("uncommitted changes", out)


class SiblingEdgeCaseTests(WorktreeAuditCase):
    def test_a_missing_sibling_folder_is_not_covered_and_never_crashes(self) -> None:
        since = self.base()
        side = self.add_sibling("side", "-b", "side")
        shutil.rmtree(side)
        code, out, _err = self.audit(since)
        self.assertEqual(code, 2, out)
        self.assertNotIn(MOVE_LABEL, out)
        self.assertIn(WORKTREE_STATUS_MISSING, out)

    def test_a_missing_sibling_with_unmerged_commits_is_flagged_and_not_covered(self) -> None:
        since = self.base()
        side = self.add_sibling("side", "-b", "side")
        self.commit_in(side, "one.txt", "1\n")
        shutil.rmtree(side)
        code, out, _err = self.audit(since)
        self.assertEqual(code, 2, out)
        self.assertIn(MOVE_LABEL, out)
        self.assertIn("1 commit not on this branch", out)
        self.assertIn("its folder is missing", out)

    def test_a_detached_sibling_is_judged_by_its_commits(self) -> None:
        since = self.base()
        detached = self.add_sibling("detached", "--detach")
        code, out, _err = self.audit(since)
        self.assertEqual(code, 0, out)
        self.assertNotIn(MOVE_LABEL, out)
        self.commit_in(detached, "one.txt", "1\n")
        code, out, _err = self.audit(since)
        self.assertEqual(code, 2, out)
        self.assertIn("1 commit not on this branch", out)

    def test_a_sibling_with_no_commits_yet_is_not_flagged(self) -> None:
        since = self.base()
        self.add_sibling("empty", "--orphan", "-b", "empty")
        code, out, _err = self.audit(since)
        self.assertEqual(code, 0, out)
        self.assertNotIn(MOVE_LABEL, out)

    def test_a_bare_main_repo_is_skipped_and_its_siblings_still_judged(self) -> None:
        since = self.base()
        bare = self.tmp / "bare.git"
        self.git("clone", "-q", "--bare", str(self.root), str(bare), cwd=self.tmp)
        feature = self.tmp / "feature"
        self.git("worktree", "add", "-q", "-b", "feature", str(feature), cwd=bare)
        other = self.tmp / "other"
        self.git("worktree", "add", "-q", "-b", "other", str(other), cwd=bare)
        self.commit_in(other, "one.txt", "1\n")
        code, out, _err = self.audit(since, feature)
        self.assertEqual(code, 2, out)
        self.assertIn("1 commit not on this branch", out)
        self.assertNotIn("bare.git", out)
