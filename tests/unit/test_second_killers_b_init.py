"""Second killers for the init proposal and kept-config summary mutants (wave 12 lane B)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from topdown.core.config import TopdownConfig
from topdown.core.rule_levels import rule_level
from topdown.shell.init_propose import (
    BOUNDARIES_OFF_NOTE,
    config_status_lines,
    summary_block,
)
from topdown.shell.init_scan import scan_repo_layout
from topdown.shell.init_toml import StarterSettings, build_init_manifest, format_init_text


class KeptLevelItemTests(unittest.TestCase):
    def test_only_the_level_that_differs_is_listed_as_not_applied(self) -> None:
        config = TopdownConfig()
        same_key, other_key = "CANON-01/order", "CANON-01/tag-lookalike"
        kept_same = rule_level("CANON-01", "order", config.rules.overrides)
        kept_other = rule_level("CANON-01", "tag-lookalike", config.rules.overrides)
        differing = "block" if kept_other != "block" else "warn"
        manifest = {
            "proposed_levels": {
                same_key: {"level": kept_same},
                other_key: {"level": differing},
            }
        }
        lines = config_status_lines(config, "exists (kept)", manifest)
        self.assertIn(f"  Not applied: rule levels {other_key}", lines)
        self.assertFalse(any(same_key in line for line in lines), lines)


class BoundariesOffNoteTests(unittest.TestCase):
    def test_the_off_note_shows_only_when_no_boundary_folder_is_set(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bare = summary_block(root, "not written by setup", StarterSettings(), ())
            bounded = summary_block(
                root, "not written by setup", StarterSettings(pure_dirs=("core",)), ()
            )
        self.assertIn(f"  {BOUNDARIES_OFF_NOTE}", bare)
        self.assertNotIn(f"  {BOUNDARIES_OFF_NOTE}", bounded)


class KeptOrderTextTests(unittest.TestCase):
    def test_kept_config_text_says_the_order_was_not_changed(self) -> None:
        # A non-default order in the settings must not leak into the kept-config text.
        with tempfile.TemporaryDirectory() as tmp:
            scan = scan_repo_layout(Path(tmp))
            manifest = build_init_manifest(
                scan, "exists (kept)", StarterSettings(order="callees-first")
            )
        text = format_init_text(manifest)
        self.assertIn("topdown.toml exists, order not changed", text)
        self.assertNotIn("kept callees-first", text)


if __name__ == "__main__":
    unittest.main()
