# Changelog

## 0.15.0

### Behaviour changes users will feel
- `CANON-01/call-depth` now applies three narrow exemptions (first hop out of an uncalled Python `argparse.Namespace` handler root, one-statement pass-through/try-except guard wrappers, and trivial leaves with no local calls and at most 3 statements) and reports each over-limit chain once at its deepest still-over-limit node (`topdown/core/rules/canon01_depth_exemptions.py`).
- `topdown report` now requires `DEMOTE_MIN_BLOCKS = 20` before recommending `demote to warn` from `repeat_block_rate` (`topdown/core/report/fieldstats.py`).
- `topdown triage PATH` now scans `PATH` when explicitly provided instead of pulling stale findings from `.topdown/events.jsonl`; triage without `PATH` still samples the event log when present.

### Fixes
- `topdown triage` now keeps distinct findings sharing `(path, rule, symbol)` as separate records by including the normalized message (backward-compatible with legacy 3-tuple records).
- Baselined `CANON-01/call-depth` findings now surface again when a chain grows strictly deeper than the recorded baseline depth (`topdown/core/report/baseline.py`).
- Marked all five Antigravity CLI hook events live-verified in `guides/antigravity-hooks.md` with redacted live-capture fixtures in `tests/unit/test_antigravity_hooks.py` (N5).
- Pinned Python `CANON-03/escape-bag` remedy test confirming `dict[str, object]` is included in the message.

## 0.14.1

### Fixes
- Pinned `baseline` to the approved remote-base config in `topdown/shell/hook_basis.py` so on-disk `topdown.toml` edits cannot add or swap in a weaker baseline in hooks or Stop.
- Replaced the direct `tree_sitter_language_pack.get_parser` import in `tests/test_svelte.py` with Topdown's own `get_language_parser("typescript")` loader (fixing the nightly CI `ImportError`).
- Wrapped the overlong comment in `scripts/corpus/corpus_scan.py:72` (`E501`) and updated the stale `tier-notice-any-line-regex` mutant snippet in `scripts/mutate/mutants/tier-notice-any-line-regex.toml`.

## 0.14.0

### New
- Added opt-in `LLM-09` slop rule family (`LLM-09/vague-name`, `LLM-09/restating-comment`, `LLM-09/dead-branch`), implemented with pure tree-sitter checks and set to `off` by default.
- Added the public `topdown.api.check` Python library API (lazily exposed via `topdown.api` so `--version` avoids importing `tree_sitter` or `topdown.shell`).
- Added a versioned JSON output envelope (`schema_version: 1`) across JSON commands including `init`/`setup`, plus `topdown --version --json` (documented in `guides/json-contract.md`).
- Added `topdown rules --digest --max-lines` to bound style digest output.
- Added a `topdown.toml` baseline ratchet to track and prevent regressions in accepted findings.
- Added `guides/antigravity-hooks.md` locking the Antigravity hook payload/reply shape contract to synthetic fixture drift tests.

### Behaviour changes users will feel
- Shrank the managed `AGENTS.md` block to a 2-line pointer paired with the `SessionStart` hook, and added a versioned setup manifest; updated managed-block CLI examples and rule copy.
- `topdown setup --dry-run --json` now previews `hook_entry` and skips probing the home directory for local dry runs.
- `topdown doctor` now runs a hook self-check, and hook commands are lazy-imported.

### Fixes
- Respect `[hook] log = false` before writing `.topdown` state files, and skip `.worktrees` during discovery.
- Reduced repeated hook noise: deduped exit-0 Stop warnings, HEAD fallback on blocked Stops, `require_tier_tags` notices, count-only git-ignored notices, and `PREEXISTING_NOTE` (emitted only when the count changes), and narrowed `--outline` dumps.
- Avoided `tree_sitter` crashes on `--version` and when optional deps are missing; restored lazy config editor wrappers and `REINSTALL_COMMAND` in the CLI entry point.
- Broke a `cli`/`entry` import cycle and split LLM rule rows into `topdown/core/rule_rows_llm.py`.

## 0.13.0

### New
- Replaced numbered tier tags (`[L0]`–`[L3]`) with a single optional outer-layer comment tag `[entry]` (`[L0]` accepted quietly as a legacy alias; `[L1]`–`[L3]`, padded `[ entry ]`, and wrong-case `[Entry]`/`[ENTRY]` warn via `CANON-01/tag-lookalike`; supports `///` doc comments and `[entry]:`).
- Retired `require_tier_tags` across `topdown.toml`, `init`, `setup`, `config`, hooks, and `audit`: missing tags are never reported, legacy configs print a one-line notice (text/stderr only, never `--json`, scoped to the governing file or its inherited `[workspace]` root), and `--tier-tags`/`--no-tier-tags` flags act as deprecated no-ops.

### Behaviour changes users will feel
- `topdown config reset require_tier_tags` strips `require_tier_tags` from top level, `[thresholds]`, and every `[overrides.thresholds]` table at once, and refuses inline tables with exit 2 instead of silently succeeding.
- Fixed `CANON-01` outer-layer graph tracking (`effect_layer_of` now reads direct call edges, prunes transitively, and handles mutual `[entry]` cycles) and tightened `is_adapter` so an untagged caller calling an `[entry]` leaf consistently triggers blocking `CANON-01/tier-tag`.
- Clarified across specs and `topdown rules --table` that `[entry]` marks the outer layer only and never exempts `CANON-01/call-depth`.

## 0.12.0

### New
- `topdown config` on a terminal opens a settings menu. It shows each setting with its real value and where it comes from, shows the lines that would change, and asks before it writes. Piped or scripted use is unchanged.
- `topdown config set` now takes every setting key (not only rules and the old threshold keys), and checks the value before writing. Interactive `setup` offers the same menu after onboarding.
- The block Topdown writes into a project's `AGENTS.md` or `CLAUDE.md` (and the Cursor rule) tells agents not to change `topdown.toml` unless a person asked. It is a reminder, not a lock. To get it in an existing project, run `topdown init --write-agents` (Cursor rule: `topdown setup`).
- `topdown doctor` says when Topdown is an editable install.
- The README is much shorter, with four new guides (CLI, configuration, hooks, limits) holding the details.

