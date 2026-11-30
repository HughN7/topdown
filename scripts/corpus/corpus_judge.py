"""Harness part: the taste report (order, tier-tag, call-depth) and the judgment tables.

Taste is reported, never gated. The judgment tables turn the verdicts written by hand into
samples (`tp` or `fp`, one line per sampled finding) into before, after and control rates per
pin, with the false-positive share and a PASS or FAIL against FP_BAR.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import NamedTuple, TypedDict

from corpus_scan import Measure, per_kloc

TIER_TAGS_CONFIG = "require_tier_tags = true\n"  # the tagged pass of `taste`
TASTE_REPORT_RULES = ("CANON-01/order", "CANON-01/tier-tag", "CANON-01/call-depth")
TIER_TAG_RULE = "CANON-01/tier-tag"  # the one taste rate read from the tagged pass
JUDGE_TASTE = frozenset(
    {
        "CANON-01/order",
        "CANON-01/tier-tag",
        "CANON-01/call-depth",
        "CANON-01/fn-lines",
        "CANON-01/type-lines",
    }
)
FP_BAR = 0.08  # a correctness rule passes when at most this share of its judged samples is fp
VERDICTS = ("tp", "fp")
HEADER = (
    "| Repo | Rule | Before /kloc | After /kloc | Control /kloc | After findings | Judged | FP | "
    "FP % | Verdict |"
)
SEPARATOR = "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"


class JudgeRow(NamedTuple):
    pin: str
    rule: str
    klass: str  # "correctness" or "taste"
    before_rate: float | None
    after_rate: float | None
    control_rate: float | None
    after_count: int
    judged: int
    false_positives: int


class TasteRow(NamedTuple):
    language: str
    key: str
    count: int
    per_kloc: float


class HeldOutSection(TypedDict):
    kloc: float
    parse_error_files: int
    findings: dict[str, int]
    per_kloc: dict[str, float]


class MeasurePayload(TypedDict, total=False):
    held_out: dict[str, HeldOutSection]  # the `measure --json` section for held-out pins


# [L1] Taste Rates Per Language: Order And Call-Depth From The Neutral Pass, Tier-Tag From Tagged
def taste_rows(neutral: Mapping[str, Measure], tagged: Mapping[str, Measure]) -> list[TasteRow]:
    if neutral.keys() != tagged.keys():
        raise RuntimeError("the neutral and tier-tag passes scanned different languages")
    rows = []
    for language in neutral:
        for key in TASTE_REPORT_RULES:
            source = tagged[language] if key == TIER_TAG_RULE else neutral[language]
            rows.append(taste_row(language, key, source))
    return sorted(rows)


# [L3] One Taste Row: A Rule's Count In `source` And Its Rate Per Kloc
def taste_row(language: str, key: str, source: Measure) -> TasteRow:
    count = source.counts[key]
    return TasteRow(language, key, count, per_kloc({key: count}, source.kloc)[key])


# [L2] The `taste` Table: Language, Key, Count And Rate Per Kloc, One Line Per Row
def format_taste(rows: Sequence[TasteRow]) -> str:
    lines = [f"{'language':<12}{'key':<34}{'count':>7}{'per_kloc':>10}"]
    lines += [
        f"{language:<12}{key:<34}{count:>7}{rate:>10.2f}" for language, key, count, rate in rows
    ]
    return "\n".join(lines)


# [L2] The `taste --json` Payload: One Object Per Row, Same Fields As The Table
def taste_json(rows: Sequence[TasteRow]) -> str:
    records = [
        {"language": language, "key": key, "count": count, "per_kloc": rate}
        for language, key, count, rate in rows
    ]
    return json.dumps(records, indent=2)


# [L1] Judged Samples Per (Pin, Rule) From `<dir>/<pin>/*.jsonl`: Judged Count And False Positives
def read_verdicts(directory: Path) -> dict[tuple[str, str], tuple[int, int]]:
    if not directory.is_dir():
        raise RuntimeError(f"no verdict directory at {directory}")
    verdicts: dict[tuple[str, str], tuple[int, int]] = {}
    for source in sorted(directory.glob("*/*.jsonl")):
        for key, is_false_positive in read_judgments(source):
            judged, false_positives = verdicts.get(key, (0, 0))
            verdicts[key] = (judged + 1, false_positives + int(is_false_positive))
    return verdicts


# [L2] One samples file's judgments as ((pin, rule), is_fp); a verdict other than tp or fp raises
def read_judgments(source: Path) -> list[tuple[tuple[str, str], bool]]:
    judgments = []
    for number, line in enumerate(source.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        record = json.loads(line)
        verdict = record.get("verdict")
        if verdict not in VERDICTS:
            raise ValueError(f"{source}:{number}: verdict must be tp or fp")
        judgments.append(((source.parent.name, str(record["rule"])), verdict == "fp"))
    return judgments


# [L3] A `measure --json` payload read from disk
def read_payload(path: Path) -> MeasurePayload:
    return json.loads(path.read_text(encoding="utf-8"))


# [L1] One Row Per Judged (Pin, Rule): Before, After And Control Rates Of The Pin's Language
def judge_rows(
    verdicts: Mapping[tuple[str, str], tuple[int, int]],
    before: MeasurePayload,
    after: MeasurePayload,
    control: MeasurePayload,
    *,
    pin_languages: Mapping[str, str],
) -> list[JudgeRow]:
    rows = []
    for (pin, rule), (judged, false_positives) in sorted(verdicts.items()):
        if pin not in pin_languages:
            raise RuntimeError(
                f"verdicts name pin {pin!r}, which is not among the pins in use "
                "(locked pins need --include-locked)"
            )
        language = pin_languages[pin]
        rows.append(
            JudgeRow(
                pin,
                rule,
                "taste" if rule in JUDGE_TASTE else "correctness",
                held_out_rate(before, language, rule),
                held_out_rate(after, language, rule),
                held_out_rate(control, language, rule),
                held_out_count(after, language, rule),
                judged,
                false_positives,
            )
        )
    return rows


# [L2] A Rule's Rate In A Language's Held-Out Section: None When Unmeasured, 0.0 When It Is Silent
def held_out_rate(payload: MeasurePayload, language: str, rule: str) -> float | None:
    section = held_out_section(payload, language)
    if section is None:
        return None
    return float(section["per_kloc"].get(rule, 0.0))


# [L2] A Rule's Finding Count In A Language's Held-Out Section: 0 When Unmeasured Or Silent
def held_out_count(payload: MeasurePayload, language: str, rule: str) -> int:
    section = held_out_section(payload, language)
    return 0 if section is None else int(section["findings"].get(rule, 0))


# [L3] A Language's Held-Out Section Of A Payload, Or None When That Language Was Not Measured
def held_out_section(payload: MeasurePayload, language: str) -> HeldOutSection | None:
    return payload.get("held_out", {}).get(language)


# [L2] Two Markdown Tables, Correctness First Then Taste (Taste Is Reported, Never Gated)
def render_table(rows: Sequence[JudgeRow]) -> str:
    sections = []
    titles = {"correctness": "Correctness", "taste": "Taste (reported, never gated)"}
    for klass, title in titles.items():
        chosen = sorted(
            (row for row in rows if row.klass == klass), key=lambda row: (row.pin, row.rule)
        )
        lines = [f"### {title}", "", HEADER, SEPARATOR, *map(judge_line, chosen)]
        sections.append("\n".join(lines))
    return "\n\n".join(sections)


# [L2] One Markdown table line for a judged row; FP % is an em dash when nothing was judged
def judge_line(row: JudgeRow) -> str:
    fp_share = f"{100 * row.false_positives / row.judged:.1f}" if row.judged else "—"
    cells = [
        row.pin,
        row.rule,
        rate_cell(row.before_rate),
        rate_cell(row.after_rate),
        rate_cell(row.control_rate),
        str(row.after_count),
        str(row.judged),
        str(row.false_positives),
        fp_share,
        fp_verdict(row),
    ]
    return "| " + " | ".join(cells) + " |"


# [L3] The Verdict Of One Row: Taste Is Reported; Correctness Passes At Most FP_BAR False Positives
def fp_verdict(row: JudgeRow) -> str:
    if row.klass == "taste":
        return "reported"
    if row.judged == 0:
        return "no findings"
    return "PASS" if row.false_positives / row.judged <= FP_BAR else "FAIL"


# [L3] A Rate To Two Places, Or An em dash When The Rate Is Missing
def rate_cell(rate: float | None) -> str:
    return "—" if rate is None else f"{rate:.2f}"
