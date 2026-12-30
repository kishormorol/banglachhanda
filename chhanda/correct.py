"""Correct the scanner's draft annotation records, one line at a time.

    python -m chhanda.correct corpus/pilot.jsonl -o my-corrections.jsonl

A terminal tool for a human annotator. It shows one record at a time, records
that need review first, takes one-line commands, and writes every record to a
new file. A record is changed in that file only when the annotator saves it;
every other line is copied from the input byte for byte. Type `help` in the
tool for the commands. The editing logic is in `chhanda/record.py`.
"""
from __future__ import annotations

import argparse
import sys
import textwrap
from pathlib import Path
from typing import Callable

from . import record as rec
from .meters import BENGALI_NAMES, METERS

HELP = """\
commands (I is a syllable number, as shown before each syllable)
  t I                 toggle syllable I between open and closed
  type I o|c          set syllable I open (o) or closed (c)
  m I o|c             merge syllable I with I+1; say whether the result is open or closed
  cuts I              list where syllable I can be split
  s I AT o|c o|c      split syllable I AT characters from its start; give both types
  feet B B ...        feet start at these syllables, e.g. "feet 5 10" gives [0,5) [5,10) [10,n)
  feet                one foot for the whole line
  feet -              no feet (for example free verse)
  short yes|no        short final foot (অতিপর্ব) present or not
  confirm             accept the scanner's proposed meter
  meter M REASON      override with meter M (akkharbritta, matrabritta, svarabritta, none)
                      and a reason; a unique prefix of the meter name is enough
  meter -             clear the meter decision
  licence yes|no      the line scans only under a stretched reading (hard case 8)
  register R          sadhu, chalit or mixed
  note TEXT           replace the notes; "note -" clears them
  reset               throw away unsaved changes to this record
  save                check this record and write it, signed with your id, to the output
  n, p, go N          next, previous, or the Nth record in the queue
  q                   quit (refused with unsaved changes; "q!" quits anyway)
  help                this list
Nothing is changed for you: the tool refuses an edit that does not fit, it does not fix it."""

YES_NO = {"yes": True, "y": True, "no": False, "n": False}
TYPE_WORDS = {"o": rec.OPEN, "open": rec.OPEN, "c": rec.CLOSED, "closed": rec.CLOSED}


def _type(word: str) -> str:
    try:
        return TYPE_WORDS[word.lower()]
    except KeyError:
        raise rec.EditError(f"type must be o (open) or c (closed), not {word!r}") from None


def _int(word: str) -> int:
    try:
        return int(word)
    except ValueError:
        raise rec.EditError(f"expected a number, not {word!r}") from None


def _yes_no(word: str) -> bool:
    try:
        return YES_NO[word.lower()]
    except KeyError:
        raise rec.EditError(f"expected yes or no, not {word!r}") from None


def _meter(word: str) -> str:
    matches = [m for m in rec.CONFIRMABLE if m.startswith(word.lower())]
    if len(matches) != 1:
        raise rec.EditError(f"meter must be one of {', '.join(rec.CONFIRMABLE)}, not {word!r}")
    return matches[0]


def review_order(records: list[dict]) -> list[int]:
    """Indices of the records, those needing review first, file order otherwise."""
    return sorted(range(len(records)), key=lambda k: not records[k].get("needs_review", False))


