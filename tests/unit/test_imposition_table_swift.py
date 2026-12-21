"""Imposition table, Swift: what a snippet imposes (exempt) or flags, one row per case.

Each row is (case, path, source, probe, expected). Probes are listed in _imposition_rows.py.
Positive twins sit next to the negative rows they were written against.
"""

from __future__ import annotations

import unittest

from topdown.core.roles.imposed_signatures import Imposition

from ._imposition_rows import (
    RULES_ONLY,
    Contains,
    Row,
    call_depth_message,
    check_rows,
    finding_rows,
    member_rows,
)

SWIFT_PARAMS = (
    "alpha: Int, beta: Int, gamma: Int, delta: Int, eps: Int, zeta: Int, eta: Int, theta: Int"
)
SEVEN_SWIFT = "a: Int, b: Int, c: Int, d: Int, e: Int, f: Int, g: Int"
FAMILY_STUB = (
    "".join(f"func {name}({SEVEN_SWIFT}) {{}}\n" for name in ("handle", "h2", "h3"))
    + "register(h2)\n"
)

# Role IMPOSED_SIGNATURE: framework, linker and conformance forms fix a signature.
SWIFT_OBJC_METHOD = "final class Picker {\n    @objc func pick(payload: [String: Any]) {}\n}\n"
SWIFT_PLAIN_METHOD = "final class Picker {\n    func pick(payload: [String: Any]) {}\n}\n"
SWIFT_IBACTION = "final class Panel {\n    @IBAction func tapped(_ sender: Any?) {}\n}\n"
SWIFT_IBACTION_PLAIN = "final class Panel {\n    func tapped(_ sender: Any?) {}\n}\n"
SWIFT_IBSEGUEACTION = "final class Panel {\n    @IBSegueAction func show(_ sender: Any?) {}\n}\n"
SWIFT_MAINACTOR_METHOD = "final class Panel {\n    @MainActor func tapped(_ sender: Any?) {}\n}\n"
SWIFT_FRAMEWORK_SUBCLASS = (
    "class Coordinator: NSObject, UIImagePickerControllerDelegate {\n"
    "    func pick(payload: [String: Any]) {}\n"
    "}\n"
)
SWIFT_NESTED_FRAMEWORK_SUBCLASS = (
    "extension StatusEditor {\n"
    "  struct Picker: UIViewControllerRepresentable {\n"
    "    class Coordinator: NSObject {\n"
    "      func pick(payload: [String: Any]) {}\n"
    "    }\n"
    "  }\n"
    "}\n"
)
SWIFT_OTHER_SUPERCLASS = (
    "class Coordinator: BaseCoordinator {\n    func pick(payload: [String: Any]) {}\n}\n"
)
SWIFT_PREFIX_LOOKALIKE = "class Mixer: AVoidable {\n    func pick(payload: [String: Any]) {}\n}\n"
SWIFT_EXTENSION_OF_FRAMEWORK_SUBCLASS = (
    "final class Cmd: NSScriptCommand {\n}\n"
    "extension Cmd {\n    static func parse(payload: [String: Any]?) {}\n}\n"
)
SWIFT_EXTENSION_OF_OTHER_CLASS = (
    "final class Cmd: BaseCommand {\n}\n"
    "extension Cmd {\n    static func parse(payload: [String: Any]?) {}\n}\n"
)
SWIFT_EXTENSION_UNRESOLVED = (
    "extension Cmd {\n    static func parse(payload: [String: Any]?) {}\n}\n"
)
SWIFT_OVERRIDE = "class AppDelegate {\n    override func launch(options: [String: Any]?) {}\n}\n"
SWIFT_PLAIN_CLASS = "class AppDelegate {\n    func launch(options: [String: Any]?) {}\n}\n"
SWIFT_CONFORMANCE = "extension Shape: Drawable {\n    func draw(payload: [String: Any]) {}\n}\n"
SWIFT_BARE_EXTENSION = "extension Shape {\n    func draw(payload: [String: Any]) {}\n}\n"
SWIFT_FREE_FUNCTION = "func launch(options: [String: Any]) {}\n"
SWIFT_DECLARED_PROTOCOL = (
    "protocol Drawable {\n"
    "    func draw(payload: [String: Any])\n"
    "}\n"
    "extension Shape: Drawable {\n"
    "    func draw(payload: [String: Any]) {}\n"
    "    func extra(payload: [String: Any]) {}\n"
    "}\n"
)
SWIFT_INHERITED_PROTOCOL = (
    "protocol Base {\n"
    "    func load(payload: [String: Any])\n"
    "}\n"
    "protocol Drawable: Base {\n"
    "    func draw(payload: [String: Any])\n"
    "}\n"
    "extension Shape: Drawable {\n"
    "    func load(payload: [String: Any]) {}\n"
    "    func draw(payload: [String: Any]) {}\n"
    # Distinct list: three identical-list functions in one file would be a SIGNATURE_FAMILY (S3).
    "    func extra(payload: [String: Any], count: Int) {}\n"
    "}\n"
)
SWIFT_UNRESOLVED_PARENT = (
    "protocol Drawable: Remote {\n"
    "    func draw(payload: [String: Any])\n"
    "}\n"
    "extension Shape: Drawable {\n"
    "    func extra(payload: [String: Any]) {}\n"
    "}\n"
)
SWIFT_INIT_REQUIREMENT = (
    "protocol Factory {\n"
    "    init(payload: Int)\n"
    "}\n"
    "extension Shape: Factory {\n"
    "    init(payload: [String: Any]) {}\n"
    "    func extra(payload: [String: Any]) {}\n"
    "}\n"
)
SWIFT_DELEGATE_APPLICATION = (
    "class AppDelegate: UIResponder, UIApplicationDelegate {\n"
    "    func application(_ app: UIApplication, options: [String: Any]?) {}\n"
    "}\n"
)
SWIFT_DELEGATE_OTHER = (
    "class AppDelegate: UIResponder, UIApplicationDelegate {\n"
    "    func launch(options: [String: Any]?) {}\n"
    "}\n"
)
SWIFT_FREE_APPLICATION = "func application(_ app: UIApplication, options: [String: Any]?) {}\n"

