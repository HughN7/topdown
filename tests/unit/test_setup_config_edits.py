"""Setup's topdown.toml edits: awkward file shapes, atomic writes, and the unchanged status."""

from __future__ import annotations

import errno
import os
import stat
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from topdown.shell.setup_cmd import config_written
from topdown.shell.setup_config import apply_config_edits, config_edits_error, edit_refusal

try:
    import resource
except ImportError:  # Windows has no resource module
    resource = None

REPO_ROOT = Path(__file__).resolve().parents[2]
ORIGINAL = "# keep me\n[thresholds]\nmax_complexity = 15  # c\n"
PURE_CORE = (("pure_dirs", ["core"]),)
ORDER = (("order", "callees-first"),)
TIER_TAGS = (("allow_loop_index_names", True),)
REFUSED = None  # Expected result: refused with the file's bytes untouched

# (shape, file text, edits, expected parsed file or REFUSED). An expected dict is the parsed
# original plus exactly the requested change, so any other key or table is a failure.
AWKWARD_SHAPES = (
    (
        "plain table gains its key",
        "[thresholds]\nmax_complexity = 15\n",
        PURE_CORE,
        {"thresholds": {"max_complexity": 15}, "boundaries": {"pure_dirs": ["core"]}},
    ),
    (
        "header-looking line inside a multi-line string",
        '[boundaries]\nnote = """\n[thresholds]\n"""\n',
        PURE_CORE,
        REFUSED,
    ),
    (
        "key name inside a multi-line string",
        '[boundaries]\nnote = """\npure_dirs = ["x"]\n"""\n',
        PURE_CORE,
        REFUSED,
    ),
    ("spaced table header", "[ thresholds ]\nmax_complexity = 3\n", TIER_TAGS, REFUSED),
    (
        "quoted dotted key",
        '"thresholds".max_complexity = 3\n',
        TIER_TAGS,
        REFUSED,
    ),
    (
        "array of tables",
        '[[boundaries]]\npure_dirs = ["x"]\n',
        PURE_CORE,
        REFUSED,
    ),
    (
        "literal U+2028 inside a basic string",
        'name = "a b"\n',
        ORDER,
        REFUSED,
    ),
    (
        "literal U+2028 inside a comment",
        "# note\u2028[boundaries]\n",
        PURE_CORE,
        REFUSED,
    ),
    (
        "inline table",
        "boundaries = { shell_dirs = [] }\n",
        PURE_CORE,
        REFUSED,
    ),
    (
        "CRLF line endings",
        "[thresholds]\r\nmax_complexity = 15\r\n",
        PURE_CORE,
        REFUSED,
    ),
    (
        "inline table holding the edited key",
        'boundaries = { pure_dirs = ["a"] }\n',
        PURE_CORE,
        REFUSED,
    ),
    (
        "dotted key holding the edited key",
        'boundaries.pure_dirs = ["a"]\n',
        PURE_CORE,
        REFUSED,
    ),
    (
        "dotted thresholds key beside an order edit",
        "thresholds.max_complexity = 15\n",
        ORDER,
        REFUSED,
    ),
    (
        "existing multi-line value replaced, comments kept",
        '[boundaries]\n# keep\npure_dirs = [\n  "a",\n]  # note\nshell_dirs = []\n',
        PURE_CORE,
        {"boundaries": {"pure_dirs": ["core"], "shell_dirs": []}},
    ),
    (
        "quoted key replaced",
        '[boundaries]\n"pure_dirs" = ["a"]\n',
        PURE_CORE,
        {"boundaries": {"pure_dirs": ["core"]}},
    ),
    (
        "empty file gets order",
        "",
        ORDER,
        {"order": "callees-first"},
    ),
    (
        "no final newline",
        "[thresholds]\nmax_complexity = 15",
        TIER_TAGS,
        {"thresholds": {"max_complexity": 15, "allow_loop_index_names": True}},
    ),
    (
        "duplicate table already invalid",
        "[thresholds]\n[thresholds]\n",
        PURE_CORE,
        REFUSED,
    ),
)


class _TempConfig(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self._tmp.name)
        self.path = self.folder / "topdown.toml"
        self.path.write_text(ORIGINAL, encoding="utf-8")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def names_in_folder(self) -> list[str]:
        return sorted(os.listdir(self.folder))


class AwkwardShapeTests(unittest.TestCase):
    def test_each_shape_changes_only_its_key_or_is_refused_untouched(self) -> None:
        for shape, text, edits, expected in AWKWARD_SHAPES:
            with self.subTest(shape=shape), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "topdown.toml"
                path.write_bytes(text.encode("utf-8"))
                refused_before = config_edits_error(path, edits) is not None
                status = apply_config_edits(path, edits, dry_run=False)
                if expected is REFUSED:
                    self.assertTrue(status.startswith("not changed: "), status)
                    self.assertEqual(path.read_bytes(), text.encode("utf-8"))
                    self.assertTrue(refused_before)
                    continue
                self.assertIn(status, ("updated", "created"))
                self.assertEqual(tomllib.loads(path.read_text(encoding="utf-8")), expected)
                self.assertFalse(refused_before)


