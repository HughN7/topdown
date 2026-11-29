"""Harness part: the pinned corpus repos (Pin, LANGUAGE_EXTENSIONS, pins.toml loading)."""

from __future__ import annotations

import tomllib
from collections.abc import Mapping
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
PIN_CONFIG_MODES = ("neutral", "init")


@dataclass(frozen=True)
class Pin:
    name: str
    url: str
    sha: str
    paths: tuple[str, ...]
    language: str
    held_out: bool = False
    locked: bool = False  # never read, measured or tuned on outside the controller and judge
    config: str = "neutral"  # one of PIN_CONFIG_MODES

    # [L3] Checkout Directory Name Taken From The Repository URL (zed, ghostty, linux...)
    @property
    def repo_dir(self) -> str:
        return self.url.rstrip("/").rsplit("/", 1)[-1]


# [L1] Parse pins.toml Into Pins, Dropping Locked Pins Unless `include_locked` Is True
def load_pins(path: Path, *, include_locked: bool = False) -> list[Pin]:
    return [pin for pin in load_all_pins(path) if include_locked or not pin.locked]


# [L2] Parse pins.toml Into Every Pin, Locked Ones Included, And Reject Unknown Languages
def load_all_pins(path: Path) -> list[Pin]:
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    pins = [pin_from_row(row) for row in raw["repo"]]
    unknown = sorted({pin.language for pin in pins} - set(LANGUAGE_EXTENSIONS))
    if unknown:
        raise ValueError(f"pins.toml: no adapter extensions for {unknown}")
    return pins


# [L3] One pins.toml [[repo]] Row As A Pin; A Locked Pin Must Be Held Out (Never Gating)
def pin_from_row(row: Mapping[str, object]) -> Pin:
    name = row["name"]
    locked = row.get("locked", False)
    if not isinstance(locked, bool):
        raise ValueError(f'pins.toml: pin "{name}": locked must be true or false')
    held_out = row.get("held_out", False) is True
    if locked and not held_out:
        raise ValueError(f'pins.toml: locked pin "{name}" must also be held_out')
    config = row.get("config", "neutral")
    if config not in PIN_CONFIG_MODES:
        modes = ", ".join(PIN_CONFIG_MODES)
        raise ValueError(f'pins.toml: pin "{name}": config must be one of {modes}')
    return Pin(
        name,
        row["url"],
        row["sha"],
        tuple(row["paths"]),
        row["language"],
        held_out,
        locked,
        config,
    )
