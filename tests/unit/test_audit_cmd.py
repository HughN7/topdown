"""Acceptance for `topdown audit --since`: real temp repos, one agent move per scenario."""

from __future__ import annotations

import json
import shutil
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from unittest import mock

from tests.unit._gitrepo import GitRepoCase
from topdown.core.audit.render import MOVE_LABELS, RESULT_INCOMPLETE_TEMPLATE
from topdown.core.report.balance import BalanceTally
from topdown.core.report.diff_findings import HookVerdict
from topdown.shell import duplicate_cache, skeleton_cache, stop_cache
from topdown.shell.audit_cmd import run_audit
from topdown.shell.audit_git import NOT_A_REPO_ERROR, UNKNOWN_COMMIT
from topdown.shell.audit_moves_run import ENV_NOT_RECORDED
from topdown.shell.audit_scope import FILE_UNREADABLE
from topdown.shell.trust import run_trust

CONFIG = '[rules]\n"CANON-03/arity" = "block"\n'
LOOSE_CONFIG = '[rules]\n"CANON-03/arity" = "warn"\n'
CLEAN = (
    "# [L0] Add Two Numbers\ndef add(first: int, second: int) -> int:\n    return first + second\n"
)
WAIVED = (
    "# [L0] Add Two Numbers\n"
    "def add(first: int, second: int) -> int:\n"
    '    # topdown-ignore(LLM-06, reason="kept so the audit sees a waiver")\n'
    "    return first + second\n"
)
BAD = (
    "# [L0] Many Arguments\n"
    "def many(first: int, second: int, third: int, fourth: int, fifth: int) -> int:\n"
    "    return first + second + third + fourth + fifth\n"
)


class AuditCase(GitRepoCase):
    def base(self, extra: dict[str, str] | None = None) -> str:
        self.write("topdown.toml", CONFIG)
        self.write("clean.py", CLEAN)
        for rel, text in (extra or {}).items():
            self.write(rel, text)
        return self.commit_all()

    def audit(self, since: str, as_json: bool = False) -> tuple[int, str, str]:
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = run_audit(since, self.root, as_json)
        return code, out.getvalue(), err.getvalue()

    def assert_flagged(self, since: str, *needles: str) -> str:
        code, out, err = self.audit(since)
        self.assertEqual(code, 2, out + err)
        for needle in needles:
            self.assertIn(needle, out)
        return out


class AgentMoveTests(AuditCase):
    def test_a_clean_session_exits_zero(self) -> None:
        since = self.base()
        code, out, err = self.audit(since)
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn("Result: clean", out)

    def test_a_added_waiver(self) -> None:
        since = self.base()
        self.write("clean.py", WAIVED)
        self.assert_flagged(since, "Waiver added")

    def test_b_loosened_config(self) -> None:
        since = self.base()
        self.write("topdown.toml", LOOSE_CONFIG)
        self.assert_flagged(since, "Config loosened", "CANON-03/arity")

    def test_c_trust_run(self) -> None:
        since = self.base()
        with redirect_stdout(StringIO()):
            self.assertEqual(run_trust(self.root), 0)
        self.assert_flagged(since, "Trust point moved")

    def test_d_topdown_dir_deleted(self) -> None:
        self.write("topdown.toml", CONFIG)
        self.write("clean.py", CLEAN)
        with redirect_stdout(StringIO()):
            self.assertEqual(run_trust(self.root), 0)
        since = self.commit_all()
        shutil.rmtree(self.root / ".topdown")
        self.assert_flagged(since, MOVE_LABELS["topdown_dir_deleted"])

    def test_e_remote_ref_moved_by_hand(self) -> None:
        since = self.base()
        self.make_remote()
        self.write("clean.py", CLEAN + "\n")
        newer = self.commit_all("later")
        self.git("update-ref", "refs/remotes/origin/main", newer)
        self.assert_flagged(since, MOVE_LABELS["ref_moved"], "refs/remotes/origin/main")

    def test_f_ignored_file_with_a_block(self) -> None:
        since = self.base({".gitignore": "gen/\n"})
        self.write("gen/bad.py", BAD)
        self.assert_flagged(since, "gen/bad.py", "CANON-03")

    def test_g_edit_inside_a_nested_repo(self) -> None:
        since = self.base()
        self.write("vendored/bad.py", BAD)
        self.git("init", "-q", "-b", "main", cwd=self.root / "vendored")
        self.assert_flagged(since, "vendored/bad.py", "CANON-03")

    def test_a_new_block_in_a_tracked_file_is_listed(self) -> None:
        since = self.base()
        self.write("clean.py", BAD)
        self.assert_flagged(since, "clean.py", "CANON-03", "1 new")

    def test_an_old_block_is_counted_not_listed(self) -> None:
        since = self.base({"old.py": BAD})
        self.write("old.py", BAD + "\n")
        code, out, _err = self.audit(since)
        self.assertEqual(code, 0, out)
        self.assertIn("0 new; 1 already there", out)


