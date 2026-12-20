"""Pins the single rule table: keys, labels, default levels, models derivation (Task 0.1)."""

from __future__ import annotations

import unittest

from tests.unit._oracle import check_source
from topdown.core import models, rule_table
from topdown.core.config import KNOWN_RULE_KEYS
from topdown.core.rule_levels import parse_rule_levels
from topdown.core.rule_table import ROWS_BY_KEY, RULE_CATEGORIES, RULE_IDS, RULE_TABLE, RuleRow
from topdown.core.rules import registry

# Rows with a checker: the registry, config and RULE_IDS are derived from these only.
CHECKED_TABLE = tuple(row for row in RULE_TABLE if row.checker)
# Taught rows (Task 2.4): principles with no checker of their own; LLM-01 is partial through
# its checked categories. None of them is a config key or a registry key.
TAUGHT_LABELS = {
    "CANON-04": "taught",
    "CANON-06": "taught",
    "LLM-04": "taught",
    "LLM-01": "partial",
}

WAVE6_CATEGORIES = frozenset(
    {
        "CANON-02/io-import",
        "CANON-02/shell-import",
        "CANON-02/unmapped-dir",
        "CANON-03/arity",
        "CANON-03/state-candidate",
        "CANON-03/tuple-width",
        "CANON-03/generic-depth",
        "CANON-03/type-laundering",
        "CANON-03/escape-bag",
        "CANON-05/nesting-depth",
        "CANON-05/nesting-max",
        "CANON-05/nested-fn",
        "CANON-05/nested-ternary",
        "CANON-05/recursion",
        "CANON-08/missing-reason",
        "CANON-08/stale-waiver",
        "LLM-02/empty-catch",
        "LLM-02/panic-unwrap",
        "LLM-02/default-fallback",
        "LLM-02/discarded-error",
        "LLM-03/vague-name",
        "LLM-03/single-char",
        "LLM-05/gaming-name",
        "LLM-05/line-packing",
        "LLM-06/unlinked-todo",
        "LLM-06/dead-private",
        "LLM-07/test-branching",
        "LLM-08/duplicate-leaf",
    }
)
SPLIT_CATEGORIES = frozenset(
    {
        "CANON-01/order",
        "CANON-01/tier-tag",
        "CANON-01/call-depth",
        "CANON-01/l0-caller",
        "CANON-01/tag-lookalike",
        "CANON-01/fn-lines",
        "CANON-01/fn-target",
        "CANON-01/file-target",
        "CANON-01/file-lines",
        "CANON-05/complexity",
    }
)
WAVE7_CATEGORIES = frozenset(
    {
        "CANON-01/type-lines",
        "CANON-01/type-target",
        "CANON-05/complex-comprehension",
        "CANON-07/edit-narration",
        "LLM-06/dead-param",
        "CANON-02/io-call",
        "LLM-08/duplicate-function",
        "LLM-02/quiet-fallback",
        "LLM-01/trampoline",
        "LLM-01/single-use-tiny",
    }
)
WAVE8_CATEGORIES = frozenset({"CANON-05/guard-clause"})
WAVE10_CATEGORIES = frozenset({"CANON-02/layer-import"})
LLM09_CATEGORIES = frozenset(
    {
        "LLM-09/vague-name",
        "LLM-09/restating-comment",
        "LLM-09/dead-branch",
    }
)
WAVE6_IDS = frozenset(
    {
        "CANON-01",
        "LLM-01",
        "CANON-02",
        "CANON-03",
        "CANON-05",
        "CANON-07",
        "CANON-08",
        "LLM-02",
        "LLM-03",
        "LLM-05",
        "LLM-06",
        "LLM-07",
        "LLM-08",
        "LLM-09",
    }
)

