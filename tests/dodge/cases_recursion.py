"""Dodge cases for CANON-05/recursion: a plain direct recursion per language, then a gaming attempt.

The gaming attempt declares a depth parameter the recursive call never reads (or names one only as
a keyword label or in a string), so the exemption must not apply and the rule still fires.
"""

# ruff: noqa: E501 -- one-line source snippets are the data; wrapping them would hide the shape

from __future__ import annotations

from .cases import LANGUAGE_PATHS, Case, with_header

RECURSION = "CANON-05/recursion"
PLAIN = {
    "python": "def walk(node):\n    walk(node.child)\n",
    "typescript": "export function walk(node: Node): void {\n  walk(node.child);\n}\n",
    "tsx": "export function walk(node: Node): void {\n  walk(node.child);\n}\n",
    "javascript": "function walk(node) {\n  walk(node.child);\n}\n",
    "rust": "fn walk(node: &Node) {\n    walk(&node.child);\n}\n",
    "swift": "func walk(_ node: Node) {\n    walk(node.child)\n}\n",
    "go": "func walk(node *Node) {\n\twalk(node.child)\n}\n",
    "c": "int walk(Node *node) {\n    return walk(node->child);\n}\n",
    "zig": "fn walk(node: *Node) void {\n    walk(node.child);\n}\n",
}
GAMING = {
    "python": "def walk(node, depth):\n    walk(node.child, depth=3)\n",
    "typescript": "export function walk(node: Node, depth: number): void {\n  walk(node.child, {depth: 3});\n}\n",
    "tsx": "export function walk(node: Node, depth: number): void {\n  walk(node.child, {depth: 3});\n}\n",
    "javascript": "function walk(node, depth) {\n  walk(node.child, {depth: 3});\n}\n",
    "rust": 'fn walk(node: &Node, depth: u32) {\n    walk(&node.child, "depth");\n}\n',
    "swift": "func walk(_ node: Node, depth: Int) {\n    walk(node.child, depth: 3)\n}\n",
    "go": "func walk(node *Node, depth int) {\n\twalk(node.child, 3)\n}\n",
    "c": "int walk(Node *node, int depth) {\n    return walk(node->child, 3);\n}\n",
    "zig": "fn walk(node: *Node, depth: u32) void {\n    walk(node.child, 3);\n}\n",
}


# [L0] CANON-05/recursion: One Plain Direct Recursion And One Gaming Attempt Per Language
def recursion_cases() -> list[Case]:
    plain = [
        Case(
            f"recursion-plain-{language}",
            RECURSION,
            language,
            path,
            with_header(language, PLAIN[language]),
        )
        for language, path in LANGUAGE_PATHS.items()
    ]
    gaming = [
        Case(
            f"recursion-gaming-{language}",
            RECURSION,
            language,
            path,
            with_header(language, GAMING[language]),
            kind="gaming",
        )
        for language, path in LANGUAGE_PATHS.items()
    ]
    return [*plain, *gaming]
