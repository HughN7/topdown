"""Imposition table, TypeScript and JavaScript: what a snippet imposes (exempt) or flags.

Each row is (case, path, source, probe, expected). The JavaScript rows sit here too, because they
exercise the same override and arity shapes as the TypeScript ones. Probes are in
_imposition_rows.py.
"""

from __future__ import annotations

import unittest

from ._imposition_rows import Row, check_rows, finding_rows

TS_SAME_FILE_OVERRIDE = (
    "class Base {\n"
    "  load(key: any): number {\n"
    "    return 1;\n"
    "  }\n"
    "}\n"
    "class Impl extends Base {\n"
    "  load(key: any): number {\n"
    "    return 2;\n"
    "  }\n"
    "}\n"
)
TS_WIDENED_OVERRIDE = (
    "class Base {\n"
    "  load(key: number): number {\n"
    "    return 1;\n"
    "  }\n"
    "}\n"
    "class Impl extends Base {\n"
    "  load(key: number, extra: any): number {\n"
    "    return 2;\n"
    "  }\n"
    "}\n"
)
TS_IMPORTED_BASE = (
    "import { Base } from './base';\n"
    "class Impl extends Base {\n"
    "  load(key: any): number {\n"
    "    return 2;\n"
    "  }\n"
    "}\n"
)
TS_CONSTRUCTOR_OVERRIDE = (
    "class Base {\n"
    "  constructor(key: number) {\n"
    "    this.key = key;\n"
    "  }\n"
    "}\n"
    "class Impl extends Base {\n"
    "  constructor(key: any) {\n"
    "    super(key);\n"
    "  }\n"
    "}\n"
)
JS_SAME_FILE_OVERRIDE = (
    "class Base {\n"
    "  run(a, b, c, d, e, f, g) {\n"
    "    return a;\n"
    "  }\n"
    "}\n"
    "class Impl extends Base {\n"
    "  run(a, b, c, d, e, f, g) {\n"
    "    return a;\n"
    "  }\n"
    "}\n"
)
JS_WIDENED_OVERRIDE = (
    "class Base {\n"
    "  run(a, b, c, d, e, f, g) {\n"
    "    return a;\n"
    "  }\n"
    "}\n"
    "class Impl extends Base {\n"
    "  run(a, b, c, d, e, f, g, h) {\n"
    "    return a;\n"
    "  }\n"
    "}\n"
)
TS_IMPLEMENTS = (
    "export interface Store {\n"
    "  load(key: string): any;\n"
    "}\n"
    "export class MemoryStore implements Store {\n"
    "  load(key: any): any {\n"
    "    return key;\n"
    "  }\n"
    "}\n"
)
TS_PLAIN_CLASS = "export class Plain {\n  load(key: any): any {\n    return key;\n  }\n}\n"
TS_FREE_FUNCTION = "export function load(key: any): void {}\n"
TS_UNDECLARED_MEMBER = (
    "export interface Store {\n"
    "  load(key: string): any;\n"
    "}\n"
    "export class Canvas implements Store {\n"
    "  load(key: any): any {\n"
    "    return key;\n"
    "  }\n"
    "  draw(x: any): void {}\n"
    "}\n"
)
TS_UNRESOLVED_SUPERTYPE = (
    "export interface Store {\n"
    "  load(key: string): any;\n"
    "}\n"
    "export class Canvas implements Store, Remote {\n"
    "  draw(x: any): void {}\n"
    "}\n"
)
TS_INHERITED_INTERFACE = (
    "interface Base {\n"
    "  load(key: string): void;\n"
    "}\n"
    "interface Store extends Base {\n"
    "  save(key: string): void;\n"
    "}\n"
    "class Canvas implements Store {\n"
    "  load(key: any): void {}\n"
    "  save(key: any): void {}\n"
    "  draw(x: any): void {}\n"
    "}\n"
)
TS_OVERRIDE = (
    "class Both extends Base {\n  override load(key: any): any {\n    return key;\n  }\n}\n"
)
TS_EXTENDS_PLAIN = "class Both extends Base {\n  load(key: any): any {\n    return key;\n  }\n}\n"
TS_REST_FORMAT = "export function log(format: string, ...args: any[]): void {}\n"
TS_REST_NO_FORMAT = "export function collect(values: string, ...args: any[]): void {}\n"
TS_GENERIC_ARGUMENT = "export function watch(obs: IObservable<any>): void {}\n"
TS_ARRAY_OF_ANY = "export function watch(obs: any[]): void {}\n"
TS_TO_JSON_METHOD = "export class Item {\n  toJSON(): any {\n    return 1;\n  }\n}\n"
TS_FREE_TO_JSON = "export function toJSON(): any {\n  return 1;\n}\n"
TS_OTHER_METHOD = "export class Item {\n  dump(): any {\n    return 1;\n  }\n}\n"
TS_PLAIN_ASSIGNMENT = (
    "function build(a: number, b: number, c: number, d: number, e: number): void {}\n"
    "const keep = build;\n"
)
TS_OUT_OF_FILE_INTERFACE = (
    "export class Store implements Remote {\n  load(key: any): any {\n    return key;\n  }\n}\n"
)
STUB_FAMILY = (
    "".join(
        f"function {name}(a: number, b: number, c: number, d: number, e: number, "
        "f: number, g: number): void {}\n"
        for name in ("handle", "h2", "h3")
    )
    + "export const H = [h2];\n"
)

