"""CANON-05 nesting band: depth 3 warns (nesting-depth), depth 4+ blocks (nesting-max)."""

from __future__ import annotations

import textwrap
import unittest

from topdown.core.config import TopdownConfig
from topdown.core.ir.builder import build_parsed_file
from topdown.core.lang_adapters import adapter_for
from topdown.core.models import Violation
from topdown.core.rules import canon05_flow
from topdown.core.rules.registry import evaluate_parsed_file

DEFAULT = TopdownConfig()


def run(source: str, path: str) -> list[Violation]:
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


class NestingBandTests(unittest.TestCase):
    def test_depth3_warns(self) -> None:
        found = run(
            """
            def f(a, b, c):
                if a:
                    if b:
                        if c:
                            return 1
                return 0
            """,
            "pkg/mod.py",
        )
        self.assertEqual(nesting(found), [("nesting-depth", "warn")])
        self.assertIn("has nesting depth 3 (target 2). Try in order:", found[0].message)

    def test_depth4_blocks(self) -> None:
        found = run(
            """
            def f(a, b, c, d):
                if a:
                    if b:
                        if c:
                            if d:
                                return 1
                return 0
            """,
            "pkg/mod.py",
        )
        self.assertEqual(nesting(found), [("nesting-max", "block")])
        self.assertIn("has nesting depth 4 (cap 3). Try in order:", found[0].message)

    def test_else_if_flat(self) -> None:
        found = run(
            """
            def f(items):
                for item in items:
                    if item == 1:
                        return 1
                    elif item == 2:
                        return 2
                    elif item == 3:
                        return 3
                return 0
            """,
            "pkg/mod.py",
        )
        self.assertEqual(nesting(found), [])

    def test_gpui_when_closure_no_depth(self) -> None:
        found = run(
            """
            fn render(&mut self) {
                if a {
                    div().when(b, |d| { if c { d } else { d } })
                }
            }
            """,
            "src/view.rs",
        )
        self.assertEqual(nesting(found), [])

    def test_swiftui_viewbuilder_func_depth4_exclusion(self) -> None:
        builder = """
            struct Screen {
                @ViewBuilder
                func content(a: Bool, b: Bool, c: Bool, d: Bool) -> some View {
                    if a {
                        if b {
                            switch c {
                            case true:
                                if d {
                                    Text("x")
                                }
                            default:
                                EmptyView()
                            }
                        }
                    }
                }
            }
            """
        self.assertEqual(nesting(run(builder, "Sources/Screen.swift")), [])
        plain = builder.replace("@ViewBuilder", "")
        self.assertEqual(nesting(run(plain, "Sources/Screen.swift")), [("nesting-max", "block")])

    def test_swiftui_viewbuilder_function_ifs_are_flat(self) -> None:
        builder = """
            struct Screen {
                @ViewBuilder
                func content(a: Bool, b: Bool, c: Bool) -> some View {
                    if a {
                        if b {
                            if c {
                                Text("x")
                            }
                        }
                    }
                }
            }
            """
        self.assertEqual(nesting(run(builder, "Sources/Screen.swift")), [])
        plain = builder.replace("@ViewBuilder", "")
        self.assertEqual(nesting(run(plain, "Sources/Screen.swift")), [("nesting-depth", "warn")])

    def test_swift_result_builder_attr_flattens_depth(self) -> None:
        builder = """
            struct Screen {
                @resultBuilder
                func content(a: Bool, b: Bool, c: Bool) -> some View {
                    if a {
                        if b {
                            if c {
                                Text("x")
                            }
                        }
                    }
                }
            }
            """
        self.assertEqual(nesting(run(builder, "Sources/Screen.swift")), [])
        plain = builder.replace("@resultBuilder", "")
        self.assertEqual(nesting(run(plain, "Sources/Screen.swift")), [("nesting-depth", "warn")])

    def test_swiftui_body_if_switch_flat(self) -> None:
        body = """
            struct Screen: View {
                var body: some View {
                    if a {
                        if b {
                            switch c {
                            case true:
                                if d {
                                    Text("x")
                                }
                            default:
                                EmptyView()
                            }
                        }
                    }
                }
            }
            """
        self.assertEqual(nesting(run(body, "Sources/Screen.swift")), [])
        plain = body.replace("var body: some View", "var body: Int")
        self.assertEqual(nesting(run(plain, "Sources/Screen.swift")), [("nesting-max", "block")])

    def test_swiftui_scene_body_if_switch_flat(self) -> None:
        body = """
            struct App: App {
                var body: some Scene {
                    if a {
                        if b {
                            switch c {
                            case true:
                                if d {
                                    WindowGroup {}
                                }
                            default:
                                EmptyView()
                            }
                        }
                    }
                }
            }
            """
        self.assertEqual(nesting(run(body, "Sources/App.swift")), [])
        plain = body.replace("var body: some Scene", "var body: Int")
        self.assertEqual(nesting(run(plain, "Sources/App.swift")), [("nesting-max", "block")])

    def test_swiftui_viewbuilder_computed_property_flat(self) -> None:
        builder = """
            struct Screen {
                @ViewBuilder
                var content: some View {
                    if a {
                        if b {
                            if c {
                                if d { Text("x") }
                            }
                        }
                    }
                }
            }
            """
        self.assertEqual(nesting(run(builder, "Sources/Screen.swift")), [])
        plain = builder.replace("@ViewBuilder", "")
        self.assertEqual(nesting(run(plain, "Sources/Screen.swift")), [("nesting-max", "block")])

    def test_plain_computed_property_depth4_blocks(self) -> None:
        found = run(
            """
            struct Screen {
                var total: Int {
                    if a {
                        if b {
                            if c {
                                if d { return 1 }
                            }
                        }
                    }
                    return 0
                }
            }
            """,
            "Sources/Screen.swift",
        )
        self.assertEqual(nesting(found), [("nesting-max", "block")])
        self.assertIn("'total' has nesting depth 4 (cap 3).", found[0].message)

    def test_swift_subscript_has_no_nested_fn(self) -> None:
        found = run(
            """
            struct Grid {
                subscript(i: Int) -> Int {
                    if i > 0 {
                        return 1
                    }
                    return 0
                }
            }
            """,
            "Sources/Grid.swift",
        )
        self.assertEqual([entry for entry in found if entry.category == "nested-fn"], [])

    def test_module_level_nesting_blocks(self) -> None:
        found = run(
            """
            if a:
                if b:
                    if c:
                        if d:
                            print(1)
            """,
            "pkg/script.py",
        )
        self.assertEqual(nesting(found), [("nesting-max", "block")])
        self.assertIn("'<module>' has nesting depth 4 (cap 3).", found[0].message)

    def test_method_of_class_declared_in_a_function_is_its_own_unit(self) -> None:
        # `go` is a method of a class that sits inside `outer`. Its body nests four levels deep, so
        # it is measured as a function of its own: one finding, at `go`, and none at `outer`.
        found = run(
            """
            def outer(items, flag):
                class Worker:
                    def go(self, rows):
                        for row in rows:
                            if row:
                                if flag:
                                    if items:
                                        return 1
                        return 0
                return Worker().go(items)
            """,
            "pkg/local.py",
        )
        self.assertEqual(nesting(found), [("nesting-max", "block")])
        self.assertEqual(found[0].line, 3)
        self.assertIn("'go' has nesting depth 4 (cap 3).", found[0].message)


