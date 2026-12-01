# ruff: noqa: E501 -- one-line source snippets are the data; wrapping them would hide the shape
"""LLM-06/dead-param: a named parameter that its function body never reads (warn)."""

from __future__ import annotations

import unittest

from tests.unit._oracle import check_source
from topdown.core.rule_table import ROWS_BY_KEY, default_level

MESSAGE = (
    "Parameter '{name}' of '{fn}' is never read -> delete it "
    "(or prefix with _ when a signature forces it)."
)


# [L0] (Line, Message) Of Every LLM-06/dead-param Finding In One Source
def dead_params(source: str, path: str) -> list[tuple[int, str]]:
    found = check_source(source, path)
    return [
        (entry.line, entry.message)
        for entry in found
        if entry.rule == "LLM-06" and entry.category == "dead-param"
    ]


class DeadParamTests(unittest.TestCase):
    def test_unused_flagged_python(self) -> None:
        found = dead_params("def f(a, b):\n    return a\n", "m.py")
        self.assertEqual(found, [(1, MESSAGE.format(name="b", fn="f"))])

    def test_unused_flagged_typescript(self) -> None:
        source = "export function f(a: number, b: number): number {\n  return a;\n}\n"
        self.assertEqual([line for line, _ in dead_params(source, "m.ts")], [1])

    def test_unused_flagged_rust(self) -> None:
        source = "pub fn f(a: i32, b: i32) -> i32 {\n    a\n}\n"
        self.assertEqual(dead_params(source, "m.rs"), [(1, MESSAGE.format(name="b", fn="f"))])

    def test_unused_flagged_swift(self) -> None:
        source = "func f(a: Int, b: Int) -> Int {\n    return a\n}\n"
        self.assertEqual(dead_params(source, "m.swift"), [(1, MESSAGE.format(name="b", fn="f"))])

    def test_underscore_exempt(self) -> None:
        self.assertEqual(dead_params("def f(a, _b):\n    return a\n", "m.py"), [])

    def test_trait_impl_exempt(self) -> None:
        source = (
            "struct S;\ntrait T { fn m(&self, x: i32); }\n"
            "impl T for S {\n    fn m(&self, x: i32) {\n        let _ = 1;\n    }\n}\n"
        )
        self.assertEqual(dead_params(source, "m.rs"), [])

    def test_stub_exempt(self) -> None:
        self.assertEqual(dead_params("def f(a):\n    pass\n", "m.py"), [])
        self.assertEqual(dead_params("def g(a):\n    ...\n", "m.py"), [])
        self.assertEqual(dead_params("def h(a):\n    raise NotImplementedError\n", "m.py"), [])
        self.assertEqual(dead_params("fn f(a: i32) -> i32 {\n    todo!()\n}\n", "m.rs"), [])
        source = 'function f(a: number): number {\n  throw new Error("x");\n}\n'
        self.assertEqual(dead_params(source, "m.ts"), [])

    def test_callback_value_exempt(self) -> None:
        source = "def handler(event):\n    return 1\n\ndef run():\n    register(handler)\n"
        self.assertEqual(dead_params(source, "m.py"), [])

    def test_callback_argument_exempt_in_swift_and_rust(self) -> None:
        swift = "func onTap(sender: Int, extra: Int) {\n    print(sender)\n}\nregister(onTap)\n"
        rust = (
            'fn on_tap(sender: i32, extra: i32) {\n    println!("{}", sender);\n}\n'
            "fn run() {\n    register(on_tap);\n}\n"
        )
        self.assertEqual(dead_params(swift, "m.swift"), [])
        self.assertEqual(dead_params(rust, "m.rs"), [])

    def test_discard_is_not_read(self) -> None:
        found = dead_params("def f(cfg):\n    _ = cfg\n    return 1\n", "m.py")
        self.assertEqual([line for line, _ in found], [1])

    def test_swift_external_label_is_not_the_name(self) -> None:
        source = "func f(_ x: Int) -> Int {\n    return 1\n}\n"
        self.assertEqual([line for line, _ in dead_params(source, "m.swift")], [1])
        self.assertEqual(dead_params("func g(_ _: Int) -> Int {\n    return 1\n}\n", "m.swift"), [])

    def test_swift_implicit_return_reads_its_parameter(self) -> None:
        # A single-expression body is the function's return value, so the parameter it names is read.
        found = dead_params("struct S { func go(a: Int, b: Int) -> Int { a } }\n", "m.swift")
        self.assertEqual(found, [(1, MESSAGE.format(name="b", fn="go"))])
        self.assertEqual(dead_params("func name(_ p: P) -> String { p.title }\n", "m.swift"), [])
        self.assertEqual(dead_params("func id(x: Int) -> Int { x }\n", "m.swift"), [])
        multi = "func go(a: Int, b: Int) -> Int {\n    // the answer\n    a\n}\n"
        self.assertEqual([line for line, _ in dead_params(multi, "m.swift")], [1])
        # A Void function returns nothing, so a bare `a` there is still a discarded expression.
        self.assertEqual(len(dead_params("func f(a: Int) { a }\n", "m.swift")), 1)
        # Only the body's sole statement is its return value; an earlier bare `a` is still bare.
        self.assertEqual(len(dead_params("func f(a: Int) -> Int { a; return 1 }\n", "m.swift")), 1)

    def test_rust_tail_expression_reads_its_parameter(self) -> None:
        found = dead_params("fn go(a: i32, b: i32) -> i32 { a }\n", "m.rs")
        self.assertEqual(found, [(1, MESSAGE.format(name="b", fn="go"))])

    def test_python_base_class_method_exempt(self) -> None:
        based = "class C(B):\n    def m(self, x):\n        return 1\n"
        plain = "class C:\n    def m(self, x):\n        return 1\n"
        self.assertEqual(dead_params(based, "m.py"), [])
        self.assertEqual(len(dead_params(plain, "m.py")), 1)

    def test_typescript_implements_method_exempt(self) -> None:
        based = "class C implements I {\n  m(p: number): number {\n    return 1;\n  }\n}\n"
        plain = "class C {\n  m(p: number): number {\n    return 1;\n  }\n}\n"
        self.assertEqual(dead_params(based, "m.ts"), [])
        self.assertEqual(len(dead_params(plain, "m.ts")), 1)

    def test_bare_statement_and_del_are_not_reads(self) -> None:
        bare = "def f(a):\n    a\n    return 1\n"
        deleted = "def f(a):\n    del a\n    return 1\n"
        self.assertEqual(len(dead_params(bare, "m.py")), 1)
        self.assertEqual(len(dead_params(deleted, "m.py")), 1)

    def test_member_name_is_not_a_read(self) -> None:
        self.assertEqual(len(dead_params("def f(x):\n    return self.x\n", "m.py")), 1)

    def test_decorated_functions_exempt(self) -> None:
        self.assertEqual(dead_params("@app.route\ndef f(x):\n    return 1\n", "m.py"), [])
        source = "class C {\n  @dec\n  m(p: number): number {\n    return 1;\n  }\n}\n"
        self.assertEqual(dead_params(source, "m.ts"), [])
        source = "#[tokio::main]\nasync fn run(x: i32) -> i32 {\n    1\n}\n"
        self.assertEqual(dead_params(source, "m.rs"), [])

    def test_swift_override_exempt(self) -> None:
        source = "class K: P {\n  override func m(q: Int) -> Int {\n    return 1\n  }\n}\n"
        self.assertEqual(dead_params(source, "m.swift"), [])

    def test_rust_inline_format_args_are_reads(self) -> None:
        source = (
            'pub fn describe(name: &str, count: usize) -> String {\n    format!("{name} has {count}")\n}\n'
            'pub fn pad(value: i32) -> String {\n    format!("{value:>8}")\n}\n'
            'pub fn dead(extra: i32) -> String {\n    format!("{{extra}}")\n}\n'
        )
        found = dead_params(source, "m.rs")
        self.assertEqual(found, [(7, MESSAGE.format(name="extra", fn="dead"))])

    def test_swift_out_of_file_protocols_exempt(self) -> None:
        source = (
            'struct Bold: ViewModifier {\n    func body(content: Content) -> some View { Text("x") }\n}\n'
            "struct Wrapper: UIViewRepresentable {\n    func makeUIView(context: Context) -> UITextField { UITextField() }\n}\n"
            "final class Coordinator: NSObject, UITextFieldDelegate {\n"
            '    func textFieldDidBeginEditing(_ textField: UITextField) { print("began") }\n}\n'
        )
        found = [e for e in check_source(source, "m.swift") if e.category == "dead-param"]
        self.assertEqual(found, [])

    def test_swift_same_file_protocol_exempts_declared_member_only(self) -> None:
        source = (
            "protocol Sink {\n    func send(data: Int)\n}\n"
            "struct File: Sink {\n    func send(data: Int) { print(1) }\n    func other(extra: Int) { print(2) }\n}\n"
        )
        self.assertEqual([line for line, _ in dead_params(source, "m.swift")], [6])

    def test_swift_same_file_base_class_exempts_declared_member_only(self) -> None:
        source = (
            "class Base {\n    func send(data: Int) { print(1) }\n}\n"
            "class Child: Base {\n    func send(data: Int) { print(2) }\n    func other(extra: Int) { print(3) }\n}\n"
        )
        self.assertEqual([line for line, _ in dead_params(source, "m.swift")], [2, 6])

    def test_swift_stdlib_marker_protocol_imposes_only_its_requirements(self) -> None:
        go = "func go(a: Int, b: Int) -> Int { a }"
        for head in ("struct S: Sendable", "struct S: Hashable"):
            with self.subTest(head=head):
                found = [
                    message
                    for _line, message in dead_params(f"{head} {{\n    {go}\n}}\n", "m.swift")
                ]
                self.assertIn(MESSAGE.format(name="b", fn="go"), found)
        # A non-empty body: an empty `{}` is a stub, which is exempt even when the requirement table is empty.
        hash_requirement = (
            "struct S: Hashable {\n    func hash(into hasher: inout Hasher) { print(1) }\n}\n"
        )
        self.assertEqual(dead_params(hash_requirement, "m.swift"), [])

    def test_swift_stdlib_requirement_matches_full_signature(self) -> None:
        # Each overload has the requirement's name but not its signature, so its unused parameter is reported.
        cases = [
            (
                "extension S: Hashable {\n    func hash(seed: Int, extra: Int) -> Int { seed }\n}\n",
                "hash",
                "extra",
            ),
            (
                "struct S: Hashable {\n    func hash(into hasher: inout Hasher, extra: Int) { hasher.combine(1) }\n}\n",
                "hash",
                "extra",
            ),
            (
                "struct S: Encodable {\n    func encode(to encoder: Encoder, junk: Int) throws { print(encoder) }\n}\n",
                "encode",
                "junk",
            ),
            (
                "struct S: Decodable {\n    init(from decoder: Decoder, junk: Int) { print(decoder) }\n}\n",
                "init",
                "junk",
            ),
            (
                "struct S: Equatable {\n    static func == (lhs: S, rhs: S, extra: Int) -> Bool { print(lhs, rhs); return true }\n}\n",
                "==",
                "extra",
            ),
        ]
        for source, fn, name in cases:
            with self.subTest(fn=fn, name=name):
                self.assertEqual(
                    dead_params(source, "m.swift"), [(2, MESSAGE.format(name=name, fn=fn))]
                )

    def test_swift_stdlib_requirement_with_its_own_signature_stays_exempt(self) -> None:
        cases = [
            "struct S: Hashable {\n    func hash(into hasher: inout Hasher) { print(1) }\n}\n",
            "struct S: Equatable {\n    static func == (lhs: S, rhs: S) -> Bool { print(lhs, rhs); return true }\n}\n",
            "struct S: Comparable {\n    static func < (lhs: S, rhs: S) -> Bool { print(lhs, rhs); return true }\n}\n",
            "struct S: Encodable {\n    func encode(to encoder: Encoder) throws { print(1) }\n}\n",
            "struct S: Decodable {\n    init(from decoder: Decoder) throws { print(1) }\n}\n",
        ]
        for source in cases:
            with self.subTest(source=source):
                self.assertEqual(dead_params(source, "m.swift"), [])

    def test_swift_stdlib_property_requirement_never_matches_a_method(self) -> None:
        # A literal-only body is a constant-return stub (exempt), so the body prints before it returns.
        source = 'struct S: CustomStringConvertible {\n    func description(x: Int) -> String { print(1); return "a" }\n}\n'
        self.assertEqual(
            dead_params(source, "m.swift"), [(2, MESSAGE.format(name="x", fn="description"))]
        )

    def test_swift_raw_value_enum_imposes_nothing(self) -> None:
        for raw in ("String", "Int", "UInt8", "Double", "Character"):
            with self.subTest(raw=raw):
                source = f"enum E: {raw}, CaseIterable {{\n    case a\n    func f(x: Int, y: Int) -> Int {{ x }}\n}}\n"
                self.assertEqual(
                    dead_params(source, "m.swift"), [(3, MESSAGE.format(name="y", fn="f"))]
                )

    def test_swift_raw_value_enum_with_unknown_conformance_stays_exempt(self) -> None:
        source = "enum E: String, View {\n    func f(x: Int, y: Int) -> Int { x }\n}\n"
        self.assertEqual(dead_params(source, "m.swift"), [])

    def test_swift_decodable_init_is_keyed_by_its_argument_label(self) -> None:
        source = (
            "struct S: Decodable {\n    init(from decoder: Decoder) throws { print(1) }\n"
            "    init(cards: Int, extra: Int) { print(cards) }\n}\n"
        )
        self.assertEqual(
            dead_params(source, "m.swift"), [(3, MESSAGE.format(name="extra", fn="init"))]
        )

    def test_ibaction_signature_is_exempt_and_plain_method_is_flagged(self) -> None:
        # A non-empty body: an empty `{}` is a stub, so it would be exempt with or without the attribute.
        action = "final class Panel {\n    @IBAction func tapped(_ sender: Any?) { print(1) }\n}\n"
        self.assertEqual(dead_params(action, "m.swift"), [])
        plain = "final class Panel {\n    func tapped(_ sender: Any?) { print(1) }\n}\n"
        self.assertEqual(
            dead_params(plain, "m.swift"), [(2, MESSAGE.format(name="sender", fn="tapped"))]
        )

    def test_swift_other_out_of_file_conformance_stays_exempt(self) -> None:
        go = "func go(a: Int, b: Int) -> Int { a }"
        for head in ("struct V: View, Sendable", "class C: NSObject"):
            with self.subTest(head=head):
                self.assertEqual(dead_params(f"{head} {{\n    {go}\n}}\n", "m.swift"), [])

    def test_dead_param_row_demotes_review_candidates(self) -> None:
        self.assertTrue(ROWS_BY_KEY["LLM-06/dead-param"].demote_review_candidates)

    def test_receiver_exempt(self) -> None:
        self.assertEqual(dead_params("class C:\n    def m(self):\n        return 1\n", "m.py"), [])

    def test_level_warn(self) -> None:
        self.assertEqual(default_level("LLM-06/dead-param"), "warn")


