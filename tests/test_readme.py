"""Run the README's interactive examples without treating Markdown as output."""

import doctest
import re
from pathlib import Path

README = Path(__file__).resolve().parents[1] / "README.md"
PYTHON_BLOCK = re.compile(r"^```python[ \t]*\n(.*?)^```[ \t]*$", re.MULTILINE | re.DOTALL)


def test_readme_examples():
    text = README.read_text(encoding="utf-8")
    parser = doctest.DocTestParser()
    runner = doctest.DocTestRunner()
    for block in PYTHON_BLOCK.finditer(text):
        # Each fence is a fresh session. Keep the original line numbers on failure.
        offset = text.count("\n", 0, block.start(1))
        session = parser.get_doctest(
            block[1], {}, f"README.md:{offset + 1}", str(README), offset
        )
        runner.run(session)

    result = runner.summarize()
    assert result.failed == 0
    # Guard against a fence or prompt edit silently dropping existing examples.
    assert result.attempted >= 5
