"""Universal tree-sitter AST analyzer for Topdown structural rules."""

from __future__ import annotations

from typing import Any

from tree_sitter_language_pack import get_parser

from engine.ast_collect import collect_block_functions, collect_member_containers, collect_top_functions
from engine.debt_checks import check_debt_rules
from engine.leaf_dedup import check_duplicate_leaves
from engine.models import (
    GAMING_NAME_PATTERN,
    MAX_FUNCTION_LINES,
    MAX_MODULE_CODE_LINES,
    MAX_MODULE_FUNCTIONS,
    MAX_NESTING_DEPTH,
    TEST_PATH_PATTERN,
    FnKey,
    FunctionEntry,
    IgnoreDirective,
    TierState,
    Violation,
)
from engine.specs import LanguageSpec, is_svelte_path, spec_for_language, spec_for_path
from engine.suppress import (
    ENGINE_AST_WAIVER_RULES,
    collect_contiguous_header_lines,
    collect_stale_waiver_violations,
    collect_tree_comment_lines,
    extract_ignore_directives,
    filter_suppressed_with_hits,
)
from engine.tier_graph import (
    check_order_and_depth,
    check_tier_tags,
    collect_module_tier_context,
    compute_all_pairs_longest_paths,
    compute_tier_bounds,
)
from engine.type_complexity import check_type_complexity


# [L0]
def analyze_source(
    source: str,
    file_path: str,
    *,
    require_tier_tags: bool = True,
) -> list[Violation]:
    if not is_svelte_path(file_path):
        spec = spec_for_path(file_path)
        return _analyze_with_spec(source, file_path, spec=spec, require_tier_tags=require_tier_tags) if spec is not None else []
    from engine.svelte import extract_svelte_non_script_text, extract_svelte_scripts

    blocks = extract_svelte_scripts(source, file_path)
    markup_text = extract_svelte_non_script_text(source) if blocks else ""
    violations: list[Violation] = []
    for idx, block in enumerate(blocks):
        block_spec = spec_for_language(block.lang)
        if block_spec is None:
            continue
        sibling_text = "\n".join(other.padded_source for other_idx, other in enumerate(blocks) if other_idx != idx)
        external_text = f"{markup_text}\n{sibling_text}".strip()
        violations.extend(
            _analyze_with_spec(
                block.padded_source,
                file_path,
                spec=block_spec,
                require_tier_tags=require_tier_tags,
                external_text=external_text,
            )
        )
    return sorted(violations, key=lambda entry: (entry.line, entry.rule, entry.category or ""))


# [L0]
def outline_source(source: str, file_path: str) -> list[dict[str, Any]]:
    if not is_svelte_path(file_path):
        spec = spec_for_path(file_path)
        return _outline_with_spec(source, file_path, spec=spec) if spec is not None else []
    from engine.svelte import extract_svelte_scripts

    entries: list[dict[str, Any]] = []
    for block in extract_svelte_scripts(source, file_path):
        block_spec = spec_for_language(block.lang)
        if block_spec is None:
            continue
        block_entries = _outline_with_spec(block.padded_source, file_path, spec=block_spec)
        for row in block_entries:
            row["script_kind"] = block.kind
        entries.extend(block_entries)
    return entries