class ClosureDepthTests(unittest.TestCase):
    def test_swift_foreach_six_deep_blocks(self) -> None:
        source = (
            "func run(rows: [[[[[[Int]]]]]]) {\n"
            "    rows.forEach { a in\n        a.forEach { b in\n            b.forEach { c in\n"
            "                c.forEach { d in\n                    d.forEach { e in\n"
            "                        e.forEach { f in\n                            print(f)\n"
            "                        }\n                    }\n                }\n"
            "            }\n        }\n    }\n}\n"
        )
        found = run(source, "Sources/App/Walk.swift")
        self.assertEqual(nesting(found), [("nesting-max", "block")])
        self.assertIn("nesting depth 5", found[0].message)

    def test_rust_closures_count(self) -> None:
        source = (
            "fn run(rows: Vec<Vec<i32>>) {\n    rows.iter().for_each(|row| {\n"
            "        row.iter().for_each(|cell| {\n            if *cell > 0 {\n"
            '                if *cell > 1 {\n                    println!("{cell}");\n'
            "                }\n            }\n        });\n    });\n}"
        )
        found = run(source, "src/walk.rs")
        self.assertEqual(nesting(found), [("nesting-max", "block")])
        self.assertIn("nesting depth 4", found[0].message)

    def test_swiftui_body_closures_stay_flat(self) -> None:
        source = (
            "struct Screen: View {\n    let items: [Item]\n    var body: some View {\n"
            "        VStack {\n            HStack {\n                ForEach(items) { item in\n"
            "                    if item.on {\n                        Text(item.name)\n"
            "                    }\n                }\n            }\n        }\n    }\n}"
        )
        self.assertEqual(nesting(run(source, "Sources/App/Screen.swift")), [])

    def test_ui_element_helper_closures_stay_flat(self) -> None:
        source = (
            "func row(item: Item) -> some View {\n    HStack {\n        VStack {\n"
            "            if item.on {\n                if item.big {\n"
            "                    Text(item.name)\n                }\n            }\n"
            "        }\n    }\n}"
        )
        self.assertEqual(nesting(run(source, "Sources/App/Row.swift")), [])

    def test_gpui_render_closures_stay_flat(self) -> None:
        source = (
            "fn render(&mut self, cx: &mut Context<Self>) -> impl IntoElement {\n"
            "    div().on_click(cx.listener(|this, _ev, _window, cx| {\n"
            "        if this.open {\n            if this.ready {\n                cx.notify();\n"
            "            }\n        }\n    }))\n}"
        )
        self.assertEqual(nesting(run(source, "src/view.rs")), [])

    def test_typescript_arrow_callbacks_unchanged(self) -> None:
        source = (
            "export function run(rows: number[][]): void {\n  rows.forEach((row) => {\n"
            "    row.forEach((cell) => {\n      if (cell) {\n        console.log(cell);\n"
            "      }\n    });\n  });\n}"
        )
        self.assertEqual(nesting(run(source, "src/walk.ts")), [])

    def test_one_expression_closures_add_nothing(self) -> None:
        base = (
            "func f(xs: [X]) -> [String] {\n    var out = [String]()\n    for x in xs {\n"
            "        if x.on {\n            out += xs.filter { $0.ok }.map { $0.name }\n"
            "        }\n    }\n    return out\n}\n"
        )
        self.assertEqual(nesting(run(base, "Sources/App/F.swift")), [])
        deeper = (
            "func f(xs: [X]) {\n    for x in xs {\n        if x.on {\n            if x.big {\n"
            "                out += xs.filter { $0.ok }\n            }\n        }\n    }\n}\n"
        )
        self.assertEqual(nesting(run(deeper, "Sources/App/G.swift")), [("nesting-depth", "warn")])

    def test_rust_nested_predicates_do_not_block(self) -> None:
        source = (
            "fn f(rows: &[Vec<i32>]) {\n    for row in rows {\n        if row.len() > 1 {\n"
            "            total += row.iter().filter(|c| c.iter().any(|x| *x > 0)).count();\n"
            "        }\n    }\n}"
        )
        self.assertEqual(nesting(run(source, "src/f.rs")), [("nesting-depth", "warn")])

    def test_gpui_div_helper_closures_stay_flat(self) -> None:
        source = (
            "fn header(&self, cx: &mut Context<Self>) -> Div {\n"
            "    div().on_click(cx.listener(|this, _ev, _window, cx| {\n"
            "        if this.open {\n            if this.ready {\n                cx.notify();\n"
            "            }\n        }\n    }))\n}"
        )
        self.assertEqual(nesting(run(source, "src/header.rs")), [])
        stateful = source.replace("-> Div", "-> Stateful<Div>")
        self.assertEqual(nesting(run(stateful, "src/header.rs")), [])

    def test_completion_handler_pyramid_counts(self) -> None:
        source = (
            "final class Loader {\n    func load(session: Session) {\n"
            "        session.fetch { rows in\n            rows.forEach { row in\n"
            "                if row.ok {\n                    if row.big {\n"
            "                        if row.new {\n                            save(row)\n"
            "                        }\n                    }\n                }\n"
            "            }\n        }\n    }\n}\n"
        )
        found = run(source, "Sources/App/Loader.swift")
        self.assertEqual(nesting(found), [("nesting-max", "block")])

    def test_task_closure_in_body_stays_flat(self) -> None:
        source = (
            "struct Feed: View {\n    let session: Session\n    var body: some View {\n"
            "        List {}\n            .task {\n                session.fetch { rows in\n"
            "                    rows.forEach { row in\n                        if row.ok {\n"
            "                            save(row)\n                        }\n"
            "                    }\n                }\n            }\n    }\n}\n"
        )
        self.assertEqual(nesting(run(source, "Sources/App/Feed.swift")), [])


