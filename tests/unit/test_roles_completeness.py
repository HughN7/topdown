"""Every language-keyed role table covers every supported language, or says why it does not.

A role table maps a language name to its per-grammar data. A lookup for a language the table does
not name returns an empty set, so a gap is silent. Each (table, language) gap must appear below:
NOT_APPLICABLE when the construct does not exist in that language (with a reason), or
SUSPECTED_GAPS when it may be a missing exemption or rule. A suspected gap is an open question for
the user: it is listed, not filled with invented data, and this test keeps it visible.
"""

from __future__ import annotations

import importlib
import pkgutil
import unittest
from collections.abc import Mapping

import topdown.core.roles as roles_package
from topdown.core.rule_table import ALL_LANGUAGES, RULE_TABLE
from topdown.core.specs import NAME_TO_SPEC

SUPPORTED_LANGUAGES: frozenset[str] = frozenset(
    {"python", "typescript", "tsx", "javascript", "rust", "swift", "go", "c", "zig"}
)


def _all_but(language: str, reason: str) -> dict[str, str]:
    """Entries for a table that only one language fills: every other supported language."""
    return {name: reason for name in sorted(SUPPORTED_LANGUAGES - {language})}


# The LLM-02/discarded-error role tables are read only where that rule runs.
_DISCARDED_ERROR_SCOPE = "discarded-error is implemented for rust, go and zig only"
_OUT_OF_DISCARDED_ERROR = {
    language: _DISCARDED_ERROR_SCOPE
    for language in ("c", "javascript", "python", "swift", "tsx", "typescript")
}
# A language with no #[cfg(..)] attribute node (CFG_ATTRIBUTE_NODES lists rust only).
_NO_CFG_ATTRIBUTE = {
    "c": "C has no #[cfg(..)] attribute; platform gating is #ifdef and C has no nested functions",
    "go": "Go has no attribute syntax and no nested func declarations; build tags are file-level",
    "javascript": "JavaScript decorators are not platform gates; there is no #[cfg(..)] attribute",
    "python": "Python decorators are not platform gates; a shim is an `if sys.platform` block",
    "tsx": "TypeScript decorators are not platform gates; there is no #[cfg(..)] attribute",
    "typescript": "TypeScript decorators are not platform gates; there is no #[cfg(..)] attribute",
    "zig": "Zig has no attribute syntax; platform gating is a comptime if on builtin.os",
}
# The LLM-02/quiet-fallback handler tables are read only for the languages with catch/except
# handler nodes; the other languages have no such handler in that rule's scope.
_QUIET_FALLBACK_SCOPE = "quiet-fallback has no catch/except handler node in this language"
_OUT_OF_QUIET_FALLBACK = {
    language: _QUIET_FALLBACK_SCOPE for language in ("c", "go", "rust", "zig")
}


# Table ("module.NAME") -> language -> reason the construct does not exist there.
def _out_of_swift_io(reason: str) -> dict[str, str]:
    others = ("python", "typescript", "tsx", "javascript", "rust", "go", "c", "zig")
    return {language: f"{language}: {reason}" for language in others}


