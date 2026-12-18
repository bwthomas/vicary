"""Pins on the source checks: relation word, sentence heads, list refusals, linearity."""

from __future__ import annotations

import time

import pytest

from vicary.sources import DocumentSources, SourceAllowlist


def _keeps(sources: list[str], text: str, terms: list[str]) -> bool:
    settings = {"setting": {"terms": terms, "cue": "context"}}
    allowlist = SourceAllowlist(sources, "strict", ("setting",), settings)
    return DocumentSources(allowlist, text).keeps("Thor")


def test_a_multi_word_term_is_judged_by_its_last_word() -> None:
    # "truck" is the sources' word, so "fire truck" is no tie; "bus" is not, so it ties.
    assert _keeps(["Thor rode the truck."], "Thor rode our fire truck.", ["fire truck"])
    assert not _keeps(["Thor rode the bus."], "Thor rode our fire truck.", ["fire truck"])


@pytest.mark.parametrize("mark", [".", "!", "?", "\n"])
def test_a_sentence_mark_ends_the_sentence_before_the_name(mark: str) -> None:
    assert _keeps(["Thor won."], f"We ate pizza{mark} Thor won.", ["pizza"])


def test_a_comma_does_not_end_the_sentence() -> None:
    assert not _keeps(["Thor won."], "We ate pizza, Thor won.", ["pizza"])


@pytest.mark.parametrize(
    "action", ["went  with", " went", "… went", "went …", "went … … with", 5],
)
def test_a_writer_action_that_is_malformed_is_refused(action: object) -> None:
    with pytest.raises((ValueError, TypeError)):
        _with_actions([action])


def test_a_gap_between_two_words_is_accepted() -> None:
    _with_actions(["went … with"])


def _with_actions(actions: list[object]) -> SourceAllowlist:
    settings = {"interaction": {"writer_actions": actions}}
    return SourceAllowlist(["Thor won."], "strict", ("setting",), settings)


def _seconds(sentences: int) -> float:
    allowlist = SourceAllowlist(["Thor won."], "strict", ("setting",))
    text = " ".join(["Thor won it."] * sentences)
    best = float("inf")
    for _ in range(2):
        start = time.perf_counter()
        DocumentSources(allowlist, text).keeps("Thor")
        best = min(best, time.perf_counter() - start)
    return best


def test_finding_each_sentence_stays_linear_in_the_essay() -> None:
    # Four times the essay costs about four times as long; a scan from each mention, sixteen.
    assert _seconds(32_000) < 10 * _seconds(8_000) + 0.05
