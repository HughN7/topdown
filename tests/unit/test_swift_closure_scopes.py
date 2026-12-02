"""CANON-05 nesting in Swift closures: TCA `Reduce { }` and `.run { }` restart the depth count, a
ToolbarContent body is a builder, and a SwiftUI action closure (Button, `on*` modifier, `action:`)
counts its own nesting instead of inheriting the builder's flat-branch exemption."""

from __future__ import annotations

import textwrap
import unittest

from topdown.core.config import TopdownConfig
from topdown.core.ir.builder import build_parsed_file
from topdown.core.models import Violation
from topdown.core.rules import canon05_flow
from topdown.core.rules.registry import evaluate_parsed_file

DEFAULT = TopdownConfig()
PATH = "Sources/App/Feature.swift"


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


def depth_messages(found: list[Violation]) -> list[str]:
    return [entry.message for entry in found if (entry.category or "").startswith("nesting")]


class TcaRestartTests(unittest.TestCase):
    def test_reduce_switch_run_for_is_not_nesting_max(self) -> None:
        source = """
        import ComposableArchitecture
        struct Feature: Reducer {
            var body: some ReducerOf<Self> {
                Reduce { state, action in
                    switch action {
                    case .load:
                        return .run { send in
                            for item in state.items {
                                await send(.loaded(item))
                            }
                        }
                    case .clear:
                        return .none
                    }
                }
            }
        }
        """
        self.assertEqual(nesting(run(source)), [])

    def test_run_restart_still_counts_real_nested_logic(self) -> None:
        source = """
        import ComposableArchitecture
        struct Feature: Reducer {
            var body: some ReducerOf<Self> {
                Reduce { state, action in
                    switch action {
                    case .load:
                        return .run { send in
                            if state.enabled {
                                for item in state.items {
                                    if item.ready {
                                        if item.fresh {
                                            await send(.loaded(item))
                                        }
                                    }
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
        found = run(source)
        self.assertEqual(nesting(found), [("nesting-max", "block")])
        self.assertIn("nesting depth 4", depth_messages(found)[0])

    def test_effect_run_with_receiver_restarts_the_closure(self) -> None:
        source = """
        import ComposableArchitecture
        struct Feature: Reducer {
            var body: some ReducerOf<Self> {
                Reduce { state, action in
                    if state.ready {
                        if state.online {
                            return Effect.run { send in
                                if state.items.isEmpty {
                                    await send(.empty)
                                }
                            }
                        }
                    }
                    return .none
                }
            }
        }
        """
        self.assertEqual(nesting(run(source)), [])

    def test_reduce_closure_restarts_the_depth_of_its_enclosing_if(self) -> None:
        source = """
        import ComposableArchitecture
        struct Feature: Reducer {
            let enabled: Bool
            var body: some ReducerOf<Self> {
                if enabled {
                    Reduce { state, action in
                        if state.a {
                            if state.b {
                                if state.c {
                                    return .none
                                }
                            }
                        }
                        return .none
                    }
                }
            }
        }
        """
        found = run(source)
        self.assertEqual(nesting(found), [("nesting-depth", "warn")])
        self.assertIn("nesting depth 3", depth_messages(found)[0])

    def test_reduce_switch_case_real_logic_counts_from_the_reduce_scope(self) -> None:
        source = """
        import ComposableArchitecture
        struct Feature: Reducer {
            var body: some ReducerOf<Self> {
                Reduce { state, action in
                    switch action {
                    case .load:
                        if state.a {
                            if state.b {
                                if state.c {
                                    if state.d {
                                        return .none
                                    }
                                }
                            }
                        }
                        return .none
                    case .clear:
                        return .none
                    }
                }
            }
        }
        """
        found = run(source)
        self.assertEqual(nesting(found), [("nesting-max", "block")])
        self.assertIn("nesting depth 5", depth_messages(found)[0])


class ToolbarContentTests(unittest.TestCase):
    def test_toolbar_content_body_ifs_are_flat(self) -> None:
        source = """
        struct Tools: ToolbarContent {
            let primary: Bool
            let ready: Bool
            var body: some ToolbarContent {
                if primary {
                    if ready {
                        if primary {
                            if ready {
                                ToolbarItem(placement: .primaryAction) {
                                    Text("Save")
                                }
                            }
                        }
                    }
                }
            }
        }
        """
        self.assertEqual(nesting(run(source)), [])

    def test_toolbar_item_content_closure_is_builder_content(self) -> None:
        source = """
        struct Tools: ToolbarContent {
            let a: Bool
            let b: Bool
            var body: some ToolbarContent {
                ToolbarItem(placement: .primaryAction) {
                    if a {
                        if b {
                            if a {
                                if b {
                                    Text("Save")
                                }
                            }
                        }
                    }
                }
            }
        }
        """
        self.assertEqual(nesting(run(source)), [])


class ActionClosureTests(unittest.TestCase):
    def test_button_action_closure_counts_its_own_nesting(self) -> None:
        source = """
        struct Row: View {
            let item: Item
            var body: some View {
                Button {
                    if item.a {
                        if item.b {
                            if item.c {
                                if item.d {
                                    save(item)
                                }
                            }
                        }
                    }
                } label: {
                    Text(item.name)
                }
            }
        }
        """
        found = run(source, "Sources/App/Row.swift")
        self.assertEqual(nesting(found), [("nesting-max", "block")])
        self.assertIn("nesting depth 4", depth_messages(found)[0])

    def test_on_tap_gesture_action_closure_counts(self) -> None:
        source = """
        struct Row: View {
            let item: Item
            var body: some View {
                Text(item.name)
                    .onTapGesture {
                        if item.a {
                            if item.b {
                                if item.c {
                                    if item.d {
                                        save(item)
                                    }
                                }
                            }
                        }
                    }
            }
        }
        """
        found = run(source, "Sources/App/Row.swift")
        self.assertEqual(nesting(found), [("nesting-max", "block")])

    def test_on_change_action_closure_counts(self) -> None:
        source = """
        struct Row: View {
            let item: Item
            var body: some View {
                Text(item.name)
                    .onChange(of: item.value) { _ in
                        if item.a {
                            if item.b {
                                if item.c {
                                    if item.d {
                                        save(item)
                                    }
                                }
                            }
                        }
                    }
            }
        }
        """
        found = run(source, "Sources/App/Row.swift")
        self.assertEqual(nesting(found), [("nesting-max", "block")])

    def test_action_argument_closure_counts(self) -> None:
        source = """
        struct Row: View {
            let item: Item
            var body: some View {
                Button(action: {
                    if item.a {
                        if item.b {
                            if item.c {
                                if item.d {
                                    save(item)
                                }
                            }
                        }
                    }
                }) {
                    Text(item.name)
                }
            }
        }
        """
        found = run(source, "Sources/App/Row.swift")
        self.assertEqual(nesting(found), [("nesting-max", "block")])

    def test_button_label_closure_stays_builder_content(self) -> None:
        source = """
        struct Row: View {
            let item: Item
            var body: some View {
                Button {
                    save(item)
                } label: {
                    if item.a {
                        if item.b {
                            if item.c {
                                if item.d {
                                    Text(item.name)
                                }
                            }
                        }
                    }
                }
            }
        }
        """
        self.assertEqual(nesting(run(source, "Sources/App/Row.swift")), [])

    def test_label_content_after_an_action_argument_stays_flat(self) -> None:
        source = """
        struct Row: View {
            let item: Item
            var body: some View {
                Button(action: {
                    save(item)
                }) {
                    if item.a {
                        if item.b {
                            if item.c {
                                if item.d {
                                    Text(item.name)
                                }
                            }
                        }
                    }
                }
            }
        }
        """
        self.assertEqual(nesting(run(source, "Sources/App/Row.swift")), [])

    def test_labelled_menu_content_stays_flat(self) -> None:
        source = """
        struct Row: View {
            let item: Item
            var body: some View {
                Menu {
                    if item.a {
                        if item.b {
                            if item.c {
                                if item.d {
                                    Text(item.name)
                                }
                            }
                        }
                    }
                } label: {
                    Text("More")
                }
            }
        }
        """
        self.assertEqual(nesting(run(source, "Sources/App/Row.swift")), [])

    def test_builder_foreach_if_stays_flat(self) -> None:
        source = """
        struct List: View {
            let items: [Item]
            var body: some View {
                ForEach(items) { item in
                    if item.a {
                        if item.b {
                            if item.c {
                                if item.d {
                                    Text(item.name)
                                }
                            }
                        }
                    }
                }
            }
        }
        """
        self.assertEqual(nesting(run(source, "Sources/App/List.swift")), [])

    def test_action_closure_outside_a_view_body_is_unchanged(self) -> None:
        source = """
        func wire(button: Button, a: Bool, b: Bool, c: Bool) {
            button.onTapGesture {
                if a {
                    if b {
                        if c {
                            work()
                        }
                    }
                }
            }
        }
        """
        found = run(source, "Sources/App/Wire.swift")
        self.assertEqual(nesting(found), [("nesting-max", "block")])
        self.assertIn("nesting depth 4", depth_messages(found)[0])


if __name__ == "__main__":
    unittest.main()
