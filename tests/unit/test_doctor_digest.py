"""`topdown doctor`: a lone missing digest hook reads as ok (F11 part 2); editable note (F15)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from topdown.shell.doctor_setup import digest_row, harness_setup_rows
from topdown.shell.harness_hooks import (
    TOPDOWN_DIGEST_COMMAND,
    TOPDOWN_HOOK_COMMAND,
    TOPDOWN_PRE_TOOL_COMMAND,
    TOPDOWN_STOP_COMMAND,
)

HOOKS_ROW_PREFIX = "setup hooks"
EDITABLE_NOTE = "this repo's `core/digest.md` is what every session sees"


def _entry(command: str) -> dict[str, object]:
    return {"hooks": [{"type": "command", "command": command}]}


def _hooks_json(*, digest: int = 1, stop: bool = True, pre_tool: int = 2) -> str:
    hooks: dict[str, list[dict[str, object]]] = {
        "PostToolUse": [_entry(TOPDOWN_HOOK_COMMAND)],
        "PreToolUse": [_entry(TOPDOWN_PRE_TOOL_COMMAND) for _ in range(pre_tool)],
        "SessionStart": [_entry(TOPDOWN_DIGEST_COMMAND) for _ in range(digest)],
    }
    if stop:
        hooks["Stop"] = [_entry(TOPDOWN_STOP_COMMAND)]
    return json.dumps({"hooks": hooks})


class DoctorDigestRowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.claude = Path(self.tmp.name) / "home" / ".claude"
        self.claude.mkdir(parents=True)
        self.settings = self.claude / "settings.json"

    def _hooks_row(self, settings_json: str) -> tuple[str, str, str]:
        self.settings.write_text(settings_json, encoding="utf-8")
        rows = [
            row for row in harness_setup_rows([self.claude]) if row[0].startswith(HOOKS_ROW_PREFIX)
        ]
        self.assertEqual(len(rows), 1)
        return rows[0]

    def test_two_digest_entries_still_warn(self) -> None:
        row = self._hooks_row(_hooks_json(digest=2))
        self.assertEqual(row[1], "warn")
        self.assertIn("digest entry present 2 times (expected 1)", row[2])

    def test_any_other_missing_hook_still_warns(self) -> None:
        row = self._hooks_row(_hooks_json(digest=0, stop=False))
        self.assertEqual(row[1], "warn")
        self.assertIn("Stop entry missing", row[2])
        self.assertIn("digest entry missing", row[2])

    def test_editable_install_says_core_digest_is_what_sessions_see(self) -> None:
        with mock.patch(
            "topdown.shell.doctor_setup.resolve_assets_root",
            return_value=Path(self.tmp.name) / "topdown",
        ):
            row = digest_row()
        self.assertIn(EDITABLE_NOTE, row[2])

    def test_bundled_install_has_no_editable_note(self) -> None:
        with mock.patch(
            "topdown.shell.doctor_setup.resolve_assets_root",
            return_value=Path(self.tmp.name) / "topdown" / "_assets",
        ):
            row = digest_row()
        self.assertNotIn(EDITABLE_NOTE, row[2])


if __name__ == "__main__":
    unittest.main()
