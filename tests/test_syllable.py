"""Syllabification tests.

Every case here is one the rules should settle on their own. Canonical poem
scansions are deliberately absent: until a prosody specialist signs off on the
guideline, asserting that a given Tagore line "is" payar would be inventing
ground truth, which is the one thing this project must not do.
"""
from chhanda import scan
from chhanda.syllable import syllabify


def shapes(text):
    return [(s.type, s.word_final) for s in syllabify(text)]


def test_visarga_flags_only_its_syllable_without_changing_shape():
    line = "দুঃখ নদী"
    assert shapes(line) == shapes("দুখ নদী")
    assert [s.flags for s in syllabify(line)] == [["visarga_check"], [], []]
    assert "visarga_check" not in scan("দুখ নদী").flags
    result = scan(line)
    assert result.fits[0].exact
    assert result.needs_review


def test_shobdo_splits_medial_conjunct():
    """শব্দ is said shob-do: the conjunct divides and closes the first syllable."""
    syls = syllabify("শব্দ")
    assert len(syls) == 2
    assert syls[0].closed and "ব" in syls[0].coda
    assert not syls[1].closed
    assert syls[1].word_final


def test_final_schwa_kept_after_conjunct():
    syls = syllabify("শব্দ")
    assert "final_schwa_kept_after_conjunct" in syls[0].flags + syls[1].flags


def test_final_schwa_deleted_normally():
    """মানুষ is ma-nush, not ma-nu-sho."""
    syls = syllabify("মানুষ")
    assert len(syls) == 2
    assert syls[1].closed


def test_komol_two_syllables():
    """কমল writes three aksharas and is said with two."""
    syls = syllabify("কমল")
    assert len(syls) == 2
    assert not syls[0].closed
    assert syls[1].closed


def test_medial_schwa_deletes_before_written_vowel():
    """কলকাতা is kol-ka-ta."""
    syls = syllabify("কলকাতা")
    assert len(syls) == 3
    assert syls[0].closed
    assert not syls[1].closed and not syls[2].closed


def test_first_syllable_schwa_never_deletes():
    """করেছি is ko-re-chi — a word cannot open on a bare consonant."""
    syls = syllabify("করেছি")
    assert len(syls) == 3
    assert all(not s.closed for s in syls)


def test_anusvara_closes_syllable():
    syls = syllabify("বাংলা")
    assert len(syls) == 2
    assert syls[0].closed


def test_chandrabindu_does_not_close():
    """Nasalisation sits on the vowel and adds no weight."""
    syls = syllabify("বাঁকে")
    assert len(syls) == 2
    assert all(not s.closed for s in syls)


def test_ref_closes_preceding_syllable():
    """কর্ম is kor-mo: ref closes, and the final vowel survives the conjunct."""
    syls = syllabify("কর্ম")
    assert len(syls) == 2
    assert syls[0].closed and "র" in syls[0].coda
    assert not syls[1].closed


def test_r_phala_stays_in_onset():
    """আক্রমণ is a-kro-mon, not ak-ro-mon."""
    syls = syllabify("আক্রমণ")
    assert len(syls) == 3
    assert not syls[0].closed
    assert "র" in syls[1].onset
    assert syls[2].closed


def test_uncertain_medial_schwa_is_flagged_not_guessed():
    """Inherent vowel before another inherent vowel is variable — flag it."""
    syls = syllabify("কমল")
    assert any("schwa_medial_uncertain" in s.flags for s in syls)


def test_monosyllable_keeps_its_vowel():
    syls = syllabify("ক")
    assert len(syls) == 1
    assert "final_schwa_kept_monosyllable" in syls[0].flags


def test_line_marks_word_final_per_word():
    syls = syllabify("চলে বাঁকে বাঁকে")
    assert [s.word_final for s in syls] == [False, True, False, True, False, True]
    assert all(not s.closed for s in syls)


def test_punctuation_is_ignored():
    assert len(syllabify("চলে বাঁকে বাঁকে।")) == len(syllabify("চলে বাঁকে বাঁকে"))


def test_spans_are_ordered_and_within_text():
    text = "আমাদের ছোট নদী"
    syls = syllabify(text)
    assert syls[0].start >= 0
    assert all(a.start <= b.start for a, b in zip(syls, syls[1:]))
    assert syls[-1].end <= len(text)


def test_shipped_final_schwa_lexicon_is_empty():
    from chhanda import syllable

    assert syllable.load_final_schwa_lexicon() == frozenset()
    assert syllable.FINAL_SCHWA_KEPT == frozenset()


def test_word_in_lexicon_keeps_its_final_vowel_and_is_flagged(monkeypatch):
    from chhanda import syllable

    before = syllabify("ছোট")
    assert [s.type for s in before] == ["closed"]
    assert all("final_schwa_kept_lexicon" not in s.flags for s in before)

    monkeypatch.setattr(syllable, "FINAL_SCHWA_KEPT", frozenset({"ছোট"}))
    after = syllabify("ছোট")
    assert [s.type for s in after] == ["open", "open"]
    assert after[-1].flags == ["final_schwa_kept_lexicon"]
    # Only the listed word changes.
    assert [s.type for s in syllabify("মানুষ")] == ["open", "closed"]
    assert len(syllabify("কমল")) == 2


def test_lexicon_entries_must_name_their_source():
    import pytest

    from chhanda.syllable import parse_final_schwa_lexicon

    text = "# comment\n\nছোট\tsome-poem-001\t3\n"
    assert parse_final_schwa_lexicon(text) == {"ছোট": ("some-poem-001", 3)}
    with pytest.raises(ValueError):
        parse_final_schwa_lexicon("ছোট\n")
    with pytest.raises(ValueError):
        parse_final_schwa_lexicon("ছোট\t\t3\n")
