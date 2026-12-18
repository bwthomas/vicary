"""The one whitespace class every port reads: the Unicode White_Space property.

Its 25 characters are listed in conformance/whitespace.json. U+001C-001F, which
Python's ``\\s`` and ``str.isspace`` also match, and U+FEFF, which JavaScript's ``\\s``
matches, are not members. Text is never stripped, split or matched against ``\\s``
except through this module, so the three ports cannot drift apart again.
"""

from __future__ import annotations

import functools
import re

#: The class body, in the escape syntax ``re`` reads; inside ``[...]`` or alone.
RANGES = r"\t-\r\x20\x85\xa0  -     　"
CLASS = f"[{RANGES}]"
_EDGES = re.compile(f"^{CLASS}+|{CLASS}+$")
_RUN = re.compile(f"{CLASS}+")
_NOT_SPACE = re.compile(f"[^{RANGES}]")


@functools.cache
def pin(pattern: str) -> str:
    """`pattern` with ``\\s`` and ``\\S`` read as the White_Space class."""
    out: list[str] = []
    in_class = False
    i = 0
    while i < len(pattern):
        ch = pattern[i]
        if ch == "\\" and i + 1 < len(pattern):
            nxt = pattern[i + 1]
            if nxt == "s":
                out.append(RANGES if in_class else CLASS)
            elif nxt == "S" and not in_class:
                out.append(f"[^{RANGES}]")
            else:
                out.append(ch + nxt)
            i += 2
            continue
        if in_class:
            if ch == "]":
                in_class = False
        elif ch == "[":
            in_class = True
            out.append(ch)
            i += 1
            if i < len(pattern) and pattern[i] == "^":
                out.append("^")
                i += 1
            if i < len(pattern) and pattern[i] == "]":
                out.append("\\]")
                i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def strip(text: str) -> str:
    """``text.strip()`` over White_Space."""
    return _EDGES.sub("", text)


def split(text: str) -> list[str]:
    """``text.split()`` over White_Space: fields between runs, none empty."""
    return [part for part in _RUN.split(text) if part]


def blank(text: str) -> bool:
    """``not text.strip()`` over White_Space."""
    return _NOT_SPACE.search(text) is None


def isspace(text: str) -> bool:
    """``text.isspace()`` over White_Space: non-empty and nothing else."""
    return bool(text) and blank(text)
