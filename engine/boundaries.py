"""Strictly opt-in cross-file CANON-02 boundary checker driven by topdown.toml.

Never assumes directory semantics on external repositories: if topdown.toml is absent
or declares no `pure_dirs`, zero boundary violations are emitted.
"""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

from engine.models import TEST_PATH_PATTERN, IgnoreDirective, Violation
from engine.specs import LanguageSpec, is_svelte_path, spec_for_language, spec_for_path
from engine.suppress import collect_stale_waiver_violations, extract_ignore_directives, matches_ignore_rule

QUOTED_IMPORT_PATTERN = re.compile(r"""["']([^"']+)["']""")
PY_FROM_PATTERN = re.compile(r"\bfrom\s+([A-Za-z0-9_.]+)\s+import\b")
PY_IMPORT_PATTERN = re.compile(r"\bimport\s+(.+)")
RUST_GROUP_PATTERN = re.compile(r"\buse\s+([A-Za-z0-9_:]+)::\{([^}]+)\}")
RUST_SINGLE_PATTERN = re.compile(r"\buse\s+([A-Za-z0-9_:]+)")
SWIFT_IMPORT_PATTERN = re.compile(r"\bimport\s+(?:(?:typealias|struct|class|enum|protocol|let|var|func)\s+)?([A-Za-z0-9_.]+)")


@dataclass(frozen=True)
class BoundaryConfig:
    root_dir: Path
    pure_dirs: tuple[str, ...]
    shell_dirs: tuple[str, ...]
    extra_io_imports: tuple[str, ...]
    use_default_io_imports: bool
    exclude_dirs: tuple[str, ...] = ()
    require_tier_tags: bool = True
    exhaustive_dirs: bool = False


# [L0]
def load_boundary_config(root_dir: Path, explicit_config: Path | None) -> tuple[BoundaryConfig | None, str | None]:
    config_path = explicit_config if explicit_config is not None else find_ancestor_config(root_dir)
    if config_path is None or not config_path.is_file():
        if explicit_config is not None:
            return None, f"Config file not found: {explicit_config}"
        return None, None
    try:
        raw_table = tomllib.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        return None, f"Invalid config {config_path}: {exc}"
    section = raw_table.get("boundaries") if isinstance(raw_table.get("boundaries"), dict) else {}
    raw_excludes = raw_table.get("exclude_dirs", section.get("exclude_dirs", []))
    raw_pure = section.get("pure_dirs", [])
    raw_shell = section.get("shell_dirs", [])
    raw_extra = section.get("extra_io_imports", [])
    has_require_tier_tags = "require_tier_tags" in raw_table or "require_tier_tags" in section
    raw_require = (
        raw_table["require_tier_tags"]
        if "require_tier_tags" in raw_table
        else section.get("require_tier_tags", True)
    )
    if has_require_tier_tags and not isinstance(raw_require, bool):
        return None, f"Invalid config {config_path}: require_tier_tags must be a boolean."
    has_use_defaults = "use_default_io_imports" in section
    raw_use_defaults = section.get("use_default_io_imports", True)
    if has_use_defaults and not isinstance(raw_use_defaults, bool):
        return None, f"Invalid config {config_path}: use_default_io_imports must be a boolean."
    has_exhaustive_dirs = "exhaustive_dirs" in raw_table or "exhaustive_dirs" in section
    raw_exhaustive = (
        raw_table["exhaustive_dirs"]
        if "exhaustive_dirs" in raw_table
        else section.get("exhaustive_dirs", False)
    )
    if has_exhaustive_dirs and not isinstance(raw_exhaustive, bool):
        return None, f"Invalid config {config_path}: exhaustive_dirs must be a boolean."
    exclude_dirs = tuple(normalize_rel_dir(entry) for entry in raw_excludes if isinstance(entry, str)) if isinstance(raw_excludes, list) else ()
    pure_dirs = tuple(normalize_rel_dir(entry) for entry in raw_pure if isinstance(entry, str)) if isinstance(raw_pure, list) else ()
    shell_dirs = tuple(normalize_rel_dir(entry) for entry in raw_shell if isinstance(entry, str)) if isinstance(raw_shell, list) else ()
    extra_io = tuple(entry for entry in raw_extra if isinstance(entry, str)) if isinstance(raw_extra, list) else ()
    if (
        not pure_dirs
        and not shell_dirs
        and not exclude_dirs
        and not extra_io
        and not has_require_tier_tags
        and not has_use_defaults
        and not has_exhaustive_dirs
    ):
        return None, None
    return (
        BoundaryConfig(
            config_path.parent.resolve(),
            pure_dirs,
            shell_dirs,
            extra_io,
            raw_use_defaults,
            exclude_dirs,
            raw_require,
            raw_exhaustive,
        ),
        None,
    )


# [L0] Locate Ancestor Config File
def find_ancestor_config(start_dir: Path) -> Path | None:
    current = start_dir.resolve()
    for folder in (current, *current.parents):
        candidate = folder / "topdown.toml"
        if candidate.is_file():
            return candidate
    return None