class Session:
    """The state of one correction session, driven by one command at a time.

    `raws` are the input lines exactly as read. `saved` maps a record's index to
    the line that replaces it in the output; anything not in it is written as
    the raw input line.
    """

    def __init__(
        self,
        raws: list[str],
        records: list[dict],
        output: Path,
        annotator: str,
        saved: dict[int, dict] | None = None,
        say: Callable[[str], None] = print,
    ):
        self.raws = raws
        self.original = records
        self.output = output
        self.annotator = rec.check_annotator_id(annotator)
        self.saved: dict[int, dict] = dict(saved or {})
        self.say = say
        self.queue = review_order(records)
        self.pos = 0
        self.draft = self._base()

    # --- state -----------------------------------------------------------

    @property
    def index(self) -> int:
        return self.queue[self.pos]

    def _base(self) -> dict:
        """The last saved version of the current record, else the input."""
        return self.saved.get(self.index, self.original[self.index])

    @property
    def dirty(self) -> bool:
        return self.draft != self._base()

    def output_lines(self) -> list[str]:
        return [
            rec.dumps(self.saved[k]) if k in self.saved else raw
            for k, raw in enumerate(self.raws)
        ]

    # --- display ---------------------------------------------------------

    def render(self) -> str:
        r = self.draft
        n = len(self.queue)
        status = "saved" if self.index in self.saved else "not saved"
        if self.dirty:
            status += ", unsaved changes"
        lines = [
            f"--- {self.pos + 1} of {n} (needs-review first) · line {self.index + 1} of the file · {status} ---",
            f"poem      {r['poem_id']}   line {r['line_no']}   register {r['register']}"
            + ("   NEEDS REVIEW" if r.get("needs_review") else ""),
            f"text      {r['text']}",
            "",
            "syllables (O open, C closed, * scanner flag; spaces between words, ‖ between feet)",
        ]
        foot_starts = {a for a, _ in r["feet"][1:]}
        tokens: list[str] = []
        for i, s in enumerate(r["syllables"]):
            if i in foot_starts:
                tokens.append("‖")
            mark = "C" if s["type"] == rec.CLOSED else "O"
            tokens.append(f"{i}:{rec.syllable_text(r, i)}/{mark}{'*' if s['flags'] else ''}")
            if s["word_final"] and i + 1 < len(r["syllables"]):
                tokens.append(" ")
        lines += textwrap.wrap(
            " ".join(tokens), width=78, initial_indent="  ", subsequent_indent="  ",
            break_long_words=False, break_on_hyphens=False, drop_whitespace=True,
        ) or ["  (no syllables)"]
        flagged = [(i, s) for i, s in enumerate(r["syllables"]) if s["flags"]]
        if flagged:
            lines.append("flags")
            lines += [f"  {i} {rec.syllable_text(r, i)}: {', '.join(s['flags'])}" for i, s in flagged]
        feet = " ".join(f"[{a},{b})" for a, b in r["feet"]) or "none"
        lines.append(f"feet      {feet}   short final foot: {'yes' if r['short_final_foot'] else 'no'}")
        lines.append("derived matra (computed with chhanda.meters, to check the feet; never saved)")
        for meter, (total, per_foot) in rec.derived_matra(r).items():
            feet_part = " + ".join(map(str, per_foot)) if per_foot else "-"
            lines.append(f"  {meter:<13} {BENGALI_NAMES[meter]:<11} {total:>3}   by foot {feet_part}")
        m = r["meter"]
        proposal = m["proposed"] or "nothing (no pattern fits)"
        if m["proposed"]:
            proposal += f" ({m['pattern']}, word alignment {m['alignment']}{', weak' if m['weak'] else ''})"
        lines.append(f"meter     scanner proposed {proposal}")
        decision = m["confirmed"] or "not decided"
        if m["confirmed"] and m["override_reason"]:
            decision += f" (override: {m['override_reason']})"
        lines.append(f"          your decision    {decision}")
        lines.append(f"licence   {'yes' if r['licence'] else 'no'}   notes: {r['notes'] or '-'}")
        changed = self._changed_fields()
        if changed:
            lines.append(f"changed from the input: {', '.join(changed)}")
        return "\n".join(lines)

    def _changed_fields(self) -> list[str]:
        before, after = self.original[self.index], self.draft
        out = [k for k in after if k != "meter" and before.get(k) != after.get(k)]
        out += [f"meter.{k}" for k in after["meter"] if before["meter"].get(k) != after["meter"][k]]
        return out

    # --- commands --------------------------------------------------------

    def handle(self, line: str) -> bool:
        """Run one command. Returns False when the session should end."""
        words = line.split()
        if not words:
            self.say(self.render())
            return True
        command, args = words[0].lower(), words[1:]
        rest = line.strip()[len(words[0]):].strip()
        try:
            return self._dispatch(command, args, rest)
        except rec.EditError as exc:
            self.say(f"refused: {exc}")
            return True

    def _edit(self, new: dict) -> None:
        self.draft = new
        self.say(self.render())

    def _dispatch(self, command: str, args: list[str], rest: str) -> bool:
        r = self.draft
        need = {"t": 1, "type": 2, "m": 2, "cuts": 1, "s": 4, "short": 1,
                "licence": 1, "register": 1, "go": 1}
        wanted = need.get(command.rstrip("!"))
        if wanted is not None and len(args) != wanted:
            raise rec.EditError(f"{command} takes {wanted} argument(s); type help")

        if command in ("help", "h", "?"):
            self.say(HELP)
        elif command == "show":
            self.say(self.render())
        elif command == "t":
            self._edit(rec.toggle_type(r, _int(args[0])))
        elif command == "type":
            self._edit(rec.set_type(r, _int(args[0]), _type(args[1])))
        elif command == "m":
            self._edit(rec.merge(r, _int(args[0]), _type(args[1])))
        elif command == "cuts":
            i = _int(args[0])
            points = rec.cut_points(r, i)
            text = rec.syllable_text(r, i)
            if not points:
                self.say(f"syllable {i} ({text}) cannot be split")
            for k in points:
                self.say(f"  s {i} {k} ...   gives {text[:k]} | {text[k:]}")
        elif command == "s":
            self._edit(rec.split(r, _int(args[0]), _int(args[1]), _type(args[2]), _type(args[3])))
        elif command == "feet":
            if args == ["-"]:
                self._edit(rec.clear_feet(r))
            else:
                self._edit(rec.set_feet(r, [_int(a) for a in args]))
        elif command == "short":
            self._edit(rec.set_short_final_foot(r, _yes_no(args[0])))
        elif command == "confirm":
            self._edit(rec.confirm(r))
        elif command == "meter":
            if not args:
                raise rec.EditError("meter takes a meter name, then a reason if it overrides")
            if args == ["-"]:
                self._edit(rec.clear_meter(r))
            else:
                reason = rest[len(args[0]):].strip()
                self._edit(rec.set_meter(r, _meter(args[0]), reason or None))
        elif command == "licence":
            self._edit(rec.set_licence(r, _yes_no(args[0])))
        elif command == "register":
            self._edit(rec.set_register(r, args[0].lower()))
        elif command == "note":
            self._edit(rec.set_notes(r, "" if rest == "-" else rest))
        elif command == "reset":
            self._edit(self._base())
        elif command == "save":
            self.save()
        elif command in ("n", "next", "n!", "next!"):
            self._move(self.pos + 1, force=command.endswith("!"))
        elif command in ("p", "prev", "p!", "prev!"):
            self._move(self.pos - 1, force=command.endswith("!"))
        elif command in ("go", "go!"):
            self._move(_int(args[0]) - 1, force=command.endswith("!"))
        elif command in ("q", "quit", "q!", "quit!"):
            if self.dirty and not command.endswith("!"):
                raise rec.EditError("this record has unsaved changes: save, reset, or q! to quit without saving")
            self.say(f"{len(self.saved)} record(s) saved in {self.output}")
            return False
        else:
            raise rec.EditError(f"unknown command {command!r}; type help")
        return True

    def _move(self, pos: int, force: bool = False) -> None:
        if not 0 <= pos < len(self.queue):
            raise rec.EditError(f"no record {pos + 1}; the queue has 1 to {len(self.queue)}")
        if self.dirty and not force:
            raise rec.EditError("this record has unsaved changes: save or reset first (or add ! to discard them)")
        self.pos = pos
        self.draft = self._base()
        self.say(self.render())

    def save(self) -> None:
        signed = rec.sign(self.draft, self.annotator)
        self.saved[self.index] = signed
        self.draft = signed
        rec.write_jsonl(self.output, self.output_lines())
        self.say(f"saved line {self.index + 1} as {self.annotator} to {self.output}")


