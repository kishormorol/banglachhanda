"""The correction tool's session and command line, on constructed records."""
import io
import json

import pytest

from chhanda import correct
from chhanda import record as rec
from tests.test_record import draft


def raw_lines():
    """Three records written in a style json.dumps would not reproduce, so a
    re-serialised line could not pass for an untouched one."""
    out = []
    for n in range(3):
        r = draft()
        r["line_no"] = n + 1
        r["needs_review"] = n == 2
        out.append(json.dumps(r, ensure_ascii=True, separators=(",", ":"), sort_keys=True))
    return out


def make_session(tmp_path, annotator="A2"):
    raws = raw_lines()
    messages = []
    session = correct.Session(raws, [json.loads(x) for x in raws], tmp_path / "out.jsonl",
                              annotator, say=messages.append)
    return session, messages


def run(session, *commands):
    for c in commands:
        assert session.handle(c)


def test_needs_review_records_come_first(tmp_path):
    session, _ = make_session(tmp_path)
    assert session.queue == [2, 0, 1]
    assert session.draft["line_no"] == 3


def test_screen_shows_structure_feet_flags_and_derived_matra(tmp_path):
    session, _ = make_session(tmp_path)
    screen = session.render()
    assert "0:ক/O 1:ম/O* 2:ল/O" in screen
    assert "‖ 3:শব্/C" in screen
    assert "schwa_medial_uncertain" in screen
    assert "svarabritta" in screen and "never saved" in screen
    assert "proposed svarabritta" in screen and "not decided" in screen


def test_correct_and_save_one_record(tmp_path):
    session, messages = make_session(tmp_path)
    run(session, "m 1 c", "feet 2", "meter matra the closed syllables carry it",
        "licence yes", "register chalit", "note checked by ear", "save")
    assert messages[-1].startswith("saved line 3 as A2")
    out = (tmp_path / "out.jsonl").read_text(encoding="utf-8").splitlines()
    raws = raw_lines()
    assert out[0] == raws[0] and out[1] == raws[1], "unsaved records must be byte-identical"
    saved = json.loads(out[2])
    assert rec.validate(saved) == []
    assert saved["annotator"] == "A2"
    assert saved["meter"]["proposed"] == "svarabritta"        # the scanner's, untouched
    assert saved["meter"]["confirmed"] == "matrabritta"
    assert saved["meter"]["override_reason"] == "the closed syllables carry it"
    assert (saved["licence"], saved["register"], saved["notes"]) == (True, "chalit", "checked by ear")
    assert [s["span"] for s in saved["syllables"]] == [[0, 1], [1, 3], [4, 7], [7, 8]]
    assert saved["feet"] == [[0, 2], [2, 4]]
    assert "matra" not in out[2].replace("matrabritta", "")


def test_save_is_refused_until_the_meter_is_decided(tmp_path):
    session, messages = make_session(tmp_path)
    run(session, "t 0", "save")
    assert messages[-1].startswith("refused: decide the meter")
    assert not (tmp_path / "out.jsonl").exists()


def test_override_without_a_reason_is_refused(tmp_path):
    session, messages = make_session(tmp_path)
    run(session, "meter akkhar")
    assert "needs a reason" in messages[-1]
    assert session.draft["meter"]["confirmed"] is None


def test_bad_commands_are_refused_without_changing_anything(tmp_path):
    session, messages = make_session(tmp_path)
    before = json.dumps(session.draft)
    for command in ("m 2 c", "s 3 2 o c", "t 99", "feet 0", "frobnicate", "type 1 heavy", "m 1",
                    "go!", "go 9", "meter", "short maybe", "register formal"):
        run(session, command)
        assert messages[-1].startswith("refused:"), command
    assert json.dumps(session.draft) == before


def test_cannot_leave_a_record_with_unsaved_changes(tmp_path):
    session, messages = make_session(tmp_path)
    run(session, "t 0", "n")
    assert "unsaved changes" in messages[-1] and session.pos == 0
    assert session.handle("q") is True, "quit is refused with unsaved changes"
    run(session, "n!")
    assert session.pos == 1 and not session.dirty
    run(session, "p")
    assert session.draft["syllables"][0]["type"] == "open", "discarded edit stays discarded"


def test_reset_returns_to_the_last_save(tmp_path):
    session, _ = make_session(tmp_path)
    run(session, "confirm", "save", "t 0", "reset")
    assert not session.dirty
    assert session.draft["annotator"] == "A2"


