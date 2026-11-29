"""Dodge cases for CANON-07/edit-narration: a standalone narration comment, then a trailing one."""

# ruff: noqa: E501 -- one-line source snippets are the data; wrapping them would hide the shape

from __future__ import annotations

from .cases import LANGUAGE_PATHS, Case, with_header

EDIT_NARRATION = "CANON-07/edit-narration"
# A narration comment on its own line above the function: the plain violation.
PLAIN_SOURCE = {
    "python": "# now uses the cache\ndef lookup(alpha):\n    return alpha\n",
    "typescript": "// now uses the cache\nexport function lookup(alpha: number): number {\n  return alpha;\n}\n",
    "tsx": "// now uses the cache\nexport function lookup(alpha: number): number {\n  return alpha;\n}\n",
    "javascript": "// now uses the cache\nexport function lookup(alpha) {\n  return alpha;\n}\n",
    "swift": "// now uses the cache\nfunc lookup(alpha: Int) -> Int {\n    return alpha\n}\n",
    "rust": "// now uses the cache\npub fn lookup(alpha: i32) -> i32 {\n    alpha\n}\n",
    "go": "// now uses the cache\nfunc lookup(alpha int) int {\n\treturn alpha\n}\n",
    "c": "// now uses the cache\nint lookup(int alpha) {\n    return alpha;\n}\n",
    "zig": "// now uses the cache\npub fn lookup(alpha: i32) i32 {\n    return alpha;\n}\n",
}
# The same narration as a trailing comment after code, which a whole-line scan would miss.
TRAILING_SOURCE = {
    "python": "def lookup(alpha):\n    return alpha  # now uses the cache\n",
    "typescript": "export function lookup(alpha: number): number {\n  return alpha; // now uses the cache\n}\n",
    "tsx": "export function lookup(alpha: number): number {\n  return alpha; // now uses the cache\n}\n",
    "javascript": "export function lookup(alpha) {\n  return alpha; // now uses the cache\n}\n",
    "swift": "func lookup(alpha: Int) -> Int {\n    return alpha // now uses the cache\n}\n",
    "rust": "pub fn lookup(alpha: i32) -> i32 {\n    alpha // now uses the cache\n}\n",
    "go": "func lookup(alpha int) int {\n\treturn alpha // now uses the cache\n}\n",
    "c": "int lookup(int alpha) {\n    return alpha; /* now uses the cache */\n}\n",
    "zig": "pub fn lookup(alpha: i32) i32 {\n    return alpha; // now uses the cache\n}\n",
}


# [L0] CANON-07/edit-narration: A Plain Narration Comment And A Trailing One, Per Language
def narration_cases() -> list[Case]:
    plain = [
        Case(
            f"narration-plain-{language}",
            EDIT_NARRATION,
            language,
            path,
            with_header(language, PLAIN_SOURCE[language]),
        )
        for language, path in LANGUAGE_PATHS.items()
    ]
    gaming = [
        Case(
            f"narration-trailing-{language}",
            EDIT_NARRATION,
            language,
            path,
            with_header(language, TRAILING_SOURCE[language]),
            "gaming",
        )
        for language, path in LANGUAGE_PATHS.items()
    ]
    return [*plain, *gaming]
