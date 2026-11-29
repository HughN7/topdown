"""[workspace] inheritance: a package topdown.toml mapping merged over its workspace root's (pure).

Scalar keys and [rules] entries merge per key with the package winning; tables merge per key at
every depth; list keys replace unless the package writes `extend_<key>`, which appends to the
inherited list (de-duplicated, order kept). The `[workspace]` table itself is never inherited.
Mappings are flattened to dotted-key leaves, so the merge needs no recursion.
"""

from __future__ import annotations

from collections.abc import Mapping

from topdown.core.config_layer import canonical_layer

WORKSPACE_KEY = "workspace"
EXTEND_PREFIX = "extend_"
TABLE_KEYS = ("thresholds", "boundaries", "paths")
KeyPath = tuple[str, ...]
Leaves = dict[KeyPath, object]


# [L0] Merge A Workspace Topdown Mapping Under A Package Mapping (Package Wins Per Key)
def merge_raw(workspace: Mapping[str, object], package: Mapping[str, object]) -> dict[str, object]:
    inherited = _overlay({}, _leaves(canonical_layer(_without_workspace(workspace))))
    own = _leaves(canonical_layer(_without_workspace(package)))
    return _nest(_overlay(_without_shadowed(inherited, own), own))


# [L1] Overlay Package Leaves On Inherited Leaves (An extend_ Key Appends To The Inherited List)
def _overlay(base: Leaves, over: Leaves) -> Leaves:
    merged = dict(base)
    for path, value in over.items():
        if not _is_extension(path):
            merged[path] = _combine(base.get(path), value, over.get(_extension_of(path)))
    for path, extension in over.items():
        target = _base_of(path)
        if _is_extension(path) and target not in over and isinstance(extension, list):
            merged[target] = _combine(base.get(target), [], extension)
    return merged


# [L2] One Key's Value: With extend_ The Inherited Items, Then Package Items, Then The Extension
def _combine(inherited: object, own_value: object, extension: object) -> object:
    if isinstance(extension, list):
        return _unique([*_as_list(inherited), *_as_list(own_value), *extension])
    return own_value


# [L1] Flatten A Topdown Mapping To Dotted-Key Leaves (Empty Tables Vanish, As They Do When Read)
def _leaves(raw: Mapping[str, object]) -> Leaves:
    found: Leaves = {}
    pending: list[tuple[KeyPath, Mapping[str, object]]] = [((), raw)]
    while pending:
        prefix, table = pending.pop()
        for name, value in table.items():
            _place(found, pending, (*prefix, name), value)
    return found


# [L2] Store A Leaf, Or Queue A Non-Empty Sub-Table For Flattening
def _place(
    found: Leaves, pending: list[tuple[KeyPath, Mapping[str, object]]], path: KeyPath, value: object
) -> None:
    if isinstance(value, dict) and value:
        pending.append((path, value))
    else:
        found[path] = value


# [L1] Rebuild Nested Tables From Dotted-Key Leaves
def _nest(leaves: Leaves) -> dict[str, object]:
    nested: dict[str, object] = {}
    for path, value in leaves.items():
        _set_path(nested, path, value)
    return nested


# [L2] Store One Leaf At Its Path, Creating Intermediate Tables As Needed
def _set_path(nested: dict[str, object], path: KeyPath, value: object) -> None:
    table = nested
    for part in path[:-1]:
        child = table.get(part)
        if not isinstance(child, dict):
            child = table[part] = {}
        table = child
    table[path[-1]] = value


# [L1] Drop Inherited Entries The Package Restates: Top-Level Key Over Table Entry, RULE Over RULE/x
def _without_shadowed(inherited: Leaves, own: Leaves) -> Leaves:
    restated = {path[0] for path in own if len(path) == 1}
    bare_rules = {path[1] for path in own if len(path) == 2 and path[0] == "rules"}
    return {
        path: value
        for path, value in inherited.items()
        if not _shadowed(path, restated) and not _under_bare_rule(path, bare_rules)
    }


# [L2] True For An Inherited [rules] RULE/category Entry Whose Bare RULE The Package Sets
def _under_bare_rule(path: KeyPath, bare_rules: set[str]) -> bool:
    return len(path) == 2 and path[0] == "rules" and path[1].split("/")[0] in bare_rules


# [L2] True For A Direct Entry Of A Table That The Package Restates Top-Level (Legacy Spelling)
def _shadowed(path: KeyPath, restated: set[str]) -> bool:
    return len(path) == 2 and path[0] in TABLE_KEYS and path[1] in restated


# [L3] Dotted-Key Path Of The extend_ Key That Belongs To A Key
def _extension_of(path: KeyPath) -> KeyPath:
    return (*path[:-1], f"{EXTEND_PREFIX}{path[-1]}")


# [L3] Dotted-Key Path Of The Key An extend_ Key Appends To (Unchanged For Other Keys)
def _base_of(path: KeyPath) -> KeyPath:
    return (*path[:-1], path[-1].removeprefix(EXTEND_PREFIX))


# [L3] True When The Leaf's Own name Is An extend_ Key
def _is_extension(path: KeyPath) -> bool:
    return path[-1].startswith(EXTEND_PREFIX)


# [L3] Items Without Duplicates, Original Order Kept (Items May Be Unhashable)
def _unique(items: list[object]) -> list[object]:
    kept: list[object] = []
    for item in items:
        if item not in kept:
            kept.append(item)
    return kept


# [L3] A List Value, Or An Empty List For Anything Else
def _as_list(value: object) -> list[object]:
    return list(value) if isinstance(value, list) else []


# [L3] Copy Of A Topdown Mapping Without Its [workspace] Table
def _without_workspace(raw: Mapping[str, object]) -> dict[str, object]:
    return {name: value for name, value in raw.items() if name != WORKSPACE_KEY}
