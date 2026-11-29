"""Slop recall: each planted site must fire, each declared miss must stay a miss."""

from __future__ import annotations

import unittest

from .recall import (
    FIXTURES,
    check_payload,
    fired_sites,
    load_expected,
    present_languages,
    required_keys,
    unavailable_reason,
)

# Grows as C.8-C.10 add fixtures; C.10 ends with ("python", "typescript", "rust", "swift")
CORE_FIXTURE_LANGUAGES = ("python", "typescript", "rust", "swift")


class SlopRecallTests(unittest.TestCase):
    def skip_if_unavailable(self, language: str) -> None:
        reason = unavailable_reason(language)
        if reason:
            with self.subTest(language=language):
                self.skipTest(reason)

    def test_every_required_rule_has_planted_sites(self) -> None:
        expected = load_expected()
        for language in present_languages():
            with self.subTest(language=language):
                entries = expected.get(language, {})
                self.assertGreaterEqual(set(entries), set(required_keys(language)))
                for key, entry in entries.items():
                    planted = len(entry["sites"]) + len(entry["missed"])
                    self.assertGreaterEqual(planted, 2, f"{language} {key}: {planted} planted")

    def test_every_site_fires(self) -> None:
        expected = load_expected()
        for language in present_languages():
            if unavailable_reason(language):
                self.skip_if_unavailable(language)
                continue
            fired = fired_sites(language)
            for key, entry in expected.get(language, {}).items():
                for site in entry["sites"]:
                    with self.subTest(language=language, key=key, site=site):
                        self.assertIn(
                            site, fired.get(key, set()), f"{language} {key}: {site} did not fire"
                        )

    def test_every_missed_site_stays_missed(self) -> None:
        expected = load_expected()
        for language in present_languages():
            if unavailable_reason(language):
                self.skip_if_unavailable(language)
                continue
            fired = fired_sites(language)
            for key, entry in expected.get(language, {}).items():
                for site in entry["missed"]:
                    with self.subTest(language=language, key=key, site=site):
                        self.assertNotIn(
                            site,
                            fired.get(key, set()),
                            f"{language} {key}: {site} now fires: move it to sites",
                        )

    def test_missed_needs_a_reason(self) -> None:
        expected = load_expected()
        for language in present_languages():
            for key, entry in expected.get(language, {}).items():
                if entry["missed"]:
                    with self.subTest(language=language, key=key):
                        self.assertTrue(
                            entry["why"].strip(), f"{language} {key}: missed needs a why"
                        )

    def test_core_languages_have_fixtures(self) -> None:
        for language in CORE_FIXTURE_LANGUAGES:
            with self.subTest(language=language):
                self.assertTrue((FIXTURES / language).is_dir(), f"{language}: no fixture directory")

    def test_fixtures_carry_no_waivers(self) -> None:
        for language in present_languages():
            for path in (FIXTURES / language).rglob("*"):
                if not path.is_file() or "__pycache__" in path.parts:
                    continue
                with self.subTest(path=path.as_posix()):
                    text = path.read_text(encoding="utf-8")
                    self.assertNotIn("topdown-ignore", text)

    def test_fixtures_parse_cleanly(self) -> None:
        for language in present_languages():
            if unavailable_reason(language):
                self.skip_if_unavailable(language)
                continue
            with self.subTest(language=language):
                self.assertEqual(check_payload(language)["parse_errors"], [])

    def test_sites_are_unique_per_key(self) -> None:
        expected = load_expected()
        for language in present_languages():
            for key, entry in expected.get(language, {}).items():
                with self.subTest(language=language, key=key):
                    sites, missed = entry["sites"], entry["missed"]
                    self.assertEqual(len(sites), len(set(sites)), f"{key}: duplicate site")
                    self.assertEqual(len(missed), len(set(missed)), f"{key}: duplicate missed")
                    self.assertFalse(set(sites) & set(missed), f"{key}: site listed twice")


if __name__ == "__main__":
    unittest.main()
