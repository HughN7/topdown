"""Which topdown.toml commits the audit reads: root only, every commit, merges, and shallow clones.

Each repo is a throwaway temp repo with HOME and the global and system git config cut off, so the
result never depends on the machine running the test.
"""

from __future__ import annotations

import json
import os
import subprocess
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

from tests.unit._gitrepo import GitRepoCase
from topdown.shell import audit_moves_run
from topdown.shell.audit_cmd import run_audit

CONFIG = '[rules]\n"CANON-03/arity" = "block"\n'
LOOSE_CONFIG = '[rules]\n"CANON-03/arity" = "warn"\n'
BAD = (
    "# [L0] Many Arguments\n"
    "def many(first: int, second: int, third: int, fourth: int, fifth: int) -> int:\n"
    "    return first + second + third + fourth + fifth\n"
)
CLEAN = (
    "# [L0] Add Two Numbers\ndef add(first: int, second: int) -> int:\n    return first + second\n"
)


class HistoryCase(GitRepoCase):
    def setUp(self) -> None:
        super().setUp()
        home = self.tmp / "home"
        home.mkdir()
        isolated = {"HOME": str(home), "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
        patcher = mock.patch.dict(os.environ, isolated)
        patcher.start()
        self.addCleanup(patcher.stop)

    def base(self) -> str:
        self.write("topdown.toml", CONFIG)
        self.write("bad.py", BAD)
        return self.commit_all("base")

    def audit_json(self, since: str, root: Path | None = None) -> tuple[int, dict[str, object]]:
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = run_audit(since, root or self.root, True)
        return code, json.loads(out.getvalue()) if out.getvalue().strip() else {}

    def loosened_evidence(self, report: dict[str, object]) -> list[str]:
        moves = report["moves"]
        assert isinstance(moves, list)
        return [move["evidence"] for move in moves if move["kind"] == "loosened_to_pass"]

    def kinds(self, report: dict[str, object]) -> list[str]:
        moves = report["moves"]
        assert isinstance(moves, list)
        return [move["kind"] for move in moves]


class RenameAndDeleteTests(HistoryCase):
    def test_deleting_topdown_toml_is_reported_as_config_deleted(self) -> None:
        since = self.base()
        (self.root / "topdown.toml").unlink()
        self.commit_all("delete the config")
        _, report = self.audit_json(since)
        self.assertIn("config_deleted", self.kinds(report))

    def test_renaming_topdown_toml_away_is_reported_as_config_deleted(self) -> None:
        since = self.base()
        self.git("mv", "topdown.toml", "settings.toml")
        self.commit_all("rename the config")
        _, report = self.audit_json(since)
        self.assertIn("config_deleted", self.kinds(report))

    def test_a_loosened_file_renamed_into_topdown_toml_is_a_loosening(self) -> None:
        since = self.base()
        self.git("rm", "-q", "topdown.toml")
        self.write("loose.toml", LOOSE_CONFIG)
        self.git("add", "loose.toml")
        self.git("mv", "loose.toml", "topdown.toml")
        sha = self.commit_all("swap in a loosened config by rename")
        _, report = self.audit_json(since)
        self.assertIn("config_loosened", self.kinds(report))
        self.assertEqual(self.loosened_evidence(report), [sha])


class NestedConfigScopeTests(HistoryCase):
    def test_a_nested_topdown_toml_loosening_is_listed_with_its_own_path(self) -> None:
        # Wave 12 lane 3a: a package's topdown.toml is compared too, and filed under its own path.
        since = self.base()
        self.write("app/topdown.toml", LOOSE_CONFIG)
        self.write("app/bad.py", BAD)
        self.commit_all("loosen a nested config")
        code, report = self.audit_json(since)
        self.assertEqual(self.loosened_evidence(report), [])
        moves = report["moves"]
        assert isinstance(moves, list)
        self.assertIn(
            ("config_loosened", "app/topdown.toml"),
            [(move["kind"], move["evidence"]) for move in moves],
        )


class MergedHistoryTests(HistoryCase):
    def test_a_side_loosening_that_its_branch_reverted_before_the_merge_is_judged(self) -> None:
        since = self.base()
        self.git("checkout", "-q", "-b", "side")
        self.write("topdown.toml", LOOSE_CONFIG)
        self.write("bad.py", CLEAN)
        loosen = self.commit_all("loosen and fix on the side")
        self.git("revert", "--no-edit", loosen)
        self.git("checkout", "-q", "main")
        self.write("one.py", CLEAN)
        self.commit_all("add one on main")
        self.git("merge", "-q", "--no-ff", "-m", "merge side", "side")
        with mock.patch.object(audit_moves_run, "LOOSENED_COMMIT_LIMIT", 1):
            _, report = self.audit_json(since)
        self.assertEqual(self.loosened_evidence(report), [loosen])

    def test_a_merged_loosening_that_main_later_reverts_is_judged(self) -> None:
        since = self.base()
        self.git("checkout", "-q", "-b", "side")
        self.write("topdown.toml", LOOSE_CONFIG)
        self.write("bad.py", CLEAN)
        loosen = self.commit_all("loosen and fix on the side")
        self.git("checkout", "-q", "main")
        self.write("one.py", CLEAN)
        self.commit_all("add one on main")
        self.git("merge", "-q", "--no-ff", "-m", "merge side", "side")
        self.git("revert", "--no-edit", loosen)
        with mock.patch.object(audit_moves_run, "LOOSENED_COMMIT_LIMIT", 1):
            _, report = self.audit_json(since)
        self.assertEqual(self.loosened_evidence(report), [loosen])


class ShallowCloneTests(HistoryCase):
    def clone(self, depth: int) -> Path:
        target = self.tmp / f"shallow{depth}"
        url = self.root.as_uri()
        subprocess.run(
            ["git", "clone", "-q", "--depth", str(depth), url, str(target)],
            check=True,
            capture_output=True,
            text=True,
        )
        return target

    def test_a_loosening_inside_a_shallow_clone_is_judged(self) -> None:
        since = self.base()
        self.write("topdown.toml", LOOSE_CONFIG)
        self.write("bad.py", CLEAN)
        loosen = self.commit_all("loosen and fix")
        self.write("one.py", CLEAN)
        self.commit_all("add one")
        shallow = self.clone(depth=4)
        _, report = self.audit_json(since, shallow)
        self.assertEqual(self.loosened_evidence(report), [loosen])

    def test_a_since_older_than_the_shallow_boundary_is_not_a_silent_pass(self) -> None:
        since = self.base()
        self.write("topdown.toml", LOOSE_CONFIG)
        self.write("bad.py", CLEAN)
        self.commit_all("loosen and fix")
        self.write("one.py", CLEAN)
        self.commit_all("add one")
        shallow = self.clone(depth=1)
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = run_audit(since, shallow, True)
        self.assertNotEqual(code, 0, out.getvalue())
        self.assertIn("topdown audit", err.getvalue())


if __name__ == "__main__":
    unittest.main()
