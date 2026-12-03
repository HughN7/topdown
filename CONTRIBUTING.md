# Contributing to Topdown

Topdown keeps rule packs lean so every rule earns its token budget, and ships one unified `topdown/` package (tree-sitter based) for every checker, CLI command, and hook.

---

## Adding a Language Pack (`languages/<lang>.md`)

`core/base.md` is language-neutral. To contribute a new language (e.g., Go, Kotlin, Zig, C#):

1. Create `languages/<lang>.md` following the 3-section contract:
   - **`## 1. Idiom Mapping`** — Table mapping `CANON-01..08` and `LLM-01..08` to the language's idioms (auto-formatter, boundary types, named/options parameters, error propagation, dead-code tool, comment syntax).
   - **`## 2. Standard Linter Config`** — Copy-pasteable config for that ecosystem's standard linter (e.g., `.golangci.yml`, `.swiftlint.yml`).
   - **`## 3. Structural Checker`** — `topdown check` usage for the language, or note that enforcement is linter-only.
2. Add a row for the language to the **Language Support Matrix** in [`README.md`](README.md).
3. Keep the file concise so `core/base.md + languages/<lang>.md + any zone <= 150 lines` (verified by `tests/test_docs_budget.py`).

### Per-language default levels (`default_rule_levels`)

A `LanguageAdapter` (`topdown/core/lang_adapters.py`) may set `default_rule_levels={"RULE/category": "off"}`
for rules whose advice is imperative-biased: `CANON-05/recursion`, `LLM-03/single-char`,
`CANON-03/escape-bag`. Example: a Haskell adapter turns `CANON-05/recursion` off. Order, lowest to
highest: table default, language default, user `[rules]`, `[[overrides]]`, approved-config tightening.
An explicit `RULE` or `RULE/category` in the user's config always beats the language default.
The mapping is empty for every current language; `topdown rules --table` appends `{lang: level}` to a
row whose default differs. A file's language is that of its first block.

## Adding a Zone Profile (`zones/<zone>.md`)

1. Create `zones/<zone>.md` defining:
   - **Scope** (directory glob or file pattern) and strict boundary.
   - **`## Rule Overrides`** table marking each override as **`Relax`** or **`Tighten`**, paired with a concrete guardrail.
2. Link the zone in [`README.md`](README.md) and ensure `tests/test_docs_budget.py` still passes.

## Adding or Updating Rules and Checkers

All checkers live in the unified `topdown/` package, with one tree-sitter backend for every language:

- **Layout:** `topdown/core/` is pure (config, IR, rules, graph, reports; no filesystem, subprocess, network, or `print`), and `topdown/shell/` owns I/O (CLI, discovery, git, hooks, harness setup). Cross-file `CANON-02` checks stay opt-in via `topdown.toml`.
- **New rule:** add it under `topdown/core/rules/`, give it a row in the rule table (`topdown rules --table`) with a default level (`block`, `warn` or `off`; new heuristics start at `warn`), and add tests under `tests/unit/`. Docs that name a rule label must match the table (`tests/unit/test_doc_label_drift.py`).
- **Verifier principle:** rules report and explain; they never edit source (spec §12).
- **New language:** add a `LanguageSpec` entry in `topdown/core/specs.py` (function, call, and comment node types enable tier-tag checks and `--outline`) plus the grammar wheel in `pyproject.toml` and a test case.
- **AST-only call graphs:** structural passes (`--outline`, tier-tag verification, `LLM-08`, nested generic types) must come from the parsed tree; never guess call graphs or duplicate skeletons from regex or brace heuristics. Topdown never rewrites source (`--fix` was removed).
- **Contiguous header rule:** `topdown-ignore` and tier tags stack above a declaration across leading comments, doc comments, and attributes/decorators uniformly for every language.
- **Tier tags in this repo:** this repo's `topdown.toml` sets `require_tier_tags = true`, so tags stay required here (`[L0]`..`[L3]`). Other projects make them optional; see the README.
- **Self-check gates:** `topdown/` keeps zero violations, zero `topdown-ignore` waivers, zero import cycles, no cognitive-complexity hotspots above `15`, and every file inside the `400`/`800` file band (warn only), functions at `60`/`80` code lines, nesting below `4`.
- Add idiomatic zero-waiver cases in `tests/positive_witness/`.
- **Dogfood everything before opening a PR** (using `python3`, or `.venv/bin/python` / `.venv\Scripts\python.exe` on Windows, after `pip install -e ".[dev]"`):

```bash
python3 -m ruff format --check topdown tests scripts
python3 -m ruff check topdown tests scripts
python3 -m unittest discover -s tests -p "test_*.py" -v
# CI also fails on any LLM-08 duplicate in a test_*.py module: filter `python3 -m topdown check --json tests/` to rule LLM-08 (other rules' exit 1 is expected).
python3 -m topdown --receipt topdown/ examples/verify_examples.py examples/fixtures/python_after.py examples/fixtures/ts_after.ts examples/fixtures/rust_after.rs tests/positive_witness/ tests/checkpoint_evals/cp1_base.py tests/checkpoint_evals/cp2_clean.py tests/checkpoint_evals/cp3_clean.py
python3 -m topdown --refactor-plan --json topdown/
python3 examples/verify_examples.py
```

## Stop/Hook Grid Sample

The Stop/hook grid (`tests/grid/`) runs a sample of its cells in CI, and that sample changes daily because its seed defaults to today's UTC date; a failing cell's message gives the `TOPDOWN_GRID_SEED=N` (with `TOPDOWN_GRID_SAMPLE=N`) that draws the same sample again.
