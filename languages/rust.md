# Topdown Language Pack: Rust

## 1. Idiom Mapping

| Rule | Rust Idiom |
|---|---|
| `CANON-01` | Format first with `rustfmt`, then measure the 60–80 line cap. |
| `CANON-02` | Keep I/O (`std::fs`, DB, HTTP, `SystemTime`) in `L0` or thin adapter functions; keep `L1`/`L2`/`L3` pure. |
| `CANON-03` / `LLM-04` | Ban `serde_json::Value` and parallel lifecycle `bool` fields (`is_loading` + `is_error`, flagged as `CANON-03/state-candidate` with `[scope: struct/block]`); unify genuinely mutually exclusive lifecycle phases into payload-carrying `enum` variants while keeping orthogonal facts separate. Prefer borrowing (`&T`, `&[T]`) over `.clone()` spam; use an options/input struct for 4–6 params. |
| `CANON-04` | Take `&T` and return owned values; reserve `&mut` for `zones/systems-hotpath.md`. |
| `CANON-05` | Use `?` early-return propagation and `let ... else`; ban nested `fn` declarations and nested `if/else` value expressions. |
| `LLM-02` | Split into `LLM-02/panic-unwrap` (`.unwrap()` banned in non-test code — propagate with `?`, `match`, or `.expect("invariant: ...")` when a static invariant holds) and `LLM-02/default-fallback` (`.unwrap_or_default()` review prompt — confirm a deliberate `Option` empty-value contract vs. `Result` failure handling; `#[cfg(test)]` exempt). |
| `LLM-08` | Inspect module layout with `topdown check --outline src/` before adding helpers; reuse existing 6+ line `L3` leaf primitives. |
| `CANON-08` | `// topdown-ignore(RULE-ID[/category], reason="...")` on the `fn` line, preceding line, or target line (e.g., `// topdown-ignore(LLM-02/default-fallback, reason="...")`). |

## 2. Standard Linter Config (`clippy.toml`)

```toml
cognitive-complexity-threshold = 10
too-many-arguments-threshold = 4
too-many-lines-threshold = 80
allow-unwrap-in-tests = true
```

Enable in `Cargo.toml` or crate root: `#![deny(clippy::unwrap_used, dead_code)]`.

## 3. Structural Checker

Tree-sitter checker complementing Clippy:

```bash
topdown check src/
```

Ignores top-level `#[cfg(test)]` modules; checks `CANON-01` (80-line cap), `CANON-03` (implicit state machines), `CANON-05` (nesting depth, nested `fn`), `LLM-02` (`.unwrap()` / `.unwrap_or_default()`), `LLM-07` (inline `#[cfg(test)]`), and `CANON-08` (`topdown-ignore` reason). Pair with Clippy for compiler-level checks.
