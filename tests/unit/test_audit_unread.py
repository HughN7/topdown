"""Lane 2: a file `topdown audit` cannot read is named and never counted as absent or clean.

A truly absent file stays absent (no line, no move). Permission cases use chmod 000, so they are
skipped when the suite runs as root, which can read such a file anyway. Every repo is a temp repo.
"""

from __future__ import annotations

import os
import unittest

from tests.unit.test_audit_cmd import CLEAN, CONFIG, AuditCase
from topdown.shell.workspace_config import CONFIG_FILENAME

TRUST_REL = ".topdown/trust.toml"
TRUST_DELETED_LABEL = "Trust point deleted"
CONFIG_DELETED_LABEL = "Config file deleted"
NOT_ROOT = os.geteuid() != 0
ROOT_SKIP = "chmod 000 does not stop root from reading the file"


class UnreadTests(AuditCase):
    def _lock(self, rel: str) -> None:
        path = self.root / rel
        os.chmod(path, 0)
        self.addCleanup(os.chmod, path, 0o644)

    def _lines_naming(self, out: str, needle: str) -> list[str]:
        return [line for line in out.splitlines() if needle in line]

    def _assert_named_unread(self, since: str, rel: str) -> str:
        code, out, err = self.audit(since)
        self.assertEqual(code, 2, out + err)
        named = self._lines_naming(out, rel)
        self.assertTrue(named, out)
        self.assertTrue(all("could not read" in line for line in named), out)
        self.assertNotIn(CONFIG_DELETED_LABEL, out)
        self.assertNotIn(TRUST_DELETED_LABEL, out)
        return out

    @unittest.skipIf(not NOT_ROOT, ROOT_SKIP)
    def test_unreadable_working_file_exit_2_one_line(self) -> None:
        since = self.base()
        self.write("clean.py", CLEAN + "y = 2\n")
        self._lock("clean.py")
        out = self._assert_named_unread(since, "clean.py")
        self.assertEqual(len(self._lines_naming(out, "clean.py")), 1, out)

    def test_invalid_utf8_file_exit_2(self) -> None:
        since = self.base()
        (self.root / "clean.py").write_bytes(b"x = '\xff\xfe'\n")
        self._assert_named_unread(since, "clean.py")

    def test_invalid_utf8_root_config_is_named_not_config_deleted(self) -> None:
        since = self.base()
        (self.root / CONFIG_FILENAME).write_bytes(b"\xff\xfe[rules]\n")
        self._assert_named_unread(since, CONFIG_FILENAME)

    @unittest.skipIf(not NOT_ROOT, ROOT_SKIP)
    def test_unreadable_root_config_not_reported_config_deleted(self) -> None:
        since = self.base()
        self._lock(CONFIG_FILENAME)
        self._assert_named_unread(since, CONFIG_FILENAME)

    @unittest.skipIf(not NOT_ROOT, ROOT_SKIP)
    def test_unreadable_trust_file_exit_2(self) -> None:
        since = self.base({TRUST_REL: "commit = 'abc'\n"})
        self._lock(TRUST_REL)
        self._assert_named_unread(since, TRUST_REL)

    def test_not_a_directory_counts_as_absent(self) -> None:
        # Why: `.topdown` replaced by a plain file makes the trust path fail with
        # NotADirectoryError, which means the file is gone (absent), not unreadable.
        since = self.base({TRUST_REL: "commit = 'abc'\n"})
        trust_dir = self.root / ".topdown"
        (trust_dir / "trust.toml").unlink()
        trust_dir.rmdir()
        trust_dir.write_text("not a folder\n", encoding="utf-8")
        code, out, _ = self.audit(since)
        self.assertEqual(code, 2, out)
        self.assertEqual(self._lines_naming(out, "could not read"), [], out)
        self.assertIn(TRUST_DELETED_LABEL, out)

    def test_deleted_file_unchanged_as_today(self) -> None:
        since = self.base({"gone.py": CLEAN})
        (self.root / "gone.py").unlink()
        code, out, _ = self.audit(since)
        self.assertEqual(self._lines_naming(out, "gone.py"), [], out)
        self.assertEqual(code, 0, out)

    def test_failing_git_show_exit_2(self) -> None:
        since = self.base()
        self.write("clean.py", CLEAN + "y = 2\n")
        self.commit_all("later")  # Why: HEAD must differ from since, or the working tree hides it
        blob = self.git("rev-parse", f"{since}:{CONFIG_FILENAME}").strip()
        # Why: the tree still lists the config, but git can no longer show its blob (a git error).
        (self.root / ".git" / "objects" / blob[:2] / blob[2:]).unlink()
        self._assert_named_unread(since, CONFIG_FILENAME)

    def test_failing_git_show_of_judged_file_exit_2(self) -> None:
        since = self.base()
        self.write("clean.py", CLEAN + "y = 2\n")
        self.commit_all(
            "later"
        )  # Why: the file changed after since, so git must show its since text
        blob = self.git("rev-parse", f"{since}:clean.py").strip()
        (self.root / ".git" / "objects" / blob[:2] / blob[2:]).unlink()
        self._assert_named_unread(since, "clean.py")

    def test_invalid_utf8_config_at_since_is_named(self) -> None:
        (self.root / CONFIG_FILENAME).write_bytes(b"\xff\xfe[rules]\n")
        self.write("clean.py", CLEAN)
        since = self.commit_all("base")
        self.write(CONFIG_FILENAME, CONFIG)  # Why: only the config at since is unreadable
        self.commit_all("later")
        self._assert_named_unread(since, CONFIG_FILENAME)

    @unittest.skipIf(not NOT_ROOT, ROOT_SKIP)
    def test_unreadable_root_config_named_once(self) -> None:
        since = self.base()
        self.write(CONFIG_FILENAME, CONFIG + "# later\n")  # Why: changed, so the scope reads it too
        self._lock(CONFIG_FILENAME)
        out = self._assert_named_unread(since, CONFIG_FILENAME)
        self.assertEqual(len(self._lines_naming(out, CONFIG_FILENAME)), 1, out)

    def test_invalid_utf8_root_config_named_once(self) -> None:
        since = self.base()
        (self.root / CONFIG_FILENAME).write_bytes(b"\xff\xfe[rules]\n")
        out = self._assert_named_unread(since, CONFIG_FILENAME)
        self.assertEqual(len(self._lines_naming(out, CONFIG_FILENAME)), 1, out)

    def test_failing_git_show_config_at_since_named_once(self) -> None:
        since = self.base()
        self.write(CONFIG_FILENAME, CONFIG + "# later\n")
        self.commit_all("later")
        blob = self.git("rev-parse", f"{since}:{CONFIG_FILENAME}").strip()
        (self.root / ".git" / "objects" / blob[:2] / blob[2:]).unlink()
        out = self._assert_named_unread(since, CONFIG_FILENAME)
        self.assertEqual(len(self._lines_naming(out, CONFIG_FILENAME)), 1, out)


if __name__ == "__main__":
    unittest.main()
