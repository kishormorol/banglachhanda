"""Annotation records: validation and the edits an annotator can make.

This is the logic behind the correction tool (`chhanda/correct.py`), kept apart
from the interface so it can be tested on its own. Every edit takes a record and
returns a new one; the input is never changed in place, which is what lets the
tool throw an edit away and lets an unsaved record come out exactly as it came in.

Three rules from the guideline and the AI policy shape what is here:

* **Structure is annotated; matra is computed.** `derived_matra()` works matra
  out from a record for display, and nothing in this module ever writes a matra
  value into one. `validate()` refuses a record that carries a `matra` key.
* **The scanner proposes; the human decides.** `meter.proposed`, `pattern`,
  `alignment`, `weak` and `needs_review` are the scanner's and no edit touches
  them. `meter.confirmed`, `override_reason`, `licence` and `annotator` change
  only through an edit the annotator asked for.
* **Never silently re-syllabify** (hard case 8). Nothing here corrects anything
  on its own. An edit that would leave the record inconsistent is refused with
  a reason rather than patched up.
"""
from __future__ import annotations

import copy
import json
import os
import re
import tempfile
import unicodedata
from pathlib import Path

from .meters import METERS, matra_sequence
from .script import NUKTA, VIRAMA, is_consonant, split_words

OPEN, CLOSED = "open", "closed"
TYPES = (OPEN, CLOSED)
REGISTERS = ("sadhu", "chalit", "mixed")
# "unknown" is what the pilot builder writes before anyone has looked.
LOADED_REGISTERS = REGISTERS + ("unknown",)
# Guideline hard case 10: free verse is labelled meter=none.
NO_METER = "none"
CONFIRMABLE = METERS + (NO_METER,)

# Short codes like the guideline's `A2`. Names and e-mail addresses do not fit,
# which is the point: an annotator id must not be personal data.
ANNOTATOR_ID = re.compile(r"^[A-Za-z]{1,3}[0-9]{1,4}$")

TOP_LEVEL = {
    "poem_id": str,
    "line_no": int,
    "text": str,
    "register": str,
    "syllables": list,
    "feet": list,
    "short_final_foot": bool,
    "meter": dict,
    "licence": bool,
    "notes": str,
}
METER_KEYS = ("proposed", "pattern", "alignment", "weak", "confirmed", "override_reason")


class EditError(ValueError):
    """An edit the record cannot take. The message says why, for the annotator."""


# --- reading -----------------------------------------------------------------


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _words(text: str) -> list[tuple[int, int]]:
    """(start, end) of each written word, by the scanner's own word splitter."""
    return [(off, off + len(w)) for w, off in split_words(text)]


def word_of(text: str, span: list[int]) -> int | None:
    """Index of the word that contains the whole span, or None."""
    a, b = span
    for k, (start, end) in enumerate(_words(text)):
        if start <= a and b <= end:
            return k
    return None


def syllable_text(record: dict, i: int) -> str:
    a, b = record["syllables"][i]["span"]
    return record["text"][a:b]


def _contains_key(value, key: str) -> bool:
    if isinstance(value, dict):
        return key in value or any(_contains_key(v, key) for v in value.values())
    if isinstance(value, list):
        return any(_contains_key(v, key) for v in value)
    return False


def validate(record: dict) -> list[str]:
    """Problems with a record against the guideline §8 schema; empty if none.

    Extra top-level keys (the pilot's `provenance`) are allowed.
    """
    errors: list[str] = []
    if not isinstance(record, dict):
        return ["record is not a JSON object"]
    for key, kind in TOP_LEVEL.items():
        if key not in record:
            errors.append(f"missing {key!r}")
        elif kind is int and not _is_int(record[key]):
            errors.append(f"{key!r} must be an integer")
        elif kind is not int and not isinstance(record[key], kind):
            errors.append(f"{key!r} must be {kind.__name__}")
    if errors:
        return errors

    if _contains_key(record, "matra"):
        errors.append("record carries a 'matra' key; matra is computed, never stored")
    if record["register"] not in LOADED_REGISTERS:
        errors.append(f"register must be one of {', '.join(LOADED_REGISTERS)}")
    annotator = record.get("annotator")
    if annotator is not None and not (
        isinstance(annotator, str) and ANNOTATOR_ID.match(annotator)
    ):
        errors.append("annotator must be null or a short id such as A2")
    if "needs_review" in record and not isinstance(record["needs_review"], bool):
        errors.append("'needs_review' must be bool")

    errors += _validate_syllables(record)
    if not errors:
        errors += _validate_feet(record)
    errors += _validate_meter(record["meter"])
    return errors


