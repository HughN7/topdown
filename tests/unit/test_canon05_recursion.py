"""CANON-05/recursion: direct and mutual recursion flagged in every language; a depth or limit
parameter read by the recursive call, an iterative walk, test files and test items are exempt."""

# ruff: noqa: E501 -- one-line source snippets are the data; wrapping them would hide the shape

from __future__ import annotations

import unittest
from typing import NamedTuple

from tests.unit._oracle import check_source

RECURSION = ("CANON-05", "recursion")
MESSAGE = (
    "recursion: prefer a loop with an explicit stack; a depth/limit parameter documents the bound"
)


class Shapes(NamedTuple):
    """One snippet per shape; `direct_line` and `mutual_lines` are the declaration lines flagged."""

    path: str
    direct: str
    direct_line: int
    mutual: str
    mutual_lines: tuple[int, int]
    bounded: str
    iterative: str


SHAPES: dict[str, Shapes] = {
    "python": Shapes(
        "mod.py",
        "def walk(node):\n    if node.child:\n        walk(node.child)\n",
        1,
        "def ping(node):\n    pong(node)\n\n\ndef pong(node):\n    ping(node)\n",
        (1, 5),
        "def walk(node, depth):\n    if depth > 0:\n        walk(node.child, depth - 1)\n",
        "def walk(node):\n    stack = [node]\n    while stack:\n        stack.pop()\n",
    ),
    "typescript": Shapes(
        "mod.ts",
        "export function walk(node: Node): void {\n  if (node.child) {\n    walk(node.child);\n  }\n}\n",
        1,
        "export function ping(node: Node): void {\n  pong(node);\n}\n\nexport function pong(node: Node): void {\n  ping(node);\n}\n",
        (1, 5),
        "export function walk(node: Node, depth: number): void {\n  if (depth > 0) {\n    walk(node.child, depth - 1);\n  }\n}\n",
        "export function walk(node: Node): void {\n  const stack: Node[] = [node];\n  while (stack.length > 0) {\n    stack.pop();\n  }\n}\n",
    ),
    "tsx": Shapes(
        "mod.tsx",
        "export function walk(node: Node): void {\n  if (node.child) {\n    walk(node.child);\n  }\n}\n",
        1,
        "export function ping(node: Node): void {\n  pong(node);\n}\n\nexport function pong(node: Node): void {\n  ping(node);\n}\n",
        (1, 5),
        "export function walk(node: Node, depth: number): void {\n  if (depth > 0) {\n    walk(node.child, depth - 1);\n  }\n}\n",
        "export function walk(node: Node): void {\n  const stack: Node[] = [node];\n  while (stack.length > 0) {\n    stack.pop();\n  }\n}\n",
    ),
    "javascript": Shapes(
        "mod.js",
        "function walk(node) {\n  if (node.child) {\n    walk(node.child);\n  }\n}\n",
        1,
        "function ping(node) {\n  pong(node);\n}\n\nfunction pong(node) {\n  ping(node);\n}\n",
        (1, 5),
        "function walk(node, depth) {\n  if (depth > 0) {\n    walk(node.child, depth - 1);\n  }\n}\n",
        "function walk(node) {\n  const stack = [node];\n  while (stack.length > 0) {\n    stack.pop();\n  }\n}\n",
    ),
    "rust": Shapes(
        "mod.rs",
        "fn walk(node: &Node) {\n    if let Some(child) = &node.child {\n        walk(child);\n    }\n}\n",
        1,
        "fn ping(node: &Node) {\n    pong(node);\n}\n\nfn pong(node: &Node) {\n    ping(node);\n}\n",
        (1, 5),
        "fn walk(node: &Node, depth: u32) {\n    if depth > 0 {\n        walk(&node.child, depth - 1);\n    }\n}\n",
        "fn walk(node: &Node) {\n    let mut stack = vec![node];\n    while let Some(current) = stack.pop() {\n        stack.push(&current.child);\n    }\n}\n",
    ),
    "swift": Shapes(
        "mod.swift",
        "func walk(_ node: Node) {\n    if let child = node.child {\n        walk(child)\n    }\n}\n",
        1,
        "func ping(_ node: Node) {\n    pong(node)\n}\n\nfunc pong(_ node: Node) {\n    ping(node)\n}\n",
        (1, 5),
        "func walk(_ node: Node, depth: Int) {\n    if depth > 0 {\n        walk(node.child, depth: depth - 1)\n    }\n}\n",
        "func walk(_ node: Node) {\n    var stack = [node]\n    while let current = stack.popLast() {\n        stack.append(current.child)\n    }\n}\n",
    ),
    "go": Shapes(
        "mod.go",
        "package mod\n\nfunc walk(node *Node) {\n\tif node.child != nil {\n\t\twalk(node.child)\n\t}\n}\n",
        3,
        "package mod\n\nfunc ping(node *Node) {\n\tpong(node)\n}\n\nfunc pong(node *Node) {\n\tping(node)\n}\n",
        (3, 7),
        "package mod\n\nfunc walk(node *Node, depth int) {\n\tif depth > 0 {\n\t\twalk(node.child, depth-1)\n\t}\n}\n",
        "package mod\n\nfunc walk(node *Node) {\n\tstack := []*Node{node}\n\tfor len(stack) > 0 {\n\t\tstack = stack[:len(stack)-1]\n\t}\n}\n",
    ),
    "c": Shapes(
        "mod.c",
        "int walk(Node *node) {\n    if (node->child) {\n        walk(node->child);\n    }\n    return 0;\n}\n",
        1,
        "int ping(Node *node) {\n    return pong(node);\n}\n\nint pong(Node *node) {\n    return ping(node);\n}\n",
        (1, 5),
        "int walk(Node *node, int depth) {\n    if (depth > 0) {\n        return walk(node->child, depth - 1);\n    }\n    return 0;\n}\n",
        "int walk(Node *node) {\n    int count = 0;\n    while (node) {\n        node = node->child;\n        count++;\n    }\n    return count;\n}\n",
    ),
    "zig": Shapes(
        "mod.zig",
        "fn walk(node: *Node) void {\n    if (node.child) |child| {\n        walk(child);\n    }\n}\n",
        1,
        "fn ping(node: *Node) void {\n    pong(node);\n}\n\nfn pong(node: *Node) void {\n    ping(node);\n}\n",
        (1, 5),
        "fn walk(node: *Node, depth: u32) void {\n    if (depth > 0) {\n        walk(node.child, depth - 1);\n    }\n}\n",
        "fn walk(node: *Node) void {\n    var current = node;\n    while (current.child) |child| {\n        current = child;\n    }\n}\n",
    ),
}


