# Contributing to banglachhanda

Thanks for looking. This is a small research project, so the rules below are
mostly about keeping the data honest; the code side is ordinary Python.

Before you start, read the [code of conduct](CODE_OF_CONDUCT.md) and the
[AI policy](AI_POLICY.md). If you plan to use an AI tool, the second one matters.

## Setup

Python 3.10 or newer. No runtime dependencies.

```
git clone https://github.com/kishormorol/banglachhanda
cd banglachhanda
python3 -m venv .venv
.venv/bin/pip install --upgrade pip      # editable installs need pip 21.3+
.venv/bin/pip install -e ".[dev]"
.venv/bin/python -m pytest -q
```

All tests should pass before you change anything. CI runs the same command on
Python 3.10 to 3.13 for every push and pull request.

## Picking something to work on

Start with an issue labelled
[`good first issue`](https://github.com/kishormorol/banglachhanda/labels/good%20first%20issue).
Each one names the files, the current behaviour, what to change and how to test
it. Comment on the issue before you start so two people do not do the same work.
For anything larger, open an issue first and agree the approach; a pull request
that arrives with a design nobody discussed is hard to review.

## The design rule

**Structure is annotated; matra is computed.** Annotation records hold
syllabification, open/closed and foot boundaries. Matra counts are derived from
those by `chhanda/meters.py` and are never stored. A pull request that adds a
matra field to a record, or asks annotators to type one, will not be merged:
it would bake the textbook rules into the data the project exists to test them
against. The README explains this at more length.

## Flags, not guesses

Where a rule could plausibly go either way, the scanner sets a flag on the
syllable and carries on. It does not pick an answer quietly. If you change a
rule:

- keep the flag when the outcome is still uncertain, and add a new flag rather
  than a silent decision for a new uncertain case;
- add the flag to the table in `README.md`, with the guideline hard case it
  corresponds to (`docs/annotation-guide-v0.1.html`, §6);
- add a test that shows a word raising it.

`scan(line).needs_review` is true whenever anything is flagged. A change that
lowers the review rate by deciding cases the guideline leaves to a human is a
regression, even if every test still passes.

No test may assert the "correct" meter of a canonical poem. Until a prosody
specialist has signed off the guideline, that would be inventing ground truth.
Test rules on synthetic syllables or on single words, as the existing tests do.

## Corpus and annotation changes

The corpus, the annotation guideline and the dataset card are under
**CC BY-SA 4.0** ([LICENSE-DATA](LICENSE-DATA)); the code is MIT. By changing
anything in `corpus/*.jsonl`, `docs/` or `hf/README.md` you agree to release
that change under CC BY-SA 4.0.

- **Poets must be out of copyright** where the corpus is redistributed. Add a
  poet only through the `POETS` table in `corpus/fetch_wikisource.py`, with a
  death year, and only once life + 60 has run out. US public domain is not
  enough; the README explains why Kazi Nazrul Islam is excluded until 2037.
- **Annotations follow the guideline**, `docs/annotation-guide-v0.1.html`.
  Where your reading departs from it, say so in the record's
  `override_reason` or `notes` rather than editing silently. If you think the
  guideline itself is wrong, open an issue with the annotation question
  template.
- **Correct records with the tool** (`python -m chhanda.correct`, see the
  README) rather than by hand. It keeps spans, feet and the schema valid and
  writes your id only on the records you save.
- **Machine output is not a human check.** Do not set `meter.confirmed` or
  `annotator` on a record you did not check yourself, line by line. See the
  [AI policy](AI_POLICY.md).
- The Hugging Face dataset is a separate copy. Do not try to sync it; the
  maintainer does that after merging, and CI will say if it has drifted.

## Pull requests

- One change per pull request, with a test for any change in behaviour.
- Fill in the template, including the AI disclosure.
- Keep the README in step when you change what the scanner does or reports.
- Be ready to explain any line of your change in review.
