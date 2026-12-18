"""The literary tier: figures, works and cities of literature and myth that
Wikidata does not type as a person, so the human-built tiers never kept them.

Every probe below is a word an essay on The Great Gatsby or the Odyssey had
redacted as a private name before this tier existed.
"""
from __future__ import annotations

import pytest
from vicary_build.gazetteer import build_literary_tier

from vicary import build_redactor_if_enabled, gazetteer

REPORTED = ["Gatsby", "Odysseus", "Circe", "Zeus", "Homer", "Persephone"]


@pytest.mark.parametrize("word", REPORTED)
def test_a_reported_figure_is_notable(word: str) -> None:
    assert gazetteer.load().is_notable(word)


@pytest.mark.parametrize("word", ["Daisy", "Hope", "Grace", "Sato", "Darcy", "Levinson"])
def test_a_first_name_or_real_surname_is_not_kept(word: str) -> None:
    """The births cap keeps Daisy and Hope masked; the Census gate on characters'
    surnames keeps Sato, Darcy and Levinson masked."""
    assert gazetteer.load().notability(word) == gazetteer.NOT_NOTABLE


def test_a_possessive_title_of_literary_tokens_is_kept() -> None:
    gaz = gazetteer.load()
    assert gaz.notability("Homer's Odyssey") == gazetteer.LITERARY
    assert gaz.notability("Homer's Deshawn") == gazetteer.NOT_NOTABLE
    assert gaz.notability("Gatsby Martinez") == gazetteer.NOT_NOTABLE


@pytest.mark.parametrize(
    "text",
    [
        "In the novel, Gatsby throws lavish parties.",
        "Odysseus spends ten years trying to get home.",
        "On her island, Circe turns the men into pigs.",
        "The hero longs to return to Ithaca after the war.",
        "In Homer's Odyssey, the journey is the point.",
        "Zeus punishes the sailors for eating the cattle.",
        "Homer wrote the epic thousands of years ago.",
        "Persephone must spend half the year underground.",
    ],
)
def test_the_reported_sentences_come_back_unredacted(text: str) -> None:
    """Inside an essay that says it is about a myth or a novel, which is the cue a
    bare literary name needs (0.3.3); the classmate probe below is why. The word is
    further off than the default window reaches, so this asks for the whole essay."""
    essay = f"Our class read an epic and a novel this year. {text}"
    redactor = build_redactor_if_enabled("guard-native", literary_cue_window=None)
    assert redactor.redact_inbound(essay).text == essay


#: Classmates whose first names are figures of myth or fiction; 0.3.2 kept all of these.
CLASSMATES = ["Krishna", "Lakshmi", "Rama", "Sita", "Arjuna", "Min", "Juno", "Hera",
              "Apollo", "Thor", "Loki", "Calliope", "Clio", "Ariadne", "Persephone",
              "Achilles", "Nike", "Gatsby", "Electra", "Medea"]


@pytest.mark.parametrize("name", CLASSMATES)
def test_a_classmate_named_for_a_figure_is_masked_without_a_cue(name: str) -> None:
    out = build_redactor_if_enabled("guard-native").redact_inbound(
        f"Yesterday {name} and I walked home from school together."
    ).text
    assert name not in out


@pytest.mark.parametrize("church", ["We prayed to God before dinner.", "It was a good story."])
def test_a_narrative_word_is_no_literary_cue(church: str) -> None:
    """Capitalised "God" and "story" are left out of the cue list on purpose."""
    out = build_redactor_if_enabled("guard-native").redact_inbound(
        f"Yesterday Krishna and I walked home. {church}"
    ).text
    assert "Krishna" not in out


def test_the_caller_sets_how_near_a_genre_word_must_be() -> None:
    far = "We read a novel in class last week and then Thor walked home with us."
    near = "The god Thor carried a hammer."
    # "Thor and I" is the writer's own first-person tie, which outweighs the
    # literary keep whatever the window is.
    tied = "We read a novel in class last week and then Thor and I walked home."

    def redact(text: str, **options: int | None) -> str:
        return build_redactor_if_enabled("guard-native", **options).redact_inbound(text).text

    assert "Thor" not in redact(far)
    assert "Thor" in redact(far, literary_cue_window=None)
    assert "Thor" in redact(near)
    assert "Thor" not in redact(near, literary_cue_window=0)
    assert "Thor" not in redact(tied, literary_cue_window=None)


@pytest.mark.parametrize("bad", [-1, True, "4"])
def test_a_window_that_is_not_a_count_of_words_is_refused(bad: object) -> None:
    with pytest.raises(ValueError):
        build_redactor_if_enabled("guard-native", literary_cue_window=bad)


def test_a_title_the_document_names_vouches_for_its_character() -> None:
    text = "Gatsby waits at the dock in The Great Gatsby, staring at a green light."
    assert build_redactor_if_enabled("guard-native").redact_inbound(text).text == text


def test_a_relation_still_redacts_a_literary_name() -> None:
    """A classmate can be called Persephone; "my sister" says this one is."""
    out = build_redactor_if_enabled("guard-native").redact_inbound(
        "My sister Persephone helped me study for the test."
    ).text
    assert "Persephone" not in out


def test_the_fold_gates_character_surnames_on_the_census() -> None:
    sources = {
        "Q178885": [("Zeus", 145)],
        "Q95074": [("Hope", 60), ("dragon", 90)],
        "mononyms": [("Homer", 274)],
        "characters": [("Jay Gatsby", 84), ("Nick Carraway", 84)],
    }
    sources["characters"].append(("Panic Room", 60))
    tier = build_literary_tier(
        sources, ssa_births={"hope": 97_793, "homer": 61_279}, census={"carraway": 4_103},
        given={"jay", "nick", "hope"},
    )
    assert tier == {"zeus", "homer", "gatsby"}


def test_a_first_name_needs_myth_or_mononym_evidence() -> None:
    """The first cut kept Deshawn, Fiona and Rory bare: each is a character's
    name and a classmate's. Only a myth root under the births cap (Zeus) or a
    250-sitelink mononym (Homer) may vouch for a token in the given tiers."""
    given = {"zeus", "athena", "homer", "fiona", "deshawn", "rory", "plato"}
    sources = {
        "Q178885": [("Zeus", 145), ("Athena", 160)],
        "Q95074": [("Fiona", 70)],
        "mononyms": [("Homer", 274), ("Plato", 200)],
        "characters": [("Marcus Deshawn", 90), ("Rory", 80)],
    }
    births = {"zeus": 2_696, "athena": 53_118, "homer": 61_279, "fiona": 40_000,
              "deshawn": 17_257, "plato": 500}
    tier = build_literary_tier(sources, births, census={}, given=given)
    assert tier == {"zeus", "homer"}


@pytest.mark.parametrize("word", ["Deshawn", "Fiona", "Rory", "Phoebe", "Mindy"])
def test_the_shipped_tier_keeps_no_classmate_first_name(word: str) -> None:
    assert gazetteer.load().notability(word) == gazetteer.NOT_NOTABLE
