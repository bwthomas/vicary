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


def test_a_native_span_the_keep_list_drops_does_not_block_an_overlapping_contribution() -> None:
    # "Maria Lopez" is kept, so it no longer stands between "Lopez went" and the mask.
    keep = frozenset({"Maria Lopez"})
    assert _masked(TEXT, keep=keep) == []
    assert _masked(TEXT, candidate_source=_spans("Lopez went"), keep=keep) == ["Lopez went"]


def test_a_native_span_skip_kinds_drops_does_not_block_an_overlapping_contribution() -> None:
    masked = candidates_to_mask(TEXT, candidate_source=_spans("Lopez went", "LOCATION"),
                                skip_kinds=frozenset({"NAME"}))
    assert [(c.text, c.kind) for c in masked] == [("Lopez went", "LOCATION")]


def _maria_lopez(name: str) -> bool:
    return name == "Maria Lopez"


def test_a_native_span_notability_keeps_absorbs_a_contribution_inside_it() -> None:
    # A source that splits a kept name must not mask the fragment.
    assert _masked(TEXT, notable=_maria_lopez) == []
    assert _masked(TEXT, notable=_maria_lopez, candidate_source=_spans("Maria")) == []
    assert _masked(TEXT, notable=_maria_lopez, candidate_source=_spans("Maria Lopez")) == []


def test_a_native_span_the_keep_list_keeps_absorbs_a_contribution_inside_it() -> None:
    keep = frozenset({"Maria Lopez"})
    assert _masked(TEXT, keep=keep, candidate_source=_spans("Lopez")) == []


def test_a_native_span_the_document_sources_keep_absorbs_a_contribution_inside_it() -> None:
    sources = SourceAllowlist(["Maria Lopez wrote about the park in 1931."])
    assert _masked(TEXT, sources=sources, candidate_source=_spans("Maria")) == []


def test_a_contribution_reaching_past_a_kept_native_span_still_masks() -> None:
    assert _masked(TEXT, notable=_maria_lopez,
                   candidate_source=_spans("Lopez went")) == ["Lopez went"]


def test_a_native_span_skip_kinds_drops_absorbs_nothing() -> None:
    # With organisations off, a name inside one still masks.
    text = "My aunt runs Dana Okafor Industries in town."
    assert _masked(text) == ["Dana Okafor Industries"]
    assert _masked(text, candidate_source=_spans("Dana Okafor"),
                   skip_kinds=frozenset({"ORGANIZATION"})) == ["Dana Okafor"]


LANDMARK = "We hiked through Okafor Park last summer."
OCONNOR = "We read Flannery O'Connor in class. O'Connor wrote about faith."


def _flannery_oconnor(name: str) -> bool:
    return name == "Flannery O'Connor"


def test_a_native_span_the_landmark_table_keeps_absorbs_a_contribution_inside_it() -> None:
    assert _masked(LANDMARK) == []
    assert _masked(LANDMARK, candidate_source=_spans("Okafor")) == []


def test_a_contribution_reaching_past_a_kept_landmark_still_masks() -> None:
    assert _masked(LANDMARK, candidate_source=_spans("Okafor Park last")) == ["Okafor Park last"]


def test_a_native_span_surname_corroboration_keeps_absorbs_a_contribution_inside_it() -> None:
    # A tokenizer that splits "O'Connor" must not mask "Connor" where corroboration kept it.
    assert _masked(OCONNOR, notable=_flannery_oconnor, corroborate=False) == ["O'Connor"]
    assert _masked(OCONNOR, notable=_flannery_oconnor) == []
    assert _masked(OCONNOR, notable=_flannery_oconnor, candidate_source=_spans("Connor")) == []


def test_a_contribution_reaching_past_a_corroborated_surname_still_masks() -> None:
    assert _masked(OCONNOR, notable=_flannery_oconnor,
                   candidate_source=_spans("Connor wrote")) == ["Connor wrote"]


def test_a_contribution_equal_to_a_masked_native_span_loses_to_it() -> None:
    # Equal by value, different kind: native's NAME must survive, not the contribution.
    native = candidates_to_mask(TEXT)
    source = _spans("Maria Lopez", "ORGANIZATION")
    assert candidates_to_mask(TEXT, candidate_source=source) == native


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


