"""Installed-state probes for tree-sitter grammars: the only environment reads behind provenance.

Core receives the results as plain `GrammarFacts` values and never inspects the environment itself.
"""

from __future__ import annotations

import importlib
import importlib.metadata
import importlib.util
import sys

from topdown.core.ir.parser_loader import (
    GRAMMAR_NAMES,
    PACK_DIST,
    PACK_MODULE,
    WHEEL_ENTRYPOINTS,
    GrammarFacts,
    add_pack_load_hook,
    install_dist,
)

UNKNOWN_VERSION = "unknown"
PACK_DOWNLOAD_NOTICE = (
    "topdown: downloading the {lang} grammar through tree-sitter-language-pack "
    "(one time; it is cached after this)."
)


# [L1] Register The Download Notice With The Core Loader (Idempotent; Called Once By The Entry)
def install_pack_notice() -> None:
    add_pack_load_hook(announce_pack_download)


# [L2] One Stderr Line Before A Pack Grammar That Is Not Cached Yet Loads (It Downloads Then)
def announce_pack_download(lang_name: str) -> None:
    cached = pack_cached_languages()
    if cached is None or lang_name in cached:  # Why: no pack means the load reports its own error
        return
    print(PACK_DOWNLOAD_NOTICE.format(lang=lang_name), file=sys.stderr)


# [L3] Grammars The Pack Already Holds On Disk; None When The Pack Module Cannot Be Imported
def pack_cached_languages() -> frozenset[str] | None:
    try:
        pack = importlib.import_module(PACK_MODULE)
        return frozenset(pack.downloaded_languages())
    except Exception:  # Why: the notice is best-effort; the grammar load reports a broken pack
        return None


# [L1] Probe Every Grammar's Installed State Once: The Pack First, Then Each Grammar's Wheel
def probe_grammar_facts() -> dict[str, GrammarFacts]:
    pack_installed = module_available(PACK_MODULE)
    pack_version = dist_version(PACK_DIST)
    return {lang: _facts_of(lang, pack_installed, pack_version) for lang in GRAMMAR_NAMES}


# [L2] One Grammar's Facts: Wheel Module Found Or Not, Its Distribution Version, The Pack's State
def _facts_of(lang_name: str, pack_installed: bool, pack_version: str) -> GrammarFacts:
    has_wheel = lang_name in WHEEL_ENTRYPOINTS  # Zig has no wheel entry; only the pack serves it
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
