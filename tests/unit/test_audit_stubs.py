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

    def test_audit_cmd_imports(self) -> None:
        from topdown.shell import audit_cmd

        self.assertTrue(callable(audit_cmd.run_audit))

    def test_an_unread_entry_is_never_clean(self) -> None:
        from topdown.core.audit.models import AuditReport, NotCovered, audit_exit_code
        from topdown.core.audit.render import RESULT_INCOMPLETE_TEMPLATE, render_text

        report = AuditReport("abc", (), 0, (), (NotCovered("x", "could not read the file"),), 0)
        self.assertEqual(audit_exit_code(report), 2)
        self.assertIn(RESULT_INCOMPLETE_TEMPLATE.format(unread="1 item"), render_text(report))


if __name__ == "__main__":
    unittest.main()