# Requirements: the protocol or trait fixes the signature, so the requirement is judged.
WIDE_SWIFT = (
    "protocol Wide {\n"
    f"    func configure({SWIFT_PARAMS}, iota: Any)\n"
    "}\n"
    "\n"
    "struct Impl: Wide {\n"
    f"    func configure({SWIFT_PARAMS}, iota: Any) {{\n"
    "        _ = alpha\n"
    "    }\n"
    "}\n"
)
DEFAULT_SWIFT = (
    "protocol Wide {\n"
    f"    func configure({SWIFT_PARAMS}, iota: Any)\n"
    "}\n"
    "\n"
    "extension Wide {\n"
    f"    func configure({SWIFT_PARAMS}, iota: Any) {{\n"
    "        _ = alpha\n"
    "    }\n"
    "}\n"
)
PLAIN_SWIFT = (
    "struct Plain {\n"
    f"    func configure({SWIFT_PARAMS}, iota: Any) {{\n"
    "        _ = alpha\n"
    "    }\n"
    "}\n"
)

# Callbacks and copies: a table entry or argument warns, a plain binding blocks.
SWIFT_FUNC = "func handler(a: Int, b: Int, c: Int, d: Int, e: Int, f: Int, g: Int) {}\n"
SWIFT_TWO_EXTENSIONS = (
    f"func run({SEVEN_SWIFT}) {{}}\n"
    f"extension Foo {{\n    func one({SEVEN_SWIFT}) {{}}\n}}\n"
    f"extension Bar {{\n    func two({SEVEN_SWIFT}) {{}}\n}}\n"
    "register(run)\n"
)
SWIFT_OUT_OF_FILE_CONFORMANCE = (
    f"extension Foo: Renderable {{\n    func build({SWIFT_PARAMS}) -> Int {{ return alpha }}\n}}\n"
)
SWIFT_OUT_OF_FILE_ESCAPE = (
    "extension Foo: Renderable {\n    func build(payload: [String: Any]) {}\n}\n"
)
SWIFT_BARE_WIDE = (
    f"extension Foo {{\n    func build({SWIFT_PARAMS}) -> Int {{ return alpha }}\n}}\n"
)
SWIFT_FRAMEWORK_LOOKALIKE = (
    f"class AppRouter: UIRouterBase {{\n    func route({SWIFT_PARAMS}) {{}}\n}}\n"
)

