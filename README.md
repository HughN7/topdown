# Topdown

**An opinionated, language-agnostic architecture and style guide for agent-accelerated codebases.**

Unconstrained coding agents tend to produce 300-line monolithic functions, deeply nested conditionals, tangled closures, and untyped dictionaries. **Topdown** pairs a terse set of opinionated structural rules with standard linter configs and one tree-sitter checker so every file reads top-down like a technical memo—easy to scan, unit-test without mocks, and maintain on Day 1. Adopt it as-is, fork it, or override specific directories (tighter or looser) via `zones/` and `topdown-ignore`.

## Quickstart

Install the CLI globally with `uv` (or run zero-install via `uvx`), or copy only the rule packs you need into your repo (~80–120 lines total):

```bash
uv tool install git+https://github.com/HughN7/topdown
topdown doctor        # verify Python, tree-sitter grammars, PATH, and config
topdown init          # interactive walkthrough (or `topdown init --yes` / `--write-agents`)
topdown setup         # add/switch local vs. global harnesses (Antigravity, Claude Code, Cursor, OpenCode, Generic AGENTS.md)
topdown uninstall     # remove hooks/skills cleanly (`--scope local|global|all`, `--remove-config`)
```

Or run ephemerally without installing (`uvx --from git+https://github.com/HughN7/topdown topdown ...`), or configure manually:

1. **Managed rules block or manual `AGENTS.md`:** Run `topdown init --write-agents` to upsert a compact managed block into `AGENTS.md` (or `CLAUDE.md`), or copy [`core/base.md`](core/base.md), your language pack from [`languages/`](languages/), and any applicable profile from [`zones/`](zones/).
2. **Non-destructive scan / agent-driven setup:** Run `topdown init --dry-run --json` (or `python3 -m topdown init --dry-run --json`), or point your coding agent at Topdown:
   > Read `https://github.com/HughN7/topdown` and run `topdown init --dry-run --json` on this repo, then run `topdown init --yes` (or configure `AGENTS.md`, `topdown.toml`, `PostToolUse` hooks via `topdown hook`, and the escape-hatch workflow in `.github/workflows/`) without clobbering existing project settings.

### Troubleshooting

- **`python -m topdown` dies at startup with "Could not import runpy module" or "module 'types' has no attribute ...":** your project has a file named like a standard-library module at its root (such as `types.py`), and Python searches the current folder first. Use the `topdown` command in that repo instead; it is unaffected, and the installed hooks already call it.

## How It's Structured

Precedence: **`core/base.md` → `languages/<lang>.md` → `zones/<zone>.md` → `topdown-ignore`**

| Layer | Path | Purpose |
|---|---|---|
| **Core** | [`core/base.md`](core/base.md) | **Pre-Code Gate** (Question & Complete + Load-Calibrated Complexity) + 16 language-agnostic rules (`CANON-01..08`, `LLM-01..08`): top-down `L0→L3` order, I/O shell / pure core, function bands (60 target, 80 cap; tests 80/150), type and file bands, nesting (warn at 3, block at 4), cognitive complexity (warn above 15), explicit types, no duplicate leaf primitives, no test-runner branching, human-gated overrides. |
| **Languages** | [`languages/`](languages/) | Idiom mappings + runnable linter configs (see support matrix below). |
| **Zones** | [`zones/`](zones/) | Optional directory-scoped rule overrides—either **relaxing** rules where framework/systems mechanics require it ([`frontend-ui.md`](zones/frontend-ui.md), [`svelte-state.md`](zones/svelte-state.md), [`systems-hotpath.md`](zones/systems-hotpath.md)), **tightening** them for high-stakes paths ([`security-critical.md`](zones/security-critical.md)), or isolating throwaway spikes ([`prototype.md`](zones/prototype.md)). |
| **Checker** | [`topdown/`](topdown/) | One unified tree-sitter package: `topdown/core/` (pure rules, IR, graph, reports) and `topdown/shell/` (CLI, hooks, harness setup); `.github/workflows/topdown-escape-hatch.yml` gates `topdown-ignore` overrides in PRs. |
| **Guides** | [`guides/refactor-preflight.md`](guides/refactor-preflight.md), [`guides/full-refactor.md`](guides/full-refactor.md) | Preflight boundary/lifecycle checklist + 4-phase leaf-first full-repo refactor workflow (`Phase 0`–`Phase 3`). |
| **Skills** | [`skills/`](skills/) | Progressive-disclosure daily workflow ([`skills/topdown/`](skills/topdown/SKILL.md)), PR/legacy audit ([`skills/topdown-review/`](skills/topdown-review/SKILL.md)), full-repo refactor ([`skills/topdown-refactor/`](skills/topdown-refactor/SKILL.md)), and a human-only audit ([`skills/topdown-audit/`](skills/topdown-audit/SKILL.md)) skills (`/topdown-audit` is human-only: Claude Code, OpenCode 2 and, as a manual rule, Antigravity); `topdown setup` bundles `./references/` packs into `topdown` (while `topdown-review` and `topdown-refactor` install cleanly and load packs on demand via `topdown rules`). |

