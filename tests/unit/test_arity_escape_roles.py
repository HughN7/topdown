"""CANON-03 roles: Swift caller-context defaults (arity), metatypes and opened Any (escape-bag)."""

from __future__ import annotations

import unittest

from topdown.core.models import Violation
from topdown.core.rule_levels import apply_levels

from ._oracle import check_source

# Three real parameters plus the four caller-location defaults the compiler supplies (`#fileID`...).
CALLER_CONTEXT_FOR_EACH = (
    "public func forEach(\n"
    "    _ toState: WritableKeyPath<State, Child>,\n"
    "    action toAction: CaseKeyPath<Action, ChildAction>,\n"
    "    element: () -> Element,\n"
    "    fileID: StaticString = #fileID,\n"
    "    filePath: StaticString = #filePath,\n"
    "    line: UInt = #line,\n"
    "    column: UInt = #column\n"
    ") {}\n"
)
# The same shape with an attribute on a parameter; tree-sitter-swift leaves the `= #fileID`
# defaults beside the parameters here, so the spelling is read from the source after each one.
CALLER_CONTEXT_WITH_ATTRIBUTE = CALLER_CONTEXT_FOR_EACH.replace(
    "    element: () -> Element,\n",
    "    @ReducerBuilder<State, Action> element: () -> Element,\n",
)
LITERAL_DEFAULTS_SEVEN = (
    "func load(one: Int, two: Int, three: Int, four: Int, "
    'fileID: String = "x", name: String = "y", line: Int = 0) {}\n'
)
SEVEN_LABELED_PARAMS = (
    "func configure(one: Int, two: Int, three: Int, four: Int, five: Int, six: Int, "
    "seven: Int) {}\n"
)
SEVEN_WITH_CALLER_CONTEXT = (
    "func configure(one: Int, two: Int, three: Int, four: Int, "
    "fileID: StaticString = #fileID, "
    "line: UInt = #line, column: UInt = #column, function: StaticString = #function) {}\n"
)

METATYPE_PARAMS = "func typeName(_ type: Any.Type, _ box: any Box.Type, _ cls: AnyClass) {}\n"
METATYPE_ARRAY = "func types(_ all: [Any.Type]) {}\n"
BARE_ANY_UNOPENED = "func load(value: Any) {\n    print(value)\n}\n"
OPENED_CAST = "func unwrap(value: Any) -> Int? {\n    return value as? Int\n}\n"
OPENED_FORCED_CAST = "func unwrap(value: Any) -> Int {\n    return value as! Int\n}\n"
OPENED_MIRROR = (
    "func describe(value: Any) -> Int {\n    return Mirror(reflecting: value).children.count\n}\n"
)
OPENED_TYPE_OF = "func kind(value: Any) {\n    _ = type(of: value)\n}\n"
OTHER_PARAM_OPENED = "func unwrap(value: Any, other: Int) -> Int? {\n    return other as? Int\n}\n"
TWO_UNOPENED_ANY = "func pair(_ lhs: Any, _ rhs: Any) {}\n"
EXISTENTIAL_HELPER = (
    "func _isEqual(_ lhs: Any, _ rhs: Any) -> Bool? {\n"
    "    (lhs as? any Equatable)?.isEqual(other: rhs)\n"
    "}\n"
)


# [L0] Arity Findings (CANON-03/arity) For One Swift Source
def arity_findings(source: str) -> list[Violation]:
    found = check_source(source, "src/Shape.swift")
    return [entry for entry in found if (entry.rule, entry.category) == ("CANON-03", "arity")]


# [L0] Escape-Bag Findings As (line, confidence, level) For One Swift Source
def escape_findings(source: str) -> list[tuple[int, str, str]]:
    found = [
        entry
        for entry in check_source(source, "src/Bag.swift")
        if (entry.rule, entry.category) == ("CANON-03", "escape-bag")
    ]
    return [(entry.line, entry.confidence, entry.level) for entry in apply_levels(found, {})]


class CallerContextArityTests(unittest.TestCase):
    """Role CALLER_CONTEXT_PARAM: `#fileID`-style defaults are not counted toward arity."""

    def test_caller_context_defaults_are_not_counted(self) -> None:
        self.assertEqual(arity_findings(CALLER_CONTEXT_FOR_EACH), [])
        self.assertEqual(arity_findings(CALLER_CONTEXT_WITH_ATTRIBUTE), [])
        self.assertEqual(arity_findings(SEVEN_WITH_CALLER_CONTEXT), [])

    def test_seven_labeled_params_without_caller_context_still_block(self) -> None:
        found = arity_findings(SEVEN_LABELED_PARAMS)
        self.assertEqual([(entry.line, entry.confidence) for entry in found], [(1, "structural")])
        self.assertEqual([entry.level for entry in apply_levels(found, {})], ["block"])

    def test_a_literal_default_named_like_a_caller_param_is_still_counted(self) -> None:
        found = arity_findings(LITERAL_DEFAULTS_SEVEN)
        self.assertEqual(
            [(entry.line, entry.level) for entry in apply_levels(found, {})], [(1, "block")]
        )


class MetatypeEscapeTests(unittest.TestCase):
    """Role METATYPE_SUFFIX: `Any.Type`, `any P.Type` and `[Any.Type]` name type objects."""

    def test_metatype_parameters_are_exempt(self) -> None:
        self.assertEqual(escape_findings(METATYPE_PARAMS), [])
        self.assertEqual(escape_findings(METATYPE_ARRAY), [])

    def test_bare_any_that_is_never_opened_still_blocks(self) -> None:
        self.assertEqual(escape_findings(BARE_ANY_UNOPENED), [(1, "structural", "block")])


class OpenedAnyTests(unittest.TestCase):
    """A body that opens its Any parameter makes the signature a review candidate (warn)."""

    def test_opened_any_is_a_warn_review_candidate(self) -> None:
        self.assertEqual(escape_findings(OPENED_CAST), [(1, "review-candidate", "warn")])
        self.assertEqual(escape_findings(OPENED_FORCED_CAST), [(1, "review-candidate", "warn")])
        self.assertEqual(escape_findings(OPENED_MIRROR), [(1, "review-candidate", "warn")])
        self.assertEqual(escape_findings(OPENED_TYPE_OF), [(1, "review-candidate", "warn")])

    def test_opening_a_different_parameter_still_blocks(self) -> None:
        self.assertEqual(escape_findings(OTHER_PARAM_OPENED), [(1, "structural", "block")])

    def test_unopened_erased_params_on_one_line_are_one_finding(self) -> None:
        # One finding per (line, function): two `Any` parameters on one line are one site now.
        self.assertEqual(
            escape_findings(TWO_UNOPENED_ANY),
            [(1, "structural", "block")],
        )

    def test_existential_opening_helper_is_one_warn_for_its_signature(self) -> None:
        self.assertEqual(escape_findings(EXISTENTIAL_HELPER), [(1, "review-candidate", "warn")])


if __name__ == "__main__":
    unittest.main()
