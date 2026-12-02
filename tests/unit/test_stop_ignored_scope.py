"""Stop ignored-files notice: exact vs partial counts, safe names, approved-config exclusions."""

from __future__ import annotations

from unittest import mock

from tests.unit._gitrepo import GitRepoCase
from topdown.core.report.stop_identity import ignored_hash
from topdown.shell import stop_check
from topdown.shell.git_ignored import ignored_listing
from topdown.shell.setup_health import setup_health
from topdown.shell.trust import write_trust

CLEAN = "def f(value: int) -> int:\n    return value\n"
T = "[thresholds]\nrequire_tier_tags = false\n"
MARK = "git-ignored source files were not checked"


class ListingCompletenessTests(GitRepoCase):
    def _repo(self, count: int) -> None:
        self.write(".gitignore", "scratch*.py\n")
        self.write("topdown.toml", T)
        self.write("a.py", CLEAN)
        self.commit_all()
        for number in range(count):
            self.write(f"scratch{number:02d}.py", CLEAN)

    def test_exactly_the_limit_is_complete(self) -> None:
        self._repo(3)
        listing = ignored_listing(self.root, 3)
        self.assertEqual((len(listing.paths), listing.complete), (3, True))

    def test_past_the_limit_is_incomplete(self) -> None:
        self._repo(4)
        listing = ignored_listing(self.root, 3)
        self.assertEqual((len(listing.paths), listing.complete), (3, False))

    def test_a_spent_deadline_while_walking_is_incomplete(self) -> None:
        self.write(".gitignore", "outdir/\n")
        self.write("a.py", CLEAN)
        self.commit_all()
        self.write("outdir/x.py", CLEAN)
        with mock.patch("topdown.shell.git_ignored.monotonic", side_effect=[0.0, 99.0, 99.0, 99.0]):
            listing = ignored_listing(self.root, 10)
        self.assertFalse(listing.complete)

    def test_complete_and_partial_sets_hash_differently(self) -> None:
        self.assertNotEqual(ignored_hash(("a.py",)), ignored_hash(("a.py",), complete=False))


class NoticeTextTests(GitRepoCase):
    def _notice(self, config_text: str = T) -> stop_check._Ignored:
        self.write(".gitignore", "scratch*\nout/\ngen/\n.topdown/\n")
        self.write("topdown.toml", config_text)
        self.write("a.py", CLEAN)
        self.commit_all()
        write_trust(self.root)
        return self._current()

    def _current(self) -> stop_check._Ignored:
        memory = stop_check._Memory("s1", None)
        return stop_check._ignored_notice(self.root, memory, setup_health(self.root).base)

    def test_complete_listing_says_an_exact_count(self) -> None:
        self._notice()
        self.write("scratch1.py", CLEAN)
        line = self._current().line
        self.assertTrue(line.startswith("1 " + MARK), line)

    def test_incomplete_listing_says_at_least(self) -> None:
        self._notice()
        for number in range(3):
            self.write(f"scratch{number}.py", CLEAN)
        with mock.patch.object(stop_check, "IGNORED_LIMIT", 2):
            line = self._current().line
        self.assertTrue(line.startswith("at least 2 " + MARK), line)

    def test_control_characters_in_names_are_escaped(self) -> None:
        self._notice()
        self.write("scratch\nINJECTED\x1b[31m.py", CLEAN)
        line = self._current().line
        self.assertEqual(len(line.splitlines()), 1)
        self.assertNotIn("\x1b", line)
        self.assertIn("\\n", line)

    def test_approved_exclusion_hides_a_file(self) -> None:
        self._notice(T + 'exclude_dirs = ["gen"]\n')
        self.write("gen/x.py", CLEAN)
        self.assertEqual(self._current().line, "")

    def test_disk_only_exclusion_never_hides_a_file(self) -> None:
        self._notice()
        self.write("topdown.toml", T + 'exclude_dirs = ["gen"]\n')  # not approved
        self.write("gen/x.py", CLEAN)
        self.assertIn("gen/x.py", self._current().line)

    def test_each_path_uses_its_own_approved_config(self) -> None:
        self.write(".gitignore", "gen/\n.topdown/\n")
        self.write("topdown.toml", T)
        self.write("pkg/topdown.toml", T + 'exclude_dirs = ["gen"]\n')
        self.write("pkg/a.py", CLEAN)
        self.commit_all()
        write_trust(self.root)
        self.write("pkg/gen/x.py", CLEAN)
        self.write("gen/y.py", CLEAN)
        line = self._current().line
        self.assertIn("gen/y.py", line)
        self.assertNotIn("pkg/gen/x.py", line)
        self.assertTrue(line.startswith("1 "), line)
