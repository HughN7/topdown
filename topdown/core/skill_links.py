"""Relative links of bundled docs, rewritten for the copy inside the installed topdown skill."""

from __future__ import annotations

import posixpath
import re

LINK_TARGET = re.compile(r"(?<=\]\()(\.\.?/[^)#\s]+)")
REPO_URL = "https://github.com/HughN7/topdown/blob/main/"


# [L0] One Reference File's Text With Links That Resolve From `topdown/references/`
def relink_reference(
    text: str, rel_path: str, *, references: frozenset[str], skills: tuple[str, ...]
) -> str:
    return LINK_TARGET.sub(
        lambda match: _target(match.group(1), rel_path, references, skills), text
    )


# [L1] Where A Link Points After Install: Itself, A Skill Beside This One, Else The Repository
def _target(target: str, rel_path: str, references: frozenset[str], skills: tuple[str, ...]) -> str:
    folder = posixpath.dirname(rel_path)
    source = posixpath.normpath(posixpath.join(folder, target))
    if any(path == source or path.startswith(f"{source}/") for path in references):
        return target
    group, _, rest = source.partition("/")
    if group == "skills" and (not rest or rest.split("/")[0] in skills):
        return posixpath.relpath(f"/{rest}", f"/topdown/references/{folder}")
    return REPO_URL + source
