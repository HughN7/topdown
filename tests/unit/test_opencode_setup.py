"""`topdown setup --agent opencode`: plugin file, detection, guard, audit and doctor coverage."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from topdown.core.audit.moves import SETTINGS_TAILS
from topdown.shell.doctor_setup import opencode_rows
from topdown.shell.harness_configs import SUPPORTED_AGENTS, resolve_harness_targets
from topdown.shell.opencode_plugin import PLUGIN_RELPATH, build_opencode_plugin
from topdown.shell.pre_tool_guard import SETTINGS_REASON, _reason_for
from topdown.shell.setup_cmd import SetupOptions, execute_setup
from topdown.shell.setup_support import detect_harnesses


class OpencodeSetupTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.repo = Path(folder.name) / "repo"
        self.home = Path(folder.name) / "home"
        self.repo.mkdir()
        self.home.mkdir()

    def run_setup(self, **overrides: object) -> dict[str, object]:
        options = SetupOptions(
            target_dir=self.repo,
            home_dir=self.home,
            **{"scope": "local", "agents": ("opencode",), "yes": True, **overrides},
        )
        manifest, error = execute_setup(options)
        self.assertIsNone(error)
        assert manifest is not None
        return manifest

    def test_local_setup_writes_the_plugin_and_skills(self) -> None:
        self.run_setup()
        plugin = self.repo / ".opencode" / PLUGIN_RELPATH
        self.assertEqual(plugin.read_text(encoding="utf-8"), build_opencode_plugin(digest=True))
        self.assertTrue((self.repo / ".opencode/skills/topdown/SKILL.md").is_file())

    def test_global_setup_writes_under_the_opencode_config_folder(self) -> None:
        self.run_setup(scope="global")
        self.assertTrue((self.home / ".config/opencode" / PLUGIN_RELPATH).is_file())
        self.assertFalse((self.repo / ".opencode").exists())

    def test_a_second_setup_changes_nothing(self) -> None:
        self.run_setup()
        statuses = {row["status"] for row in self.run_setup()["actions"]}
        self.assertEqual(statuses, {"unchanged"})

    def test_no_hooks_skips_the_plugin(self) -> None:
        self.run_setup(install_hooks=False)
        self.assertFalse((self.repo / ".opencode" / PLUGIN_RELPATH).exists())

    def test_no_digest_turns_the_digest_off_in_the_plugin(self) -> None:
        self.run_setup(install_digest=False)
        text = (self.repo / ".opencode" / PLUGIN_RELPATH).read_text(encoding="utf-8")
        self.assertIn("const DIGEST = false", text)
        self.assertIn("const DIGEST = true", build_opencode_plugin(digest=True))

    def test_uninstall_removes_only_topdowns_files(self) -> None:
        self.run_setup()
        other = self.repo / ".opencode/plugins/mine.js"
        other.write_text("export default {}\n", encoding="utf-8")
        self.run_setup(uninstall=True)
        self.assertFalse((self.repo / ".opencode" / PLUGIN_RELPATH).exists())
        self.assertFalse((self.repo / ".opencode/skills/topdown").exists())
        self.assertTrue(other.is_file())

    def test_dry_run_writes_nothing(self) -> None:
        self.run_setup(dry_run=True)
        self.assertFalse((self.repo / ".opencode").exists())

    def test_detected_from_the_repo_or_the_home_folder(self) -> None:
        self.assertNotIn("opencode", detect_harnesses(self.repo, self.home))
        (self.repo / "opencode.jsonc").write_text("{}", encoding="utf-8")
        self.assertIn("opencode", detect_harnesses(self.repo, self.home))
        (self.repo / "opencode.jsonc").unlink()
        (self.home / ".config/opencode").mkdir(parents=True)
        self.assertIn("opencode", detect_harnesses(self.repo, self.home))

    def test_opencode_is_a_supported_agent_without_a_json_hook_file(self) -> None:
        self.assertIn("opencode", SUPPORTED_AGENTS)
        target = resolve_harness_targets(
            "opencode", "local", repo_root=self.repo, home_dir=self.home
        )
        self.assertIsNone(target.hooks_path)

    def test_a_human_is_asked_before_the_plugin_or_its_config_is_edited(self) -> None:
        for path in (
            "/work/.opencode/plugins/topdown.js",
            "/home/me/.config/opencode/plugins/topdown.js",
            "/work/opencode.json",
            "/work/opencode.jsonc",
        ):
            with self.subTest(path=path):
                self.assertEqual(_reason_for({"tool_input": {"file_path": path}}), SETTINGS_REASON)
        self.assertIsNone(_reason_for({"tool_input": {"file_path": "/work/plugins/topdown.js"}}))

    def test_the_audit_lists_plugin_edits(self) -> None:
        self.assertIn("/.opencode/plugins/topdown.js", SETTINGS_TAILS)

    def test_doctor_is_silent_without_the_plugin_and_warns_when_it_differs(self) -> None:
        self.assertEqual(opencode_rows([self.repo / ".opencode"]), [])
        self.run_setup()
        self.assertEqual(opencode_rows([self.repo / ".opencode"])[0][1], "ok")
        self.run_setup(install_digest=False)
        self.assertEqual(opencode_rows([self.repo / ".opencode"])[0][1], "ok")
        (self.repo / ".opencode" / PLUGIN_RELPATH).write_text("export default {}", encoding="utf-8")
        self.assertEqual(opencode_rows([self.repo / ".opencode"])[0][1], "warn")

    def test_the_manifest_is_plain_json(self) -> None:
        self.assertEqual(json.loads(json.dumps(self.run_setup()))["agents"], ["opencode"])


if __name__ == "__main__":
    unittest.main()