# --- start-up ----------------------------------------------------------------


def _same_file(a: Path, b: Path) -> bool:
    if b.exists():
        return a.resolve() == b.resolve() or a.samefile(b)
    return a.resolve() == b.resolve()


def resume_saved(rows: list[tuple[str, dict]], previous: list[tuple[str, dict]], annotator: str) -> dict[int, dict]:
    """Records saved in an earlier session, from that session's output file.

    The earlier output must line up with the input record for record. A line
    that differs from the input is taken as saved, and must have been signed by
    this annotator and still pass validation.
    """
    if len(previous) != len(rows):
        raise ValueError(f"the output has {len(previous)} records but the input has {len(rows)}")
    saved: dict[int, dict] = {}
    for k, ((raw, record), (old_raw, old)) in enumerate(zip(rows, previous)):
        if old_raw == raw:
            continue
        key = ("poem_id", "line_no", "text")
        if [old.get(f) for f in key] != [record.get(f) for f in key]:
            raise ValueError(f"line {k + 1} of the output is not the same verse line as the input")
        if old.get("annotator") != annotator:
            raise ValueError(f"line {k + 1} of the output was not saved by {annotator}")
        problems = rec.validate(old)
        if problems:
            raise ValueError(f"line {k + 1} of the output fails validation: {'; '.join(problems)}")
        saved[k] = old
    return saved