def _validate_syllables(record: dict) -> list[str]:
    errors: list[str] = []
    text = record["text"]
    syllables = record["syllables"]
    previous_end = 0
    words: list[int | None] = []
    for i, s in enumerate(syllables):
        where = f"syllable {i}"
        if not isinstance(s, dict):
            errors.append(f"{where} is not an object")
            return errors
        if s.get("i") != i:
            errors.append(f"{where}: 'i' must be {i}")
        span = s.get("span")
        if not (isinstance(span, list) and len(span) == 2 and all(_is_int(x) for x in span)):
            errors.append(f"{where}: span must be [start, end]")
            return errors
        a, b = span
        if not 0 <= a < b <= len(text):
            errors.append(f"{where}: span {span} is empty or outside the text")
            return errors
        if a < previous_end:
            errors.append(f"{where}: span {span} overlaps or is out of order")
        previous_end = b
        word = word_of(text, span)
        if word is None:
            errors.append(f"{where}: span {span} is not inside one word")
        words.append(word)
        if s.get("type") not in TYPES:
            errors.append(f"{where}: type must be open or closed")
        for key in ("word_final", "conjunct"):
            if not isinstance(s.get(key), bool):
                errors.append(f"{where}: {key!r} must be bool")
        flags = s.get("flags")
        if not (isinstance(flags, list) and all(isinstance(f, str) for f in flags)):
            errors.append(f"{where}: flags must be a list of strings")
    if errors:
        return errors
    for i, s in enumerate(syllables):
        last_of_word = i == len(syllables) - 1 or words[i + 1] != words[i]
        if s["word_final"] != last_of_word:
            errors.append(
                f"syllable {i}: word_final is {s['word_final']} but the syllable "
                f"{'ends' if last_of_word else 'does not end'} its word"
            )
    return errors


def _validate_feet(record: dict) -> list[str]:
    n = len(record["syllables"])
    previous_end = 0
    for k, foot in enumerate(record["feet"]):
        if not (isinstance(foot, list) and len(foot) == 2 and all(_is_int(x) for x in foot)):
            return [f"foot {k} must be [start, end]"]
        a, b = foot
        if not 0 <= a < b <= n:
            return [f"foot {k} {foot} is empty or outside the {n} syllables"]
        if a < previous_end:
            return [f"foot {k} {foot} overlaps or is out of order"]
        previous_end = b
    if record["short_final_foot"] and len(record["feet"]) < 2:
        return ["short_final_foot needs at least two feet"]
    return []


def _validate_meter(meter: dict) -> list[str]:
    errors = [f"meter: missing {key!r}" for key in METER_KEYS if key not in meter]
    if errors:
        return errors
    confirmed, reason = meter["confirmed"], meter["override_reason"]
    if confirmed is not None and confirmed not in CONFIRMABLE:
        errors.append(f"meter.confirmed must be null or one of {', '.join(CONFIRMABLE)}")
    if reason is not None and not (isinstance(reason, str) and reason.strip()):
        errors.append("meter.override_reason must be null or a non-empty reason")
    if confirmed is not None and is_override(meter) and reason is None:
        errors.append("meter.confirmed overrides the proposal but gives no override_reason")
    return errors


def is_override(meter: dict) -> bool:
    """Whether the confirmed meter departs from the scanner's proposal.

    No proposal (no pattern fits) counts as proposing `none`.
    """
    return meter["confirmed"] != (meter["proposed"] or NO_METER)


# --- derived, for display only ----------------------------------------------


class _Weight:
    """What `chhanda.meters` needs from a syllable: closed and word_final."""

    def __init__(self, syllable: dict):
        self.closed = syllable["type"] == CLOSED
        self.word_final = syllable["word_final"]


def derived_matra(record: dict) -> dict[str, tuple[int, list[int]]]:
    """meter -> (line total, total per foot), computed with `chhanda.meters`.

    For showing the annotator, never for storing. Returns plain numbers so a
    caller has nothing to attach to the record by accident.
    """
    weights = [_Weight(s) for s in record["syllables"]]
    out: dict[str, tuple[int, list[int]]] = {}
    for meter in METERS:
        values = matra_sequence(weights, meter)
        out[meter] = (sum(values), [sum(values[a:b]) for a, b in record["feet"]])
    return out


# --- edits -------------------------------------------------------------------


def _check_index(record: dict, i: int) -> None:
    n = len(record["syllables"])
    if not 0 <= i < n:
        raise EditError(f"no syllable {i}: this line has syllables 0 to {n - 1}")


def _check_type(kind: str) -> str:
    if kind not in TYPES:
        raise EditError(f"type must be open or closed, not {kind!r}")
    return kind


def _renumber(syllables: list[dict]) -> None:
    for i, s in enumerate(syllables):
        s["i"] = i


