# Topdown

**An opinionated, language-agnostic architecture and style guide for agent-accelerated codebases.**

Unconstrained coding agents tend to produce 300-line functions, deep nesting, tangled closures and untyped dictionaries. **Topdown** pairs a terse set of opinionated structural rules with standard linter configs and one tree-sitter checker so every file reads top-down like a technical memo. Topdown checks only its structural rules; behavior and maintainability still need judgment and tests. Adopt it as-is, fork it, or override directories via `zones/` and `topdown-ignore`.

## Quickstart

Install the CLI with `uv` (or run via `uvx`), or copy only the rule packs you need into your repo (~80–120 lines total):

```bash
uv tool install git+https://github.com/HughN7/topdown
topdown doctor        # verify Python, tree-sitter grammars, PATH, and config
topdown init          # interactive walkthrough (or `topdown init --yes` / `--write-agents`)
topdown setup         # add/switch local vs. global harnesses (Antigravity, Claude Code, Cursor, OpenCode, Generic AGENTS.md)
topdown uninstall     # remove hooks/skills cleanly (`--scope local|global|all`, `--remove-config`)
```

Or run without installing (`uvx --from git+https://github.com/HughN7/topdown topdown ...`), or configure manually:

1. **Managed rules block or manual `AGENTS.md`:** Run `topdown init --write-agents` to upsert a managed block into `AGENTS.md` (or `CLAUDE.md`), or copy [`core/base.md`](core/base.md), your language pack from [`languages/`](languages/) and any [`zones/`](zones/) profile.
2. **Non-destructive scan / agent-driven setup:** Run `topdown init --dry-run --json` (or `python3 -m topdown init --dry-run --json`), or point your coding agent at Topdown:
   > Read `https://github.com/HughN7/topdown` and run `topdown init --dry-run --json` on this repo, then run `topdown init --yes` without clobbering existing project settings.

### Troubleshooting

- **`python -m topdown` dies at startup with "Could not import runpy module" or "module 'types' has no attribute ...":** a file at your project root is named like a standard-library module (such as `types.py`). Use the `topdown` command there instead; the installed hooks already do.

## How It's Structured

Precedence: **`core/base.md` → `languages/<lang>.md` → `zones/<zone>.md` → `topdown-ignore`**

| Layer | Path | Purpose |
|---|---|---|
| **Core** | [`core/base.md`](core/base.md) | **Pre-Code Gate** (Question & Complete + Load-Calibrated Complexity) + 16 language-agnostic rules (`CANON-01..08`, `LLM-01..08`): top-down order (`CANON-01`), I/O shell / pure core, function bands (60 target, 80 cap; tests 80/150), type and file bands, nesting (warn at 3, block at 4), cognitive complexity (warn above 15), explicit types, no duplicate leaf primitives, no test-runner branching, human-gated overrides. |
| **Languages** | [`languages/`](languages/) | Idiom mappings + runnable linter configs (see support matrix below). |
| **Zones** | [`zones/`](zones/) | Optional directory-scoped overrides: **relaxing** rules where framework/systems mechanics require it ([`frontend-ui.md`](zones/frontend-ui.md), [`svelte-state.md`](zones/svelte-state.md), [`systems-hotpath.md`](zones/systems-hotpath.md)), **tightening** them for high-stakes code ([`security-critical.md`](zones/security-critical.md)), or throwaway spikes ([`prototype.md`](zones/prototype.md)). |
| **Checker** | [`topdown/`](topdown/) | One tree-sitter package: `topdown/core/` (pure rules, IR, graph, reports) and `topdown/shell/` (CLI, hooks, harness setup); `.github/workflows/topdown-escape-hatch.yml` gates `topdown-ignore` in PRs. |
| **Guides** | [`guides/refactor-preflight.md`](guides/refactor-preflight.md), [`guides/full-refactor.md`](guides/full-refactor.md) | Preflight boundary/lifecycle checklist + 4-phase leaf-first full-repo refactor workflow (`Phase 0`–`Phase 3`). |
| **Skills** | [`skills/`](skills/) | Daily workflow ([`skills/topdown/`](skills/topdown/SKILL.md)), PR/legacy audit ([`skills/topdown-review/`](skills/topdown-review/SKILL.md)), full-repo refactor ([`skills/topdown-refactor/`](skills/topdown-refactor/SKILL.md)), and a human-only audit ([`skills/topdown-audit/`](skills/topdown-audit/SKILL.md)) skills (`/topdown-audit` is human-only: Claude Code, OpenCode 2 and, as a manual rule, Antigravity); `topdown setup` bundles `./references/` packs into `topdown`;  `topdown-review` and `topdown-refactor` load packs on demand via `topdown rules`. |

