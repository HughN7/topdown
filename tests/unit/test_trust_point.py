"""Trust point record (`topdown/core/trust_point.py`) and `topdown trust` (Wave 8 E.4).

The record is `.topdown/trust.toml`: the approved commit, a hash of the config tree and a copy of
every topdown.toml. Git cases run in temp repos from `GitRepoCase`.
"""

from __future__ import annotations

import subprocess
import unittest

from tests.unit._gitrepo import GitRepoCase
from tests.unit._oracle import run_cli
from topdown.core.trust_point import TrustRecord, config_tree_hash, parse_trust, render_trust
from topdown.shell.trust import (
    TRUST_DIR,
    TRUST_NAME,
    find_trust_file,
    read_trust,
    root_trust,
    write_trust,
)

ROOT_TEXT = "require_tier_tags = false\n"
PKG_TEXT = "[thresholds]\nmax_complexity = 10\n"


class TrustRecordTests(unittest.TestCase):
    def test_hash_ignores_crlf(self) -> None:
        self.assertEqual(
            config_tree_hash([("topdown.toml", "a\r\n")]),
            config_tree_hash([("topdown.toml", "a\n")]),
        )

    def test_hash_ignores_entry_order(self) -> None:
        entries = [("pkg/topdown.toml", "x\n"), ("topdown.toml", "y\n")]
        self.assertEqual(config_tree_hash(entries), config_tree_hash(list(reversed(entries))))

    def test_hash_changes_with_text(self) -> None:
        self.assertNotEqual(
            config_tree_hash([("topdown.toml", "a\n")]),
            config_tree_hash([("topdown.toml", "b\n")]),
        )

    def test_render_parse_round_trip(self) -> None:
        record = TrustRecord(
            "abc",
            "def",
            (("pkg/topdown.toml", 'a = "q\\"x"\n[t]\n'), ("topdown.toml", "é\n")),
        )
        self.assertEqual(parse_trust(render_trust(record)), record)

    def test_round_trip_control_characters(self) -> None:
        record = TrustRecord("abc", "def", (("topdown.toml", "tab\tdel\x7f cr\r\nbell\x07\n"),))
        self.assertEqual(parse_trust(render_trust(record)), record)

    def test_parse_rejects_bad_toml(self) -> None:
        self.assertIsNone(parse_trust("[[["))

    def test_parse_rejects_missing_key(self) -> None:
        self.assertIsNone(parse_trust('commit = "x"\n'))

    def test_parse_rejects_non_string_config(self) -> None:
        text = 'commit = "x"\nconfig_hash = "y"\n[configs]\n"topdown.toml" = 1\n'
        self.assertIsNone(parse_trust(text))


class TrustFileTests(GitRepoCase):
    def _committed_repo(self) -> str:
        self.write("topdown.toml", ROOT_TEXT)
        self.write("pkg/topdown.toml", PKG_TEXT)
        return self.commit_all()

    def test_write_trust_records_head_and_copy(self) -> None:
        head = self._committed_repo()
        record, error = write_trust(self.root)
        self.assertIsNone(error)
        assert record is not None
        self.assertEqual(record.commit, head)
        self.assertEqual(
            record.configs, (("pkg/topdown.toml", PKG_TEXT), ("topdown.toml", ROOT_TEXT))
        )
        self.assertEqual(record.config_hash, config_tree_hash(record.configs))
        self.assertTrue((self.root / ".topdown" / "trust.toml").is_file())

    def test_trust_refreshes_copy(self) -> None:
        self._committed_repo()
        write_trust(self.root)
        self.write("topdown.toml", "require_tier_tags = true\n")
        write_trust(self.root)
        record = read_trust(self.root)
        assert record is not None
        self.assertIn(("topdown.toml", "require_tier_tags = true\n"), record.configs)

    def test_trust_file_not_ignored(self) -> None:
        self._committed_repo()
        ignore = self.root / ".topdown" / ".gitignore"
        ignore.parent.mkdir()
        ignore.write_text("*\n", encoding="utf-8")
        write_trust(self.root)
        check = subprocess.run(
            ["git", "check-ignore", "-q", ".topdown/trust.toml"],
            cwd=str(self.root),
            capture_output=True,
            check=False,
        )
        self.assertEqual(check.returncode, 1)

    def test_unborn_repo(self) -> None:
        self.write("topdown.toml", ROOT_TEXT)
        record, error = write_trust(self.root)
        self.assertIsNone(error)
        assert record is not None
        self.assertEqual(record.commit, "")

    def test_find_from_nested_dir(self) -> None:
        self._committed_repo()
        write_trust(self.root)
        deep = self.root / "src" / "deep"
        deep.mkdir(parents=True)
        self.assertEqual(find_trust_file(deep), self.root / TRUST_DIR / TRUST_NAME)

    def test_root_trust_reads_the_root_file_only(self) -> None:
        self._committed_repo()
        self.assertIsNone(root_trust(self.root))
        write_trust(self.root)
        record = root_trust(self.root / "deep" / "gone.py")
        assert record is not None
        self.assertEqual(record.commit, read_trust(self.root).commit)
        self.assertIsNone(root_trust(self.tmp))

    def test_outside_git_refuses(self) -> None:
        plain = self.tmp / "plain"
        plain.mkdir()
        (plain / "topdown.toml").write_text(ROOT_TEXT, encoding="utf-8")
        record, error = write_trust(plain)
        self.assertIsNone(record)
        self.assertIsNotNone(error)
        self.assertFalse((plain / TRUST_DIR).exists())

    def test_cli(self) -> None:
        self.assertEqual(run_cli("trust", cwd=self.root).returncode, 2)
        self.write("topdown.toml", ROOT_TEXT)
        self.commit_all()
        proc = run_cli("trust", cwd=self.root)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(proc.stdout.startswith("Topdown trust point: commit "), proc.stdout)


if __name__ == "__main__":
    unittest.main()