def _starts_conjunct(text: str, start: int, end: int) -> bool:
    """Whether a syllable starting at `start` opens with a written conjunct.

    The scanner marks a syllable `conjunct` when the written cluster it begins
    with is a conjunct: either the syllable takes the second half of a split
    cluster (a virama just before it) or it starts with consonant+virama+consonant.
    """
    if start > 0 and text[start - 1] == VIRAMA and is_consonant(text[start]):
        return True
    k = start
    if k < end and is_consonant(text[k]):
        k += 1
        if k < end and text[k] == NUKTA:
            k += 1
        return k + 1 < end and text[k] == VIRAMA and is_consonant(text[k + 1])
    return False


def cut_points(record: dict, i: int) -> list[int]:
    """Offsets inside syllable i (counted from its start) where it may be split.

    A cut may not leave a piece starting on a vowel sign, virama, nukta or other
    combining mark, or on a zero-width joiner, since those belong to the
    character before them.
    """
    _check_index(record, i)
    a, b = record["syllables"][i]["span"]
    text = record["text"]
    return [
        k - a
        for k in range(a + 1, b)
        if not unicodedata.category(text[k]).startswith("M")
        and text[k] not in ("\u200c", "\u200d")
    ]


def merge(record: dict, i: int, kind: str) -> dict:
    """Merge syllable i with syllable i+1 into one syllable of the given type.

    The type is asked for, not guessed: whether the merged syllable ends in a
    consonant is the annotator's judgement (merging the ম and ল of a scanner's
    ক-ম-ল gives a closed syllable from two open ones).
    """
    _check_type(kind)
    _check_index(record, i)
    syllables = record["syllables"]
    if i + 1 >= len(syllables):
        raise EditError(f"syllable {i} is the last one; there is nothing after it to merge")
    first, second = syllables[i], syllables[i + 1]
    if first["word_final"]:
        raise EditError(f"syllables {i} and {i + 1} are in different words; a syllable cannot cross a word")
    if any(i + 1 in foot for foot in record["feet"]):
        raise EditError(
            f"a foot boundary falls between syllables {i} and {i + 1}; move it first"
        )
    out = copy.deepcopy(record)
    merged = {
        **copy.deepcopy(first),
        "span": [first["span"][0], second["span"][1]],
        "type": kind,
        "word_final": second["word_final"],
        "conjunct": first["conjunct"],
        "flags": first["flags"] + [f for f in second["flags"] if f not in first["flags"]],
    }
    out["syllables"][i: i + 2] = [merged]
    _renumber(out["syllables"])
    out["feet"] = [[a - (a > i), b - (b > i)] for a, b in record["feet"]]
    return out


def split(record: dict, i: int, at: int, first_kind: str, second_kind: str) -> dict:
    """Split syllable i `at` characters from its start, giving each piece a type.

    Both pieces stay in the foot the syllable was in; later feet shift by one.
    The scanner's flags on the syllable are kept on both pieces.
    """
    _check_type(first_kind)
    _check_type(second_kind)
    points = cut_points(record, i)
    if at not in points:
        shown = ", ".join(map(str, points)) or "none: it cannot be split"
        raise EditError(f"syllable {i} cannot be cut at {at}; valid cuts are {shown}")
    original = record["syllables"][i]
    a, b = original["span"]
    middle = a + at
    text = record["text"]
    first = {
        **copy.deepcopy(original),
        "span": [a, middle],
        "type": first_kind,
        "word_final": False,
    }
    second = {
        **copy.deepcopy(original),
        "span": [middle, b],
        "type": second_kind,
        "conjunct": _starts_conjunct(text, middle, b),
    }
    out = copy.deepcopy(record)
    out["syllables"][i: i + 1] = [first, second]
    _renumber(out["syllables"])
    out["feet"] = [[a_ + (a_ > i), b_ + (b_ > i)] for a_, b_ in record["feet"]]
    return out


def set_type(record: dict, i: int, kind: str) -> dict:
    _check_type(kind)
    _check_index(record, i)
    out = copy.deepcopy(record)
    out["syllables"][i]["type"] = kind
    return out


def toggle_type(record: dict, i: int) -> dict:
    _check_index(record, i)
    current = record["syllables"][i]["type"]
    return set_type(record, i, OPEN if current == CLOSED else CLOSED)


def set_feet(record: dict, starts: list[int]) -> dict:
    """Divide the line into feet that start at the given syllable indices.

    `starts` are the internal boundaries: [5, 10] on a 16-syllable line gives
    [[0, 5], [5, 10], [10, 16]]. An empty list makes the whole line one foot;
    `clear_feet()` removes the feet altogether.
    """
    n = len(record["syllables"])
    if n == 0:
        raise EditError("this line has no syllables to divide into feet")
    if sorted(set(starts)) != list(starts):
        raise EditError("foot boundaries must be given in increasing order, each once")
    for s in starts:
        if not 0 < s < n:
            raise EditError(f"a foot boundary must fall between syllables, so 1 to {n - 1}, not {s}")
    if record["short_final_foot"] and not starts:
        raise EditError("one foot cannot have a short final foot; set it off first (short no)")
    out = copy.deepcopy(record)
    edges = [0, *starts, n]
    out["feet"] = [[edges[k], edges[k + 1]] for k in range(len(edges) - 1)]
    return out