# [L1]
def _analyze_with_spec(
    source: str,
    file_path: str,
    *,
    spec: LanguageSpec,
    require_tier_tags: bool,
    external_text: str = "",
) -> list[Violation]:
    parser = get_parser(spec.name)
    source_bytes = source.encode("utf-8")
    tree = parser.parse(source_bytes)
    directives, ignore_violations = extract_ignore_directives(
        tree.root_node, source_bytes, spec=spec, file_path=file_path
    )
    line_comment_lines, comment_lines = collect_tree_comment_lines(tree.root_node, source_bytes, spec)
    raw_lines = source.split("\n")
    top_functions = collect_top_functions(tree.root_node, source_bytes, spec)
    member_functions = [
        fn_entry
        for children in collect_member_containers(tree.root_node, spec)
        for fn_entry in collect_block_functions(children, source_bytes, spec=spec)
    ]
    all_functions = top_functions + member_functions
    extra_ends = [entry.end_line for entry in member_functions] + [
        anchor.end_line for entry in member_functions for anchor in entry.overload_anchors
    ]
    call_graph, declared_tags, multi_tag_violations, multi_tag_keys = collect_module_tier_context(
        top_functions, source_bytes, file_path,
        spec=spec, comment_sets=(line_comment_lines, comment_lines), extra_end_lines=extra_ends,
    )
    tier_state: TierState = (call_graph, declared_tags)
    module_violations, used_preamble_lines = check_module_size_and_packing(
        raw_lines, tree.root_node, file_path,
        fn_count=len(all_functions), comment_lines=comment_lines, directives=directives,
    )
    raw_violations = (
        multi_tag_violations
        + check_order_and_depth(top_functions, source_bytes, spec=spec, file_path=file_path)
        + check_tier_tags(
            top_functions, file_path,
            tier_state=tier_state,
            comment_prefix="#" if spec.name == "python" else "//",
            require_tier_tags=require_tier_tags,
            skip_missing_keys=multi_tag_keys,
        )
        + check_duplicate_leaves(
            top_functions, source_bytes, file_path,
            spec=spec, tier_state=tier_state, comment_lines=comment_lines,
        )
        + check_function_rules(all_functions, spec, file_path)
        + check_type_complexity(all_functions, source_bytes, file_path, spec=spec)
        + check_debt_rules(
            tree.root_node,
            source_bytes,
            top_functions,
            spec=spec,
            file_path=file_path,
            call_graph=call_graph,
            external_text=external_text,
        )
        + module_violations
    )
    kept, used_lines = filter_suppressed_with_hits(
        raw_violations, all_functions, directives,
        raw_lines=raw_lines, comment_lines=comment_lines, lang_name=spec.name,
    )
    stale_violations = collect_stale_waiver_violations(
        directives,
        used_lines | used_preamble_lines,
        evaluated_rules=ENGINE_AST_WAIVER_RULES,
        file_path=file_path,
    )
    return sorted(
        ignore_violations + kept + stale_violations,
        key=lambda entry: (entry.line, entry.rule, entry.category or ""),
    )


# [L1]
def _outline_with_spec(source: str, file_path: str, *, spec: LanguageSpec) -> list[dict[str, Any]]:
    parser = get_parser(spec.name)
    source_bytes = source.encode("utf-8")
    tree = parser.parse(source_bytes)
    line_comment_lines, comment_lines = collect_tree_comment_lines(tree.root_node, source_bytes, spec)
    top_functions = collect_top_functions(tree.root_node, source_bytes, spec)
    member_functions = [
        fn_entry
        for children in collect_member_containers(tree.root_node, spec)
        for fn_entry in collect_block_functions(children, source_bytes, spec=spec)
    ]
    extra_ends = [entry.end_line for entry in member_functions] + [
        anchor.end_line for entry in member_functions for anchor in entry.overload_anchors
    ]
    call_graph, declared_tags, _, _ = collect_module_tier_context(
        top_functions,
        source_bytes,
        file_path,
        spec=spec,
        comment_sets=(line_comment_lines, comment_lines),
        extra_end_lines=extra_ends,
    )
    fn_keys: list[FnKey] = [(entry.name, entry.start_line) for entry in top_functions]
    dist_map = compute_all_pairs_longest_paths(fn_keys, call_graph)
    bounds_map = compute_tier_bounds(fn_keys, dist_map, declared_tags=declared_tags)
    entries: list[dict[str, Any]] = []
    for entry in top_functions:
        fn_key: FnKey = (entry.name, entry.start_line)
        tag_val = declared_tags.get(fn_key)
        callers = sorted({caller_key[0] for caller_key in fn_keys if fn_key in call_graph.get(caller_key, set())})
        callees = sorted({callee_key[0] for callee_key in call_graph.get(fn_key, set())})
        entries.append(
            {
                "name": entry.name,
                "start_line": entry.start_line,
                "end_line": entry.end_line,
                "line_count": entry.end_line - entry.start_line + 1,
                "declared_tier": f"L{tag_val}" if tag_val is not None else None,
                "valid_tiers": bounds_map[fn_key].valid_tiers,
                "callers": callers,
                "callees": callees,
            }
        )
    return entries


# [L2] Check Function Structural Rules
def check_function_rules(
    top_functions: list[FunctionEntry],
    spec: LanguageSpec,
    file_path: str,
) -> list[Violation]:
    violations: list[Violation] = []
    for entry in top_functions:
        line_count = entry.end_line - entry.start_line + 1
        if line_count > MAX_FUNCTION_LINES:
            violations.append(
                Violation(
                    file_path,
                    entry.start_line,
                    "CANON-01",
                    f"'{entry.name}' is {line_count} lines (max {MAX_FUNCTION_LINES}) -> extract a cohesive L1/L2 pure helper.",
                )
            )
        if GAMING_NAME_PATTERN.search(entry.name):
            violations.append(
                Violation(
                    file_path,
                    entry.start_line,
                    "LLM-05",
                    f"Function '{entry.name}' looks like a rule-gaming split -> rename by domain responsibility or inline.",
                )
            )
        max_nesting, nested_lines = inspect_function_body(entry.node, spec)
        if max_nesting > MAX_NESTING_DEPTH:
            violations.append(
                Violation(
                    file_path,
                    entry.start_line,
                    "CANON-05",
                    f"'{entry.name}' has nesting depth {max_nesting} (max {MAX_NESTING_DEPTH}) -> invert with early return/continue or extract an L2 predicate.",
                )
            )
        violations.extend(
            Violation(
                file_path,
                nested_line,
                "CANON-05",
                "Nested function declaration inside a function is banned -> lift to module top level.",
            )
            for nested_line in nested_lines
        )
    return violations


