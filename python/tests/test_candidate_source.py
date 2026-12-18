"""A caller's candidate source joins native's candidates and faces every native filter."""

from __future__ import annotations

import pytest

from vicary import build_redactor_if_enabled
from vicary.local_classifier import LocalNameClassifier, StudentIdentity
from vicary.name_candidates import Candidate, candidates_to_mask, join_candidates


def _spans(word: str, kind: str = "NAME"):
    """A fixture source: every occurrence of ``word``, as ``kind``."""
    def source(text: str) -> list[Candidate]:
        out, at = [], text.find(word)
        while at >= 0:
            out.append(Candidate(word, at, at + len(word), kind))
            at = text.find(word, at + 1)
        return out
    return source


TEXT = "My friend kowalski and Maria Lopez went to the park."


def _mask(text: str, **kw) -> str:
    return LocalNameClassifier(StudentIdentity(), candidates=True, **kw).mask(text).text


def test_no_source_and_an_empty_source_mask_alike() -> None:
    assert _mask(TEXT) == _mask(TEXT, candidate_source=lambda _t: [])


def test_a_contributed_span_native_missed_is_masked() -> None:
    assert "kowalski" in _mask(TEXT)
    assert "kowalski" not in _mask(TEXT, candidate_source=_spans("kowalski"))


def test_native_wins_an_overlap() -> None:
    native = candidates_to_mask(TEXT)
    joined = candidates_to_mask(TEXT, candidate_source=_spans("Lopez went"))
    assert joined == native


def test_a_contribution_still_faces_the_notability_filter() -> None:
    text = "We read about lincoln in class."
    source = _spans("lincoln")
    assert "lincoln" not in _mask(text, candidate_source=source)
    assert "lincoln" in _mask(text, candidate_source=source,
                              notable=lambda n: n.lower() == "lincoln")


def test_a_contribution_carries_its_kind() -> None:
    masked = _mask("We drove to springfield on Sunday.",
                   candidate_source=_spans("springfield", "LOCATION"))
    assert "{LOCATION" in masked and "springfield" not in masked


def test_joined_candidates_are_ordered_by_start_and_drop_overlapping_contributions() -> None:
    text = "ab cd ef"
    found = [Candidate("cd", 3, 5)]
    joined = join_candidates(text, found, [Candidate("ef", 6, 8), Candidate("d e", 4, 7),
                                           Candidate("ab", 0, 2), Candidate("b", 1, 2)])
    assert [c.text for c in joined] == ["ab", "cd", "ef"]


@pytest.mark.parametrize("bad", [Candidate("zz", 0, 2), Candidate("ab", -1, 1),
                                 Candidate("", 2, 2), Candidate("ab", 7, 99)])
def test_a_span_that_does_not_hold_its_text_raises(bad: Candidate) -> None:
    with pytest.raises(ValueError):
        join_candidates("ab cd ef", [], [bad])


def test_the_host_entry_point_threads_the_source() -> None:
    redactor = build_redactor_if_enabled(True, candidate_source=_spans("kowalski"))
    assert redactor is not None
    assert "kowalski" not in redactor.redact_inbound(TEXT).text


def test_a_source_outside_guard_native_raises() -> None:
    with pytest.raises(ValueError, match="guard-native"):
        build_redactor_if_enabled("off", candidate_source=_spans("kowalski"))
