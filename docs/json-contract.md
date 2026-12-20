# Topdown JSON Output Contract

Every `--json` CLI command emitted by Topdown returns a JSON object carrying `"schema_version": 1`.

The single source of truth for the integer constant is [`topdown/core/report/schema.py`](../topdown/core/report/schema.py) (`SCHEMA_VERSION = 1`).

## Versioning Policy

- **Additive changes (no bump):** Adding a new optional or always-present key to an existing object, or adding a new command/subcommand. Consumers should ignore unknown keys.
- **Breaking changes (bump `schema_version`):** Removing a documented key, renaming a key, changing a field's JSON type, or changing the meaning of an existing value.
- **Backward compatibility note on `--receipt --json`:** `--receipt --json` keeps its legacy `"version": 1` field alongside `"schema_version": 1` until a breaking schema bump.
- **No-config / no-parser fast path:** `topdown --version --json` (and `topdown --json --version`) runs without importing `tree_sitter` and without reading `topdown.toml`.

## Top-Level Fields by Command

| Command | Top-level fields |
| --- | --- |
| `topdown --version --json` / `topdown --json --version` | `schema_version`, `version` |
| `topdown check --json <paths...>` | `schema_version`, `backend`, `coverage`, `violations`, `parse_errors`, `grammars`; optional: `changed_filter`, `baseline_suppressed`, `since`, `preexisting` |
| `topdown check --outline --json <paths...>` | `schema_version`, `files` (list of `{path, functions, members}`) |
| `topdown check --xray --json <paths...>` | `schema_version`, `backend`, `coverage`, `files`; optional: `changed_filter`, `baseline_suppressed` |
| `topdown check --receipt --json <paths...>` | `schema_version`, `version` (kept at `1`), `status`, `complete`, `partial_scopes`, `parse_errors`, `violations_summary`, `functions`; optional: `baseline` (JSON Schema: [`topdown/assets/receipt.schema.json`](../topdown/assets/receipt.schema.json)) |
| `topdown check --refactor-plan --json <paths...>` | `schema_version`, `backend`, `coverage`, `summary`, `cycles`, `suggested_dead_code_commands`, `queue`; optional: `baseline_suppressed`, `changed_filter` |
| `topdown doctor --json` / `topdown doctor --prefetch --json` | `schema_version`, `checks` (list of `{name, status, detail}`, plus `source`, `version`, `abi` on grammar rows) |
| `topdown config show --json [<path>]` | `schema_version`, `config_path`, `root`, `rules`, `thresholds`, `boundaries`, `hook`, `exclude_dirs`, `order`, `baseline`; when `<path>` is given, also `governing`, `workspace`, `overrides_applied`, `override_origins` |
| `topdown report --json [path]` | `schema_version`, `edits`, `kloc`, `block_rate`, `hook_ms` (`{median, p95}`), `partials`, `waivers_per_kloc`, `rules`, `demoted` |
| `topdown audit --json --since <commit> [path]` | `schema_version`, `since`, `files_judged`, `blocks`, `preexisting_block_count`, `moves`, `not_covered`, `exit_code` |
| `topdown rules --table --json` | `schema_version`, `rules` (list of rule-table rows) |
| `topdown setup --dry-run --json` (and `setup`/`uninstall --json`) | `schema_version`, `scope`, `agents`, `dry_run`, `uninstall`, `actions`, `notes` (each dry-run setup hook action also includes `hook_entry`) |

## Unchanged Array-to-Object Notes

Previously, `topdown check --outline --json` and `topdown rules --table --json` printed bare JSON arrays (`[...]`). Under `schema_version: 1`, they are wrapped in objects using `files` and `rules` respectively so every `--json` output carries `schema_version` at the top level. Each element inside `files` and `rules` keeps its exact previous shape.

## Pending Alignment

- `topdown init --json` currently emits its manifest without `schema_version` (`root`, `detected_languages`, `detected_frameworks`, `recommended_zones`, `recommended_packs`, `topdown_toml_status`, `existing_agent_files`, `suggested_verify_commands`, `boundaries`, `hook_snippet`, `next_steps`, `scan`, `proposed_levels`, `proposals_applied`, `workspace_packages`, `order`; apply mode also adds `agents_md_status`, `agents_md_file`, `setup`). Adding `schema_version` there is tracked separately.
- `topdown setup --json` (`schema_version: 1`) is landed in parallel in `topdown/shell/setup_cmd.py`.

## Consumer Example

```python
import json, subprocess

data = json.loads(subprocess.check_output(["topdown", "--version", "--json"], text=True))
if data.get("schema_version") != 1:
    raise RuntimeError(f"Unsupported Topdown JSON schema: {data.get('schema_version')!r}")
print(data["version"])
```
