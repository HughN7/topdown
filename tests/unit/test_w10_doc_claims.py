"""Wave 10 doc truth: layer-import runs only in whole-tree check, and receipt `false` is unknown."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from topdown.core.rule_table import ROWS_BY_KEY

ROOT_DIR = Path(__file__).resolve().parents[2]
README = ROOT_DIR / "README.md"
LIMITS = ROOT_DIR / "guides" / "limits.md"
DOCS = (README, LIMITS, ROOT_DIR / "guides" / "configuration.md")
SCHEMA = ROOT_DIR / "topdown" / "assets" / "receipt.schema.json"


def _descriptions(node: object, name: str) -> list[str]:
    if isinstance(node, dict):
        child = node.get(name)
        found = [child["description"]] if isinstance(child, dict) and "description" in child else []
        return found + [text for value in node.values() for text in _descriptions(value, name)]
    if isinstance(node, list):
        return [text for item in node for text in _descriptions(item, name)]
    return []


class TestLayerImportWhereItRuns(unittest.TestCase):
    def test_rule_row_does_not_claim_stop_runs_it(self) -> None:
        summary = ROWS_BY_KEY["CANON-02/layer-import"].summary
        self.assertNotIn("check and stop", summary)
        self.assertIn("`topdown check .`", summary)

    def test_docs_do_not_claim_stop_sweep_runs_it(self) -> None:
        for path in DOCS:
            self.assertNotIn("Stop sweep paths that call it", path.read_text(encoding="utf-8"))
        self.assertIn("runs only in `topdown check .`", LIMITS.read_text(encoding="utf-8"))


class TestReceiptFalseIsUnknown(unittest.TestCase):
    def test_schema_says_false_is_unknown_not_proof(self) -> None:
        schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
        descriptions = _descriptions(schema, "needs_unmocked_run")
        self.assertEqual(len(descriptions), 1)
        text = descriptions[0].lower()
        self.assertIn("no i/o signal detected", text)
        self.assertIn("not proof of purity", text)
        self.assertIn("treat `false` as unknown", text)
        self.assertIn("aliased", text)

    def test_limits_guide_says_false_is_unknown_not_proof(self) -> None:
        text = LIMITS.read_text(encoding="utf-8").lower()
        self.assertIn("not proof of purity", text)
        self.assertIn("treat `false` as unknown", text)


if __name__ == "__main__":
    unittest.main()
