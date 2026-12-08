# Topdown Limits Guide

Use this when you need to know what Topdown does not check, so you do not read "no findings" as "all good".

## Topdown reports; it does not prove

- Topdown checks only its structural rules. Behavior and maintainability still need judgment and tests.
- It is a verifier and advisor. You, or your agent, make every edit. It never rewrites source and has no `--fix`.
- It never treats non-coverage as a clean pass.
- Coverage counts and partial-scope limits print on `stderr` and in `--receipt`, for example `svelte-script-only: markup/CSS/runes not analyzed`. `--json` carries the same in `coverage`.

## Files that are not read

- Directory walks skip harness and build directories such as `.claude`, `.cursor`, `.codex`, `.git`, `node_modules` and `.venv`. Explicit file arguments still scan.
- A scan with no supported file exits `2`; it is not clean.
- Git-ignored source files are not checked by the Stop hook. Stop prints `N git-ignored source files were not checked` and never blocks. `topdown check .` and `topdown audit` do check them.
- Imports it cannot match to a folder are not blocked. The coverage line counts them as `N imports not checked`.

## Single-file and whole-tree checks

- Some checks need the whole import graph. `CANON-02/layer-import` runs only in `topdown check .` and `topdown check --changed .`.
- It does not run in the per-edit hook, the Stop sweep, a single-path `topdown check <path>` or `topdown audit`. `topdown audit` reports removing a layer or forbid edge as loosening.
- Only imports that resolve to a scanned file are judged. Unresolved ones are skipped, never guessed.
- `LLM-08/duplicate-function` is cross-file and runs in `check` and `stop` only.
- Entry-tag and call-depth analysis are counted per file. A call into another file is not an edge.

## Parse errors and partial scopes

- A file that fails to parse is reported as `path:line` and counted as a `syntax-error` partial scope (`PARTIAL` in `--receipt`). Other files are still scanned.
- In a `.svelte` file only `<script>` and `<script module>` blocks are analyzed. A bare `&` as in `<p>A & B</p>` is accepted. An unclosed `<div>` is reported as `path:line`.
- Hooks never block on a parse error, because it may be a grammar gap. They print a "could not fully check" notice. See [`hooks.md`](hooks.md).
- `LLM-02/empty-catch` is partial: catch handlers in Python, TS/JS and Swift only; no Rust, Go, C or Zig detector.

## Receipts: `false` is unknown

`needs_unmocked_run` is `true` when an I/O signal or an `[entry]` (or `[L0]`) tag was found. `false` means only that no I/O signal was found, which is NOT proof of purity, because aliased imports and helpers are missed. Treat `false` as unknown.

## The config lock is a speed bump

`TOPDOWN_LOCK_CONFIGS=1` guards the edit tools and `topdown config`. Shell edits and harness hook files are not protected. The real gate for rule overrides is the PR workflow. Details are in [`hooks.md`](hooks.md).

## Zero violations is a structure result

- The before/after examples show structure only. Zero violations does not prove the two versions behave the same.
