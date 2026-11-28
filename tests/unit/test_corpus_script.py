"""Pure helpers of scripts/corpus/corpus.py, tested on in-memory data only.

No network, no corpus checkout, no subprocess: the harness is loaded by file path.
"""

import importlib.util
import sys
import unittest
from pathlib import Path

CORPUS_PATH = Path(__file__).resolve().parents[2] / "scripts" / "corpus" / "corpus.py"
TASTE = frozenset({"CANON-01/order", "CANON-01/fn-lines", "CANON-01/type-lines"})


def load_corpus_module():
    spec = importlib.util.spec_from_file_location("corpus_harness", CORPUS_PATH)
    module = importlib.util.module_from_spec(spec)
    # Registered first: @dataclass resolves its module through sys.modules at class creation.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


corpus = load_corpus_module()


class PerKlocTests(unittest.TestCase):
    def test_per_kloc(self):
        rates = corpus.per_kloc({"CANON-03/arity": 6, "LLM-06/unlinked-todo": 3}, 2.0)
        self.assertEqual(rates, {"CANON-03/arity": 3.0, "LLM-06/unlinked-todo": 1.5})
        self.assertEqual(corpus.per_kloc({}, 4.0), {})

    def test_per_kloc_rejects_non_positive_kloc(self):
        with self.assertRaises(ValueError):
            corpus.per_kloc({"CANON-03/arity": 1}, 0.0)


class OverCeilingTests(unittest.TestCase):
    def test_over_ceiling_ignores_taste(self):
        measured = {
            "rust": {"CANON-01/order": 50.0, "CANON-01/fn-lines": 9.0, "CANON-01/type-lines": 4.0}
        }
        ceilings = {
            "rust": {"CANON-01/order": 0.0, "CANON-01/fn-lines": 0.0, "CANON-01/type-lines": 0.0}
        }
        self.assertEqual(corpus.over_ceiling(measured, ceilings, TASTE), [])

    def test_over_ceiling_reports_rule_and_lang(self):
        measured = {
            "swift": {"CANON-03/arity": 2.5, "CANON-03/escape-bag": 1.0, "CANON-05/ternary": 0.4},
            "c": {"CANON-03/arity": 1.0},
            "zig": {"CANON-03/arity": 99.0},
        }
        ceilings = {
            "swift": {"CANON-03/arity": 2.0, "CANON-03/escape-bag": 1.0},
            "c": {"CANON-03/arity": 1.0},
        }
        breaches = corpus.over_ceiling(measured, ceilings, TASTE)
        self.assertEqual(len(breaches), 1)
        self.assertIn("swift", breaches[0])
        self.assertIn("CANON-03/arity", breaches[0])

    def test_empty_ceilings_gate_nothing(self):
        measured = {"c": {"CANON-03/arity": 99.0}}
        self.assertEqual(corpus.over_ceiling(measured, {}, TASTE), [])


if __name__ == "__main__":
    unittest.main()