# Members: accessor shape, role, tier-tag exemption, call depth, single-use helpers.
SWIFT_GETTER_CLASS = "final class C {\n    var n = 0\n"
SWIFT_COMPUTED_SETTER = (
    "final class C {\n    var _x = 0\n    var x: Int {\n"
    "        get { _x }\n        set { {setter} }\n    }\n}\n"
)
SWIFT_SWIFTUI_BODY = 'struct V {\n    var body: some View {\n        Text("a")\n    }\n}\n'
# body calls a tagged helper, so the tier check runs; only body's UI exemption hides it
SWIFT_BODY_CALLS_HELPER = (
    "struct V {\n    var body: some View {\n        Text(label())\n    }\n\n"
    "    // [L3] Label\n"
    "    func label() -> String {\n"
    "        let count = items.count\n        let text = String(count)\n"
    "        let padded = text.padding()\n        return padded\n    }\n}\n"
)
SWIFT_SHELF = (
    "struct Shelf: View {\n"
    "    var count: Int {\n"
    "        items.count\n"
    "    }\n"
    "\n"
    "    var body: some View {\n"
    '        Text("a")\n'
    "    }\n"
    "\n"
    "    func badge() -> some View {\n"
    '        Text("n")\n'
    "    }\n"
    "\n"
    "    func title(_ n: Int) -> String {\n"
    '        return "t"\n'
    "    }\n"
    "}\n"
)
SWIFT_UI_HELPER = (
    "struct Shelf: View {\n"
    "    var body: some View {\n"
    "        Text(badge())\n"
    "    }\n"
    "\n"
    "    private func badge() -> some View {\n"
    '        Text("n")\n'
    "    }\n"
    "}\n"
)
SWIFT_PLAIN_HELPER = (
    "struct Shelf: View {\n"
    "    var body: some View {\n"
    "        Text(label(1))\n"
    "    }\n"
    "\n"
    "    private func label(_ n: Int) -> String {\n"
    '        return "n"\n'
    "    }\n"
    "}\n"
)
SWIFT_VIEW_TIER_TAG = (
    "struct V: View {\n    var body: some View {\n        Text(title(1))\n    }\n\n"
    "    func title(_ n: Int) -> String {\n        let a = String(n)\n"
    '        let b = a + "!"\n        return b\n    }\n}\n'
)
SWIFT_STAGE_CHAIN = (
    "final class Pipeline {\n"
    "    var stage = 0\n"
    "\n"
    "    func run() {\n"
    "        self.stageOne()\n"
    "    }\n"
    "\n"
    "    func stageOne() {\n"
    "        self.stage = 1\n"
    "        self.stageTwo()\n"
    "    }\n"
    "\n"
    "    func stageTwo() {\n"
    "        self.stage = 2\n"
    "        self.stageThree()\n"
    "    }\n"
    "\n"
    "    func stageThree() {\n"
    "        self.stage = 3\n"
    "        self.stageFour()\n"
    "    }\n"
    "\n"
    "    func stageFour() {\n"
    "        self.stage = 4\n"
    "        self.stageFive()\n"
    "    }\n"
    "\n"
    "    func stageFive() {\n"
    "        self.stage = 5\n"
    "    }\n"
    "}\n"
)
SWIFT_GETTERS = (
    "struct Person {\n"
    "    var first: String\n"
    "    var last: String\n"
    '    var name: String { first + " " + last }\n'
    "    var label: String { name }\n"
    "    func greeting() -> String { name }\n"
    "}\n"
)
SWIFT_CALL_DEPTH = """final class Pipeline {
    func run(_ seed: Int) -> Int {
        let start = seed + 1
        let next = start * 2
        return self.load(next)
    }

    func load(_ seed: Int) -> Int {
        let raw = seed + 1
        let next = raw * 2
        return parse(next)
    }

    func parse(_ raw: Int) -> Int {
        let value = raw + 1
        let next = value * 2
        return validate(next)
    }

    func validate(_ value: Int) -> Int {
        let checked = value + 1
        let next = checked * 2
        return store(next)
    }

    func store(_ value: Int) -> Int {
        let saved = value + 1
        let next = saved * 2
        let done = next + 1
        return done
    }
}
"""
SWIFT_CALL_DEPTH_OTHER_TYPE = SWIFT_CALL_DEPTH.replace(
    "return parse(next)", "return Parser().parse(next)"
)
SWIFT_CALL_DEPTH_EXEMPT_START = SWIFT_CALL_DEPTH.replace(
    "func run(_ seed: Int) -> Int {\n        let start = seed + 1",
    "var body: Int {\n        let start = 1",
)
LOADER = """final class Loader {
    func run(_ seed: Int) -> Int {
        let start = seed + 1
        let next = start * 2
        return load(next)
    }

    func load(_ seed: Int) -> Int {
        let raw = seed + 1
        let next = raw * 2
        return parse(next)
    }

    func parse(_ raw: Int) -> Int {
        let value = raw + 1
        let next = value * 2
        return next
    }
}
"""
TAGGED = LOADER.replace("    func run", "    // [entry] Run\n    func run")
TAGGED_CONTRADICTION = TAGGED.replace("    func parse", "    // [entry] Parse\n    func parse")


