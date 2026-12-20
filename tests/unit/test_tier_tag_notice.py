"""The deprecation notice: one line only when a config still sets `require_tier_tags`; text only."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from tests.unit._gitrepo import GitRepoCase
from topdown.shell.audit_cmd import run_audit
from topdown.shell.check_options import CheckOptions
from topdown.shell.check_run import run_check
from topdown.shell.config_cmd import run_config
from topdown.shell.doctor import run_doctor
from topdown.shell.hook import run_session_start_hook
from topdown.shell.tier_tag_notice import REMOVED_NOTICE, tier_tag_removed_notice


class NoticeTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()

    def test_config_without_the_key_is_silent(self) -> None:
        (self.root / "topdown.toml").write_text("[thresholds]\nmax_complexity = 15\n")
        self.assertEqual(tier_tag_removed_notice(self.root), "")

    def test_key_set_anywhere_emits_removed_notice(self) -> None:
        configs = (
            "[thresholds]\nrequire_tier_tags = true\n",
            "[thresholds]\nrequire_tier_tags = false\n",
            "require_tier_tags = true\n",
            '[[overrides]]\npaths = ["src/**"]\n[overrides.thresholds]\nrequire_tier_tags = true\n',
        )
        for text in configs:
            with self.subTest(text=text):
                (self.root / "topdown.toml").write_text(text)
                notice = tier_tag_removed_notice(self.root)
                self.assertEqual(notice, REMOVED_NOTICE)
                self.assertIn("topdown config reset require_tier_tags", notice)
                self.assertNotIn("\n", notice)

    def test_dedup_emits_once_per_config_content_hash(self) -> None:
        config = self.root / "topdown.toml"
        config.write_text("[thresholds]\nrequire_tier_tags = true\n")
        self.assertEqual(tier_tag_removed_notice(self.root), REMOVED_NOTICE)
        self.assertEqual(tier_tag_removed_notice(self.root), "")
        config.write_text("[thresholds]\nrequire_tier_tags = false\n")
        self.assertEqual(tier_tag_removed_notice(self.root), REMOVED_NOTICE)
        self.assertEqual(tier_tag_removed_notice(self.root), "")

    def test_log_false_emits_notice_without_creating_state_dir(self) -> None:
        config = self.root / "topdown.toml"
        config.write_text("[thresholds]\nrequire_tier_tags = true\n\n[hook]\nlog = false\n")
        self.assertEqual(tier_tag_removed_notice(self.root), REMOVED_NOTICE)
        self.assertEqual(tier_tag_removed_notice(self.root), REMOVED_NOTICE)
        self.assertFalse((self.root / ".topdown").exists())

    def test_unwritable_state_dir_still_emits_notice_without_crashing(self) -> None:
        (self.root / "topdown.toml").write_text("[thresholds]\nrequire_tier_tags = true\n")
        with mock.patch(
            "topdown.shell.tier_tag_notice.prepare_log_dir",
            side_effect=OSError("read-only filesystem"),
        ):
            self.assertEqual(tier_tag_removed_notice(self.root), REMOVED_NOTICE)
            self.assertEqual(tier_tag_removed_notice(self.root), REMOVED_NOTICE)

    def test_no_config_is_silent(self) -> None:
        self.assertEqual(tier_tag_removed_notice(self.root), "")

    def test_a_commented_key_does_not_count(self) -> None:
        (self.root / "topdown.toml").write_text("# require_tier_tags = true\n")
        self.assertEqual(tier_tag_removed_notice(self.root), "")

    def test_a_key_inside_a_string_is_not_the_key(self) -> None:
        (self.root / "topdown.toml").write_text(
            '[hook]\nnote = """\nrequire_tier_tags = true\n"""\n'
        )
        self.assertEqual(tier_tag_removed_notice(self.root), "")

    def test_outside_git_repo_does_not_walk_parent_configs(self) -> None:
        (self.root / "topdown.toml").write_text("[thresholds]\nrequire_tier_tags = true\n")
        nested = self.root / "sub" / "pkg"
        nested.mkdir(parents=True)
        (nested / "topdown.toml").write_text("[thresholds]\nmax_complexity = 15\n")
        self.assertEqual(tier_tag_removed_notice(nested), "")
        self.assertEqual(tier_tag_removed_notice(nested, config_path=nested / "topdown.toml"), "")

    def test_workspace_inheritance_controls_notice_inside_git_repo(self) -> None:
        (self.root / ".git").mkdir()
        pkg = self.root / "packages" / "app"
        pkg.mkdir(parents=True)
        (pkg / "topdown.toml").write_text("[thresholds]\nmax_complexity = 15\n")

        (self.root / "topdown.toml").write_text(
            '[workspace]\nname = "mono"\n\n[thresholds]\nrequire_tier_tags = true\n'
        )
        self.assertEqual(tier_tag_removed_notice(pkg), REMOVED_NOTICE)

        (self.root / "topdown.toml").write_text(
            "[workspace]\ninherit = false\n\n[thresholds]\nrequire_tier_tags = true\n"
        )
        self.assertEqual(tier_tag_removed_notice(pkg), "")

        (self.root / "topdown.toml").write_text("[thresholds]\nrequire_tier_tags = true\n")
        self.assertEqual(tier_tag_removed_notice(pkg), "")
        self.assertEqual(tier_tag_removed_notice(self.root, config_path=pkg / "topdown.toml"), "")


class PlacesTests(GitRepoCase):
    def setUp(self) -> None:
        super().setUp()
        self.write("topdown.toml", "[thresholds]\nrequire_tier_tags = true\n")
        self.write("mod.py", "def ok(value: int) -> int:\n    return value\n")
        self.commit_all()
        cwd = mock.patch("pathlib.Path.cwd", return_value=self.root)
        cwd.start()
        self.addCleanup(cwd.stop)

    def _run_stdout(self, call, *args, **kwargs) -> str:
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            call(*args, **kwargs)
        return out.getvalue()

    def _run_both(self, call, *args, **kwargs) -> tuple[str, str]:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            call(*args, **kwargs)
        return out.getvalue(), err.getvalue()

    def test_config_show_text_says_it_once_and_json_never(self) -> None:
        text = self._run_stdout(run_config, "show")
        self.assertEqual(text.count(REMOVED_NOTICE), 1)
        as_json = self._run_stdout(run_config, "show", as_json=True)
        self.assertNotIn(REMOVED_NOTICE, as_json)
        json.loads(as_json)

    def test_doctor_text_says_it_and_json_never(self) -> None:
        with (
            mock.patch("topdown.shell.doctor.check_grammars", return_value=[]),
            mock.patch("pathlib.Path.home", return_value=self.tmp),
        ):
            text = self._run_stdout(run_doctor)
            as_json = self._run_stdout(run_doctor, as_json=True)
        self.assertEqual(text.count(REMOVED_NOTICE), 1)
        self.assertNotIn("require_tier_tags", as_json)

    def test_check_prints_to_stderr_in_text_only(self) -> None:
        out, err = self._run_both(run_check, CheckOptions(paths=(self.root / "mod.py",)))
        self.assertIn(REMOVED_NOTICE, err)
        self.assertNotIn(REMOVED_NOTICE, out)
        json_out, json_err = self._run_both(
            run_check, CheckOptions(paths=(self.root / "mod.py",), as_json=True)
        )
        json.loads(json_out)
        self.assertNotIn(REMOVED_NOTICE, json_err)
        self.assertNotIn(REMOVED_NOTICE, json_out)

    def test_audit_prints_to_stderr_in_text_only(self) -> None:
        out, err = self._run_both(run_audit, "HEAD", self.root, False)
        self.assertIn(REMOVED_NOTICE, err)
        self.assertNotIn(REMOVED_NOTICE, out)
        json_out, json_err = self._run_both(run_audit, "HEAD", self.root, True)
        json.loads(json_out)
        self.assertNotIn(REMOVED_NOTICE, json_err)

    def test_session_start_prints_notice_once_with_digest(self) -> None:
        out = self._run_stdout(run_session_start_hook, json.dumps({"cwd": str(self.root)}))
        self.assertIn("Optional `# [entry]`", out)
        self.assertEqual(out.count(REMOVED_NOTICE), 1)

    def test_outline_xray_receipt_and_refactor_plan_json_never_emit_notice(self) -> None:
        cases = (
            CheckOptions(paths=(self.root / "mod.py",), outline=True, as_json=True),
            CheckOptions(paths=(self.root / "mod.py",), xray=True, as_json=True),
            CheckOptions(paths=(self.root / "mod.py",), receipt=True, as_json=True),
            CheckOptions(paths=(self.root / "mod.py",), refactor_plan=True, as_json=True),
        )
        for opts in cases:
            with self.subTest(opts=opts):
                out, err = self._run_both(run_check, opts)
                json.loads(out)
                self.assertNotIn(REMOVED_NOTICE, out)
                self.assertNotIn(REMOVED_NOTICE, err)

    def test_explicit_clean_config_ignores_root_retired_key(self) -> None:
        clean = self.write("clean.toml", "[thresholds]\nmax_complexity = 15\n")
        out, err = self._run_both(
            run_check, CheckOptions(paths=(self.root / "mod.py",), config_path=clean)
        )
        self.assertNotIn(REMOVED_NOTICE, out)
        self.assertNotIn(REMOVED_NOTICE, err)


class SetupAndInitTests(unittest.TestCase):
    def test_setup_text_report_ends_with_the_notice_and_json_does_not(self) -> None:
        from topdown.shell.setup_cmd import setup_report
        from topdown.shell.setup_support import SetupOptions

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "topdown.toml").write_text("[thresholds]\nrequire_tier_tags = true\n")
            text = setup_report(
                {"files": []}, SetupOptions(target_dir=root, home_dir=root / "home")
            )
            as_json = setup_report(
                {"files": []}, SetupOptions(target_dir=root, home_dir=root / "home", as_json=True)
            )
            with_flag = setup_report(
                {"files": []},
                SetupOptions(target_dir=root, home_dir=root / "home", tier_tags=True),
            )
        self.assertEqual(text.splitlines()[-1], REMOVED_NOTICE)
        self.assertNotIn("require_tier_tags", as_json)
        self.assertNotIn(REMOVED_NOTICE, with_flag)

    def test_init_text_notice_json_suppression_and_single_notice_dedup(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name).resolve()
        (root / "app.py").write_text("def run() -> int:\n    return 1\n", encoding="utf-8")
        (root / "topdown.toml").write_text(
            "[thresholds]\nrequire_tier_tags = true\n", encoding="utf-8"
        )
        cases = ((None, False, 1), (True, False, 1), (True, True, 1), (None, True, 0))
        for tier_flag, as_json, expect_total in cases:
            with self.subTest(tier_flag=tier_flag, as_json=as_json):
                self._check_init_notice(
                    root, tier_flag=tier_flag, as_json=as_json, expect_total=expect_total
                )

    def _check_init_notice(
        self, root: Path, *, tier_flag: bool | None, as_json: bool, expect_total: int
    ) -> None:
        from topdown.shell.init_cmd import InitOptions, run_init

        out, err = io.StringIO(), io.StringIO()
        opts = InitOptions(
            target_dir=root,
            dry_run=True,
            as_json=as_json,
            tier_tags=tier_flag,
            home_dir=root / "home",
        )
        with redirect_stdout(out), redirect_stderr(err):
            code = run_init(opts)
        self.assertEqual(code, 0)
        stdout_text, stderr_text = out.getvalue(), err.getvalue()
        if as_json:
            json.loads(stdout_text)
            self.assertNotIn(REMOVED_NOTICE, stdout_text)
        self.assertEqual((stdout_text + stderr_text).count(REMOVED_NOTICE), expect_total)


if __name__ == "__main__":
    unittest.main()