def test_offsets_are_code_points_so_an_astral_character_before_a_name_is_fine() -> None:
    text = "🙂🙂 My friend kowalski went home."
    assert "kowalski" not in _mask(text, candidate_source=_spans("kowalski"))


def kowalski_source(text: str) -> list[Candidate]:
    return [Candidate("kowalski", 11, 19, "NAME")]  # one off: does not hold its text


def test_a_bad_span_names_its_source() -> None:
    with pytest.raises(ValueError, match="kowalski_source span"):
        _mask(TEXT, candidate_source=kowalski_source)


@pytest.mark.parametrize("returned, expected", [
    (None, "returned NoneType; expected an iterable of Candidate"),
    ([("kowalski", 10, 18, "NAME")], "yielded .*; expected a Candidate"),
])
def test_a_source_returning_the_wrong_shape_names_itself(returned, expected) -> None:
    def broken_source(_text: str):
        return returned

    with pytest.raises(TypeError, match=f"broken_source.* {expected}"):
        _mask(TEXT, candidate_source=broken_source)


def test_the_widest_contribution_wins_whatever_order_the_source_returns() -> None:
    narrow, wide = Candidate("b", 1, 2, "NAME"), Candidate("ab", 0, 2, "NAME")
    for contributed in ([narrow, wide], [wide, narrow]):
        assert [c.text for c in join_candidates("ab cd ef", [], contributed)] == ["ab"]


def test_nothing_added_returns_found_as_given() -> None:
    found = [Candidate("cd", 3, 5, "NAME"), Candidate("ab", 0, 2, "NAME")]
    assert join_candidates("ab cd ef", found, []) == found
    assert join_candidates("ab cd ef", found, [Candidate("c", 3, 4, "NAME")]) == found


def test_recall_refuses_a_source_on_an_arm_that_would_drop_it() -> None:
    from vicary.eval.recall import build_redactor

    with pytest.raises(ValueError, match="cannot take a candidate_source"):
        build_redactor("guard-native", None, candidate_source=lambda text: [])
    assert build_redactor("path-identity", None, candidate_source=lambda text: []) is not None


# Each slice below equals the span's text, so only the bounds check refuses it.
@pytest.mark.parametrize("bad", [Candidate("f", -1, 8), Candidate("ef", 6, 99)])
def test_the_bounds_check_refuses_a_span_whose_slice_still_matches(bad: Candidate) -> None:
    assert "ab cd ef"[bad.start:bad.end] == bad.text
    with pytest.raises(ValueError, match="does not match the text"):
        join_candidates("ab cd ef", [], [bad])


@pytest.mark.parametrize("mode", ["off", "stub", "guard-bedrock", "guard-native", "local"])
def test_every_mode_takes_or_refuses_a_source(mode: str) -> None:
    from vicary.redaction import MODE_GUARD_NATIVE, MODE_OFF, redaction_mode

    canonical = redaction_mode(mode)
    if canonical == MODE_OFF:
        assert build_redactor_if_enabled(mode, candidate_source=_spans("kowalski")) is None
    elif canonical == MODE_GUARD_NATIVE:
        redactor = build_redactor_if_enabled(mode, candidate_source=_spans("kowalski"))
        assert redactor is not None and "kowalski" not in redactor.redact_inbound(TEXT).text
    else:
        with pytest.raises(ValueError, match="guard-native"):
            build_redactor_if_enabled(mode, candidate_source=_spans("kowalski"))


@pytest.mark.parametrize("render", ["placeholder", "adlib"])
@pytest.mark.parametrize(("word", "kind", "text"), [
    ("kowalski", "NAME", "My friend kowalski came over."),
    ("sunnyvale robotics", "ORGANIZATION", "I volunteer at sunnyvale robotics weekly."),
    ("springfield", "LOCATION", "We drove to springfield on Sunday."),
])
def test_every_kind_reaches_the_guard_in_every_render(word: str, kind: str, text: str,
                                                      render: str) -> None:
    redactor = build_redactor_if_enabled("guard-native", render=render,
                                         candidate_source=_spans(word, kind))
    assert redactor is not None
    assert word not in redactor.redact_inbound(text).text
