"""A caller's candidate source joins native's candidates and faces every native filter."""

from __future__ import annotations

import pytest

from vicary import build_redactor_if_enabled
from vicary.local_classifier import LocalNameClassifier, StudentIdentity
from vicary.name_candidates import Candidate, candidates_to_mask, join_candidates
from vicary.sources import SourceAllowlist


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


def _masked(text: str, **kw) -> list[str]:
    return [c.text for c in candidates_to_mask(text, **kw)]


def test_a_contribution_faces_the_keep_list() -> None:
    src = _spans("kowalski")
    assert "kowalski" in _masked(TEXT, candidate_source=src)
    assert "kowalski" not in _masked(TEXT, candidate_source=src, keep=frozenset({"Kowalski"}))


def test_a_contribution_faces_the_assignment_sources() -> None:
    text, src = "We read what kowalski wrote about the farm.", _spans("kowalski")
    sources = SourceAllowlist(["Kowalski wrote about the farm in 1931."])
    assert _masked(text, candidate_source=src) == ["kowalski"]
    assert _masked(text, candidate_source=src, sources=sources) == []


def test_a_contribution_faces_skip_kinds() -> None:
    assert _masked(TEXT, candidate_source=_spans("kowalski"), skip_kinds=frozenset({"NAME"})) == []


def _robinsons(text: str) -> list[Candidate]:
    """A contributed notable full name, then each later bare surname."""
    full = text.index("jackie robinson")
    spans = [Candidate("jackie robinson", full, full + 15)]
    at = text.find("robinson", full + 15)
    while at >= 0:
        spans.append(Candidate("robinson", at, at + 8))
        at = text.find("robinson", at + 1)
    return spans


def _notable(name: str) -> bool:
    return name.lower() == "jackie robinson"


def test_a_contributed_notable_name_corroborates_its_bare_surname() -> None:
    # Joined before corroboration runs, so a contribution can establish a surname.
    text = "We studied jackie robinson. Later robinson retired from baseball."
    assert "robinson" not in _masked(text, candidate_source=_robinsons, notable=_notable)


def test_a_corroborated_contribution_still_faces_the_relation_refusal() -> None:
    text = "We studied jackie robinson. My neighbour robinson came over."
    assert _masked(text, candidate_source=_robinsons, notable=_notable) == ["robinson"]
    assert _masked(text, candidate_source=_robinsons, notable=_notable,
                   relation_refusal=False) == []


@pytest.mark.parametrize("kind", ["PERSON", "ID", "name"])
def test_a_kind_no_category_governs_raises(kind: str) -> None:
    with pytest.raises(ValueError, match="kind"):
        join_candidates(TEXT, [], [Candidate("kowalski", 10, 18, kind)])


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


def test_the_source_reaches_a_separate_outbound_pass(monkeypatch: pytest.MonkeyPatch) -> None:
    # A different outbound level builds a second classifier; it must get the source too.
    monkeypatch.setenv("VICARY_NAME_DETECTION_OUTBOUND", "gazetteer")
    redactor = build_redactor_if_enabled(True, candidate_source=_spans("kowalski"))
    assert redactor is not None
    assert "kowalski" not in redactor.redact_outbound(TEXT).text


def test_a_source_with_redaction_off_builds_nothing() -> None:
    assert build_redactor_if_enabled("off", candidate_source=_spans("kowalski")) is None


def test_a_source_outside_guard_native_raises() -> None:
    with pytest.raises(ValueError, match="guard-native"):
        build_redactor_if_enabled("guard-bedrock", candidate_source=_spans("kowalski"))


def test_a_redactor_off_the_local_classifier_refuses_a_source() -> None:
    from vicary.redaction import Redactor
    with pytest.raises(ValueError, match="guard-native"):
        Redactor(candidate_source=_spans("kowalski"), simulate=True)
