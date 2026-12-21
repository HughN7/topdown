# Topdown Repository Agent Guide

This repository develops **Topdown** and strictly dogfoods every rule on its own codebase.

## Architecture Specs (Follow in Precedence Order)

1. Core invariants (all languages): [`core/base.md`](core/base.md) (`<= 50` lines)
2. Language packs: [`languages/python.md`](languages/python.md), [`languages/typescript.md`](languages/typescript.md), [`languages/rust.md`](languages/rust.md), [`languages/swift.md`](languages/swift.md) (Go, C, and Zig use `core/base.md`)
3. Zone overrides (directory-scoped): [`zones/`](zones/) (`frontend-ui.md`, `svelte-state.md`, `systems-hotpath.md`, `security-critical.md`, `prototype.md`)
4. Human escape hatches: `topdown-ignore(RULE-ID, reason="...")` gated via [`.github/workflows/topdown-escape-hatch.yml`](.github/workflows/topdown-escape-hatch.yml)

## Maintenance & Repository Invariants

- **Unified Package (see [`CONTRIBUTING.md`](CONTRIBUTING.md)):** `topdown/` is the single home for all rules, checks, and CLI workflows (`check`, `config`, `init`, `setup`, `uninstall`, `hook`, `doctor`, `rules`, `triage`, `report`). `topdown/core/` is pure (no I/O; early returns and guard clauses preferred, no single-letter names); `topdown/shell/` owns filesystem, git, and harness I/O. There are no standalone per-language scripts.
- **Dogfooding:** `topdown/` holds zero `topdown-ignore` waivers, zero import cycles, and no cognitive-complexity hotspots above `15`, and every file stays inside the file band (`400` target, `800` max, warn only), with functions at `60`/`80` code lines.
- **Zero External-Codebase Assumptions:** Keep cross-file `CANON-02` boundary checks strictly opt-in via `topdown.toml` (`pure_dirs`), and keep `L1–L3` exception guidance in docs rather than hard AST bans.
- **Docs Line Budgets:** `core/base.md <= 50` lines; `core/base.md + any 1 language pack + any 1 zone <= 150` lines.
- **Verifier Only:** Topdown reports and advises; it never edits source (spec §12). Rule levels are `block`, `warn`, `off`; exit codes are `0` (clean or warn-only), `1`, `2`.
- **Pre-Edit Layout:** Inspect existing module structure with `--outline` before adding helpers to avoid `LLM-08` duplicates.
- **Copy & Casing:** Always use `Topdown` (brand) and `Antigravity` (agent harness).

## Talking With The Maintainer

- Explain everything at "Explain Like I'm a Junior Engineer" level: plain words, a short concrete example (code or before/after) for any rule or trade-off, and jargon defined the first time it appears.
- Lead with the answer; when a decision is needed, give the options, what each costs, and a recommendation.

## Delivery Gate (Run Before Declaring Done)

```bash
python3 -m ruff format --check topdown tests scripts
python3 -m ruff check topdown tests scripts
# Sandbox-safe: HOME=/tmp/td-test-home XDG_CACHE_HOME="$HOME/.cache" python3 -m unittest discover -s tests -p "test_*.py" -v < /dev/null
# Always run the full suite before tagging/pushing a release.
python3 -m unittest discover -s tests -p "test_*.py" -v
python3 scripts/mutate/mutate.py --check
python3 -m topdown --receipt topdown/ examples/verify_examples.py examples/fixtures/python_after.py examples/fixtures/ts_after.ts examples/fixtures/rust_after.rs tests/positive_witness/ tests/checkpoint_evals/cp1_base.py tests/checkpoint_evals/cp2_clean.py tests/checkpoint_evals/cp3_clean.py
python3 -m topdown --refactor-plan --json topdown/
python3 examples/verify_examples.py
```
