"""`topdown init` records the trust point and starts a clean repo on block_on "all" (Wave 8 E.5).

Cases run in temp repos from `GitRepoCase`, so no enclosing checkout is touched.
"""

from __future__ import annotations

import json

from tests.unit._gitrepo import GitRepoCase
from tests.unit._oracle import run_cli
from topdown.core.config import load_config_from_toml
from topdown.shell.trust import TRUST_DIR, TRUST_NAME, read_trust

NESTED_TERNARY = "def f(a):\n    return (1 if a else 2) if a else 3\n"


class InitEnforcementTests(GitRepoCase):
    def test_init_writes_trust_point(self) -> None:
        self.write("README.md", "# repo\n")
        head = self.commit_all()
        result = run_cli("init", cwd=self.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        record = read_trust(self.root)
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