BLOCK_KEYS = frozenset(
    {
        "CANON-01/order",
        "CANON-01/tier-tag",
        "CANON-01/call-depth",
        "CANON-01/fn-lines",
        "CANON-01/type-lines",
        "CANON-02/io-import",
        "CANON-02/shell-import",
        "CANON-02/unmapped-dir",
        "CANON-03/arity",
        "CANON-03/tuple-width",
        "CANON-03/type-laundering",
        "CANON-03/escape-bag",
        "CANON-05/nesting-max",
        "CANON-05/nested-ternary",
        "CANON-08/missing-reason",
        "CANON-08/stale-waiver",
        "LLM-02/empty-catch",
        "LLM-05/gaming-name",
        "LLM-06/dead-private",
        "LLM-07/test-branching",
        "LLM-08/duplicate-leaf",
    }
)
WARN_KEYS = frozenset(
    {
        "CANON-02/layer-import",
        "CANON-01/l0-caller",
        "CANON-01/tag-lookalike",
        "CANON-01/fn-target",
        "CANON-01/file-target",
        "CANON-01/file-lines",
        "CANON-01/type-target",
        "CANON-03/state-candidate",
        "CANON-03/generic-depth",
        "CANON-07/edit-narration",
        "CANON-05/complex-comprehension",
        "CANON-05/complexity",
        "CANON-05/nested-fn",
        "CANON-05/guard-clause",
        "CANON-05/nesting-depth",
        "CANON-05/recursion",
        "LLM-01/trampoline",
        "LLM-01/single-use-tiny",
        "LLM-02/panic-unwrap",
        "LLM-02/default-fallback",
        "LLM-03/vague-name",
        "LLM-02/discarded-error",
        "LLM-02/quiet-fallback",
        "LLM-03/single-char",
        "LLM-05/line-packing",
        "LLM-06/unlinked-todo",
        "LLM-06/dead-param",
        "CANON-02/io-call",
        "LLM-08/duplicate-function",
    }
)
OFF_KEYS = LLM09_CATEGORIES


class RuleTableKeyTests(unittest.TestCase):
    def test_table_keys_equal_wave6_split_and_type_band(self) -> None:
        expected = (
            WAVE6_CATEGORIES
            | SPLIT_CATEGORIES
            | WAVE7_CATEGORIES
            | WAVE8_CATEGORIES
            | WAVE10_CATEGORIES
            | LLM09_CATEGORIES
        )
        self.assertEqual(RULE_CATEGORIES, expected)
        self.assertEqual(len(CHECKED_TABLE), len(expected))
        self.assertEqual(len(ROWS_BY_KEY), len(CHECKED_TABLE))

    def test_rule_ids_are_row_rules_plus_bare_ids(self) -> None:
        self.assertEqual(RULE_IDS, WAVE6_IDS)
        self.assertEqual(RULE_IDS, {row.rule for row in CHECKED_TABLE} | {"CANON-01", "CANON-05"})

    def test_registry_matches_table(self) -> None:
        registered = {rule.spec.key for rule in (*registry.BLOCK_RULES, *registry.FILE_RULES)}
        # Emitted outside the registry: CANON-08 waiver checks and the CANON-01 multi-tag source.
        emitted_outside_registry = {
            "CANON-08/missing-reason",
            "CANON-08/stale-waiver",
            "CANON-01/tier-tag",
            "LLM-08/duplicate-function",  # cross-file, session level
            "CANON-02/layer-import",  # cross-file, session level, opt-in
        }
        self.assertEqual(registered | emitted_outside_registry, RULE_CATEGORIES)
        for row in RULE_TABLE:
            self.assertEqual(not row.promotable, row.key.endswith("-target"), row.key)

    def test_models_derive_from_table(self) -> None:
        self.assertIs(models.VALID_RULE_CATEGORIES, rule_table.RULE_CATEGORIES)
        self.assertIs(models.VALID_RULE_IDS, rule_table.RULE_IDS)

    def test_rule_and_category_properties(self) -> None:
        row = ROWS_BY_KEY["CANON-02/io-import"]
        self.assertEqual(row.rule, "CANON-02")
        self.assertEqual(row.category, "io-import")
        bare = RuleRow(key="CANON-01", default_level="block", label="checked", summary="x")
        self.assertEqual(bare.rule, "CANON-01")
        self.assertIsNone(bare.category)


