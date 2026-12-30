"""The evaluation harness, scored against hand-made synthetic fixtures.

No human-checked records exist yet, so nothing here is a result. The fixtures in
tests/fixtures/ are constructed syllables with annotations written to produce
scores that can be worked out on paper; the expected values below are those
hand calculations. Each fixture record differs from its "prediction" twin in
exactly one way, named in its poem_id:

  perfect           কাকা কাম   nothing differs
  shifted-boundary  কামল কাকা  gold কা|মল, prediction কাম|ল (flag schwa_medial_uncertain)
  flipped-type      কাকা কাকা  second syllable open in gold, closed in prediction
                               (flag y_phala_gemination_check)
  wrong-meter       কাকা কাকা  svarabritta confirmed, matrabritta proposed; adjudicated
  final-schwa       কাকা কাম   gold কা|ম keeps the vowel, prediction কাম deletes it;
                               no confirmed meter
  foot-shift        কাকা কাকা  second foot starts one syllable late; short final foot
"""
import json
from pathlib import Path

import pytest

from chhanda import to_annotation
from chhanda.evaluate import (
    ANY_FLAG,
    NO_FLAG,
    cohen_kappa,
    evaluate,
    foot_boundaries,
    format_report,
    is_adjudicated,
    is_checked,
    load_records,
    main,
    syllable_boundaries,
)

FIXTURES = Path(__file__).parent / "fixtures"
GOLD = FIXTURES / "synthetic_gold.jsonl"
PRED = FIXTURES / "synthetic_pred.jsonl"


def only(poem_id):
    """Gold and prediction for one named fixture case."""
    gold = [r for r in load_records(GOLD) if r["poem_id"] == poem_id]
    pred = [r for r in load_records(PRED) if r["poem_id"] == poem_id]
    assert len(gold) == len(pred) == 1
    return gold, pred


def score(poem_id=None):
    if poem_id is None:
        gold, pred = load_records(GOLD), load_records(PRED)
    else:
        gold, pred = only(poem_id)
    return evaluate(gold, predictions=pred, include_unchecked=True).groups["all"]


# --- the fixtures say what they are ----------------------------------------

@pytest.mark.parametrize("path", [GOLD, PRED])
def test_fixtures_are_labelled_synthetic(path):
    assert "synthetic" in path.name
    first = path.read_text(encoding="utf-8").splitlines()[0]
    assert first.startswith("# SYNTHETIC TEST FIXTURE")
    for record in load_records(path):
        assert record["poem_id"].startswith("synthetic-")
        assert not is_checked(record)      # nobody signed these
        # Structure is annotated; matra is computed. No record stores it.
        assert "matra" not in record
        assert all("matra" not in s for s in record["syllables"])


def test_unchecked_records_are_skipped_by_default():
    evaluation = evaluate(load_records(GOLD), predictions=load_records(PRED))
    assert evaluation.groups["all"].records == 0
    assert evaluation.unchecked_skipped == 6
    assert "Nothing to score" in format_report(evaluation)


def test_scoring_unchecked_records_is_flagged_in_the_report():
    evaluation = evaluate(load_records(GOLD), predictions=load_records(PRED), include_unchecked=True)
    assert evaluation.unchecked_scored == 6
    assert "not human-checked" in format_report(evaluation)


def test_a_named_annotator_makes_a_record_count():
    gold, pred = only("synthetic-perfect")
    gold[0]["annotator"] = "test-only"
    assert evaluate(gold, predictions=pred).groups["all"].records == 1


# --- the boundary definitions ----------------------------------------------

def test_syllable_boundaries_are_word_internal():
    gold, _ = only("synthetic-flipped-type")
    # Spans [0,2] [2,4] | [5,7] [7,9]: the space between 4 and 5 is not a boundary.
    assert syllable_boundaries(gold[0]) == {2, 7}


def test_foot_boundaries_are_character_offsets():
    _, pred = only("synthetic-foot-shift")
    # Feet [[0,3],[3,4]]: the second foot starts at syllable 3, which starts at offset 7.
    assert foot_boundaries(pred[0]) == {7}


# --- one case at a time -----------------------------------------------------

def test_perfect_match_scores_one_everywhere():
    s = score("synthetic-perfect")
    assert s.syllable.boundaries.f1 == 1.0
    assert s.syllable.span_accuracy == 1.0
    assert s.syllable.open_closed.accuracy == 1.0
    assert s.syllable.open_closed.kappa == 1.0
    assert s.feet.f1 == 1.0
    assert s.meter.accuracy == 1.0
    assert s.final_schwa_deletions == 1          # কাম closed on a bare consonant
    assert s.final_schwa_misfires == 0           # and the gold agrees


def test_scanner_output_against_itself_is_perfect():
    """With the real scanner as both sides, every layer is 1.0. That is the
    reason unchecked pre-fills are skipped by default."""
    gold = to_annotation("কাকা কাম")
    gold["meter"]["confirmed"] = gold["meter"]["proposed"]
    s = evaluate([gold], include_unchecked=True).groups["all"]
    assert s.syllable.span_accuracy == 1.0
    assert s.syllable.open_closed.accuracy == 1.0
    assert s.feet.f1 in (1.0, None)
    assert s.meter.accuracy == 1.0


