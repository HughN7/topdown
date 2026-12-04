"""Second killers for the audit mutants: a hand-built file set, a bare message, and a root walk.

Each test reaches the audit's helpers directly (no CLI, no prompt), so a change to one helper
shows here even when the end-to-end audit tests still pass.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from tests.unit._gitrepo import GitRepoCase
from topdown.core.audit.models import COULD_NOT_READ
from topdown.core.config import TopdownConfig
from topdown.shell import audit_moves_run, audit_scope
from topdown.shell.audit_git import AuditFileSet


class TopdownStateUnitTests(unittest.TestCase):
    def test_a_topdown_state_file_is_skipped_and_never_listed(self) -> None:
        files = AuditFileSet(
            changed=(),
            untracked=(),
            ignored=(".topdown/events.jsonl",),
            nested=(),
            unreadable=(),
        )
        with tempfile.TemporaryDirectory() as tmp:
            scope = audit_scope.classify_files(Path(tmp), files, [TopdownConfig()])
        self.assertEqual(scope.not_covered, ())
        self.assertEqual(scope.texts, {})


class OlderGapReasonTests(unittest.TestCase):
    def test_skipped_older_loosenings_are_worded_as_unread(self) -> None:
        gap = audit_moves_run._older_gap("a" * 40, [("p" * 40, "b" * 40)])
        self.assertTrue(gap.reason.startswith(COULD_NOT_READ), gap.reason)
        self.assertIn("1 older commits that loosened topdown.toml", gap.reason)


class RootConfigIsNotNestedTests(GitRepoCase):
    def test_the_root_topdown_toml_is_not_reported_as_a_nested_one(self) -> None:
        self.write("topdown.toml", "[thresholds]\nmax_function_lines = 40\n")
        since = self.commit_all("base")
        self.write("topdown.toml", "[thresholds]\nmax_function_lines = 200\n")
        nested, gaps = audit_scope.nested_config_paths(self.root, since)
        self.assertEqual(nested, [])
        self.assertEqual(gaps, [])
