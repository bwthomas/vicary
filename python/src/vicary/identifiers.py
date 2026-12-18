"""Checksummed identifiers: IBAN (ISO 13616) and VIN (ISO 3779).

Both are long runs of letters and digits that no regex alone separates from an
order number or a product code, so each span is claimed only when its checksum
holds: precision first, a malformed number is left as written. Upper case only,
as both standards print them.
"""

from __future__ import annotations

import re

#: ISO 13616 registry: country code -> total IBAN length.
IBAN_LENGTHS: dict[str, int] = {
    "AD": 24, "AE": 23, "AL": 28, "AT": 20, "AZ": 28, "BA": 20, "BE": 16,
    "BG": 22, "BH": 22, "BI": 27, "BR": 29, "BY": 28, "CH": 21, "CR": 22,
    "CY": 28, "CZ": 24, "DE": 22, "DJ": 27, "DK": 18, "DO": 28, "EE": 20,
    "EG": 29, "ES": 24, "FI": 18, "FK": 18, "FO": 18, "FR": 27, "GB": 22,
    "GE": 22, "GI": 23, "GL": 18, "GR": 27, "GT": 28, "HR": 21, "HU": 28,
    "IE": 22, "IL": 23, "IQ": 23, "IS": 26, "IT": 27, "JO": 30, "KW": 30,
    "KZ": 20, "LB": 28, "LC": 32, "LI": 21, "LT": 20, "LU": 20, "LV": 21,
    "LY": 25, "MC": 27, "MD": 24, "ME": 22, "MK": 19, "MN": 20, "MR": 27,
    "MT": 31, "MU": 30, "NI": 28, "NL": 18, "NO": 15, "OM": 23, "PK": 24,
    "PL": 28, "PS": 29, "PT": 25, "QA": 29, "RO": 24, "RS": 22, "RU": 33,
    "SA": 24, "SC": 31, "SD": 18, "SE": 24, "SI": 19, "SK": 24, "SM": 27,
    "SO": 23, "ST": 25, "SV": 28, "TL": 23, "TN": 24, "TR": 26, "UA": 29,
    "VA": 22, "VG": 24, "XK": 20, "YE": 30,
}

#: Where an IBAN may start: two capitals and two digits, not inside a word.
#: The class leads, the lookbehind second, so the regex engine can skip ahead to a capital.
_IBAN_START = re.compile(r"[A-Z](?<![A-Za-z0-9].)[A-Z][0-9]{2}")
_ALNUM_UPPER = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789")
_ALNUM = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789")


def iban_ok(compact: str) -> bool:
    """ISO 7064 mod 97-10 over the compact IBAN: rotate four, letters A=10..Z=35, remainder 1."""
    rotated = compact[4:] + compact[:4]
    remainder = 0
    for ch in rotated:
        digits = str(ord(ch) - 55) if ch.isalpha() else ch
        for d in digits:
            remainder = (remainder * 10 + ord(d) - 48) % 97
    return remainder == 1


def iban_spans(text: str) -> list[tuple[int, int]]:
    """``(start, end)`` of each checksum-valid IBAN, plain or in groups of four."""
    spans: list[tuple[int, int]] = []
    n = len(text)
    for m in _IBAN_START.finditer(text):
        length = IBAN_LENGTHS.get(m.group(0)[:2])
        if length is None:
            continue
        i, count = m.end(), 4
        while count < length:
            # One space is allowed at each group of four, never inside one.
            if count % 4 == 0 and i < n and text[i] == " ":
                i += 1
            if i >= n or text[i] not in _ALNUM_UPPER:
                break
            i += 1
            count += 1
        if count < length or (i < n and text[i] in _ALNUM):
            continue
        if iban_ok(text[m.start():i].replace(" ", "")):
            spans.append((m.start(), i))
    return spans


#: 17 characters, no I, O or Q, not inside a longer alphanumeric run.
#: The class leads, the lookbehind second, so the regex engine can skip ahead to a candidate.
_VIN = re.compile(r"[A-HJ-NPR-Z0-9](?<![A-Za-z0-9].)[A-HJ-NPR-Z0-9]{16}(?![A-Za-z0-9])")
_VIN_VALUES: dict[str, int] = {
    **{str(d): d for d in range(10)},
    **dict(zip("ABCDEFGH", range(1, 9), strict=True)),
    **dict(zip("JKLMN", range(1, 6), strict=True)),
    "P": 7, "R": 9,
    **dict(zip("STUVWXYZ", range(2, 10), strict=True)),
}
_VIN_WEIGHTS: tuple[int, ...] = (8, 7, 6, 5, 4, 3, 2, 10, 0, 9, 8, 7, 6, 5, 4, 3, 2)


def vin_ok(vin: str) -> bool:
    """ISO 3779 check digit (position 9): weighted sum mod 11, ``10`` written ``X``."""
    total = sum(_VIN_VALUES[ch] * w for ch, w in zip(vin, _VIN_WEIGHTS, strict=True))
    expected = "X" if total % 11 == 10 else str(total % 11)
    return vin[8] == expected


def vin_spans(text: str) -> list[tuple[int, int]]:
    """``(start, end)`` of each checksum-valid VIN. A run with no letter or no digit is no VIN."""
    return [
        (m.start(), m.end()) for m in _VIN.finditer(text)
        if any(c.isdigit() for c in m.group(0)) and any(c.isalpha() for c in m.group(0))
        and vin_ok(m.group(0))
    ]