# [L0] Lines And Messages Of The CANON-05/recursion Findings In One Source
def recursion_findings(source: str, path: str) -> list[tuple[int, str]]:
    found = check_source(source, path)
    return sorted(
        (entry.line, entry.message) for entry in found if (entry.rule, entry.category) == RECURSION
    )


class RecursionPerLanguageTests(unittest.TestCase):
    def test_direct_recursion_is_flagged(self) -> None:
        for language, shapes in SHAPES.items():
            with self.subTest(language=language):
                findings = recursion_findings(shapes.direct, shapes.path)
                self.assertEqual(findings, [(shapes.direct_line, MESSAGE)])

    def test_mutual_recursion_is_flagged_at_both_declarations(self) -> None:
        for language, shapes in SHAPES.items():
            with self.subTest(language=language):
                lines = [line for line, _message in recursion_findings(shapes.mutual, shapes.path)]
                self.assertEqual(lines, list(shapes.mutual_lines))

    def test_depth_parameter_read_by_the_recursive_call_is_exempt(self) -> None:
        for language, shapes in SHAPES.items():
            with self.subTest(language=language):
                self.assertEqual(recursion_findings(shapes.bounded, shapes.path), [])

    def test_iterative_walk_is_not_flagged(self) -> None:
        for language, shapes in SHAPES.items():
            with self.subTest(language=language):
                self.assertEqual(recursion_findings(shapes.iterative, shapes.path), [])


