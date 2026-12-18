"""The White_Space class is the same in every port (conformance/whitespace.json)."""

import json
import re
from pathlib import Path

import pytest

from vicary import _re, build_redactor_if_enabled
from vicary import _whitespace as ws

DATA = json.loads((Path(__file__).parents[2] / "conformance" / "whitespace.json").read_text())
MEMBERS = [chr(int(u[2:], 16)) for u in DATA["white_space"]]
OTHERS = [chr(int(u[2:], 16)) for u in DATA["not_white_space"]]


@pytest.mark.parametrize("ch", MEMBERS)
def test_every_white_space_character_is_whitespace(ch):
    assert _re.search(r"\s", ch) and not _re.search(r"\S", ch)
    assert ws.strip(f"{ch}a{ch}") == "a" and ws.split(f"a{ch}b") == ["a", "b"]
    assert ws.blank(ch) and ws.isspace(ch)


@pytest.mark.parametrize("ch", OTHERS)
def test_other_characters_are_not(ch):
    assert not _re.search(r"\s", ch) and _re.search(r"\S", ch)
    assert ws.strip(f"{ch}a") == f"{ch}a" and ws.split(f"a{ch}b") == [f"a{ch}b"]
    assert not ws.blank(ch)


def test_class_is_exactly_the_listed_set():
    assert [c for c in map(chr, range(0x110000)) if re.fullmatch(ws.CLASS, c)] == MEMBERS


def test_pin_reads_escapes_in_and_out_of_a_class():
    assert _re.fullmatch(r"[\s,]+", "\xa0,\x85") and not _re.search(r"[\s]", "\x1c")
    assert _re.fullmatch(r"[^\s]+", "ab") and _re.fullmatch(r"\\s", "\\s")


@pytest.mark.parametrize("frame", DATA["nbsp_frames"])
def test_nbsp_frames(frame):
    redactor = build_redactor_if_enabled(
        "guard-native", names="gazetteer-lowercase", render="placeholder"
    )
    assert redactor.redact_inbound(frame["input"]).text == frame["expect"]
