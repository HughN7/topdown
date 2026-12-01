"""Imposition table, Go: what a snippet imposes (exempt) or flags, one row per case.

Each row is (case, path, source, probe, expected). Probes are listed in _imposition_rows.py.
"""

from __future__ import annotations

import unittest

from ._imposition_rows import Row, check_rows, finding_rows

GO_LINKNAME_WITH_DOC = (
    "package x\n\n"
    "// transport is documented.\n"
    "//\n"
    "//go:linkname transport net/http.transport\n"
    "func transport(t *T) any {\n"
    "\treturn t\n"
    "}\n"
)
GO_PLAIN_COMMENT = (
    "package x\n\n// transport is documented.\nfunc transport(t *T) any {\n\treturn t\n}\n"
)
GO_PRINTF_LOGGER = "package x\n\nfunc logf(r int, format string, args ...any) {}\n"
GO_NON_FORMAT_VARIADIC = "package x\n\nfunc collect(values string, args ...any) {}\n"
GO_AS_METHOD = "package x\n\ntype E struct{}\n\nfunc (e E) As(target any) bool { return true }\n"
GO_FREE_AS = "package x\n\nfunc As(target any) bool { return true }\n"
GO_OTHER_METHOD = (
    "package x\n\ntype E struct{}\n\nfunc (e E) Lookup(target any) bool { return true }\n"
)
GO_STUB_FAMILY = (
    "package mod\n\n"
    + "".join(f"func {name}(a, b, c, d, e, f, g int) {{}}\n" for name in ("handle", "h2", "h3"))
    + "var t = []func(int, int, int, int, int, int, int){h2}\n"
)

ROWS: tuple[Row, ...] = (
    # Role IMPOSED_SIGNATURE: a go:linkname directive above the doc comment fixes the signature.
    Row(
        "linkname-directive-above-doc-exempt",
        "transport.go",
        GO_LINKNAME_WITH_DOC,
        "escape-bag",
        [],
    ),
    Row("plain-comment-flagged", "transport.go", GO_PLAIN_COMMENT, "escape-bag", [4]),
    # Stdlib-mandated shapes: a printf-style variadic, or an errors.As method, is exempt.
    Row("printf-variadic-exempt", "logger.go", GO_PRINTF_LOGGER, "escape-bag", []),
    Row("non-format-variadic-flagged", "collect.go", GO_NON_FORMAT_VARIADIC, "escape-bag", [3]),
    Row("as-method-exempt", "errors.go", GO_AS_METHOD, "escape-bag", []),
    Row("free-as-function-flagged", "free.go", GO_FREE_AS, "escape-bag", [3]),
    Row("other-method-flagged", "other.go", GO_OTHER_METHOD, "escape-bag", [5]),
    # Signature families: three copies of one parameter list, without a table, all block.
    Row("stub-family-dodge-does-not-block", "mod.go", GO_STUB_FAMILY, "arity/block", []),
    Row("stub-family-dodge-warns", "mod.go", GO_STUB_FAMILY, "arity/warn-count", 3),
)


class GoImpositionTableTests(unittest.TestCase):
    def test_finding_rows(self) -> None:
        check_rows(self, finding_rows(ROWS))


if __name__ == "__main__":
    unittest.main()
