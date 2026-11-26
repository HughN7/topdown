# Topdown

**An opinionated, language-agnostic architecture and style guide for agent-accelerated codebases.**

Unconstrained coding agents tend to produce 300-line monolithic functions, deeply nested conditionals, tangled closures, and untyped dictionaries. **Topdown** pairs a terse set of opinionated structural rules with standard linter configs and zero-dependency checkers so every file reads top-down like a technical memo—easy to scan, unit-test without mocks, and maintain on Day 1. Adopt it as-is, fork it, or override specific directories (tighter or looser) via `zones/` and `topdown-ignore`.

## Quickstart

No installer or CLI required. Pick only the files your repo uses to keep agent context lean (~80–120 lines total):

1. **Add rules to `AGENTS.md`:** Copy or reference [`core/base.md`](core/base.md), your language pack from [`languages/`](languages/), and any applicable profile from [`zones/`](zones/).
2. **Or run `topdown init` / hand it to your agent:** Run `python3 -m engine.cli init` (non-destructive: creates a starter `topdown.toml` if missing, detects languages, and never overwrites `AGENTS.md`), or point your coding agent at Topdown:
   > Read `https://github.com/HughN7/topdown` and run `topdown init --dry-run --json` on this repo, then configure `AGENTS.md`, `topdown.toml`, `PostToolUse` hooks (`enforcement/run_hook.py`), and `enforcement/ci_escape_hatch.yml` for the detected languages and zones without clobbering existing project settings.

## How It's Structured

Precedence: **`core/base.md` → `languages/<lang>.md` → `zones/<zone>.md` → `topdown-ignore`**

| Layer | Path | Purpose |
|---|---|---|
| **Core** | [`core/base.md`](core/base.md) | 16 language-agnostic rules (`CANON-01..08`, `LLM-01..08`): top-down `L0→L3` order, I/O shell / pure core, 60–80 line cap, max nesting depth 2, explicit types, no duplicate leaf primitives, no test-runner branching, human-gated overrides. |
| **Languages** | [`languages/`](languages/) | Idiom mappings + runnable linter configs (see support matrix below). |
| **Zones** | [`zones/`](zones/) | Optional directory-scoped rule overrides—either **relaxing** rules where framework/systems mechanics require it ([`frontend-ui.md`](zones/frontend-ui.md), [`svelte-state.md`](zones/svelte-state.md), [`systems-hotpath.md`](zones/systems-hotpath.md)), **tightening** them for high-stakes paths ([`security-critical.md`](zones/security-critical.md)), or isolating throwaway spikes ([`prototype.md`](zones/prototype.md)). |
| **Enforcement** | [`enforcement/`](enforcement/) | Zero-dependency checkers (`check_python.py`, `check_ts.mjs`, `check_rust.py`), `run_hook.py` (`PostToolUse` dispatcher), and PR escape-hatch workflow. |
| **Guides** | [`guides/refactor-preflight.md`](guides/refactor-preflight.md) | Refactor preflight checklist: boundary inventory, adversarial lifecycle triggers, layer-isolated edits, and matching-surface verification. |

### Language Support Matrix

| Language | Pack | Linter | Zero-Dep Checker | Universal AST Engine (`engine/`) | `--fix` Re-sort |
|---|---|---|---|---|---|
| **Python** | [`python.md`](languages/python.md) | Ruff | Stdlib AST (`check_python.py`) | Yes | Safe subset (`--fix` / `--dry-run`) |
| **TypeScript / JS** | [`typescript.md`](languages/typescript.md) | Oxlint / ESLint | Heuristic / Optional TS AST (`check_ts.mjs`) | Yes | Safe subset (`--backend=ast`) |
| **Svelte (`.svelte`)** | [`typescript.md`](languages/typescript.md) + [`svelte-state.md`](zones/svelte-state.md) | — *(script checks via `engine/`)* | Route via `engine.cli` / `run_hook.py` | Yes *(`<script>` / `<script module>` only)* | No *(markup/CSS/runes unanalyzed)* |
| **Rust** | [`rust.md`](languages/rust.md) | Clippy | Heuristic (`check_rust.py`) | Yes | No *(requires AST rewriter)* |
| **Swift** | [`swift.md`](languages/swift.md) | SwiftLint | Linter-only | Yes | No *(requires AST rewriter)* |
| **Go** | *(use `core/base.md`)* | golangci-lint | Linter-only | Yes | No *(requires AST rewriter)* |

