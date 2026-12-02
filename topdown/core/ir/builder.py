"""Builds the single-parse ParsedFile IR from source text (pure; callers read the file)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Literal, NamedTuple

from topdown.core.ir.comments import collect_comment_lines, extract_ignore_directives
from topdown.core.ir.imports import extract_imports
from topdown.core.ir.parser_loader import GrammarFacts, facts_for, get_language_parser
from topdown.core.ir.svelte import SvelteParseError, find_first_error_line, parse_svelte_component
from topdown.core.ir.symbols import (
    collect_member_functions,
    collect_top_functions,
    rust_cfg_test_lines,
    rust_declared_mods,
)
from topdown.core.ir.tiers import collect_module_tier_context
from topdown.core.models import ParsedBlock, ParsedFile
from topdown.core.specs import LanguageSpec, is_svelte_path, spec_for_language, spec_for_path
from topdown.core.ts_node import TreeSitterNode

ScriptKind = Literal["instance", "module"]
BlocksAndErrors = tuple[tuple[ParsedBlock, ...], tuple[str, ...]]


class BlockInput(NamedTuple):
    """Everything needed to parse one source block (a whole file or one Svelte script)."""

    source: str
    file_path: str
    spec: LanguageSpec
    script_kind: ScriptKind | None
    external_text: str


# [L0] Build The ParsedFile For One Source Text (Never Raises); `facts` Are The Probed Grammars
def build_parsed_file(
    source: str,
    rel_posix_path: str,
    abs_path: str,
    facts: Mapping[str, GrammarFacts] | None = None,
) -> ParsedFile:
    if is_svelte_path(rel_posix_path):
        blocks, errors = _build_svelte_blocks(source, rel_posix_path, facts)
    else:
        blocks, errors = _build_plain_blocks(source, rel_posix_path, facts)
    return ParsedFile(rel_posix_path, abs_path, source, blocks, errors)


# [L1] Single Block For A Plain (Non-Svelte) Source File
def _build_plain_blocks(
    source: str, rel_posix_path: str, facts: Mapping[str, GrammarFacts] | None
) -> BlocksAndErrors:
    spec = spec_for_path(rel_posix_path)
    if spec is None:
        return (), ()
    block, error = _build_block(BlockInput(source, rel_posix_path, spec, None, ""), facts)
    if block is None:
        return (), (error or f"{rel_posix_path}: parse failed.",)
    return (block,), (error,) if error else ()


# [L1] One Block Per Svelte Script, Each With Its Markup And Sibling Text
def _build_svelte_blocks(
    source: str, rel_posix_path: str, facts: Mapping[str, GrammarFacts] | None
) -> BlocksAndErrors:
    try:
        component = parse_svelte_component(source, rel_posix_path, facts)
    except SvelteParseError as exc:
        return (), (str(exc),)
    scripts = component.blocks
    built: list[ParsedBlock] = []
    notes: list[str] = []
    for idx, script in enumerate(scripts):
        spec = spec_for_language(script.lang)
        if spec is None:
            continue
        siblings = [other.padded_source for pos, other in enumerate(scripts) if pos != idx]
        external = f"{component.markup_text}\n{chr(10).join(siblings)}".strip()
        request = BlockInput(script.padded_source, rel_posix_path, spec, script.kind, external)
        block, error = _build_block(request, facts)
        if block is None:
            return (), (error or f"{rel_posix_path}: Svelte script could not be parsed.",)
        built.append(block)
        notes.extend((error,) if error else ())
    if component.markup_error_line is not None:
        notes.append(_svelte_markup_note(rel_posix_path, component.markup_error_line))
    return tuple(built), tuple(notes)


# [L3] Diagnostic For A Markup-Only Syntax Error: Script Rules Ran; Markup References May Be Partial
def _svelte_markup_note(rel_posix_path: str, line: int) -> str:
    return (
        f"{rel_posix_path}:{line}: syntax error in svelte markup; "
        "script rules ran, markup references may be incomplete"
    )


# [L2] Parse One Source Text; A Syntax Error Keeps The Partial Block And Adds A Diagnostic
def _build_block(
    request: BlockInput, facts: Mapping[str, GrammarFacts] | None
) -> tuple[ParsedBlock | None, str | None]:
    file_path, spec = request.file_path, request.spec
    parser, err = get_language_parser(spec.name, facts_for(facts, spec.name))
    if parser is None:
        return None, f"{file_path}: {err}"
    source_bytes = request.source.encode("utf-8")
    root = parser.parse(source_bytes).root_node
    block = _assemble_block(request, source_bytes, root)
    if not root.has_error:
        return block, None
    line = find_first_error_line(root)
    return (
        block,
        f"{file_path}:{line}: syntax error in {spec.name} source; rules ran on partial tree",
    )


# [L3] Assemble Every Per-Block Fact From One Parsed Tree
def _assemble_block(request: BlockInput, source_bytes: bytes, root: TreeSitterNode) -> ParsedBlock:
    source, file_path, spec = request.source, request.file_path, request.spec
    line_comments, comments = collect_comment_lines(root, source_bytes, spec)
    top = collect_top_functions(root, source_bytes, spec)
    members = collect_member_functions(root, source_bytes, spec)
    tiers = collect_module_tier_context(
        top,
        members,
        source_bytes,
        file_path=file_path,
        spec=spec,
        comment_sets=(line_comments, comments),
    )
    is_rust = spec.name == "rust"
    return ParsedBlock(
        file_path=file_path,
        script_kind=request.script_kind,
        spec=spec,
        source_bytes=source_bytes,
        raw_lines=tuple(source.split("\n")),
        root_node=root,
        line_comment_lines=line_comments,
        comment_lines=comments,
        directives=extract_ignore_directives(root, source_bytes, spec),
        top_functions=top,
        member_functions=members,
        call_graph=tiers.call_graph,
        declared_tags=tiers.declared_tags,
        multi_tag_violations=tiers.multi_tag_violations,
        multi_tag_keys=tiers.multi_tag_keys,
        lookalike_tags=tiers.lookalike_tags,
        imports=extract_imports(root, source_bytes, spec),
        inline_mods=rust_declared_mods(root, source_bytes) if is_rust else (),
        external_text=request.external_text,
        cfg_test_lines=rust_cfg_test_lines(root, source_bytes) if is_rust else frozenset(),
    )
