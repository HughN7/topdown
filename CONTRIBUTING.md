# Contributing to Topdown

Topdown keeps rule packs lean so every rule earns its token budget, keeps Tier-1 `enforcement/` hooks strictly **zero-dependency**, and limits `engine/` to lightweight packaging and UX dependencies.

---

## Adding a Language Pack (`languages/<lang>.md`)

`core/base.md` is language-neutral. To contribute a new language (e.g., Go, Kotlin, Zig, C#):

1. Create `languages/<lang>.md` following the 3-section contract:
   - **`## 1. Idiom Mapping`** — Table mapping `CANON-01..08` and `LLM-01..08` to the language's idioms (auto-formatter, boundary types, named/options parameters, error propagation, dead-code tool, comment syntax).
   - **`## 2. Standard Linter Config`** — Copy-pasteable config for that ecosystem's standard linter (e.g., `.golangci.yml`, `.swiftlint.yml`).
   - **`## 3. Structural Checker`** — Command to run a custom checker if one exists, or note that enforcement is linter-only.
2. Add a row for the language to the **Language Support Matrix** in [`README.md`](README.md).
3. Keep the file concise so `core/base.md + languages/<lang>.md + any zone <= 150 lines` (verified by `tests/test_docs_budget.py`).

## Adding a Zone Profile (`zones/<zone>.md`)

1. Create `zones/<zone>.md` defining:
   - **Scope** (directory glob or file pattern) and strict boundary.
   - **`## Rule Overrides`** table marking each override as **`Relax`** or **`Tighten`**, paired with a concrete guardrail.
2. Link the zone in [`README.md`](README.md) and ensure `tests/test_docs_budget.py` still passes.

## Adding or Updating Enforcement Checkers

Topdown separates enforcement into **two maintenance tiers** so new features never have to be duplicated across 3–4 separate scripts:

- **Tier 1 — Standalone `PostToolUse` Hooks (Feature-Frozen at v0.5, Zero-Dependency):** [`enforcement/check_python.py`](enforcement/check_python.py), [`enforcement/check_ts.mjs`](enforcement/check_ts.mjs), [`enforcement/check_rust.py`](enforcement/check_rust.py), and [`enforcement/run_hook.py`](enforcement/run_hook.py) stay feature-frozen at v0.5 (`bug fixes only`) and strictly zero-dependency (with `node` → `bun` runtime selection in [`enforcement/run_hook.py`](enforcement/run_hook.py) for TS/JS). Do not add new full-repo workflows or cross-file rules to standalone scripts (note: [`enforcement/check_ts.mjs`](enforcement/check_ts.mjs) preserves its optional `typescript` AST fallback unless `--backend=ast` is requested).
- **Tier 2 — Universal Full-Repo Engine (`engine/`):** All new multi-language rules, cross-file boundary checks, and CLI workflows (`init`, `setup`, `uninstall`, `rules`, `hook`, `--outline`, `--xray`, `--receipt`) live exclusively in `engine/`. `engine/` allows pragmatic, lightweight packaging and UX dependencies (`tree-sitter`, `tree-sitter-language-pack`, `hatchling` for wheel asset bundling, and lazy-imported `questionary` for interactive prompts) as long as hot paths (`topdown hook` and single-file checks) stay fast without importing interactive UI modules.
- To add a new language to `engine/`, add a single `LanguageSpec` entry to [`engine/specs.py`](engine/specs.py) (`function_nodes`, `call_nodes`, `comment_nodes` automatically enable `[L0..L3]` tier tag verification and `topdown --outline`) and a test case in `tests/test_engine.py`.
- **AST-only call-graph & duplicate-leaf rule (`--fix`, `--outline`, `[L0..L3]` verification, `LLM-08`, complex inline types):** Only implement structural AST passes on AST-backed checkers (`engine/` and Tier-1 AST modes); never rewrite source code or guess call graphs or duplicate skeletons from regex/brace heuristics.
- **Contiguous header rule (all checkers):** Every checker's `filter_suppressed` must walk contiguous leading comments, `[L0..L3]` signposts, JSDoc/rustdoc block comments, and outer attributes/decorators (`#[...]`, `@decorator`) above a declaration so stacking `topdown-ignore` and `[L0..L3]` works uniformly across AST and heuristic paths.
- Add unit tests in `tests/` and idiomatic zero-waiver cases in `tests/positive_witness/`.
- **Dogfood everything before opening a PR** (using `python3`, or `.venv/bin/python` / `.venv\Scripts\python.exe` on Windows):

```bash
python3 -m unittest discover -s tests -p "test_*.py" -v
node --test tests/test_check_ts.mjs
python3 enforcement/check_python.py enforcement/check_python.py enforcement/check_rust.py enforcement/run_hook.py examples/verify_examples.py engine/
node enforcement/check_ts.mjs --backend=heuristic enforcement/check_ts.mjs .agents/run_hook.mjs
node enforcement/check_ts.mjs --backend=ast enforcement/check_ts.mjs .agents/run_hook.mjs
python3 -m engine.cli enforcement/ engine/ .agents/run_hook.mjs examples/verify_examples.py examples/fixtures/python_after.py examples/fixtures/ts_after.ts examples/fixtures/rust_after.rs tests/positive_witness/ tests/checkpoint_evals/cp1_base.py tests/checkpoint_evals/cp2_clean.py tests/checkpoint_evals/cp3_clean.py
python3 examples/verify_examples.py
```
