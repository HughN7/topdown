"""Tree-sitter grammar loader: explicit wheels first, pack fallback, ABI-gated, never raises.

A dedicated wheel that is installed but fails to load (or fails the ABI gate) is reported as is and
never masked by the pack: the pack is only the source for grammars with no installed wheel.

Installed-state facts (is a wheel present, which versions) are probed in `topdown/shell` and passed
in as `GrammarFacts`; this module never inspects the environment itself.
"""

from __future__ import annotations

import importlib
from collections.abc import Callable, Mapping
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
    "c": ("tree_sitter_c", "language"),
    SVELTE_GRAMMAR: ("tree_sitter_svelte", "language"),
}
GRAMMAR_NAMES: tuple[str, ...] = (*(spec.name for spec in LANGUAGE_SPECS), SVELTE_GRAMMAR)
SourceKind = Literal["wheel", "pack"]
_PARSER_CACHE: dict[str, Parser] = {}
# Shell hooks told the grammar name before each pack load, which may download it. Core never prints.
_PACK_LOAD_HOOKS: list[Callable[[str], None]] = []


class GrammarInfo(NamedTuple):
    """Provenance of one grammar. `source` is "missing" when no usable language was loaded.

    `abi` is None for a pack grammar that was only probed (available, not downloaded or verified).
    """

    language: str
    source: Literal["wheel", "pack", "missing"]
    version: str
    abi: int | None
    error: str | None


class GrammarFacts(NamedTuple):
    """Installed-state facts for one grammar, probed in topdown/shell and passed in as data."""

    wheel_installed: bool
    wheel_version: str  # "unknown" when the wheel's distribution metadata is missing
    pack_installed: bool
    pack_version: str  # the pack distribution's version, not a per-grammar version


# Used when a caller supplies no probe: grammar wheels are hard dependencies (pyproject.toml), so
# the wheel is assumed present and an unprobed call loads it instead of the pack.
ASSUMED_FACTS = GrammarFacts(True, "unknown", False, "unknown")


# [L0] Resolve A Parser Or A Structured Error String
def get_language_parser(
    lang_name: str, facts: GrammarFacts = ASSUMED_FACTS
) -> tuple[Parser | None, str | None]:
    cached = _PARSER_CACHE.get(lang_name)
    if cached is not None:
        return cached, None
    language, provenance = _resolve_language(lang_name, facts)
    if language is None:
        return None, provenance.error
    try:
        parser = Parser(language)
    except Exception as exc:  # the ABI gate makes this unreachable; still never raise
        return None, _unavailable(lang_name, f"parser: {type(exc).__name__}: {exc}")
    _PARSER_CACHE[lang_name] = parser
    return parser, None


# [L0] Provenance, Version And ABI Of One Grammar From Its Facts; Pack Is Availability Only
def grammar_info(lang_name: str, facts: GrammarFacts) -> GrammarInfo:
    if _uses_wheel(lang_name, facts):
        _, provenance = _load_source(lang_name, "wheel", facts.wheel_version, _wheel_language)
        return provenance
    if facts.pack_installed:
        return GrammarInfo(lang_name, "pack", facts.pack_version, None, None)
    reason = f"{install_dist(lang_name)} is not installed"
    missing_error = _unavailable(lang_name, reason)
    return GrammarInfo(lang_name, "missing", facts.wheel_version, None, missing_error)


# [L0] Download And Load One Grammar Through The Pack (`topdown doctor --prefetch` only)
def prefetch_pack_grammar(lang_name: str, facts: GrammarFacts) -> GrammarInfo:
    _, provenance = _load_source(lang_name, "pack", facts.pack_version, _pack_language)
    return provenance


# [L3] Drop Cached Parsers (tests and doctor)
def clear_parser_cache() -> None:
    _PARSER_CACHE.clear()


# [L3] One Grammar's Facts From A Probed Map; A Missing Entry (Or No Map) Uses ASSUMED_FACTS
def facts_for(facts: Mapping[str, GrammarFacts] | None, lang_name: str) -> GrammarFacts:
    if facts is None:
        return ASSUMED_FACTS
    return facts.get(lang_name, ASSUMED_FACTS)


# [L3] Distribution A Grammar Installs From (`pip install <dist>`); The Pack For Non-Wheel Grammars
def install_dist(lang_name: str) -> str:
    if lang_name in WHEEL_ENTRYPOINTS:
        return WHEEL_ENTRYPOINTS[lang_name][0].replace("_", "-")
    return PACK_DIST


# [L1] The Installed Wheel's Language, Else The Pack's Language, Each ABI-Gated
def _resolve_language(lang_name: str, facts: GrammarFacts) -> tuple[Language | None, GrammarInfo]:
    if _uses_wheel(lang_name, facts):
        return _load_source(lang_name, "wheel", facts.wheel_version, _wheel_language)
    return _load_source(lang_name, "pack", facts.pack_version, _pack_language)


# [L3] True When The Explicit Wheel Serves This Grammar Under The Given Facts
def _uses_wheel(lang_name: str, facts: GrammarFacts) -> bool:
    return lang_name in WHEEL_ENTRYPOINTS and facts.wheel_installed


# [L3] Register A Shell Hook Run Before Each Pack Load (Idempotent; The Caller Does The Printing)
def add_pack_load_hook(hook: Callable[[str], None]) -> None:
    if hook not in _PACK_LOAD_HOOKS:
        _PACK_LOAD_HOOKS.append(hook)


# [L2] Load One Source's Language And Gate It On The ABI; Returns (usable language, provenance)
def _load_source(
    lang_name: str, source: SourceKind, version: str, loader: Callable[[str], Language]
) -> tuple[Language | None, GrammarInfo]:
    if source == "pack":
        for hook in _PACK_LOAD_HOOKS:
            hook(lang_name)
    try:
        language = loader(lang_name)
    except Exception as exc:  # every load failure is reported as data, never raised
        reason = f"{source}: {type(exc).__name__}: {exc}"
        missing = GrammarInfo(lang_name, "missing", version, None, _unavailable(lang_name, reason))
        return None, missing
    abi = language_abi(language)
    problem = _abi_problem(lang_name, source, version, abi)
    provenance = GrammarInfo(lang_name, source, version, abi, problem)
    return (None if problem is not None else language), provenance


# [L3] ABI Gate: None When The Language Fits This tree-sitter's Range, Else The Error Message
def _abi_problem(lang_name: str, source: SourceKind, version: str, abi: int) -> str | None:
    lowest = tree_sitter.MIN_COMPATIBLE_LANGUAGE_VERSION
    highest = tree_sitter.LANGUAGE_VERSION
    if lowest <= abi <= highest:
        return None
    return (
        f"Grammar '{lang_name}' ({source} {version}) has ABI {abi}; "
        f"this tree-sitter supports {lowest}-{highest}. Run `topdown doctor`."
    )


# [L3] ABI Version Of A Loaded Language (Tests replace this seam to simulate a mismatch)
def language_abi(language: Language) -> int:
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


# Text that marks a parse note as a missing grammar (see `_unavailable`); coverage keys on it
UNAVAILABLE_MARK = " is unavailable ("
UNAVAILABLE_MESSAGE = "Tree-sitter grammar '{lang}'" + UNAVAILABLE_MARK + "{reason}); {hint}."


# [L3] Structured Load Failure Naming The Grammar And What Was Tried
def _unavailable(lang_name: str, reason: str) -> str:
    return UNAVAILABLE_MESSAGE.format(lang=lang_name, reason=reason, hint=DOCTOR_HINT)
