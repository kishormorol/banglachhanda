"""Poem-level meter proposal.

Every poem here is constructed. None of these lines is verse, and nothing
asserts the meter of a real poem: until the guideline is signed off that would
be inventing ground truth.
"""
from chhanda import NO_METER, POEM_MIN_CONSISTENCY, scan, scan_poem
from chhanda.meters import AKKHARBRITTA, MATRABRITTA
from chhanda.poem import METER_TIE, NO_BOUNDARY_EVIDENCE

# 14 open syllables in two-syllable words: 8 + 6 breaks at a word boundary.
PAYAR_LIKE = " ".join(["আমি", "তুমি"] * 3 + ["আমি"])
# Eight closed, word-final syllables: 4 + 4 + 4 + 4 matra in matrabritta.
CLOSED_16 = " ".join(["কাল"] * 8)
# 18 open syllables: 6 + 6 + 6, aligned, and no other pattern fits exactly.
OPEN_18 = " ".join(["আমি"] * 9)


def test_consistent_poem_is_proposed_with_full_consistency():
    poem = scan_poem([PAYAR_LIKE] * 4)
    assert (poem.meter, poem.pattern_name) == (AKKHARBRITTA, "payar")
    assert poem.consistency == 1.0
    assert poem.deviating == []
    assert poem.flags == []
    assert not poem.needs_review


def test_one_deviating_line_is_listed_and_lowers_consistency():
    twelve = " ".join(["আমি", "তুমি"] * 3)
    poem = scan_poem([PAYAR_LIKE] * 4 + [twelve])
    assert poem.pattern_name == "payar"
    assert poem.consistency == 0.8
    assert poem.deviating == [5]          # 1-based, like line_no in the records
    assert poem.needs_review


def test_mixed_poem_lists_the_minority_meter_as_deviating():
    poem = scan_poem([PAYAR_LIKE] * 4 + [CLOSED_16] * 2)
    assert poem.pattern_name == "payar"
    assert poem.deviating == [5, 6]


def test_mixed_poem_with_no_majority_is_none():
    poem = scan_poem([PAYAR_LIKE, CLOSED_16, OPEN_18] * 2)
    assert poem.meter == NO_METER
    assert poem.proposed is None
    assert poem.consistency < POEM_MIN_CONSISTENCY
    assert poem.deviating == []
    assert poem.needs_review


def test_arithmetic_only_poem_is_none():
    """One-word lines of 16 vowels fit svarabritta and matrabritta exactly on
    the count, with every foot boundary inside the word."""
    lines = ["আ" * 16] * 4
    assert all(scan(line).best.exact for line in lines)
    poem = scan_poem(lines)
    assert poem.meter == NO_METER
    assert poem.consistency == 0.0
    assert poem.flags == []


def test_alignment_is_pooled_not_averaged():
    """Four one-foot lines have no boundary; averaging their 1.0 with the long
    line's 0.0 would give 0.8 although the only boundary in the poem misses."""
    missed = scan_poem(["আআআআ"] * 4 + ["আ" * 8])
    score = next(c for c in missed.candidates if c.pattern_name == "svarabritta-4")
    assert score.coverage == 1.0
    assert (score.aligned, score.boundaries) == (0, 1)
    assert score.consistency == 0.0
    assert missed.meter == NO_METER

    hit = scan_poem(["আআআআ"] * 4 + ["আআআআ আআআআ"])
    score = next(c for c in hit.candidates if c.pattern_name == "svarabritta-4")
    assert score.consistency == 1.0


def test_lines_without_syllables_are_skipped_not_counted():
    assert scan("").fits and not scan("").syllables   # they fit everything
    poem = scan_poem(["", "।"] + [PAYAR_LIKE] * 3)
    assert poem.skipped == [1, 2]
    assert poem.pattern_name == "payar"
    assert poem.coverage == 1.0


def test_no_boundary_evidence_is_flagged():
    poem = scan_poem(["আমি তুমি"] * 3)        # one-foot lines only
    assert poem.proposed is not None
    assert poem.proposed.alignment is None
    assert NO_BOUNDARY_EVIDENCE in poem.flags
    assert poem.needs_review


def test_tie_between_meters_is_flagged():
    """All-open lines scan identically in matrabritta and svarabritta."""
    poem = scan_poem(["আআআআ আআআআ আআআআ আআআআ"] * 3)
    top, runner_up = poem.candidates[:2]
    assert top.consistency == runner_up.consistency == 1.0
    assert METER_TIE in poem.flags
    assert poem.needs_review


def test_per_line_fits_are_unchanged():
    lines = [PAYAR_LIKE, CLOSED_16, "আ" * 16]
    poem = scan_poem(lines)
    for line, scanned in zip(lines, poem.lines):
        assert scanned.fits == scan(line).fits


def test_first_line_no_shifts_reported_numbers():
    poem = scan_poem(["", PAYAR_LIKE, PAYAR_LIKE, CLOSED_16], first_line_no=0)
    assert poem.skipped == [0]
    assert poem.deviating == [3]


def test_empty_poem_is_none():
    poem = scan_poem([])
    assert poem.meter == NO_METER and poem.consistency == 0.0


def test_every_pattern_is_scored():
    poem = scan_poem([CLOSED_16])
    assert {c.meter for c in poem.candidates} >= {AKKHARBRITTA, MATRABRITTA}
    assert len(poem.candidates) == 6
