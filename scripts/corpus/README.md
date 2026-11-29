# Corpus regression harness

Measures Topdown on pinned real-world slices (see `docs/superpowers/reviews/corpus-taste-study.md`, section 1) and gates non-taste rule rates against `ceilings.json`.

Corpus code is data, never code. Clones are shallow, checked out at pinned SHAs, parsed by Topdown, and never built or run. No corpus source, excerpt or fixture is committed. Clones live outside this repository, in `$TOPDOWN_CORPUS_DIR` (default `~/Documents/GitHub/topdown-corpus`).

## Usage (from the repository root)

    .venv/Scripts/python.exe scripts/corpus/corpus.py fetch
    .venv/Scripts/python.exe scripts/corpus/corpus.py measure [--json]
    .venv/Scripts/python.exe scripts/corpus/corpus.py sample --rule CANON-03/arity --n 20
    .venv/Scripts/python.exe scripts/corpus/corpus.py compare
    .venv/Scripts/python.exe scripts/corpus/corpus.py init-config --pin NAME --out FILE
    .venv/Scripts/python.exe scripts/corpus/corpus.py limits [--keys K1,K2] [--write]
    .venv/Scripts/python.exe scripts/corpus/corpus.py taste [--json]
    .venv/Scripts/python.exe scripts/corpus/corpus.py judge-table --verdicts DIR --before FILE --after FILE --control FILE

- `fetch`: shallow-fetches each pin at its full SHA. Skipped when the checkout is already there.
- `measure`: findings per kloc by rule key and language. Pins of the same language are summed (Swift = ghostty macOS + IceCubesApp + isowords + swift-composable-architecture-core; the locked CodeEdit pin is never summed). Each pin counts only files of its own language (for example a Zig pin never counts `.py` or `.h` findings). The vscode `typescript` pin and the `python` and `go` pins are study-only calibration slices; held-out and locked pins are described under Held-out and locked pins.
- `sample`: writes `samples/<rule>.jsonl` with `pin`, `path`, `line`, `rule`, `level`, `message`, `snippet`, `verdict`. `--rule all` writes one file per rule key present; `--pin NAME` samples one pin only (a locked name needs `--include-locked`); `--level LEVEL` keeps findings at one level; `--out DIR` changes the directory. The `samples/` directory is git-ignored; fill in `verdict` by hand.
- `compare`: exits 1 when a non-taste rule's rate exceeds `ceilings.json[language][rule]`, or drops below `drift_floors.json[language][rule]` (drift floor, see below). A rule with no entry is not gated. The taste rules `CANON-01/order`, `CANON-01/fn-lines`, `CANON-01/type-lines`, `CANON-01/fn-target`, `CANON-01/type-target`, `CANON-01/file-target`, `CANON-01/call-depth` and `CANON-01/tier-tag` are never gated. A language without a `ceilings.json` entry is measured but not gated. Files Topdown only partly parses are counted as `parse-error files`; they stay in both the findings numerator and the kloc denominator.
- `init-config --pin NAME --out FILE`: writes the config `topdown init --yes` makes for one pinned checkout. A pin with `config = "init"` is scanned under such a file: `measure`, `sample` and `compare` take `--pin-config NAME=PATH` (repeatable) to scan that pin under the file. Writing the file for a locked pin needs `--include-locked`.
- `limits [--keys K1,K2] [--write]`: proposes each limit from the tuning pins' current rates (ceiling: 1.1 x the rate, rounded up to 0.1, at least 0.1; floor: 0.5 x the rate, rounded down to 0.01, removed below 0.01). It prints the changes and writes `ceilings.json` and `drift_floors.json` only with `--write`. It always skips held-out and locked pins, so `--include-locked` has no effect on it. `--keys` re-proposes only the listed keys and keeps every other key's limits, but a listed key that a language's tuning pins never trigger is reset to the minimum ceiling (0.1) and loses its floor. Taste keys in `--keys` are always dropped, because taste is never gated or floored: a `--keys` list of only taste keys proposes nothing and prints `no limit changes`. Refreeze with `--write` and no `--keys`, then run `compare` again; a partial run is not a refreeze.
- `taste [--json]`: order, tier-tag and call-depth rates per language, reported and never gated, with the same `language key count per_kloc` table as `measure`. Tuning pins only. Each pin is scanned twice: under the neutral config (`CANON-01/order` and `CANON-01/call-depth` come from that pass) and with `require_tier_tags = true` (`CANON-01/tier-tag` comes from that pass). `--json` prints the rows as JSON. Two full scans take 10 to 30 minutes.
- `judge-table --verdicts DIR --before FILE --after FILE --control FILE`: turns judged samples into before, after and control tables. `DIR` holds one `<pin>/<rule>.jsonl` per sampled rule, written by `sample --pin NAME --out DIR/NAME` with `verdict` set to `tp` or `fp`; any other verdict is an error. Each `FILE` is `measure --json` output (before the change, after it, and the control). Rates come from the `held_out` section of the pin's language: a rule that section does not list has no findings and reads 0.00, and a language missing from a file reads as an em dash. The output is two Markdown tables: correctness first, where a row PASSes when at most 8% of its judged samples are `fp` and FAILs otherwise, then taste, which is reported. The command never gates, so a FAIL row does not fail it. Verdicts that name a locked pin need `--include-locked`.
- `--include-locked` (every subcommand except `limits`): without it, locked pins are skipped and their names are printed on stderr. Only the controller and the final judge pass it.

