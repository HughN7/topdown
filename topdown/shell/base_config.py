"""Base-ref config loader: the config tree as it was at the base, so hooks only tighten it."""

from __future__ import annotations

import tomllib
from collections.abc import Mapping
from pathlib import Path, PurePosixPath
from typing import Literal, NamedTuple

from topdown.core.config import TopdownConfig, load_config_from_toml
from topdown.shell.git import BaseRef, blob_text, git_root_of, present_paths, probe_dir_of
from topdown.shell.trust import TRUST_DIR, TRUST_NAME, root_trust
from topdown.shell.workspace_config import CONFIG_FILENAME, declares_inheritance

BaseOrigin = Literal["base", "trust", "defaults", "same"]


class BaseConfig(NamedTuple):
    config: TopdownConfig
    origin: BaseOrigin


# [L0] Config At The Base Ref, Else The Trust-Point Copy, Else Built-In Defaults
def base_config_for(target_dir: Path, base: BaseRef, disk: TopdownConfig) -> BaseConfig:
    if base.source == "none":
        return BaseConfig(disk, "same")
    git_root = git_root_of(probe_dir_of(target_dir))
    defaults = BaseConfig(TopdownConfig(root_posix=disk.root_posix), "defaults")
    if git_root is None:
        return defaults  # a base exists but git cannot be asked: fail closed, never "same"
    found = _base_tree_config(target_dir, git_root, base)
    if found is not None:
        return BaseConfig(found, "base")
    trusted = _trust_config(target_dir, git_root)
    if trusted is not None:
        return BaseConfig(trusted, "trust")
    untrusted = _head_config_without_trust(target_dir, git_root, base)
    return defaults if untrusted is None else BaseConfig(untrusted, "base")


# [L1] Config From The Base Ref's Tree (None When No Candidate Parses Or Git Fails)
def _base_tree_config(target_dir: Path, git_root: Path, base: BaseRef) -> TopdownConfig | None:
    if base.ref is None:
        return None
    rels = [_rel(folder) for folder in _folders(target_dir, git_root)]
    present = present_paths(git_root, base.ref, rels) or frozenset()
    texts: dict[str, str] = {}
    for rel in rels:
        text = blob_text(git_root, base.ref, rel) if rel in present else None
        if text is not None:  # "" is a real (empty) config; only None means absent
            texts[rel] = text
    return config_from_texts(target_dir, git_root, texts)


# [L1] HEAD's Config When No Base Ref Exists And No Trust Point Was Ever Written (The Edit Hook's
# Fallback Basis, So Stop Is Not Looser): A Trust File That Exists But Is Unusable Stays Defaults
def _head_config_without_trust(
    target_dir: Path, git_root: Path, base: BaseRef
) -> TopdownConfig | None:
    if base.ref is not None or root_trust(git_root) is not None:
        return None
    if (git_root / TRUST_DIR / TRUST_NAME).exists():
        return None
    return _base_tree_config(target_dir, git_root, BaseRef("HEAD", "head", "HEAD"))


# [L1] Config From The Git Root's Trust Copies, Only When They Match The Recorded Hash
def _trust_config(target_dir: Path, git_root: Path) -> TopdownConfig | None:
    record = root_trust(git_root)
    if record is None:
        return None
    return config_from_texts(target_dir, git_root, dict(record.configs))


# [L2] Config From Git-Root-Relative Posix Texts: Nearest Parseable One, Workspace Merged Under It
def config_from_texts(
    target_dir: Path, git_root: Path, texts: Mapping[str, str]
) -> TopdownConfig | None:
    folders = _folders(target_dir, git_root)
    raws = {folder: _parse(texts.get(_rel(folder))) for folder in folders}
    for index, folder in enumerate(folders):
        text = texts.get(_rel(folder))
        if raws[folder] is None or text is None:
            continue
        workspace, base = _workspace_above(folder, folders[index + 1 :], raws)
        root_posix = (git_root / folder).as_posix()
        cfg, err = load_config_from_toml(text, root_posix, workspace, base)
        if err is None:
            return cfg
    return None


# [L3] Nearest Ancestor Raw That Declares Inheritance, With The Package Path Under It
def _workspace_above(
    folder: str, ancestors: list[str], raws: Mapping[str, dict[str, object] | None]
) -> tuple[dict[str, object] | None, str]:
    for ancestor in ancestors:
        raw = raws[ancestor]
        if raw is not None and declares_inheritance(raw):
            below = PurePosixPath(folder).relative_to(PurePosixPath(ancestor))
            return raw, below.as_posix()
    return None, ""


# [L3] Parsed TOML Mapping, None When Absent Or Invalid
def _parse(text: str | None) -> dict[str, object] | None:
    if text is None:
        return None
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return None


# [L3] Folders (Git-Root-Relative Posix, "" For The Root) From The Target Up To The Git Root
def _folders(target_dir: Path, git_root: Path) -> list[str]:
    try:
        relative = target_dir.resolve().relative_to(git_root.resolve())
    except ValueError:
        return []
    parts = relative.as_posix().split("/") if relative.parts else []
    return ["/".join(parts[:count]) for count in range(len(parts), -1, -1)]


# [L3] `<folder>/topdown.toml` As A Git-Root-Relative Posix Path
def _rel(folder: str) -> str:
    return str(PurePosixPath(folder) / CONFIG_FILENAME) if folder else CONFIG_FILENAME