FRAMEWORK_SWIFT_CALLS = (
    "Task",
    "Task.detached",
    "withTaskGroup",
    "withThrowingTaskGroup",
    "addTask",
    "MainActor.run",
    "withCheckedContinuation",
    "withCheckedThrowingContinuation",
    "async",
    "CommandGroup",
    "CommandMenu",
    "Section",
    "ForEach",
    "task",
    "onAppear",
)
FRAMEWORK_RUST_CALLS = (
    "spawn",
    "background_spawn",
    "update",
    "update_in",
    "open_window",
    "defer",
    "listener",
    "on_click",
    "on_hover",
)


class FrameworkClosureScopeTests(unittest.TestCase):
    def test_gpui_spawn_loop_update_if_no_block(self) -> None:
        source = (
            "fn start(cx: &mut Context<Self>) {\n    cx.spawn(async move |this, cx| {\n"
            "        loop {\n            this.update(cx, |this, cx| {\n"
            "                if this.dirty {\n                    cx.notify();\n                }\n"
            "            });\n        }\n    });\n}"
        )
        self.assertEqual(nesting(run(source, "src/start.rs")), [])

    def test_gpui_spawn_real_logic_still_blocks(self) -> None:
        source = (
            "fn start(cx: &mut Context<Self>, a: bool, b: bool) {\n"
            "    cx.spawn(async move |this, cx| {\n"
            "        for item in this.items.iter() {\n            if a {\n                if b {\n"
            "                    if item.ok {\n                        cx.notify();\n"
            "                    }\n                }\n            }\n        }\n    });\n}"
        )
        found = run(source, "src/start.rs")
        self.assertEqual(nesting(found), [("nesting-max", "block")])
        self.assertIn("nesting depth 4", found[0].message)

    def test_rust_user_closure_fn_still_counts(self) -> None:
        source = (
            "fn run(a: bool, b: bool, c: bool) {\n    retry(|| {\n"
            "        if a {\n            if b {\n                if c {\n"
            "                    work();\n                }\n            }\n        }\n    });\n}"
        )
        found = run(source, "src/run.rs")
        self.assertEqual(nesting(found), [("nesting-max", "block")])
        self.assertIn("nesting depth 4", found[0].message)

    def test_rust_framework_calls_restart_depth(self) -> None:
        for name in FRAMEWORK_RUST_CALLS:
            with self.subTest(call=name):
                source = (
                    "fn run(cx: &mut Context<Self>, a: bool, b: bool, c: bool) {\n"
                    "    if a {\n"
                    f"        cx.{name}(|| {{\n            if b {{\n                if c {{\n"
                    "                    if b {\n                        work();\n"
                    "                    }\n                }\n            }\n"
                    "        }});\n    }\n}"
                )
                self.assertEqual(nesting(run(source, "src/run.rs")), [("nesting-depth", "warn")])

    def test_swift_task_group_for_addtask_if_no_block(self) -> None:
        source = (
            "func load(items: [Item]) async {\n"
            "    await withTaskGroup(of: Void.self) { group in\n        for item in items {\n"
            "            group.addTask {\n                if item.ok {\n"
            "                    save(item)\n                }\n"
            "            }\n        }\n    }\n}\n"
        )
        self.assertEqual(nesting(run(source, "Sources/App/Load.swift")), [])

    def test_swift_task_do_for_try_await_restarts_depth(self) -> None:
        source = (
            "func run(stream: AsyncStream<Int>) {\n    Task {\n        do {\n"
            "            for try await value in stream {\n                if value > 0 {\n"
            "                    print(value)\n                }\n            }\n"
            "        } catch {\n            print(error)\n        }\n    }\n}\n"
        )
        found = run(source, "Sources/App/Run.swift")
        self.assertEqual(nesting(found), [("nesting-depth", "warn")])
        self.assertIn("nesting depth 3", found[0].message)

    def test_swift_task_real_logic_still_blocks(self) -> None:
        source = (
            "func run(a: Bool, b: Bool, c: Bool, items: [Int]) {\n    Task {\n"
            "        if a {\n            for x in items {\n"
            "                if b {\n                    if c {\n"
            "                        print(x)\n                    }\n                }\n"
            "            }\n        }\n    }\n}\n"
        )
        found = run(source, "Sources/App/Run.swift")
        self.assertEqual(nesting(found), [("nesting-max", "block")])
        self.assertIn("nesting depth 4", found[0].message)

    def test_swift_framework_calls_restart_depth(self) -> None:
        for name in FRAMEWORK_SWIFT_CALLS:
            with self.subTest(call=name):
                source = (
                    "func run(a: Bool, b: Bool, c: Bool, q: Queue) {\n    if a {\n"
                    f"        {_swift_form(name)} {{\n            if b {{\n"
                    f"                if c {{\n"
                    "                    if b {\n                        print(a)\n"
                    "                    }\n                }\n            }\n        }\n    }\n}\n"
                )
                self.assertEqual(
                    nesting(run(source, "Sources/App/Run.swift")), [("nesting-depth", "warn")]
                )