### Behaviour changes users will feel
- Config edits (`config set`, `enable`, `disable`, `reset`, and the `setup` and `init` flags) now check the file before and after. If an edit would change anything but the one setting you asked for, Topdown refuses, names the setting to edit by hand, and leaves the file untouched.
- New refusals: a `topdown.toml` that is read-only, one in a read-only folder, or one that mixes line endings (or uses unusual line breaks). Nothing is replaced.
- A `topdown.toml` with all-CRLF line endings is now edited and keeps its CRLF; a missing final newline stays missing. The file keeps its permissions, and every write goes through a temporary file, so a failed write never truncates it.
- A `setup` or `init` flag that is refused (for example the edit would change another setting, or the file cannot be read or is read-only) exits 2 and leaves the file as it was. A flag that asks for the value already set still exits 0.
- Fixed a 0.11.0 slowdown: checking a file with thousands of functions took time growing with the square of their number (10,000 functions: about 25 s; 0.10.2 took about 2 s).
- Links in the guides that `topdown setup` copies into the topdown skill now resolve: to the skill beside it, or to the repository.
- `topdown report PATH` and `topdown triage PATH` use the log of the project PATH is in. Without a `topdown.toml` they read, and triage wrote, the log of the current folder.
- `topdown audit` now exits 2 (not covered) where it used to look clean:
  - a file it could not read (permission, not UTF-8) is named, never treated as missing or clean;
  - older commits that loosened `topdown.toml` and were skipped past the 50-commit limit;
  - a git-ignored file with an old timestamp that the edit log shows was changed after the commit is judged as new;
  - a loosened, deleted or new nested `topdown.toml` is listed as a move. This includes folders with their own `.git`: an empty or fake `.git` no longer hides one.

## 0.11.0

### New
- `CANON-01/l0-caller` (warn) and `CANON-01/tag-lookalike` (warn). With `require_tier_tags = false`, an untagged function that calls a written `[L0]` in its file gets the first; a look-alike tag (`[T0]`-`[T3]`, `[L4]`-`[L9]`, `[l0]`-`[l3]`) gets the second. `l0-caller` also covers methods of one type, except Go methods and one-line accessors.
- New setting `allow_loop_index_names` (default false): `i`, `j` and `k` declared in a loop header pass `LLM-03/single-char`.
- Setup and init end with a config report: the settings that differ from defaults with their source and the real `topdown config set` command, config checks (unknown keys in every table, missing folders, unusable files; warnings only), and one approval line that says whether the hooks will judge the file you see (approved, uncommitted, untracked, ignored, not on the base branch, trust point stale, no git). `config show` and `doctor` print the same report.
- Interactive setup and init ask the same config questions (shared code); agent-folder exclusion offers `.superpowers`. Setup skips the repo scan and points to `topdown init --dry-run` for the not-applied list (10.3 s down to 0.13 s).
- Test-callback units (`it`, `test`, `describe`, and `runIf`/`skipIf`/`for`/`if`/`todoIf` forms) are size units with `[test] ` title symbols; an accepted oversized test that is renamed blocks again.
- `topdown verify` picks the package manager from `packageManager`, then the lockfile, else npm, and runs yarn, pnpm and bun scripts and deno tasks with their own run command; `package.json` and deno config are read only inside the project and under 1 MiB.
- A repeated identical Stop block prints a short form; the first repeat after upgrading still prints in full. A non-blocking Stop line names git-ignored source files that were not checked.
- `CANON-01/order` text lines are grouped by caller. `topdown config show` shows the effective hook setting and boundary coverage.

### Behaviour changes users will feel
- `require_tier_tags` now defaults to false (it reversed the Wave 7 ruling); an explicit `true` behaves as before. Only the optional `[L0]` is taught. A one-line notice appears when `topdown.toml` never sets the key. Old tier-tag waivers (`[L1]`-`[L3]`) become blocking stale waivers: remove them. Topdown's own `topdown.toml` sets `true`. `[L0]` never exempts the call-depth limit.
- Boundary entries that name an exact file now block at once; entries are literal-or-glob and the most specific folder prefix owns a file. Imports that cannot be traced are counted in the coverage line as "imports not checked", a notice and not a block. TypeScript and Python imports resolve lexically.
- Baseline version 3: accepted findings survive a symbol change. Old `<module>` baselines and waivers are named stale. Triage records are offered again. Go receivers and nested classes name the waiver owner.
- `topdown audit`: every `topdown.toml` commit is judged through merges and side branches; at most 50 older loosenings are judged in full and the rest are named in one gap line; a `topdown.toml` git cannot read at an older commit is a read gap, not clean.
- `CANON-01` chains are sorted, so findings no longer depend on `PYTHONHASHSEED`. Unhealthy-setup Stop judges under built-in defaults as before.
- Setup refuses to edit a `topdown.toml` with non-LF line breaks, or an edit that would change another setting, and writes the file atomically (a failed write never truncates it); the message says "written", not "kept", when setup created or updated it.
- The config report states only what is true and lists only set values; a printed `config set` command is never wrapped.
- Nightly CI runs only `slow-suites`; `verify` and `declared-deps` are skipped there.

## 0.10.2

### New
- The human-only audit is now installed for OpenCode 2 (`/topdown-audit`, hidden from the model) and for the Antigravity app and IDE (`@topdown-audit`, a manual rule that loads only when a person mentions it; the Antigravity CLI has no rule mentions). Run `topdown setup` again to get it.

## 0.10.1

### New
- Antigravity is now fully wired: `topdown setup --agent antigravity` installs the end-of-turn check, the guard and the digest as well as the edit check, through `topdown hook --harness antigravity`. Edit findings now reach the agent before its next model call; Antigravity documents no way for the old hook (exit code 2) to show them. Run `topdown setup` again to upgrade.
- OpenCode support: `topdown setup --agent opencode` installs one plugin for OpenCode 2 (OpenCode 1 is not supported) (edit check, end-of-turn check, guard, digest) and the skills. `topdown doctor` checks the plugin, the audit lists edits to it, and a human is asked before an agent edits it or a file named `opencode.json` or `opencode.jsonc`. `topdown setup` now also detects OpenCode (`.opencode/`, `opencode.json`, `~/.config/opencode`).