# [L0]
def check_file_boundaries(source: str, file_path: Path, config: BoundaryConfig) -> list[Violation]:
    violations: list[Violation] = []
    if config.pure_dirs and is_inside_dirs(file_path, config.root_dir, config.pure_dirs):
        for block_source, spec in resolve_boundary_specs(source, file_path):
            violations.extend(_check_parsed_boundaries(block_source, file_path, spec=spec, config=config))
    if config.exhaustive_dirs:
        violations.extend(check_unmapped_directory(source, file_path, config))
    return sorted(violations, key=lambda entry: (entry.line, entry.rule, entry.category or ""))


# [L1] Check Unmapped Directory Under Exhaustive Mode
def check_unmapped_directory(source: str, file_path: Path, config: BoundaryConfig) -> list[Violation]:
    if not config.exhaustive_dirs or not any((config.pure_dirs, config.shell_dirs, config.exclude_dirs)):
        return []
    try:
        rel = file_path.resolve().relative_to(config.root_dir)
    except ValueError:
        return []
    if len(rel.parts) <= 1 or TEST_PATH_PATTERN.search(rel.as_posix()):
        return []
    directives = extract_file_directives(source, file_path)
    mapped_dirs = config.pure_dirs + config.shell_dirs + config.exclude_dirs
    if is_inside_dirs(file_path, config.root_dir, mapped_dirs):
        return collect_stale_waiver_violations(
            directives,
            frozenset(),
            evaluated_rules=frozenset({"CANON-02/unmapped-dir"}),
            file_path=str(file_path),
        )
    used_lines: set[int] = set()
    violations: list[Violation] = []
    probe = Violation(str(file_path), 1, "CANON-02", "", category="unmapped-dir")
    line1_directive = directives.get(1)
    if line1_directive is not None and matches_ignore_rule(probe, line1_directive):
        used_lines.add(1)
    else:
        top_prefix = rel.parent.as_posix()
        violations.append(
            Violation(
                str(file_path),
                1,
                "CANON-02",
                f"Directory '{top_prefix}' is unmapped under exhaustive_dirs = true -> add it to pure_dirs, shell_dirs, or exclude_dirs in topdown.toml.",
                category="unmapped-dir",
                confidence="structural",
            )
        )
    violations.extend(
        collect_stale_waiver_violations(
            directives,
            frozenset(used_lines),
            evaluated_rules=frozenset({"CANON-02/unmapped-dir"}),
            file_path=str(file_path),
        )
    )
    return violations


# [L1]
def _check_parsed_boundaries(
    source: str,
    file_path: Path,
    *,
    spec: LanguageSpec,
    config: BoundaryConfig,
) -> list[Violation]:
    from tree_sitter_language_pack import get_parser

    parser = get_parser(spec.name)
    source_bytes = source.encode("utf-8")
    tree = parser.parse(source_bytes)
    directives, _ = extract_ignore_directives(tree.root_node, source_bytes, spec=spec, file_path=str(file_path))
    imports = extract_imports(tree.root_node, source_bytes, spec)
    banned_io = (spec.default_io_imports if config.use_default_io_imports else ()) + config.extra_io_imports
    shell_segments = tuple(tuple(dir_path.split("/")) for dir_path in config.shell_dirs)
    used_canon02_lines: set[int] = set()
    violations: list[Violation] = []
    for line_no, target in imports:
        is_io = matches_io_import(target, banned_io)
        is_shell = False if is_io else matches_shell_import(target, shell_segments)
        if not is_io and not is_shell:
            continue
        probe = Violation(str(file_path), line_no, "CANON-02", "")
        matched_lines = [
            check_line
            for check_line in (line_no, line_no - 1)
            if (directive := directives.get(check_line)) is not None and matches_ignore_rule(probe, directive)
        ]
        if matched_lines:
            used_canon02_lines.update(matched_lines)
            continue
        if is_io:
            violations.append(
                Violation(
                    str(file_path),
                    line_no,
                    "CANON-02",
                    f"Pure-core file imports I/O module '{target}' -> move I/O to an L0 orchestrator or adapter and pass values in.",
                )
            )
        else:
            violations.append(
                Violation(
                    str(file_path),
                    line_no,
                    "CANON-02",
                    f"Pure-core file imports shell module '{target}' -> invert dependency and pass data from L0 into pure core.",
                )
            )
    violations.extend(
        collect_stale_waiver_violations(
            directives,
            frozenset(used_canon02_lines),
            evaluated_rules=frozenset({"CANON-02"}),
            file_path=str(file_path),
        )
    )
    return violations


# [L3] Resolve Boundary Source Blocks And Specs
def resolve_boundary_specs(source: str, file_path: Path) -> list[tuple[str, LanguageSpec]]:
    if not is_svelte_path(file_path):
        spec = spec_for_path(file_path)
        return [(source, spec)] if spec is not None else []
    from engine.svelte import extract_svelte_scripts

    return [
        (block.padded_source, block_spec)
        for block in extract_svelte_scripts(source, str(file_path))
        if (block_spec := spec_for_language(block.lang)) is not None
    ]