def test_only_saved_records_are_signed(tmp_path):
    session, _ = make_session(tmp_path)
    run(session, "confirm", "save", "go 3", "t 0", "n!")   # opened and edited, never saved
    out = [json.loads(x) for x in (tmp_path / "out.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [r["annotator"] for r in out] == [None, None, "A2"]


def test_quit(tmp_path):
    session, _ = make_session(tmp_path)
    assert session.handle("q") is False


# --- command line ------------------------------------------------------------


def write_input(tmp_path):
    path = tmp_path / "in.jsonl"
    path.write_text("\n".join(raw_lines()) + "\n", encoding="utf-8")
    return path


def test_main_end_to_end(tmp_path, monkeypatch, capsys):
    src = write_input(tmp_path)
    before = src.read_bytes()
    out = tmp_path / "out.jsonl"
    monkeypatch.setattr("sys.stdin", io.StringIO("confirm\nsave\nn\nq\n"))
    assert correct.main([str(src), "-o", str(out), "--annotator", "A3"]) == 0
    assert src.read_bytes() == before, "the input is never written"
    lines = out.read_text(encoding="utf-8").splitlines()
    assert lines[0:2] == raw_lines()[0:2]
    assert json.loads(lines[2])["annotator"] == "A3"
    assert "1 record(s) saved" in capsys.readouterr().out


def test_main_writes_an_untouched_copy_when_nothing_is_saved(tmp_path, monkeypatch):
    src = write_input(tmp_path)
    out = tmp_path / "out.jsonl"
    monkeypatch.setattr("sys.stdin", io.StringIO("t 0\nq!\n"))
    assert correct.main([str(src), "-o", str(out), "--annotator", "A3"]) == 0
    assert out.read_bytes() == src.read_bytes()


def test_main_refuses_to_write_over_the_input(tmp_path):
    src = write_input(tmp_path)
    with pytest.raises(SystemExit):
        correct.main([str(src), "-o", str(src), "--annotator", "A3"])
    with pytest.raises(SystemExit):
        correct.main([str(src), "-o", str(tmp_path / "." / "in.jsonl"), "--annotator", "A3"])


def test_main_refuses_an_existing_output_without_resume(tmp_path):
    src = write_input(tmp_path)
    out = tmp_path / "out.jsonl"
    out.write_text("", encoding="utf-8")
    with pytest.raises(SystemExit):
        correct.main([str(src), "-o", str(out), "--annotator", "A3"])


def test_main_refuses_a_personal_annotator_id(tmp_path):
    src = write_input(tmp_path)
    with pytest.raises(SystemExit):
        correct.main([str(src), "-o", str(tmp_path / "out.jsonl"), "--annotator", "Jane Doe"])


def test_main_asks_for_the_id_once(tmp_path, monkeypatch):
    src = write_input(tmp_path)
    out = tmp_path / "out.jsonl"
    monkeypatch.setattr("sys.stdin", io.StringIO("Jane Doe\nB7\nconfirm\nsave\nq\n"))
    assert correct.main([str(src), "-o", str(out)]) == 0
    assert json.loads(out.read_text(encoding="utf-8").splitlines()[2])["annotator"] == "B7"


def test_resume_keeps_earlier_saves(tmp_path, monkeypatch):
    src = write_input(tmp_path)
    out = tmp_path / "out.jsonl"
    monkeypatch.setattr("sys.stdin", io.StringIO("confirm\nsave\nq\n"))
    correct.main([str(src), "-o", str(out), "--annotator", "A3"])
    first = out.read_text(encoding="utf-8")

    monkeypatch.setattr("sys.stdin", io.StringIO("n\nconfirm\nsave\nq\n"))
    assert correct.main([str(src), "-o", str(out), "--annotator", "A3", "--resume"]) == 0
    lines = out.read_text(encoding="utf-8").splitlines()
    assert lines[2] == first.splitlines()[2]
    assert [json.loads(x)["annotator"] for x in lines] == ["A3", None, "A3"]
    assert lines[1] == raw_lines()[1]


def test_resume_refuses_someone_elses_output(tmp_path, monkeypatch):
    src = write_input(tmp_path)
    out = tmp_path / "out.jsonl"
    monkeypatch.setattr("sys.stdin", io.StringIO("confirm\nsave\nq\n"))
    correct.main([str(src), "-o", str(out), "--annotator", "A3"])
    with pytest.raises(SystemExit):
        correct.main([str(src), "-o", str(out), "--annotator", "A4", "--resume"])