FAMILY = (
    "enum App {\n"
    "    static func newTab(_ app: Int, target: Int) {\n        print(target)\n    }\n"
    "    static func closeTab(_ app: Int, target: Int) {\n        print(target)\n    }\n"
    "    static func undo(_ app: Int, target: Int, mode: Int) {\n        print(app + mode)\n    }\n"
    "}\n"
)


class SwiftCallbackFamilyTests(unittest.TestCase):
    def test_ghostty_style_handler_family_exempt(self) -> None:
        self.assertEqual(dead_params(FAMILY, "m.swift"), [])

    def test_two_siblings_are_not_a_family(self) -> None:
        source = FAMILY.split("    static func undo")[0] + "}\n"
        self.assertEqual([line for line, _ in dead_params(source, "m.swift")], [2, 5])

    def test_unshared_parameter_still_flagged(self) -> None:
        source = FAMILY.replace(
            "newTab(_ app: Int, target: Int)", "newTab(_ app: Int, target: Int, extra: Int)"
        )
        self.assertEqual(
            dead_params(source, "m.swift"), [(2, MESSAGE.format(name="extra", fn="newTab"))]
        )

    def test_family_rule_is_swift_only(self) -> None:
        source = (
            "struct App;\nimpl App {\n"
            '    fn new_tab(app: i32, target: i32) { println!("{}", target); }\n'
            '    fn close_tab(app: i32, target: i32) { println!("{}", target); }\n'
            '    fn undo(app: i32, target: i32, mode: i32) { println!("{}", app + mode); }\n'
            "}\n"
        )
        self.assertEqual([line for line, _ in dead_params(source, "m.rs")], [3, 4, 5])