def ask_annotator(read: Callable[[str], str] = input) -> str:
    while True:
        answer = read("Annotator id (a short code such as A2, not your name): ").strip()
        try:
            return rec.check_annotator_id(answer)
        except rec.EditError as exc:
            print(exc)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="chhanda-correct", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("input", type=Path, help="JSONL file of records, e.g. corpus/pilot.jsonl")
    parser.add_argument("-o", "--output", type=Path, required=True,
                        help="new file for the corrected records; never the input")
    parser.add_argument("--annotator", help="your annotator id, e.g. A2 (asked for if not given)")
    parser.add_argument("--resume", action="store_true",
                        help="continue an earlier session whose output file already exists")
    args = parser.parse_args(argv)

    if _same_file(args.input, args.output):
        parser.error("the output must be a different file from the input")
    if args.output.exists() and not args.resume:
        parser.error(f"{args.output} exists; pass --resume to continue that session, or choose a new file")
    if args.resume and not args.output.exists():
        parser.error(f"--resume given but {args.output} does not exist")

    try:
        rows = rec.load_jsonl(args.input)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    if not rows:
        parser.error(f"{args.input} has no records")
    bad = [(k, p) for k, (_, r) in enumerate(rows) if (p := rec.validate(r))]
    if bad:
        k, problems = bad[0]
        parser.error(f"{len(bad)} input record(s) fail validation; line {k + 1}: {'; '.join(problems)}")

    try:
        annotator = rec.check_annotator_id(args.annotator) if args.annotator else ask_annotator()
    except rec.EditError as exc:
        parser.error(str(exc))
    except EOFError:
        return 1

    saved: dict[int, dict] = {}
    if args.resume:
        try:
            saved = resume_saved(rows, rec.load_jsonl(args.output), annotator)
        except (OSError, ValueError) as exc:
            parser.error(f"cannot resume from {args.output}: {exc}")

    try:
        import readline  # noqa: F401  line editing where the platform has it
    except ImportError:
        pass

    session = Session([raw for raw, _ in rows], [r for _, r in rows], args.output, annotator, saved)
    print(f"{len(rows)} records from {args.input}; {len(saved)} already saved. "
          f"Your id {annotator} goes on each record you save, and only on those.")
    if not args.resume:
        rec.write_jsonl(args.output, session.output_lines())
    print("Type help for the commands.\n")
    print(session.render())
    while True:
        try:
            line = input("> ")
        except (EOFError, KeyboardInterrupt):
            print()
            if session.dirty:
                print("unsaved changes to this record were not saved")
            print(f"{len(session.saved)} record(s) saved in {args.output}")
            return 0
        if not session.handle(line):
            return 0


if __name__ == "__main__":
    raise SystemExit(main())
