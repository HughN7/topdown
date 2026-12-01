"""Smoke tests: the audit interface modules import and expose their lane entry points."""

import unittest


class AuditInterfaceImportTests(unittest.TestCase):
    def test_models_exit_code(self) -> None:
        from topdown.core.audit.models import AuditReport, audit_exit_code

        clean = AuditReport("abc", (), 0, (), (), 0)
        self.assertEqual(audit_exit_code(clean), 0)

    def test_moves_imports(self) -> None:
        from topdown.core.audit import moves

        self.assertTrue(callable(moves.waiver_moves))

    def test_render_imports(self) -> None:
        from topdown.core.audit import render

        self.assertTrue(callable(render.render_text))

    def test_audit_git_imports(self) -> None:
        from topdown.shell import audit_git

        self.assertTrue(callable(audit_git.resolve_since))

    def test_audit_cmd_stub_exits_two(self) -> None:
        from pathlib import Path

        from topdown.shell.audit_cmd import run_audit

        self.assertEqual(run_audit("abc", Path("."), False), 2)


if __name__ == "__main__":
    unittest.main()