class PrivateMemberImpositionTests(unittest.TestCase):
    def test_private_swift_method_in_conforming_type_flagged(self) -> None:
        source = "struct Box: Codable {\n    private func f(_ a: Int, _ b: Int) -> Int {\n        return a\n    }\n}\n"
        self.assertEqual([line for line, _ in dead_params(source, "m.swift")], [2])

    def test_non_private_swift_method_in_conforming_type_exempt(self) -> None:
        source = "class App: NSApplicationDelegate {\n    func application(_ app: Int, open b: Int) {\n        print(app)\n    }\n}\n"
        self.assertEqual(dead_params(source, "m.swift"), [])

    def test_rust_inherent_method_flagged_and_trait_method_exempt(self) -> None:
        inherent = "impl S {\n    fn f(&self, a: i32, b: i32) -> i32 {\n        a\n    }\n}\n"
        trait = "impl T for S {\n    fn f(&self, a: i32, b: i32) -> i32 {\n        a\n    }\n}\n"
        self.assertEqual([line for line, _ in dead_params(inherent, "m.rs")], [2])
        self.assertEqual(dead_params(trait, "m.rs"), [])


class ConstructorParameterPropertyTests(unittest.TestCase):
    def test_parameter_property_declares_a_field_not_a_dead_param(self) -> None:
        source = (
            "interface Options { id: string }\n"
            "export class Holder {\n"
            "  constructor(readonly opts: Options) {}\n"
            "  label(): string { return this.opts.id; }\n"
            "}\n"
            "export class Holder2 {\n"
            '  constructor(private readonly opts: Options) { console.log("made"); }\n'
            "  label(): string { return this.opts.id; }\n"
            "}\n"
        )
        self.assertEqual(dead_params(source, "ctor.ts"), [])

    def test_plain_parameter_beside_parameter_property_still_flags(self) -> None:
        source = (
            "class C {\n  constructor(readonly opts: O, unused: number) {\n    work();\n  }\n}\n"
        )
        self.assertEqual(
            dead_params(source, "m.ts"), [(2, MESSAGE.format(name="unused", fn="constructor"))]
        )

    def test_method_parameter_named_like_a_modifier_still_flags(self) -> None:
        source = "class C {\n  m(private_ish: number) {\n    work();\n  }\n}\n"
        self.assertEqual([line for line, _ in dead_params(source, "m.ts")], [2])

    def test_optional_parameter_property_declares_a_field(self) -> None:
        source = "class C {\n  constructor(public opts?: O) {\n    work();\n  }\n}\n"
        self.assertEqual(dead_params(source, "m.ts"), [])

    def test_override_parameter_property_declares_a_field(self) -> None:
        source = "class C {\n  constructor(override opts: O) {\n    work();\n  }\n}\n"
        self.assertEqual(dead_params(source, "m.ts"), [])

    def test_modifier_outside_constructor_does_not_exempt(self) -> None:
        source = "class C {\n  m(public opts: O) {\n    work();\n  }\n}\n"
        self.assertEqual([line for line, _ in dead_params(source, "m.ts")], [2])

    def test_readonly_type_operator_is_not_a_field_modifier(self) -> None:
        source = "class C {\n  constructor(xs: readonly number[]) {\n    work();\n  }\n}\n"
        self.assertEqual([line for line, _ in dead_params(source, "m.ts")], [2])