NOT_APPLICABLE: dict[str, dict[str, str]] = {
    "loop_index_names.HEADER_FIELDS": {
        "zig": "Zig has no header field: its loop captures sit in a payload child "
        "(ZIG_LOOP_NODE, ZIG_CAPTURES)"
    },
    "quiet_logging.LOG_CALLEE_NAMES": _OUT_OF_QUIET_FALLBACK,
    "quiet_logging.LITERAL_KEYWORDS": _OUT_OF_QUIET_FALLBACK,
    "complexity.LABEL_NODES": {
        "python": "Python has no labelled break or continue",
        "c": "C break and continue take no label; goto is a JUMP, not a LABELED_JUMP",
    },
    "complexity.TRAILING_CLOSURE_HOLDERS": _all_but("swift", "Swift result-builder closures"),
    "comprehensions.COMPREHENSION_SHAPES": {
        "typescript": "TypeScript has no comprehension syntax; its adapter form is "
        "ITERATOR_CHAIN_SHAPES",
        "tsx": "TSX has no comprehension syntax; its adapter form is ITERATOR_CHAIN_SHAPES",
        "javascript": "JavaScript dropped array comprehensions; its adapter form is "
        "ITERATOR_CHAIN_SHAPES",
        "rust": "Rust has no comprehension syntax; its adapter form is ITERATOR_CHAIN_SHAPES",
        "swift": "Swift has no comprehension syntax; its adapter form is ITERATOR_CHAIN_SHAPES",
        "go": "Go has no comprehension syntax; a for range loop is the only iteration form",
        "c": "C has no comprehension syntax; a for loop is the only iteration form",
        "zig": "Zig has no comprehension syntax; a for or while loop is the iteration form",
    },
    "comprehensions.ITERATOR_CHAIN_SHAPES": {
        "python": "Python adapters are builtins (map, filter, zip) and itertools calls, not method "
        "chains; COMPREHENSION_SHAPES covers Python",
        "go": "Go has no iterator adapter methods; its iteration is a range loop",
        "c": "C has no iterator adapter methods; its iteration is a for loop",
        "zig": "Zig has no iterator adapter methods; its iteration is a for or while loop",
    },
    "fallbacks.SLEEP_GUARDS": {
        "go": "no try/catch around an awaited sleep: Go has no await and no catch",
        "c": "no try/catch around an awaited sleep: C has neither",
        "zig": "no try/catch around an awaited sleep: Zig has no await and catch is an error union",
    },
    "imposed_contracts.CONTRACT_CHECKS": {
        "c": "no contract form spelled in C; a C callback is proven by CALLBACK_REFERENCE",
    },
    "contract_forms.BASE_CLASS_FORMS": {
        "rust": "Rust has no class inheritance; trait impls are IMPOSING_CONTAINERS",
        "go": "Go has no classes; embedding is not a same-named override",
        "swift": "a Swift override is spelled `override`, read from the modifiers",
        "c": "C has no classes",
        "zig": "Zig has no classes or inheritance",
    },
    "imposed_contracts.UNRESOLVED_CHECKS": _all_but(
        "swift", "only a Swift framework-prefix guess is unresolved"
    ),
    "imposed_signatures.IMPOSING_CONTAINERS": {
        "python": "a same-file base is handled by CONTRACT_CHECKS, not a conformance container",
        "javascript": "no implements clause; conformance is not named in the source",
        "go": "Go interfaces are satisfied implicitly; no container names a supertype",
        "c": "C has no classes and no conformance",
        "zig": "Zig has no declared conformance; interfaces are structural",
    },
    "imposed_signatures.STDLIB_MANDATED_METHODS": {
        "javascript": "no type annotations, so escape-bag never reads a mandated signature",
        "rust": "trait impl members are imposed through IMPOSING_CONTAINERS (impl_item)",
        "c": "C has no methods",
        "zig": "Zig has no methods and no mandated interfaces",
    },
    "loop_bindings.LOOP_TARGET_FIELDS": {
        "c": "C has no for-in loop; its index loops are INDEXED_LOOP_NODES",
    },
    "nesting.SOLO_TUPLE_NODES": _all_but("swift", "Swift parses `(x)` as a one-element tuple"),
    "nesting.GNU_ELVIS_NODES": _all_but("c", "GNU C `a ?: b` extension"),
    "statements.CONDITIONAL_STATEMENT": {
        "rust": "braces around every body, so no inline conditional body",
        "swift": "braces around every body, so no inline conditional body",
        "go": "braces around every body, so no inline conditional body",
    },
    "statements.ELSE_BRANCH": {
        "rust": "braces around every body, so no inline else branch",
        "swift": "braces around every body, so no inline else branch",
        "go": "braces around every body, so no inline else branch",
    },
    "statements.BLOCK_OPENER": {
        "python": "Python's suite is not braced",
        "rust": "no inline conditional body (CONDITIONAL_STATEMENT lists none)",
        "swift": "no inline conditional body (CONDITIONAL_STATEMENT lists none)",
        "go": "no inline conditional body (CONDITIONAL_STATEMENT lists none)",
    },
    "statements.MACRO_CALL": _all_but("c", "C macro invocation NAME(args) { ... }"),
    "statements.MACRO_BLOCK": _all_but("c", "C macro invocation block"),
    "statements.PAYLOAD_CAPTURE": _all_but("zig", "Zig payload capture |v|"),
    "statements.DECLARATION_STATEMENT": _all_but(
        "c", "tree-sitter-c splits a decorated declaration into two statements"
    ),
    "statements.ATTRIBUTE_MACRO": _all_but("c", "C kernel attribute tokens (__init, __aligned)"),
    "statements.FORMATTER_OPEN_CALL": _all_but("zig", "zig fmt keeps this call form on one line"),
    "statements.FUNCTION_BODY": _all_but("c", "tree-sitter-c declaration group on a body opener"),
    "statements.MACRO_ERROR_OPEN": _all_but("c", "unparsed C macro call text"),
    "arity_escape.CALLER_CONTEXT_PARAM": {
        "python": "Python has no caller-location parameter default; __file__ is a module global",
        "typescript": "TypeScript has no caller-location parameter default",
        "tsx": "TypeScript has no caller-location parameter default",
        "javascript": "JavaScript has no caller-location parameter default",
        "rust": "Rust caller location is #[track_caller] or Location::caller(), not a default",
        "go": "Go has no default parameter values",
        "c": "C has no default parameter values; __FILE__ and __LINE__ are macros",
        "zig": "Zig has no default parameter values",
    },
    "arity_escape.METATYPE_SUFFIXES": {
        "typescript": "no `.Type` spelling; typeof is a value query, not a type name",
        "tsx": "no `.Type` spelling; typeof is a value query, not a type name",
        "javascript": "no type annotations, so no metatype spelling",
        "rust": "no `.Type` spelling; a type object is not written in an annotation",
        "go": "no `.Type` spelling; reflect.Type is an ordinary struct type",
        "c": "no `.Type` spelling in C annotations",
        "zig": "no `.Type` spelling; a type is a comptime value of type `type`",
    },
    "arity_escape.ANY_OPENER_CALLS": {
        "javascript": "no type annotations, so no Any parameter for a call to open",
        "c": "C has no Any type to open",
        "zig": "Zig has no Any type to open",
    },
    "nesting.CFG_ATTRIBUTE_NODES": dict(_NO_CFG_ATTRIBUTE),
    "nesting.CFG_TRANSPARENT_NODES": dict(_NO_CFG_ATTRIBUTE),
    "discards.CALLEE_SHAPE": dict(_OUT_OF_DISCARDED_ERROR),
    "discards.CHANNEL_SEND_METHODS": {
        **_OUT_OF_DISCARDED_ERROR,
        "go": "a Go channel send is a send statement with no result, so no Err to discard",
        "zig": "Zig has no channel send in the language; channels are library types",
    },
    "discards.BUFFER_MARKERS": dict(_OUT_OF_DISCARDED_ERROR),
    "discards.STREAM_WRITE_METHODS": dict(_OUT_OF_DISCARDED_ERROR),
    "discards.RETURN_NODES": dict(_OUT_OF_DISCARDED_ERROR),
    "discards.DEFER_NODES": {
        **_OUT_OF_DISCARDED_ERROR,
        "rust": "Rust has no defer statement; teardown runs in Drop (TRAIT_IMPL_NODES)",
    },
    "discards.NUDGE_METHODS": {
        **_OUT_OF_DISCARDED_ERROR,
        "go": "Go wakeup and notify calls (sync.Cond.Signal, runtime.Gosched) return no error",
        "rust": "Rust wakeup and notify calls (Condvar::notify_one, Thread::unpark) return ()",
    },
    "discards.DROPPED_ENTITY_METHODS": {
        **_OUT_OF_DISCARDED_ERROR,
        "go": "a gpui-style entity handle whose Err means the app was dropped is a Rust API",
        "zig": "a gpui-style entity handle whose Err means the app was dropped is a Rust API",
    },
    "discards.TRAIT_IMPL_NODES": {
        **_OUT_OF_DISCARDED_ERROR,
        "go": "Go has no trait or impl blocks; teardown is defer or an explicit Close",
        "zig": "Zig has no trait or impl blocks; teardown is defer or errdefer (DEFER_NODES)",
    },
    "discards.PAYLOAD_NODES": dict(_OUT_OF_DISCARDED_ERROR),
    "discards.HANDLER_BLOCK_NODES": dict(_OUT_OF_DISCARDED_ERROR),
    "discards.HANDLER_NODES": dict(_OUT_OF_DISCARDED_ERROR),
    "discards.METRIC_SINK_MARKERS": dict(_OUT_OF_DISCARDED_ERROR),
    "discards.METRIC_RECORD_METHODS": dict(_OUT_OF_DISCARDED_ERROR),
    "io_calls.MACRO_CALL_NODES": {
        "python": "Python has no macro invocation; a call is a call node",
        "typescript": "TypeScript has no macro invocation syntax",
        "tsx": "TSX has no macro invocation syntax",
        "javascript": "JavaScript has no macro invocation syntax",
        "swift": "Swift macros are not invoked by name in a call the io_calls list can match",
        "go": "Go has no macro invocation syntax",
        "c": "C macros expand before parsing, so a macro use is an ordinary call_expression",
        "zig": "Zig has no macro invocation; builtins such as @import are builtin_function nodes",
    },
    "io_calls.NO_ARGUMENT_ONLY_NAMES": _out_of_swift_io(
        "no name is I/O only in its no-argument form"
    ),
    "io_calls.ARGUMENT_NODES": _out_of_swift_io(
        "no no-argument-only name needs its arguments told apart"
    ),
    "io_calls.PROPERTY_READ_NODES": _out_of_swift_io(
        "no I/O name is spelled as a bare member access"
    ),
    "io_calls.NEW_CALL_NODES": {
        "python": "Python has no `new` keyword; instantiation is a plain call",
        "rust": "Rust constructs with a path call such as Type::new(), not a `new` expression",
        "swift": "Swift instantiates with a plain call such as Date(), matched by name",
        "go": "Go's new(T) is a builtin call with a type argument, not a constructor call",
        "c": "C has no `new` keyword",
        "zig": "Zig has no `new` keyword; instantiation is a struct literal or a call",
    },
}

