"""The CANON-03/type-laundering row names only the languages its detector covers (TS and TSX)."""

from __future__ import annotations

import unittest

from tests.unit._oracle import check_source
from topdown.core.rule_table import ROWS_BY_KEY

LAUNDER_KEY = "CANON-03/type-laundering"
DETECTOR_LANGUAGES = ("typescript", "tsx")


class TypeLaunderingRowTests(unittest.TestCase):
    def test_row_lists_only_the_detector_languages(self) -> None:
        self.assertEqual(ROWS_BY_KEY[LAUNDER_KEY].languages, DETECTOR_LANGUAGES)

    def test_row_summary_says_typescript_only(self) -> None:
        self.assertIn("TypeScript and TSX only", ROWS_BY_KEY[LAUNDER_KEY].summary)

    def test_detector_fires_on_a_typescript_chained_cast(self) -> None:
        source = "export const n = value as unknown as number;\n"
        found = check_source(source, "casts.ts")
        self.assertTrue(any(entry.category == "type-laundering" for entry in found))


if __name__ == "__main__":
    unittest.main()