# [L0] Swift Source Of A Six-Stage Chain Whose Stages All Share One Body Template
def swift_chain(stage_body: str, ret: str = " -> Int", leaf_body: str = "") -> str:
    names = ["stageOne", "stageTwo", "stageThree", "stageFour", "stageFive"]
    lines = ["final class Pipeline {", "    var stage = 0", "    var log: [Int] = []", ""]
    lines += [f"    func run(){ret} {{ let seed = 0; return seed + stageOne() }}", ""]
    for index, name in enumerate(names):
        nxt = names[index + 1] + "()" if index + 1 < len(names) else "stage"
        body = stage_body.format(n=index + 1, nxt=nxt)
        if leaf_body and index + 1 == len(names):
            body = leaf_body
        lines += [f"    func {name}(){ret} {{", f"        {body}", "    }", ""]
    lines.append("}")
    return "\n".join(lines) + "\n"


SWIFT_CHAIN_IMPLICIT_SELF = swift_chain("stage = {n}; return {nxt}")
SWIFT_CHAIN_STORED_PROPERTY = swift_chain("self.log.append({n}); return {nxt}")
SWIFT_CHAIN_SINGLE_EXPRESSION = swift_chain(
    "self.log.removeLast() + {nxt}",
    leaf_body=(
        "let last = self.log.removeLast(); let extra = last + 1; "
        "let more = extra + 1; return stage + more"
    ),
)

# Duplicate leaves: a method that implements a protocol requirement is not real duplication.
FIELDS = "    var first: Int\n    var second: Int\n"
ENCODE = (
    "    func encode(to encoder: Encoder) throws {\n"
    "        var container = encoder.container(keyedBy: Keys.self)\n"
    "        try container.encode(first, forKey: .first)\n"
    "        try container.encode(second, forKey: .second)\n"
    "        let total = first + second\n"
    "        let doubled = total * 2\n"
    "        print(doubled)\n"
    "    }\n"
)
HELPER_BODY = (
    "(value: Int) -> Int {\n"
    "        var total = value * 2\n"
    "        total += value\n"
    "        total -= 1\n"
    "        let doubled = total * 3\n"
    "        print(doubled)\n"
    "        return doubled\n"
    "    }\n"
)
HELPER = "    private func helper" + HELPER_BODY
PLAIN_METHOD = "    func describe" + HELPER_BODY
COMPARE = (
    "    static func < (lhs: Self, rhs: Self) -> Bool {\n"
    "        let left = lhs.major * 1000 + lhs.minor\n"
    "        let right = rhs.major * 1000 + rhs.minor\n"
    "        let gap = right - left\n"
    "        let scaled = gap * 2\n"
    "        print(scaled)\n"
    "        return gap > 0\n"
    "    }\n"
)
VERSION_FIELDS = "    var major: Int\n    var minor: Int\n"

DUPLICATE_LEAF = (17, "duplicate-leaf")

