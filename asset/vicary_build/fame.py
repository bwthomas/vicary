"""Build ``fame.txt.gz``: the gazetteer's ``full`` tier, banded by Wikidata sitelinks.

The fame dial (``full_name_min_sitelinks``) keeps a full name only when the human
it names has at least that many sitelinks. The ``full`` tier is cut at 10, so the
dial's floor and default is 10 and needs no file; this asset carries the names at
20 or more, each in the highest band it reaches, so a front door loads it only
when someone turns the dial up.

Built from the same ``humans`` fetch as the gazetteer (``--cache-dir``) and
restricted to keys already in the shipped ``full`` tier, so a later upstream cut
cannot add a name the gazetteer does not carry. A key whose label is missing from
the fetch sits at the tier's floor, 10, and masks at every setting above it.

Format::

    #!fame 1
    #!meta {...}
    #!band 20 <n>       names with 20 <= sitelinks < 50
    ...
    #!band 200 <n>      names with sitelinks >= 200
"""

from __future__ import annotations

import gzip
import io
import json
from pathlib import Path

FAME_ASSET = "fame.txt.gz"
FORMAT = 1
#: Lower bound of each band, ascending. 10 is the ``full`` tier's own cut.
BANDS = (20, 50, 100, 200)


def band_of(sitelinks: int) -> int | None:
    """The highest band ``sitelinks`` reaches, or ``None`` below the first."""
    reached = [b for b in BANDS if sitelinks >= b]
    return reached[-1] if reached else None


def build_bands(
    humans: list[tuple[str, int]], full_tier: set[str] | frozenset[str],
    normalize,
) -> dict[int, set[str]]:
    """Each ``full`` key at its highest sitelink count across labels, banded."""
    best: dict[str, int] = {}
    for label, sitelinks in humans:
        key = normalize(label)
        if key in full_tier and sitelinks > best.get(key, 0):
            best[key] = sitelinks
    bands: dict[int, set[str]] = {b: set() for b in BANDS}
    for key, sitelinks in best.items():
        band = band_of(sitelinks)
        if band is not None:
            bands[band].add(key)
    return bands


def write_asset(path: Path, bands: dict[int, set[str]], meta: dict) -> int:
    buffer = io.StringIO()
    buffer.write(f"#!fame {FORMAT}\n")
    buffer.write("#!meta " + json.dumps(meta, sort_keys=True) + "\n")
    for band in BANDS:
        entries = sorted(bands.get(band, ()))
        buffer.write(f"#!band {band} {len(entries)}\n")
        for entry in entries:
            buffer.write(entry + "\n")
    # mtime=0: an unchanged cut is byte-identical, as for the gazetteer.
    with gzip.GzipFile(filename=str(path), mode="wb", compresslevel=9, mtime=0) as fh:
        fh.write(buffer.getvalue().encode("utf-8"))
    return path.stat().st_size


def describe(path: Path) -> dict:
    """``{"format", "bands"}`` read back from the written file, for the manifest."""
    fmt = 0
    bands: dict[str, int] = {}
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        for line in fh:
            if line.startswith("#!fame "):
                fmt = int(line.split()[1])
            elif line.startswith("#!band "):
                _, band, count = line.split()
                bands[band] = int(count)
    return {"format": fmt, "bands": bands}


def rebuild(cache_dir: Path, gazetteer_path: Path, out: Path) -> int:
    """Re-cut the fame asset from the cached ``humans`` fetch; no network."""
    from vicary_build import gazetteer

    humans = gazetteer.cached(cache_dir, "humans", lambda: gazetteer.fetch_humans(
        gazetteer.FULL_MIN_SITELINKS))
    _, gmeta, tiers = gazetteer.read_asset(gazetteer_path)
    bands = build_bands(humans, tiers["full"], gazetteer.normalize)
    meta = {
        "gazetteer_cut_date": gmeta.get("cut_date", ""),
        "full_min_sitelinks": gmeta.get("full_min_sitelinks"),
        "human_labels_read": len(humans),
        "source": gmeta.get("source", ""),
    }
    return write_asset(out, bands, meta)
