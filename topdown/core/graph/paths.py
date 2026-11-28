"""Pure POSIX path helpers shared by the graph modules (leaf utilities, zero I/O)."""

from __future__ import annotations

import posixpath


# [L3] Join POSIX Parts Ignoring Empty Segments
def join_path(*parts: str) -> str:
    return posixpath.join(*parts) if any(parts) else ""


# [L3] Normalize A POSIX Path; Root Becomes The Empty String
def norm_path(path: str) -> str:
    normed = posixpath.normpath(path) if path else ""
    return "" if normed == "." else normed


# [L3] Directory And Every Ancestor Up To The Root ('' last)
def ancestors(directory: str) -> list[str]:
    chain = [directory]
    while chain[-1]:
        chain.append(posixpath.dirname(chain[-1]))
    return chain