# [L2] Extract Ignore Directives For Source File
def extract_file_directives(source: str, file_path: Path) -> dict[int, IgnoreDirective]:
    from tree_sitter_language_pack import get_parser

    if not is_svelte_path(file_path):
        spec = spec_for_path(file_path)
        if spec is None:
            return {}
        source_bytes = source.encode("utf-8")
        tree = get_parser(spec.name).parse(source_bytes)
        directives, _ = extract_ignore_directives(tree.root_node, source_bytes, spec=spec, file_path=str(file_path))
        return directives
    from engine.svelte import extract_svelte_scripts

    merged: dict[int, IgnoreDirective] = {}
    for block in extract_svelte_scripts(source, str(file_path)):
        block_spec = spec_for_language(block.lang)
        if block_spec is None:
            continue
        block_bytes = block.padded_source.encode("utf-8")
        tree = get_parser(block_spec.name).parse(block_bytes)
        directives, _ = extract_ignore_directives(
            tree.root_node, block_bytes, spec=block_spec, file_path=str(file_path)
        )
        merged.update(directives)
    return merged


# [L2] Extract Module Imports
def extract_imports(root_node: object, source_bytes: bytes, spec: LanguageSpec) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    stack = [root_node]
    while stack:
        node = stack.pop()
        if node.type not in spec.import_nodes:
            stack.extend(node.named_children)
            continue
        target_node = node.child_by_field_name("source") if node.type == "export_statement" else node
        if target_node is None:
            continue
        text = source_bytes[target_node.start_byte : target_node.end_byte].decode("utf-8", errors="replace")
        line_no = target_node.start_point[0] + 1
        tokens = QUOTED_IMPORT_PATTERN.findall(text) if node.type == "export_statement" else parse_import_targets(text, spec.name)
        found.extend((line_no, token) for token in tokens)
    return sorted(found, key=lambda pair: pair[0])


# [L3] Parse Import Target Strings
def parse_import_targets(text: str, lang_name: str) -> list[str]:
    if lang_name == "python":
        from_match = PY_FROM_PATTERN.search(text)
        if from_match:
            return [from_match.group(1)]
        imp_match = PY_IMPORT_PATTERN.search(text)
        if not imp_match:
            return []
        return [part.strip().split()[0] for part in imp_match.group(1).split(",") if part.strip()]
    if lang_name == "rust":
        group_match = RUST_GROUP_PATTERN.search(text)
        if group_match:
            prefix = group_match.group(1).lstrip(":")
            return [f"{prefix}::{entry.strip().split()[0]}" for entry in group_match.group(2).split(",") if entry.strip()]
        single = RUST_SINGLE_PATTERN.search(text)
        return [single.group(1).lstrip(":")] if single else []
    if lang_name == "swift":
        match = SWIFT_IMPORT_PATTERN.search(text)
        return [match.group(1)] if match else []
    return QUOTED_IMPORT_PATTERN.findall(text)


# [L3] Normalize Relative Directory
def normalize_rel_dir(raw_dir: str) -> str:
    return raw_dir.replace("\\", "/").strip("/")


# [L3] Match Path Against Prefixes
def is_inside_dirs(file_path: Path, root_dir: Path, rel_dirs: tuple[str, ...]) -> bool:
    try:
        rel_posix = file_path.resolve().relative_to(root_dir).as_posix()
    except ValueError:
        return False
    return any(rel_posix == prefix or rel_posix.startswith(f"{prefix}/") for prefix in rel_dirs)


# [L3] Match Banned IO Import
def matches_io_import(import_target: str, banned_io: tuple[str, ...]) -> bool:
    return any(
        import_target == prefix
        or import_target.startswith(f"{prefix}.")
        or import_target.startswith(f"{prefix}/")
        or import_target.startswith(f"{prefix}::")
        for prefix in banned_io
    )


# [L2] Match Shell Module Import
def matches_shell_import(import_target: str, shell_segments: tuple[tuple[str, ...], ...]) -> bool:
    target_segments = tuple(
        seg for seg in re.split(r"[/.:\\]+", import_target) if seg and seg != "crate" and seg != "self" and seg != "super"
    )
    if not target_segments:
        return False
    for shell_segs in shell_segments:
        if contains_segment_run(target_segments, shell_segs):
            return True
        if len(shell_segs) > 1 and shell_segs[0] in {"src", "lib", "app"} and contains_segment_run(target_segments, shell_segs[1:]):
            return True
    return False


# [L3] Match Contiguous Segment Run
def contains_segment_run(haystack: tuple[str, ...], needle: tuple[str, ...]) -> bool:
    span = len(needle)
    if span == 0 or span > len(haystack):
        return False
    return any(haystack[idx : idx + span] == needle for idx in range(len(haystack) - span + 1))
