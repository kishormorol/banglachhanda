"""Record editing for the correction tool, tested apart from the interface.

The records here are constructed by hand. None of them is a claim about how any
real line scans: the syllabification is deliberately a draft to be corrected.
"""
import copy
import json
from pathlib import Path

import pytest

from chhanda import record as rec

PILOT = Path(__file__).resolve().parents[1] / "corpus" / "pilot.jsonl"

# কমল শব্দ: offsets ক0 ম1 ল2 ␠3 শ4 ব5 ্6 দ7
TEXT = "কমল শব্দ"


def syl(i, a, b, kind="open", word_final=False, conjunct=False, flags=None):
    return {"i": i, "span": [a, b], "type": kind, "word_final": word_final,
            "conjunct": conjunct, "flags": list(flags or [])}


def draft() -> dict:
    """A scanner-style draft that over-counts the first word (three open syllables)."""
    return {
        "poem_id": "test-poem",
        "line_no": 1,
        "text": TEXT,
        "register": "unknown",
        "syllables": [
            syl(0, 0, 1),
            syl(1, 1, 2, flags=["schwa_medial_uncertain"]),
            syl(2, 2, 3, word_final=True),
            syl(3, 4, 7, kind="closed"),
            syl(4, 7, 8, word_final=True, conjunct=True, flags=["conjunct_split"]),
        ],
        "feet": [[0, 3], [3, 5]],
        "short_final_foot": False,
        "meter": {"proposed": "svarabritta", "pattern": "test-pattern", "alignment": 1.0,
                  "weak": False, "confirmed": None, "override_reason": None},
        "licence": False,
        "annotator": None,
        "needs_review": True,
        "notes": "",
    }


def spans(record):
    return [s["span"] for s in record["syllables"]]


SCANNER_FIELDS = ("proposed", "pattern", "alignment", "weak")


def assert_scanner_fields_kept(before, after):
    for key in SCANNER_FIELDS:
        assert after["meter"][key] == before["meter"][key]
    assert after["needs_review"] == before["needs_review"]


# --- validation --------------------------------------------------------------


def test_constructed_draft_is_valid():
    assert rec.validate(draft()) == []


def test_every_pilot_record_loads_and_validates():
    """The tool has to open the drafts it exists to correct."""
    rows = rec.load_jsonl(PILOT)
    assert rows
    assert [k for k, (_, r) in enumerate(rows) if rec.validate(r)] == []


@pytest.mark.parametrize("mutate, message", [
    (lambda r: r["syllables"][1].update(span=[0, 2]), "overlaps"),
    (lambda r: r["syllables"][2].update(span=[2, 5]), "not inside one word"),
    (lambda r: r["syllables"][4].update(span=[7, 9]), "outside the text"),
    (lambda r: r["syllables"][2].update(word_final=False), "word_final"),
    (lambda r: r["syllables"][0].update(type="heavy"), "open or closed"),
    (lambda r: r["syllables"][0].update(i=7), "'i' must be 0"),
    (lambda r: r.update(feet=[[0, 3], [2, 5]]), "overlaps"),
    (lambda r: r.update(feet=[[0, 6]]), "outside"),
    (lambda r: r.update(feet=[[0, 3], [3, 5]], short_final_foot=True) or r.update(feet=[[0, 5]]),
     "short_final_foot"),
    (lambda r: r["syllables"][0].update(matra=1), "matra"),
    (lambda r: r.update(matra={"svarabritta": 5}), "matra"),
    (lambda r: r["meter"].update(confirmed="matrabritta"), "no override_reason"),
    (lambda r: r["meter"].update(confirmed="hexameter", override_reason="x"), "meter.confirmed"),
    (lambda r: r["meter"].update(confirmed="matrabritta", override_reason="  "), "non-empty"),
    (lambda r: r.update(annotator="Jane Doe"), "annotator"),
    (lambda r: r.update(register="formal"), "register"),
    (lambda r: r.update(licence="no"), "licence"),
    (lambda r: r.pop("feet"), "missing 'feet'"),
])
def test_validate_catches(mutate, message):
    r = draft()
    mutate(r)
    problems = rec.validate(r)
    assert any(message in p for p in problems), problems


# --- merge and split ---------------------------------------------------------


def test_merge_joins_two_syllables_and_renumbers():
    before = draft()
    after = rec.merge(before, 1, "closed")
    assert spans(after) == [[0, 1], [1, 3], [4, 7], [7, 8]]
    assert [s["i"] for s in after["syllables"]] == [0, 1, 2, 3]
    merged = after["syllables"][1]
    assert merged["type"] == "closed" and merged["word_final"] is True
    assert merged["flags"] == ["schwa_medial_uncertain"]
    assert after["feet"] == [[0, 2], [2, 4]]
    assert rec.validate(after) == []
    assert before == draft(), "an edit must not change its input"


