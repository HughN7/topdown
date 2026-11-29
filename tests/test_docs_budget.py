import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
MAX_BASE_WORDS = 450
MAX_COMBINED_WORDS = 1200


class TestDocsBudget(unittest.TestCase):
    def test_core_base_stays_within_word_budget(self) -> None:
        base_words = len((ROOT_DIR / "core" / "base.md").read_text(encoding="utf-8").split())
        self.assertLessEqual(
            base_words,
            MAX_BASE_WORDS,
            msg=f"core/base.md is {base_words} words (max {MAX_BASE_WORDS})",
        )

    def test_base_plus_any_language_and_zone_stays_within_budget(self) -> None:
        base_words = len((ROOT_DIR / "core" / "base.md").read_text(encoding="utf-8").split())
        lang_files = sorted((ROOT_DIR / "languages").glob("*.md"))
        zone_files = sorted((ROOT_DIR / "zones").glob("*.md"))
        self.assertTrue(lang_files, "Expected at least one language pack")
        self.assertTrue(zone_files, "Expected at least one zone profile")
        for lang_file in lang_files:
            lang_words = len(lang_file.read_text(encoding="utf-8").split())
            for zone_file in zone_files:
                zone_words = len(zone_file.read_text(encoding="utf-8").split())
                total = base_words + lang_words + zone_words
                self.assertLessEqual(
                    total,
                    MAX_COMBINED_WORDS,
                    msg=(
                        f"base + {lang_file.name} + {zone_file.name} = {total} words "
                        f"(max {MAX_COMBINED_WORDS})"
                    ),
                )


class TestDocsDescribeUnifiedEngine(unittest.TestCase):
    """Wave 6 doc sync gates (expected red until Stage 2 syncs core/, languages/, zones/)."""

    def test_rule_docs_do_not_reference_retired_enforcement_scripts(self) -> None:
        offenders: list[str] = []
        for doc in [
            ROOT_DIR / "core" / "base.md",
            *sorted((ROOT_DIR / "languages").glob("*.md")),
            *sorted((ROOT_DIR / "zones").glob("*.md")),
        ]:
            offenders.extend(
                f"{doc.name}:{number}"
                for number, line in enumerate(doc.read_text(encoding="utf-8").splitlines(), 1)
                if "enforcement/" in line
            )
        self.assertEqual(
            offenders,
            [],
            msg="Docs still reference retired enforcement/ scripts; use `python3 -m topdown`",
        )

    def test_base_states_function_cap_and_drops_module_ceiling(self) -> None:
        base_text = (ROOT_DIR / "core" / "base.md").read_text(encoding="utf-8")
        self.assertIn("80 is the cap", base_text)
        self.assertNotIn("15 functions", base_text)
        self.assertIn("topdown rules --table", base_text)

    def test_base_documents_default_on_opt_out_config(self) -> None:
        base_text = (ROOT_DIR / "core" / "base.md").read_text(encoding="utf-8")
        self.assertTrue(
            "topdown config" in base_text, msg="core/base.md must mention `topdown config` opt-out"
        )


if __name__ == "__main__":
    unittest.main()