# [L3] Check Module Size And Packing
def check_module_size_and_packing(
    raw_lines: list[str],
    root_node: Any,
    file_path: str,
    *,
    fn_count: int,
    comment_lines: set[int],
    directives: dict[int, IgnoreDirective],
) -> tuple[list[Violation], frozenset[int]]:
    violations: list[Violation] = []
    used_preamble_lines: set[int] = set()
    if not TEST_PATH_PATTERN.search(file_path):
        code_lines = sum(1 for idx, line in enumerate(raw_lines, start=1) if line.strip() and idx not in comment_lines)
        first_code_line = next(
            (idx for idx, line in enumerate(raw_lines, start=1) if line.strip() and idx not in comment_lines),
            len(raw_lines) + 1,
        )
        preamble_lines = {
            line_no
            for line_no, directive in directives.items()
            if line_no < first_code_line and directive.has_reason and (directive.is_wildcard or "CANON-01" in directive.rules)
        }
        if code_lines > MAX_MODULE_CODE_LINES and fn_count > MAX_MODULE_FUNCTIONS and preamble_lines:
            used_preamble_lines.update(preamble_lines)
        elif code_lines > MAX_MODULE_CODE_LINES and fn_count > MAX_MODULE_FUNCTIONS:
            violations.append(
                Violation(
                    file_path,
                    1,
                    "CANON-01",
                    f"Module has {code_lines} code lines and {fn_count} functions (max {MAX_MODULE_CODE_LINES} lines / {MAX_MODULE_FUNCTIONS} functions) -> split by domain responsibility into cohesive modules.",
                )
            )
    block_types = frozenset(
        {"module", "program", "source_file", "block", "statement_block", "function_body", "statements", "statement_list"}
    )
    cond_types = frozenset({"conditional_expression", "ternary_expression"})
    packed_lines: set[int] = set()
    cond_counts: dict[int, int] = {}
    stack: list[tuple[Any, bool]] = [(root_node, False)]
    while stack:
        node, in_cond = stack.pop()
        if node.type in block_types:
            stmt_lines = [
                ch.start_point[0] + 1
                for ch in node.named_children
                if "comment" not in ch.type and ch.type != "attribute_item"
            ]
            packed_lines.update(ln for idx, ln in enumerate(stmt_lines) if ln in stmt_lines[:idx])
        is_cond = node.type in cond_types
        if is_cond and not in_cond:
            cond_line = node.start_point[0] + 1
            cond_counts[cond_line] = cond_counts.get(cond_line, 0) + 1
        next_in_cond = in_cond or is_cond
        stack.extend((child, next_in_cond) for child in node.named_children)
    violations.extend(
        Violation(file_path, line_no, "LLM-05", "Multiple statements packed onto one line -> format with one statement per line.")
        for line_no in sorted(packed_lines)
    )
    violations.extend(
        Violation(file_path, line_no, "LLM-05", f"{count} inline conditionals packed onto one line -> split into readable statements.")
        for line_no, count in sorted(cond_counts.items())
        if count >= 2 and line_no not in packed_lines
    )
    return violations, frozenset(used_preamble_lines)


# [L3] Inspect Function Body Nesting
def inspect_function_body(fn_node: Any, spec: LanguageSpec) -> tuple[int, list[int]]:
    max_depth = 0
    nested_lines: list[int] = []
    stack: list[tuple[Any, int]] = [(child, 0) for child in fn_node.named_children]
    while stack:
        node, depth = stack.pop()
        if node.type in spec.function_nodes:
            nested_lines.append(node.start_point[0] + 1)
            continue
        is_else_if = (
            node.type in spec.control_nodes
            and node.parent is not None
            and node.parent.type in {"else_clause", "elif_clause", "if_statement"}
            and node != node.parent.child_by_field_name("consequence")
        )
        adds_depth = node.type in spec.control_nodes and not is_else_if
        next_depth = depth + 1 if adds_depth else depth
        max_depth = max(max_depth, next_depth)
        stack.extend((child, next_depth) for child in node.named_children)
    return max_depth, sorted(nested_lines)
