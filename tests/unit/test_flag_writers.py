"""The --loop-names and --no-tier-tags writers: CRLF kept, atomic, unsafe edits refused, dry run."""

from __future__ import annotations

import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from topdown.shell.cli import main_entry
from topdown.shell.init_toml import (
    apply_loop_names_file,
    apply_tier_tags_file,
    threshold_toml_error,
)

# Two CRLF lines and one LF line: the file mixes endings, so it cannot be edited safely
MIXED_ENDINGS = b"[thresholds]\r\nmax_complexity = 15\nrequire_tier_tags = true\r\n"


class _Folder(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.folder = Path(self._tmp.name)
        self.path = self.folder / "topdown.toml"

    def write(self, data: bytes) -> None:
        self.path.write_bytes(data)


class CrlfTests(_Folder):
    def test_loop_names_flag_keeps_crlf(self) -> None:
        self.write(b'[boundaries]\r\nshell_dirs = ["s"]\r\n')
        status = apply_loop_names_file(self.path, enabled=True, dry_run=False)
        self.assertEqual(status, "updated")
        self.assertEqual(
            self.path.read_bytes(),
            b'[boundaries]\r\nshell_dirs = ["s"]\r\n\r\n[thresholds]\r\n'
            b"allow_loop_index_names = true\r\n",
        )

    def test_no_tier_tags_flag_keeps_crlf(self) -> None:
        self.write(b"[thresholds]\r\nmax_complexity = 15\r\nrequire_tier_tags = true\r\n")
        status = apply_tier_tags_file(self.path, enabled=False, dry_run=False)
        self.assertEqual(status, "updated")
        self.assertEqual(
            self.path.read_bytes(),
            b"[thresholds]\r\nmax_complexity = 15\r\nrequire_tier_tags = false\r\n",
        )

    def test_unchanged_file_is_not_rewritten(self) -> None:
        original = b"[thresholds]\r\nrequire_tier_tags = false\r\n"
        self.write(original)
        with mock.patch("topdown.shell.config_write.os.replace") as replace:
            status = apply_tier_tags_file(self.path, enabled=False, dry_run=False)
        self.assertEqual(status, "unchanged")
        replace.assert_not_called()
        self.assertEqual(self.path.read_bytes(), original)


class AtomicTests(_Folder):
    def test_flag_writer_is_atomic(self) -> None:
        original = b"[thresholds]\nmax_complexity = 15\n"
        self.write(original)
        with mock.patch("topdown.shell.config_write.os.replace", side_effect=OSError("disk full")):
            status = apply_tier_tags_file(self.path, enabled=False, dry_run=False)
        self.assertTrue(status.startswith("not changed"), status)
        self.assertIn("disk full", status)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(sorted(os.listdir(self.folder)), ["topdown.toml"])


class RefusalTests(_Folder):
    def test_flag_writer_refuses_unsafe_edit_exit_2(self) -> None:
        self.write(MIXED_ENDINGS)
        status = apply_tier_tags_file(self.path, enabled=False, dry_run=False)
        self.assertTrue(status.startswith("not changed"), status)
        self.assertIn("require_tier_tags", status)
        self.assertIn("by hand", status)
        self.assertEqual(self.path.read_bytes(), MIXED_ENDINGS)
        self.assertIn("by hand", threshold_toml_error(self.path, "require_tier_tags") or "")

        repo, home = self.folder / "repo", self.folder / "home"
        repo.mkdir()
        (repo / "topdown.toml").write_bytes(MIXED_ENDINGS)
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            code = main_entry(
                [
                    "setup",
                    str(repo),
                    "--yes",
                    "--agent",
                    "claude",
                    "--no-tier-tags",
                    "--home",
                    str(home),
                ]
            )
        self.assertEqual(code, 2)
        self.assertIn("require_tier_tags", err.getvalue())
        self.assertEqual((repo / "topdown.toml").read_bytes(), MIXED_ENDINGS)

    def test_array_of_tables_thresholds_refused_identical(self) -> None:
        original = b"[[thresholds]]\nmax_complexity = 15\n"
        self.write(original)
        status = apply_loop_names_file(self.path, enabled=True, dry_run=False)
        self.assertTrue(status.startswith("not changed"), status)
        self.assertEqual(self.path.read_bytes(), original)

    def test_other_line_break_refused_identical(self) -> None:
        original = "[thresholds]\nmax_complexity = 15 # a note\n".encode()
        self.write(original)
        status = apply_loop_names_file(self.path, enabled=True, dry_run=False)
        self.assertTrue(status.startswith("not changed"), status)
        self.assertEqual(self.path.read_bytes(), original)

    def test_unicode_line_separator_refused_with_its_reason(self) -> None:
        for separator in ("\u2028", "\u2029", "\x0c"):
            with self.subTest(separator=repr(separator)):
                original = f"[thresholds]\nmax_complexity = 15 # a{separator}note\n".encode()
                self.write(original)
                status = apply_loop_names_file(self.path, enabled=True, dry_run=False)
                self.assertTrue(status.startswith("not changed"), status)
                self.assertIn("it has a line break other than LF or CRLF", status)
                self.assertEqual(self.path.read_bytes(), original)

    def test_flags_on_a_file_holding_nan_are_written(self) -> None:
        self.write(b"[extra]\nscore = nan\n\n[thresholds]\nmax_complexity = 15\n")
        status = apply_tier_tags_file(self.path, enabled=False, dry_run=False)
        self.assertEqual(status, "updated", status)
        self.assertIn(b"require_tier_tags = false", self.path.read_bytes())
        self.write(b"[extra]\nscore = nan\n\n[thresholds]\nmax_complexity = 15\n")
        status = apply_loop_names_file(self.path, enabled=True, dry_run=False)
        self.assertEqual(status, "updated", status)
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            code = main_entry(
                [
                    "setup",
                    str(self.folder),
                    "--yes",
                    "--agent",
                    "claude",
                    "--no-tier-tags",
                    "--home",
                    str(self.folder / "home"),
                ]
            )
        self.assertEqual(code, 0)

    def test_invalid_toml_refused_identical(self) -> None:
        original = b"[thresholds\nmax_complexity = 15\n"
        self.write(original)
        status = apply_tier_tags_file(self.path, enabled=False, dry_run=False)
        self.assertTrue(status.startswith("not changed"), status)
        self.assertEqual(self.path.read_bytes(), original)

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root ignores file modes")
    def test_read_only_file_refused_identical(self) -> None:
        original = b"[thresholds]\nmax_complexity = 15\n"
        self.write(original)
        os.chmod(self.path, 0o444)
        self.addCleanup(os.chmod, self.path, 0o644)
        status = apply_tier_tags_file(self.path, enabled=False, dry_run=False)
        self.assertTrue(status.startswith("not changed"), status)
        self.assertIn("read-only", status)
        self.assertEqual(self.path.read_bytes(), original)


MULTILINE_HEADER = b'title = """\n[thresholds]\n"""\n[thresholds]\nmax_complexity = 15\n'


def _setup_exit(repo: Path, *flags: str) -> tuple[int, str]:
    err = io.StringIO()
    argv = ["setup", str(repo), "--yes", "--agent", "claude", *flags]
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
        code = main_entry([*argv, "--home", str(repo.parent / "home")])
    return code, err.getvalue()


class GuardRefusalTests(_Folder):
    def test_guard_refusal_precheck_exit_2(self) -> None:
        # Why: the pre-check passes this file, but the guard refuses the edit at write time
        self.write(MULTILINE_HEADER)
        status = apply_loop_names_file(self.path, enabled=True, dry_run=False)
        self.assertTrue(status.startswith("not changed"), status)
        repo = self.folder / "repo"
        repo.mkdir()
        (repo / "topdown.toml").write_bytes(MULTILINE_HEADER)
        code, err = _setup_exit(repo, "--loop-names")
        self.assertEqual(code, 2, err)
        self.assertIn("allow_loop_index_names", err)
        self.assertEqual((repo / "topdown.toml").read_bytes(), MULTILINE_HEADER)

    def test_flag_asking_current_value_exit_0(self) -> None:
        original = b"[thresholds]\r\nallow_loop_index_names = true\r\n"
        repo = self.folder / "repo"
        repo.mkdir()
        (repo / "topdown.toml").write_bytes(original)
        code, err = _setup_exit(repo, "--loop-names")
        self.assertEqual(code, 0, err)
        self.assertEqual((repo / "topdown.toml").read_bytes(), original)

    def test_bad_utf8_is_one_line_exit_2(self) -> None:
        original = b"[thresholds]\nmax_complexity = 15 # \xff\n"
        self.write(original)
        status = apply_loop_names_file(self.path, enabled=True, dry_run=False)
        self.assertTrue(status.startswith("not changed"), status)
        self.assertNotIn("\n", status)
        repo = self.folder / "repo"
        repo.mkdir()
        (repo / "topdown.toml").write_bytes(original)
        code, err = _setup_exit(repo, "--loop-names")
        self.assertEqual(code, 2)
        self.assertEqual(len(err.strip().splitlines()), 1, err)
        self.assertNotIn("Traceback", err)
        self.assertEqual((repo / "topdown.toml").read_bytes(), original)

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root ignores file modes")
    def test_unreadable_file_is_one_line_exit_2(self) -> None:
        original = b"[thresholds]\nmax_complexity = 15\n"
        repo = self.folder / "repo"
        repo.mkdir()
        (repo / "topdown.toml").write_bytes(original)
        os.chmod(repo / "topdown.toml", 0o000)
        self.addCleanup(os.chmod, repo / "topdown.toml", 0o644)
        code, err = _setup_exit(repo, "--loop-names")
        self.assertEqual(code, 2)
        self.assertEqual(len(err.strip().splitlines()), 1, err)
        self.assertNotIn("Traceback", err)
        self.write(original)
        os.chmod(self.path, 0o000)
        self.addCleanup(os.chmod, self.path, 0o644)
        status = apply_loop_names_file(self.path, enabled=True, dry_run=False)
        self.assertTrue(status.startswith("not changed"), status)
        self.assertNotIn("\n", status)

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root ignores file modes")
    def test_setup_read_only_file_exit_2_unless_value_already_set(self) -> None:
        repo = self.folder / "repo"
        repo.mkdir()
        toml = repo / "topdown.toml"
        original = b"[thresholds]\nallow_loop_index_names = true\nrequire_tier_tags = true\n"
        toml.write_bytes(original)
        os.chmod(toml, 0o444)
        self.addCleanup(os.chmod, toml, 0o644)
        for flag, expected in (
            ("--no-loop-names", 2),
            ("--no-tier-tags", 2),
            ("--loop-names", 0),
        ):
            with self.subTest(flag=flag):
                code, err = _setup_exit(repo, flag)
                self.assertEqual(code, expected, err)
                self.assertEqual("read-only" in err, expected == 2, err)
                self.assertEqual(toml.read_bytes(), original)


class InitRefusalTests(_Folder):
    def _init(self, *flags: str) -> tuple[int, str]:
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            code = main_entry(["init", str(self.repo), *flags])
        return code, err.getvalue()

    def setUp(self) -> None:
        super().setUp()
        self.repo = self.folder / "repo"
        self.repo.mkdir()
        self.toml = self.repo / "topdown.toml"

    def test_init_refused_flag_exit_2_writes_nothing(self) -> None:
        self.toml.write_bytes(MULTILINE_HEADER)
        for extra in ((), ("--json",), ("--write-agents",)):
            with self.subTest(extra=extra):
                code, err = self._init("--loop-names", *extra)
                self.assertEqual(code, 2, err)
                self.assertIn("allow_loop_index_names", err)
                self.assertEqual([item.name for item in self.repo.iterdir()], ["topdown.toml"])
                self.assertEqual(self.toml.read_bytes(), MULTILINE_HEADER)

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root ignores file modes")
    def test_init_read_only_file_exit_2_unless_value_already_set(self) -> None:
        original = b"[thresholds]\nallow_loop_index_names = true\n"
        self.toml.write_bytes(original)
        os.chmod(self.toml, 0o444)
        self.addCleanup(os.chmod, self.toml, 0o644)
        for flags, expected in ((("--no-loop-names",), 2), (("--loop-names",), 0), ((), 0)):
            with self.subTest(flags=flags):
                code, err = self._init(*flags)
                self.assertEqual(code, expected, err)
                self.assertEqual(self.toml.read_bytes(), original)

    def test_force_replaces_a_file_whose_flag_edit_is_refused(self) -> None:
        self.toml.write_bytes(MULTILINE_HEADER)
        code, err = self._init("--loop-names", "--force")
        self.assertEqual(code, 0, err)
        self.assertIn(b"allow_loop_index_names = true", self.toml.read_bytes())


class DryRunTests(_Folder):
    def test_flag_dry_run_writes_nothing(self) -> None:
        original = b"[thresholds]\r\nmax_complexity = 15\r\n"
        self.write(original)
        status = apply_loop_names_file(self.path, enabled=True, dry_run=True)
        self.assertEqual(status, "would_update")
        self.assertEqual(self.path.read_bytes(), original)

        status = apply_loop_names_file(self.folder / "new.toml", enabled=True, dry_run=True)
        self.assertEqual(status, "would_create")
        self.assertFalse((self.folder / "new.toml").exists())


if __name__ == "__main__":
    unittest.main()
