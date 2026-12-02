"""Size-band config: defaults, per-language overrides, legacy integer keys and validation."""

from __future__ import annotations

import unittest

from topdown.core.bands import (
    BAND_HINT,
    BAND_NOT_TABLE,
    BAND_TARGET_OVER_MAX,
    LEGACY_IGNORED_NOTICE,
    Band,
    arity_limit,
    band_for,
    parse_bands,
)
from topdown.core.config import load_config_from_toml

MODULE_FUNCTIONS_NOTICE = (
    "max_module_functions is no longer used (the 15-function module limit was removed); "
    "delete it from topdown.toml."
)


class BandConfigTests(unittest.TestCase):
    def test_defaults(self) -> None:
        default, notices, error = parse_bands({})
        self.assertIsNone(error)
        self.assertEqual(notices, ())
        self.assertEqual(band_for(default, "function_lines", "python"), Band(60, 80))
        self.assertEqual(band_for(default, "type_lines", "rust"), Band(400, 700))
        self.assertEqual(band_for(default, "file_lines", "c"), Band(500, 1000))
        self.assertEqual(arity_limit(default, "c"), 5)
        self.assertEqual(arity_limit(default, "python"), 4)

    def test_legacy_max_function_lines(self) -> None:
        bands, notices, error = parse_bands({"max_function_lines": 100})
        self.assertIsNone(error)
        self.assertEqual(notices, ())
        self.assertEqual(band_for(bands, "function_lines", "python"), Band(75, 100))

    def test_legacy_module_code_lines_and_nesting(self) -> None:
        bands, _, error = parse_bands({"max_module_code_lines": 450, "max_nesting_depth": 4})
        self.assertIsNone(error)
        self.assertEqual(band_for(bands, "file_lines", "python"), Band(450, 800))
        self.assertEqual(band_for(bands, "nesting_depth", "python"), Band(4, 5))

    def test_legacy_module_functions_notice(self) -> None:
        bands, notices, error = parse_bands({"max_module_functions": 20})
        self.assertIsNone(error)
        self.assertEqual(notices, (MODULE_FUNCTIONS_NOTICE,))
        self.assertEqual(band_for(bands, "function_lines", "python"), Band(60, 80))

    def test_table_wins_over_legacy(self) -> None:
        bands, notices, error = parse_bands(
            {"max_function_lines": 100, "function_lines": {"target": 50, "max": 70}}
        )
        self.assertIsNone(error)
        self.assertEqual(
            notices,
            (LEGACY_IGNORED_NOTICE.format(legacy="max_function_lines", name="function_lines"),),
        )
        self.assertEqual(band_for(bands, "function_lines", "python"), Band(50, 70))

    def test_bare_int_band_rejected(self) -> None:
        _, _, error = parse_bands({"function_lines": 60})
        self.assertEqual(
            error,
            BAND_NOT_TABLE.format(
                name="function_lines", hint=BAND_HINT.format(name="function_lines")
            ),
        )

    def test_target_gt_max_rejected(self) -> None:
        _, _, error = parse_bands({"function_lines": {"target": 90, "max": 80}})
        self.assertEqual(
            error, BAND_TARGET_OVER_MAX.format(name="function_lines", target=90, limit=80)
        )

    def test_language_override(self) -> None:
        bands, _, error = parse_bands({"python": {"function_lines": {"target": 50, "max": 70}}})
        self.assertIsNone(error)
        self.assertEqual(band_for(bands, "function_lines", "python"), Band(50, 70))
        self.assertEqual(band_for(bands, "function_lines", "rust"), Band(60, 80))

    def test_max_arity_default_and_override(self) -> None:
        bands, _, error = parse_bands({"max_arity": 6, "go": {"max_arity": 3}})
        self.assertIsNone(error)
        self.assertEqual(arity_limit(bands, "python"), 6)
        self.assertEqual(arity_limit(bands, "c"), 6)
        self.assertEqual(arity_limit(bands, "go"), 3)


class LegacyMirrorTests(unittest.TestCase):
    """Task 0.10: the default file band applies; the legacy module keys no longer set a ceiling."""

    def test_default_file_band_applies(self) -> None:
        cfg, error = load_config_from_toml(None, ".")
        self.assertIsNone(error)
        self.assertEqual(cfg.thresholds.bands.base["file_lines"], Band(400, 800))

    def test_explicit_file_lines_band_applies(self) -> None:
        cfg, error = load_config_from_toml(
            "[thresholds]\nfile_lines = { target = 420, max = 900 }\n", "."
        )
        self.assertIsNone(error)
        self.assertEqual(cfg.thresholds.bands.base["file_lines"], Band(420, 900))

    def test_language_file_band_does_not_move_the_base(self) -> None:
        cfg, error = load_config_from_toml(
            "[thresholds.rust]\nfile_lines = { target = 600, max = 900 }\n", "."
        )
        self.assertIsNone(error)
        self.assertEqual(cfg.thresholds.bands.base["file_lines"], Band(400, 800))
        self.assertEqual(band_for(cfg.thresholds.bands, "file_lines", "rust"), Band(600, 900))

    def test_legacy_max_module_functions_is_ignored_with_notice(self) -> None:
        cfg, error = load_config_from_toml("[thresholds]\nmax_module_functions = 20\n", ".")
        self.assertIsNone(error)
        self.assertEqual(cfg.notices, (MODULE_FUNCTIONS_NOTICE,))
        self.assertFalse(hasattr(cfg.thresholds, "max_module_functions"))


if __name__ == "__main__":
    unittest.main()


class ExplicitOverrideTests(unittest.TestCase):
    def test_legacy_key_overrides_builtin_language_bands(self) -> None:
        config, _ = load_config_from_toml("max_module_code_lines = 300\n", "")
        self.assertEqual(band_for(config.thresholds.bands, "file_lines", "go"), Band(300, 800))

    def test_universal_table_overrides_builtin_and_language_table_still_wins(self) -> None:
        text = "[thresholds]\nfile_lines = { target = 300, max = 350 }\n"
        config, _ = load_config_from_toml(text, "")
        self.assertEqual(band_for(config.thresholds.bands, "file_lines", "rust"), Band(300, 350))
        text += "[thresholds.rust]\nfile_lines = { target = 10, max = 20 }\n"
        config, _ = load_config_from_toml(text, "")
        self.assertEqual(band_for(config.thresholds.bands, "file_lines", "rust"), Band(10, 20))

    def test_universal_arity_overrides_c_default(self) -> None:
        config, _ = load_config_from_toml("[thresholds]\nmax_arity = 3\n", "")
        self.assertEqual(arity_limit(config.thresholds.bands, "c"), 3)
