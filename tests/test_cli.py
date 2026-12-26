import io
import json

from chhanda import scan, to_annotation
from chhanda.__main__ import main


def test_line_argument(capsys):
    assert main(["শব্দ"]) == 0
    assert capsys.readouterr().out == scan("শব্দ").summary() + "\n"


def test_stdin_skips_blank_lines(monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin", io.StringIO("শব্দ\n  \nনদী"))
    assert main([]) == 0
    assert capsys.readouterr().out == "".join(scan(line).summary() + "\n" for line in ["শব্দ", "নদী"])


def test_json_lines(monkeypatch, capsys):
    lines = ["শব্দ", "নদী"]
    monkeypatch.setattr("sys.stdin", io.StringIO("\n".join(lines)))
    assert main(["--json"]) == 0
    output = capsys.readouterr().out
    assert "শব্দ" in output
    assert [json.loads(row) for row in output.splitlines()] == [to_annotation(line) for line in lines]
