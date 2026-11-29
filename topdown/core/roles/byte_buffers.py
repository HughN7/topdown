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
_QUALIFIERS = re.compile(r"\b(?:const|mut)\b|[\s&*?!]")


# [L3] Whether One Declared Type Text Spells A Byte Buffer (None Or Any Other Type: False)
def is_byte_buffer_type(declared: str | None) -> bool:
    if declared is None:
        return False
    return _QUALIFIERS.sub("", declared.lstrip(": ")).lower() in BYTE_BUFFER_TYPES