class RecursionExemptionTests(unittest.TestCase):
    def test_a_call_to_a_non_recursive_helper_is_not_a_cycle(self) -> None:
        source = "def outer(node):\n    inner(node)\n\n\ndef inner(node):\n    return node\n"
        self.assertEqual(recursion_findings(source, "mod.py"), [])

    def test_test_file_is_exempt(self) -> None:
        source = SHAPES["python"].direct
        self.assertEqual(recursion_findings(source, "test_walk.py"), [])
        self.assertEqual(len(recursion_findings(source, "walk.py")), 1)

    def test_rust_test_item_is_exempt(self) -> None:
        source = "#[test]\nfn walks() {\n    walks();\n}\n"
        self.assertEqual(recursion_findings(source, "mod.rs"), [])
        self.assertEqual(len(recursion_findings(source.replace("#[test]\n", ""), "mod.rs")), 1)

    def test_camel_case_depth_name_is_exempt(self) -> None:
        source = "package mod\n\nfunc walk(node *Node, maxDepth int) {\n\twalk(node.child, maxDepth-1)\n}\n"
        self.assertEqual(recursion_findings(source, "mod.go"), [])

    def test_depth_name_the_recursive_call_does_not_read_is_flagged(self) -> None:
        source = "def walk(node, depth):\n    walk(node.child)\n"
        self.assertEqual(len(recursion_findings(source, "mod.py")), 1)


PASS_THROUGH = {
    "mod.py": "def walk(node, depth):\n    walk(node.child, depth)\n",
    "mod.ts": "function walk(node: Node, depth: number): void {\n  walk(node.child, depth);\n}\n",
    "mod.rs": "fn walk(node: &Node, depth: u32) {\n    walk(&node.child, depth);\n}\n",
    "mod.swift": "func walk(_ node: Node, depth: Int) {\n    walk(node.child, depth: depth)\n}\n",
    "mod.go": "package mod\n\nfunc walk(node *Node, depth int) {\n\twalk(node.child, depth)\n}\n",
    "mod.c": "int walk(Node *node, int depth) {\n    return walk(node->child, depth);\n}\n",
    "mod.zig": "fn walk(node: *Node, depth: u32) void {\n    walk(node.child, depth);\n}\n",
}
COMPARED = {
    "mod.py": "def walk(node, depth):\n    if depth >= 3:\n        return\n    walk(node.child, depth)\n",
    "mod.ts": "function walk(node: Node, depth: number): void {\n  if (depth >= 3) {\n    return;\n  }\n  walk(node.child, depth);\n}\n",
    "mod.rs": "fn walk(node: &Node, depth: u32) {\n    if depth >= 3 {\n        return;\n    }\n    walk(&node.child, depth);\n}\n",
    "mod.swift": "func walk(_ node: Node, depth: Int) {\n    if depth >= 3 { return }\n    walk(node.child, depth: depth)\n}\n",
    "mod.go": "package mod\n\nfunc walk(node *Node, depth int) {\n\tif depth >= 3 {\n\t\treturn\n\t}\n\twalk(node.child, depth)\n}\n",
    "mod.c": "int walk(Node *node, int depth) {\n    if (depth >= 3) {\n        return 0;\n    }\n    return walk(node->child, depth);\n}\n",
    "mod.zig": "fn walk(node: *Node, depth: u32) void {\n    if (depth >= 3) {\n        return;\n    }\n    walk(node.child, depth);\n}\n",
}


class DepthEnforcementTests(unittest.TestCase):
    def test_plain_pass_through_of_the_depth_name_stays_flagged(self) -> None:
        for path, source in PASS_THROUGH.items():
            with self.subTest(path=path):
                self.assertEqual(len(recursion_findings(source, path)), 1)

    def test_comparing_the_depth_name_in_a_condition_silences(self) -> None:
        for path, source in COMPARED.items():
            with self.subTest(path=path):
                self.assertEqual(recursion_findings(source, path), [])

    def test_arithmetic_on_a_limit_name_silences(self) -> None:
        source = "def walk(node, remaining, n):\n    walk(node.child, remaining - n, n)\n"
        self.assertEqual(recursion_findings(source, "mod.py"), [])
        source = "def walk(node, depth):\n    walk(node.child, depth + 1)\n"
        self.assertEqual(recursion_findings(source, "mod.py"), [])