### Language Support Matrix

| Language | Pack | Linter | Structural Checker (`topdown`) |
|---|---|---|---|
| **Python** | [`python.md`](languages/python.md) | Ruff | Yes (tree-sitter) |
| **TypeScript / JS** | [`typescript.md`](languages/typescript.md) | Oxlint / ESLint | Yes (tree-sitter) |
| **Svelte (`.svelte`)** | [`typescript.md`](languages/typescript.md) + [`svelte-state.md`](zones/svelte-state.md) | — | Yes *(`<script>` / `<script module>` blocks only. A bare `&` as in `<p>A & B</p>` is accepted; an unclosed `<div>` is reported as `path:line`.)* |
| **Rust** | [`rust.md`](languages/rust.md) | Clippy | Yes (tree-sitter) |
| **Swift** | [`swift.md`](languages/swift.md) | SwiftLint | Yes (tree-sitter) |
| **Go** | *(use `core/base.md`)* | golangci-lint | Yes (tree-sitter) |
| **C** | *(use `core/base.md`)* | — | Yes (tree-sitter) |
| **Zig** | *(use `core/base.md`)* | — | Yes (tree-sitter; needs the `topdown-arch[zig]` extra) |

*Using another language (Kotlin, C#, etc.)?* Point your agent at [`core/base.md`](core/base.md) plus a [`languages/*.md`](languages/) file as a template for a pack in your `AGENTS.md`, or open a PR per [`CONTRIBUTING.md`](CONTRIBUTING.md).

### Universal Tree-sitter Checker & Opt-In `CANON-02` Boundaries

One tree-sitter checker covers every language in the matrix above. Install with `uv tool install git+https://github.com/HughN7/topdown`, or run ephemerally via `uvx` (no PyPI release needed):

```bash
# Install globally via uv, or run ephemerally via uvx
uv tool install git+https://github.com/HughN7/topdown
uvx --from git+https://github.com/HughN7/topdown topdown src/
# Zig needs the optional language pack extra; every other grammar ships as a wheel
uv tool install --reinstall "topdown-arch[zig] @ git+https://github.com/HughN7/topdown"

topdown doctor [--json]                             # Check Python version, tree-sitter grammars, PATH, and topdown.toml
topdown config show|enable|disable|set|reset [key] [value]  # Rules are default-ON; e.g. `topdown config disable LLM-06/dead-private`
topdown init [dir] [--yes] [--write-agents] [--dry-run] [--force] [--baseline] [--tier-tags|--no-tier-tags] [--loop-names|--no-loop-names] [--json]  # Proposes a topdown.toml from a repo scan, managed AGENTS.md block
topdown setup [dir] [--scope local|global] [--agent antigravity|claude|cursor|generic|opencode|all] [--no-hooks] [--no-skills] [--dry-run] [--yes] [--json]
topdown uninstall [dir] [--scope local|global|all] [--agent ...] [--keep-agents-block] [--remove-config] [--dry-run] [--yes] [--json]
topdown rules [--list|--table [--json]|--digest] [<pack> ...] # List or print bundled packs; --table prints every rule with its default level; --digest prints the 11-line style digest
topdown config show <path>                          # Config for one file (nearest topdown.toml, [workspace], [[overrides]]); hooks judge the stricter of approved and disk
topdown hook [--always] [--event edit|stop]         # Built-in PostToolUse hook (edit) or end-of-turn check (stop); gated on topdown.toml unless --always
topdown triage [--sample 20] [--rule KEY]           # Sample findings into .topdown/triage.jsonl for a tp/fp/meh verdict
topdown report [--json]                             # Field report: block rate, hook timing, per-rule triage rates
topdown audit [path] --since <commit> [--json]      # re-checks everything changed since a commit with no caches and lists every risky move (waivers, config loosening, trust or ref moves); human-run backstop
topdown src/                                        # AST checks across every supported language + Svelte scripts (zero config)
topdown check --changed src/                        # Incremental adoption: only findings new since HEAD in changed files (or --changed=<ref>)
topdown check --strict src/                         # Promote warn findings to block (never the *-target rules)
topdown --outline src/                              # 1-second module outline (tier tags, spans, callers/callees)
topdown --xray src/                                 # Cross-boundary X-Ray: imports [io], await lines, error sites, unknown edges
topdown --refactor-plan [--churn] [--json] src/     # Local-import DAG, Tarjan SCC cycles, leaf-first phases, cognitive-complexity hotspots (--churn ranks by git churn)
topdown --write-baseline .topdown-baseline.json src/ # Snapshot preexisting violations into a line-shift-resilient multiset baseline
topdown --write-baseline .topdown-baseline.json --accept-new src/  # Without --accept-new a rewrite refuses to grow the baseline
topdown --baseline .topdown-baseline.json src/      # Ratchet checks against a baseline (suppresses preexisting multiset counts)
topdown --receipt src/                              # Deterministic Markdown PR verification receipt with Verification Surface
topdown --config topdown.toml src/                  # Adds opt-in cross-file CANON-02 I/O boundary checks
```

Topdown never treats non-coverage as a clean pass: `--json` reports `{ backend, coverage, violations, parse_errors }`; coverage counts and partial-scope limits (`svelte-script-only: markup/CSS/runes not analyzed`) print on `stderr` / `--receipt`. Exit codes: `0` clean or warn-only, `1` block-level violations, `2` usage/config/parse/internal errors, an explicit unsupported file, or a scan with no supported file (violations take precedence). A file that fails to parse is reported as `path:line`, counted as a `syntax-error` partial scope (`PARTIAL` in `--receipt`); other files are still scanned. `warn` findings never change the exit code; `--strict` promotes them to blocks except `*-target` rules. Reported paths are POSIX paths relative to the directory holding the governing `topdown.toml` (else the current directory), in every mode and in baseline files; targets under different roots print a warning. Directory walks skip harness/build directories such as `.claude`, `.cursor`, `.codex` (and `.git`, `node_modules`, `.venv`); explicit file arguments still scan.

- **Incremental adoption (`check --changed` / `--changed=<ref>`):** Scopes checks, `--outline`, `--xray`, `--refactor-plan` and `--receipt` to files changed in git (committed since `<ref>` plus uncommitted and untracked; bare `--changed` means `HEAD`). Only new findings show.
- **Full-repo refactor planner (`--refactor-plan [--json]`):** Builds the local-import DAG, flags import cycles via Tarjan SCC (`Cycles:`), orders files into a leaf-first `[Phase N]` queue, lists cognitive-complexity hotspots over 15 (`cc_hotspots`), summarizes X-Ray and `Verification Surface` status, and emits `Phase 3 Dead-Code Verify` commands. See [`guides/full-refactor.md`](guides/full-refactor.md) and [`skills/topdown-refactor/SKILL.md`](skills/topdown-refactor/SKILL.md).
- **Baseline ratchet (`--write-baseline <path>`, `--baseline <path>`):** Records existing violations in a line-shift-resilient multiset JSON file (`path`, `rule`, `category`, `message`, `count`) and filters matching counts in scans, `--changed`, `--json`, `--receipt` and `--refactor-plan`, so legacy debt can be frozen and burned down.
- **Debt and traceability checks** (an unlinked TODO is a traceability gap, not a bug): `CANON-08/stale-waiver` (unused `topdown-ignore` waivers), `CANON-03/type-laundering` (TS/TSX chained casts via `unknown`/`any`), `LLM-06/unlinked-todo` (`TODO`/`FIXME` comments without `#123`, `PROJ-42`, or URL links), and `LLM-06/dead-private` (unused private top-level functions; Python module-level `_name` is a warn, since a sibling module may import it).
- **Cross-boundary X-Ray (`--xray`):** Emits per-file `[io]` imports, `is_async`, `await_lines`, `error_sites` and `unknown_edges` / `module_unknown_edges` (timers, dynamic imports, lifecycle hooks, spawned tasks), as text or `--json`.
- **Matching-surface receipt (`--receipt`):** Its **`Verification Surface`** row separates pure changes (unit/property tests suffice) from I/O, UI, `shell_dir` or `[L0]`-tagged changes (an unmocked executable run is required; compile-only or mocked I/O is `INCONCLUSIVE`). See [`guides/refactor-preflight.md`](guides/refactor-preflight.md). `--receipt --json` emits one document (schema: `topdown/assets/receipt.schema.json`) with a per-function `needs_unmocked_run`: `true` when an I/O signal or an `[L0]` tag was found; `false` means only that no I/O signal was found, which is NOT proof of purity (aliased imports and helpers are missed). Treat `false` as unknown.
- **Class members in `--outline` and `--xray`:** Python, TypeScript, TSX and JavaScript classes list methods as `Owner.method` rows after the top-level functions; Swift and Rust member rows are owner-qualified too. JSON adds `members` (`--outline --json`: each row has `owner`; `--xray --json`: beside `functions`). Closures are not members.
- **5-language verify & dead-code discovery (`topdown init`, `--refactor-plan`):** Reads `pyproject.toml`, `package.json`, `Cargo.toml`, `Package.swift`, `.swiftlint.yml`, `.periphery.yml`, `go.mod` and `.golangci.yml` to surface `suggested_verify_commands` (`init --json`) and `suggested_dead_code_commands` (`--refactor-plan --json`; `Phase 3 Dead-Code Verify:` in text; `vulture`, `knip`, `cargo clippy --all-targets`, `swiftlint` / `periphery`, `golangci-lint`). It can upsert a managed block in `AGENTS.md` / `CLAUDE.md` (`--write-agents` / `--yes`); harness wiring is `topdown setup`.

Run `--outline` before adding helpers, to avoid `LLM-08` duplicate leaves. Tier tags are optional ([Tier Tags](#tier-tags-optional-l0)). Topdown **never assumes directory names**: cross-file `CANON-02` checks run *only* when you declare `pure_dirs` in `topdown.toml`, and once `[boundaries]` maps `pure_dirs` or `shell_dirs`, `exhaustive_dirs` defaults to `true` so `CANON-02/unmapped-dir` flags unmapped subdirectories (opt out with `exhaustive_dirs = false`). Every rule is default-ON; opt out with `topdown config disable <RULE>`:

```toml
exclude_dirs = [".svelte-kit", "migrations"]   # optional: skip generated code

[thresholds]
require_tier_tags = false       # optional: true keeps all four tier tags required
allow_loop_index_names = false  # optional: true allows i, j and k declared in a loop header

[boundaries]
pure_dirs = ["src/domain"]        # required to enable cross-file CANON-02 checks; a folder or an exact file path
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

For TypeScript, JavaScript, Svelte and Python, a `pure_dirs` or `shell_dirs` entry matches only the folder or exact file path you wrote (no matching on the tail of the path). Bare names that cannot be matched this way are not blocked; the coverage line counts them as `N imports not checked`. Verify commands follow `packageManager`, then the lockfile (npm, pnpm, yarn, bun).

`layers` and `[[boundaries.forbid]]` take globs (or bare folder names) relative to the config root. The finding sits on the import line and names both folders and the rule. Only imports that resolve to a scanned file are judged; unresolved ones are skipped, never guessed. Covered: Python, TS/TSX/JS, Svelte `<script>`, Rust `use crate::` paths, Go package imports, and Swift only when a folder is named after its module. It runs only in `topdown check .` and `topdown check --changed .`, which read the whole import graph, not in the per-edit hook, the Stop sweep, a single-path `topdown check <path>` or `topdown audit` (which reports removing a layer or forbid edge as loosening).

### Tier Tags (optional `[L0]`)

An `[L0]` comment above a function marks an entry point: a function with no callers in its file, or one called only by other `[L0]`s in that file. Nothing inside it calls back out to it. It is a depth claim, not a proof of purity. `require_tier_tags` defaults to false.

- **Per file.** Depth is counted inside one file (for class methods, inside one type). A call into another file is not an edge, so a chain stops at the file boundary.
- **Warnings.** With `require_tier_tags = false`, an untagged function that calls an `[L0]` in the same file gets `CANON-01/l0-caller` (warn), and a look-alike tag such as `[T0]`, `[L4]` or `[l1]` gets `CANON-01/tag-lookalike` (warn, advice: use `[L0]` or no tag). An `[L0]` never exempts the call-depth limit.
- **Not edges.** Module-level registrations, such as Svelte `$effect`, `onMount`, listener registration and markup event handlers, are not call-depth edges.

Upgrading: a project that never sets `require_tier_tags` sees a one-line notice, and its old `tier-tag` waivers become stale and block. To keep every tag required, set `require_tier_tags = true` under `[thresholds]` and approve your config to lock in `true` (push it, or a human runs `topdown trust`); unapproved, a disk edit back to `false` takes effect at once.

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

Text output groups findings by caller (each helper `path:line` stays; `--json` is unchanged). A test file's size is counted per test: each `describe`, `it`/`test` and hook callback is its own unit, named `[test] ` plus its title path (`[test] suite / test name`). A title that is not a plain string shows `#N`, which can shift. Recognised modifiers (TypeScript, JavaScript, Svelte only): `.each`, `.skip`, `.only`, `.todo`, `.concurrent`, `.runIf`, `.skipIf`, `.for`, `.if`, `.todoIf`.

Newer rules (levels and scope: `topdown rules --table`): `CANON-05/recursion` and `CANON-05/complex-comprehension` (warn; prefer a loop with an explicit stack or a helper), `CANON-07/edit-narration`, `LLM-06/dead-param`, `LLM-01/trampoline`, `LLM-01/single-use-tiny` (3 code lines or fewer, one caller), `CANON-02/io-call`, `LLM-02/quiet-fallback`, `LLM-02/discarded-error`, and `LLM-08/duplicate-function` (cross-file; `check` and `stop` only). Names: single-character names only as math coordinates (`x`, `y`, `z`, `w`, `u`, `v`; also `i`, `j`, `k` in a loop header with `allow_loop_index_names = true`); vague names (`data`, `item`, `result`) only in scopes past 15 lines; ternary chains of at most 2 conditions.

Topdown is a verifier and advisor: you (or your agent) make every edit. It never rewrites source (no `--fix`).

### Configuration, Adoption & the CI Ratchet

- **Per-file config:** each file is checked with its nearest `topdown.toml`; a package config inherits a repo-root `[workspace]` config (`inherit = true`) and layers `[[overrides]]` (path globs with `[rules]` and thresholds). `topdown config show <path>` shows the disk config for one file and names the origin (remote base, trust copy, defaults, or a git-ignored or uncommitted `topdown.toml`) wherever the approved config is stricter. The hooks use the stricter of the two, so a loosening on disk does not reach them until a human runs `topdown trust`.
- **Proposals:** `topdown init` and `topdown setup` ask about `pure_dirs`, `shell_dirs`, `exhaustive_dirs`, tier tags, order and loop names (existing config: `setup` asks only unset keys; `init` asks nothing unless `--force`; Enter writes nothing; `--yes` asks nothing), print the other settings, value and source, and warn (exit code unchanged) about unknown keys, missing pure/shell folders, an unreadable config and approval state; `doctor` checks the same. `init` proposes `[boundaries]`, excludes and rule levels; `--yes` accepts them, `--dry-run` previews (setup does not list unapplied proposals: run `topdown init --dry-run`), `--tier-tags` / `--no-tier-tags` set `require_tier_tags`, `--loop-names` / `--no-loop-names` set `allow_loop_index_names`, `--baseline` writes `.topdown-baseline.json`.
- **CI ratchet:** run `topdown check --baseline .topdown-baseline.json src/` in CI so only new findings fail. Refreshing with `--write-baseline <path>` refuses to add entries unless you pass `--accept-new`, so the baseline can only shrink by accident.
- **Event log:** the hook appends to a git-ignored `.topdown/events.jsonl`. `topdown triage --sample 20` samples findings for `tp`/`fp`/`meh` verdicts; `topdown report` summarizes block rate, hook timing and false-positive rates.

`topdown setup` also adds a Claude Code `SessionStart` hook that runs `topdown hook --event session-start`, so each session in a repository with a `topdown.toml` opens with the short style digest and other repositories stay silent (skip it with `--no-digest`; `topdown doctor` warns when a hook entry is missing or doubled).

### Optional: Auto-Check on Every Edit (`PostToolUse` Hook)

**Antigravity:** `topdown setup --agent antigravity` wires five hooks in `.agents/hooks.json` (`~/.gemini/config/hooks.json` with `--scope global`) through `topdown hook --harness antigravity`. Edit findings reach the agent before its next model call; the end-of-turn check sends findings back once and never restarts a cancelled turn. Guarded commands always ask the human.

**OpenCode (version 2):** `topdown setup --agent opencode` writes one plugin (`.opencode/plugins/topdown.js`, or `~/.config/opencode/plugins/` with `--scope global`; use one scope, not both) plus the skills. Edit findings are added to the tool result; the end-of-turn check sends findings back once, then lets the turn end. Guarded commands (`topdown trust`, pushes, hook edits) ask the human. Restart OpenCode after setup. OpenCode 1 is not supported.

`topdown setup` wires `topdown hook` and the bundled skills into Antigravity, Claude Code, Cursor or OpenCode, locally or globally; or add `"command": "topdown hook"` directly to your harness hook config:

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

The hook is differential: it compares each edited file with its `HEAD` version and judges only what the edit introduced. `[hook] block_on` in `topdown.toml`: `"new"` (default) blocks only findings new since `HEAD`, `"touched"` blocks any block-level finding in a function you touched, `"all"` blocks every finding in the file. `[hook] budget_ms` (default 1500) bounds the check; when it runs out, the `HEAD` version cannot be read, or a parse error leaves the file partly checked, the hook prints a "partial check" / "could not fully check" notice, never a false clean pass. A parse error never blocks the edit or stop hook (it may be a grammar gap): rules still run on the partial tree, block findings from the parsed part still block, and the event log records `partial`; `topdown check` keeps exit 2. In a `.svelte` file, a markup-only syntax error keeps the `<script>` rules running and is reported as `syntax error in svelte markup` (a partial scope); an error inside `<script>` fails that file's parse. Pre-existing findings are counted and never block.

For an end-of-turn check, `topdown setup --agent claude` also registers a Claude Code `Stop` hook running `topdown hook --event stop`, which checks files changed since its base for new findings (including cross-file `duplicate-function`). The base is the merge-base with the remote default branch, else the trust point. If there is neither and Topdown was set up here before, Stop reports the setup as unhealthy and counts every file as new; a repo that never used Topdown is compared with `HEAD`. It never uses the turn start. Findings identical to the session's last blocked Stop print as `path:line [RULE]` lines without hints, plus `same N findings as the last blocked Stop`; the exit code is unchanged. Git-ignored source files are not checked: Stop prints `N git-ignored source files were not checked` and never blocks; `topdown check .` and `topdown audit` do check them. If the stop hook crashes it fails closed once (exit 2, "Topdown itself failed"), then lets the session end on the retry (`stop_hook_active`); the crash is logged as `stop_crash` and `topdown doctor` shows it.

By default, `topdown hook` checks ancestor directories for `topdown.toml`, so global hooks stay silent in repositories without Topdown; `topdown hook --always` enforces everywhere. It exits `2` with refactor guidance on blocks (`warn` is advisory, exit `0`) and adds a capped `--outline` on `CANON-01` or `LLM-08` failures. `TOPDOWN_LOCK_CONFIGS=1` (off by default) guards `topdown.toml`, `AGENTS.md`, `core/`, `languages/`, `zones/`, `CLAUDE.md` and `.cursor/rules/topdown.mdc`, and makes `topdown config enable|disable|set|reset` exit `2`. It is a speed bump on the edit tools and `topdown config` only: harness hook files (`.claude/settings.json`, `.cursor/hooks.json`, `.agents/hooks.json`) and direct shell edits are not protected, so `.github/workflows/topdown-escape-hatch.yml` is the real gate for rule overrides in PRs via `topdown-override-approved`.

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

### After — Topdown structure (structural example, not an equivalent migration; [`python_after.py`](examples/fixtures/python_after.py) · 0 violations)

```python
# [L0] Orchestrator (I/O shell)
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

# Pure workflow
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

# Pure rule
def calculate_fee_cents(gross_cents: int, *, tier: str, min_fee_cents: int) -> int:
    if tier == "vip":
        return (gross_cents * VIP_FEE_BPS) // 10_000
    if gross_cents < SMALL_PAYOUT_THRESHOLD_CENTS:
        return min_fee_cents
    return (gross_cents * STANDARD_FEE_BPS) // 10_000

# Leaf primitive
def format_cents_usd(amount_cents: int) -> str:
    return f"${amount_cents / 100:.2f}"
```

### Before / After Violation Check (`python3 examples/verify_examples.py`)

Runs `topdown` against the example pairs in [`examples/fixtures/`](examples/fixtures/) to verify violations drop to zero. This checks structure only: zero violations does not prove the versions behave the same:

| Language | Before Violations | After Violations | Delta | Status |
|---|---:|---:|---:|---|
| Python | 9 | 0 | -9 | PASS |
| TypeScript | 4 | 0 | -4 | PASS |
| Rust | 3 | 0 | -3 | PASS |

## Legacy Codebase Audit, Full Refactor & PR Review

- **PR & Legacy Audit ([`skills/topdown-review/SKILL.md`](skills/topdown-review/SKILL.md)):** Use with [`guides/refactor-preflight.md`](guides/refactor-preflight.md) for `--changed` scans, `--xray` inspection, Load-Calibrated Complexity, the Review-Loop Circuit Breaker, state-machine discovery and `--receipt` proof.
- **Full-Repo Refactor ([`skills/topdown-refactor/SKILL.md`](skills/topdown-refactor/SKILL.md)):** Follow [`guides/full-refactor.md`](guides/full-refactor.md): snapshot violations (`--write-baseline`), generate the leaf-first queue (`--refactor-plan`), break `Cycles:`, climb `[Phase 0]` to `[L0]`, tighten `[boundaries]`, burn down `--baseline`, run `Phase 3 Dead-Code Verify` tools, and prove on the matching `--receipt` surface.
- **Human-Only Audit ([`skills/topdown-audit/SKILL.md`](skills/topdown-audit/SKILL.md)):** A person runs `/topdown-audit` in Claude Code or OpenCode 2, or `@topdown-audit` in Antigravity, after an agent has worked a while. It runs `topdown audit --since <commit>`, lists each risky move, then reads the diff for judgment calls Python cannot make. It is human-only, so it is installed only where the harness can keep it from the model: a hidden skill in Claude Code and OpenCode 2, a manual rule (`.agents/rules/topdown-audit.md`) in the Antigravity app and IDE; the Antigravity CLI has no rule mentions, so run `topdown audit --since <commit>` there.

Read-only audit prompt:

```text
Audit this codebase with Topdown, read-only: edit no file. Use skills/topdown-review/SKILL.md, core/base.md and the matching languages/*.md and zones/*.md.
1. Run `topdown --changed=<base> --json .` (or `topdown <src> --json`) and `topdown --xray <target>`; list the findings, [io] imports, await_lines, error_sites and unknown_edges.
2. Check Load-Calibrated Complexity: flag caches, pools or abstractions with no evidence of load. List LLM-06 dead code; do not delete it.
3. Look for implicit state machines (parallel lifecycle booleans, phase-dependent nullables, state changed from several handlers). Describe each and its problem; propose an explicit type only after showing it.
4. Run `topdown --receipt <target>` and list which Verification Surface rows need an unmocked executable run.
For each item, cite file:line. Remediation needs the maintainer's authorization.
```

## Contributing & License

Want to contribute a new language pack, zone profile, or checker? See [`CONTRIBUTING.md`](CONTRIBUTING.md).

Licensed under [MIT](LICENSE).
