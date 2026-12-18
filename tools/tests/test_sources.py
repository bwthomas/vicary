"""An assignment's sources keep their names, through the public redactor."""

from __future__ import annotations

import pytest

from vicary.redaction import build_redactor_if_enabled
from vicary.sources import (
    ASSOCIATION_TYPES,
    DEFAULT_SOURCE_ASSOCIATIONS,
    DocumentSources,
    SourceAllowlist,
)

SOURCES = ["The Story of Thor tells how Thor lost his hammer."]
ESSAY = "Thor carried a hammer. Yesterday Thor and I walked home."


def redact(text: str, **options: object) -> str:
    return build_redactor_if_enabled("guard-native", **options).redact_inbound(text).text


def test_a_name_the_sources_use_keeps_without_a_genre_word() -> None:
    assert "Thor" not in redact("Thor carried a hammer.")
    assert "Thor" in redact("Thor carried a hammer.", sources=SOURCES)


def test_strict_masks_a_source_name_the_essay_ties_to_the_writer() -> None:
    assert "Thor" not in redact(ESSAY, sources=SOURCES)
    assert "Thor" in redact(ESSAY, sources=SOURCES, source_rule="every")


def test_the_explicit_list_is_the_sources_vocabulary() -> None:
    redactor = build_redactor_if_enabled("guard-native", sources=SOURCES)
    # "The" opens a sentence and "of" is lower case, so neither is part of a name.
    assert redactor.source_allowlist.terms == {"story", "thor"}


def test_a_source_name_reaches_the_outbound_pass() -> None:
    redactor = build_redactor_if_enabled("guard-native", sources=SOURCES)
    assert "Thor" in redactor.redact_outbound("Thor is the essay's focus.").text


@pytest.mark.parametrize("bad", ["loose", "", None])
def test_an_unknown_rule_is_refused(bad: object) -> None:
    with pytest.raises(ValueError):
        build_redactor_if_enabled("guard-native", sources=SOURCES, source_rule=bad)


def test_one_string_is_refused_as_sources() -> None:
    with pytest.raises(TypeError):
        SourceAllowlist("The Story of Thor")


def test_strict_answers_once_per_essay() -> None:
    document = DocumentSources(SourceAllowlist(SOURCES), ESSAY)
    assert document.keeps("Thor") is False
    assert document.keeps("Thor's") is False


LENT = "I lent my calculator to Thor before the test."


def test_the_associations_are_off_by_default() -> None:
    assert "Thor" in redact(LENT, sources=SOURCES)
    assert "Thor" not in redact(LENT, sources=SOURCES, source_associations=["social"])


def test_setting_masks_a_name_beside_a_setting_word_the_sources_lack() -> None:
    assert "Thor" not in redact(LENT, sources=SOURCES, source_associations=["setting"])
    kept = redact("Thor lost his hammer again.", sources=SOURCES, source_associations=["setting"])
    assert "Thor" in kept


def test_every_type_is_named_and_off() -> None:
    assert ASSOCIATION_TYPES == (
        "familial", "social", "academic", "professional", "organizational", "setting"
    )
    assert DEFAULT_SOURCE_ASSOCIATIONS == frozenset()


@pytest.mark.parametrize(
    ("types", "rule", "error"),
    [
        (["loose"], "strict", ValueError),
        (["relationship"], "strict", ValueError),
        (["school_life"], "strict", ValueError),
        ("social", "strict", TypeError),
        (["social"], "every", ValueError),
    ],
)
def test_a_bad_type_is_refused(types: object, rule: str, error: type[Exception]) -> None:
    with pytest.raises(error):
        build_redactor_if_enabled(
            "guard-native", sources=SOURCES, source_rule=rule, source_associations=types
        )


def test_a_type_s_terms_can_be_replaced() -> None:
    sidekick = {"social": {"terms": ["sidekick"]}}
    text = "My sidekick Thor came."
    assert "Thor" in redact(text, sources=SOURCES, source_associations=["social"])
    masked = redact(
        text, sources=SOURCES, source_associations=["social"],
        source_association_settings=sidekick,
    )
    assert "Thor" not in masked


def test_proximity_counts_words_either_side() -> None:
    text = "Thor fought the giants far from the lunch."
    near = {"setting": {"proximity": 2}}
    far = {"setting": {"proximity": 7}}
    kwargs = {"sources": SOURCES, "source_associations": ["setting"]}
    assert "Thor" in redact(text, **kwargs, source_association_settings=near)
    assert "Thor" not in redact(text, **kwargs, source_association_settings=far)


@pytest.mark.parametrize(
    ("settings", "error"),
    [
        (["social"], TypeError),
        ({"relationship": {"terms": ["pal"]}}, ValueError),
        ({"social": ["pal"]}, TypeError),
        ({"social": {"words": ["pal"]}}, ValueError),
        ({"social": {"terms": "pal"}}, TypeError),
        ({"social": {"terms": ["Pal"]}}, ValueError),
        ({"social": {"terms": []}}, ValueError),
        ({"social": {"terms": ["aa … bb"]}}, ValueError),
        ({"social": {"cue": "nearby"}}, ValueError),
        ({"setting": {"proximity": 0}}, ValueError),
        ({"setting": {"proximity": 51}}, ValueError),
        ({"setting": {"proximity": True}}, ValueError),
        ({"setting": {"proximity": "paragraph"}}, ValueError),
        ({"setting": {"ignore": ["Lunch"]}}, ValueError),
        ({"interaction": {"actions_on_writer": ["aa … bb"]}}, ValueError),
        ({"interaction": {"relation_words": ["pal"]}}, ValueError),
    ],
)
def test_bad_settings_are_refused(settings: object, error: type[Exception]) -> None:
    with pytest.raises(error):
        build_redactor_if_enabled(
            "guard-native", sources=SOURCES, source_association_settings=settings
        )