METHODS = {
    "mod.py": "class A:\n    def walk(self, node):\n        self.walk(node.child)\n",
    "mod.ts": "class A {\n  walk(node: Node): void {\n    this.walk(node.child);\n  }\n}\n",
    "mod.js": "class A {\n  walk(node) {\n    this.walk(node.child);\n  }\n}\n",
    "mod.rs": "impl A {\n    fn walk(&self, node: &Node) {\n        self.walk(&node.child);\n    }\n}\n",
    "self.rs": "impl A {\n    fn walk(node: &Node) {\n        Self::walk(&node.child);\n    }\n}\n",
    "mod.swift": "struct A {\n    func walk(_ node: Node) {\n        self.walk(node.child)\n    }\n}\n",
    "bare.swift": "extension A {\n    func walk(_ node: Node) {\n        walk(node.child)\n    }\n}\n",
}


class MethodRecursionTests(unittest.TestCase):
    def test_a_method_calling_itself_through_its_type_is_flagged(self) -> None:
        for path, source in METHODS.items():
            with self.subTest(path=path):
                self.assertEqual([ln for ln, _m in recursion_findings(source, path)], [2])

    def test_a_call_between_same_name_overloads_is_not_recursion(self) -> None:
        source = "struct A {\n    func scale(_ v: Int) -> Int {\n        return v\n    }\n\n    func scale(_ v: Int, by f: Int) -> Int {\n        return scale(v) * f\n    }\n}\n"
        self.assertEqual(recursion_findings(source, "mod.swift"), [])

    def test_python_bare_name_in_a_method_is_the_module_function(self) -> None:
        source = "class A:\n    def walk(self, node):\n        walk(node.child)\n"
        self.assertEqual(recursion_findings(source, "mod.py"), [])

    def test_a_method_calling_a_sibling_method_is_not_recursion(self) -> None:
        source = "class A:\n    def walk(self, node):\n        self.visit(node)\n"
        self.assertEqual(recursion_findings(source, "mod.py"), [])

    def test_method_with_a_compared_depth_is_exempt(self) -> None:
        source = "class A:\n    def walk(self, node, depth):\n        if depth > 3:\n            return\n        self.walk(node, depth)\n"
        self.assertEqual(recursion_findings(source, "mod.py"), [])


if __name__ == "__main__":
    unittest.main()


# [L0] Lines Of CANON-05/recursion Findings
def recursion_lines(source: str, path: str) -> list[int]:
    return [line for line, _message in recursion_findings(source, path)]


SILGEN = (
    '@_silgen_name("CoreDockGetAutoHideEnabled")\nfunc CoreDockGetAutoHideEnabled() -> Bool\n\n'
)


class PartialTreeTests(unittest.TestCase):
    """tree-sitter-swift cannot parse a bodiless `func`; the partial tree is never recursion."""

    # [L1] A Bodiless Declaration Followed By A Caller Is Not Recursion
    def test_silgen_declaration_is_not_recursion(self) -> None:
        source = SILGEN + "func enabled() -> Bool {\n    return CoreDockGetAutoHideEnabled()\n}\n"
        self.assertEqual(recursion_lines(source, "Sources/App/Dock.swift"), [])

    # [L1] A Member Call After The Declaration Is Not Recursion
    def test_silgen_then_member_call_is_not_recursion(self) -> None:
        source = (
            SILGEN
            + "class Dock {\n    static var autoHideEnabled: Bool {\n"
            + "        get { return CoreDockGetAutoHideEnabled() }\n    }\n}\n"
        )
        self.assertEqual(recursion_lines(source, "Sources/App/Dock.swift"), [])

    # [L1] Real Recursion Before The Declaration Is Still Flagged
    def test_clean_recursion_before_the_declaration_still_flags(self) -> None:
        source = (
            "func walk(node: Node) -> Int {\n    return walk(node: node.next)\n}\n\n"
            + SILGEN
            + "func enabled() -> Bool {\n    return CoreDockGetAutoHideEnabled()\n}\n"
        )
        self.assertEqual(recursion_lines(source, "Sources/App/Dock.swift"), [1])


