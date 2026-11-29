"""BYTE_BUFFER role: byte-buffer type spellings that exempt the vague noun `data` (LLM-03).

A binding named `data` whose declared type is a byte buffer names what it holds, so the noun is
accurate. The spellings below are per-grammar data; the rule asks only is_byte_buffer_type. A
spelling is compared after removing a leading `:`, whitespace, `&`, `*`, `?`, `!` and the `const`
and `mut` qualifiers, lower-cased.
"""

from __future__ import annotations

import re

# Vague nouns a byte-buffer declared type exempts (`data: []const u8`)
BYTE_BUFFER_NOUNS: frozenset[str] = frozenset({"data"})

# Canonical spellings: Zig `[]u8`, Go `[]byte`/`[]uint8`, Rust `[u8]`/`Vec<u8>`, Swift `[UInt8]`
# and `Data`, Node `Buffer`/`Uint8Array`, Python `bytes`/`bytearray`
BYTE_BUFFER_TYPES: frozenset[str] = frozenset(
    {
        "[]u8",
        "[]byte",
        "[]uint8",
        "[u8]",
        "[uint8]",
        "vec<u8>",
        "data",
        "buffer",
        "uint8array",
        "bytes",
        "bytearray",
    }
)
# C byte element spellings: a buffer only behind a pointer or an array (`uint8_t *p`, `char p[]`),
# never as a scalar (a bare `u8 n` is a number, not a buffer)
C_BYTE_ELEMENTS: frozenset[str] = frozenset({"u8", "uint8_t", "unsignedchar", "char"})
# Zig fixed-size byte array (`[16]u8`); slices (`[]u8`) are listed in BYTE_BUFFER_TYPES
FIXED_BYTE_ARRAY = re.compile(r"\[[^\]]*\]u8")
_QUALIFIERS = re.compile(r"\b(?:const|mut)\b|[\s&*?!]")


# [L3] Whether A Declared Type Spells A Byte Buffer (`indirect`: a pointer or array binding,
# which makes a C byte element a buffer)
def is_byte_buffer_type(declared: str | None, *, indirect: bool = False) -> bool:
    if declared is None:
        return False
    text = _QUALIFIERS.sub("", declared.lstrip(": ")).lower()
    if text in BYTE_BUFFER_TYPES or FIXED_BYTE_ARRAY.fullmatch(text) is not None:
        return True
    return indirect and text in C_BYTE_ELEMENTS
