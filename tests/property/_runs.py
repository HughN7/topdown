"""Shared helpers for the property tests: run every rule on a source string."""

from __future__ import annotations

from topdown.core.config import TopdownConfig, load_config_from_toml
from topdown.core.ir.builder import build_parsed_file
from topdown.core.models import Violation
from topdown.core.rules.registry import evaluate_parsed_file
from topdown.shell.grammar_probe import probe_grammar_facts

_FACTS = probe_grammar_facts()


# [L0] A Config From Topdown.toml Text (Defaults When Empty); Asserts The Text Is Valid
def config_from(toml_text: str = "") -> TopdownConfig:
    config, error = load_config_from_toml(toml_text, "")
    if error is not None:
        raise ValueError(error)
    return config


# [L1] Parse `source` As File `rel_path` And Return Every Rule's Findings Under `config`
def findings_of(
    source: str, rel_path: str = "mod.py", config: TopdownConfig | None = None
) -> tuple[Violation, ...]:
    parsed = build_parsed_file(source, rel_path, f"/tmp/{rel_path}", _FACTS)
    return evaluate_parsed_file(parsed, config or config_from())
