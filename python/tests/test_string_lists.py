"""Every list-of-strings option reads one way, and a bad option refuses in every mode."""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

from vicary._items import string_items
from vicary.redaction import Redactor
from vicary.sources import DEFAULT_ASSOCIATION_SETTINGS, DEFAULT_INTERACTION, SourceAllowlist

SPEC = json.loads(
    (Path(__file__).resolve().parents[2] / "conformance" / "primitives.json").read_text(
        encoding="utf-8"
    )
)["string_lists"]


def test_a_list_of_strings_option_reads_what_the_shared_list_says(
    caplog: pytest.LogCaptureFixture,
) -> None:
    for row in SPEC["values"]:
        caplog.clear()
        if row["accepted"]:
            with caplog.at_level("WARNING"):
                assert list(string_items("x", row["value"])) == row["items"], row
            assert bool(caplog.records) == row["warns"], row
        else:
            with pytest.raises((TypeError, ValueError)):
                string_items("x", row["value"])


def test_a_list_of_strings_option_also_takes_a_set_and_a_generator() -> None:
    assert string_items("x", {"a"}) == ("a",)
    assert string_items("x", (word for word in ("a", "b"))) == ("a", "b")
    with pytest.raises(TypeError):
        string_items("x", b"abc")


@pytest.mark.parametrize(
    "extra",
    [
        {"guardrail_id": "g", "version": "1", "client": object()},
        {"simulate": True},
        {"local": True},
    ],
)
def test_a_bad_option_refuses_in_every_mode_and_a_warning_never_prints_the_payload(
    extra: dict[str, bool], caplog: pytest.LogCaptureFixture
) -> None:
    for row in SPEC["redactor_options"]:
        caplog.clear()
        if row["accepted"]:
            with caplog.at_level("WARNING"):
                Redactor(**extra, **row["options"])
            assert bool(caplog.records) == row["warns"], row
        else:
            with pytest.raises((TypeError, ValueError)):
                Redactor(**extra, **row["options"])
    secret = "Zorblax-Quentin"
    caplog.clear()
    with caplog.at_level("WARNING", logger=logging.getLogger("vicary._items").name):
        string_items("sources", {"k": secret})
    assert caplog.records and secret not in caplog.text
    with pytest.raises(TypeError) as raised:
        string_items("sources", {"k": 1, "j": secret})
    assert secret not in str(raised.value)


def test_a_prebuilt_allowlist_refuses_any_option_beside_it_and_the_defaults_are_read_only() -> None:
    built = SourceAllowlist(["Thor and the hammer"])
    assert Redactor(local=True, sources=built).source_allowlist is built
    for extra in (
        {"source_rule": "every"}, {"source_associations": []}, {"source_association_settings": {}},
    ):
        with pytest.raises(ValueError, match="prebuilt"):
            Redactor(local=True, sources=built, **extra)
    with pytest.raises(TypeError):
        DEFAULT_ASSOCIATION_SETTINGS["social"] = {}  # type: ignore[index]
    with pytest.raises(TypeError):
        DEFAULT_INTERACTION["writer_actions"] = ()  # type: ignore[index]
