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
