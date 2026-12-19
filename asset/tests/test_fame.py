"""``vicary_build.fame``: the full tier banded by sitelinks, for the fame dial."""

from __future__ import annotations

from pathlib import Path

from vicary_build import fame


def _norm(label: str) -> str:
    return label.lower()


def test_each_name_lands_in_the_highest_band_it_reaches(tmp_path: Path) -> None:
    humans = [("Ann Low", 12), ("Bo Mid", 49), ("Bo Mid", 51), ("Cy Top", 400),
              ("Not Tiered", 999)]
    bands = fame.build_bands(humans, {"ann low", "bo mid", "cy top"}, _norm)
    assert bands == {20: set(), 50: {"bo mid"}, 100: set(), 200: {"cy top"}}
    out = tmp_path / fame.FAME_ASSET
    fame.write_asset(out, bands, {"k": 1})
    assert fame.describe(out) == {
        "format": 1, "bands": {"20": 0, "50": 1, "100": 0, "200": 1}}
    first = out.read_bytes()
    fame.write_asset(out, bands, {"k": 1})
    assert out.read_bytes() == first