def test_merge_asks_for_the_type_rather_than_guessing():
    # Two open syllables become one closed one: no rule could have told.
    with pytest.raises(rec.EditError, match="open or closed"):
        rec.merge(draft(), 1, "")


def test_merge_refuses_across_a_word():
    with pytest.raises(rec.EditError, match="different words"):
        rec.merge(draft(), 2, "closed")


def test_merge_refuses_across_a_foot_boundary():
    r = rec.set_feet(draft(), [1])
    with pytest.raises(rec.EditError, match="foot boundary"):
        rec.merge(r, 0, "open")


def test_merge_refuses_the_last_syllable():
    with pytest.raises(rec.EditError, match="last one"):
        rec.merge(draft(), 4, "open")


def test_cut_points_never_strand_a_combining_mark():
    r = draft()
    # শব্ = শ ব ্ : a cut before the virama would leave a piece starting on it.
    assert rec.cut_points(r, 3) == [1]
    assert rec.cut_points(r, 0) == []


def test_split_divides_a_syllable_inside_its_word():
    r = rec.merge(draft(), 3, "closed")          # শব্দ as one syllable [4, 8]
    assert spans(r) == [[0, 1], [1, 2], [2, 3], [4, 8]]
    out = rec.split(r, 3, 3, "closed", "open")
    assert spans(out) == [[0, 1], [1, 2], [2, 3], [4, 7], [7, 8]]
    first, second = out["syllables"][3:]
    assert (first["type"], second["type"]) == ("closed", "open")
    assert (first["word_final"], second["word_final"]) == (False, True)
    # দ takes the second half of a split cluster, so it opens with a conjunct.
    assert second["conjunct"] is True
    assert out["feet"] == [[0, 3], [3, 5]]
    assert rec.validate(out) == []


def test_split_refuses_a_cut_that_breaks_a_character_cluster():
    with pytest.raises(rec.EditError, match="cannot be cut at 2"):
        rec.split(draft(), 3, 2, "open", "closed")


def test_split_then_merge_is_the_identity_on_structure():
    r = draft()
    out = rec.merge(rec.split(r, 3, 1, "open", "closed"), 3, "closed")
    assert spans(out) == spans(r) and out["feet"] == r["feet"]


def test_any_sequence_of_edits_keeps_spans_and_feet_valid():
    """Every merge and split the tool accepts leaves a valid record."""
    frontier, seen = [draft()], 0
    while frontier and seen < 200:
        r = frontier.pop()
        seen += 1
        assert rec.validate(r) == []
        for i in range(len(r["syllables"])):
            for kind in ("open", "closed"):
                try:
                    frontier.append(rec.merge(r, i, kind))
                except rec.EditError:
                    pass
            for at in rec.cut_points(r, i):
                frontier.append(rec.split(r, i, at, "open", "closed"))
    assert seen > 20


# --- type, feet, meter and the rest ------------------------------------------


def test_toggle_and_set_type():
    r = rec.toggle_type(draft(), 0)
    assert r["syllables"][0]["type"] == "closed"
    assert rec.toggle_type(r, 0)["syllables"][0]["type"] == "open"
    with pytest.raises(rec.EditError, match="no syllable 9"):
        rec.toggle_type(r, 9)


def test_set_feet_from_boundaries():
    assert rec.set_feet(draft(), [2])["feet"] == [[0, 2], [2, 5]]
    assert rec.set_feet(draft(), [])["feet"] == [[0, 5]]
    assert rec.clear_feet(draft())["feet"] == []
    for bad in ([0], [5], [3, 2], [2, 2]):
        with pytest.raises(rec.EditError):
            rec.set_feet(draft(), bad)


def test_short_final_foot_needs_two_feet():
    r = rec.set_short_final_foot(draft(), True)
    assert r["short_final_foot"] is True
    with pytest.raises(rec.EditError, match="short"):
        rec.set_feet(r, [])
    with pytest.raises(rec.EditError):
        rec.set_short_final_foot(rec.set_feet(draft(), []), True)


def test_confirm_takes_the_proposal_and_no_reason():
    r = rec.confirm(draft())
    assert r["meter"]["confirmed"] == "svarabritta"
    assert r["meter"]["override_reason"] is None
    with pytest.raises(rec.EditError, match="takes no reason"):
        rec.set_meter(draft(), "svarabritta", "because")


