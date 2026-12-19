"""The fame dial, ``full_name_min_sitelinks`` (SCRIBLE-678)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from vicary import assets, fame

PRIMITIVES = Path(__file__).resolve().parents[2] / "conformance" / "primitives.json"


def test_the_dial_matches_the_shared_conformance_cases() -> None:
    from vicary import build_redactor_if_enabled

    spec = json.loads(PRIMITIVES.read_text(encoding="utf-8"))["full_name_fame_dial"]
    assert spec["levels"] == list(fame.FAME_LEVELS)
    assert spec["default"] == fame.DEFAULT_FULL_NAME_MIN_SITELINKS
    redactors = {level: build_redactor_if_enabled("guard-native", full_name_min_sitelinks=level)
                 for level in spec["levels"]}
    for row in spec["cases"]:
        assert redactors[row["level"]].redact_inbound(row["text"]).text == row["output"], row
    for bad in spec["refusals"]:
        with pytest.raises(ValueError):
            fame.check_full_name_min_sitelinks(bad)


def test_the_default_is_the_tier_as_shipped_and_never_opens_the_asset() -> None:
    from vicary import build_redactor_if_enabled

    fame.reset_cache()
    out = build_redactor_if_enabled("guard-native").redact_inbound(
        "Malcolm Gladwell writes about outliers.").text
    assert out == "Malcolm Gladwell writes about outliers."
    assert fame._bands is None


def test_a_raised_dial_needs_guard_native() -> None:
    from vicary import build_redactor_if_enabled

    for mode in ("stub", "guard-bedrock"):
        with pytest.raises(ValueError):
            build_redactor_if_enabled(mode, full_name_min_sitelinks=50)
    assert build_redactor_if_enabled("off", full_name_min_sitelinks=50) is None
    with pytest.raises(ValueError):
        build_redactor_if_enabled("guard-native", full_name_min_sitelinks=15)


def test_a_dialled_out_full_name_does_not_corroborate_its_surname() -> None:
    from vicary import build_redactor_if_enabled

    text = "Jackie Robinson played well. Robinson stole home that year."
    assert build_redactor_if_enabled("guard-native").redact_inbound(text).text == text
    out = build_redactor_if_enabled(
        "guard-native", full_name_min_sitelinks=100).redact_inbound(text).text
    assert "Robinson" not in out, out


def test_a_truncated_or_unversioned_asset_raises() -> None:
    with pytest.raises(assets.AssetError):
        fame._parse("#!fame 1\n#!band 20 2\nmalcolm gladwell\n")
    with pytest.raises(assets.AssetError):
        fame._parse("#!band 20 1\nmalcolm gladwell\n")
    with pytest.raises(assets.AssetError):
        fame._parse("#!fame 2\n")
    assert fame._parse("#!fame 1\n#!meta {}\n#!band 20 1\nmalcolm gladwell\n#!band 50 0\n") == {
        "malcolm gladwell": 20}
