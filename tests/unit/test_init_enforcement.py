"""`topdown init` records the trust point and starts a clean repo on block_on "all" (Wave 8 E.5).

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
from topdown.shell.trust import TRUST_DIR, TRUST_NAME, root_trust, write_trust

NESTED_TERNARY = "def f(a):\n    return (1 if a else 2) if a else 3\n"


class InitEnforcementTests(GitRepoCase):
    def test_init_writes_trust_point(self) -> None:
        self.write("README.md", "# repo\n")
        head = self.commit_all()
        result = run_cli("init", cwd=self.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        record = root_trust(self.root)
        self.assertIsNotNone(record)
        assert record is not None
        self.assertEqual(record.commit, head)
        toml_text = (self.root / "topdown.toml").read_text(encoding="utf-8")
        self.assertEqual(record.configs, (("topdown.toml", toml_text),))

    def test_init_dry_run_writes_no_trust(self) -> None:
        self.write("README.md", "# repo\n")
        self.commit_all()
        result = run_cli("init", "--dry-run", cwd=self.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.root / TRUST_DIR / TRUST_NAME).exists())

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
        self.assertIn("Topdown trust point recorded", result.stderr)
        self.assertNotIn("Topdown trust point", result.stdout)

    def test_existing_config_not_overwritten_keeps_trust(self) -> None:
        self.write("README.md", "# repo\n")
        self.write("topdown.toml", "# kept by hand\n")
        self.commit_all()
        record, reason = write_trust(self.root)
        self.assertIsNotNone(record, reason)
        trust_path = self.root / TRUST_DIR / TRUST_NAME
        approved = trust_path.read_bytes()
        self.write("src/later.py", "x = 1\n")
        self.commit_all("later")  # HEAD moves on after the approval; init must not re-approve it
        result = run_cli("init", cwd=self.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            (self.root / "topdown.toml").read_text(encoding="utf-8"), "# kept by hand\n"
        )
        self.assertEqual(trust_path.read_bytes(), approved)
        self.assertIn(
            "Trust point unchanged (topdown.toml was kept); a human runs `topdown trust` "
            "to approve the current state.",
            result.stderr,
        )

    def test_forced_overwrite_records_trust(self) -> None:
        self.write("README.md", "# repo\n")
        self.write("topdown.toml", "# old\n")
        head = self.commit_all()
        result = run_cli("init", "--force", cwd=self.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Topdown trust point recorded", result.stderr)
        record = root_trust(self.root)
        assert record is not None
        self.assertEqual(record.commit, head)
        toml_text = (self.root / "topdown.toml").read_text(encoding="utf-8")
        self.assertEqual(record.configs, (("topdown.toml", toml_text),))

    def test_cancelled_init_writes_no_trust(self) -> None:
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
        self.assertIn("Setup cancelled; no further changes made.", out.getvalue())
        self.assertEqual(
            (self.root / "topdown.toml").read_text(encoding="utf-8"), "# kept by hand\n"
        )
        self.assertFalse((self.root / TRUST_DIR / TRUST_NAME).exists())
