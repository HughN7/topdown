"""Shared helpers for the ported Tier-1 oracle cases (check_source-style engine calls)."""

from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from topdown.core.config import load_config_from_toml
from topdown.core.ir.builder import build_parsed_file
from topdown.core.models import ParsedFile, Violation
from topdown.core.report.outline import outline_payload, render_outline_text
from topdown.core.rules.registry import evaluate_parsed_file

ROOT_DIR = Path(__file__).resolve().parents[2]
NO_TIER_TAGS_TOML = "[thresholds]\nrequire_tier_tags = false\n"
TIER_TAGS_TOML = "[thresholds]\nrequire_tier_tags = true\n"


def parse(source: str, path: str) -> ParsedFile:
    parsed = build_parsed_file(source, path, "/repo/" + path)
    fatal = [msg for msg in parsed.parse_errors if "syntax error" not in msg]
    assert not fatal, fatal  # syntax-error diagnostics keep a partial tree the rules still scan
    return parsed


def check_source(
    source: str, path: str, toml_text: str | None = NO_TIER_TAGS_TOML
) -> list[Violation]:
    """Run every default-ON rule; tier-tag requirements are off unless a case opts in."""
    config, error = load_config_from_toml(toml_text, "/repo")
    assert error is None, error
    return list(evaluate_parsed_file(parse(source, path), config))


def outline_rows(source: str, path: str) -> list[dict[str, object]]:
    return list(outline_payload(parse(source, path))["functions"])  # type: ignore[arg-type]


def outline_text(source: str, path: str) -> str:
    return render_outline_text(parse(source, path))


def run_cli(
    *args: str, cwd: Path | None = None, extra_env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    """Run `python -m topdown ...` with the repo importable, never writing outside `cwd`."""
    env = {**os.environ, "PYTHONPATH": str(ROOT_DIR), **(extra_env or {})}
    return subprocess.run(
        [sys.executable, "-m", "topdown", *args],
        cwd=str(cwd) if cwd is not None else str(ROOT_DIR),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


@dataclass(frozen=True)
class BoundaryConfig:
    """Legacy-shaped boundary settings rendered into a `topdown.toml` for the new engine."""

    root_dir: Path
    pure_dirs: tuple[str, ...] = ()
    shell_dirs: tuple[str, ...] = ()
    extra_io_imports: tuple[str, ...] = ()
    use_default_io_imports: bool = True
    exclude_dirs: tuple[str, ...] = ()
    require_tier_tags: bool = True
    exhaustive_dirs: bool = False

    def to_toml(self) -> str:
        def array(items: tuple[str, ...]) -> str:
            return "[" + ", ".join(f'"{item}"' for item in items) + "]"

        nl = chr(10)
        return nl.join(
            [
                f"exclude_dirs = {array(self.exclude_dirs)}",
                "[thresholds]",
                f"require_tier_tags = {str(self.require_tier_tags).lower()}",
                "[boundaries]",
                f"pure_dirs = {array(self.pure_dirs)}",
                f"shell_dirs = {array(self.shell_dirs)}",
                f"extra_io_imports = {array(self.extra_io_imports)}",
                f"use_default_io_imports = {str(self.use_default_io_imports).lower()}",
                f"exhaustive_dirs = {str(self.exhaustive_dirs).lower()}",
                "",
            ]
        )


def analyze_source(
    source: str, file_path: str, *, require_tier_tags: bool = True, toml_text: str | None = None
) -> list[Violation]:
    """Every default-ON rule, tier tags required (set explicitly) unless switched off."""
    text = toml_text
    if text is None:
        text = TIER_TAGS_TOML if require_tier_tags else NO_TIER_TAGS_TOML
    return check_source(source, file_path, text)


def outline_source(source: str, file_path: str) -> list[dict[str, object]]:
    return outline_rows(source, file_path)


def check_file_boundaries(
    source: str, file_path: Path | str, cfg: BoundaryConfig
) -> list[Violation]:
    """CANON-02 (and stale CANON-08) findings for one file under `cfg.root_dir`."""
    try:
        rel = Path(file_path).resolve().relative_to(cfg.root_dir.resolve()).as_posix()
    except ValueError:
        rel = Path(file_path).as_posix()
    config, error = load_config_from_toml(cfg.to_toml(), cfg.root_dir.resolve().as_posix())
    assert error is None, error
    found = evaluate_parsed_file(parse(source, rel), config)
    return [entry for entry in found if entry.rule in {"CANON-02", "CANON-08"}]


def load_boundary_config(
    root: Path, explicit: Path | None
) -> tuple[BoundaryConfig | None, str | None]:
    from topdown.shell.runner import find_config_path, load_effective_config

    if explicit is None and find_config_path(root) is None:
        return None, None
    config, error = load_effective_config(root, explicit)
    if error is not None:
        return None, error
    boundaries = config.boundaries
    return (
        BoundaryConfig(
            root_dir=Path(config.root_posix),
            pure_dirs=boundaries.pure_dirs,
            shell_dirs=boundaries.shell_dirs,
            extra_io_imports=boundaries.extra_io_imports,
            use_default_io_imports=boundaries.use_default_io_imports,
            exclude_dirs=config.exclude_dirs,
            require_tier_tags=config.thresholds.require_tier_tags,
            exhaustive_dirs=boundaries.exhaustive_dirs,
        ),
        None,
    )
