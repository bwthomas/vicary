"""Full calendar dates (day, month and year), read wherever they appear.

A full date whose year falls in the last ``RECENT_YEARS`` years may be a student's
or a relative's birth date even with no cue beside it ("My mom wrote 3/14/2011 in
my baby book"), so the classifier masks it as one. A date the assignment's sources
also print ("NHTSA, 8 May 2019") is the source's, not the writer's, and stays.
"""
from __future__ import annotations

import datetime
from collections.abc import Iterable, Iterator

from vicary import _re as re

#: How far back a full date is still read as a possible birth date (Blake, 2026-12-19).
RECENT_YEARS = 64

_MONTHS = ("january", "february", "march", "april", "may", "june", "july",
           "august", "september", "october", "november", "december")
_MONTH_NUMBER = {name: i + 1 for i, name in enumerate(_MONTHS)}
_MONTH_NUMBER.update({name[:3]: i + 1 for i, name in enumerate(_MONTHS)})
_MONTH_NUMBER["sept"] = 9


def _ascii_caseless(word: str) -> str:
    """``word`` matching either ASCII case only, so every engine agrees ("ſept" is no month)."""
    return "".join(f"[{c}{c.upper()}]" for c in word)


_BY_LENGTH = sorted(_MONTH_NUMBER, key=len, reverse=True)
_MONTH = r"(" + "|".join(_ascii_caseless(name) for name in _BY_LENGTH) + r")\.?"
_DAY = r"([0-9]{1,2})(?:" + "|".join(_ascii_caseless(s) for s in ("st", "nd", "rd", "th")) + r")?"
#: ASCII digits and letters only: a Unicode ``\d`` or case fold differs between the ports' engines.
_FULL_DATE = re.compile(
    r"(?<![0-9/-])([0-9]{1,2})([/-])([0-9]{1,2})\2([0-9]{4}|[0-9]{2})(?![0-9/-])"
    rf"|\b{_MONTH}\s+{_DAY},?\s+([0-9]{{4}})\b"
    rf"|\b{_DAY}\s+(?:{_ascii_caseless('of')}\s+)?{_MONTH},?\s+([0-9]{{4}})\b",
)


def full_dates(text: str) -> Iterator[tuple[int, int, tuple[int, int, int]]]:
    """``(start, end, (year, month, day))`` for each valid full date in ``text``.
    Numeric dates read month first, as US schools write them."""
    this_year = datetime.date.today().year
    for m in _FULL_DATE.finditer(text):
        g = m.groups()
        if g[0] is not None:
            month, day, year = int(g[0]), int(g[2]), int(g[3])
            if len(g[3]) == 2:
                year += 2000 if 2000 + year <= this_year else 1900
        elif g[4] is not None:
            month, day, year = _MONTH_NUMBER[g[4].lower()], int(g[5]), int(g[6])
        else:
            day, month, year = int(g[7]), _MONTH_NUMBER[g[8].lower()], int(g[9])
        try:
            datetime.date(year, month, day)
        except ValueError:
            continue
        yield m.start(), m.end(), (year, month, day)


def is_recent(date: tuple[int, int, int]) -> bool:
    """Whether ``date``'s year is within the last ``RECENT_YEARS`` years."""
    this_year = datetime.date.today().year
    return this_year - RECENT_YEARS <= date[0] <= this_year


def dates_in(texts: Iterable[str]) -> frozenset[tuple[int, int, int]]:
    """Every full date the given texts print."""
    return frozenset(date for text in texts for _, _, date in full_dates(text))
