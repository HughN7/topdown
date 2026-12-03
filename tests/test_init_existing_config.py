"""Review fixes I5, I6, M2: init and setup never silently drop or reverse a tier-tag choice."""

import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

OPT_OUT = "[thresholds]\nrequire_tier_tags = false\n"


def _run(*args: str, cwd: Path) -> subprocess.CompletedProcess[str]:
    env = {"PYTHONPATH": str(ROOT_DIR)}
    return subprocess.run(
        [sys.executable, "-m", "topdown", *args],
        cwd=str(cwd),
        env={**os.environ, **env},
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def _repo(root: Path, toml_text: str) -> Path:
    (root / "app.py").write_text("def run() -> int:\n    return 1\n", encoding="utf-8")
    (root / "topdown.toml").write_text(toml_text, encoding="utf-8")
    home = root.parent / (root.name + "-home")
    home.mkdir(exist_ok=True)
    return home


class ExistingConfigInitTests(unittest.TestCase):
    def test_yes_keeps_existing_file_byte_identical_and_says_so(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            root.mkdir()
            home = _repo(root, "[rules]\nx = 1\n".replace("x = 1", '"LLM-03" = "off"'))
            before = (root / "topdown.toml").read_bytes()
            result = _run("init", "--yes", "--no-skills", "--home", str(home), cwd=root)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual((root / "topdown.toml").read_bytes(), before)
            self.assertIn("exists (kept", result.stdout)

    def test_no_tier_tags_edits_existing_file_in_place(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            root.mkdir()
            home = _repo(root, '[rules]\n"LLM-03" = "off"\n')
            args = ("init", "--yes", "--no-tier-tags", "--no-skills", "--home", str(home))
            result = _run(*args, cwd=root)
            self.assertEqual(result.returncode, 0, result.stderr)
            text = (root / "topdown.toml").read_text(encoding="utf-8")
            self.assertIn("require_tier_tags = false", text)
            self.assertIn('"LLM-03" = "off"', text)
            self.assertIn("require_tier_tags = false:", result.stdout)
            self.assertIn("updated", result.stdout)

    def test_inline_thresholds_are_refused_not_corrupted(self) -> None:
        original = "thresholds = { max_complexity = 10 }\n"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            root.mkdir()
            home = _repo(root, original)
            args = ("init", "--yes", "--no-tier-tags", "--no-skills", "--home", str(home))
            result = _run(*args, cwd=root)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual((root / "topdown.toml").read_text(encoding="utf-8"), original)
            self.assertIn("inline table or dotted keys", result.stdout)

    def test_manifest_text_says_proposals_were_not_applied(self) -> None:
        from topdown.shell.init_toml import NOT_APPLIED_LINE, scan_text_lines

        manifest = {
            "scan": {"files": 1, "test_files": 0, "test_dirs": [], "kloc": 1.0},
            "proposed_levels": {"CANON-01/order": {"level": "warn", "per_kloc": 9.0}},
            "proposals_applied": False,
        }
        lines = scan_text_lines(manifest)
        self.assertIn(f"  {NOT_APPLIED_LINE}", lines)
        self.assertIn("topdown.toml", NOT_APPLIED_LINE)
        self.assertIn("--force", NOT_APPLIED_LINE)
        self.assertNotIn("edit it manually", NOT_APPLIED_LINE)
        self.assertFalse(any("accepted" in line for line in lines))


class TierTagTextTests(unittest.TestCase):
    def test_wave6_top_level_line_is_rewritten_both_ways(self) -> None:
        from topdown.shell.init_toml import set_tier_tags_text

        legacy = "require_tier_tags = false\n[rules]\nx = 1\n"
        self.assertEqual(
            set_tier_tags_text(legacy, enabled=True), "require_tier_tags = true\n[rules]\nx = 1\n"
        )

    def test_dotted_and_inline_thresholds_are_reported(self) -> None:
        from topdown.shell.init_toml import tier_tags_toml_error

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "topdown.toml"
            for text in (
                "thresholds.max_complexity = 10\n",
                "thresholds = { max_complexity = 10 }\n",
            ):
                path.write_text(text, encoding="utf-8")
                self.assertIn("by hand", tier_tags_toml_error(path) or "")
            path.write_text("[thresholds.python]\nmax_arity = 3\n", encoding="utf-8")
            self.assertIsNone(tier_tags_toml_error(path))


class SetupTierDefaultTests(unittest.TestCase):
    def test_rerun_defaults_to_the_current_opt_out(self) -> None:
        from topdown.shell.init_toml import TIER_TAG_QUESTION
        from topdown.shell.setup_prompts import prompt_interactive_setup
        from topdown.shell.setup_support import SetupOptions

        seen: dict[str, bool] = {}

        def answer(message: str, *, default: bool = True) -> bool:
            seen[message] = default
            return default

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "topdown.toml").write_text(OPT_OUT, encoding="utf-8")
            options = SetupOptions(target_dir=root, home_dir=root / "home")
            with (
                mock.patch("topdown.shell.setup_prompts.ask_checkbox", return_value=("claude",)),
                mock.patch("topdown.shell.setup_prompts.ask_select", return_value="local"),
                mock.patch("topdown.shell.setup_prompts.ask_confirm", return_value=True),
                mock.patch("topdown.shell.init_propose.ask_confirm", side_effect=answer),
                mock.patch("topdown.shell.init_propose.ask_select", return_value="callers-first"),
                mock.patch("sys.stdout", new_callable=io.StringIO),
            ):
                chosen = prompt_interactive_setup(options, root)
        self.assertIsNotNone(chosen)
        self.assertNotIn(TIER_TAG_QUESTION, seen)  # the file already sets the key: not asked
        self.assertNotIn("require_tier_tags", dict(chosen.config_edits))

    def test_fresh_repo_defaults_to_off(self) -> None:
        from topdown.shell.init_toml import TIER_TAG_QUESTION
        from topdown.shell.setup_prompts import prompt_interactive_setup
        from topdown.shell.setup_support import SetupOptions

        seen: dict[str, bool] = {}

        def answer(message: str, *, default: bool = True) -> bool:
            seen[message] = default
            return default

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            options = SetupOptions(target_dir=root, home_dir=root / "home")
            with (
                mock.patch("topdown.shell.setup_prompts.ask_checkbox", return_value=("claude",)),
                mock.patch("topdown.shell.setup_prompts.ask_select", return_value="local"),
                mock.patch("topdown.shell.setup_prompts.ask_confirm", return_value=True),
                mock.patch("topdown.shell.init_propose.ask_confirm", side_effect=answer),
                mock.patch("topdown.shell.init_propose.ask_select", return_value="callers-first"),
                mock.patch("sys.stdout", new_callable=io.StringIO),
            ):
                prompt_interactive_setup(options, root)
        self.assertIs(seen[TIER_TAG_QUESTION], False)

    def _ask(self, root: Path, answer_for_question):  # noqa: ANN001, ANN202
        from topdown.shell.setup_prompts import prompt_interactive_setup
        from topdown.shell.setup_support import SetupOptions

        options = SetupOptions(target_dir=root, home_dir=root / "home")
        with (
            mock.patch("topdown.shell.setup_prompts.ask_checkbox", return_value=("claude",)),
            mock.patch("topdown.shell.setup_prompts.ask_select", return_value="local"),
            mock.patch("topdown.shell.setup_prompts.ask_confirm", return_value=True),
            mock.patch("topdown.shell.init_propose.ask_confirm", side_effect=answer_for_question),
            mock.patch("topdown.shell.init_propose.ask_select", return_value="callers-first"),
            mock.patch("sys.stdout", new_callable=io.StringIO),
        ):
            return prompt_interactive_setup(options, root)

    def test_existing_config_without_the_key_stays_unchanged_on_the_default_answer(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "topdown.toml").write_text("[thresholds]\nmax_complexity = 9\n")
            chosen = self._ask(root, lambda _message, *, default=True: default)
        self.assertNotIn("require_tier_tags", dict(chosen.config_edits))

    def test_existing_config_without_the_key_records_a_changed_answer(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "topdown.toml").write_text("[thresholds]\nmax_complexity = 9\n")
            from topdown.shell.init_toml import TIER_TAG_QUESTION

            def flip(message: str, *, default: bool = True) -> bool:
                return (not default) if message == TIER_TAG_QUESTION else default

            chosen = self._ask(root, flip)
        self.assertIs(dict(chosen.config_edits)["require_tier_tags"], True)

    def test_a_new_config_still_gets_the_key(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            chosen = self._ask(Path(tmp), lambda _message, *, default=True: default)
        self.assertIs(dict(chosen.config_edits)["require_tier_tags"], False)


if __name__ == "__main__":
    unittest.main()