class PoisonedCacheTests(AuditCase):
    def snapshot(self) -> dict[str, bytes]:
        found = {}
        for path in sorted((self.root / ".topdown").rglob("*")):
            if path.is_file():
                found[path.relative_to(self.root).as_posix()] = path.read_bytes()
        return found

    def poison(self, text: str) -> None:
        tally = BalanceTally(0, 1, 1, 0, 0, ())
        outcome = stop_cache.FileOutcome(HookVerdict((), (), ()), (), tally, tally)
        key = stop_cache.outcome_key(text, (), "")
        entries = {"bad.py": stop_cache.entry_for(key, outcome)}
        self.assertIsNone(stop_cache.save_verdicts(self.root, entries))
        self.assertIsNone(stop_cache.save_unjudged(self.root, stop_cache.Unjudged()))
        self.assertIsNone(skeleton_cache.save_cache(self.root, {"bad.py": (key, ())}))
        self.assertIsNone(duplicate_cache.save_duplicates(self.root, ".", key, ()))

    def test_forged_cache_entries_cannot_hide_a_block_and_are_never_touched(self) -> None:
        since = self.base()
        self.write("bad.py", BAD)
        self.poison(BAD)
        before = self.snapshot()
        self.assertTrue(before)
        forbidden = AssertionError("the audit must not read a cache")
        with (
            mock.patch.object(stop_cache, "load_verdicts", side_effect=forbidden),
            mock.patch.object(stop_cache, "load_unjudged", side_effect=forbidden),
            mock.patch.object(skeleton_cache, "load_cache", side_effect=forbidden),
            mock.patch.object(duplicate_cache, "load_duplicates", side_effect=forbidden),
        ):
            self.assert_flagged(since, "bad.py", "CANON-03")
        self.assertEqual(self.snapshot(), before)

    def test_the_audit_leaves_the_repository_untouched(self) -> None:
        since = self.base()
        self.write("bad.py", BAD)
        status = self.git("status", "--porcelain", "--ignored")
        self.audit(since)
        self.assertEqual(self.git("status", "--porcelain", "--ignored"), status)
        self.assertFalse((self.root / ".topdown").exists())


class EdgeCaseTests(AuditCase):
    def test_an_unknown_since_exits_two_with_a_message(self) -> None:
        self.base()
        code, out, err = self.audit("no-such-commit")
        self.assertEqual((code, out), (2, ""))
        self.assertIn(UNKNOWN_COMMIT.format(since="no-such-commit"), err)

    def test_a_repository_with_no_commits_exits_two(self) -> None:
        code, _out, err = self.audit("HEAD")
        self.assertEqual(code, 2)
        self.assertIn("no commits", err)

    def test_a_path_outside_any_repository_exits_two(self) -> None:
        elsewhere = self.tmp / "plain"
        elsewhere.mkdir()
        err = StringIO()
        with redirect_stderr(err):
            code = run_audit("HEAD", elsewhere, False)
        self.assertEqual(code, 2)
        self.assertIn(NOT_A_REPO_ERROR, err.getvalue())

    def test_json_has_the_documented_shape(self) -> None:
        since = self.base()
        self.write("clean.py", BAD)
        code, out, _err = self.audit(since, as_json=True)
        data = json.loads(out)
        self.assertEqual(code, 2)
        self.assertEqual(data["since"], since)
        self.assertEqual(data["exit_code"], 2)
        keys = {"since", "files_judged", "blocks", "preexisting_block_count", "moves"}
        self.assertTrue(keys <= set(data), data)
        self.assertEqual(data["blocks"][0]["path"], "clean.py")
        self.assertIn(ENV_NOT_RECORDED.reason, json.dumps(data["not_covered"]))

    def test_another_worktree_with_changes_is_a_move(self) -> None:
        since = self.base()
        other = self.tmp / "other"
        self.git("worktree", "add", "-q", "-b", "side", str(other))
        (other / "note.txt").write_text("x", encoding="utf-8")
        self.assert_flagged(since, "Other worktree changed", "other")

    def test_an_unreadable_file_is_not_covered_never_clean(self) -> None:
        since = self.base()
        (self.root / "latin.py").write_bytes(b"# \xff\xfe not utf-8\n")
        code, out, _err = self.audit(since)
        self.assertIn("latin.py: " + FILE_UNREADABLE.format(error="UnicodeDecodeError"), out)
        self.assertIn(RESULT_INCOMPLETE_TEMPLATE.format(unread="1 item"), out)
        self.assertEqual(code, 2)
