"""`re`, with ``\\s`` and ``\\S`` pinned to the White_Space class (see `_whitespace`).

A module imports this as ``re`` and its patterns are read the same way in every port.
Anything this does not wrap is the standard library's.
"""

from __future__ import annotations

import re as _re
from typing import Any

from vicary._whitespace import pin


def _p(pattern: Any) -> Any:
    return pin(pattern) if isinstance(pattern, str) else pattern


def compile(pattern, flags=0):  # noqa: A001
    return _re.compile(_p(pattern), flags)


def search(pattern, string, flags=0):
    return _re.search(_p(pattern), string, flags)


def match(pattern, string, flags=0):
    return _re.match(_p(pattern), string, flags)


def fullmatch(pattern, string, flags=0):
    return _re.fullmatch(_p(pattern), string, flags)


def split(pattern, string, maxsplit=0, flags=0):
    return _re.split(_p(pattern), string, maxsplit=maxsplit, flags=flags)


def findall(pattern, string, flags=0):
    return _re.findall(_p(pattern), string, flags)


def finditer(pattern, string, flags=0):
    return _re.finditer(_p(pattern), string, flags)


def sub(pattern, repl, string, count=0, flags=0):
    return _re.sub(_p(pattern), repl, string, count=count, flags=flags)


def subn(pattern, repl, string, count=0, flags=0):
    return _re.subn(_p(pattern), repl, string, count=count, flags=flags)


def __getattr__(name: str) -> Any:
    return getattr(_re, name)
