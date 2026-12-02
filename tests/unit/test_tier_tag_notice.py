"""The upgrade notice: one line for a config that never sets require_tier_tags; text only."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from tests.unit._gitrepo import GitRepoCase
from topdown.shell.config_cmd import run_config
from topdown.shell.doctor import run_doctor
from topdown.shell.tier_tag_notice import UPGRADE_NOTICE, tier_tag_default_notice

KEEP_HINT = "require_tier_tags = true"


class NoticeTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()

    def test_config_without_the_key_gets_the_notice(self) -> None:
        (self.root / "topdown.toml").write_text("[thresholds]\nmax_complexity = 15\n")
        notice = tier_tag_default_notice(self.root)
        self.assertEqual(notice, UPGRADE_NOTICE)
        self.assertIn(KEEP_HINT, notice)
        self.assertNotIn("\n", notice)

    def test_key_set_either_way_is_silent(self) -> None:
        for value in ("true", "false"):
            with self.subTest(value=value):
                (self.root / "topdown.toml").write_text(
                    f"[thresholds]\nrequire_tier_tags = {value}\n"
                )
                self.assertEqual(tier_tag_default_notice(self.root), "")

    def test_no_config_is_silent(self) -> None:
        self.assertEqual(tier_tag_default_notice(self.root), "")

    def test_a_commented_key_does_not_count(self) -> None:
        (self.root / "topdown.toml").write_text("# require_tier_tags = false\n")
        self.assertEqual(tier_tag_default_notice(self.root), UPGRADE_NOTICE)


class ParsedConfigTests(GitRepoCase):
    OVERRIDE = '[[overrides]]\npaths = ["src/**"]\n[overrides.thresholds]\nrequire_tier_tags = {}\n'

    def test_key_only_in_an_override_is_not_the_project_setting(self) -> None:
        for value in ("true", "false"):
            with self.subTest(value=value):
                self.write("topdown.toml", self.OVERRIDE.format(value))
                self.assertEqual(tier_tag_default_notice(self.root), UPGRADE_NOTICE)

    def test_a_key_inside_a_string_is_not_the_key(self) -> None:
        self.write("topdown.toml", '[hook]\nnote = """\nrequire_tier_tags = true\n"""\n')
        self.assertEqual(tier_tag_default_notice(self.root), UPGRADE_NOTICE)

    def test_head_requiring_tags_means_no_optional_claim_after_a_disk_edit(self) -> None:
        self.write("topdown.toml", "[thresholds]\nrequire_tier_tags = true\n")
        self.commit_all()
        self.write("topdown.toml", "[thresholds]\nmax_complexity = 15\n")
        self.assertEqual(tier_tag_default_notice(self.root), "")


class PlacesTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        (self.root / "topdown.toml").write_text("[thresholds]\nmax_complexity = 15\n")
        cwd = mock.patch("pathlib.Path.cwd", return_value=self.root)
        cwd.start()
        self.addCleanup(cwd.stop)

    def _run(self, call, *args, **kwargs) -> str:
        out = io.StringIO()
        with redirect_stdout(out):
            call(*args, **kwargs)
        return out.getvalue()

    def test_config_show_text_says_it_once_and_json_never(self) -> None:
        text = self._run(run_config, "show")
        self.assertEqual(text.count(UPGRADE_NOTICE), 1)
        as_json = self._run(run_config, "show", as_json=True)
        self.assertNotIn("optional", as_json)
        json.loads(as_json)

    def test_doctor_text_says_it_and_json_never(self) -> None:
        with mock.patch("topdown.shell.doctor.check_grammars", return_value=[]):
            text = self._run(run_doctor)
            as_json = self._run(run_doctor, as_json=True)
        self.assertEqual(text.count(UPGRADE_NOTICE), 1)
        self.assertNotIn("require_tier_tags", as_json)


class SetupTests(unittest.TestCase):
    def test_setup_text_report_ends_with_the_notice_and_json_does_not(self) -> None:
        from topdown.shell.setup_cmd import setup_report
        from topdown.shell.setup_support import SetupOptions

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "topdown.toml").write_text("[thresholds]\nmax_complexity = 15\n")
            text = setup_report(
                {"files": []}, SetupOptions(target_dir=root, home_dir=root / "home")
            )
            as_json = setup_report(
                {"files": []}, SetupOptions(target_dir=root, home_dir=root / "home", as_json=True)
            )
        self.assertEqual(text.splitlines()[-1], UPGRADE_NOTICE)
        self.assertNotIn("optional", as_json)


if __name__ == "__main__":
    unittest.main()
