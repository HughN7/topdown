# Corpus regression harness

Measures Topdown on pinned real-world slices (see `docs/superpowers/reviews/corpus-taste-study.md`, section 1) and gates non-taste rule rates against `ceilings.json`.

Corpus code is data, never code. Clones are shallow, checked out at pinned SHAs, parsed by Topdown, and never built or run. No corpus source, excerpt or fixture is committed. Clones live outside this repository, in `$TOPDOWN_CORPUS_DIR` (default `~/Documents/GitHub/topdown-corpus`).

## Usage (from the repository root)

    .venv/Scripts/python.exe scripts/corpus/corpus.py fetch
    .venv/Scripts/python.exe scripts/corpus/corpus.py measure [--json]
    .venv/Scripts/python.exe scripts/corpus/corpus.py sample --rule CANON-03/arity --n 20
    .venv/Scripts/python.exe scripts/corpus/corpus.py compare

- `fetch`: shallow-fetches each pin at its full SHA. Skipped when the checkout is already there.
- `measure`: findings per kloc by rule key and language. Pins of the same language are summed (Swift = ghostty macOS + IceCubesApp + isowords + swift-composable-architecture-core). Each pin counts only files of its own language (for example a Zig pin never counts `.py` or `.h` findings). The vscode `typescript` pin and the `python` and `go` pins are study-only calibration slices; held-out pins are described under Held-out pins.
- `sample`: writes `samples/<rule>.jsonl` with `pin`, `path`, `line`, `rule`, `level`, `message`, `snippet`, `verdict`. `--rule all` writes one file per rule key present; `--pin NAME` samples one pin only (a locked name needs `--include-locked`); `--level LEVEL` keeps findings at one level; `--out DIR` changes the directory. The `samples/` directory is git-ignored; fill in `verdict` by hand.
- `compare`: exits 1 when a non-taste rule's rate exceeds `ceilings.json[language][rule]`, or drops below `floors.json[language][rule]` (recall floor, see below). A rule with no entry is not gated. The taste rules `CANON-01/order`, `CANON-01/fn-lines`, `CANON-01/type-lines`, `CANON-01/fn-target`, `CANON-01/type-target` and `CANON-01/file-target` are never gated. A language without a `ceilings.json` entry is measured but not gated. Files Topdown only partly parses are counted as `parse-error files`; they stay in both the findings numerator and the kloc denominator.

The harness runs Topdown with a generated config that sets `require_tier_tags = false`. Only `pins.toml` (metadata), this README, the scripts and aggregate numbers in `ceilings.json` are committed.

## Pins

Each `[[repo]]` table in `pins.toml` has these keys:

- `name`: unique label, printed by `fetch` and `measure`.
- `url`: the GitHub URL. The checkout directory is its last path segment.
- `sha`: the full 40-character commit, the default-branch HEAD at pin time (`git ls-remote <url> HEAD`).
- `paths`: repo-relative directories to analyse.
- `language`: a Topdown language name with extensions in `LANGUAGE_EXTENSIONS` (`corpus.py`).
- `held_out` (optional, boolean, default `false`): `true` marks a held-out pin.

## Held-out pins

A held-out pin is a slice that was never used for tuning. Its findings are measured and judged, but they never feed an exemption: no role mapping, rule exemption or silencing edit may be derived from them. `held_out = true` is the only marker. The field is parsed from `pins.toml`, and `tests/unit/test_corpus_script.py` checks that it parses as a boolean and that one held-out pin exists for each of Rust, Swift and TypeScript.

Held-out pins are measured but never gate. `compare` and the ceilings and floors derive only from non-held-out (tuning) pins; `measure` prints the held-out pins in a separate section (`held_out` key in `--json`) and never sums them into the tuning rates. Judge their findings; do not move a limit for them.

## Recall floors

Ceilings alone cannot notice a rule that goes quiet, so `floors.json` (same `{language: {rule: rate}}` shape) holds a minimum findings-per-kloc rate. `compare` fails when a floored rule's measured rate is below its floor; a floored rule with no findings at all counts as rate 0. Taste rules are never floored, and a language that is not measured in the run is skipped.

Default floor: 0.5 x the rate measured by `measure --json`, rounded down to 0.01, written only where the rate is above 0 (and the floor rounds to at least 0.01). Regenerate the file after a deliberate recalibration, and review a lowered floor like a raised ceiling. The dodge suite in `tests/dodge/` is the per-snippet counterpart: it proves each block rule still fires on minimal violations and on known silencing edits.
