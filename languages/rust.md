# Topdown Language Pack: Rust

## 1. Idiom Mapping

| Rule | Rust Idiom |
|---|---|
| `CANON-01` | Format first with `rustfmt`, then measure: target 60 body lines, 80 is the cap. |
| `CANON-02` | Keep I/O (`std::fs`, DB, HTTP, `SystemTime`) in `[L0]` functions or thin adapters; keep the rest pure. |
| `CANON-03` / `LLM-04` | Prefer concrete types over `serde_json::Value` (a typed sum is fine; a known shape gets a struct or enum); ban parallel lifecycle `bool` fields (`is_loading` + `is_error`; `CANON-03/state-candidate`, `[scope: struct/block]`); fold genuinely exclusive phases into payload-carrying `enum` variants; keep orthogonal facts separate. Borrow (`&T`, `&[T]`) over `.clone()` spam; use an options struct for 4–6 params. |
| `CANON-04` | Take `&T` and return owned values; reserve `&mut` for `zones/systems-hotpath.md`. |
| `CANON-05` | Use `?` early-return propagation and `let ... else`; ban nested `fn` declarations and nested `if/else` value expressions. |
| `LLM-02` | Split into `LLM-02/panic-unwrap` (`.unwrap()` banned outside tests; use `?`, `match`, or `.expect("invariant: ...")` for a static invariant) and `LLM-02/default-fallback` (`.unwrap_or_default()` / `.unwrap_or(..)` on a `Result` swallows the error; propagate or handle it; `Option` receivers and `#[cfg(test)]` are exempt). |
| `LLM-08` | Check layout with `topdown check --outline src/` before adding helpers; reuse 6+ line leaf functions. |
| `CANON-08` | `// topdown-ignore(RULE-ID[/category], reason="...")` on the `fn` line, preceding line, or target line. |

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

Ignores top-level `#[cfg(test)]` modules; checks `CANON-01` (80-line cap), `CANON-03` (implicit state machines), `CANON-05` (nesting depth, nested `fn`), `LLM-02` (`.unwrap()`, and `.unwrap_or_default()` on a `Result`), `LLM-07` (inline `#[cfg(test)]`), and `CANON-08` (`topdown-ignore` reason). Pair with Clippy.

## 4. Methods: Order Direction And Tags

- **Order direction.** `order = "callers-first"` (default: entry points on top, helpers below) or `order = "callees-first"` (helpers on top, the orchestrator at the bottom). Set it once in the crate's own `topdown.toml`; `topdown init` proposes one. A `[workspace]` root does not pass it on, and `[[overrides]]` cannot set it.
- **Property reads.** Calling a zero-argument accessor of 3 lines or fewer creates no order edge. Lines are code lines: blank and comment lines do not count; the closing brace does.
- **Tags on methods.** Optional `// [L0]` = outer layer: an entry point, or called only by `[L0]`s in its type. `CANON-01/call-depth` follows `self.`/`Self::` calls in the type only; an `[L0]` with only `[L0]` callers is valid at any height. Exempt: trait-impl members (`focus_handle`, `render`), members returning `impl IntoElement` or `AnyElement`, and accessors of 3 lines or fewer. Fix a deep chain by calling the steps from one orchestrator instead of chaining them.

## 5. Known Limits

- **Macro bodies not parsed (partial).** Code inside `macro_rules!` and macro calls such as `vec![...]` is not checked.
- **Mutating getters.** `.replace`, `.take` or `fetch_add` in a getter still look like accessors; the human audit judges these.
- **`cx` and `window` receivers.** Receivers ending in either restart nesting by name; the human audit judges these.
