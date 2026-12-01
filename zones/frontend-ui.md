# Topdown Zone Profile: Frontend UI (`src/components/**`)

- **Scope:** Reactive UI components (`src/components/**`, React/Vue/Svelte/Solid views).
- **Strict Boundary:** `domain/`, `state/`, `stores/`, and `services/` remain 100% strict `core/base.md`.

## Rule Overrides

| Rule | Override | Guardrail |
|---|---|---|
| **`CANON-01`** *(Clarify — Single-File Components)* | For `.svelte` / `.vue` SFCs that bundle `<script>`, markup, and `<style>` by framework design, measure the file size band (400 target, 800 warn-only ceiling) against `<script>` blocks only—never template markup or CSS. | React `.tsx` components split hooks/styles/subcomponents naturally and follow the standard file band; keep `.svelte.ts` rune modules under the standard file band too. |
| **`CANON-05`** *(Relax — Closures)* | Inline event handlers (`onClick`, `onChange`) and framework hook callbacks (`useEffect`, `useMemo`, `computed`) may capture component props/state. | Keep callback bodies `<= 8` lines and nesting depth `<= 2`; extract any business logic or multi-step state transforms to pure module-level helpers in `domain/` or `state/`. |

## Per-Folder Band

TSX JSX and ternaries add no depth; `if`, loops, `switch` and `try` do. To relax one UI folder by a level, set this in `topdown.toml`:

```toml
[[overrides]]
paths = ["src/components/**"]
thresholds = { nesting_depth = { target = 2, max = 4 } }
```

## Enforcement Note

Checkers are zone-agnostic. Point `topdown check` at strict directories (`src/domain/`, `src/state/`) and use ESLint flat-config file overrides for `src/components/**`.