### Language Support Matrix

| Language | Pack | Linter | Structural Checker (`topdown`) |
|---|---|---|---|
| **Python** | [`python.md`](languages/python.md) | Ruff | Yes (tree-sitter) |
| **TypeScript / JS** | [`typescript.md`](languages/typescript.md) | Oxlint / ESLint | Yes (tree-sitter) |
| **Svelte (`.svelte`)** | [`typescript.md`](languages/typescript.md) + [`svelte-state.md`](zones/svelte-state.md) | — | Yes *(`<script>` / `<script module>` blocks only. The `svelte-script-only` partial label means markup, CSS and runes are not analyzed. A bare `&` in markup text, as in `<p>A & B</p>`, is accepted; a real markup syntax error is still reported as `path:line`.)* |
| **Rust** | [`rust.md`](languages/rust.md) | Clippy | Yes (tree-sitter) |
| **Swift** | [`swift.md`](languages/swift.md) | SwiftLint | Yes (tree-sitter) |
| **Go** | *(use `core/base.md`)* | golangci-lint | Yes (tree-sitter) |
| **C** | *(use `core/base.md`)* | — | Yes (tree-sitter) |
| **Zig** | *(use `core/base.md`)* | — | Yes (tree-sitter; needs the `topdown-arch[zig]` extra) |

Topdown reports `CANON-01` ordering diagnostics but never rewrites your source (there is no `--fix`).

