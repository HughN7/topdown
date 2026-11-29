"""Balance metric for `--receipt`: B (lines over target), F (tiny single-use share), cap-hugging.

B = code lines in functions over the function target, types over the type target and modules over
the file target, divided by all code lines of the scanned files; each line counts once. A type's
lines are its declaration span (same-file extensions are not added). F = share of functions that
are single-use-tiny (the LLM-01 shape: at most three code lines, one same-file caller). Cap-hugging
= functions within five lines of their max plus types within five lines of theirs. Pure: no I/O.
"""

from __future__ import annotations

import statistics
from collections.abc import Iterable, Sequence
from itertools import chain
from typing import NamedTuple

from topdown.core.bands import Band, BandName, band_for
from topdown.core.config import TopdownConfig
from topdown.core.models import ParsedBlock, ParsedFile
from topdown.core.rules.canon01_size import body_code_lines, zig_test_entries
from topdown.core.rules.canon01_types import collect_type_units, type_declaration_spans
from topdown.core.rules.llm01_fragments import is_single_use_tiny
from topdown.core.testing_scope import is_test_item, is_test_path

CAP_NEAR_LINES = 5
F_CEILING = 0.10
CAP_NOTE_COUNT = 2
CAP_NOTE_SHARE = 0.02


class Balance(NamedTuple):
    b_share: float
    f_share: float
    cap_hugging: int
    functions: int
    median_body: int


class BalanceTally(NamedTuple):
    """Additive counts behind a Balance, so config groups can be pooled before dividing."""

    over_lines: int
    code_lines: int
    functions: int
    single_use: int
    cap_hugging: int
    body_lengths: tuple[int, ...]


class _Unit(NamedTuple):
    """A measured unit (a function, or a type with functions): its span, size, band and shape."""

    start: int
    end: int
    size: int
    band: Band
    is_function: bool
    single_use: bool


# [L0] Balance Of Parsed Files Under One Config
def compute_balance(parsed_files: Sequence[ParsedFile], config: TopdownConfig) -> Balance:
    return balance_of(tally_balance(parsed_files, config))


# [L1] Additive Counts For Parsed Files Under One Config (Pool Config Groups With merge_tallies)
def tally_balance(parsed_files: Iterable[ParsedFile], config: TopdownConfig) -> BalanceTally:
    return merge_tallies(_file_tally(parsed, config) for parsed in parsed_files)


# [L2] Pool Tallies From Several Config Groups (Each Group Keeps Its Own Bands)
def merge_tallies(tallies: Iterable[BalanceTally]) -> BalanceTally:
    rows = list(tallies)
    return BalanceTally(
        over_lines=sum(row.over_lines for row in rows),
        code_lines=sum(row.code_lines for row in rows),
        functions=sum(row.functions for row in rows),
        single_use=sum(row.single_use for row in rows),
        cap_hugging=sum(row.cap_hugging for row in rows),
        body_lengths=tuple(chain.from_iterable(row.body_lengths for row in rows)),
    )


# [L1] Shares, Cap-Hugging Count And Median Body Length From A Tally
def balance_of(tally: BalanceTally) -> Balance:
    lengths = tally.body_lengths
    return Balance(
        b_share=_share(tally.over_lines, tally.code_lines),
        f_share=_share(tally.single_use, tally.functions),
        cap_hugging=tally.cap_hugging,
        functions=tally.functions,
        median_body=int(statistics.median(lengths)) if lengths else 0,
    )


# [L2] One File's Tally: Each Line Counted Once Across The File's Blocks
def _file_tally(parsed: ParsedFile, config: TopdownConfig) -> BalanceTally:
    code: set[int] = set()
    over: set[int] = set()
    units: list[_Unit] = []
    for block in parsed.blocks:
        block_code = _code_lines(block)
        block_units = _units(block, config)
        code.update(block_code)
        over.update(_over_lines(block, config, code=block_code, units=block_units))
        units.extend(block_units)
    functions = [unit for unit in units if unit.is_function]
    return BalanceTally(
        over_lines=len(over),
        code_lines=len(code),
        functions=len(functions),
        single_use=sum(1 for unit in functions if unit.single_use),
        cap_hugging=sum(
            1 for unit in units if unit.band.max - CAP_NEAR_LINES < unit.size <= unit.band.max
        ),
        body_lengths=tuple(unit.size for unit in functions),
    )


# [L3] Non-Blank, Non-Comment Line Numbers Of One Block
def _code_lines(block: ParsedBlock) -> frozenset[int]:
    return frozenset(
        line_no
        for line_no, text in enumerate(block.raw_lines, start=1)
        if text.strip() and line_no not in block.comment_lines
    )


# [L3] Measured Units Of One Block: Functions (Body Size, Single-Use Shape) And Typed Units
def _units(block: ParsedBlock, config: TopdownConfig) -> list[_Unit]:
    in_test_file = is_test_path(block.file_path, config)
    zig_tests = zig_test_entries(block)
    units: list[_Unit] = []
    for entry in (*block.top_functions, *block.member_functions, *zig_tests):
        is_test = in_test_file or entry in zig_tests or is_test_item(block, entry)
        name: BandName = "test_function_lines" if is_test else "function_lines"
        units.append(
            _Unit(
                start=entry.start_line,
                end=entry.end_line,
                size=body_code_lines(block, entry),
                band=band_for(config.thresholds.bands, name, block.spec.name),
                is_function=True,
                single_use=is_single_use_tiny(block, entry),
            )
        )
    type_band = band_for(config.thresholds.bands, "type_lines", block.spec.name)
    ends = {span.outer_start_line: span.end_line for span in type_declaration_spans(block)}
    for unit in collect_type_units(block):
        if unit.has_functions:
            units.append(
                _Unit(
                    start=unit.line,
                    end=ends.get(unit.line, unit.line),
                    size=unit.code_lines,
                    band=type_band,
                    is_function=False,
                    single_use=False,
                )
            )
    return units


# [L3] Code Lines Inside Over-Target Units; A Module Over Its File Target Counts Whole
def _over_lines(
    block: ParsedBlock, config: TopdownConfig, *, code: frozenset[int], units: list[_Unit]
) -> frozenset[int]:
    file_band = band_for(config.thresholds.bands, "file_lines", block.spec.name)
    counted = code - block.cfg_test_lines
    if not is_test_path(block.file_path, config) and len(counted) > file_band.target:
        return code
    lines: set[int] = set()
    for unit in units:
        if unit.size > unit.band.target:
            lines.update(range(unit.start, unit.end + 1))
    return frozenset(lines) & code


# [L3] Share Of A Total, 0.0 When The Total Is Empty
def _share(part: int, total: int) -> float:
    return part / total if total else 0.0
