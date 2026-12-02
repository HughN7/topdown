"""CANON-05 nesting: the TCA restart (`Reduce { }`, `Effect.run { }`, leading-dot `.run { }`)
applies only in a file that imports ComposableArchitecture, or sits in that module's own source
directory. A non-TCA `.run { }` (a snapshot helper, say) no longer resets the depth count. Other
framework restarts (`Task { }`) are unchanged."""

from __future__ import annotations

import re
import textwrap
import unittest

from topdown.core.config import TopdownConfig
from topdown.core.ir.builder import build_parsed_file
from topdown.core.models import Violation
from topdown.core.rules import canon05_flow
from topdown.core.rules.registry import evaluate_parsed_file

DEFAULT = TopdownConfig()
PATH = "Sources/App/Feature.swift"
TCA_IMPORT = "import ComposableArchitecture\n"
DEPTH = re.compile(r"nesting depth (\d+)")

# A TCA reducer: two ifs inside a `.run { }` effect (depth 2 when restarted, 5 when not).
REDUCER = """
struct Feature: Reducer {
    var body: some ReducerOf<Self> {
        Reduce { state, action in
            switch action {
            case .load:
                return .run { send in
                    if state.enabled {
                        if state.a {
                            await send(.loaded)
                        }
                    }
                }
            case .clear:
                return .none
            }
        }
    }
}
"""


def run(source: str, path: str = PATH) -> list[Violation]:
    parsed = build_parsed_file(textwrap.dedent(source).lstrip("\n"), path, path)
    return list(
        evaluate_parsed_file(parsed, DEFAULT, block_rules=canon05_flow.BLOCK_RULES, file_rules=())
    )


def nesting(found: list[Violation]) -> list[tuple[str, str]]:
    return [
        (entry.category or "", entry.level)
        for entry in found
        if entry.rule == "CANON-05" and (entry.category or "").startswith("nesting")
    ]


def depths(found: list[Violation]) -> list[int]:
    values = []
    for entry in found:
        match = DEPTH.search(entry.message)
        if (entry.category or "").startswith("nesting") and match:
            values.append(int(match.group(1)))
    return values


def chain(counts: tuple[int, ...], opener: str = ".run") -> str:
    """A function whose ifs are split into groups by `opener { _ in }` closures.

    `chain((3, 3, 3, 2))` holds eleven nested ifs, but each closure restarts the count, so a
    restart-aware reader sees at most three levels.
    """
    opens: list[str] = []
    closes: list[str] = []
    for position, count in enumerate(counts):
        for _ in range(count):
            opens.append(f"if c{len(opens)} {{")
            closes.append("}")
        if position < len(counts) - 1:
            opens.append(f"let e = {opener} {{ _ in")
            closes.append("}")
    body = "\n".join([*opens, "g()", *reversed(closes)])
    return f"func f() {{\n{body}\n}}\n"


class ImportGatedRestartTests(unittest.TestCase):
    def test_tca_file_with_import_restarts_at_reduce_and_run(self) -> None:
        self.assertEqual(nesting(run(TCA_IMPORT + REDUCER)), [])

    def test_same_reducer_without_import_counts_its_nesting(self) -> None:
        found = run(REDUCER)
        self.assertEqual(nesting(found), [("nesting-max", "block")])
        self.assertEqual(depths(found), [5])

    def test_struct_import_form_enables_the_restart(self) -> None:
        self.assertEqual(nesting(run("import struct ComposableArchitecture.Store\n" + REDUCER)), [])

    def test_exported_import_enables_the_restart(self) -> None:
        self.assertEqual(nesting(run("@_exported import ComposableArchitecture\n" + REDUCER)), [])

    def test_a_similarly_named_module_does_not_enable_the_restart(self) -> None:
        found = run("import ComposableArchitectureExtras\n" + REDUCER)
        self.assertEqual(depths(found), [5])

    def test_module_source_directory_enables_the_restart(self) -> None:
        path = "Sources/ComposableArchitecture/Reducer/Reduce.swift"
        self.assertEqual(nesting(run(REDUCER, path=path)), [])


class NonTcaRunTests(unittest.TestCase):
    def test_repeated_run_wrappers_no_longer_reset_the_depth(self) -> None:
        # Eleven nested ifs in three groups: the restart used to read this as depth 3. Without
        # it each of the three closures that holds nesting adds a level: 11 + 3 = 14.
        found = run("import SnapshotTesting\n" + chain((3, 3, 3, 2)))
        self.assertEqual(nesting(found), [("nesting-max", "block")])
        self.assertEqual(depths(found), [14])

    def test_effect_run_without_import_counts_its_nesting(self) -> None:
        # Three ifs, one closure level, three ifs: 3 + 1 + 3 = 7 (the restart would read 3).
        found = run(chain((3, 3), opener="Effect.run"))
        self.assertEqual(depths(found), [7])

    def test_task_restart_still_applies_without_import(self) -> None:
        # Four ifs inside `Task { }`: the closure restarts the count, so the depth is 4, not 5.
        source = "func f() {\n    Task { if a { if b { if c { if d { g() } } } } }\n}\n"
        self.assertEqual(depths(run(source)), [4])


if __name__ == "__main__":
    unittest.main()