## 0.10.0

### New
- New `topdown rules --digest`: prints an 11-line style digest (`core/digest.md`) meant to be always on in an agent's context.
- New opt-in rule `CANON-02/layer-import` (warn): import direction between folders you write in `topdown.toml`. `[boundaries] layers = ["app", "features", "shared"]` lets a folder import only folders listed after it, and `[[boundaries.forbid]]` (`from`, `to`, optional `allow`) bans an explicit edge. It runs only when one is written, never infers layers, reuses the refactor-plan import resolvers (unresolved imports are skipped), and reports at the import line. Partial: Python, TS/TSX/JS, Svelte, Rust, Go, and Swift only when a folder is named after its module. `topdown audit` flags a removed layer or forbid edge as loosened config. It runs only in `topdown check .` and `topdown check --changed .` (the whole project's import graph), never in the per-edit hook, Stop, a single-file check, or the audit.
- `topdown setup` (and `init`) install a Claude Code `SessionStart` hook that runs `topdown hook --event session-start`, which prints the digest only where a `topdown.toml` governs the session (like the edit hook; `--always` forces it); `topdown uninstall` removes it, and `--no-digest` skips it. Other harnesses are unchanged.
- `topdown doctor` checks for silent setup failures: each Topdown hook entry (edit, Stop, guard, SessionStart digest) present exactly once, installed skill files matching the packaged version, and the digest within its line budget. Problems are warnings that name the fix.
- `topdown check --receipt --json` now works (it was a usage error). It prints one JSON document: `status` (`clean`, `warn`, `block`), `complete`, `partial_scopes`, `parse_errors`, `violations_summary`, `baseline` (known and new counts, only with `--baseline`), and a `functions` array covering top-level functions and class members. Each function row has its declared tier, a `declared_surface` (`pure_tagged`, `io_tagged`, `untagged`), the observed `io_signals`, and `needs_unmocked_run`. That flag is true for any function with an I/O signal (I/O call, await, error site, dynamic edge) or an `[L0]` tag; a tier tag never lowers it, because tags are depth claims and not proof of purity. `false` is not proof of purity: aliased imports (`import subprocess as sp`), I/O through a helper function and injected clients are not seen, so treat `false` as unknown. Exit codes are unchanged. The schema ships as `topdown/assets/receipt.schema.json`.
- New `guides/where-code-lives.md` and a digest line: group code by feature, keep each test beside its code, and split pure logic from I/O inside a feature. This is advice only; no new check, and folder rules stay opt-in.
- Language packs can set their own default level for a rule. `topdown rules --table` lists each language whose default differs, and your `topdown.toml` still overrides it. No pack sets one yet, so no default changes in this release.

### Behaviour changes users will feel
- A `topdown-ignore` waiver is now tied to its owner (`Owner.method`), not the bare method name. If a waived method moves to a same-named method of another class, or the class that holds a waived method is renamed, that waiver becomes pending: it stops applying until a human re-approves it.
- Swift TCA: a `.run { }` closure restarts the nesting count only in a file that imports `ComposableArchitecture`. Projects that re-export TCA from one file (`@_exported import ComposableArchitecture`) may see deeper nesting counts in files that do not import it, so CI without a baseline can report new blocks.
- Swift: `dict["key"]!` and `value["key"] as!` are no longer exempt from `LLM-02/panic-unwrap`, so they now get the panic-unwrap warning.
- `topdown audit` now reports a rule that was loosened in the same change that cleared its violation as a `loosened_to_pass` move, which a human must approve. That check reads only the newest 50 commits in the audited range; when there are more, the audit prints a not-covered line saying so.
- `topdown audit` treats a git-ignored file as already there, not new, when its modification time is at or before the `--since` commit's time. A modification time can be set by hand or by copy and archive tools, so the audit prints a limit line: this is a stated limit, not proof that the file is old. Every such file that has block findings is named with its count, and untracked files that are not git-ignored always count as new.

### Fixes
- `topdown audit` names the remote-tracking and trust refs it has no reflog for, as one "ref moves not checked" line per namespace (non-failing), instead of reading that gap as clean.
- `topdown audit` no longer counts the refs a `git clone` creates (such as `refs/remotes/origin/HEAD`) as moves.
- The `SessionStart` digest prints only where a `topdown.toml` governs the folder (`topdown hook --event session-start`, `--always` forces it), so it no longer tells agents in unrelated repositories to run Topdown. `topdown setup` replaces an older `topdown rules --digest` entry instead of adding a second one.

### Tests and infra
- Mutation tests: one file per mutant under `scripts/mutate/mutants/`, and every mutant is caught by at least two tests.
- CI: each push runs a fixed sample of 60 of the 1,280 Stop/hook grid cells (`TOPDOWN_GRID_SAMPLE`). A nightly job runs the full grid and the larger fuzz and chaos budgets on Linux and macOS.
- About 105 user-facing messages moved into named constants. CLI output did not change (checked on 15 runs).

## 0.9.1

### Fixes
- CI: the audit's fetch-history test no longer depends on how a particular git version logs a fetch.
- `tree-sitter-go` minimum raised to 0.25.0: older grammars parse a Go function body without the statement list the rules expect, so two statements on one line were missed.

## 0.9.0

### New
- New `topdown audit [path] --since <commit> [--json]`: a human-run backstop. It re-checks every file changed since the commit from scratch, with no caches, and lists each risky move the agent made: waivers added or moved, config loosened, trust or ref moves, and more. It exits `0` when clean and `2` when there is something to review or something it could not read.
- New `/topdown-audit` skill, human-only and for Claude Code only. A person runs it after an agent has worked for a while; it runs the command, then reads the diff for judgment calls Python cannot make. Agents cannot start it, and no other harness installs it.
- The audit skill's checklist gains item 19: were functions retagged to `[L0]` to clear tier-tag findings, and do they really belong in the effect or entry layer?
- `--outline` and `--xray` list class methods as `Owner.method` rows (Python, TypeScript, TSX and JavaScript; Swift and Rust member rows are owner-qualified). The JSON output gains a `members` array.
- A pack's tree-sitter grammar that downloads on first load says so on stderr.
- Hook: when the approved order direction differs from the one `topdown check` uses, the agent's context says so.
- Docs: the `frontend-ui` zone has a per-folder nesting band example.

### Behaviour changes users will feel
- Methods that a protocol or trait forces a type to implement (a Swift protocol requirement, a Rust trait method) now count in call depth, like any other method. Projects that run `topdown check` in CI without a baseline may see new call-depth blocks after upgrading. To adopt, write the baseline once with `topdown check --write-baseline .topdown-baseline.json src/`, then run CI with `topdown check --baseline .topdown-baseline.json src/` so only new findings fail. Add `--accept-new` if the baseline file already exists. Edit hooks and Stop compare against the base commit, so existing chains are not reported as new.
- Swift `as!` (a forced cast) now gets a `panic-unwrap` warning, like `try!` and `!` already do. A `Task { try? await ... }` whose result is dropped now gets a discarded-error warning.
- Rust: `Err(_) => None` is no longer warned in a function that returns `Option`, where that `None` is the function's own "no value" answer. The same arm in a function that returns `Result` or another type is still flagged.
- TCA: `Reduce { }`, `.run { }` and `Effect.run { }` closures restart the nesting count, like `Task { }`. A plain `x.run { }` on an unknown receiver still counts.
- SwiftUI: inside a view body, an action closure (an `.on*` modifier, a `Button` trailing closure, or a closure passed as `action:`) restarts the nesting count and counts its own nesting. `ForEach`, `label:` and `Menu` content stay flat.
- A `some ToolbarContent` body is a SwiftUI builder, so its `if`s stay flat, like `some View` and `some Scene` already do.
- Escape bags: Swift values an Apple API dictates (SecItem queries, `userInfo`, monitor tokens) no longer block, and a `dyn Any` in a Rust callback's parameter list is not an escape bag.
- Stop re-checks the edits this session's hook blocked, including git-ignored files that git cannot see. Only this session's blocks count, so another session's clean Stop no longer clears them.
- Git calls in the hooks share a 12 s limit, inside the agent harness's 15 s budget. A git that goes silent is named, and Stop fails closed on it, with the same retry escape as a crash.
- `gh repo sync` now asks for approval, like other push-class commands.
- Stop hook: an internal crash (not your code) now fails closed with exit 2 and "Topdown itself failed ... tell the human" on the first attempt; on the retry (`stop_hook_active`) it exits 0 with a loud message so it cannot loop. Each crash is logged as a `stop_crash` event and `topdown doctor` shows the last one.
- Tier tags: an `[L0]` whose direct callers are all `[L0]` (or none) is valid at any height, and depth below it is counted from it. Before, such a tag was rejected once it sat deeper than the allowed chain.
- A waiver moved onto other code is pending again. An approved waiver is tied to the symbol it was approved on, so moving it onto different code needs a new approval.

### Fixes
- Svelte: a syntax error that sits only in the markup (for example a bare `&` in the template) no longer silences the `<script>` checks. Those rules keep running, the file reports `syntax error in svelte markup`, and the file counts as partial. An error inside `<script>` still fails the file.
- Svelte: a bare `&` in markup text now parses clean.
- TypeScript: constructor parameters marked `private`, `public`, `protected`, `readonly` or `override` declare fields, so `LLM-06/dead-param` no longer flags them.
- Overlapping scan paths (for example `topdown check sub sub/file.ts`) count each real file once. A file named on the command line always wins over a directory walk, whatever the argument order.
- macOS: the per-run git lookup is keyed by the real directory, so the `/var/...` and `/private/var/...` spellings of one repo share one answer instead of costing two git calls.
- Swift `encode(to:)` on two Encodable types with the same body is no longer a duplicate leaf: the protocol fixes that shape. Private helpers and methods the protocol does not require still count.
- A parameter and a return type that are both escape bags on one line report once, with the parameter, instead of twice.
- Swift `LLM-06/dead-param` counts more ways a parameter is read, and skips signatures a protocol imposes, such as `init(rawValue:)`.
- Stop: a parse error never blocks, as the docs already said. Stop prints its non-blocking "could not fully check <file>: parse error at line N" line instead.
- A missing file whose path has a space no longer aborts the whole batch read.
- `topdown audit` flags another worktree only when it has uncommitted changes or commits the audited HEAD does not reach. A clean worktree already merged into the branch is not flagged.
- Stop's cached verdict for a new file is re-judged when the renames or deletions it was compared against change.
- When no base commit exists, the message names the real cause: another worktree's trust point, or remotes without `origin`.
- Large runs are faster: call-chain depth is linear and six quadratic scans are gone. Stop reuses its cross-file duplicate result when no file, config, base commit or grammar it depends on has changed.
- A tier that the all-pairs path walk could not finish is shown as unknown, not guessed.

### Tests and infra
- `scripts/mutate/mutate.py` plants known bugs and records which tests catch each one; CI runs `mutate.py --check`, which confirms each planted snippet occurs exactly once.
- Ten property tests use Hypothesis, now a `dev` extra.
- New fuzz tests (`tests/fuzz/`) feed mutated code and corrupt state to the checker; new chaos tests (`tests/chaos/`) inject git failures, killed processes and races.
- A generated grid of 1,280 hook, Stop and trust cases runs in the slow tier (`TOPDOWN_SLOW=1`).
- Vacuous and duplicate tests were cut or merged; per-language wording checks now compare message constants; CI fails on duplicate tests.
- Every documented audit limit has exactly one checklist line, checked by `tests/unit/test_audit_limits.py`.
- Corpus limits were recalibrated for `LLM-06/dead-param` and `CANON-03/escape-bag` after the false-positive fixes.
- CI lints `scripts/` with ruff.

## 0.8.0

### Hook (tamper-proof)

- Both hooks compare against one shared base: the merge-base with the remote default branch (`origin/HEAD`, else `origin/main` or `origin/master`), else the trust point, else `HEAD` with a notice. Unpushed commits count as new, so committing no longer turns a block into silence.
- A finding whose measured value grew (more parameters, deeper nesting, more lines) counts as new even when the rule already fired at the base.
- `topdown init` records a trust point (`.topdown/trust.toml`: commit plus a hash of the config it wrote); `topdown trust` moves it to the current commit and config as the explicit approval step for local-only repos. Without a remote, a tampered or unreachable trust record never falls back to `HEAD`; it is reported and every file counts as new.
- Config is tighten-only in hooks: for every rule level and threshold the stricter of the base-ref config and the on-disk config applies, including nested `topdown.toml`, `[workspace]` and `[[overrides]]`. `budget_ms` has a floor of 500. An invalid config blocks at Stop.
- A `topdown-ignore` waiver added since the base does not apply in hooks; waivers already at the base do. Waiver reasons need at least three words, block messages no longer show waiver syntax, and the Stop message lists pending waivers.
- Stop reports bypass moves it can see cheaply: a moved or deleted trust point, a changed base ref or remote, an active `TOPDOWN_*` override.
- Stop is faster: a clean tree takes about 0.5 s, a 90-file change about 10 s, with a 40 s whole-stop budget and a visible "incomplete: N files not checked" notice instead of a silent timeout. Duplicate detection reuses a per-file cache.
- Stop works from the git root, keeps judging other files when one config fails to load, and skips files no config governs.

### Swift and Rust

- `order = "callers-first" | "callees-first"` sets the project's order direction (per package, not inherited, not in `[[overrides]]`); the message flips to "move X above", the managed AGENTS block states the direction, and `topdown init` measures the existing direction and proposes it.
- Reads of Swift computed properties and zero-argument accessors of three lines or fewer create no order edges.
- `CANON-01/tier-tag` and `CANON-01/call-depth` apply to methods (calls through `self.` and `Self::`); protocol and trait requirements, UI-element members (`body`, `render`) and short accessors are exempt. `topdown outline` prints Swift and Rust members.
- `LLM-08/duplicate-function` sees methods; `LLM-01/single-use-tiny` counts only same-type calls and exempts accessors, `default()` and imposed hooks.
- Escape bags: Swift and Rust stored fields, computed properties, and same-file type aliases flag; `weak` and `unowned` references and Apple-imposed `@IBAction` senders are exempt; `[AnyHashable: Any]` warns.
- `CANON-05/nesting-max` counts closures that hold control flow or another closure; one-expression closures and GPUI builder closures add nothing.
- Recursion: Swift direct self-calls and operator-wrapped mutual recursion are found; implicit-member calls such as `.init()` no longer read as recursion.
- Imposed signatures: a callback reference no longer silences arity and escape-bag on block rules (it demotes to warn); Swift stdlib marker protocols (`Sendable`, `Codable`, `Equatable` and similar) impose only their own requirements; private Swift members and Rust inherent-impl methods are never imposed; a Swift implicit return counts as a read of its parameter.
- `LLM-02` gaps closed for Swift and Rust: `try!`, `catch { _ = error }`, `Err(_)` defaults and typealias erasure bags.

### Honesty

- `topdown check` prints `N blocking, M advisory`.
- A missing grammar is labelled `partial: grammar-unavailable`; a syntax-error line number is the first error node, not the root.
- Hook and Stop output show one line per distinct warn rule, rarest first, then a count; the managed AGENTS block, Cursor rule and skill state the six taste rulings and the current numbers.
- Every install instruction uses `uv tool install git+https://github.com/HughN7/topdown`.

### Rules

- New `CANON-05/guard-clause` (warn): flags an `if`/`else` that should be an early return; skipped on partial parses.

### CLI

- `topdown init` writes the order direction and the trust point, and does not write `max_nesting_depth` or the `config disable` hint.
- Corpus tooling: `limits` refreeze, locked held-out pins, drift floors, per-language slop fixtures, taste report.

### Limits

- Eleven corpus bands refrozen for intended rule changes: arity (C, Python), escape-bag (Rust, Swift), nesting depth and max (Rust, Swift), single-use-tiny (Python, Rust), Swift dead-param.

### Post-audit fixes

- Setup health check: Stop blocks an unhealthy setup (missing or unreadable config, deleted trust point, a base it cannot find) with the exact problem line, and `topdown doctor` shows the same verdict.
- The trust point is backed up in git per worktree. A deleted trust point blocks until a human re-approves it, and `topdown init` never moves an existing trust point.
- Approve/deny prompt: in Claude Code, a PreToolUse "ask" now stops `topdown trust`, `init --force`, uninstall, removing Topdown state, `git push`, remote and ref changes, `gh repo create --push`, `gh pr merge`, and edits to `.claude/settings*.json` until the human answers. Rerun `topdown setup` on an older install to get it.
- Stop speed: this turn's files are judged first, verdicts are cached, and one deadline sits under the hook timeout. A check that did not finish blocks instead of passing.
- Member rules: an accessor is a single value expression that calls no other member and changes nothing. Protocol and trait requirements, and Rust trait default methods, are judged like any other method.
- Framework closures (Swift concurrency and SwiftUI, GPUI methods on `cx` or `window`) start a fresh nesting count.
- Agent-facing text never suggests an escape; changing rules or approving code is described as something a human does.


## 0.7.0

### Rules

- `CANON-05/recursion` (warn): flags direct and mutually recursive functions; a depth or limit parameter that the recursive path decrements or compares silences it.
- `CANON-05/complex-comprehension` (warn): flags Python comprehensions with more than one `for`, more than one `if`, a nested comprehension, or an inner conditional; flags Rust, TS, JS and Swift iterator chains of five or more adapter calls.
- `CANON-05/complexity` (warn above 15): cognitive complexity per function; `else if`, ternaries and labeled jumps add to it.
- `CANON-05/nested-ternary`: a flat `else` chain holds at most two conditions; a third flags.
- `CANON-05/nesting-max`: warns at depth 3, blocks at 4; SwiftUI and GPUI builder closures add no nesting.
- `CANON-05` line-packing: inline bodies flag in all languages, except single-jump guards (`if (x) return;`) and Zig single-line `if`.
- `CANON-01` bands: function 60 target / 80 max; test function 80 / 150; type 300 / 500 (Rust and Zig 400 / 700); file 400 / 800, warn only; `<module>` over 80 top-level code lines blocks.
- `CANON-01` categories split into `fn-lines`, `type-lines`, `file-lines` and their `*-target` rows; bare `CANON-01` and `CANON-05` labels are still accepted.
- `CANON-02/io-call`: flags I/O in pure code, matched on the callee path, one finding per call; Swift `Date()` and `Date.now`, Rust `Instant::now`, `print!`, `dbg!` and `eprintln!` count; dynamic `import` does not.
- `CANON-03` arity: 4 positional parameters (5 for C); keyword-only Python parameters are not counted.
- `CANON-03` escape-bag and type-laundering: erasure types (`Any`, `any`, `interface{}`, `void*`, `dyn Any`, `AnyObject`, `object`) flag, including as type arguments; chained `as unknown as` casts in TS and TSX flag.
- `CANON-07/edit-narration` (warn): flags comments that narrate the edit ("previously", "now").
- `LLM-01/trampoline` (warn): a function that only forwards to one project function with the same parameters.
- `LLM-01/single-use-tiny` (warn): one-caller fragments of three code lines or fewer; helpers returning UI elements are exempt (pending user confirmation).
- `LLM-02/quiet-fallback` (warn): swallowed errors and silent defaults; CLI error exits (non-zero literal, `sys.exit`, `process.exit`, `exit`) are exempt.
- `LLM-02/default-fallback` (warn): flags only swallowed Results; `try? Task.sleep`, Rust `env::var(..).ok()` and saturating `try_into().unwrap_or(CONST)` are exempt.
- `LLM-02/discarded-error` (warn): Rust `let _ = fallible();` and `.ok();`, Go `_ = f()` on an error-returning call, Zig `catch {}`; common idioms are exempt.
- `LLM-02/empty-catch`: catch-all handlers only; specific error types are exempt; an intent comment of three or more words makes a catch non-silent.
- `LLM-03` vague names (`data`, `item`, `result` and similar): flagged only in scopes past 15 code lines; loop-scoped bindings are exempt.
- `LLM-03` single-character names: flagged in all languages except `_` and the `self`, `cls` and `this` receivers; `x`, `y`, `z`, `w`, `u` and `v` are allowed only in math-shaped scopes.
- `LLM-05/gaming-name`: helper-suffixed names flag only one-caller helpers of five lines or fewer.
- `LLM-06/dead-param` (warn): unused parameters; Rust inline format arguments and Swift conformance declared on the main type count as reads.
- `LLM-06/dead-private`: Python module-level `_name` is warn only.
- `LLM-07`: test-branching fires on reads of test environment flags, not on assignments.
- `LLM-08/duplicate-function` (warn, cross-file, `check` and `stop` only).
- Test code: test containers (XCTestCase subclasses, `@Suite` types, Rust `#[cfg(test)]` modules) are exempt from the type band; Rust test attributes match any name ending in `test`; `*Test.swift` is no longer a test glob.
- Generated files are skipped when a generated marker sits in the leading header comment; explicitly named generated files are still checked.
- `*.docc` documentation bundles are skipped by discovery.

### Hook

- `[hook] block_on`: `new` (default) blocks only findings absent at `HEAD`; `touched` blocks block-level findings in edited units; `all` blocks every finding in the file.
- `[hook] budget_ms` (default 1500): an overrun prints a "partial check" notice instead of a false clean pass.
- A parse error never blocks the edit hook or the stop hook, whether the edit introduced it or `HEAD` already had it: the agent gets "could not fully check <path>: parse error at line N (may be a grammar gap); rules ran on a partial tree", block findings from the parsed part still block, and the event log records `partial`. `topdown check` and `check --changed` still exit 2 on a parse error. A parse error never reports green.
- Renamed files resolve their `HEAD` path; a plain `mv` of an untracked file counts as a rename when at least half its unit fingerprints match a deleted file.
- Deletion-only edits are attributed to the unit that contains the deletion point.
- Git failures other than "path not in HEAD" report "could not check" rather than "untracked".
- `topdown setup --agent claude` registers a `Stop` hook running `topdown hook --event stop`, an end-of-turn check that includes cross-file duplicate-function.
- The stop check scans from the governing config root (or the git root), not from the payload working directory.
- Non-blocking output is `systemMessage` JSON on exit 0; an internal crash exits 0 with a "Topdown stop check crashed" message.
- Reinstalling the Stop entry keeps user-added fields such as `timeout`.
- Events append to the git-ignored `.topdown/events.jsonl`; event and triage logs always end each record on its own line.

### CLI
- C grammar ships as the `tree-sitter-c` wheel (no language pack needed); Zig is an optional extra (`topdown-arch[zig]`), and `topdown doctor` reports it as an optional warning, not a failure.

- `topdown triage [--sample N] [--rule KEY]`: samples findings into `.topdown/triage.jsonl` for `tp`, `fp` or `meh` verdicts.
- `topdown report [--json]`: aggregates scan, event and triage data into block rate, hook timing, per-rule triage rates and promote or demote thresholds; never recommends promoting a `*-target` row.
- `topdown rules [--list | --table [--json]]`: prints each rule with its default level.
- `topdown doctor`: grammar provenance and ABI checks; `--prefetch` downloads grammars; diagnostics never download.
- `topdown check --changed`: reports only findings new since the ref; `duplicate-function` runs over the full scan set.
- `topdown check --strict`: promotes warn findings to block, except `*-target` rules.
- `--changed` with `--write-baseline` is a usage error (exit 2).
- Exit codes: `0` clean or warn-only; `1` block violations; `2` usage, config, parse or internal errors, including parse errors alongside warn-only findings.
- Baselines: v2 keys (`path`, `rule`, `category`, `symbol`); v1 baselines still read; moved files are not growth; one baseline spans nested configs; a corrupt baseline blocks the write (exit 2).
- `topdown init`: proposes rule levels from a brownfield scan; never overwrites an existing `topdown.toml`; `--no-tier-tags` edits that file in place; `--baseline` works in monorepos.
- `topdown config show <path>`: effective config for one file, with `[[overrides]]` from each layer and their origin.

### Config

- `[rules]` levels accept `block`, `warn`, `off`, `default` or booleans; booleans resolve at lookup, and `config show` echoes the value as written.
- `[[overrides]]` globs resolve relative to the config that declares them; package overrides append after inherited ones, so later entries win.
- `[workspace]` inheritance merges per key, with `extend_` list keys; the search stops at the repository root.
- Legacy spellings (`complexity_mode`, `max_module_code_lines`, `max_nesting_depth`, `max_function_lines`, `max_arity`, `[thresholds] file_lines`) normalize to canonical keys in each layer before merging.
- Explicit size settings override the built-in per-language bands.
- `require_tier_tags = false` is honored; the tier-tag rule is excluded from init proposals and governed only by that setting.
- Setting a bare `RULE` to any level clears its `RULE/*` children, as `disable` does.
- `[hook]` accepts `block_on`, `budget_ms` and `log`.
- `config show --json` no longer reports `max_module_code_lines` or `max_module_functions`; it reports bands instead.

### Calibration

- Precision waves against the calibration corpus removed false positives with evidence-based exemptions; heuristics that could silence a block rule on a guess now demote to warn.
- Imposed signatures are recognized per language: Rust `extern "C"` and `#[no_mangle]`, Swift `@objc` and framework superclass overrides, Go `//go:linkname`, Zig `export fn` and `callconv(.c)`, and same-file Python and TS overrides.
- Escape-bag and type-laundering skip JavaScript, which has no type annotations.
- Calibrated limits: arity 4 (C 5), cognitive complexity 15, vague-name gate 15 code lines.
- A dodge suite of 153 minimal violation and gaming snippets runs per block rule and language.
- Recall floors per language (`floors.json`); held-out pins for Rust, TypeScript and Swift measure but never gate.
- The corpus harness is committed as scripts and pinned metadata only; no corpus source enters the repository.

### Docs

- `core/base.md` reworked with checked, partial and taught labels per rule.
- Language packs aligned with engine behaviour: nesting, arity, generic depth, ternary and default-fallback wording.
- README and guides synced to the current behaviour.
- Self-check gate names the cognitive-complexity limit of 15.
- Tests fail if rule labels in the docs drift from the rule table.

### Rulings

User rulings:

- (user) No single-letter idioms: every single-letter binding flags, including Go receivers and module-scope bindings; only `_`, `self`, `cls` and `this` are exempt; generic type parameters are not bindings.
- (user) `x`, `y`, `z`, `w` (and `u`, `v`) are exempt only in math-shaped scopes (numeric-typed parameters or bindings, or vector, point or matrix names); loop indexes still flag.
- (user) Vague-name exemptions cover loop-scoped bindings: for-in variables, iterator closure parameters, Rust `while let`, Go range variables and Zig captures.
- (user) The vague-name 15-line gate is kept.
- (user) Recursion is discouraged, not banned: `CANON-05/recursion` warns, its message leads with "rewrite as a loop with an explicit stack or queue", and a depth parameter silences it.
- (user) Complex comprehensions are discouraged: one `for` and at most one `if`; the message suggests an explicit loop or a named helper.
- (user) `single-use-tiny` flags only bodies of three code lines or fewer, with one caller and no branch.
- (user) A flat `else` chain may hold at most two conditions; a third flags with a switch, match or lookup-table suggestion.
- (user) Early returns and guards are strongly preferred: C one-line jump guards are exempt in all languages, and Swift `guard` adds no cognitive complexity.
- (user) Topdown never edits source; it reports and explains only.
- (user) `complexity_mode` maps to the `CANON-05/complexity` level: advisory warns, error blocks, off is silent.
- (user) Cognitive complexity is a current rule in the docs, not a stale one.
- (controller) Parse errors never block in hook and stop modes (valid GPUI, Swift and regex-literal code trips the grammar); they are a partial-check notice. This reverses the earlier ruling that an introduced syntax error blocks.

Bands, order and scope:

- `<module>` over 80 top-level code lines blocks, so one-shot scripts over 80 lines now exit 1; flagged for review.
- Test containers are exempt from the type band entirely, helpers included; a production type with a test-gated member is not exempt.
- The signature line counts toward the function band only when code follows the opener.
- A waiver naming a band's max category also covers its target category.
- Same-name overloads are one order unit; the test-path order exemption applies to method domains only, so free functions in test files are still order-checked.
- Zig test blocks take the test function band; Swift local computed properties count as nested functions (warn).
- Nested-function counting includes only named declarations; nested functions are off in C; C `?:` is not nesting; `#[cfg(...)]` platform shims are exempt.
- Legacy `max_nesting_depth = N` maps to the band max, so it blocks at N+1; explicit user settings override built-in per-language bands.

Arity and escape-bag:

- Swift caller-context defaults (`#file`, `#line`, `#function` and similar) are not counted toward arity.
- Escape-bag exempts `printf`-style variadics and stdlib-mandated method names (Go `Error`, `String`, `MarshalJSON`; TS `toJSON`; Swift Apple delegate methods).
- Metatypes (`Any.Type`, `AnyClass`) are not erasure; an `Any` parameter opened in its body (`as?`, `as!`, `Mirror(reflecting:)`, `type(of:)`) demotes to warn; one finding per parameter.
- Escape-bag targets erasure only: typed dynamic-data sums such as `serde_json::Value` are not escape bags; Rust `dyn Any` parameters are exempt only in `as_any` and `into_any` downcast helpers.
- `Record<K, unknown>` and index-signature `unknown` stay exempt; `any` as a type argument flags (`Array<any>`, `list[Any]`).
- `as unknown as T` where `T` is an enclosing type parameter demotes to warn; type-guard functions, `===` and `!==` operands and `typeof` feature checks are exempt; TS feature-detect casts on `globalThis`, `window` and `navigator` are exempt; test files are exempt.
- Swift bare `Any` and `AnyObject` parameters flag.
- Python keyword-only parameters do not count toward arity; one arity finding per function.

Imposed signatures and callbacks:

- A function name counts as a callback reference only with real evidence: passed as an argument, or placed in a literal or registration call; bare assignment, member access and shadowed names do not count.
- A signature family needs three or more same-container siblings with identical parameters, at least one of them callback-referenced.
- Unresolved supertypes (not declared in the file) demote findings to warn rather than silencing them.
- A Python override is exempt only if its parameters do not widen the base's; Python protocol dunders are stdlib-mandated.
- Same-file TS and JS overrides are exempt; Swift conformance declared on the main type uses the protocol's members when the protocol is in the file.
- Imposed signatures also cover Swift `@objc` methods, framework superclass overrides (`NS*`, `UI*`, `WK*`, `AV*`), Go `//go:linkname`, Zig `export fn` and `callconv(.c)`, Python abstract methods that only raise `NotImplementedError`, and Rust `extern "C"` and `#[no_mangle]` functions.
- Accepted gap: C prototypes declared only in a header are not seen in single-file mode, so callers above their callees are flagged; a local forward declaration fixes it.
- Accepted gap: Rust descendant-module references are not resolved in `check` and `stop`, so `dead-private` may miss helpers in those files; resolving them is deferred.

Line packing and cognitive complexity:

- Single-jump guards (`if x: return`, `if (x) break;`, `if (err) return err;`) are not packing in any language; a C macro-invocation statement block is not packing.
- Zig single-line `if (c) stmt;` is exempt as canonical `zig fmt` output.
- A block-opener condition line and a payload-capture-only line are not packed bodies; C attribute and macro declarations are not packed statements.
- `if (flag) foo(); else {` flags; the else block does not exempt the inline consequence.
- Flat `? :` else-chains are not nested; nesting in a condition or consequence is, reported once per outermost ternary.
- Cognitive complexity: `ELSE_IF`, `TERNARY` and `LABELED_JUMP` add; Swift `guard`, Rust `?` and Zig `catch` add nothing; branches inside Swift result-builder closures add 1 each; Swift View bodies at 16 to 19 are accepted as warn.

Vague names, bindings and fallbacks:

- A binding named after its type (`handler: http.Handler`, `info: DropInfo`) is exempt; `data` typed as a byte buffer is exempt; `item` bound from a `.item()` call is exempt.
- Parameters of imposed-signature functions are exempt; signature-only parameters (abstract methods, function types, overload stubs) are not flagged; type parameters such as `T` are exempt.
- Vague names fire at module and class scope (warn), accepted.
- Zig `if` and `switch` payload captures stay exempt from vague-name; TS labeled tuple elements (`[start: number, end: number]`) are exempt.
- Empty-catch: a comment must explain intent (three or more words, not a bare stoplist word such as `ignore`, `todo` or `noop`); `// ignore` still flags.
- Empty-catch exempts a catch after `assert.fail` or `fail(` or after an expected-throw guard in tests, and cleanup-only try blocks (`rm`, `unlink`, `close`, `removeItem`) as best-effort cleanup.
- A catch whose body only returns a typed sentinel (`null`, `undefined`, `false`, `nil`, `[]`, `{}`) moves to default-fallback at warn.
- Default-fallback covers TS, TSX, JS and Python as well as Rust, Swift and Zig; the dropped-entity exemption needs a closure argument in `.update(..)` or `.read_with(..)`.
- Swift `(try? decode) ?? literal` inside `init(from:)` and `_ = try? await x.value` are exempt; Python sleep-only catches require `CancelledError` (accepted).
- Discarded-error exemptions: channel sends, metrics recording, wakeup and render nudges, thread naming, stderr print and flush, defer and deinit cleanup, `madvise`, a secondary error while returning a primary, and `rand.Read` with a comment.
- Quiet-fallback exempts handlers ending in a non-zero integer literal or an exit call; default-fallback exemptions apply inside test items.
- Format-string inline arguments (`format!("{name}")`) count as reads for dead-param.
- Trampoline applies only when the callee is a project function called with exactly the same parameters, with no receiver object, and is not builtin or stdlib; the gaming-name rule does not suppress it.
- Dynamic import (`importlib.import_module`, `__import__`) is not an io-call; import policing stays with `CANON-02/io-import`.
- Gaming-name: `_impl` is not a gaming suffix; the helper needs one caller and at most five lines; C `rc_is_bit_0_helper` is a true positive by policy.
- Swift `Date(...)` with arguments is not I/O; `Date()` and `Date.now` are.
- Edit-narration matches narration leads at word boundaries only.
- `single-use-tiny` exempts helpers returning UI elements: `some View`, `AnyView`, `some Scene`, `impl IntoElement`, `impl Element`, `AnyElement`, `JSX.Element`, `ReactNode`, `React.ReactElement` (pending user confirmation).
- Bare `CANON-01` and `CANON-05` labels are kept for back-compatibility (accepted deviation).

Hook, config and discovery:

- A syntax error after an edit blocks when `HEAD` parsed clean or the file is untracked; a `HEAD` that already had parse errors gives a non-blocking partial notice; a budget overrun or unreadable `HEAD` gives "could not fully check", never a silent pass.
- Symbol leaf names split on `::` and `.`, so Rust module renames and trait-impl renames stay pre-existing.
- Moving a file is not baseline growth: findings match on symbol, rule and fingerprint before path.
- Nested package configs may use `--baseline` and `--write-baseline`; the baseline lives at the invocation root and stores paths relative to its own directory; nested configs affect only levels and thresholds.
- The `[workspace]` search stops at the repository root; a broken ancestor config reports Invalid (accepted); an override band replaces the all-language band (accepted).
- The setup tier-tag prompt defaults to the current value, so an existing `require_tier_tags = false` defaults to No.
- `init --yes` on an existing `topdown.toml` never overwrites it, prints "proposals NOT applied" and exits 0.
- A tier-tag proposal of warn on untagged brownfield code is correct; the tier-tag rule is excluded from other init level proposals.
- A corrupt baseline blocks the write (exit 2), accepted.
- A stop-check crash exits 0 with a `systemMessage` rather than blocking the stop; the trade line is always shown.
- A parse error alongside warn-only findings exits 2.
- Generated markers must sit in the leading header comment and are read from the first 1 KB; markers inside string literals do not count; JSDoc `*` continuation lines count.
- `doctor` keeps per-language grammar wheels for the core languages (offline reproducibility) and keeps the parse-time pack fallback, so the first check of a C or Zig file may download.
- A prefetch failure with a working installed wheel warns, since the grammar still loads.

Corpus:

- Corpus compare fails when a pin parses zero files or a whole-language grammar fails with exit 2.
- Taste-target rows (`*-target`) are never ceiling-gated.