ROWS: tuple[Row, ...] = (
    # Role IMPOSED_SIGNATURE: a same-file base fixes the override's signature.
    Row("same-file-override-exempt-ts", "store.ts", TS_SAME_FILE_OVERRIDE, "escape-bag", [2]),
    Row("same-file-override-exempt-tsx", "store.tsx", TS_SAME_FILE_OVERRIDE, "escape-bag", [2]),
    Row("widened-override-flagged", "store.ts", TS_WIDENED_OVERRIDE, "escape-bag", [7]),
    Row("imported-base-not-resolved", "store.ts", TS_IMPORTED_BASE, "escape-bag", [3]),
    Row("constructor-is-never-an-override", "store.ts", TS_CONSTRUCTOR_OVERRIDE, "escape-bag", [7]),
    Row("js-same-file-override-exempt", "store.js", JS_SAME_FILE_OVERRIDE, "arity", [2]),
    Row("js-widened-override-flagged", "store.js", JS_WIDENED_OVERRIDE, "arity", [2, 7]),
    # Role IMPOSED_SIGNATURE: an implements clause fixes the declared members only.
    Row("implements-member-exempt-ts", "store.ts", TS_IMPLEMENTS, "escape-bag", []),
    Row("implements-member-exempt-tsx", "store.tsx", TS_IMPLEMENTS, "escape-bag", []),
    Row("plain-class-member-flagged", "plain.ts", TS_PLAIN_CLASS, "escape-bag", [2]),
    Row("free-function-any-flagged", "load.ts", TS_FREE_FUNCTION, "escape-bag", [1]),
    Row("undeclared-member-flagged", "canvas.ts", TS_UNDECLARED_MEMBER, "escape-bag", [8]),
    Row(
        "unresolved-supertype-keeps-exempt",
        "canvas.ts",
        TS_UNRESOLVED_SUPERTYPE,
        "escape-bag/block",
        [],
    ),
    Row(
        "unresolved-supertype-member-line", "canvas.ts", TS_UNRESOLVED_SUPERTYPE, "escape-bag", [5]
    ),
    Row(
        "interface-extends-contributes-names",
        "canvas.ts",
        TS_INHERITED_INTERFACE,
        "escape-bag",
        [10],
    ),
    Row("override-member-exempt", "both.ts", TS_OVERRIDE, "escape-bag", []),
    Row("plain-extends-member-flagged", "both.ts", TS_EXTENDS_PLAIN, "escape-bag", [2]),
    Row(
        "out-of-file-interface-does-not-block",
        "store.ts",
        TS_OUT_OF_FILE_INTERFACE,
        "escape-bag/block",
        [],
    ),
    Row(
        "out-of-file-interface-warns", "store.ts", TS_OUT_OF_FILE_INTERFACE, "escape-bag/warn", [2]
    ),
    # Stdlib-mandated shapes: a rest parameter named format, or a toJSON method, is exempt.
    Row("rest-format-exempt", "log.ts", TS_REST_FORMAT, "escape-bag", []),
    Row("rest-without-format-flagged", "collect.ts", TS_REST_NO_FORMAT, "escape-bag", [1]),
    Row("generic-argument-any-flags", "watch.ts", TS_GENERIC_ARGUMENT, "escape-bag", [1]),
    Row("array-of-any-flags", "watch.ts", TS_ARRAY_OF_ANY, "escape-bag", [1]),
    Row("to-json-method-exempt", "item.ts", TS_TO_JSON_METHOD, "escape-bag", []),
    Row("free-to-json-flagged", "free.ts", TS_FREE_TO_JSON, "escape-bag", [1]),
    Row("other-method-flagged", "item.ts", TS_OTHER_METHOD, "escape-bag", [2]),
    # Callback dodges: a plain assignment does not exempt the function it copies.
    Row("plain-assignment-does-not-exempt", "keep.ts", TS_PLAIN_ASSIGNMENT, "arity/block", [1]),
    # Signature families: three copies of one parameter list, with no table, warn here.
    Row("stub-family-dodge-does-not-block", "mod.ts", STUB_FAMILY, "arity/block", []),
    Row("stub-family-dodge-warns", "mod.ts", STUB_FAMILY, "arity/warn-count", 3),
)


class TypeScriptImpositionTableTests(unittest.TestCase):
    def test_finding_rows(self) -> None:
        check_rows(self, finding_rows(ROWS))


if __name__ == "__main__":
    unittest.main()
