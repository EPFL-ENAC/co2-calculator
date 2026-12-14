"""User input in a LIKE pattern matches literally (CodeAuditor, 2026-12-14)."""

import re
from pathlib import Path

from app.utils.sql_like import escape_like

APP = Path(__file__).parents[3] / "app"
# An f-string pattern given to like() or ilike().
PATTERN = re.compile(r"\.i?like\(\s*f[\"']")


def test_escape_like_escapes_the_wildcards() -> None:
    assert escape_like("100%_a\\b") == "100\\%\\_a\\\\b"


def _call(source: str, start: int) -> str:
    """The text of the call that opens at the first parenthesis after start."""
    depth = 0
    for index in range(source.index("(", start), len(source)):
        depth += {"(": 1, ")": -1}.get(source[index], 0)
        if depth == 0:
            return source[start : index + 1]
    return source[start:]


def test_every_formatted_pattern_declares_its_escape() -> None:
    # A pattern built from a variable must go through escape_like, and the
    # call must then name the escape character.
    missing = []
    for path in sorted(APP.rglob("*.py")):
        source = path.read_text()
        for match in PATTERN.finditer(source):
            if "escape=" not in _call(source, match.start()):
                line = source.count("\n", 0, match.start()) + 1
                missing.append(f"{path.relative_to(APP)}:{line}")
    assert missing == []
