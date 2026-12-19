"""The fame dial: keep a ``full_name``-tier notable only at or above a sitelink count.

The gazetteer's ``full`` tier is cut at 10 Wikidata sitelinks, and most of its
295k names are people a student is far more likely to share a name with than to
write about. ``full_name_min_sitelinks`` raises that cut at runtime: a full name
whose human has fewer sitelinks stops counting as notable, so it masks and does
not corroborate a bare surname. 10, the default, is the tier as shipped and
never opens ``fame.txt.gz``.

The asset is written by ``vicary_build.fame``; each name sits in the highest
band it reaches, so a name is kept at ``level`` when its band is ``>= level``.
"""

from __future__ import annotations

import gzip
import threading
from collections.abc import Callable

from vicary import assets
from vicary.gazetteer import normalize

FAME_ASSET = "fame.txt.gz"
SUPPORTED_FORMAT = 1
#: The settings the dial takes. 10 is the ``full`` tier's own cut, so the default.
FAME_LEVELS = (10, 20, 50, 100, 200)
DEFAULT_FULL_NAME_MIN_SITELINKS = 10

_lock = threading.Lock()
_bands: dict[str, int] | None = None


def check_full_name_min_sitelinks(level: object) -> int:
    """``level`` as one of :data:`FAME_LEVELS`, or raise ``ValueError``."""
    if isinstance(level, bool) or not isinstance(level, int) or level not in FAME_LEVELS:
        raise ValueError(
            f"full_name_min_sitelinks must be one of "
            f"{', '.join(map(str, FAME_LEVELS))}; got {level!r}"
        )
    return level


def _parse(text: str) -> dict[str, int]:
    bands: dict[str, int] = {}
    declared: dict[int, int] = {}
    counted: dict[int, int] = {}
    current: int | None = None
    saw_header = False
    for line in text.splitlines():
        if line.startswith("#!"):
            head, _, rest = line[2:].partition(" ")
            if head == "fame":
                saw_header = True
                if int(rest.strip()) != SUPPORTED_FORMAT:
                    raise assets.AssetError(
                        f"fame asset format {rest.strip()} is not {SUPPORTED_FORMAT}")
            elif head == "band":
                band, _, count = rest.partition(" ")
                current = int(band)
                declared[current] = int(count)
                counted[current] = 0
            continue
        if line and current is not None:
            bands[line] = current
            counted[current] += 1
    if not saw_header:
        raise assets.AssetError("fame asset has no format header")
    for level, want in declared.items():
        if counted[level] != want:
            raise assets.AssetError(
                f"fame band {level} declares {want} entries, found {counted[level]} "
                "— asset is truncated")
    return bands


def bands() -> dict[str, int]:
    """Gazetteer key -> highest band reached. Loaded once, on first use."""
    global _bands
    if _bands is None:
        with _lock:
            if _bands is None:
                path, _ = assets.resolve(FAME_ASSET)
                try:
                    with gzip.open(path, "rt", encoding="utf-8") as fh:
                        _bands = _parse(fh.read())
                except OSError as exc:
                    # Raised, never "nothing is famous enough": that fallback
                    # masks every notable and reads as a tuning change.
                    raise assets.AssetError(
                        f"fame asset missing or unreadable at {path}: {exc}") from exc
    return _bands


def reset_cache() -> None:
    global _bands
    with _lock:
        _bands = None


def dialled(
    notable: Callable[[str], bool],
    tier: Callable[[str], str | None],
    level: int,
) -> Callable[[str], bool]:
    """``notable``, except a ``full_name`` name below ``level`` sitelinks is not.

    ``level`` 10 returns ``notable`` itself, so the default costs nothing.
    """
    level = check_full_name_min_sitelinks(level)
    if level == DEFAULT_FULL_NAME_MIN_SITELINKS:
        return notable
    table = bands()

    def oracle(name: str) -> bool:
        if not notable(name):
            return False
        if tier(name) != "full_name":
            return True
        return table.get(normalize(name), 10) >= level

    return oracle