def _swift_form(name: str) -> str:
    """The call form for a Swift framework name: `async` needs a queue receiver."""
    return "DispatchQueue.main.async" if name == "async" else f"q.{name}"


def _rust_call_in_if(call: str) -> str:
    """`if a { CALL(|| { if b { if c { if d {} } } }) }`: depth 5 when the closure counts."""
    return (
        "fn run(cx: &mut Context<Self>, store: &mut Store, a: bool, b: bool, c: bool, d: bool) {\n"
        "    if a {\n"
        f"        {call}(|| {{\n            if b {{\n                if c {{\n"
        f"                    if d {{\n"
        "                        work();\n                    }\n                }\n            }\n"
        "        });\n    }\n}"
    )


def _rust_update_with_arg(arg: str) -> str:
    """`entity.update(ARG, |t, cx| { if b { if c { if d {} } } })` inside an if."""
    return (
        "fn run(cx: &mut Context<Self>, entity: Entity<T>, a: bool, b: bool, c: bool, d: bool) {\n"
        "    if a {\n"
        f"        entity.update({arg}, |t, cx| {{\n            if b {{\n                if c {{\n"
        "                    if d {\n                        work();\n                    }\n"
        "                }\n            }\n        });\n    }\n}"
    )


def _swift_call_in_if(call: str) -> str:
    """`if a { CALL { if b { if c { if d {} } } } }`: depth 5 when the closure counts."""
    return (
        "func run(a: Bool, b: Bool, c: Bool, d: Bool, q: Queue) {\n    if a {\n"
        f"        {call} {{\n            if b {{\n                if c {{\n"
        f"                    if d {{\n"
        "                        print(a)\n                    }\n                }\n"
        "            }\n"
        "        }\n    }\n}\n"
    )