def test_one_shifted_syllable_boundary():
    s = score("synthetic-shifted-boundary")
    b = s.syllable.boundaries
    # gold {2, 7}, prediction {3, 7}
    assert (b.tp, b.fp, b.fn) == (1, 1, 1)
    assert b.precision == b.recall == b.f1 == 0.5
    # Only the second word's two syllables align; both open on both sides.
    assert s.syllable.span_matches == 2
    assert s.syllable.open_closed.n == 2
    assert s.syllable.open_closed.accuracy == 1.0
    assert s.syllable.open_closed.kappa is None   # one label on both sides: undefined
    assert s.feet.f1 == 1.0                        # both put the second foot at offset 5
    assert s.meter.accuracy == 1.0


def test_one_flipped_open_closed():
    s = score("synthetic-flipped-type")
    assert s.syllable.boundaries.f1 == 1.0
    oc = s.syllable.open_closed
    assert (oc.n, oc.correct) == (4, 3)
    # gold OOOO, prediction OCOO: p_o = 3/4, p_e = 1 * 3/4 = 3/4, so κ = 0.
    assert oc.kappa == 0.0
    # The closed syllable ends on a vowel sign, so it is not a final-schwa deletion.
    assert s.final_schwa_deletions == 0


def test_one_wrong_meter():
    s = score("synthetic-wrong-meter")
    assert s.syllable.boundaries.f1 == 1.0
    assert s.syllable.open_closed.accuracy == 1.0
    assert (s.meter.n, s.meter.correct) == (1, 0)
    assert s.meter.kappa == 0.0       # p_o = 0, p_e = 0


def test_final_schwa_misfire():
    s = score("synthetic-final-schwa")
    assert (s.final_schwa_deletions, s.final_schwa_misfires) == (1, 1)
    assert s.final_schwa_misfire_rate == 1.0
    b = s.syllable.boundaries
    assert (b.tp, b.fp, b.fn) == (1, 0, 1)        # gold {2, 7}, prediction {2}
    # No confirmed meter: left out of L4, and counted as left out.
    assert s.meter.n == 0
    assert s.meter_unconfirmed == 1


def test_foot_shift():
    s = score("synthetic-foot-shift")
    assert (s.feet.tp, s.feet.fp, s.feet.fn) == (0, 1, 1)   # gold {5}, prediction {7}
    assert s.feet.f1 == 0.0
    assert s.short_final_foot.accuracy == 0.0
    assert s.syllable.boundaries.f1 == 1.0


# --- the whole fixture file -------------------------------------------------

def test_whole_fixture_per_layer():
    s = score()
    assert s.records == 6
    assert s.gold_syllables == 23
    assert s.syllable.syllables == 22

    b = s.syllable.boundaries
    # tp 1+1+2+2+1+2, fp from shifted-boundary, fn from shifted-boundary and final-schwa
    assert (b.tp, b.fp, b.fn) == (9, 1, 2)
    assert b.precision == pytest.approx(9 / 10)
    assert b.recall == pytest.approx(9 / 11)
    assert b.f1 == pytest.approx(18 / 21)

    oc = s.syllable.open_closed
    assert (oc.n, oc.correct) == (19, 18)
    # gold: 1 closed, 18 open; prediction: 2 closed, 17 open; one O->C error.
    # p_o = 18/19, p_e = (18*17 + 1*2) / 19^2 = 308/361, κ = 34/53.
    assert oc.kappa == pytest.approx(34 / 53)

    assert (s.feet.tp, s.feet.fp, s.feet.fn) == (5, 1, 1)
    assert s.feet.f1 == pytest.approx(5 / 6)
    assert s.short_final_foot.accuracy == pytest.approx(5 / 6)

    # Five confirmed meters, one wrong. gold sv sv sv sv ak, prediction sv sv sv mb ak:
    # p_o = 4/5, p_e = (4*3 + 1*1) / 25 = 13/25, κ = 7/12.
    assert (s.meter.n, s.meter.correct, s.meter_unconfirmed) == (5, 4, 1)
    assert s.meter.kappa == pytest.approx(7 / 12)

    assert (s.final_schwa_deletions, s.final_schwa_misfires) == (2, 1)
    assert s.final_schwa_misfire_rate == 0.5


