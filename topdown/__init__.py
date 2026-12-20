"""Topdown: tree-sitter architecture checker (pure core plus I/O shell)."""

from __future__ import annotations

from types import ModuleType
from typing import TYPE_CHECKING

__version__ = "0.14.1"

if TYPE_CHECKING:
    from topdown import api as api


# Lazily Expose `topdown.api` So `--version` Never Imports `tree_sitter` Or `topdown.shell`
def __getattr__(name: str) -> ModuleType:
    if name == "api":
        import importlib

        return importlib.import_module("topdown.api")
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