# Table -> language -> the gap and why it looks like a missing rule. Open questions. Probed: Zig
# `for (xs) |item|` captures have no entry (vague-name stayed silent).
SUSPECTED_GAPS: dict[str, dict[str, str]] = {
    "param_reads.READ_GRAMMARS": {
        "c": "LLM-06/dead-param has no C detector yet; C parameter reads are unmodelled",
        "go": "LLM-06/dead-param has no Go detector yet; `_ = p` and stub forms are unmodelled",
        "zig": "LLM-06/dead-param has no Zig detector yet; `_ = p` and stub forms are unmodelled",
    },
    "loop_bindings.LOOP_TARGET_FIELDS": {
        "zig": "for (xs) |item| captures bind loop-scoped names but have no entry",
    },
    "arity_escape.METATYPE_SUFFIXES": {
        "python": "type[Any] is a metatype annotation, still flagged as erasure",
    },
    "arity_escape.ANY_OPENER_CALLS": {
        "python": "isinstance(x, T) opens an Any value as Swift as? does; still blocks",
        "typescript": "instanceof and typeof narrowing open an any value; still blocks",
        "tsx": "instanceof and typeof narrowing open an any value; still blocks",
        "rust": "downcast_ref on a dyn Any opens the value; still blocks",
        "go": "a type assertion x.(T) or a type switch opens an any value; still blocks",
    },
    "nesting.CFG_ATTRIBUTE_NODES": {
        "swift": "Swift gates platform code with #if os(...), not an attribute node; H9 misses it",
    },
    "nesting.CFG_TRANSPARENT_NODES": {
        "swift": "Swift #if os(...) is not an attribute node; no cfg run to keep intact",
    },
    "discards.BUFFER_MARKERS": {
        "rust": "a write into an in-function Vec or String cannot fail; no rust buffer markers yet",
    },
    "discards.STREAM_WRITE_METHODS": {
        "rust": "write or flush on io::stderr or io::stdout is diagnostic; no rust methods yet",
    },
    "discards.RETURN_NODES": {
        "go": "go `if err != nil { _ = f(); return err }` has the same shape; unmodeled",
        "rust": "rust `Err(e) => { let _ = f(); return Err(e) }`: same shape, unmodeled",
    },
    "discards.PAYLOAD_NODES": {
        "go": "go `if err != nil { _ = f(); return err }` has the same shape; unmodeled",
        "rust": "rust `Err(e) => { let _ = f(); return Err(e) }`: same shape, unmodeled",
    },
    "discards.HANDLER_NODES": {
        "go": "go `if err != nil { _ = f(); return err }` has the same shape; unmodeled",
        "rust": "rust `Err(e) => { let _ = f(); return Err(e) }`: same shape, unmodeled",
    },
    "discards.HANDLER_BLOCK_NODES": {
        "go": "go `if err != nil { _ = f(); return err }` has the same shape; unmodeled",
        "rust": "rust `Err(e) => { let _ = f(); return Err(e) }`: same shape, unmodeled",
    },
    "discards.METRIC_SINK_MARKERS": {
        "go": "a metric record that errors when its sink is dropped has no go marker list yet",
        "zig": "a metric record that errors when its sink is dropped has no zig marker list yet",
    },
    "discards.METRIC_RECORD_METHODS": {
        "go": "a metric record that errors when its sink is dropped has no go method list yet",
        "zig": "a metric record that errors when its sink is dropped has no zig method list yet",
    },
}