def test_override_without_a_reason_is_refused():
    for reason in (None, "", "   "):
        with pytest.raises(rec.EditError, match="needs a reason"):
            rec.set_meter(draft(), "matrabritta", reason)


def test_override_with_a_reason_is_kept_apart_from_the_proposal():
    before = draft()
    r = rec.set_meter(before, "none", "  reads as free verse  ")
    assert r["meter"]["confirmed"] == "none"
    assert r["meter"]["override_reason"] == "reads as free verse"
    assert_scanner_fields_kept(before, r)
    assert rec.validate(r) == []
    cleared = rec.clear_meter(r)
    assert cleared["meter"]["confirmed"] is None and cleared["meter"]["override_reason"] is None


def test_no_proposal_confirms_as_none():
    r = draft()
    r["meter"].update(proposed=None, pattern=None, alignment=None)
    assert rec.confirm(r)["meter"]["confirmed"] == "none"
    with pytest.raises(rec.EditError, match="needs a reason"):
        rec.set_meter(r, "akkharbritta")


def test_licence_register_notes():
    r = rec.set_notes(rec.set_register(rec.set_licence(draft(), True), "chalit"), "  checked  ")
    assert (r["licence"], r["register"], r["notes"]) == (True, "chalit", "checked")
    with pytest.raises(rec.EditError):
        rec.set_register(draft(), "unknown")


def test_no_edit_fills_in_a_human_field_or_touches_the_proposal():
    before = draft()
    edits = [
        lambda r: rec.merge(r, 1, "closed"),
        lambda r: rec.split(r, 3, 1, "open", "closed"),
        lambda r: rec.toggle_type(r, 0),
        lambda r: rec.set_feet(r, [2]),
        lambda r: rec.set_short_final_foot(r, True),
        lambda r: rec.set_register(r, "sadhu"),
        lambda r: rec.set_notes(r, "x"),
    ]
    for edit in edits:
        after = edit(before)
        assert after["meter"]["confirmed"] is None
        assert after["meter"]["override_reason"] is None
        assert after["annotator"] is None
        assert after["licence"] is False
        assert_scanner_fields_kept(before, after)


# --- derived matra -----------------------------------------------------------


def test_derived_matra_is_computed_and_never_stored():
    r = rec.merge(draft(), 1, "closed")      # ক/O মল/C# শব্/C দ/O#  (# = word end)
    snapshot = copy.deepcopy(r)
    shown = rec.derived_matra(r)
    assert shown == {
        "akkharbritta": (5, [3, 2]),
        "matrabritta": (6, [3, 3]),
        "svarabritta": (4, [2, 2]),
    }
    assert r == snapshot
    assert "matra" not in json.dumps(rec.sign(rec.confirm(r), "A2"))


# --- saving ------------------------------------------------------------------


def test_sign_needs_a_meter_decision():
    with pytest.raises(rec.EditError, match="decide the meter"):
        rec.sign(draft(), "A2")


def test_sign_writes_the_annotator_and_only_that():
    r = rec.confirm(draft())
    signed = rec.sign(r, "A2")
    assert signed["annotator"] == "A2"
    assert {**signed, "annotator": None} == r


@pytest.mark.parametrize("bad", ["", "Jane", "jane.doe@example.org", "A 2", "A2B", "ABCD1"])
def test_annotator_ids_are_short_codes(bad):
    with pytest.raises(rec.EditError, match="short code"):
        rec.sign(rec.confirm(draft()), bad)


def test_sign_refuses_another_annotators_record():
    signed = rec.sign(rec.confirm(draft()), "A1")
    with pytest.raises(rec.EditError, match="saved by A1"):
        rec.sign(signed, "A2")
    assert rec.sign(signed, "A1")["annotator"] == "A1"


def test_sign_refuses_an_invalid_record():
    r = rec.confirm(draft())
    r["syllables"][0]["span"] = [0, 2]
    with pytest.raises(rec.EditError, match="validation"):
        rec.sign(r, "A2")


def test_write_and_load_round_trip(tmp_path):
    path = tmp_path / "out.jsonl"
    lines = [rec.dumps(draft()), '{"poem_id": "x"}']
    rec.write_jsonl(path, lines)
    assert path.read_text(encoding="utf-8") == "\n".join(lines) + "\n"
    assert [raw for raw, _ in rec.load_jsonl(path)] == lines
    assert list(tmp_path.iterdir()) == [path], "no temporary file left behind"


def test_load_reports_bad_json(tmp_path):
    path = tmp_path / "bad.jsonl"
    path.write_text('{"a": 1}\n{oops\n', encoding="utf-8")
    with pytest.raises(ValueError, match=":2:"):
        rec.load_jsonl(path)