*Using another language (Kotlin, C#, etc.)?* Point your agent at [`core/base.md`](core/base.md) plus any [`languages/*.md`](languages/) file as a template to generate a pack directly in your repo's `AGENTS.md`—or open a PR per [`CONTRIBUTING.md`](CONTRIBUTING.md).

### Universal Tree-sitter Checker & Opt-In `CANON-02` Boundaries

One real AST checker covers Python, TypeScript/TSX, JavaScript, Svelte `<script>` blocks, Rust, Swift, Go, C, and Zig, plus harness setup, bundled rule packs, default-ON rules you can opt out of, and opt-in cross-file I/O boundary checks. Install with `uv tool install git+https://github.com/HughN7/topdown`, or run ephemerally via `uvx` (no PyPI release needed):

```bash
# Install globally via uv, or run ephemerally via uvx
uv tool install git+https://github.com/HughN7/topdown
uvx --from git+https://github.com/HughN7/topdown topdown src/
# Zig needs the optional language pack extra; every other grammar ships as a wheel
uv tool install --reinstall "topdown-arch[zig] @ git+https://github.com/HughN7/topdown"

topdown doctor [--json]                             # Check Python version, tree-sitter grammars, PATH, and topdown.toml
topdown config show|enable|disable|set|reset [key] [value]  # Rules are default-ON; e.g. `topdown config disable LLM-06/dead-private`
topdown init [dir] [--yes] [--write-agents] [--dry-run] [--force] [--baseline] [--no-tier-tags] [--json]  # Proposes a topdown.toml from a repo scan, managed AGENTS.md block
topdown setup [dir] [--scope local|global] [--agent antigravity|claude|cursor|generic|opencode|all] [--no-hooks] [--no-skills] [--dry-run] [--yes] [--json]
topdown uninstall [dir] [--scope local|global|all] [--agent ...] [--keep-agents-block] [--remove-config] [--dry-run] [--yes] [--json]
topdown rules [--list|--table [--json]|--digest] [<pack> ...] # List or print bundled packs; --table prints every rule with its default level; --digest prints the 11-line style digest
topdown config show <path>                          # Effective config for one file (nearest topdown.toml, [workspace], [[overrides]])
topdown hook [--always] [--event edit|stop]         # Built-in PostToolUse hook (edit) or end-of-turn check (stop); gated on topdown.toml unless --always
topdown triage [--sample 20] [--rule KEY]           # Sample findings into .topdown/triage.jsonl for a tp/fp/meh verdict
topdown report [--json]                             # Field report: block rate, hook timing, per-rule triage rates
topdown audit [path] --since <commit> [--json]      # re-checks everything changed since a commit with no caches and lists every risky move (waivers, config loosening, trust or ref moves); human-run backstop
topdown src/                                        # AST checks across every supported language + Svelte scripts (zero config)
topdown check --changed src/                        # Incremental adoption: only findings new since HEAD in changed files (or --changed=<ref>)
topdown check --strict src/                         # Promote warn findings to block (never the *-target rules)
topdown --outline src/                              # 1-second module outline ([L0..L3] tiers, spans, callers/callees)
topdown --xray src/                                 # Cross-boundary X-Ray: imports [io], await lines, error sites, unknown edges
topdown --refactor-plan [--churn] [--json] src/     # Local-import DAG, Tarjan SCC cycles, leaf-first phases, cognitive-complexity hotspots (--churn ranks by git churn)
topdown --write-baseline .topdown-baseline.json src/ # Snapshot preexisting violations into a line-shift-resilient multiset baseline
topdown --write-baseline .topdown-baseline.json --accept-new src/  # Without --accept-new a rewrite refuses to grow the baseline
topdown --baseline .topdown-baseline.json src/      # Ratchet checks against a baseline (suppresses preexisting multiset counts)
topdown --receipt src/                              # Deterministic Markdown PR verification receipt with Verification Surface
topdown --config topdown.toml src/                  # Adds opt-in cross-file CANON-02 I/O boundary checks
```

Topdown never treats non-coverage as a clean pass: `topdown` reports `{ backend, coverage, violations, parse_errors }` under `--json`, prints coverage counts and partial-scope limits (`svelte-script-only: markup/CSS/runes not analyzed`) on `stderr` / `--receipt`, and exits `2` on explicit unsupported files, zero-supported-file scans, any file that fails to parse (a syntax error in any language is reported as `path:line`, counted as a `syntax-error` partial scope, shown as `PARTIAL` in `--receipt`, while every other file is still scanned and its violations printed), and internal errors. Exit codes: `0` clean or warn-only, `1` block-level violations, `2` usage/config/parse/internal errors (violations take precedence over parse errors). `warn` findings are printed but never change the exit code; `--strict` promotes them to blocks except the `*-target` rules. Reported paths are POSIX paths relative to the directory holding the governing `topdown.toml` (the current directory when there is none), identically in every mode and in baseline files; a warning is printed when targets resolve to different `topdown.toml` roots. Directory walks automatically skip harness/build directories such as `.claude`, `.cursor`, and `.codex` (alongside `.git`, `node_modules`, `.venv`), while explicit file arguments still scan directly. Topdown enforces rules cleanly standalone for **both** new files and iterative full-repo refactors, and pairs well with read-only code-graph / semantic search indexers (which aid cross-repo navigation while Topdown enforces write-time architecture).

- **Incremental adoption (`check --changed` / `--changed=<ref>`):** Scope checks, `--outline`, `--xray`, `--refactor-plan`, or `--receipt` to files changed in git (committed since `<ref>` plus uncommitted/untracked changes; bare `--changed` defaults to `HEAD`). Checks report only findings new since the ref, so legacy debt in a touched file does not fail the run.
- **Full-repo refactor planner (`--refactor-plan` / `--refactor-plan --json`):** Builds the intra-repo local-import DAG, flags import cycles via Tarjan SCC (`Cycles:`), sequences files into a leaf-first `[Phase N]` queue, highlights cognitive-complexity hotspots (over 15) (`cc_hotspots`), summarizes X-Ray & `Verification Surface` status, and emits `Phase 3 Dead-Code Verify` commands. See [`guides/full-refactor.md`](guides/full-refactor.md) and [`skills/topdown-refactor/SKILL.md`](skills/topdown-refactor/SKILL.md).
- **Baseline ratchet (`--write-baseline <path>`, `--baseline <path>`):** Records preexisting violations in a line-shift-resilient multiset JSON file (`path`, `rule`, `category`, `message`, `count`) and filters matching counts during scans, `--changed`, `--json`, `--receipt`, and `--refactor-plan` so teams can freeze legacy debt and burn it down phase by phase.
- **High-signal debt rules:** `topdown` detects `CANON-08/stale-waiver` (unused `topdown-ignore` waivers), `CANON-03/type-laundering` (TS/TSX chained casts via `unknown`/`any`), `LLM-06/unlinked-todo` (`TODO`/`FIXME` comments without `#123`, `PROJ-42`, or URL links), and `LLM-06/dead-private` (unused private top-level functions; Python module-level `_name` is a warn, since a sibling module may import it).
- **Cross-boundary X-Ray (`--xray`):** Emits per-file `[io]` imports, `is_async`, `await_lines`, `error_sites`, and `unknown_edges` / `module_unknown_edges` (timers, dynamic imports, framework lifecycle hooks, spawned tasks) in text or `--json` before refactoring stateful/async paths.
- **Matching-surface receipt (`--receipt`):** Includes a **`Verification Surface`** row distinguishing pure `L1–L3` changes (unit/property tests suffice) from `L0`/I/O/UI/`shell_dir` changes (requires an unmocked executable run; compile-only or mocked I/O is `INCONCLUSIVE`). See [`guides/refactor-preflight.md`](guides/refactor-preflight.md). `--receipt --json` emits the same surface as one machine-readable document (schema: `topdown/assets/receipt.schema.json`) with a per-function `needs_unmocked_run`. It is `true` when an observed I/O signal or an `[L0]` tag was found. `false` means only "no I/O signal detected", which is NOT proof of purity: aliased imports (`import subprocess as sp`), I/O through a helper function and injected clients are not detected. Treat `false` as unknown and decide with your own tests.
- **Class members in `--outline` and `--xray`:** Python, TypeScript, TSX and JavaScript classes list their methods as `Owner.method` rows after the top-level functions; Swift and Rust member rows are owner-qualified too. JSON output adds a `members` array: in `--outline --json` each member row carries an `owner` key, and `--xray --json` has a `members` key beside `functions`. Closures inside functions are not members.
- **5-language verify & dead-code discovery (`topdown init`, `--refactor-plan`):** Inspects `pyproject.toml`, `package.json`, `Cargo.toml`, `Package.swift` / `.swiftlint.yml` / `.periphery.yml`, and `go.mod` / `.golangci.yml` to surface `suggested_verify_commands` in `topdown init --json` and `suggested_dead_code_commands` (`Phase 3 Dead-Code Verify:` in text) in `--refactor-plan --json` (including `vulture`, `knip`, `cargo clippy --all-targets`, `swiftlint` / `periphery`, and `golangci-lint`) without writing fragile runner scripts, can upsert a managed Topdown block in `AGENTS.md` / `CLAUDE.md` (`--write-agents` / `--yes`), and delegates harness hook/skill wiring to `topdown setup`.

Inspect module layout with `--outline` (`topdown --outline`) before adding new helpers to avoid `LLM-08` duplicate leaves. Multi-tier non-test modules require `[L0]..[L3]` tier signposts by default (opt out via `require_tier_tags = false` in `topdown.toml`). Topdown **never assumes directory names** (`core/`, `domain/`, etc.) on external repos. Cross-file `CANON-02` checks run *only* when you explicitly declare `pure_dirs` in `topdown.toml`, and once `[boundaries]` maps `pure_dirs` or `shell_dirs`, `exhaustive_dirs` defaults to `true` so `CANON-02/unmapped-dir` flags unmapped subdirectories (opt out with `exhaustive_dirs = false`). Every rule is default-ON; opt out with `topdown config disable <RULE>`:

```toml
exclude_dirs = [".svelte-kit", "migrations"]   # optional: skip generated code
# require_tier_tags = false                    # optional: disable default [L0]..[L3] signpost enforcement

[boundaries]
pure_dirs = ["src/domain"]        # required to enable cross-file CANON-02 checks
shell_dirs = ["src/adapters"]     # optional: pure_dirs cannot import from shell_dirs
extra_io_imports = ["stripe"]     # optional: project-specific I/O packages
# exhaustive_dirs = false         # default true when dirs are mapped: set false to skip CANON-02/unmapped-dir

# Opt-in import direction (CANON-02/layer-import, warn): nothing is inferred, so it runs only on what you write.
layers = ["app", "features", "shared"]   # a folder may import folders listed AFTER it, never before

[[boundaries.forbid]]             # or an explicit edge: files under `from` must not import files under `to`
from = "shared/**"
to = "features/**"
allow = ["features/public"]       # optional: imported paths that stay legal
```

`layers` and `[[boundaries.forbid]]` take globs (or bare folder names) relative to the config root. The finding sits on the import line and names the importing folder, the imported folder and the rule. It reuses the refactor-plan import resolvers, so only imports that resolve to a scanned file are judged (unresolved ones are skipped, never guessed). Covered: Python, TS/TSX/JS, Svelte `<script>`, Rust `use crate::` paths, Go package imports, and Swift only when a folder is named after its module. It runs only in `topdown check .` and `topdown check --changed .`, which read the whole project's import graph. It does not run in the per-edit hook, the Stop sweep, a single-file or single-folder `topdown check <path>` (the imported file may sit outside that scan, so the import is skipped), or `topdown audit`. The audit does report removing a layer or forbid edge as a loosened config.

### Tier Tags (`[L0]`..`[L3]`)

A tier tag is a `# [L0]`..`# [L3]` comment above a function that says how deep it sits: `[L0]` is the outer layer that does I/O and orchestration, `[L3]` is a leaf helper. The checker counts how many tiers one call chain spans. A tag is a depth claim, not a proof of purity: the checker checks the depth you declared, and it cannot prove that a function has no side effects.

- **Per file.** Depth is counted inside one file (for class methods, inside one type). A call into another file is not an edge, so a chain stops at the file boundary.
- **Effect layer** (the layer where I/O happens). An `[L0]` whose direct callers are all `[L0]` (or that has no callers) is valid at any height, and the depth limit counts from it. The effect layer exists so that tagging I/O honestly as `[L0]` is never worse than a false `[L1]` tag.
- **Not edges.** Module-level registrations, such as Svelte `$effect`, `onMount`, listener registration and markup event handlers, are not call-depth edges.

```python
# [L0] Entry Point: No Callers
def run(path: Path) -> None:
    save_report(path, "done")

# [L0] Effect Layer: Its Only Caller Is [L0]
def save_report(path: Path, text: str) -> None:
    path.write_text(text)
```

### Rule Levels, Bands & Slop Rules

Every rule has a level: `block` (exit `1`), `warn` (printed, never affects the exit code) or `off`. `topdown rules --table` prints each rule's default; set one with `topdown config set RULE <level>` or per path with `[[overrides]]`. Size and shape defaults:

| Band | Target (warn) | Max (block) |
|---|---|---|
| Function (`CANON-01/fn-lines`) | 60 code lines | 80 |
| Test function | 80 | 150 |
| Type (`CANON-01/type-lines`) | 300 | 500 (Rust/Zig 400 / 700) |
| File (`CANON-01/file-lines`) | 400 | 800, **warn only** |
| Nesting (`CANON-05/nesting-max`) | warn at 3 | block at 4 or more |
| Cognitive complexity (`CANON-05/complexity`) | | warn above 15 |

Newer rules (see `topdown rules --table` for levels and scope): `CANON-05/recursion` and `CANON-05/complex-comprehension` (both warn; prefer a loop with an explicit stack or a named helper), `CANON-07/edit-narration`, `LLM-06/dead-param`, `LLM-01/trampoline`, `LLM-01/single-use-tiny` (fragments of 3 code lines or fewer with one caller), `CANON-02/io-call`, `LLM-02/quiet-fallback`, `LLM-02/discarded-error`, and `LLM-08/duplicate-function` (cross-file; `check` and `stop` only). Naming and shape calls: single-character names are allowed only as math coordinates (`x`, `y`, `z`, `w`, `u`, `v`); vague names (`data`, `item`, `result`) are flagged only in a scope past 15 lines; ternary chains hold at most 2 conditions; early returns and guard clauses are preferred.

Topdown is a verifier and advisor: it reports and explains, and you (or your agent) make every edit. It never rewrites source.

### Configuration, Adoption & the CI Ratchet

- **Per-file config:** each file is checked with its nearest `topdown.toml`; a package config inherits a repo-root `[workspace]` config (`inherit = true`) and layers `[[overrides]]` (path globs with `[rules]` levels and thresholds). Run `topdown config show <path>` to see exactly what applies to one file.
- **Proposals:** `topdown init` scans the repo and proposes `[boundaries]`, excludes, and rule levels; `--yes` accepts them, `--dry-run` previews, `--no-tier-tags` writes `require_tier_tags = false`, and `--baseline` also writes `.topdown-baseline.json`.
- **CI ratchet:** run `topdown check --baseline .topdown-baseline.json src/` in CI so only new findings fail. Refreshing with `--write-baseline <path>` refuses to add entries unless you pass `--accept-new`, so the baseline can only shrink by accident.
- **Event log and field testing:** the hook appends to a git-ignored `.topdown/events.jsonl`. `topdown triage --sample 20` samples findings for a `tp`/`fp`/`meh` verdict and `topdown report` summarizes block rate, hook timing and per-rule false-positive rates.

`topdown setup` also adds a Claude Code `SessionStart` hook that runs `topdown hook --event session-start`, so each session in a repository with a `topdown.toml` opens with the short style digest and other repositories stay silent (skip it with `--no-digest`; `topdown doctor` warns when a hook entry is missing or doubled).

### Optional: Auto-Check on Every Edit (`PostToolUse` Hook)

**Antigravity:** `topdown setup --agent antigravity` wires five hooks in `.agents/hooks.json` (`~/.gemini/config/hooks.json` with `--scope global`) through `topdown hook --harness antigravity`. Edit findings are handed to the agent before its next model call. The end-of-turn check sends findings back once and never restarts a turn you cancelled. Guarded commands always ask the human.

**OpenCode (version 2):** `topdown setup --agent opencode` writes one plugin (`.opencode/plugins/topdown.js`, or `~/.config/opencode/plugins/` with `--scope global`; use one scope, not both) plus the skills. Edit findings are added to the tool result. The end-of-turn check sends the findings back to the agent once, then lets the turn end. Guarded commands (`topdown trust`, pushes, hook edits) ask the human. Restart OpenCode after setup. OpenCode 1 is not supported.

Run `topdown setup` to wire `topdown hook` (and Topdown's bundled skills) into Antigravity, Claude Code, Cursor, or OpenCode locally or globally—or add `"command": "topdown hook"` directly to your harness hook config:

```json
{
  "hooks": {
    "PostToolUse": [
      {
        "matcher": "Edit|Write|MultiEdit",
        "hooks": [{ "type": "command", "command": "topdown hook" }]
      }
    ]
  }
}
```

The hook is differential: it compares each edited file with its `HEAD` version and judges only what the edit introduced. Set `[hook] block_on` in `topdown.toml`: `"new"` (default) blocks only findings new since `HEAD`, `"touched"` blocks any block-level finding in a function you touched, and `"all"` blocks every finding in the file. A `[hook] budget_ms` time budget (default 1500) bounds the check; when it runs out, or the `HEAD` version cannot be read, or a parse error leaves the file only partly checked, the hook prints a "partial check" / "could not fully check" notice instead of reporting a false clean pass. A parse error never blocks the edit hook or the stop hook (it may be a grammar gap): rules still run on the partial tree, block findings from the parsed part still block, and the event log records `partial`; `topdown check` keeps exit 2. In a `.svelte` file, a syntax error only in the markup (for example a bare `&`) keeps the `<script>` rules running and is reported as `syntax error in svelte markup`, which counts the file as a partial scope; an error inside `<script>` still fails that file's parse. Pre-existing findings are counted and never block.

For an end-of-turn check, `topdown setup --agent claude` also registers a Claude Code `Stop` hook running `topdown hook --event stop`, which checks the files changed since `HEAD` for findings new in the turn (including cross-file `duplicate-function`). If the stop hook itself crashes it fails closed once (exit 2, "Topdown itself failed", tell the human), then lets the session end on the retry (`stop_hook_active`); the crash is logged as `stop_crash` and `topdown doctor` shows the last one.

By default, `topdown hook` checks ancestor directories for `topdown.toml` so globally installed hooks stay silent in repositories without Topdown enabled; pass `topdown hook --always` to enforce everywhere. The hook exits `2` with refactor guidance on blocking violations (`warn` findings are advisory context, exit `0`) and appends a capped `--outline` summary on `CANON-01` or `LLM-08` failures. It supports `TOPDOWN_LOCK_CONFIGS=1` (off by default) to guard `topdown.toml`, `AGENTS.md`, `core/`, `languages/`, and `zones/` rule files, plus `CLAUDE.md` and `.cursor/rules/topdown.mdc`; The lock also makes `topdown config enable|disable|set|reset` exit `2`. It is a speed bump on the edit tools and the `topdown config` command only: it does not protect harness hook files (`.claude/settings.json`, `.cursor/hooks.json`, `.agents/hooks.json`) or direct shell edits, so `.github/workflows/topdown-escape-hatch.yml` is the real gate and gates rule overrides in PRs via `topdown-override-approved`. Note that `.claude`, `.cursor`, and `.codex` harness directories are excluded during directory walks while explicit file arguments (and single-file hook targets) still scan.

## Before vs. After

### Before — Unconstrained Agent Output ([`python_before.py`](examples/fixtures/python_before.py) · 10 violations)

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

Runs `topdown` against the example pairs in [`examples/fixtures/`](examples/fixtures/) to verify violations drop to zero after refactoring:

| Language | Before Violations | After Violations | Delta | Status |
|---|---:|---:|---:|---|
| Python | 10 | 0 | -10 | PASS |
| TypeScript | 4 | 0 | -4 | PASS |
| Rust | 3 | 0 | -3 | PASS |

## Legacy Codebase Audit, Full Refactor & PR Review

- **PR & Legacy Audit ([`skills/topdown-review/SKILL.md`](skills/topdown-review/SKILL.md)):** Use alongside [`guides/refactor-preflight.md`](guides/refactor-preflight.md) for `--changed` scans, `--xray` boundary inspection, Load-Calibrated Complexity & `LLM-06` pruning, the Review-Loop Circuit Breaker, implicit state-machine discovery, and `--receipt` Matching-Surface proof.
- **Full-Repo Refactor ([`skills/topdown-refactor/SKILL.md`](skills/topdown-refactor/SKILL.md)):** Follow [`guides/full-refactor.md`](guides/full-refactor.md) to snapshot preexisting violations (`--write-baseline`), generate the leaf-first queue (`--refactor-plan`), break Tarjan SCC `Cycles:`, climb `[Phase 0] -> L0`, tighten `[boundaries]` (`pure_dirs`, `shell_dirs`, optional `exhaustive_dirs = true`), burn down `--baseline`, run `Phase 3 Dead-Code Verify` tools, and prove on the matching `--receipt` surface.
- **Human-Only Audit ([`skills/topdown-audit/SKILL.md`](skills/topdown-audit/SKILL.md)):** A person runs `/topdown-audit` in Claude Code or OpenCode 2, or `@topdown-audit` in Antigravity, after an agent has worked for a while. It runs `topdown audit --since <commit>`, lists each risky move the agent made, then reads the diff for judgment calls Python cannot make. It is human-only, so it is installed only where the harness can keep it from the model: a hidden skill in Claude Code and OpenCode 2, a manual rule (`.agents/rules/topdown-audit.md`) in the Antigravity app and IDE. The Antigravity CLI does not support rule mentions: run `topdown audit --since <commit>` there.

Or paste this concise audit prompt into your coding agent:

```text
Audit this codebase using Topdown (skills/topdown-review/SKILL.md + core/base.md + matching languages/*.md and zones/*.md):
1. Run `topdown --changed=<base> --json .` (or `topdown <src> --json`) and `topdown --xray <target>` to inspect CANON-*/LLM-* violations, [io] imports, await_lines, error_sites, and unknown_edges.
2. Check Load-Calibrated Complexity (flag unmotivated caches/pools/abstractions), prune LLM-06 dead code, and apply the Review-Loop Circuit Breaker (cite concrete failure triggers; no one-way doors).
3. Find implicit state machines (parallel lifecycle booleans, phase-dependent nullables, scattered L0/UI mutations) and refactor into explicit discriminated unions/sum-type enums with pure L1-L2 transitions and thin top-down L0 orchestrators.
4. Run `topdown --receipt <target>` and verify on the matching Verification Surface (pure unit tests for L1-L3; unmocked executable runs for L0/I/O or UI).
```

## Contributing & License

Want to contribute a new language pack, zone profile, or checker? See [`CONTRIBUTING.md`](CONTRIBUTING.md).

Licensed under [MIT](LICENSE).
