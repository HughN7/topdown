# Topdown Language Pack: TypeScript / JavaScript

## 1. Idiom Mapping

| Rule | TypeScript / JS Idiom |
|---|---|
| `CANON-01` | Format first with `prettier` or `oxfmt`, then measure the function size: target 60 body lines, 80 is the cap. |
| `CANON-02` | Keep `fetch`, FS, DB, and `Date.now()` in an optional `[entry]` function or thin I/O adapters; keep other functions pure. |
| `CANON-03` / `LLM-04` | Ban `any` (including as a type argument, e.g. `Array<any>`) and parallel lifecycle booleans (`isLoading` + `isError`) across internal boundaries; use `readonly` interfaces, discriminated unions (`{ status: "loading" } \| { status: "error"; message: string }`), and destructured options objects for more than 4 params. `Record<string, unknown>` (and index-signature `unknown`) is the typed alternative and is not flagged. Diagnostics emit `CANON-03/state-candidate` (`function`/`class`/`$state` blocks only; module-level top-level `const` bindings are outside static correlation scope), `CANON-03/arity`, `CANON-03/tuple-width`, and `CANON-03/generic-depth`. |
| `CANON-04` | Mark fields `readonly` / `readonly T[]`; return new arrays/objects instead of mutating arguments. |
| `CANON-05` | Early returns over nested `if`; ban nested `function` declarations; ternary chains are capped at 2 conditions (a third flags `CANON-05/nested-ternary`; the `no-nested-ternary` lint rule below is stricter). Single-line `.map()` / `.filter()` callbacks are allowed. |
| `LLM-02` / `LLM-06` / `LLM-07` | Ban empty `catch {}` blocks (`LLM-02/empty-catch`; prefer typed union/result returns in pure logic, or log/report failure when isolating multi-resource cleanup so later releases still run), unused exports (`npx knip`), and `process.env.NODE_ENV === "test"` branching in production code. |
| `LLM-08` | Inspect module layout with `--outline` before adding helpers; reuse existing 6+ line leaf functions rather than adding duplicates. |
| `CANON-08` | `// topdown-ignore(RULE-ID[/category], reason="...")` on the function line, preceding line, or target line (e.g., `// topdown-ignore(CANON-03/arity, reason="...")` for fixed external callbacks). |

## 2. Standard Linter Config

**Oxlint (`.oxlintrc.json` — sub-100ms, recommended for `PostToolUse` hooks):**
```json
{
  "rules": {
    "max-lines-per-function": ["error", { "max": 80, "skipBlankLines": false, "skipComments": false }],
    "max-depth": ["error", 2],
    "complexity": ["error", 10],
    "max-params": ["error", 3],
    "no-nested-ternary": "error",
    "no-unused-vars": ["error", { "argsIgnorePattern": "^_" }]
  }
}
```

**ESLint (`eslint.config.js` — flat config):**
```js
export default [{ rules: {
  "max-lines-per-function": ["error", { max: 80, skipBlankLines: false, skipComments: false }],
  "max-depth": ["error", 2], "complexity": ["error", 10], "max-params": ["error", 3],
  "no-nested-ternary": "error", "no-unused-vars": ["error", { argsIgnorePattern: "^_" }],
}}];
```

## 3. Structural Checker

```bash
topdown check [--outline] [--json] src/
```

Tree-sitter AST (single backend) with optional `[entry]` tag warnings + `CANON-03` nested generic/wide-tuple checks + `LLM-08` duplicate-leaf detection + `--outline` pre-edit X-Ray (auto-appended by `topdown hook` on `CANON-01`/`LLM-08` failures).

## 4. Known Limits

- **Grammar gap.** tree-sitter-typescript 0.23.2 (the latest release) rejects an `import` type used as a call type argument, such as `f<typeof import("./x")>()`. The file is reported as a partial parse; `tsc` accepts it.
- **Pure core.** The checker sees I/O only through known imports and call names. An ordinary function that does I/O another way is for the human audit to judge.
- **Callback families.** Two sibling callbacks, or three same-signature helpers, can slip past the callback exemption; the human audit judges them.