The harness runs Topdown with a generated config that sets `require_tier_tags = false`. Only `pins.toml` (metadata), this README, the scripts and aggregate numbers in `ceilings.json` are committed.

## Pins

Each `[[repo]]` table in `pins.toml` has these keys:

- `name`: unique label, printed by `fetch` and `measure`.
- `url`: the GitHub URL. The checkout directory is its last path segment.
- `sha`: the full 40-character commit, the default-branch HEAD at pin time (`git ls-remote <url> HEAD`).
- `paths`: repo-relative directories to analyse.
- `language`: a Topdown language name with extensions in `LANGUAGE_EXTENSIONS` (`corpus.py`).
- `held_out` (optional, boolean, default `false`): `true` marks a held-out pin.
- `locked` (optional, boolean, default `false`): `true` also hides the pin from every subcommand unless `--include-locked` is given. It needs `held_out = true`.
- `config` (optional, `neutral` or `init`, default `neutral`): how the pin is scanned. `neutral` uses the generated config that sets `require_tier_tags = false`; `init` uses the config `topdown init --yes` writes for the pin (`init-config`, `--pin-config`).

## Held-out and locked pins

A held-out pin is a slice that is never used for tuning. Its findings are measured and judged, but they never feed an exemption: no role mapping, rule exemption or silencing edit may be derived from them. `held_out = true` is the only marker. The field is parsed from `pins.toml`, and `tests/unit/test_corpus_script.py` checks that the held-out pins are exactly the locked pins, that the locked pins are one Swift and one Rust pin with `config = "init"`, and that the former held-out pins are tuning pins.

A locked pin (`locked = true`, which needs `held_out = true`) goes further. Every subcommand skips it unless `--include-locked` is passed, and its findings and files go only to the controller and the final judge. It is measured under the config `topdown init --yes` writes for it (`config = "init"`: write that file with `init-config`, then pass it with `--pin-config`). Lane agents and implementers never read, measure, sample or tune on a locked pin.

Wave 8 locks two fresh pins: `codeedit-app` (Swift) and `gpui-component-story` (Rust).

Relabelled in Wave 8: the Swift Composable Architecture core, `ripgrep-crates` and `vitest-src` were held out until Wave 7, then tuned on (0.31). They are tuning pins now.

Held-out pins are measured but never gate. `compare` and the ceilings and drift floors derive only from tuning pins (neither held-out nor locked); `measure` prints held-out pins in a separate section (`held_out` key in `--json`) and never sums them into the tuning rates. Judge their findings; do not move a limit for them.

## Drift floors

Drift floors are 0.5 x the tuning-pin rate of good code, so they only notice a rule that went quiet on the corpus; they are not recall. Recall on slop is `tests/slop/` and per-snippet firing is `tests/dodge/`.

Ceilings alone cannot notice a rule that goes quiet, so `drift_floors.json` (same `{language: {rule: rate}}` shape) holds a minimum findings-per-kloc rate. `compare` fails when a floored rule's measured rate is below its floor; a floored rule with no findings at all counts as rate 0. Taste rules are never floored, and a language that is not measured in the run is skipped.

Default floor: 0.5 x the rate measured by `measure --json`, rounded down to 0.01, written only where the rate is above 0 (and the floor rounds to at least 0.01). Regenerate the file after a deliberate recalibration, and review a lowered floor like a raised ceiling. The dodge suite in `tests/dodge/` is the per-snippet counterpart: it proves each block rule still fires on minimal violations and on known silencing edits.

## Phase 3 rules

The nine Phase 3 rules are CANON-05/recursion, CANON-05/complex-comprehension, CANON-07/edit-narration, LLM-06/dead-param, LLM-01/trampoline, LLM-01/single-use-tiny, CANON-02/io-call, LLM-02/quiet-fallback and LLM-08/duplicate-function (`PHASE3_RULES` in `corpus_limits.py`). Each has a ceiling in every language of its rule-table row that a tuning pin covers, and a drift floor where the tuning rate is high enough to give one. The limits came from `limits --keys` over tuning pins only, with the same formulas as every other key: ceiling `ceil(rate × 1.1, 0.1)`, never below 0.1; drift floor `floor(rate × 0.5, 0.01)`, absent when that rounds below 0.01. CANON-02/io-call has no drift floor (rate below 0.02 on tuning pins, which set no `pure_dirs`), so its 0.1 ceiling only catches drift upward.