def test_whole_fixture_per_flag():
    s = score()
    assert set(s.by_flag) == {NO_FLAG, ANY_FLAG, "schwa_medial_uncertain", "y_phala_gemination_check"}

    schwa = s.by_flag["schwa_medial_uncertain"]
    # কাম [0,3]: no gold syllable has that span; it touches prediction boundary 3
    # (wrong) and gold boundary 2 (missed).
    assert (schwa.syllables, schwa.span_matches, schwa.open_closed.n) == (1, 0, 0)
    assert (schwa.boundaries.tp, schwa.boundaries.fp, schwa.boundaries.fn) == (0, 1, 1)
    assert schwa.open_closed.accuracy is None

    yphala = s.by_flag["y_phala_gemination_check"]
    # কা [2,4] in flipped-type: right span, wrong type; touches boundary 2 on both sides.
    assert (yphala.syllables, yphala.span_matches) == (1, 1)
    assert (yphala.open_closed.n, yphala.open_closed.correct) == (1, 0)
    assert (yphala.boundaries.tp, yphala.boundaries.fp, yphala.boundaries.fn) == (1, 0, 0)

    flagged = s.by_flag[ANY_FLAG]
    assert (flagged.syllables, flagged.span_matches) == (2, 1)
    assert (flagged.boundaries.tp, flagged.boundaries.fp, flagged.boundaries.fn) == (1, 1, 1)

    clean = s.by_flag[NO_FLAG]
    # 22 prediction syllables less the two flagged ones; every unflagged span but
    # final-schwa's কাম [5,8] matches gold, and every aligned type agrees.
    assert (clean.syllables, clean.span_matches) == (20, 18)
    assert (clean.open_closed.n, clean.open_closed.correct) == (18, 18)
    # Per record, boundaries touching unflagged syllables:
    # perfect tp1; shifted tp(7) fp(3); flipped tp2; wrong-meter tp2;
    # final-schwa tp(2) fn(7, inside কাম); foot-shift tp2.
    assert (clean.boundaries.tp, clean.boundaries.fp, clean.boundaries.fn) == (9, 1, 1)
    # The flags point at the errors: span accuracy 0.5 flagged, 0.9 unflagged.
    assert flagged.span_accuracy == 0.5
    assert clean.span_accuracy == pytest.approx(0.9)


def test_adjudicated_and_not_are_reported_separately():
    evaluation = evaluate(load_records(GOLD), predictions=load_records(PRED), include_unchecked=True)
    adjudicated = evaluation.groups["adjudicated"]
    rest = evaluation.groups["not_adjudicated"]
    assert adjudicated.records == 1 and rest.records == 5
    assert (adjudicated.meter.n, adjudicated.meter.correct) == (1, 0)
    assert (rest.meter.n, rest.meter.correct) == (4, 4)
    assert adjudicated.syllable.boundaries.tp + rest.syllable.boundaries.tp == 9


def test_is_adjudicated_needs_an_explicit_true():
    assert is_adjudicated({"adjudicated": True})
    assert not is_adjudicated({})
    assert not is_adjudicated({"adjudicated": "yes"})


# --- kappa edge cases --------------------------------------------------------

def test_kappa_undefined_without_variation():
    assert cohen_kappa([], []) is None
    assert cohen_kappa(["open", "open"], ["open", "open"]) is None


def test_kappa_textbook_value():
    # 2x2 table [[20, 5], [10, 15]]: p_o = 0.7, p_e = 0.5, κ = 0.4.
    gold = ["a"] * 25 + ["b"] * 25
    pred = ["a"] * 20 + ["b"] * 5 + ["a"] * 10 + ["b"] * 15
    assert cohen_kappa(gold, pred) == pytest.approx(0.4)


# --- pairing errors ----------------------------------------------------------

def test_prediction_must_match_gold_text():
    gold, pred = only("synthetic-perfect")
    pred[0]["text"] = "কাকা"
    with pytest.raises(ValueError, match="text differs"):
        evaluate(gold, predictions=pred, include_unchecked=True)


def test_missing_prediction_is_an_error():
    gold, _ = only("synthetic-perfect")
    with pytest.raises(ValueError, match="no prediction"):
        evaluate(gold, predictions=[], include_unchecked=True)


# --- command line ------------------------------------------------------------

def test_cli_text(capsys):
    assert main([str(GOLD), "--predictions", str(PRED), "--include-unchecked"]) == 0
    out = capsys.readouterr().out
    assert "not human-checked" in out
    assert "== all: 6 records, 23 gold syllables" in out
    assert "boundary P 0.900  R 0.818  F1 0.857  (tp 9, fp 1, fn 2)" in out
    assert "final-schwa misfires: 1 of 2 deletions (0.500)" in out
    assert "schwa_medial_uncertain" in out and NO_FLAG in out


def test_cli_json(capsys):
    assert main([str(GOLD), "--predictions", str(PRED), "--include-unchecked", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["unchecked_scored"] == 6
    groups = data["groups"]
    assert groups["all"]["syllables"]["boundaries"]["tp"] == 9
    assert groups["adjudicated"]["records"] == 1
    assert groups["all"]["by_flag"]["y_phala_gemination_check"]["open_closed"]["correct"] == 0


def test_cli_without_checked_records_says_so(capsys):
    assert main([str(GOLD)]) == 0
    out = capsys.readouterr().out
    assert "scored: 0" in out and "Nothing to score" in out
