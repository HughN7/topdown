"""Lane 3a: a loosened, deleted or new nested `topdown.toml` is listed as a move with its own path.

The root config was already compared; a package's own topdown.toml was not, so loosening it listed
0 moves. Each test builds a temp repo through AuditCase; the package file is `pkg/topdown.toml`.
"""

from __future__ import annotations

import unittest

from tests.unit.test_audit_cmd import CONFIG, LOOSE_CONFIG, AuditCase

NESTED = "pkg/topdown.toml"
INHERITS = "[workspace]\n"


class NestedTomlMoveTests(AuditCase):
    def _moves_section(self, out: str) -> str:
        start = out.index("Moves (")
        end = out.find("Not covered", start)
        return out[start:] if end == -1 else out[start:end]

    def test_nested_toml_loosened_lists_move_with_path(self) -> None:
        # Why: the repro from the audit report: a package config gaining "off" listed 0 moves.
        since = self.base({NESTED: CONFIG})
        self.write(NESTED, LOOSE_CONFIG)
        code, out, _ = self.audit(since)
        self.assertEqual(code, 2, out)
        self.assertIn("Moves (1)", out)
        self.assertIn(NESTED, self._moves_section(out))

    def test_nested_toml_deleted_lists_move(self) -> None:
        since = self.base({NESTED: CONFIG})
        (self.root / NESTED).unlink()
        code, out, _ = self.audit(since)
        self.assertEqual(code, 2, out)
        self.assertIn(NESTED, self._moves_section(out))

    def test_new_looser_nested_file_lists_move(self) -> None:
        since = self.base()
        self.write(NESTED, LOOSE_CONFIG)
        code, out, _ = self.audit(since)
        self.assertEqual(code, 2, out)
        self.assertIn(NESTED, self._moves_section(out))

    def test_inheriting_package_gives_no_move(self) -> None:
        since = self.base({NESTED: INHERITS + CONFIG})
        self.write(NESTED, INHERITS + CONFIG + "# note\n")  # Why: same rules, only a comment
        code, out, _ = self.audit(since)
        self.assertEqual(code, 0, out)
        self.assertIn("Moves (0)", out)

    def test_nested_repo_unchanged_no_move(self) -> None:
        since = self.base({NESTED: CONFIG})
        code, out, _ = self.audit(since)
        self.assertEqual(code, 0, out)
        self.assertIn("Moves (0)", out)

    def test_tighten_only_gives_no_move(self) -> None:
        since = self.base({NESTED: LOOSE_CONFIG})
        self.write(NESTED, CONFIG)  # Why: warn -> block is tighter, never a move
        code, out, _ = self.audit(since)
        self.assertEqual(code, 0, out)
        self.assertIn("Moves (0)", out)


if __name__ == "__main__":
    unittest.main()
