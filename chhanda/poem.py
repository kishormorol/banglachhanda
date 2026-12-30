"""Poem-level meter proposal from consistency across lines.

A single line is weak evidence. Under svarabritta every syllable is one matra,
so any line whose syllable count divides by four fits on the arithmetic alone,
and an unmetrical line can still draw an exact fit. A poem is usually in one
meter, though, so the question worth asking is which (meter, pattern) accounts
for the most lines, and how well its feet respect word boundaries across them.

The scoring rule, for each pattern in `PATTERNS`:

- **Lines with no syllables are skipped.** `scan("")` and `scan("।")` fit every
  pattern exactly with nothing in them, so counting them would give every
  pattern a free vote. Their line numbers are kept in `skipped`.
- **coverage** is the share of the remaining lines that the pattern fits
  exactly. A fit with a short final foot does not count: under svarabritta
  almost any line fits that way, so it would make coverage meaningless.
- **alignment** is pooled, not averaged: the word-aligned foot boundaries of
  all covered lines divided by all their foot boundaries. Averaging per-line
  alignment would let a one-foot line, which has no boundary and so scores 1.0,
  outvote the one line whose boundary actually misses.
- **consistency** is coverage times alignment. When the covered lines have no
  internal foot boundary at all, alignment is unknown rather than perfect; the
  consistency is then coverage alone and the poem is flagged.

The pattern with the highest consistency is proposed, unless it falls below
`POEM_MIN_CONSISTENCY`, in which case the proposal is `none` (guideline hard
case 10). Per-line results are not changed by any of this: each line's own
`fits` are exactly what `scan()` returns for it.

PROVISIONAL, like the rest of the scanner: the threshold is a starting value,
and the pattern inventory it chooses from is the starting set in `meters.py`.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .meters import PATTERNS, FootFit
from .scan import Scansion, scan

NO_METER = "none"

# Below this, no pattern accounts for enough of the poem to propose it, and the
# poem is proposed as `none`. Mirrors WEAK_ALIGNMENT; set from data, not taste.
POEM_MIN_CONSISTENCY = 0.5

# Poem-level flags. Like the syllable flags, they say "a human should decide".
NO_BOUNDARY_EVIDENCE = "poem_no_boundary_evidence"
METER_TIE = "poem_meter_tie"

_EPSILON = 1e-9


@dataclass
class PatternScore:
    """How well one (meter, pattern) accounts for a poem."""

    meter: str
    pattern_name: str
    covered: list[int] = field(default_factory=list)   # line_no of lines it fits exactly
    missed: list[int] = field(default_factory=list)    # line_no of scored lines it does not
    aligned: int = 0          # word-aligned foot boundaries, summed over covered lines
    boundaries: int = 0       # foot boundaries, summed over covered lines

    @property
    def coverage(self) -> float:
        scored = len(self.covered) + len(self.missed)
        return len(self.covered) / scored if scored else 0.0

    @property
    def alignment(self) -> float | None:
        """Pooled share of foot boundaries at word boundaries; None with no boundaries.

        None rather than 1.0: a poem of one-foot lines gives no evidence about
        where its feet break, and a perfect score would hide that.
        """
        return self.aligned / self.boundaries if self.boundaries else None

    @property
    def consistency(self) -> float:
        alignment = self.alignment
        return self.coverage * (1.0 if alignment is None else alignment)


@dataclass
class PoemScansion:
    lines: list[Scansion]
    candidates: list[PatternScore]     # every pattern, best first
    skipped: list[int] = field(default_factory=list)   # line_no of lines with no syllables

    @property
    def top(self) -> PatternScore | None:
        return self.candidates[0] if self.candidates else None

    @property
    def proposed(self) -> PatternScore | None:
        """The poem's proposed pattern, or None when the proposal is `none`."""
        top = self.top
        if top is None or not top.covered or top.consistency < POEM_MIN_CONSISTENCY:
            return None
        return top

    @property
    def meter(self) -> str:
        return self.proposed.meter if self.proposed else NO_METER

    @property
    def pattern_name(self) -> str | None:
        return self.proposed.pattern_name if self.proposed else None

    @property
    def consistency(self) -> float:
        """The best pattern's consistency, reported even when the proposal is
        `none`, so that a near miss is visible as one."""
        return self.top.consistency if self.top else 0.0

    @property
    def coverage(self) -> float:
        return self.top.coverage if self.top else 0.0

    @property
    def deviating(self) -> list[int]:
        """Lines the proposed pattern does not fit: the ones to look at first.

        Empty when the proposal is `none`, since there is no poem meter for a
        line to deviate from; such a poem needs review as a whole.
        """
        return list(self.proposed.missed) if self.proposed else []

    @property
    def flags(self) -> list[str]:
        """Uncertainty about the proposal. A `none` poem carries no flags: it
        needs review as a whole anyway, and a tie at zero says nothing."""
        flags: list[str] = []
        top = self.proposed
        if top is None:
            return flags
        if top.boundaries == 0:
            flags.append(NO_BOUNDARY_EVIDENCE)
        if len(self.candidates) > 1 and abs(self.candidates[1].consistency - top.consistency) < _EPSILON:
            # Lines of open syllables scan identically in every meter (guideline
            # §4), so a tie is an honest outcome, not a bug to break quietly.
            flags.append(METER_TIE)
        return flags

    @property
    def needs_review(self) -> bool:
        return self.proposed is None or bool(self.flags) or bool(self.deviating)


def _exact_fit(fits: list[FootFit], meter: str, pattern_name: str) -> FootFit | None:
    for fit in fits:
        if fit.meter == meter and fit.pattern_name == pattern_name and fit.exact:
            return fit
    return None


def score_patterns(lines: list[Scansion], first_line_no: int = 1) -> tuple[list[PatternScore], list[int]]:
    """Score every pattern in `PATTERNS` against already-scanned lines.

    Returns the scores best first, and the line numbers skipped for having no
    syllables. Ties on consistency go to the pattern with more boundary
    evidence, then to `PATTERNS` order; `PoemScansion.flags` reports the tie.
    """
    skipped: list[int] = []
    scores = [PatternScore(meter, name) for meter, patterns in PATTERNS.items() for name, _ in patterns]
    for offset, line in enumerate(lines):
        line_no = first_line_no + offset
        if not line.syllables:
            skipped.append(line_no)
            continue
        for score in scores:
            fit = _exact_fit(line.fits, score.meter, score.pattern_name)
            if fit is None:
                score.missed.append(line_no)
            else:
                score.covered.append(line_no)
                score.aligned += fit.aligned
                score.boundaries += fit.boundaries
    order = {id(s): i for i, s in enumerate(scores)}
    scores.sort(key=lambda s: (-s.consistency, -s.coverage, -s.boundaries, order[id(s)]))
    return scores, skipped


def scan_poem(lines: list[str], first_line_no: int = 1) -> PoemScansion:
    """Scan every line, then propose one meter and pattern for the whole poem.

    Line numbers count from `first_line_no` (1 by default, as `line_no` does in
    the corpus records), so `deviating` and `skipped` can be joined to them.
    """
    scanned = [scan(text) for text in lines]
    candidates, skipped = score_patterns(scanned, first_line_no)
    return PoemScansion(lines=scanned, candidates=candidates, skipped=skipped)
