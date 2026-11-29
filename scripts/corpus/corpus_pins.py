"""Harness part: the pinned corpus repos (Pin, LANGUAGE_EXTENSIONS, pins.toml loading)."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path

LANGUAGE_EXTENSIONS: dict[str, tuple[str, ...]] = {
    "rust": (".rs",),
    "swift": (".swift",),
    "zig": (".zig",),
    "c": (".c", ".h"),
    "typescript": (".ts",),
    "python": (".py",),
    "go": (".go",),
}


@dataclass(frozen=True)
class Pin:
    name: str
    url: str
    sha: str
    paths: tuple[str, ...]
    language: str
    held_out: bool = False

    # [L3] Checkout Directory Name Taken From The Repository URL (zed, ghostty, linux...)
    @property
    def repo_dir(self) -> str:
        return self.url.rstrip("/").rsplit("/", 1)[-1]


# [L3] Parse pins.toml Into Pins And Reject A Language Without Adapter Extensions
def load_pins(path: Path) -> list[Pin]:
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    pins = [
        Pin(
            row["name"],
            row["url"],
            row["sha"],
            tuple(row["paths"]),
            row["language"],
            row.get("held_out", False) is True,
        )
        for row in raw["repo"]
    ]
    unknown = sorted({pin.language for pin in pins} - set(LANGUAGE_EXTENSIONS))
    if unknown:
        raise ValueError(f"pins.toml: no adapter extensions for {unknown}")
    return pins