def clear_feet(record: dict) -> dict:
    out = copy.deepcopy(record)
    out["feet"] = []
    out["short_final_foot"] = False
    return out


def set_short_final_foot(record: dict, value: bool) -> dict:
    if value and len(record["feet"]) < 2:
        raise EditError("a short final foot needs at least two feet")
    out = copy.deepcopy(record)
    out["short_final_foot"] = value
    return out


def set_meter(record: dict, meter: str, reason: str | None = None) -> dict:
    """Confirm the proposal, or override it with a reason.

    Choosing the proposed meter (or `none` when nothing was proposed) is a
    confirmation and takes no reason. Anything else is an override, and an
    override without a reason is refused: it is a finding, and a finding
    without its reason cannot be used.
    """
    if meter not in CONFIRMABLE:
        raise EditError(f"meter must be one of {', '.join(CONFIRMABLE)}, not {meter!r}")
    reason = reason.strip() if reason else None
    out = copy.deepcopy(record)
    out["meter"]["confirmed"] = meter
    if is_override(out["meter"]):
        if not reason:
            raise EditError(
                f"{meter} overrides the proposal "
                f"({record['meter']['proposed'] or 'nothing proposed'}); an override needs a reason"
            )
        out["meter"]["override_reason"] = reason
    else:
        if reason:
            raise EditError(f"{meter} is what the scanner proposed, so this is a confirmation and takes no reason")
        out["meter"]["override_reason"] = None
    return out


def confirm(record: dict) -> dict:
    """Confirm the scanner's proposed meter, or `none` if it proposed nothing."""
    return set_meter(record, record["meter"]["proposed"] or NO_METER)


def clear_meter(record: dict) -> dict:
    out = copy.deepcopy(record)
    out["meter"]["confirmed"] = None
    out["meter"]["override_reason"] = None
    return out


def set_licence(record: dict, value: bool) -> dict:
    out = copy.deepcopy(record)
    out["licence"] = value
    return out


def set_register(record: dict, register: str) -> dict:
    if register not in REGISTERS:
        raise EditError(f"register must be one of {', '.join(REGISTERS)}, not {register!r}")
    out = copy.deepcopy(record)
    out["register"] = register
    return out


def set_notes(record: dict, notes: str) -> dict:
    out = copy.deepcopy(record)
    out["notes"] = notes.strip()
    return out


# --- saving ------------------------------------------------------------------


def check_annotator_id(annotator: str) -> str:
    if not ANNOTATOR_ID.match(annotator or ""):
        raise EditError(
            "an annotator id is a short code such as A2 (one to three letters, then "
            "digits), not a name or e-mail address"
        )
    return annotator


def sign(record: dict, annotator: str) -> dict:
    """The record as it will be saved: signed by the annotator, and valid.

    Refused when the meter has not been decided, when another annotator has
    already signed the record, or when the record fails validation.
    """
    check_annotator_id(annotator)
    previous = record.get("annotator")
    if previous not in (None, annotator):
        raise EditError(f"this record was saved by {previous}; it is not yours to re-sign")
    if record["meter"]["confirmed"] is None:
        raise EditError("decide the meter before saving: confirm it or override it with a reason")
    out = copy.deepcopy(record)
    out["annotator"] = annotator
    problems = validate(out)
    if problems:
        raise EditError("the record does not pass validation: " + "; ".join(problems))
    return out


def dumps(record: dict) -> str:
    """One JSONL line, in the same form the pilot builder writes."""
    return json.dumps(record, ensure_ascii=False)


def load_jsonl(path: str | Path) -> list[tuple[str, dict]]:
    """(raw line, parsed record) per non-empty line, raw kept byte for byte."""
    rows: list[tuple[str, dict]] = []
    with open(path, encoding="utf-8", newline="") as fh:
        for n, raw in enumerate(fh, 1):
            line = raw.rstrip("\r\n")
            if not line.strip():
                continue
            try:
                rows.append((line, json.loads(line)))
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{n}: not valid JSON ({exc.msg})") from exc
    return rows


def write_jsonl(path: str | Path, lines: list[str]) -> None:
    """Write lines atomically, so a crash never leaves half a file."""
    path = Path(path)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
            fh.write("".join(line + "\n" for line in lines))
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
