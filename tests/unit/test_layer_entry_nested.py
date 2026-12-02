"""Nested layer folders (`app` and `app/core`) and the exact-folder test in `entry_covers`."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from topdown.core.rules.layer_entry import entry_covers
from topdown.shell.cli import main_entry

NESTED = 'require_tier_tags = false\n[boundaries]\nlayers = ["app", "app/core", "lib"]\n'
CORE_IMPORTS_APP = "from app.y import thing\n"
APP_SIBLING = "thing = 1\n"


def _layer_findings(files: dict[str, str]) -> list[dict[str, object]]:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        for rel, text in files.items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(text, "utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            main_entry(["--json", str(root)])
    found = json.loads(out.getvalue())["violations"]
    return [
        item for item in found if item["rule"] == "CANON-02" and item["category"] == "layer-import"
    ]


class EntryCoversExactFolderTests(unittest.TestCase):
    def test_a_folder_covers_itself(self) -> None:
        self.assertTrue(entry_covers("app", "app"))

    def test_a_sibling_sharing_a_prefix_is_not_covered(self) -> None:
        self.assertFalse(entry_covers("app", "apple"))
        self.assertTrue(entry_covers("app", "app/main.py"))


class NestedLayerTests(unittest.TestCase):
    # Known gap, expected to fail: today's code judges app/core/x.py by the outermost matching
    # layer (`ranks[0]` in canon02_layers), so app/core may import app unseen. When the rule takes
    # the innermost layer, this passes: remove the decorator then (an unexpected success fails).
    @unittest.expectedFailure
    def test_nested_layer_file_is_judged_by_its_innermost_layer(self) -> None:
        files = {
            "topdown.toml": NESTED,
            "app/__init__.py": "",
            "app/core/__init__.py": "",
            "app/core/x.py": CORE_IMPORTS_APP,
            "app/y.py": APP_SIBLING,
            "lib/__init__.py": "",
        }
        self.assertEqual([item["path"] for item in _layer_findings(files)], ["app/core/x.py"])


if __name__ == "__main__":
    unittest.main()