class SwiftReadFormTests(unittest.TestCase):
    # Item 1: a single-expression closure returns its value, so the parameter it names is read.
    def test_swift_closure_single_expression_reads_its_parameter(self) -> None:
        self.assertEqual(
            dead_params("func f(a: Int) -> () -> Int {\n    { a }\n}\n", "m.swift"), []
        )
        xs_map = "func f(a: Int, xs: [Int]) -> [Int] {\n    xs.map { a }\n}\n"
        self.assertEqual(dead_params(xs_map, "m.swift"), [])
        # Twin: a closure that never names the parameter still leaves it unread.
        unused = "func f(a: Int, xs: [Int]) -> [Int] {\n    xs.map { _ in 0 }\n}\n"
        self.assertEqual(dead_params(unused, "m.swift"), [(1, MESSAGE.format(name="a", fn="f"))])
        # Twin: a closure with a statement before its value does not yield `a` as its result.
        two = "func g(a: Int) -> () -> Int {\n    { a; return 1 }\n}\n"
        self.assertEqual(dead_params(two, "m.swift"), [(1, MESSAGE.format(name="a", fn="g"))])

    # Item 2: an if or switch used as a value (`let x = if`, `return switch`) reads its branches.
    def test_swift_if_and_switch_expression_branch_values_are_reads(self) -> None:
        let_if = "func f(a: Int, b: Int, c: Bool) -> Int {\n    let x = if c { a } else { b }\n    return x\n}\n"
        self.assertEqual(dead_params(let_if, "m.swift"), [])
        return_switch = (
            "func f(a: Int, b: Int, k: Int) -> Int {\n    return switch k {\n"
            "    case 1: a\n    default: b\n    }\n}\n"
        )
        self.assertEqual(dead_params(return_switch, "m.swift"), [])
        else_if = (
            "func f(a: Int, b: Int, c: Bool, d: Bool) -> Int {\n"
            "    let x = if c { a } else if d { b } else { 0 }\n    return x\n}\n"
        )
        self.assertEqual(dead_params(else_if, "m.swift"), [])
        lone_if = "func f(a: Int, c: Bool) -> Int {\n    if c { a } else { 0 }\n}\n"
        self.assertEqual(dead_params(lone_if, "m.swift"), [])

    def test_swift_if_and_switch_statement_branch_values_stay_dead(self) -> None:
        # Twin: as statements, the if discards its branch values, so each bare value is still dead.
        statement_if = "func f(a: Int, b: Int, c: Bool) {\n    if c { a } else { b }\n}\n"
        self.assertEqual(len(dead_params(statement_if, "m.swift")), 2)
        statement_else_if = (
            "func f(a: Int, b: Int, c: Bool, d: Bool) {\n    if c { a } else if d { b }\n}\n"
        )
        self.assertEqual(len(dead_params(statement_else_if, "m.swift")), 2)
        # Twin: a value-returning function whose if is not its only statement discards it as well.
        followed = "func f(a: Int, c: Bool) -> Int {\n    if c { a }\n    return 0\n}\n"
        self.assertEqual(dead_params(followed, "m.swift"), [(1, MESSAGE.format(name="a", fn="f"))])
        # Twin: a branch with more than one statement does not yield its first statement.
        multi = "func f(a: Int, c: Bool) -> Int {\n    let x = if c { a; 0 } else { 1 }\n    return x\n}\n"
        self.assertEqual(dead_params(multi, "m.swift"), [(1, MESSAGE.format(name="a", fn="f"))])

    # Item 3: an explicit `init?(rawValue:)` is imposed by RawRepresentable, which a raw enum adopts.
    def test_swift_explicit_raw_value_init_is_exempt(self) -> None:
        source = "enum E: Int {\n    case one\n    init?(rawValue: Int) { nil }\n}\n"
        self.assertEqual(dead_params(source, "m.swift"), [])
        raw_struct = "struct S: RawRepresentable {\n    init?(rawValue: Int) { nil }\n}\n"
        self.assertEqual(dead_params(raw_struct, "m.swift"), [])
        # Twin: a method that merely shares the name is not imposed.
        method = "enum E: Int {\n    case one\n    func g(rawValue: Int) -> Int { 0 }\n}\n"
        self.assertEqual(
            dead_params(method, "m.swift"), [(3, MESSAGE.format(name="rawValue", fn="g"))]
        )
        # Twin: an init with an extra label is not the requirement, so both its parameters flag.
        extra = "enum E: Int {\n    case one\n    init?(rawValue: Int, extra: Int) { nil }\n}\n"
        self.assertEqual(
            [message for _, message in dead_params(extra, "m.swift")],
            [
                MESSAGE.format(name="rawValue", fn="init"),
                MESSAGE.format(name="extra", fn="init"),
            ],
        )

    # Item 4: a same-file protocol imposes a requirement by full signature (name and labels).
    def test_swift_same_file_requirement_matches_labels_not_bare_name(self) -> None:
        source = (
            "protocol P {\n    func f(a: Int)\n}\n"
            "class C: P {\n    func f(a: Int) { print(1) }\n    func f(b: Int) { print(2) }\n}\n"
        )
        self.assertEqual(dead_params(source, "m.swift"), [(6, MESSAGE.format(name="b", fn="f"))])

    def test_swift_same_file_property_requirement_never_matches_a_method(self) -> None:
        source = "protocol Q {\n    var f: Int { get }\n}\nclass D: Q {\n    func f(x: Int) { print(1) }\n}\n"
        self.assertEqual(dead_params(source, "m.swift"), [(5, MESSAGE.format(name="x", fn="f"))])

    # Pins (already true, kept so a table edit cannot drop them): the Codable and Comparable rows.
    def test_swift_codable_and_comparable_table_entries_are_pinned(self) -> None:
        encode_to = (
            "struct S: Codable {\n    func encode(to encoder: Encoder) throws { print(1) }\n}\n"
        )
        self.assertEqual(dead_params(encode_to, "m.swift"), [])
        encode_with = (
            "struct S: Codable {\n    func encode(with encoder: Encoder) { print(1) }\n}\n"
        )
        self.assertEqual(
            dead_params(encode_with, "m.swift"), [(2, MESSAGE.format(name="encoder", fn="encode"))]
        )
        less = (
            "struct V: Comparable {\n    static func < (lhs: V, rhs: V) -> Bool { print(1) }\n}\n"
        )
        self.assertEqual(dead_params(less, "m.swift"), [])
        plus = "struct V: Comparable {\n    static func + (lhs: V, rhs: V) -> V { print(1) }\n}\n"
        flagged = [message for _, message in dead_params(plus, "m.swift")]
        self.assertEqual([message.split("'")[1] for message in flagged], ["lhs", "rhs"])


if __name__ == "__main__":
    unittest.main()
