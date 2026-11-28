"""Installed-state probes for tree-sitter grammars: the only environment reads behind provenance.

Core receives the results as plain `GrammarFacts` values and never inspects the environment itself.
"""

from __future__ import annotations

import importlib.metadata
import importlib.util

from topdown.core.ir.parser_loader import (
    GRAMMAR_NAMES,
    PACK_DIST,
    PACK_MODULE,
    WHEEL_ENTRYPOINTS,
    GrammarFacts,
    install_dist,
)

UNKNOWN_VERSION = "unknown"


# [L1] Probe Every Grammar's Installed State Once: The Pack First, Then Each Grammar's Wheel
def probe_grammar_facts() -> dict[str, GrammarFacts]:
    pack_installed, pack_version = _pack_state()
    return {lang: _facts_of(lang, pack_installed, pack_version) for lang in GRAMMAR_NAMES}


# [L2] The Pack Module's Presence And Its Distribution Version
def _pack_state() -> tuple[bool, str]:
    return module_available(PACK_MODULE), dist_version(PACK_DIST)


# [L2] One Grammar's Facts: Wheel Module Found Or Not, Its Distribution Version, The Pack's State
def _facts_of(lang_name: str, pack_installed: bool, pack_version: str) -> GrammarFacts:
    has_wheel = lang_name in WHEEL_ENTRYPOINTS  # pack-only grammars (C, Zig) have no wheel to probe
    wheel_installed = has_wheel and module_available(WHEEL_ENTRYPOINTS[lang_name][0])
    wheel_version = dist_version(install_dist(lang_name)) if has_wheel else UNKNOWN_VERSION
    return GrammarFacts(wheel_installed, wheel_version, pack_installed, pack_version)


# [L3] True When A Top-Level Module Can Be Imported (Found, Not Imported)
def module_available(module_name: str) -> bool:
    try:
        return importlib.util.find_spec(module_name) is not None
    except (ImportError, ValueError):
        return False


# [L3] Installed Distribution Version, Or "unknown" When Its Metadata Is Missing
def dist_version(dist_name: str) -> str:
    try:
        return importlib.metadata.version(dist_name)
    except importlib.metadata.PackageNotFoundError:
        return UNKNOWN_VERSION