class FrameworkCallQualifierTests(unittest.TestCase):
    """Framework names match by receiver, argument or form, so own-API look-alikes still count."""

    def test_rust_look_alikes_still_count(self) -> None:
        for call in (
            "update",
            "spawn",
            "defer",
            "listener",
            "on_event",
            "store.update",
            "self.on_change",
            "emitter.on_message",
            "state.defer",
        ):
            with self.subTest(call=call):
                found = run(_rust_call_in_if(call), "src/run.rs")
                self.assertEqual(nesting(found), [("nesting-max", "block")])
                self.assertIn("nesting depth 5", found[0].message)

    def test_rust_hand_written_defer_still_counts(self) -> None:
        source = "fn defer<F: FnOnce()>(f: F) {\n    f();\n}\n\n" + _rust_call_in_if("defer")
        found = run(source, "src/run.rs")
        self.assertEqual(nesting(found), [("nesting-max", "block")])
        self.assertIn("nesting depth 5", found[0].message)

    def test_rust_qualified_forms_restart(self) -> None:
        for call in (
            "thread::spawn",
            "std::thread::spawn",
            "tokio::spawn",
            "cx.spawn::<Foo>",
            "window.on_next_frame",
            "div().id(1).on_click",
            "cx.update",
            "self.cx.defer",
        ):
            with self.subTest(call=call):
                found = run(_rust_call_in_if(call), "src/run.rs")
                self.assertEqual(nesting(found), [("nesting-depth", "warn")])

    def test_rust_update_first_argument_restarts(self) -> None:
        for arg in ("cx", "&mut cx", "window"):
            with self.subTest(arg=arg):
                found = run(_rust_update_with_arg(arg), "src/run.rs")
                self.assertEqual(nesting(found), [("nesting-depth", "warn")])

    def test_swift_look_alikes_still_count(self) -> None:
        for call in ("task", "async", "onAppear", "store.async"):
            with self.subTest(call=call):
                found = run(_swift_call_in_if(call), "Sources/App/Run.swift")
                self.assertEqual(nesting(found), [("nesting-max", "block")])
                self.assertIn("nesting depth 5", found[0].message)

    def test_swift_qualified_forms_restart(self) -> None:
        for call in (
            "DispatchQueue.main.async",
            "self.queue.async",
            "Task.detached",
            "Task<Void, Never>",
            "MainActor.run",
            'Text("x").onAppear',
            "q.task",
        ):
            with self.subTest(call=call):
                found = run(_swift_call_in_if(call), "Sources/App/Run.swift")
                self.assertEqual(nesting(found), [("nesting-depth", "warn")])

    def test_swift_commands_body_restarts(self) -> None:
        source = (
            "struct AppCommands: Commands {\n    let items: [Item]\n"
            '    var body: some Commands {\n        CommandMenu("Edit") {\n'
            "            ForEach(items) { item in\n                Section(item.name) {\n"
            "                    if item.on {\n                        save(item)\n"
            "                    }\n"
            "                }\n            }\n        }\n    }\n}\n"
        )
        self.assertEqual(nesting(run(source, "Sources/App/Commands.swift")), [])

    def test_adapter_qualifiers_are_known(self) -> None:
        known = {
            "any",
            "context",
            "cx",
            "update",
            "builder",
            "modifier",
            "queue",
            "implicit",
            "trailing",
            "action",
        }
        for language in ("rust", "swift"):
            for entry in adapter_for(language).framework_closure_calls:
                with self.subTest(language=language, entry=entry):
                    self.assertIn(entry.partition(":")[2] or "any", known)


