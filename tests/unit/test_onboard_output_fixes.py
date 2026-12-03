"""Setup stdout stays clean: no stray blank line after the report; JSON stdout is only the JSON."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from topdown.shell.setup_cmd import SetupOptions, run_setup


class SetupStdoutTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.options = SetupOptions(
            target_dir=self.root,
            home_dir=self.root / "home",
            scope="local",
            agents=("claude",),
            yes=True,
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _stdout(self, **overrides: object) -> str:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            run_setup(replace(self.options, **overrides))
        return buf.getvalue()

    def test_json_stdout_is_exactly_the_manifest_with_one_newline(self) -> None:
        out = self._stdout(as_json=True)
        json.loads(out)
        self.assertTrue(out.endswith("}\n"))
        self.assertFalse(out.endswith("}\n\n"))

    def test_text_output_has_no_stray_blank_line_at_the_end(self) -> None:
        out = self._stdout(dry_run=True)
        self.assertTrue(out.endswith("\n"))
        self.assertFalse(out.endswith("\n\n"))


KEPT_LINE = "Kept existing topdown.toml; its settings were not changed."


class SetupConfigStatusTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.options = SetupOptions(
            target_dir=self.root,
            home_dir=self.root / "home",
            scope="local",
            agents=("claude",),
            yes=True,
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def run_out(self, options: SetupOptions) -> str:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            run_setup(options)
        return buf.getvalue()

    def test_file_created_by_setup_is_not_called_kept(self) -> None:
        out = self.run_out(replace(self.options, tier_tags=True))
        self.assertTrue((self.root / "topdown.toml").is_file())
        self.assertNotIn(KEPT_LINE, out)

    def test_existing_file_left_unchanged_is_called_kept(self) -> None:
        (self.root / "topdown.toml").write_text("", encoding="utf-8")
        out = self.run_out(self.options)
        self.assertIn(KEPT_LINE, out)

    def test_existing_file_changed_by_setup_is_not_called_kept(self) -> None:
        (self.root / "topdown.toml").write_text("", encoding="utf-8")
        before = (self.root / "topdown.toml").read_text(encoding="utf-8")
        out = self.run_out(replace(self.options, tier_tags=True))
        self.assertNotEqual(before, (self.root / "topdown.toml").read_text(encoding="utf-8"))
        self.assertNotIn(KEPT_LINE, out)


if __name__ == "__main__":
    unittest.main()
