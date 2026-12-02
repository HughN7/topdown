"""C adapter: prototypes-at-top newspaper order, arity 5, no single-letter names (Task 0.22)."""

from __future__ import annotations

import unittest

from topdown.core.ir.parser_loader import get_language_parser
from topdown.core.models import Violation
from topdown.core.rules.canon01_order import ORDER_MESSAGES
from topdown.core.rules.canon01_prototypes import MISSING_PROTOTYPE_MESSAGE

from ._oracle import check_source, parse

PROTOTYPE_FIRST = (
    "static int helper(int);\n"
    "int main(void) {\n    return helper(1);\n}\n"
    "static int helper(int value) {\n    return value;\n}\n"
)
NO_PROTOTYPE = (
    "int main(void) {\n    return helper(1);\n}\n"
    "static int helper(int value) {\n    return value;\n}\n"
)
BOTTOM_UP = (
    "static int helper(int value) {\n    return value;\n}\n"
    "int main(void) {\n    return helper(1);\n}\n"
)
FIVE_PARAMS = "int total(int one, int two, int three, int four, int five) {\n    return one;\n}\n"
SIX_PARAMS = (
    "int total(int one, int two, int three, int four, int five, int six) {\n    return one;\n}\n"
)
OPS_TABLE = (
    "struct ops {\n    int (*run)(int);\n};\n"
    "static int helper(int value) {\n    return value;\n}\n"
    "static struct ops table = { helper };\n"
    "int main(void) {\n    return table.run(1);\n}\n"
)
MACRO_REFERENCE = (
    "static int helper(int value) {\n    return value;\n}\n"
    "#define RUN(target) target(1)\n"
    "int main(void) {\n    return 0;\n}\n"
)
SINGLE_LETTER = "int total(int n) {\n    int p = n;\n    return p;\n}\n"


# [L0] Findings Of One Rule Category For A C Source
def findings(source: str, category: str, path: str = "a.c") -> list[Violation]:
    return [entry for entry in check_source(source, path) if entry.category == category]


class CGrammarTests(unittest.TestCase):
    def setUp(self) -> None:
        _, error = get_language_parser("c")
        if error is not None and "download" in error.lower():
            self.skipTest(error)

    def test_c_parses(self) -> None:
        parsed = parse("int main(void){return 0;}", "a.c")
        self.assertEqual([entry.name for entry in parsed.blocks[0].top_functions], ["main"])

    def test_header_extension_is_c(self) -> None:
        parsed = parse("static inline int twice(int value) { return value * 2; }\n", "a.h")
        self.assertEqual([entry.name for entry in parsed.blocks[0].top_functions], ["twice"])

    def test_pointer_returning_function_is_named(self) -> None:
        parsed = parse("char *dup_text(const char *text) { return 0; }\n", "a.c")
        self.assertEqual([entry.name for entry in parsed.blocks[0].top_functions], ["dup_text"])

    def test_prototype_allows_caller_first(self) -> None:
        self.assertEqual(findings(PROTOTYPE_FIRST, "order"), [])

    def test_missing_prototype_flagged(self) -> None:
        found = findings(NO_PROTOTYPE, "order")
        self.assertEqual(len(found), 1)
        self.assertEqual(
            found[0].message,
            MISSING_PROTOTYPE_MESSAGE.format(name="main", callee="helper"),
        )

    def test_prototype_below_caller_does_not_help(self) -> None:
        source = NO_PROTOTYPE + "static int helper(int);\n"
        self.assertEqual(len(findings(source, "order")), 1)

    def test_bottom_up_flagged(self) -> None:
        found = findings(BOTTOM_UP, "order")
        self.assertEqual(len(found), 1)
        expected = ORDER_MESSAGES["callers-first"].format(name="main", callee="helper", line=1)
        self.assertIn(expected, found[0].message)

    def test_initializer_and_macro_references_create_no_edges(self) -> None:
        self.assertEqual(findings(OPS_TABLE, "order"), [])
        self.assertEqual(findings(MACRO_REFERENCE, "order"), [])

    def test_c_arity_5_ok(self) -> None:
        self.assertEqual(findings(FIVE_PARAMS, "arity"), [])
        self.assertEqual(len(findings(SIX_PARAMS, "arity")), 1)

    def test_void_parameter_list_counts_zero(self) -> None:
        source = "int answer(void) {\n    return 1;\n}\n"
        self.assertEqual(findings(source, "arity"), [])

    def test_no_single_letter_names(self) -> None:
        self.assertGreaterEqual(len(findings(SINGLE_LETTER, "single-char")), 1)

    def test_declarator_shapes_flag_only_single_letter_variables(self) -> None:
        source = (
            "int total(int (*callback)(int), char *text) {\n"
            "    int first, *second = 0;\n"
            "    int a, *b = 0;\n"
            "    return first;\n"
            "}\n"
        )
        names = sorted(entry.message for entry in findings(source, "single-char"))
        self.assertEqual(len(names), 2)
        self.assertTrue(any("'a'" in text for text in names))
        self.assertTrue(any("'b'" in text for text in names))


if __name__ == "__main__":
    unittest.main()