class GpuiContextClosureTests(unittest.TestCase):
    """A closure handed to any method on a GPUI `cx` or `window` starts a fresh nesting scope."""

    def test_cx_new_subscribe_and_on_next_frame_restart_depth(self) -> None:
        for label, source in (
            (
                "cx.new",
                "fn build(cx: &mut Context<Self>, a: bool, b: bool, y: Vec<u8>) {\n"
                "    cx.new(|cx| {\n        if a {\n            for x in y {\n"
                "                if b {\n                    work(x, cx);\n                }\n"
                "            }\n        }\n    });\n}",
            ),
            (
                "cx.subscribe",
                "fn watch(cx: &mut Context<Self>, e: Entity<E>, a: bool, b: bool, y: Vec<u8>) {\n"
                "    cx.subscribe(&e, |this, _, ev, cx| {\n        if a {\n"
                "            for x in y {\n                if b {\n"
                "                    this.apply(x, ev, cx);\n                }\n"
                "            }\n        }\n    });\n}",
            ),
            (
                "window.on_next_frame",
                "fn frame(window: &mut Window, a: bool, b: bool, y: Vec<u8>) {\n"
                "    window.on_next_frame(|w, cx| {\n        if a {\n            for x in y {\n"
                "                if b {\n                    paint(w, cx, x);\n                }\n"
                "            }\n        }\n    });\n}",
            ),
        ):
            with self.subTest(call=label):
                self.assertEqual(nesting(run(source, "src/run.rs")), [("nesting-depth", "warn")])

    def test_cx_new_real_logic_still_blocks(self) -> None:
        source = (
            "fn build(cx: &mut Context<Self>, a: bool, b: bool, c: bool, y: Vec<u8>) {\n"
            "    cx.new(|cx| {\n        if a {\n            for x in y {\n                if b {\n"
            "                    if c {\n                        work(x, cx);\n"
            "                    }\n                }\n            }\n        }\n    });\n}"
        )
        found = run(source, "src/build.rs")
        self.assertEqual(nesting(found), [("nesting-max", "block")])
        self.assertIn("nesting depth 4", found[0].message)

    def test_any_method_on_cx_or_window_restarts_depth(self) -> None:
        for call in (
            "cx.new",
            "cx.observe",
            "cx.update_window",
            "self.cx.new",
            "(&mut cx).observe",
            "this.window.subscribe",
            "window.open_window",
        ):
            with self.subTest(call=call):
                found = run(_rust_call_in_if(call), "src/run.rs")
                self.assertEqual(nesting(found), [("nesting-depth", "warn")])

    def test_non_cx_receiver_methods_still_count(self) -> None:
        for call in ("store.new", "self.subscribe", "registry.observe", "model.update_window"):
            with self.subTest(call=call):
                found = run(_rust_call_in_if(call), "src/run.rs")
                self.assertEqual(nesting(found), [("nesting-max", "block")])
                self.assertIn("nesting depth 5", found[0].message)


if __name__ == "__main__":
    unittest.main()
