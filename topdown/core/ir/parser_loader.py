"""Tree-sitter grammar loader: explicit wheels first, pack fallback, ABI-gated, never raises.

A dedicated wheel that is installed but fails to load (or fails the ABI gate) is reported as is and
never masked by the pack: the pack is only the source for grammars with no installed wheel.
"""

from __future__ import annotations

import importlib
import importlib.metadata
import importlib.util
from collections.abc import Callable
from typing import Literal, NamedTuple

import tree_sitter
from tree_sitter import Language, Parser

from topdown.core.specs import LANGUAGE_SPECS

DOCTOR_HINT = "run `topdown doctor` for grammar installation guidance"
PACK_MODULE = "tree_sitter_language_pack"
PACK_DIST = "tree-sitter-language-pack"
SVELTE_GRAMMAR = "svelte"
WHEEL_ENTRYPOINTS: dict[str, tuple[str, str]] = {
    "python": ("tree_sitter_python", "language"),
    "typescript": ("tree_sitter_typescript", "language_typescript"),
    "tsx": ("tree_sitter_typescript", "language_tsx"),
    "javascript": ("tree_sitter_javascript", "language"),
    "rust": ("tree_sitter_rust", "language"),
    "go": ("tree_sitter_go", "language"),
    "swift": ("tree_sitter_swift", "language"),
    SVELTE_GRAMMAR: ("tree_sitter_svelte", "language"),
}
GRAMMAR_NAMES: tuple[str, ...] = (*(spec.name for spec in LANGUAGE_SPECS), SVELTE_GRAMMAR)
_PARSER_CACHE: dict[str, Parser] = {}


class GrammarInfo(NamedTuple):
    """Provenance of one grammar. `source` is "missing" when no usable language was loaded."""

    language: str
    source: Literal["wheel", "pack", "missing"]
    version: str
    abi: int | None
    error: str | None


# [L0] Resolve A Parser Or A Structured Error String
def get_language_parser(lang_name: str) -> tuple[Parser | None, str | None]:
    cached = _PARSER_CACHE.get(lang_name)
    if cached is not None:
        return cached, None
    language, provenance = _resolve_language(lang_name)
    if language is None:
        return None, provenance.error
    try:
        parser = Parser(language)
    except Exception as exc:  # the ABI gate makes this unreachable; still never raise
        return None, _unavailable(lang_name, f"parser: {type(exc).__name__}: {exc}")
    _PARSER_CACHE[lang_name] = parser
    return parser, None


# [L0] Provenance, Version And ABI Of One Grammar (Never Raises; `error` is set when unusable)
def grammar_info(lang_name: str) -> GrammarInfo:
    _, provenance = _resolve_language(lang_name)
    return provenance


# [L0] Download And Load One Grammar Through The Pack (`topdown doctor --prefetch`)
def prefetch_pack_grammar(lang_name: str) -> GrammarInfo:
    _, provenance = _load_source(lang_name, "pack", _pack_language)
    return provenance


# [L3] Drop Cached Parsers (tests and doctor)
def clear_parser_cache() -> None:
    _PARSER_CACHE.clear()


# [L1] The Installed Wheel's Language, Else The Pack's Language, Each ABI-Gated
def _resolve_language(lang_name: str) -> tuple[Language | None, GrammarInfo]:
    if lang_name in WHEEL_ENTRYPOINTS and _wheel_installed(lang_name):
        return _load_source(lang_name, "wheel", _wheel_language)
    return _load_source(lang_name, "pack", _pack_language)


# [L2] Load One Source's Language And Gate It On The ABI; Returns (usable language, provenance)
def _load_source(
    lang_name: str, source: str, loader: Callable[[str], Language]
) -> tuple[Language | None, GrammarInfo]:
    version = _dist_version(_dist_name(lang_name, source))
    try:
        language = loader(lang_name)
    except Exception as exc:  # every load failure is reported as data, never raised
        reason = f"{source}: {type(exc).__name__}: {exc}"
        missing = GrammarInfo(lang_name, "missing", version, None, _unavailable(lang_name, reason))
        return None, missing
    abi = _language_abi(language)
    problem = _abi_problem(lang_name, source, version, abi)
    provenance = GrammarInfo(lang_name, source, version, abi, problem)
    return (None if problem is not None else language), provenance


# [L3] ABI Gate: None When The Language Fits This tree-sitter's Range, Else The Error Message
def _abi_problem(lang_name: str, source: str, version: str, abi: int) -> str | None:
    lowest = tree_sitter.MIN_COMPATIBLE_LANGUAGE_VERSION
    highest = tree_sitter.LANGUAGE_VERSION
    if lowest <= abi <= highest:
        return None
    return (
        f"Grammar '{lang_name}' ({source} {version}) has ABI {abi}; "
        f"this tree-sitter supports {lowest}-{highest}. Run `topdown doctor`."
    )


# [L3] ABI Version Of A Loaded Language (Tests replace this seam to simulate a mismatch)
def _language_abi(language: Language) -> int:
    return language.abi_version


# [L3] Language Object From An Explicit Wheel Entrypoint
def _wheel_language(lang_name: str) -> Language:
    module_name, attr_name = WHEEL_ENTRYPOINTS[lang_name]
    module = importlib.import_module(module_name)
    language_fn: Callable[[], object] = getattr(module, attr_name)
    return Language(language_fn())


# [L3] Language Object From tree-sitter-language-pack (Downloads The Grammar On First Use)
def _pack_language(lang_name: str) -> Language:
    pack = importlib.import_module(PACK_MODULE)
    return pack.get_language(lang_name)


# [L3] True When The Explicit Wheel's Module Is Installed (Found, Not Imported)
def _wheel_installed(lang_name: str) -> bool:
    module_name = WHEEL_ENTRYPOINTS[lang_name][0]
    try:
        return importlib.util.find_spec(module_name) is not None
    except (ImportError, ValueError):
        return False


# [L3] Distribution Whose Version Describes This Source's Grammar
def _dist_name(lang_name: str, source: str) -> str:
    if source == "pack":
        return PACK_DIST
    return WHEEL_ENTRYPOINTS[lang_name][0].replace("_", "-")


# [L3] Installed Distribution Version, Or "unknown" When Its Metadata Is Missing
def _dist_version(dist_name: str) -> str:
    try:
        return importlib.metadata.version(dist_name)
    except importlib.metadata.PackageNotFoundError:
        return "unknown"


# [L3] Structured Load Failure Naming The Grammar And What Was Tried
def _unavailable(lang_name: str, reason: str) -> str:
    return f"Tree-sitter grammar '{lang_name}' is unavailable ({reason}); {DOCTOR_HINT}."
