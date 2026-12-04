"""`topdown init` starts a clean repo on block_on "all" and keeps existing config (Wave 8 E.5).

Cases run in temp repos from `GitRepoCase`, so no enclosing checkout is touched.
"""

from __future__ import annotations

import io
import json
import sys
import tempfile
from contextlib import redirect_stdout
from unittest import mock

from tests.unit._gitrepo import GitRepoCase
from tests.unit._oracle import run_cli
from topdown.core.config import load_config_from_toml
from topdown.shell import cli
from topdown.shell.init_cmd import SETUP_CANCELLED

NESTED_TERNARY = "def f(a):\n    return (1 if a else 2) if a else 3\n"


class InitEnforcementTests(GitRepoCase):
    def test_zero_findings_writes_block_on_all(self) -> None:
        self.write("README.md", "# repo\n")
        self.commit_all()
        result = run_cli("init", cwd=self.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        text = (self.root / "topdown.toml").read_text(encoding="utf-8")
        self.assertIn('block_on = "all"', text)
        self.assertEqual(load_config_from_toml(text, "/r")[0].hook.block_on, "all")

    def test_findings_keep_block_on_new(self) -> None:
        self.write("src/v.py", NESTED_TERNARY)
        self.commit_all()
        result = run_cli("init", cwd=self.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        text = (self.root / "topdown.toml").read_text(encoding="utf-8")
        self.assertNotIn("block_on", text)
        self.assertEqual(load_config_from_toml(text, "/r")[0].hook.block_on, "new")

    def test_init_json_stdout_stays_json(self) -> None:
        self.write("README.md", "# repo\n")
        self.commit_all()
        result = run_cli("init", "--json", cwd=self.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIsInstance(json.loads(result.stdout), dict)
        self.assertNotIn("Topdown trust point", result.stdout)

    def test_existing_config_is_not_overwritten(self) -> None:
        self.write("README.md", "# repo\n")
        self.write("topdown.toml", "# kept by hand\n")
        self.commit_all()
        result = run_cli("init", cwd=self.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            (self.root / "topdown.toml").read_text(encoding="utf-8"), "# kept by hand\n"
        )

    def test_cancelled_init_leaves_config_untouched(self) -> None:
        self.write("README.md", "# repo\n")
        self.write("topdown.toml", "# kept by hand\n")
        self.commit_all()
        out = io.StringIO()
        with (
            tempfile.TemporaryDirectory() as home_tmp,
            mock.patch("topdown.shell.init_cmd.ask_confirm", return_value=None),
            mock.patch("topdown.shell.init_propose.ask_confirm", return_value=None),
            mock.patch("topdown.shell.init_propose.ask_checkbox", return_value=()),
            mock.patch.object(
                sys,
                "argv",
                ["topdown", "init", str(self.root), "--interactive", "--home", home_tmp],
            ),
            redirect_stdout(out),
        ):
            self.assertEqual(cli.main_entry(), 0)
        self.assertIn(SETUP_CANCELLED, out.getvalue())
        self.assertEqual(
            (self.root / "topdown.toml").read_text(encoding="utf-8"), "# kept by hand\n"
        )
        self.assertFalse((self.root / ".topdown" / "trust.toml").exists())
