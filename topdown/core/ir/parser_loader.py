"""Tree-sitter grammar loader: explicit wheels first, language-pack fallback, never raises."""

from __future__ import annotations

import importlib
from collections.abc import Callable

from tree_sitter import Language, Parser

DOCTOR_HINT = "run `topdown doctor` for grammar installation guidance"
WHEEL_ENTRYPOINTS: dict[str, tuple[str, str]] = {
    "python": ("tree_sitter_python", "language"),
    "typescript": ("tree_sitter_typescript", "language_typescript"),
    "tsx": ("tree_sitter_typescript", "language_tsx"),
    "javascript": ("tree_sitter_javascript", "language"),
    "rust": ("tree_sitter_rust", "language"),
    "go": ("tree_sitter_go", "language"),
    "swift": ("tree_sitter_swift", "language"),
    "svelte": ("tree_sitter_svelte", "language"),
}
_PARSER_CACHE: dict[str, Parser] = {}


# [L0] Resolve A Parser Or A Structured Error String
def get_language_parser(lang_name: str) -> tuple[Parser | None, str | None]:
    cached = _PARSER_CACHE.get(lang_name)
    if cached is not None:
        return cached, None
    parser, wheel_error = _wheel_parser(lang_name)
    if parser is None:
        parser, pack_error = _guarded(_pack_parser, lang_name)
        if parser is None:
            return None, _format_error(lang_name, wheel_error, pack_error)
    _PARSER_CACHE[lang_name] = parser
    return parser, None


# [L3] Drop Cached Parsers (tests and doctor)
def clear_parser_cache() -> None:
    _PARSER_CACHE.clear()


# [L1] Try The Explicit Per-Language Wheel
def _wheel_parser(lang_name: str) -> tuple[Parser | None, str | None]:
    return _guarded(_build_from_wheel, lang_name)


# [L3] Build A Parser From A Wheel Entrypoint
def _build_from_wheel(lang_name: str) -> Parser:
    module_name, attr_name = WHEEL_ENTRYPOINTS[lang_name]
    module = importlib.import_module(module_name)
    language_fn: Callable[[], object] = getattr(module, attr_name)
    return Parser(Language(language_fn()))


# [L3] Build A Parser From tree-sitter-language-pack
def _pack_parser(lang_name: str) -> Parser:
    pack = importlib.import_module("tree_sitter_language_pack")
    return pack.get_parser(lang_name)


# [L3] Run A Loader And Convert Every Failure To An Error String
def _guarded(loader: Callable[[str], Parser], arg: str) -> tuple[Parser | None, str | None]:
    try:
        return loader(arg), None
    except Exception as exc:
        return None, f"{type(exc).__name__}: {exc}"


# [L3] Format The Combined Load Failure
def _format_error(lang_name: str, wheel_error: str | None, pack_error: str | None) -> str:
    return (
        f"Tree-sitter grammar '{lang_name}' is unavailable "
        f"(wheel: {wheel_error}; language-pack: {pack_error}); {DOCTOR_HINT}."
    )