class AtomicWriteTests(_TempConfig):
    def test_failed_write_keeps_the_old_file_and_leaves_no_temp_file(self) -> None:
        failure = OSError(errno.ENOSPC, "No space left on device")
        with mock.patch("topdown.shell.setup_config.os.replace", side_effect=failure):
            status = apply_config_edits(self.path, PURE_CORE, dry_run=False)
        self.assertEqual(status, "not changed: No space left on device")
        self.assertEqual(self.path.read_text(encoding="utf-8"), ORIGINAL)
        self.assertEqual(self.names_in_folder(), ["topdown.toml"])

    @unittest.skipUnless(resource is not None and hasattr(resource, "RLIMIT_FSIZE"), "POSIX only")
    def test_file_size_limit_mid_write_reports_not_changed_without_a_traceback(self) -> None:
        script = (
            "import resource, signal, sys\n"
            "from pathlib import Path\n"
            "from topdown.shell.setup_config import apply_config_edits\n"
            "limit = int(sys.argv[2])\n"
            "signal.signal(signal.SIGXFSZ, signal.SIG_IGN)\n"
            "resource.setrlimit(resource.RLIMIT_FSIZE, (limit, limit))\n"
            "edits = (('pure_dirs', ['core' + str(number) for number in range(80)]),)\n"
            "print(apply_config_edits(Path(sys.argv[1]), edits, dry_run=False))\n"
        )
        limit = len(ORIGINAL) + 50
        env = {**os.environ, "PYTHONPATH": str(REPO_ROOT)}
        done = subprocess.run(
            [sys.executable, "-c", script, str(self.path), str(limit)],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(done.stdout.startswith("not changed: "), done.stdout)
        self.assertNotIn("Traceback", done.stderr)
        self.assertEqual(self.path.read_text(encoding="utf-8"), ORIGINAL)
        self.assertEqual(self.names_in_folder(), ["topdown.toml"])

    def test_a_symlink_stays_a_link_and_its_target_is_updated(self) -> None:
        target = self.folder / "real.toml"
        target.write_text(ORIGINAL, encoding="utf-8")
        self.path.unlink()
        self.path.symlink_to(target)
        status = apply_config_edits(self.path, PURE_CORE, dry_run=False)
        self.assertEqual(status, "updated")
        self.assertTrue(self.path.is_symlink())
        self.assertIn('pure_dirs = ["core"]', target.read_text(encoding="utf-8"))

    def test_an_existing_files_mode_is_kept(self) -> None:
        self.path.chmod(0o640)
        apply_config_edits(self.path, PURE_CORE, dry_run=False)
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o640)

    def test_a_new_file_gets_the_mode_a_plain_new_file_gets(self) -> None:
        self.path.unlink()
        plain = self.folder / "plain.txt"
        plain.write_text("x", encoding="utf-8")
        status = apply_config_edits(self.path, PURE_CORE, dry_run=False)
        self.assertEqual(status, "created")
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), stat.S_IMODE(plain.stat().st_mode))

    def test_a_read_only_file_is_refused_even_though_the_folder_is_writable(self) -> None:
        self.path.chmod(stat.S_IRUSR)
        status = apply_config_edits(self.path, PURE_CORE, dry_run=False)
        self.assertEqual(status, "not changed: it is read-only")
        self.assertEqual(self.path.read_text(encoding="utf-8"), ORIGINAL)
        self.assertEqual(self.names_in_folder(), ["topdown.toml"])


class UnchangedStatusTests(_TempConfig):
    def test_an_edit_that_changes_nothing_reports_unchanged_and_does_not_rewrite(self) -> None:
        self.path.write_text('order = "callers-first"\n', encoding="utf-8")
        before = os.stat(self.path)
        status = apply_config_edits(self.path, (("order", "callers-first"),), dry_run=False)
        after = os.stat(self.path)
        self.assertEqual(status, "unchanged")
        self.assertEqual(after.st_ino, before.st_ino)
        self.assertEqual(after.st_mtime_ns, before.st_mtime_ns)

    def test_no_edits_leave_the_file_unchanged(self) -> None:
        before = os.stat(self.path)
        status = apply_config_edits(self.path, (), dry_run=False)
        self.assertEqual(status, "unchanged")
        self.assertEqual(os.stat(self.path).st_ino, before.st_ino)


class RefusalReasonTests(unittest.TestCase):
    def _reason(self, raw: bytes) -> str | None:
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "topdown.toml"
            path.write_bytes(raw)
            return edit_refusal(path)

    def test_crlf_file_is_refused_with_the_crlf_reason(self) -> None:
        self.assertEqual(
            self._reason(b"[thresholds]\r\nmax_complexity = 15\r\n"),
            "it uses Windows (CRLF) line endings",
        )

    def test_dotted_or_inline_table_is_refused_with_the_table_reason(self) -> None:
        expected = "it writes boundaries or thresholds as an inline table or dotted keys"
        self.assertEqual(self._reason(b'boundaries = { pure_dirs = ["a"] }\n'), expected)
        self.assertEqual(self._reason(b"thresholds.max_complexity = 15\n"), expected)


class ConfigWrittenTests(unittest.TestCase):
    def test_only_created_or_updated_config_rows_count_as_written(self) -> None:
        def manifest(status: str) -> dict[str, object]:
            return {"actions": [{"kind": "config", "status": status}]}

        self.assertTrue(config_written(manifest("created")))
        self.assertTrue(config_written(manifest("updated")))
        self.assertFalse(config_written(manifest("unchanged")))


if __name__ == "__main__":
    unittest.main()