def _language_tables() -> dict[str, Mapping[str, object]]:
    """Every public role-module constant that is a mapping keyed by at least one language."""
    tables: dict[str, Mapping[str, object]] = {}
    for info in pkgutil.iter_modules(roles_package.__path__):
        module = importlib.import_module(f"{roles_package.__name__}.{info.name}")
        for name, value in vars(module).items():
            if name.startswith("_") or not isinstance(value, Mapping):
                continue
            if set(value) & SUPPORTED_LANGUAGES:
                tables[f"{info.name}.{name}"] = value
    return tables


class RoleTableCompletenessTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tables = _language_tables()

    def test_supported_languages_match_the_spec_registry(self) -> None:
        self.assertEqual(SUPPORTED_LANGUAGES, frozenset(NAME_TO_SPEC))

    def test_rule_table_languages_are_supported_languages(self) -> None:
        self.assertEqual(frozenset(ALL_LANGUAGES), SUPPORTED_LANGUAGES)
        for row in RULE_TABLE:
            with self.subTest(rule=row.key):
                self.assertTrue(set(row.languages) <= SUPPORTED_LANGUAGES)

    def test_discovery_finds_the_known_language_tables(self) -> None:
        for expected in (
            "statements.STATEMENT",
            "nesting.GNU_ELVIS_NODES",
            "fallbacks.SLEEP_GUARDS",
            "members.UI_ELEMENT_MEMBER_NAMES",
            "members.COMPUTED_PROPERTY_NODES",
            "members.RECEIVER_PARAMETER_NODES",
        ):
            self.assertIn(expected, self.tables)

    def test_every_table_key_is_a_supported_language(self) -> None:
        for name, table in self.tables.items():
            with self.subTest(table=name):
                self.assertEqual(set(table) - SUPPORTED_LANGUAGES, set())

    def test_every_missing_language_is_listed_with_a_reason(self) -> None:
        for name, table in self.tables.items():
            for language in sorted(SUPPORTED_LANGUAGES - set(table)):
                with self.subTest(table=name, language=language):
                    listed = NOT_APPLICABLE.get(name, {}).get(language) or SUSPECTED_GAPS.get(
                        name, {}
                    ).get(language)
                    self.assertTrue(listed, f"{name} has no entry for {language} and no reason")

    def test_listed_gaps_are_real_gaps(self) -> None:
        for listing in (NOT_APPLICABLE, SUSPECTED_GAPS):
            for name, by_language in listing.items():
                self.assertIn(name, self.tables, f"stale table name {name}")
                for language, reason in by_language.items():
                    with self.subTest(table=name, language=language):
                        self.assertIn(language, SUPPORTED_LANGUAGES)
                        self.assertNotIn(language, self.tables[name])
                        self.assertTrue(reason.strip(), "a gap needs a reason")

    def test_a_gap_is_not_both_not_applicable_and_suspected(self) -> None:
        for name, by_language in SUSPECTED_GAPS.items():
            self.assertFalse(set(by_language) & set(NOT_APPLICABLE.get(name, {})), name)


if __name__ == "__main__":
    unittest.main()
