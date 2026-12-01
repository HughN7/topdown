"""Generators for the size-bound fuzz tests: huge files and dense call graphs."""

from __future__ import annotations

from typing import NamedTuple


class Shape(NamedTuple):
    """How to write one small function: a header, a filler statement, a call, and a footer."""

    header: str
    filler: str
    call: str
    footer: str
    preamble: str = ""


SHAPES = {
    ".py": Shape(
        "def fn_{n}(a, b):\n", "    v{i} = a + {i}\n", "    fn_{m}(a, b)\n", "    return a\n"
    ),
    ".ts": Shape(
        "export function fn_{n}(a: number, b: number): number {{\n",
        "  const v{i} = a + {i};\n",
        "  fn_{m}(a, b);\n",
        "  return a;\n}\n",
    ),
    ".rs": Shape(
        "fn fn_{n}(a: i32, b: i32) -> i32 {{\n",
        "    let v{i} = a + {i};\n",
        "    fn_{m}(a, b);\n",
        "    a\n}\n",
    ),
    ".swift": Shape(
        "func fn_{n}(_ a: Int, _ b: Int) -> Int {{\n",
        "    let v{i} = a + {i}\n",
        "    _ = fn_{m}(a, b)\n",
        "    return a\n}\n",
    ),
    ".go": Shape(
        "func fn_{n}(a int, b int) int {{\n",
        "\tv{i} := a + {i}\n\t_ = v{i}\n",
        "\tfn_{m}(a, b)\n",
        "\treturn a\n}\n",
        "package main\n\n",
    ),
    ".c": Shape(
        "int fn_{n}(int a, int b) {{\n",
        "  int v{i} = a + {i};\n",
        "  fn_{m}(a, b);\n",
        "  return a;\n}\n",
    ),
    ".zig": Shape(
        "fn fn_{n}(a: i32, b: i32) i32 {{\n",
        "    const v{i} = a + {i};\n    _ = v{i};\n",
        "    _ = fn_{m}(a, b);\n",
        "    return a;\n}\n",
    ),
}


# [L0] One Function Of `shape` With `body` Filler Statements And Calls To `callees`
def one_function(shape: Shape, number: int, body: int, callees: list[int]) -> str:
    fill = "".join(shape.filler.format(i=index) for index in range(body))
    calls = "".join(shape.call.format(m=callee) for callee in callees)
    return shape.header.format(n=number) + fill + calls + shape.footer


# [L1] Source Text Of About `target_lines` Lines Of Functions With `body` Filler Statements Each
def big_file(suffix: str, target_lines: int, body: int = 90) -> str:
    shape = SHAPES[suffix]
    sample = one_function(shape, 0, body, [])
    count = max(1, target_lines // len(sample.splitlines()) + 1)
    chunks = [one_function(shape, number, body, []) for number in range(count)]
    return shape.preamble + "\n".join(chunks)


# [L1] `count` Functions Where Function N Calls The Next `fan_out` Functions (An Acyclic Graph)
def dense_call_graph(suffix: str, count: int, fan_out: int) -> str:
    shape = SHAPES[suffix]
    chunks = []
    for number in range(count):
        callees = list(range(number + 1, min(count, number + 1 + fan_out)))
        chunks.append(one_function(shape, number, 0, callees))
    return shape.preamble + "\n".join(chunks)


# [L1] `count` Two-Line-Body Functions With No Calls (Many Functions, Few Lines Each)
def tiny_functions(suffix: str, count: int) -> str:
    shape = SHAPES[suffix]
    return shape.preamble + "\n".join(one_function(shape, number, 0, []) for number in range(count))