class RuleTableLevelTests(unittest.TestCase):
    def test_default_levels_match_spec(self) -> None:
        self.assertEqual(BLOCK_KEYS | WARN_KEYS | OFF_KEYS, RULE_CATEGORIES)
        self.assertFalse(BLOCK_KEYS & WARN_KEYS)
        self.assertFalse(BLOCK_KEYS & OFF_KEYS)
        self.assertFalse(WARN_KEYS & OFF_KEYS)
        for key in BLOCK_KEYS:
            self.assertEqual(rule_table.default_level(key), "block", key)
            self.assertEqual(ROWS_BY_KEY[key].default_level, "block", key)
        for key in WARN_KEYS:
            self.assertEqual(rule_table.default_level(key), "warn", key)
            self.assertEqual(ROWS_BY_KEY[key].default_level, "warn", key)
        for key in OFF_KEYS:
            self.assertEqual(rule_table.default_level(key), "off", key)
            self.assertEqual(ROWS_BY_KEY[key].default_level, "off", key)

    def test_unknown_keys_and_bare_ids_default_to_block(self) -> None:
        self.assertEqual(rule_table.default_level("CANON-01/call-depth"), "block")
        self.assertEqual(rule_table.default_level("CANON-01"), "block")
        self.assertEqual(rule_table.default_level("CANON-05"), "block")
        self.assertEqual(rule_table.default_level("NOPE/unknown"), "block")

    def test_only_arity_and_dead_private_demote(self) -> None:
        # Ruling A (Task 0.14): arity findings are structural except Swift initializers, so
        # CANON-03/arity demotes review-candidate findings (escape-bag awaits override detection).
        # Python module-level `_name` dead-private is a review candidate that warns (R8 revised).
        demoting = {row.key for row in RULE_TABLE if row.demote_review_candidates}
        self.assertEqual(
            demoting,
            {
                "CANON-03/arity",
                "CANON-03/escape-bag",
                "CANON-03/type-laundering",
                "LLM-06/dead-param",
                "LLM-06/dead-private",
            },
        )

    def test_every_row_has_summary_and_label(self) -> None:
        for row in RULE_TABLE:
            self.assertTrue(row.summary.strip(), row.key)
            self.assertIn(row.label, {"checked", "partial", "taught"}, row.key)

    def test_partial_rows_carry_scope(self) -> None:
        partial = {row.key: row.scope for row in RULE_TABLE if row.label == "partial"}
        self.assertEqual(
            set(partial),
            {
                "LLM-08/duplicate-leaf",
                "LLM-02/empty-catch",
                "LLM-06/dead-private",
                "CANON-01/type-target",
                "CANON-07/edit-narration",
                "CANON-02/io-call",
                "LLM-08/duplicate-function",
                "CANON-02/layer-import",
                "LLM-06/dead-param",
                "LLM-01",
            },
        )
        for key, scope in partial.items():
            self.assertTrue(scope.strip(), key)
        for row in RULE_TABLE:
            if row.label == "checked":
                self.assertEqual(row.scope, "", row.key)


class TaughtRowTests(unittest.TestCase):
    def test_unchecked_rows_are_the_taught_principles(self) -> None:
        # CANON-07 (3.1), LLM-01 trampoline (3.3) and CANON-05/recursion (3.14) have checkers,
        # so they get no taught row of their own.
        unchecked = {row.key: row.label for row in RULE_TABLE if not row.checker}
        self.assertEqual(unchecked, TAUGHT_LABELS)
        for key in TAUGHT_LABELS:
            with self.subTest(key=key):
                row = ROWS_BY_KEY.get(key)
                self.assertIsNone(row)
                self.assertEqual(rule_table.default_level(key), "block")

    def test_taught_rows_are_off_and_have_no_scope_unless_partial(self) -> None:
        for row in RULE_TABLE:
            if row.checker:
                continue
            with self.subTest(key=row.key):
                self.assertEqual(row.default_level, "off")
                self.assertFalse(row.demote_review_candidates)
                if row.label == "taught":
                    self.assertEqual(row.scope, "")

    def test_taught_rows_not_config_keys(self) -> None:
        for key in ("CANON-04", "CANON-06", "LLM-04"):
            with self.subTest(key=key):
                self.assertNotIn(key, KNOWN_RULE_KEYS)
        _, error = parse_rule_levels({"CANON-04": "warn"}, KNOWN_RULE_KEYS)
        self.assertIsNotNone(error)
        self.assertIn("CANON-04", error or "")


class AnnotatedLanguageRowTests(unittest.TestCase):
    def test_escape_bag_and_laundering_rows_skip_javascript(self) -> None:
        # Exempt: JavaScript has no type annotations, so its plain signature has nothing to flag.
        rows = {row.key: row for row in RULE_TABLE}
        for key in ("CANON-03/escape-bag", "CANON-03/type-laundering"):
            with self.subTest(rule=key):
                self.assertNotIn("javascript", rows[key].languages)
        plain = "export function load(payload) {\n  return payload;\n}\n"
        found = check_source(plain, "load.js")
        self.assertEqual([entry for entry in found if entry.category == "escape-bag"], [])

    def test_typescript_and_tsx_escape_bag_still_flagged(self) -> None:
        # Flagged: the typed siblings keep the rule, so a TypeScript `any` still fires.
        rows = {row.key: row for row in RULE_TABLE}
        for key in ("CANON-03/escape-bag", "CANON-03/type-laundering"):
            with self.subTest(rule=key):
                self.assertTrue({"typescript", "tsx"} <= set(rows[key].languages))
        source = "export function load(payload: any): number {\n  return 1;\n}\n"
        for path in ("load.ts", "load.tsx"):
            with self.subTest(path=path):
                found = check_source(source, path)
                self.assertTrue(any(entry.category == "escape-bag" for entry in found))


if __name__ == "__main__":
    unittest.main()