ROWS: tuple[Row, ...] = (
    # Contracts: objc, IBAction, attributes and framework superclasses.
    Row("objc-method-exempt", "Picker.swift", SWIFT_OBJC_METHOD, "escape-bag", []),
    Row("plain-method-flagged", "Picker.swift", SWIFT_PLAIN_METHOD, "escape-bag", [2]),
    Row("ibaction-exempt", "Panel.swift", SWIFT_IBACTION, "escape-bag", []),
    Row("ibsegueaction-exempt", "Panel.swift", SWIFT_IBSEGUEACTION, "escape-bag", []),
    Row("ibaction-plain-flagged", "Panel.swift", SWIFT_IBACTION_PLAIN, "escape-bag", [2]),
    Row(
        "other-attribute-does-not-impose", "Panel.swift", SWIFT_MAINACTOR_METHOD, "escape-bag", [2]
    ),
    Row(
        "framework-superclass-method-exempt",
        "Coordinator.swift",
        SWIFT_FRAMEWORK_SUBCLASS,
        "escape-bag/block",
        [],
    ),
    Row(
        "nested-framework-subclass-exempt",
        "Picker.swift",
        SWIFT_NESTED_FRAMEWORK_SUBCLASS,
        "escape-bag/block",
        [],
    ),
    Row(
        "other-superclass-method-flagged",
        "Coordinator.swift",
        SWIFT_OTHER_SUPERCLASS,
        "escape-bag",
        [2],
    ),
    Row(
        "framework-prefix-needs-uppercase-boundary",
        "Mixer.swift",
        SWIFT_PREFIX_LOOKALIKE,
        "escape-bag",
        [2],
    ),
    Row(
        "extension-of-framework-subclass-exempt",
        "Cmd.swift",
        SWIFT_EXTENSION_OF_FRAMEWORK_SUBCLASS,
        "escape-bag/block",
        [],
    ),
    Row(
        "extension-of-other-class-flagged",
        "Cmd.swift",
        SWIFT_EXTENSION_OF_OTHER_CLASS,
        "escape-bag",
        [4],
    ),
    Row(
        "extension-of-unresolved-class-flagged",
        "Cmd.swift",
        SWIFT_EXTENSION_UNRESOLVED,
        "escape-bag",
        [2],
    ),
    # Signatures: overrides, conformance extensions, protocols and delegates.
    Row("override-exempt", "AppDelegate.swift", SWIFT_OVERRIDE, "escape-bag", []),
    Row("plain-class-method-flagged", "Plain.swift", SWIFT_PLAIN_CLASS, "escape-bag", [2]),
    Row("conformance-extension-exempt", "Shape.swift", SWIFT_CONFORMANCE, "escape-bag/block", []),
    Row("bare-extension-flagged", "ShapeBare.swift", SWIFT_BARE_EXTENSION, "escape-bag", [2]),
    Row("free-function-any-flagged", "launch.swift", SWIFT_FREE_FUNCTION, "escape-bag", [1]),
    Row(
        "protocol-requirement-judged-impl-exempt",
        "Shape.swift",
        SWIFT_DECLARED_PROTOCOL,
        "escape-bag",
        [2, 6],
    ),
    Row(
        "inherited-protocol-requirements-judged",
        "Shape.swift",
        SWIFT_INHERITED_PROTOCOL,
        "escape-bag",
        [2, 5, 10],
    ),
    Row(
        "unresolved-parent-requirement-judged",
        "Shape.swift",
        SWIFT_UNRESOLVED_PARENT,
        "escape-bag/block",
        [2],
    ),
    Row(
        "init-requirement-matches-by-keyword",
        "Shape.swift",
        SWIFT_INIT_REQUIREMENT,
        "escape-bag",
        [6],
    ),
    Row(
        "application-delegate-exempt",
        "AppDelegate.swift",
        SWIFT_DELEGATE_APPLICATION,
        "escape-bag",
        [],
    ),
    Row(
        "delegate-other-method-does-not-block",
        "AppDelegate.swift",
        SWIFT_DELEGATE_OTHER,
        "escape-bag/block",
        [],
    ),
    Row("free-application-flagged", "launch.swift", SWIFT_FREE_APPLICATION, "escape-bag", [1]),
    # Requirements: the requirement is judged, the implementation stays exempt.
    Row("protocol-requirement-arity-flagged", "Wide.swift", WIDE_SWIFT, "arity", [2]),
    Row("protocol-requirement-escape-flagged", "Wide.swift", WIDE_SWIFT, "escape-bag", [2]),
    Row(
        "protocol-implementation-stays-exempt",
        "Wide.swift",
        WIDE_SWIFT,
        "implementation-lines",
        [2, 2],
    ),
    Row("extension-default-of-requirement-arity", "Wide.swift", DEFAULT_SWIFT, "arity", [6]),
    Row("extension-default-of-requirement-escape", "Wide.swift", DEFAULT_SWIFT, "escape-bag", [6]),
    Row("same-signature-on-plain-struct-flagged", "Plain.swift", PLAIN_SWIFT, "arity", [2]),
    # Callbacks, tables and families.
    Row(
        "callback-table-warns", "table.swift", SWIFT_FUNC + "register(handler)\n", "arity/warn", [1]
    ),
    Row(
        "callback-table-does-not-block",
        "table.swift",
        SWIFT_FUNC + "register(handler)\n",
        "arity/block",
        [],
    ),
    Row(
        "array-table-warns",
        "table.swift",
        SWIFT_FUNC + "let table = [handler]\n",
        "arity/warn",
        [1],
    ),
    Row(
        "array-table-does-not-block",
        "table.swift",
        SWIFT_FUNC + "let table = [handler]\n",
        "arity/block",
        [],
    ),
    Row("plain-binding-blocks", "k.swift", SWIFT_FUNC + "let keep = handler\n", "arity/block", [1]),
    Row(
        "functions-in-two-extensions-are-not-one-family",
        "fam.swift",
        SWIFT_TWO_EXTENSIONS,
        "arity/block",
        [3, 6],
    ),
    Row("stub-family-dodge-does-not-block", "mod.swift", FAMILY_STUB, "arity/block", []),
    Row("stub-family-dodge-warns", "mod.swift", FAMILY_STUB, "arity/warn-count", 3),
    Row(
        "out-of-file-conformance-arity-warns",
        "Foo.swift",
        SWIFT_OUT_OF_FILE_CONFORMANCE,
        "arity/warn",
        [2],
    ),
    Row(
        "out-of-file-conformance-arity-does-not-block",
        "Foo.swift",
        SWIFT_OUT_OF_FILE_CONFORMANCE,
        "arity/block",
        [],
    ),
    Row(
        "out-of-file-conformance-escape-warns",
        "Foo.swift",
        SWIFT_OUT_OF_FILE_ESCAPE,
        "escape-bag/warn",
        [2],
    ),
    Row(
        "out-of-file-conformance-escape-does-not-block",
        "Foo.swift",
        SWIFT_OUT_OF_FILE_ESCAPE,
        "escape-bag/block",
        [],
    ),
    Row("bare-extension-still-blocks", "Foo.swift", SWIFT_BARE_WIDE, "arity/block", [2]),
    Row(
        "framework-looking-user-type-warns",
        "AppRouter.swift",
        SWIFT_FRAMEWORK_LOOKALIKE,
        "arity/warn",
        [2],
    ),
    Row(
        "framework-looking-user-type-does-not-block",
        "AppRouter.swift",
        SWIFT_FRAMEWORK_LOOKALIKE,
        "arity/block",
        [],
    ),
    Row(
        "router-member-is-unresolved",
        "Router.swift",
        "class Router: UIRouterBase {\n    func route() {}\n}\n",
        "imposition",
        Imposition.UNRESOLVED,
        member="route",
    ),
    # Members: accessor shape, roles, tier-tag exemption, call depth and single-use helpers.
    Row(
        "inout-argument-is-a-write",
        "C.swift",
        SWIFT_GETTER_CLASS + "    func f() -> Int { bump(&n) + 1 }\n}\n",
        "accessor",
        False,
        member="f",
    ),
    Row(
        "discardable-result-bump-not-accessor",
        "C.swift",
        SWIFT_GETTER_CLASS + "    @discardableResult func bump() -> Int { n += 1; return n }\n}\n",
        "accessor",
        False,
        member="bump",
    ),
    Row(
        "compound-assignment-not-accessor",
        "C.swift",
        SWIFT_GETTER_CLASS + "    func next() -> Int { n += 1 }\n}\n",
        "accessor",
        False,
        member="next",
    ),
    Row(
        "single-return-is-accessor",
        "C.swift",
        SWIFT_GETTER_CLASS + "    func get() -> Int { return n + 1 }\n}\n",
        "accessor",
        True,
        member="get",
    ),
    Row(
        "computed-property-setter-self-is-accessor",
        "C.swift",
        SWIFT_COMPUTED_SETTER.replace("{setter}", "self._x = newValue"),
        "accessor",
        True,
        member="x",
    ),
    Row(
        "computed-property-setter-bare-is-accessor",
        "C.swift",
        SWIFT_COMPUTED_SETTER.replace("{setter}", "_x = newValue"),
        "accessor",
        True,
        member="x",
    ),
    Row(
        "swiftui-body-has-no-tier-tag",
        "V.swift",
        SWIFT_SWIFTUI_BODY,
        "has-tier-tag",
        False,
        config=RULES_ONLY,
    ),
    Row(
        "swiftui-body-is-tier-exempt",
        "V.swift",
        SWIFT_BODY_CALLS_HELPER,
        "tier-exempt",
        True,
        member="body",
    ),
    Row(
        "six-stage-chain-with-implicit-self-write-visible",
        "Pipeline.swift",
        SWIFT_CHAIN_IMPLICIT_SELF,
        "has-call-depth",
        True,
        config=RULES_ONLY,
    ),
    Row(
        "six-stage-chain-with-stored-property-write-visible",
        "Pipeline.swift",
        SWIFT_CHAIN_STORED_PROPERTY,
        "has-call-depth",
        True,
        config=RULES_ONLY,
    ),
    Row(
        "six-stage-chain-with-single-expression-call-visible",
        "Pipeline.swift",
        SWIFT_CHAIN_SINGLE_EXPRESSION,
        "has-call-depth",
        True,
        config=RULES_ONLY,
    ),
    Row(
        "stage-chain-member-one-is-not-accessor",
        "Pipeline.swift",
        SWIFT_STAGE_CHAIN,
        "accessor",
        False,
        member="stageOne",
    ),
    Row(
        "stage-chain-member-two-is-not-accessor",
        "Pipeline.swift",
        SWIFT_STAGE_CHAIN,
        "accessor",
        False,
        member="stageTwo",
    ),
    Row(
        "stage-chain-member-three-is-not-accessor",
        "Pipeline.swift",
        SWIFT_STAGE_CHAIN,
        "accessor",
        False,
        member="stageThree",
    ),
    Row(
        "stage-chain-member-four-is-not-accessor",
        "Pipeline.swift",
        SWIFT_STAGE_CHAIN,
        "accessor",
        False,
        member="stageFour",
    ),
    Row(
        "stage-chain-member-five-is-not-accessor",
        "Pipeline.swift",
        SWIFT_STAGE_CHAIN,
        "accessor",
        False,
        member="stageFive",
    ),
    Row(
        "six-stage-chain-reports-call-depth",
        "Pipeline.swift",
        SWIFT_STAGE_CHAIN,
        "call-depth-present",
        True,
    ),
    Row(
        "real-computed-property-is-accessor",
        "Person.swift",
        SWIFT_GETTERS,
        "accessor",
        True,
        member="name",
    ),
    Row(
        "real-computed-property-label-is-accessor",
        "Person.swift",
        SWIFT_GETTERS,
        "accessor",
        True,
        member="label",
    ),
    Row("real-getters-report-no-call-depth", "Person.swift", SWIFT_GETTERS, "call-depth", []),
    Row(
        "view-count-is-computed-property",
        "Shelf.swift",
        SWIFT_SHELF,
        "role-computed-property",
        True,
        member="count",
    ),
    Row(
        "view-body-is-computed-property",
        "Shelf.swift",
        SWIFT_SHELF,
        "role-computed-property",
        True,
        member="body",
    ),
    Row(
        "view-title-is-not-computed-property",
        "Shelf.swift",
        SWIFT_SHELF,
        "role-computed-property",
        False,
        member="title",
    ),
    Row(
        "view-body-is-ui-element",
        "Shelf.swift",
        SWIFT_SHELF,
        "role-ui-element",
        True,
        member="body",
    ),
    Row(
        "view-badge-is-ui-element",
        "Shelf.swift",
        SWIFT_SHELF,
        "role-ui-element",
        True,
        member="badge",
    ),
    Row(
        "view-count-is-not-ui-element",
        "Shelf.swift",
        SWIFT_SHELF,
        "role-ui-element",
        False,
        member="count",
    ),
    Row(
        "view-title-is-not-ui-element",
        "Shelf.swift",
        SWIFT_SHELF,
        "role-ui-element",
        False,
        member="title",
    ),
    Row(
        "view-body-returns-ui-element",
        "Shelf.swift",
        SWIFT_SHELF,
        "role-returns-ui-element",
        True,
        member="body",
    ),
    Row(
        "view-badge-returns-ui-element",
        "Shelf.swift",
        SWIFT_SHELF,
        "role-returns-ui-element",
        True,
        member="badge",
    ),
    Row(
        "view-count-does-not-return-ui-element",
        "Shelf.swift",
        SWIFT_SHELF,
        "role-returns-ui-element",
        False,
        member="count",
    ),
    Row(
        "view-count-is-receiver-only",
        "Shelf.swift",
        SWIFT_SHELF,
        "role-receiver-only",
        True,
        member="count",
    ),
    Row(
        "view-badge-is-receiver-only",
        "Shelf.swift",
        SWIFT_SHELF,
        "role-receiver-only",
        True,
        member="badge",
    ),
    Row(
        "view-title-is-not-receiver-only",
        "Shelf.swift",
        SWIFT_SHELF,
        "role-receiver-only",
        False,
        member="title",
    ),
    Row(
        "single-use-tiny-still-exempts-ui-helper",
        "Shelf.swift",
        SWIFT_UI_HELPER,
        "single-use-flagged",
        False,
        member="badge",
    ),
    Row(
        "single-use-tiny-flags-plain-helper",
        "Shelf.swift",
        SWIFT_PLAIN_HELPER,
        "single-use-flagged",
        True,
        member="label",
    ),
    # [entry] tags on members.
    Row("untagged-members-clean", "Loader.swift", LOADER, "tier-tag", []),
    Row("tagged-members-clean", "Loader.swift", TAGGED, "tier-tag", []),
    Row(
        "entry-leaf-below-untagged-flagged",
        "Loader.swift",
        LOADER.replace("    func parse", "    // [entry] Parse\n    func parse"),
        "tier-tag",
        Contains(15),
    ),
    Row(
        "contradicting-member-tag-flagged",
        "Loader.swift",
        TAGGED_CONTRADICTION,
        "tier-tag",
        Contains(16),
    ),
    Row(
        "single-member-after-exemptions-needs-no-tag",
        "V.swift",
        SWIFT_VIEW_TIER_TAG,
        "tier-tag",
        [],
    ),
    Row("entry-member-in-test-file-clean", "Tests/LoaderTests.swift", TAGGED, "tier-tag", []),
    # Call depth: other-type calls are not followed, and an exempt start is not reported.
    Row(
        "member-chain-is-counted",
        "Pipeline.swift",
        SWIFT_CALL_DEPTH,
        "call-depth",
        [call_depth_message("run", 4, "run -> load -> parse -> validate -> store")],
    ),
    Row(
        "calls-into-other-types-not-followed",
        "Pipeline.swift",
        SWIFT_CALL_DEPTH_OTHER_TYPE,
        "call-depth",
        [],
    ),
    Row(
        "exempt-start-not-reported",
        "Pipeline.swift",
        SWIFT_CALL_DEPTH_EXEMPT_START,
        "call-depth",
        [],
    ),
    # Duplicate leaves: a requirement's shape is imposed by the protocol.
    Row(
        "encodable-requirement-not-duplicate",
        "Pair.swift",
        f"struct A: Encodable {{\n{FIELDS}{ENCODE}}}\n\n"
        f"struct B: Encodable {{\n{FIELDS}{ENCODE}}}\n",
        "llm-08",
        [],
    ),
    Row(
        "codable-table-entry-exempts-encode-to",
        "Codable.swift",
        f"struct A: Codable {{\n{FIELDS}{ENCODE}}}\n\nstruct B: Codable {{\n{FIELDS}{ENCODE}}}\n",
        "llm-08",
        [],
    ),
    Row(
        "comparable-table-entry-exempts-operator",
        "Comparable.swift",
        f"struct A: Comparable {{\n{VERSION_FIELDS}{COMPARE}}}\n\n"
        f"struct B: Comparable {{\n{VERSION_FIELDS}{COMPARE}}}\n",
        "llm-08",
        [],
    ),
    Row(
        "conformance-on-extension-counts",
        "Extension.swift",
        f"struct A {{\n{FIELDS}}}\n\nextension A: Encodable {{\n{ENCODE}}}\n\n"
        f"struct B: Encodable {{\n{FIELDS}{ENCODE}}}\n",
        "llm-08",
        [],
    ),
    Row(
        "identical-private-helpers-still-flagged",
        "Helpers.swift",
        f"struct A: Encodable {{\n{FIELDS}{HELPER}}}\n\n"
        f"struct B: Encodable {{\n{FIELDS}{HELPER.replace('helper', 'other')}}}\n",
        "llm-08",
        [DUPLICATE_LEAF],
    ),
    Row(
        "encode-on-types-without-conformance-still-flagged",
        "Plain.swift",
        f"struct A {{\n{FIELDS}{ENCODE}}}\n\nstruct B {{\n{FIELDS}{ENCODE}}}\n",
        "llm-08",
        [DUPLICATE_LEAF],
    ),
    Row(
        "unrequired-method-on-conforming-type-still-flagged",
        "Describe.swift",
        f"struct A: Encodable {{\n{FIELDS}{PLAIN_METHOD}}}\n\n"
        f"struct B: Encodable {{\n{FIELDS}{PLAIN_METHOD}}}\n",
        "llm-08",
        [DUPLICATE_LEAF],
    ),
    Row(
        "override-duplicates-still-flagged",
        "Override.swift",
        f"class Base {{\n    func work{HELPER_BODY}}}\n\n"
        f"class Sub: Base {{\n    override func work{HELPER_BODY}}}\n\n"
        f"class Other: Base {{\n    override func work{HELPER_BODY}}}\n",
        "llm-08",
        [(13, "duplicate-leaf"), (24, "duplicate-leaf")],
    ),
    Row(
        "objc-duplicates-still-flagged",
        "Objc.swift",
        f"class Shell {{\n    @objc func tap{HELPER_BODY}}}\n\n"
        f"class Other {{\n    @objc func tap{HELPER_BODY}}}\n",
        "llm-08",
        [(13, "duplicate-leaf")],
    ),
)


class SwiftImpositionTableTests(unittest.TestCase):
    def test_finding_rows(self) -> None:
        check_rows(self, finding_rows(ROWS))

    def test_member_rows(self) -> None:
        check_rows(self, member_rows(ROWS))


if __name__ == "__main__":
    unittest.main()