*Why isn't `--fix` universal?* Reordering code safely requires a real AST and language-specific hoisting rules (e.g., JS `const` arrow functions are not hoisted; Python decorators bind at import time). Heuristic and linter-only paths intentionally omit `--fix` and rely on actionable `CANON-01` diagnostics instead.

*Using another language (Kotlin, Zig, C#, etc.)?* Point your agent at [`core/base.md`](core/base.md) plus any [`languages/*.md`](languages/) file as a template to generate a pack directly in your repo's `AGENTS.md`—or open a PR per [`CONTRIBUTING.md`](CONTRIBUTING.md).

### Optional: Universal Tree-sitter Engine & Opt-In `CANON-02` Boundaries

If you want one real AST engine across Python, TypeScript/JS, Svelte `<script>` blocks, Rust, Swift, and Go—or opt-in cross-file I/O boundary checks—run or install it directly from GitHub (no PyPI release needed):

```bash
# Run ephemerally via uvx (zero install) or install with pip
uvx --from git+https://github.com/HughN7/topdown.git topdown src/
pip install git+https://github.com/HughN7/topdown.git

topdown init [dir] [--dry-run] [--force] [--json]  # Detect languages/zones, suggest verify commands & emit starter topdown.toml
topdown src/                                        # AST checks across all 5 languages + Svelte scripts (zero config)
topdown --changed src/                              # Incremental adoption: check only git-changed files vs. HEAD (or --changed=<ref>)
topdown --outline src/                              # 1-second module outline ([L0..L3] tiers, spans, callers/callees)
topdown --xray src/                                 # Cross-boundary X-Ray: imports [io], await lines, error sites, unknown edges
topdown --receipt src/                              # Deterministic Markdown PR verification receipt with Verification Surface
topdown --config topdown.toml src/                  # Adds opt-in cross-file CANON-02 I/O boundary checks
```

Topdown never treats non-coverage as a clean pass: `topdown` reports `{ backend, coverage, violations }` under `--json`, prints coverage counts and partial-scope limits (`svelte-script-only: markup/CSS/runes not analyzed`) on `stderr` / `--receipt`, and exits `2` on explicit unsupported files or zero-supported-file scans (`check_ts.mjs` rejects explicit unsupported inputs and empty directory scans with exit `2` too). Topdown enforces rules cleanly standalone for **both** new files and iterative full-repo refactors, and pairs well with read-only code-graph / semantic search indexers (which aid cross-repo navigation while Topdown enforces write-time architecture with zero external runtime dependencies). For contributors: standalone scripts in `enforcement/` stay frozen as zero-dependency single-file hooks (`Tier 1`), while new multi-language rules and repo-wide CLI workflows live in `engine/` (`Tier 2`; see [`CONTRIBUTING.md`](CONTRIBUTING.md)).

- **Incremental adoption (`--changed` / `--changed=<ref>`):** Scope checks, `--outline`, `--xray`, or `--receipt` to files changed in git (committed since `<ref>` plus uncommitted/untracked changes; bare `--changed` defaults to `HEAD`) so legacy files stay untouched until edited.
- **Cross-boundary X-Ray (`--xray`):** Emits per-file `[io]` imports, `is_async`, `await_lines`, `error_sites`, and `unknown_edges` / `module_unknown_edges` (timers, dynamic imports, framework lifecycle hooks, spawned tasks) in text or `--json` before refactoring stateful/async paths.
- **Matching-surface receipt (`--receipt`):** Includes a **`Verification Surface`** row distinguishing pure `L1–L3` changes (unit/property tests suffice) from `L0`/I/O/UI/`shell_dir` changes (requires an unmocked executable run; compile-only or mocked I/O is `INCONCLUSIVE`). See [`guides/refactor-preflight.md`](guides/refactor-preflight.md).
- **Read-only verify discovery (`topdown init`):** Inspects `pyproject.toml`, `package.json`, and `Cargo.toml` to emit `suggested_verify_commands` in `--json` and `Suggested verify:` in text output without writing fragile runner scripts.

Inspect module layout with `--outline` (`topdown --outline`, `check_python.py --outline`, or `check_ts.mjs --outline`) before adding new helpers to avoid `LLM-08` duplicate leaves. Multi-tier non-test modules require `[L0]..[L3]` tier signposts by default (opt out via `require_tier_tags = false` in `topdown.toml`). Topdown **never assumes directory names** (`core/`, `domain/`, etc.) on external repos. Cross-file `CANON-02` checks run *only* when you explicitly declare `pure_dirs` in `topdown.toml`:

```toml
exclude_dirs = [".svelte-kit", "migrations"]   # optional: skip generated code
# require_tier_tags = false                    # optional: disable default [L0]..[L3] signpost enforcement

[boundaries]
pure_dirs = ["src/domain"]        # required to enable cross-file CANON-02 checks
shell_dirs = ["src/adapters"]     # optional: pure_dirs cannot import from shell_dirs
extra_io_imports = ["stripe"]     # optional: project-specific I/O packages
```

### Optional: Auto-Check on Every Edit (`PostToolUse` Hook)

Wire [`enforcement/run_hook.py`](enforcement/run_hook.py) into Claude Code / Cursor / Antigravity so every `Edit` or `Write` gets sub-100ms structural feedback across `.py`, `.rs`, `.ts`/`.js`, and `.svelte`/`.swift`/`.go` (when `engine.cli` is installed), exiting `2` with refactor guidance on violations and appending a capped `--outline` summary on `CANON-01` or `LLM-08` failures. Set `TOPDOWN_LOCK_CONFIGS=1` (opt-in, off by default) to also block edits to `topdown.toml`, `AGENTS.md`, and `core/`, `languages/`, or `zones/` rule files until a human approves changes (`enforcement/ci_escape_hatch.yml` gates the same files in PRs via `topdown-override-approved`):

```json
{
  "hooks": {
    "PostToolUse": [
      {
        "matcher": "Edit|Write",
        "hooks": [{ "type": "command", "command": "python3 enforcement/run_hook.py" }]
      }
    ]
  }
}
```

## Before vs. After

### Before — Unconstrained Agent Output ([`python_before.py`](examples/fixtures/python_before.py) · 9 violations)

```python
def _fmt(val: int) -> str:
    return f"${val / 100:.2f}"

def process_payouts(data: list[dict[str, Any]], tier: str, min_fee: int, dry_run: bool) -> dict[str, Any]:
    result: list[dict[str, Any]] = []
    total = 0

    def calc_fee(amount: int, is_vip: bool) -> int:
        return int(amount * 0.01) if is_vip else (min_fee if amount < 5000 else int(amount * 0.025))

    for item in data:
        try:
            if item.get("active"):
                amount = int(item.get("amount_cents", 0))
                if amount > 0:
                    if not item.get("is_blocked"):
                        fee = calc_fee(amount, tier == "vip")
                        net = amount - fee
                        total += net
                        result.append({"id": item["id"], "net": _fmt(net)})
        except Exception:
            pass
    return {"dry_run": dry_run, "total": _fmt(total), "payouts": result}
```

### After — Topdown L0–L3 ([`python_after.py`](examples/fixtures/python_after.py) · 0 violations)

```python
# [L0] Orchestrator (I/O Shell)
def process_payout_batch(
    requests: tuple[PayoutRequest, ...],
    *,
    tier: str,
    min_fee_cents: int,
    is_dry_run: bool,
    save_summary: Callable[[BatchSummary], None] | None = None,
) -> BatchSummary:
    settled = settle_eligible_payouts(requests, tier=tier, min_fee_cents=min_fee_cents)
    total_net_cents = sum(payout.net_cents for payout in settled)
    summary = BatchSummary(
        is_dry_run=is_dry_run,
        total_net_cents=total_net_cents,
        formatted_total=format_cents_usd(total_net_cents),
        settled_payouts=settled,
    )
    if not is_dry_run and save_summary is not None:
        save_summary(summary)
    return summary

# [L1] Pure Workflow
def settle_eligible_payouts(
    requests: tuple[PayoutRequest, ...],
    *,
    tier: str,
    min_fee_cents: int,
) -> tuple[SettledPayout, ...]:
    settled: list[SettledPayout] = []
    for request in requests:
        is_eligible = request.is_active and request.is_cleared and request.gross_cents > 0
        if not is_eligible:
            continue
        fee_cents = calculate_fee_cents(request.gross_cents, tier=tier, min_fee_cents=min_fee_cents)
        net_cents = request.gross_cents - fee_cents
        settled.append(SettledPayout(request.merchant_id, net_cents, format_cents_usd(net_cents)))
    return tuple(settled)

# [L2] Pure Rule
def calculate_fee_cents(gross_cents: int, *, tier: str, min_fee_cents: int) -> int:
    if tier == "vip":
        return (gross_cents * VIP_FEE_BPS) // 10_000
    if gross_cents < SMALL_PAYOUT_THRESHOLD_CENTS:
        return min_fee_cents
    return (gross_cents * STANDARD_FEE_BPS) // 10_000

# [L3] Leaf Primitive
def format_cents_usd(amount_cents: int) -> str:
    return f"${amount_cents / 100:.2f}"
```

### Before / After Violation Check (`python3 examples/verify_examples.py`)

Runs the checkers against the example pairs in [`examples/fixtures/`](examples/fixtures/) to verify violations drop to zero after refactoring:

| Language | Before Violations | After Violations | Delta | Status |
|---|---:|---:|---:|---|
| Python | 9 | 0 | -9 | PASS |
| TypeScript | 4 | 0 | -4 | PASS |
| Rust | 4 | 0 | -4 | PASS |

## Legacy Codebase Audit Prompt (Implicit State Machines & Topdown Migration)

Before refactoring stateful or async flows, walk through [`guides/refactor-preflight.md`](guides/refactor-preflight.md) and paste this prompt into your coding agent to audit an existing codebase for implicit state machines and structural debt while preserving external behavior:

```text
Audit this codebase under Topdown (core/base.md + matching languages/*.md and zones/*.md):
1. Run the matching Topdown checker in enforcement/ to surface automated CANON-* and LLM-* violations (including CANON-03 parallel lifecycle boolean flags).
2. Find all remaining implicit state machines across the app: parallel lifecycle booleans (isLoading/isError/isSuccess), dependent nullable fields that are only valid in certain phases, and scattered ad-hoc state mutations across UI handlers or L0 functions.
3. Refactor each implicit state machine into an explicit discriminated union or sum-type enum (making impossible states unrepresentable) with pure L1/L2 transition functions, while keeping L0 I/O orchestrators thin and top-down (L0 -> L1 -> L2 -> L3).
4. Make the decision that elevates UX (no impossible/flickering UI states), DX (exhaustive type checking, zero-mock unit tests), and AX (top-down readability) without breaking public APIs or existing tests.
```

## Contributing & License

Want to contribute a new language pack, zone profile, or checker? See [`CONTRIBUTING.md`](CONTRIBUTING.md).

Licensed under [MIT](LICENSE).