class SwiftOperandRecursionTests(unittest.TestCase):
    """tree-sitter-swift hangs a call suffix on the whole `a * f` chain; the callee is its tail."""

    # [L1] A Call As The Right Operand Of A Binary Expression Is Still A Call Of Its Name
    def test_direct_recursion_inside_an_expression_is_flagged(self) -> None:
        sources = (
            "func fact(_ count: Int) -> Int { count <= 1 ? 1 : count * fact(count - 1) }\n",
            "func fact(_ count: Int) -> Int {\n    return count * fact(count - 1)\n}\n",
            "func total(_ count: Int) -> Int {\n    return 1 + -total(count)\n}\n",
        )
        for source in sources:
            with self.subTest(source=source):
                self.assertEqual(recursion_lines(source, "Sources/Math.swift"), [1])

    # [L1] A Method Calling Itself Through `self` Inside An Expression Is Flagged
    def test_method_self_call_inside_an_expression_is_flagged(self) -> None:
        source = (
            "struct Tree {\n    func walk(_ node: Node) -> Int {\n"
            "        return 1 + self.walk(node.next)\n    }\n}\n"
        )
        self.assertEqual(recursion_lines(source, "Sources/Tree.swift"), [2])

    # [L1] An Enforced Depth Parameter Still Silences The Function
    def test_enforced_depth_inside_an_expression_stays_silent(self) -> None:
        source = (
            "func walk(_ node: Node, depth: Int) -> Int {\n"
            "    return 1 + walk(node.next, depth: depth - 1)\n}\n"
        )
        self.assertEqual(recursion_lines(source, "Sources/Tree.swift"), [])

    # [L1] Nil-Coalescing And Prefix Operands Hide No Recursive Call
    def test_nil_coalescing_and_prefix_recursion_is_flagged(self) -> None:
        for expression in ("cached ?? total(count)", "-total(count)", "ok && total(count) > 0"):
            with self.subTest(expression=expression):
                source = (
                    "func total(_ count: Int, cached: Int?, ok: Bool) -> Int {\n"
                    f"    return {expression}\n}}\n"
                )
                self.assertEqual(recursion_lines(source, "Sources/Math.swift"), [1])

    # [L1] Mutual Recursion Through An Operator Operand Is Found
    def test_mutual_recursion_through_an_operator_is_flagged(self) -> None:
        source = (
            "func first(_ count: Int) -> Int {\n    return count * second(count)\n}\n\n"
            "func second(_ count: Int) -> Int {\n    return first(count)\n}\n"
        )
        self.assertEqual(recursion_lines(source, "Sources/Math.swift"), [1, 5])

    # [L1] An Implicit-Member Call (`.init(...)`, `.placeholder()`) Is Never A Self-Call
    def test_implicit_member_call_is_not_a_self_call(self) -> None:
        sources = {
            "init": "struct W {\n    var links: [Int]\n    init(cards: [Int]) { links = .init(repeating: 0, count: 2) }\n}\n",
            "placeholder": "struct W {\n    func placeholder() -> Item { pick(.placeholder()) }\n}\n",
            "doubleTap": "struct W {\n    func doubleTap(_ r: Int) { run(.doubleTap(r)) }\n}\n",
        }
        for name, source in sources.items():
            with self.subTest(name=name):
                self.assertEqual(recursion_lines(source, "Sources/Widget.swift"), [])

    # [L1] A Real Self-Call, Also Under A Real Prefix Operator, Stays Flagged
    def test_real_self_call_and_prefix_operator_self_call_stay_flagged(self) -> None:
        walk = "func walk(_ n: Int) -> Int { n == 0 ? 0 : walk(n - 1) }\n"
        neg = "func neg(_ n: Int) -> Int { n == 0 ? 0 : -neg(n - 1) }\n"
        self.assertEqual(recursion_lines(walk, "Sources/Math.swift"), [1])
        self.assertEqual(recursion_lines(neg, "Sources/Math.swift"), [1])
