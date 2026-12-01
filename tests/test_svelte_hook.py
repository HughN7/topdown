"""Edit-hook behaviour for a Svelte component whose markup (not its script) has a syntax error."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from tests.test_hook_cmd import run_cli_hook_subprocess
from tests.test_svelte import AMP_SOURCE


class TestSvelteMarkupErrorHook(unittest.TestCase):
    def test_hook_blocks_script_finding_and_reports_partial_markup_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            (root / "topdown.toml").write_text("[boundaries]\npure_dirs = []\n", encoding="utf-8")
            component = root / "amp.svelte"
            component.write_text(AMP_SOURCE, encoding="utf-8")
            payload = json.dumps(
                {"hookEventName": "PostToolUse", "tool_input": {"file_path": str(component)}}
            )
            proc = run_cli_hook_subprocess(payload, cwd=root)
        self.assertEqual(proc.returncode, 2, proc.stderr)
        self.assertIn("[CANON-03/arity]", proc.stderr)
        self.assertIn("amp.svelte", proc.stderr)
        self.assertIn("rules ran on a partial tree", proc.stderr)


if __name__ == "__main__":
    unittest.main()
