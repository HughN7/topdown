"""[[boundaries.forbid]] edges for the opt-in CANON-02/layer-import rule (pure parsing)."""

from __future__ import annotations

from dataclasses import dataclass

FORBID_KEYS = frozenset({"from", "to", "allow"})


@dataclass(frozen=True)
class ForbidEdge:
    """One written import direction ban: files under `source` must not import files under `target`.

    `allow` lists globs of imported files that stay legal even when `target` matches them.
    """

    source: str
    target: str
    allow: tuple[str, ...] = ()


# [L0] The [[boundaries.forbid]] Entries Of A Raw Config, Or The First Error Found
def parse_forbid(raw: dict[str, object]) -> tuple[tuple[ForbidEdge, ...], str | None]:
    table = raw.get("boundaries")
    entries = table.get("forbid", []) if isinstance(table, dict) else []
    if not (isinstance(entries, list) and all(isinstance(entry, dict) for entry in entries)):
        return (), "boundaries.forbid must be an array of tables ([[boundaries.forbid]])."
    edges: list[ForbidEdge] = []
    for position, entry in enumerate(entries, start=1):
        edge, error = _parse_edge(entry, position)
        if error is not None:
            return (), error
        if edge is not None:
            edges.append(edge)
    return tuple(edges), None


# [L0] The Error For A layers List That Names One Folder Twice (Its Position Would Be Ambiguous)
def layers_error(layers: tuple[str, ...]) -> str | None:
    for name in layers:
        if layers.count(name) > 1:
            return f"boundaries.layers lists '{name}' more than once."
    return None


# [L1] One Entry: A Required `from` And `to` Glob And An Optional `allow` List Of Globs
def _parse_edge(entry: dict[str, object], position: int) -> tuple[ForbidEdge | None, str | None]:
    label = f"[[boundaries.forbid]] entry {position}"
    unknown = sorted(set(entry) - FORBID_KEYS)
    if unknown:
        return None, f"{label} has unknown key '{unknown[0]}' (allowed: from, to, allow)."
    source, target = entry.get("from"), entry.get("to")
    if not (
        isinstance(source, str) and isinstance(target, str) and source.strip() and target.strip()
    ):
        return None, f'{label} needs string "from" and "to" globs.'
    allow = entry.get("allow", [])
    if not (isinstance(allow, list) and all(isinstance(item, str) for item in allow)):
        return None, f"{label}: allow must be a list of strings."
    return ForbidEdge(_norm(source), _norm(target), tuple(map(_norm, allow))), None


# [L3] A Glob In Bare POSIX Form (Backslashes Flipped, ./ And Edge Slashes Dropped)
def _norm(glob: str) -> str:
    return glob.replace("\\", "/").strip().strip("/").removeprefix("./")
