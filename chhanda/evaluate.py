"""Score a scanner against annotated records, per layer and per flag type.

The scanner is meant to be the floor a learned model has to beat, and its flags
are meant to point at the places it gets wrong. Neither claim means anything
until it is measured against records a human has checked, so this module does
the measuring. It does not supply anything to measure against: **no adjudicated
or human-checked records exist yet**, and every record in `corpus/pilot.jsonl`
is a machine pre-fill with `annotator` unset. Until annotation exists the harness
has nothing real to score, and the only inputs it has been run on are the
synthetic fixtures under `tests/fixtures/`.

What is measured, following guideline §9 where it names a measure:

* **L1 syllabification** — syllable-boundary precision, recall and F1, from the
  `span` offsets.
* **L2 open / closed** — accuracy and Cohen's κ on aligned syllables.
* **L3 feet** — foot-boundary precision, recall and F1, plus agreement on
  `short_final_foot`.
* **L4 meter** — accuracy and Cohen's κ against `meter.confirmed`. §9 names
  Fleiss' κ for this layer because it compares three annotators; here there are
  two raters, the scanner and the gold record, and Cohen's κ is the two-rater
  measure.
* **Per flag type** — the L1 and L2 scores split by which flag the scanner
  raised on a syllable, plus syllables with no flag, so that one can see whether
  flagged syllables are where the errors are.
* **Final-schwa misfires** — word-final syllables where the scanner deleted the
  inherent vowel and the gold record keeps it.

Each is reported for all scored records, for adjudicated records and for the
rest, because §9 keeps adjudicated lines marked "so a model trained on them can
be evaluated with and without".

Matra is never read or written here. It is derived from structure, so scoring
structure scores everything a record holds.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable

from .scan import to_annotation
from .script import CONSONANTS, NUKTA

Record = dict
Scanner = Callable[[str], Record]

NO_FLAG = "(no flag)"
ANY_FLAG = "(any flag)"
GROUPS = ("all", "adjudicated", "not_adjudicated")


# --- reading records --------------------------------------------------------

def load_records(path: str | Path) -> list[Record]:
    """Read one JSON record per line.

    Blank lines and lines starting with `#` are skipped. That is not part of the
    §8 format; it exists so a fixture can carry a header saying it is synthetic,
    in the file itself and not only in its name.
    """
    records: list[Record] = []
    with open(path, encoding="utf-8") as handle:
        for n, line in enumerate(handle, 1):
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            try:
                records.append(json.loads(stripped))
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{n}: not a JSON record ({exc.msg})") from exc
    return records


def is_checked(record: Record) -> bool:
    """A record is gold only if a human put their name on it.

    `to_annotation()` leaves `annotator` null, and the AI policy forbids setting
    it from tool output. So a null annotator means a machine pre-fill or an
    unchecked draft, and scoring the scanner against it would mostly measure the
    scanner against itself.
    """
    return bool(record.get("annotator"))


def is_adjudicated(record: Record) -> bool:
    """True when the record carries `"adjudicated": true`.

    Guideline §9 says adjudicated lines "stay marked" but §8 does not yet name
    the mark. This reads an optional top-level boolean; a record without it
    counts as not adjudicated. If the guideline settles on a different field,
    this is the one place to change.
    """
    return record.get("adjudicated") is True


# --- the measures -----------------------------------------------------------

@dataclass
class BoundaryCounts:
    """True positives, false positives and false negatives over boundaries."""

    tp: int = 0
    fp: int = 0
    fn: int = 0

    def add(self, gold: set[int], predicted: set[int]) -> None:
        self.tp += len(gold & predicted)
        self.fp += len(predicted - gold)
        self.fn += len(gold - predicted)

    @property
    def precision(self) -> float | None:
        return self.tp / (self.tp + self.fp) if self.tp + self.fp else None

    @property
    def recall(self) -> float | None:
        return self.tp / (self.tp + self.fn) if self.tp + self.fn else None

    @property
    def f1(self) -> float | None:
        # Written from the counts, so F1 is defined (as 0) when one side
        # predicted boundaries and the other had none to find.
        denominator = 2 * self.tp + self.fp + self.fn
        return 2 * self.tp / denominator if denominator else None

    def to_dict(self) -> dict:
        return {
            "tp": self.tp, "fp": self.fp, "fn": self.fn,
            "precision": self.precision, "recall": self.recall, "f1": self.f1,
        }


def cohen_kappa(gold: list[str], predicted: list[str]) -> float | None:
    """Cohen's κ for two raters over the same items.

    None when there are no items, or when chance agreement is already 1 (both
    raters used one and the same label for everything): κ is undefined there,
    and reporting 1.0 or 0.0 would both be inventions.
    """
    if len(gold) != len(predicted):
        raise ValueError("kappa needs one prediction per gold label")
    n = len(gold)
    if not n:
        return None
    observed = sum(g == p for g, p in zip(gold, predicted)) / n
    gold_counts, predicted_counts = Counter(gold), Counter(predicted)
    expected = sum(gold_counts[label] * predicted_counts[label] for label in gold_counts) / (n * n)
    if expected == 1:
        return None
    return (observed - expected) / (1 - expected)


@dataclass
class LabelAgreement:
    """Paired labels, for accuracy and κ."""

    gold: list[str] = field(default_factory=list)
    predicted: list[str] = field(default_factory=list)

    def add(self, gold: str, predicted: str) -> None:
        self.gold.append(gold)
        self.predicted.append(predicted)

    @property
    def n(self) -> int:
        return len(self.gold)

    @property
    def correct(self) -> int:
        return sum(g == p for g, p in zip(self.gold, self.predicted))

    @property
    def accuracy(self) -> float | None:
        return self.correct / self.n if self.n else None

    @property
    def kappa(self) -> float | None:
        return cohen_kappa(self.gold, self.predicted)

    def to_dict(self) -> dict:
        return {"n": self.n, "correct": self.correct, "accuracy": self.accuracy, "kappa": self.kappa}


@dataclass
class SyllableScores:
    """The syllable-level scores: L1 boundaries and L2 open/closed.

    The same structure serves the whole line and each flag bucket, so a bucket's
    numbers can be read against the line's.
    """

    syllables: int = 0          # scanner syllables in scope
    span_matches: int = 0       # of those, how many have exactly a gold span
    boundaries: BoundaryCounts = field(default_factory=BoundaryCounts)
    open_closed: LabelAgreement = field(default_factory=LabelAgreement)

    @property
    def span_accuracy(self) -> float | None:
        return self.span_matches / self.syllables if self.syllables else None

    def to_dict(self) -> dict:
        return {
            "syllables": self.syllables,
            "span_matches": self.span_matches,
            "span_accuracy": self.span_accuracy,
            "boundaries": self.boundaries.to_dict(),
            "open_closed": self.open_closed.to_dict(),
        }


@dataclass
class Scores:
    """Everything measured over one group of records."""

    records: int = 0
    gold_syllables: int = 0
    syllable: SyllableScores = field(default_factory=SyllableScores)
    feet: BoundaryCounts = field(default_factory=BoundaryCounts)
    short_final_foot: LabelAgreement = field(default_factory=LabelAgreement)
    meter: LabelAgreement = field(default_factory=LabelAgreement)
    meter_unconfirmed: int = 0      # records left out of L4: no meter.confirmed
    by_flag: dict[str, SyllableScores] = field(default_factory=dict)
    final_schwa_deletions: int = 0
    final_schwa_misfires: int = 0

    @property
    def final_schwa_misfire_rate(self) -> float | None:
        if not self.final_schwa_deletions:
            return None
        return self.final_schwa_misfires / self.final_schwa_deletions

    def to_dict(self) -> dict:
        return {
            "records": self.records,
            "gold_syllables": self.gold_syllables,
            "syllables": self.syllable.to_dict(),
            "feet": {
                "boundaries": self.feet.to_dict(),
                "short_final_foot": self.short_final_foot.to_dict(),
            },
            "meter": {**self.meter.to_dict(), "unconfirmed": self.meter_unconfirmed},
            "by_flag": {name: s.to_dict() for name, s in sorted(self.by_flag.items())},
            "final_schwa": {
                "deletions": self.final_schwa_deletions,
                "misfires": self.final_schwa_misfires,
                "misfire_rate": self.final_schwa_misfire_rate,
            },
        }


# --- per-record pieces ------------------------------------------------------

def _spans(record: Record) -> list[tuple[int, int]]:
    return [(int(s["span"][0]), int(s["span"][1])) for s in record.get("syllables", [])]


def syllable_boundaries(record: Record) -> set[int]:
    """Character offsets where one syllable ends and the next begins.

    Only offsets where the two spans touch count. Between words the spans are
    separated by a space or punctuation, and those boundaries come from the
    orthography: counting them would let any scanner score well on L1 by
    finding the spaces. So this is word-internal boundary F1, and a
    monosyllabic line has no boundaries to score.
    """
    spans = _spans(record)
    return {a_end for (_, a_end), (b_start, _) in zip(spans, spans[1:]) if a_end == b_start}


def foot_boundaries(record: Record) -> set[int]:
    """Character offsets where a foot begins, other than the first foot.

    Feet are stored as syllable index ranges, and the two records may not
    agree on the syllables, so index 3 in one need not be index 3 in the
    other. Mapping each boundary to the start offset of the syllable it falls
    before puts both on the same footing: the character position of the break.
    """
    spans = _spans(record)
    out: set[int] = set()
    for foot in record.get("feet", [])[1:]:
        start = int(foot[0])
        if 0 <= start < len(spans):
            out.add(spans[start][0])
    return out


def meter_label(value: str | None) -> str:
    """The scanner proposes None when no pattern fits; guideline hard case 10
    labels such a line `none`. They are the same claim, so compare them as one."""
    return "none" if value is None else str(value)


def _touching(boundaries: set[int], span: tuple[int, int]) -> set[int]:
    start, end = span
    return {b for b in boundaries if start <= b <= end}


def _ends_on_bare_consonant(text: str, end: int) -> bool:
    """Does the syllable end in a consonant letter with no vowel sign or virama?

    That is the written trace of a deleted inherent vowel. A syllable closed by
    a hasant, an anusvara or khanda-ta also ends in a consonant sound, but there
    the script wrote no vowel to delete.
    """
    if end <= 0 or end > len(text):
        return False
    last = text[end - 1]
    if last == NUKTA and end >= 2:
        last = text[end - 2]
    return last in CONSONANTS


def _score_pair(gold: Record, predicted: Record, scores: Scores) -> None:
    text = gold.get("text", "")
    gold_syllables = gold.get("syllables", [])
    predicted_syllables = predicted.get("syllables", [])
    gold_by_span = {tuple(s["span"]): s for s in gold_syllables}
    gold_bounds = syllable_boundaries(gold)
    predicted_bounds = syllable_boundaries(predicted)

    scores.records += 1
    scores.gold_syllables += len(gold_syllables)
    scores.syllable.syllables += len(predicted_syllables)
    scores.syllable.boundaries.add(gold_bounds, predicted_bounds)

    # Per-flag buckets. A syllable with two flags sits in both buckets, and a
    # boundary belongs to every scanner syllable it touches (either edge or
    # inside), so a bucket's boundary counts cover "the errors on or around
    # syllables carrying this flag". Within one record a boundary is counted
    # once per bucket.
    bucket_spans: dict[str, list[tuple[int, int]]] = {}

    for syllable in predicted_syllables:
        span = (int(syllable["span"][0]), int(syllable["span"][1]))
        flags = list(dict.fromkeys(syllable.get("flags", [])))
        buckets = flags + [ANY_FLAG] if flags else [NO_FLAG]
        match = gold_by_span.get(span)

        if match is not None:
            scores.syllable.span_matches += 1
            scores.syllable.open_closed.add(match["type"], syllable["type"])

        for name in buckets:
            bucket = scores.by_flag.setdefault(name, SyllableScores())
            bucket.syllables += 1
            if match is not None:
                bucket.span_matches += 1
                bucket.open_closed.add(match["type"], syllable["type"])
            bucket_spans.setdefault(name, []).append(span)

        # Final-schwa misfire: the scanner closed a word-final syllable on a
        # bare consonant (it deleted the vowel), and the gold record ends a
        # syllable at the same place but starts it later and leaves it open
        # (it kept the vowel, so the consonant is an onset).
        if syllable.get("word_final") and syllable["type"] == "closed" and _ends_on_bare_consonant(text, span[1]):
            scores.final_schwa_deletions += 1
            if any(
                g["span"][1] == span[1] and g["span"][0] > span[0] and g["type"] == "open"
                for g in gold_syllables
            ):
                scores.final_schwa_misfires += 1

    for name, spans in bucket_spans.items():
        gold_near: set[int] = set()
        predicted_near: set[int] = set()
        for span in spans:
            gold_near |= _touching(gold_bounds, span)
            predicted_near |= _touching(predicted_bounds, span)
        scores.by_flag[name].boundaries.add(gold_near, predicted_near)

    scores.feet.add(foot_boundaries(gold), foot_boundaries(predicted))
    scores.short_final_foot.add(
        str(bool(gold.get("short_final_foot"))), str(bool(predicted.get("short_final_foot")))
    )

    confirmed = (gold.get("meter") or {}).get("confirmed")
    if confirmed is None:
        scores.meter_unconfirmed += 1
    else:
        proposed = (predicted.get("meter") or {}).get("proposed")
        scores.meter.add(meter_label(confirmed), meter_label(proposed))


# --- the harness ------------------------------------------------------------

@dataclass
class Evaluation:
    """Scores per group, plus what was left out and why."""

    groups: dict[str, Scores]
    gold_records: int
    unchecked_skipped: int
    unchecked_scored: int

    def to_dict(self) -> dict:
        return {
            "gold_records": self.gold_records,
            "unchecked_skipped": self.unchecked_skipped,
            "unchecked_scored": self.unchecked_scored,
            "groups": {name: self.groups[name].to_dict() for name in GROUPS},
        }


def _key(record: Record) -> tuple[str, int]:
    return (str(record.get("poem_id", "")), int(record.get("line_no", 0)))


def evaluate(
    gold: Iterable[Record],
    scanner: Scanner = to_annotation,
    predictions: Iterable[Record] | None = None,
    include_unchecked: bool = False,
) -> Evaluation:
    """Score a scanner against gold records.

    The scanner is any function from line text to a §8-shaped record;
    `to_annotation` is the default. Alternatively pass `predictions`, records
    already produced by some other system, and they are paired with the gold
    records by `(poem_id, line_no)`. A prediction must carry the same `text` as
    its gold record, since the spans are offsets into it.

    Records with no `annotator` are skipped unless `include_unchecked` is set:
    see `is_checked`. The count of skipped records is reported so a run that
    scored nothing says so instead of printing an empty table.
    """
    gold = list(gold)
    by_key: dict[tuple[str, int], Record] | None = None
    if predictions is not None:
        by_key = {}
        for record in predictions:
            key = _key(record)
            if key in by_key:
                raise ValueError(f"two predictions for {key}")
            by_key[key] = record

    groups = {name: Scores() for name in GROUPS}
    skipped = unchecked_scored = 0
    for record in gold:
        if not is_checked(record):
            if not include_unchecked:
                skipped += 1
                continue
            unchecked_scored += 1

        if by_key is None:
            predicted = scanner(record["text"])
        else:
            key = _key(record)
            if key not in by_key:
                raise ValueError(f"no prediction for {key}")
            predicted = by_key[key]
        if predicted.get("text") != record.get("text"):
            raise ValueError(f"prediction text differs from gold for {_key(record)}")

        _score_pair(record, predicted, groups["all"])
        side = "adjudicated" if is_adjudicated(record) else "not_adjudicated"
        _score_pair(record, predicted, groups[side])

    return Evaluation(groups, len(gold), skipped, unchecked_scored)


# --- output -----------------------------------------------------------------

def _fmt(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.3f}"


def _syllable_lines(s: SyllableScores, indent: str) -> list[str]:
    b, oc = s.boundaries, s.open_closed
    return [
        f"{indent}syllables {s.syllables}, exact span {s.span_matches} ({_fmt(s.span_accuracy)})",
        f"{indent}boundary P {_fmt(b.precision)}  R {_fmt(b.recall)}  F1 {_fmt(b.f1)}"
        f"  (tp {b.tp}, fp {b.fp}, fn {b.fn})",
        f"{indent}open/closed on {oc.n} aligned: accuracy {_fmt(oc.accuracy)}  kappa {_fmt(oc.kappa)}",
    ]


def format_report(evaluation: Evaluation) -> str:
    """The plain-text report. Every number in it is relative to the gold file
    given; with no human-checked records there is no result to report."""
    scored = evaluation.groups["all"].records
    lines = [
        f"gold records read: {evaluation.gold_records}, scored: {scored}"
        f", skipped (no annotator): {evaluation.unchecked_skipped}",
    ]
    if evaluation.unchecked_scored:
        lines.append(
            f"WARNING: {evaluation.unchecked_scored} scored records have no annotator. They are "
            "not human-checked, and scores against them are not results."
        )
    if not scored:
        lines.append(
            "Nothing to score: no record in this file has an annotator. No human-checked "
            "BanglaChhanda records exist yet; see the README."
        )
        return "\n".join(lines)

    for name in GROUPS:
        s = evaluation.groups[name]
        lines.append("")
        lines.append(f"== {name.replace('_', '-')}: {s.records} records, {s.gold_syllables} gold syllables")
        if not s.records:
            continue
        lines.append("  L1/L2 syllables")
        lines.extend(_syllable_lines(s.syllable, "    "))
        f, sf = s.feet, s.short_final_foot
        lines.append(
            f"  L3 feet: boundary P {_fmt(f.precision)}  R {_fmt(f.recall)}  F1 {_fmt(f.f1)}"
            f"  (tp {f.tp}, fp {f.fp}, fn {f.fn}); short final foot accuracy {_fmt(sf.accuracy)}"
        )
        m = s.meter
        lines.append(
            f"  L4 meter on {m.n} confirmed: accuracy {_fmt(m.accuracy)}  kappa {_fmt(m.kappa)}"
            f"  ({s.meter_unconfirmed} unconfirmed, left out)"
        )
        lines.append(
            f"  final-schwa misfires: {s.final_schwa_misfires} of {s.final_schwa_deletions}"
            f" deletions ({_fmt(s.final_schwa_misfire_rate)})"
        )
        lines.append("  by scanner flag")
        for flag in sorted(s.by_flag):
            lines.append(f"    {flag}")
            lines.extend(_syllable_lines(s.by_flag[flag], "      "))
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m chhanda.evaluate",
        description="Score a scanner against annotated records (guideline §8 format), "
        "per layer and per flag type.",
    )
    parser.add_argument("gold", help="gold records, one JSON object per line")
    parser.add_argument(
        "--predictions",
        help="score these records (paired by poem_id and line_no) instead of running the scanner",
    )
    parser.add_argument(
        "--include-unchecked", action="store_true",
        help="also score records with no annotator (they are not human-checked)",
    )
    parser.add_argument("--json", action="store_true", help="print the scores as JSON")
    args = parser.parse_args(argv)

    predictions = load_records(args.predictions) if args.predictions else None
    evaluation = evaluate(
        load_records(args.gold), predictions=predictions, include_unchecked=args.include_unchecked
    )
    if args.json:
        print(json.dumps(evaluation.to_dict(), ensure_ascii=False, indent=2))
    else:
        print(format_report(evaluation))
    return 0


if __name__ == "__main__":
    sys.exit(main())
