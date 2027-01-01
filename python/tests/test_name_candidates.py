"""Tests for third-party name candidate generation.

This is the leg that took held-out recall on the fixture from **0.0% to 90.5%**
and precision on KEEP spans from 100% to 9.1%. Both halves of that trade are
pinned here: the frames it now catches, and the public figures it destroys
without a notability oracle — because the second number is what the gazetteer
has to fix, and a test suite that only covers the win would let it ship without.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from vicary import build_redactor_if_enabled
from vicary import name_candidates as nc
from vicary.eval.fixture import (
    RECALL_FRAMES,
    Frame,
    fixture_identity,
    is_own_identity,
)
from vicary.local_classifier import LocalNameClassifier
from vicary.name_candidates import (
    _PRECEDENCE,
    _STOP_WORDS,
    CapitalisationHabit,
    _capital_is_the_only_evidence,
    _emphasis_spans,
    _heading_spans,
    _is_never_capitalised,
    _mid_sentence_capitals,
    _sentence_starts,
    capitalisation_habit,
    capitalises_ordinary_words,
    classify_tags,
    corroborated,
    find_candidates,
    is_public_landmark,
    mask_candidates,
    relation_led_title_is_internally_mixed,
    suppressed_as_an_unevidenced_capital,
)

#: The frames the capitalisation route cannot reach on its own. Still named
#: rather than deleted: closing them needed a given-name list, and the list is
#: supplied per-call, so the default path continues to miss them by construction.
KNOWN_MISSES: frozenset[str] = frozenset({"lowercase-writing"})

#: A given-name oracle standing in for the gazetteer's tier. Local so these tests
#: stay unit tests — the real tier is exercised in ``test_gazetteer.py``, and a
#: test that needs the 1.8 MB asset to prove a scan rule is testing the asset.
GIVEN_NAMES: frozenset[str] = frozenset({"terrence", "marisol", "maria", "vincent"})


def unnumber(text: str) -> str:
    """Strip placeholder indices, so a test asserts the KIND it actually means.

    ``{NAME_1}`` -> ``{NAME}``. Numbering identifies *which* entity; almost every
    test here is about *what* the entity was typed as, and hardcoding an index
    would make each one break whenever an unrelated span is added earlier in the
    document. The tests that are genuinely about numbering assert on the raw
    output instead.
    """
    from vicary.eval.fixture import placeholder_kind

    return re.sub(r"\{[A-Za-z_0-9]*\}", lambda m: placeholder_kind(m.group(0)), text)


def is_given(token: str) -> bool:
    """Stand-in for ``gazetteer.is_common_given_name``, folding as it does.

    The fold is not incidental. The capitalised route consults this oracle with
    the token *as written* ("Terrence"), the lowercase route with an
    already-lower-cased one, and the real oracle normalises. A stand-in that only
    matched the lowercase call would pass while the shipped path failed.
    """
    return token.lower().strip(".,'’") in GIVEN_NAMES


def _mask(text: str, **kw) -> str:
    """Masked text with placeholder indices stripped — see :func:`unnumber`."""
    return unnumber(_mask_numbered(text, **kw))


def _mask_numbered(text: str, **kw) -> str:
    return LocalNameClassifier(fixture_identity(), candidates=True, **kw).mask(text).text


def _mask_lowercase(text: str, **kw) -> str:
    """Mask with the lowercase route on, defaulting to the stand-in tier."""
    kw.setdefault("given_name", is_given)
    return _mask(text, **kw)


def _names(text: str) -> list[str]:
    return [c.text for c in find_candidates(text)]


# ---------------------------------------------------------------------------
# The frames it now catches
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "frame",
    [f for f in RECALL_FRAMES if f.frame_id not in KNOWN_MISSES],
    ids=lambda f: f.frame_id,
)
def test_third_party_names_are_masked_in_every_supported_frame(frame: Frame) -> None:
    masked = _mask(frame.sentence)
    for span in frame.redact_spans:
        if is_own_identity(span):
            continue
        assert span.literal not in masked, f"{frame.frame_id}: {masked}"


@pytest.mark.parametrize("frame_id", sorted(KNOWN_MISSES))
def test_the_known_misses_need_the_given_name_oracle(frame_id: str) -> None:
    """Without a given-name list, lowercase prose is missed by construction.

    Pinned in both directions so the docs and the code cannot drift apart: this
    half asserts the default path still misses, and
    :func:`test_the_lowercase_route_closes_the_last_recall_frame` asserts the
    oracle closes it. Held-out recall is 90.5% without and 100% with.
    """
    frame = next(f for f in RECALL_FRAMES if f.frame_id == frame_id)
    masked = _mask(frame.sentence)
    assert any(s.literal in masked for s in frame.redact_spans)


# ---------------------------------------------------------------------------
# The lowercase route
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("frame_id", sorted(KNOWN_MISSES))
def test_the_lowercase_route_closes_the_last_recall_frame(frame_id: str) -> None:
    """The frame that took held-out recall from 90.5% to 100%."""
    frame = next(f for f in RECALL_FRAMES if f.frame_id == frame_id)
    masked = _mask_lowercase(frame.sentence)
    for span in frame.redact_spans:
        assert span.literal not in masked, masked


def test_the_lowercase_route_stops_at_the_surname() -> None:
    """It masks the name and not the verb after it.

    Reaching two ordinary tokens instead of one produced "terrence okonkwo
    showed" here, because "showed" is not on a stoplist of a few hundred words.
    A third token is allowed only across a name particle.
    """
    masked = _mask_lowercase("then terrence okonkwo showed up and everything changed.")
    assert masked == "then {NAME} showed up and everything changed."


def test_a_particle_carries_the_span_to_a_third_token() -> None:
    assert _mask_lowercase("maria de cruz lent me her notes.") == (
        "{NAME} lent me her notes."
    )


def test_a_lowercase_span_does_not_end_on_a_particle() -> None:
    """"maria de," is the name plus a fragment of the next clause."""
    assert _mask_lowercase("my teacher maria de, well, she helped.") == (
        "my teacher {NAME} de, well, she helped."
    )


def test_a_bare_lowercase_given_name_masks_only_off_the_english_word_lists() -> None:
    """A lone lowercase given name masks in a document with no capitalisation
    signal, unless English writes the word lower case: hope, grace, mark and rose
    are ordinary words, and firing on them put the whole given-name tier into the
    over-firing number (3.72 spans/essay for two tokens, 5.16 for one, on 25 ASAP
    essays, before the measured veto lists existed)."""
    assert _mask_lowercase("terrence and i stayed up late.") == "{NAME} and i stayed up late."
    assert _mask_lowercase("help from marisol.") == "help from {NAME}."
    assert _mask_lowercase("marisol's little brother.") == "{NAME}'s little brother."
    for prose in ("i had hope that day.", "we said grace and ate.", "i will mark it.",
                  "a rose grew there.", "school ends in june."):
        assert _mask_lowercase(prose) == prose


def test_a_lone_lowercase_name_needs_an_uncapitalised_document() -> None:
    """Where the writer capitalises names, a lone lowercase word is not one."""
    masked = _mask_lowercase("We met Kalita and Dawit at noon. I got help from marisol.")
    assert masked.endswith("help from marisol.")


@pytest.mark.parametrize(
    ("text", "masked"),
    [
        ("me and libni went home.", "me and {NAME} went home."),
        ("eta venkatesh lives two doors down from me.", "{NAME} lives two doors down from me."),
        ("my cousin goes to my school.", "my cousin goes to my school."),
        ("i use facebook and i love it.", "i use facebook and i love it."),
        ("this memoir gave me the feeling.", "this memoir gave me the feeling."),
        ("my mom avidly reads.", "my mom avidly reads."),
        ("said my mother, libni.", "said my mother, {NAME}."),
        ("my buddy libni came over.", "my buddy {NAME} came over."),
        ("grandma yochana kalita turned ninety.", "grandma {NAME} turned ninety."),
        ("my best friend is really nice.", "my best friend is really nice."),
    ],
)
def test_a_contact_frame_vouches_for_a_lowercase_name(text: str, masked: str) -> None:
    """A first-person contact or kin frame is the evidence the given-name
    seed stands in for, so it masks one lowercase word, or two, in its place."""
    assert _mask_lowercase(text) == masked


def test_a_framed_name_ends_at_the_sentence() -> None:
    """The word after a relation's name is read from the name's own sentence."""
    assert _mask_lowercase("said my mother, libni. the dog barked.") == (
        "said my mother, {NAME}. the dog barked."
    )


def test_a_cp1252_apostrophe_is_an_apostrophe() -> None:
    """U+0092 is a cp1252 apostrophe decoded as Latin-1, so "wasn\x92t" is one word."""
    assert _mask_lowercase("me and libni wasn\x92t home.") == "me and {NAME} wasn\x92t home."


def test_a_capitalising_document_needs_the_framed_name_capitalised() -> None:
    """Where the writer capitalises names, a framed lowercase word must be capitalised elsewhere."""
    assert _mask_lowercase(
        "Yesterday my friend Libni Kalita came. me and libni went home."
    ) == "Yesterday my friend {NAME} came. me and {NAME} went home."
    assert _mask_lowercase("Yesterday Rosa Parks spoke. me and libni went home.") == (
        "Yesterday {NAME} spoke. me and libni went home."
    )


def test_an_ly_word_is_framed_only_as_a_known_given_name() -> None:
    """An -ly word after a frame is an adverb unless the given-name oracle knows it."""
    knows_kelly = lambda t: is_given(t) or t.lower() == "kelly"  # noqa: E731
    assert _mask_lowercase("me and sheepishly went home.") == "me and sheepishly went home."
    assert _mask_lowercase("me and kelly went home.", given_name=knows_kelly) == (
        "me and {NAME} went home."
    )


def test_a_framed_two_word_span_needs_a_name_shaped_second_word() -> None:
    """A verb-shaped second word or a possessive first word ends the span at one word,
    and a game or app a frame points at is not a person."""
    assert _mask_lowercase("me and libni skedaddled home.") == "me and {NAME} skedaddled home."
    assert _mask_lowercase("me and libni kalita went home.") == "me and {NAME} went home."
    assert _mask_lowercase("my friend, libni's dog.") == "my friend, {NAME} dog."
    assert _mask_lowercase("me and fortnite went home.") == "me and fortnite went home."


def test_a_possessive_framed_name_is_not_read_as_a_verb() -> None:
    """The 's is the name's own ("libni's the best"), so "the" is no verb's object."""
    assert _mask_lowercase("my aunt libni's the best cook.") == "my aunt {NAME} the best cook."
    assert _mask_lowercase("my cousin goes to the store.") == "my cousin goes to the store."


def test_a_framed_name_after_a_claimed_name_is_still_framed() -> None:
    """A span another route claimed is stepped past, not overlapped and then dropped."""
    assert _mask_lowercase("maria jose aguayo lives two doors down from me.") == (
        "{NAME} {NAME} lives two doors down from me."
    )


@pytest.mark.parametrize(
    "text",
    [
        "we got a little snack after the play ground.",
        "the guy just walked away.",
        "she is our joy every single day.",
        "i saw no marisol anywhere that day.",
    ],
)
def test_a_determiner_before_the_seed_suppresses_it(text: str) -> None:
    """English does not put a bare determiner in front of a given name.

    This is the biggest single lever on over-firing and it is structural rather
    than a word blacklist, so it does not need extending every time a corpus
    turns up a new ordinary word. Measured on 25 ASAP essays, "a" alone preceded
    12 of ~34 lowercase over-fire seeds and determiners 22 of them; adding this
    took over-firing from 5.16 to 4.08 spans/essay at no recall cost.
    """
    assert _mask_lowercase(text, given_name={"little", "guy", "joy",
                                             "marisol"}.__contains__) == text


def test_a_determiner_further_back_does_not_suppress() -> None:
    """Only a directly-adjacent determiner counts."""
    masked = _mask_lowercase("the day terrence okonkwo arrived was hot.")
    assert "terrence okonkwo" not in masked


def test_an_adjective_before_the_seed_is_a_known_residual() -> None:
    """The limit of the determiner rule, pinned rather than left to be found.

    "dumb little comments" and "silly little song" put a *modifier* before the
    seed, not a determiner, so the rule cannot see them. This is most of the
    remaining 3.92 spans/essay, and reaching it needs word frequency — a
    build-time list the asset does not carry — rather than another regex.
    Shrink this test when that lands; do not delete it.
    """
    masked = _mask_lowercase(
        "he was popping off with dumb little comments.",
        given_name={"little"}.__contains__,
    )
    assert "little comments" not in masked


def test_an_unapostrophized_contraction_is_not_a_name() -> None:
    """"im" is a given name in Wikidata, and how "im going" became a candidate.

    The apostrophized form is stripped by ``_CLITICS``; the spelling students
    actually type has no clitic boundary to find, so it is stoplisted directly.
    """
    for text in ("im going to have to stop.", "im glad i found you."):
        assert _mask_lowercase(text, given_name={"im"}.__contains__) == text


def test_a_comma_ends_a_lowercase_span() -> None:
    """Only whitespace may sit between two tokens of one span."""
    assert _mask_lowercase("terrence, my cousin, drove us.") == (
        "{NAME}, my cousin, drove us."
    )
    assert _mask_lowercase("terrence, a junior, drove us.") == (
        "{NAME}, a junior, drove us."
    )
    # A frame's span stops at the comma too: one name each side, never one span over it.
    assert _mask_lowercase("me and libni, kalita drove us.") == "me and {NAME}, {NAME} drove us."


def test_a_stopword_ends_a_lowercase_span() -> None:
    assert _mask_lowercase("i had hope that day and marisol was there.") == (
        "i had hope that day and {NAME} was there."
    )


def test_the_lowercase_route_is_off_without_an_oracle() -> None:
    """Supplying the oracle is what turns the route on — nothing else."""
    text = "then terrence okonkwo showed up."
    assert _mask(text) == text


def test_a_lowercase_notable_is_still_kept() -> None:
    """Lowercase spans go through the same notability gate as capitalised ones."""
    masked = _mask_lowercase(
        "my inspiration is vincent van gogh.",
        notable={"vincent van gogh"}.__contains__,
    )
    assert masked == "my inspiration is vincent van gogh."


def test_the_capitalised_route_keeps_its_claim() -> None:
    """A lowercase span overlapping a capitalised find is dropped, not merged.

    Two candidates over the same characters mask the outer one and leave the
    inner placeholder's braces behind as debris.
    """
    masked = _mask_lowercase("My cousin Terrence Okonkwo came over that summer.")
    assert masked == "My cousin {NAME} came over that summer."


def test_the_lowercase_route_leaves_upstream_markers_alone() -> None:
    text = "then @PERSON1 showed up with {NAME} and marisol ybarra."
    masked = _mask_lowercase(text)
    assert "@PERSON1" in masked
    assert masked.count("{NAME}") == 2
    assert "marisol ybarra" not in masked


@pytest.mark.parametrize(
    "text,expected",
    [
        ("Terrence and I stayed up late.", ["Terrence"]),
        ("My cousin Terrence Okonkwo came over.", ["Terrence Okonkwo"]),
        ('"We should go," said Marisol, and we did.', ["Marisol"]),
        ("Coach Bramwell made us run laps.", ["Coach Bramwell"]),
        ("Mrs. Okonkwo taught me the trick.", ["Mrs. Okonkwo"]),
        ("J. Okonkwo sat behind me.", ["J. Okonkwo"]),
        ("Priya Raghunathan-Bell lent me her notes.", ["Priya Raghunathan-Bell"]),
        ("I read about Vincent van Gogh.", ["Vincent van Gogh"]),
        ("Ayaan Chaudhary, my neighbor, drove.", ["Ayaan Chaudhary"]),
    ],
)
def test_the_span_shape_is_right(text: str, expected: list[str]) -> None:
    """The honorific, the initial and the particle are part of the name.

    Masking "Okonkwo" out of "Mrs. Okonkwo" leaves the relationship and the
    surname's position behind. Splitting "Vincent van Gogh" into two candidates
    forces the gazetteer to know both halves.
    """
    assert _names(text) == expected


def test_a_possessive_is_masked_with_the_name() -> None:
    masked = _mask("Terrence's older brother drove us to the game.")
    assert "Terrence" not in masked


def test_offsets_locate_the_span_exactly() -> None:
    text = "My cousin Terrence Okonkwo came over."
    candidate = next(c for c in find_candidates(text) if c.text == "Terrence Okonkwo")
    assert text[candidate.start : candidate.end] == "Terrence Okonkwo"


# ---------------------------------------------------------------------------
# What it must NOT touch
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "The author argues for shorter commutes.",
        "Then we went home and I fell asleep.",
        "Everyone in my class knows about it.",
        "I'm not sure that was the right call.",
        "As I said, laughter is the best medicine.",
        "Being patient is harder than it looks.",
        "Getting there was the hardest part of all.",
        "Call me tomorrow if you change your mind.",
        "This is not something I would ever do again.",
        "However, there was one thing I had not tried.",
    ],
)
def test_ordinary_prose_generates_no_candidates(text: str) -> None:
    """The stoplist is the only thing between this and "mask every capital".

    Sentence-initial capitalisation is the dominant source of false positives,
    and a contraction defeats the lookup entirely unless the clitic is stripped
    — "I'm" and "As" were the two most common over-fires measured on real ASAP
    prose before that was fixed.
    """
    assert _names(text) == []


def test_our_own_placeholders_are_left_alone() -> None:
    """Idempotence. Both passes run this classifier and outbound sees inbound."""
    once = _mask("Marguerite and Deshawn both stayed after class.")
    assert _mask(once) == once
    assert "{NAME}" in once


def test_upstream_anonymization_markers_are_left_alone() -> None:
    """``@PERSON1`` is already redacted; ``PERSON`` is not a candidate.

    The ``@`` is not part of a capitalised-word match, so before this guard every
    ASAP marker's kind-word was generated as a candidate — 20 spans per essay of
    "over-firing" that was really this.
    """
    text = "Last summer @PERSON1 and I went to @LOCATION2 in @MONTH1."
    assert _names(text) == []
    assert _mask(text) == text


def test_the_masking_is_idempotent_over_a_whole_paragraph() -> None:
    text = ("Terrence Okonkwo met Mrs. Okonkwo at Progressive Insurance. "
            "Later, Deshawn and Marisol Ybarra arrived from Akron.")
    once = _mask(text)
    assert _mask(once) == once


# ---------------------------------------------------------------------------
# Typing and the keep legs
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text,name,placeholder",
    [
        ("He works at Progressive Insurance now.", "Progressive Insurance",
         "{ORGANIZATION}"),
        ("She goes to Riverside Academy downtown.", "Riverside Academy",
         "{ORGANIZATION}"),
        ("I met Terrence Okonkwo there.", "Terrence Okonkwo", "{NAME}"),
    ],
)
def test_an_org_suffix_changes_the_placeholder(
    text: str, name: str, placeholder: str
) -> None:
    """Inbound the mask is what matters; outbound the type is what a student reads."""
    candidate = next(c for c in find_candidates(text) if c.text == name)
    assert candidate.placeholder == placeholder


@pytest.mark.parametrize(
    "name,expected",
    [
        ("Lincoln Memorial", True),
        ("Grand Canyon", True),
        ("Central Park", True),
        ("Lincoln", False),          # bare surname is not a landmark
        ("Terrence Okonkwo", False),
        ("Memorial", False),         # single token proves nothing
    ],
)
def test_public_landmarks_are_kept_without_a_gazetteer(
    name: str, expected: bool
) -> None:
    assert is_public_landmark(name) is expected


def test_the_topical_allowlist_keeps_a_name_from_the_prompt() -> None:
    """The ``prompt_context`` leg: exact, free, zero false positives."""
    text = "As Malcolm Gladwell argues, the trend is older than it looks."
    assert "Malcolm Gladwell" not in _mask(text)
    kept = _mask(text, topical=frozenset({"Malcolm Gladwell"}))
    assert "Malcolm Gladwell" in kept


def test_the_topical_allowlist_is_case_insensitive() -> None:
    text = "I read Toni Morrison twice."
    assert "Toni Morrison" in _mask(text, topical=frozenset({"toni morrison"}))


def test_a_notability_oracle_keeps_what_it_claims() -> None:
    text = "My inspiration, Vincent van Gogh, painted through his worst years."
    assert "Vincent van Gogh" not in _mask(text)
    kept = mask_candidates(text, notable=lambda n: n == "Vincent van Gogh")[0]
    assert "Vincent van Gogh" in kept


def test_the_oracle_does_not_rescue_a_private_name() -> None:
    """A guard that keeps everything is not a filter.

    The precedence is notable → keep, everything else → redact. An oracle that
    answers True for the notable name must still leave the private one masked in
    the same sentence, which is the case a substring gazetteer gets wrong.
    """
    text = "I wrote about Vincent van Gogh for Mrs. Okonkwo's class."
    out = mask_candidates(text, notable=lambda n: "Gogh" in n)[0]
    assert "Vincent van Gogh" in out
    assert "Okonkwo" not in out


_PUBLIC_FIGURES = ("Vincent van Gogh", "Henry David Thoreau", "Toni Morrison",
                   "Rosa Parks", "Malcolm Gladwell")


@pytest.mark.parametrize("figure", _PUBLIC_FIGURES)
def test_with_no_oracle_every_public_figure_is_destroyed(figure: str) -> None:
    """Why the flag defaults off. Generation alone is a product defect.

    Recorded as a passing test asserting a *failing product behaviour*, so the
    trade cannot be forgotten: candidate generation buys recall and spends
    precision, and shipping it without an oracle means a student reads feedback
    about their essay on ``{NAME}``.
    """
    assert figure not in _mask(f"I admire {figure} more than anyone.")


@pytest.mark.parametrize("figure", _PUBLIC_FIGURES)
def test_the_gazetteer_is_what_makes_generation_shippable(figure: str) -> None:
    """The other half of the same trade, with the oracle supplied.

    Measured on the full fixture: KEEP precision 9.1% → 100% at **zero** recall
    cost (held-out recall stays 90.0%). The pair of tests above and here is the
    argument for the default: off without an oracle, on with one.
    """
    from vicary.gazetteer import is_notable

    kept = _mask(f"I admire {figure} more than anyone.", notable=is_notable)
    assert figure in kept


def test_masking_reports_a_count() -> None:
    _, n = mask_candidates("Terrence Okonkwo met Marisol Ybarra downtown.")
    assert n == 2


# ---------------------------------------------------------------------------
# Capitalisation is a clue, never the answer
# ---------------------------------------------------------------------------


def test_a_sentence_initial_ordinary_word_is_not_a_name() -> None:
    """The capital orthography required is evidence of nothing.

    Measured on 27 un-scrubbed student documents (CCSS Appendix C + a partner
    anchors): "Eventually", "Lastly", "Especially", "Unfortunatly" and about
    ninety more sentence-initial ordinary words were masked as names. On ASAP the
    same rule takes over-firing from 3.80 to 1.16 spans/essay.
    """
    masked = _mask_lowercase("Eventually the bus came. Lastly we all went home.")
    assert "Eventually" in masked
    assert "Lastly" in masked


def test_a_sentence_initial_name_survives_on_the_given_name_tier() -> None:
    """The second channel. "Terrence" is in the tier, "Eventually" is not."""
    assert "Terrence" not in _mask_lowercase("Terrence and I stayed up late.")


def test_a_sentence_initial_name_survives_on_the_writers_own_capitals() -> None:
    """The other second channel, and the one that needs no list at all.

    A writer who put a capital on "Okonkwo" mid-sentence has told us it is a name
    in this document. That testimony carries to the sentence-initial occurrence,
    which orthography would have capitalised regardless.
    """
    text = ("Okonkwo waited by the gate. I had known Okonkwo since third grade.")
    masked = _mask_lowercase(text)
    assert "Okonkwo" not in masked


def test_a_short_all_caps_run_is_emphasis_rather_than_a_name() -> None:
    """Informal writers shout in caps; "SLAM" is not a person.

    The mirror of the sentence-initial rule: a one- or two-word all-caps run
    inside mixed-case prose is the informal register's italics. A long run is a
    writer who has stopped using case, and the stoplist handles that instead --
    see :func:`test_a_long_all_caps_run_still_yields_the_name`.
    """
    masked = _mask_lowercase("The door went SLAM and then WHACK, right in front of me.")
    assert "SLAM" in masked
    assert "WHACK" in masked


def test_a_long_all_caps_run_still_yields_the_name() -> None:
    """The allcaps fixture frame, which the emphasis rule must not eat."""
    masked = _mask_lowercase(
        "MY BEST FRIEND DESHAWN PRITCHARD WOULD NEVER DO THAT TO ME."
    )
    assert "DESHAWN PRITCHARD" not in masked


def test_the_document_capitalising_raises_the_bar_instead_of_closing_the_route() -> None:
    """The gate is a clue now, not a switch.

    It used to suppress the lowercase route outright in any document that marked
    its proper nouns with capitals, which cost **every** uncapitalised occurrence
    of a name in such a document -- and students who capitalise most names still
    miss some. Now the seed must additionally appear capitalised mid-sentence
    somewhere in the document: the writer's own testimony that this word is a
    name they slip on.
    """
    # Capitalises its proper nouns, and slips once on a name it capitalises
    # elsewhere. The old gate scored zero here by construction.
    text = ("I went to Chicago with Maria in July. later that week maria delgado "
            "drove us to the lake in Wisconsin.")
    masked = _mask_lowercase(text)
    assert "maria delgado" not in masked, masked

    # Same document shape, but the seed is never capitalised: an ordinary word
    # that happens to be a given name. It must stay.
    text = ("I went to Chicago with Amelia in July. we ate the sugar cubes right "
            "out of the bowl in Wisconsin.")
    assert "sugar cubes" in _mask_lowercase(text, given_name={"sugar"}.__contains__)


def test_the_no_oracle_arm_keeps_its_recall_maximal_character() -> None:
    """Requiring a second signal needs a second signal to exist.

    Without a given-name list the document's own capitals are the only channel,
    and a name mentioned once at a sentence start is then indistinguishable from
    "Eventually". So the rule is conditional on the oracle, and the no-oracle arm
    is byte-for-byte what it was: over-firing 3.04 spans/essay, KEEP precision
    7.7%. Measured, not assumed.
    """
    assert "Terrence" not in _mask("Terrence and I stayed up late.")


# ---------------------------------------------------------------------------
# Same-document surname corroboration
# ---------------------------------------------------------------------------


def _oracles():
    from vicary.gazetteer import (
        is_common_given_name,
        is_notable,
        is_title,
        is_title_prefix,
        notability,
    )

    return dict(
        notable=is_notable,
        title=is_title,
        title_prefix=is_title_prefix,
        given_name=is_common_given_name,
        notability_tier=notability,
    )


def test_a_full_name_in_the_document_keeps_its_bare_surname() -> None:
    """The defect this exists for, and it fails loudly without corroboration.

    Literary analysis names the author once and writes the surname for the rest
    of the essay. "Wright" cannot clear the short tier — Richard Wright is famous
    and "Wright" is a common American surname, and those two gates are in tension
    by construction — so before this rule the subject of the essay was destroyed.
    """
    text = ("Richard Wright wrote about hunger without flinching. Wright never "
            "lets the reader look away, and Wright's honesty is the whole point.")
    masked_off, n_off = mask_candidates(text, corroborate=False, **_oracles())
    masked_on, n_on = mask_candidates(text, corroborate=True, **_oracles())

    assert "{NAME}" in masked_off, (
        "control is not red — without corroboration the bare surname must be "
        "masked, or this test proves nothing"
    )
    assert "{NAME}" not in masked_on, masked_on
    assert n_on < n_off


def test_a_private_full_name_corroborates_nothing() -> None:
    """The gate. Only a name the oracle KEEPS may license a bare surname.

    A student's own third-party name must not bootstrap itself: "Terrence
    Okonkwo" is not notable, so bare "Okonkwo" stays masked. Without this the
    rule would keep every surname any two-word capitalised span ended in, which
    is every private name in the corpus.
    """
    text = ("My cousin Terrence Okonkwo drove us there. Okonkwo laughed the "
            "whole way and Okonkwo would not turn the radio down.")
    masked, _ = mask_candidates(text, corroborate=True, **_oracles())
    assert "Okonkwo" not in masked, masked


def test_a_kept_place_name_does_not_license_a_surname() -> None:
    """Measured, not hypothetical: "Pintos are from America" established "america".

    A place is not a person written first-name-then-surname, so it carries no
    evidence about a bare surname. Left ungated, the same mechanism lets "Lake
    Powell" keep a classmate's bare "Powell", which is a privacy leak sourced
    from a geography lookup.
    """
    from vicary.gazetteer import notability
    from vicary.name_candidates import corroborated_surnames, find_candidates

    text = ("We drove through South America last summer. Powell sat behind me "
            "and Powell would not stop kicking my seat.")
    candidates = find_candidates(text)
    established = corroborated_surnames(
        candidates, lambda n: True, tier=notability
    )
    assert "america" not in established, established

    masked, _ = mask_candidates(text, corroborate=True, **_oracles())
    assert "Powell" not in masked, masked


def test_only_the_bare_form_is_corroborated() -> None:
    """A shared surname is not a shared person.

    This is the same invariant that keeps "Priya Lincoln" out of the short tier,
    applied one level up: establishing "Wright" must not keep "Coach Wright" or
    "Priya Wright", because those are different people who happen to share a
    surname with the author under discussion.
    """
    text = ("Richard Wright wrote about hunger. Coach Wright read it aloud to us "
            "and Priya Wright cried at the end.")
    masked, _ = mask_candidates(text, corroborate=True, **_oracles())
    assert "Coach Wright" not in masked, masked
    assert "Priya Wright" not in masked, masked
    assert "Richard Wright" in masked, masked


def test_corroboration_folds_the_possessive() -> None:
    """"Wright's" and "Wright" must fold together.

    On the un-scrubbed student corpus the possessive was 10 of the 27 masked
    "Wright" spans, so a rule that only reached the plain form would leave most
    of the defect in place while reporting a fix.
    """
    from vicary.name_candidates import _bare_surname_key, surname_forms

    assert _bare_surname_key("Wright’s") == "wright"
    assert _bare_surname_key("Wright's") == "wright"
    assert surname_forms("Richard Wright’s") == ("wright",)
    # A first name is never a corroborating form; see surname_forms.
    assert "richard" not in surname_forms("Richard Wright")


def test_a_particle_surname_corroborates_both_forms() -> None:
    """"van Gogh" and "Gogh" are both the bare form of the same name."""
    from vicary.name_candidates import surname_forms

    assert surname_forms("Vincent van Gogh") == ("gogh", "van gogh")


# ---------------------------------------------------------------------------
# Numbered placeholders — reversibility
# ---------------------------------------------------------------------------


def test_two_different_people_get_two_different_placeholders() -> None:
    """The defect numbering exists for, and the control is red.

    Unnumbered, one ``{NAME}`` meant "Marisol" in one clause and "Terrence
    Okonkwo" in the next, so no map keyed on the token could put either back —
    37 ``not-restorable`` violations across 25 injected essays, 36% round-trip.
    """
    text = "Marisol waved at Terrence Okonkwo across the gym."
    numbered = _mask_numbered(text, given_name=is_given)
    assert "{NAME_1}" in numbered and "{NAME_2}" in numbered, numbered

    unnumbered = _mask_numbered(text, given_name=is_given,
                                number_placeholders=False)
    assert unnumbered.count("{NAME}") == 2, (
        "control is not red — if the unnumbered arm does not collide, this test "
        "proves nothing about numbering"
    )


def test_the_same_person_keeps_one_placeholder() -> None:
    """Stability, which is a coherence property and not only a restore property.

    A name written three times must mask to ONE placeholder. ``{NAME_1} argued …
    {NAME_1} concluded`` still reads as one person doing two things; ``{NAME_1} …
    {NAME_3}`` reads as strangers, and it would do so on exactly the essays that
    mention somebody a lot.
    """
    numbered = _mask_numbered(
        "Terrence Okonkwo drove. Terrence Okonkwo parked. Terrence Okonkwo left.",
        given_name=is_given,
    )
    assert numbered.count("{NAME_1}") == 3, numbered
    assert "{NAME_2}" not in numbered, numbered


def test_masking_is_reversible_when_numbered() -> None:
    """The end-to-end contract: mask, then restore, and get the bytes back."""
    from vicary.local_classifier import LocalNameClassifier

    text = ("Marisol emailed m.d@westfieldhigh.k12.oh.us about Terrence Okonkwo, "
            "then called (330) 555-0148 to tell Marisol's mother.")
    result = LocalNameClassifier(
        fixture_identity(), candidates=True, given_name=is_given
    ).mask(text)
    assert result.text != text
    assert result.restore(result.text) == text, result.text


def test_an_unnumbered_pass_offers_no_restore_map() -> None:
    """Because an unnumbered map cannot be inverted, and a half-map is worse than
    none — it would restore the first name it saw over every other person."""
    from vicary.local_classifier import LocalNameClassifier

    result = LocalNameClassifier(
        fixture_identity(), candidates=True, given_name=is_given,
        number_placeholders=False,
    ).mask("Marisol waved at Terrence Okonkwo.")
    assert result.restore_map == {}


def test_indices_do_not_restart_between_passes() -> None:
    """One minter for the whole document.

    The identity pass, the structured passes and candidate generation each mask
    spans; per-pass counters would emit {NAME_1} twice for two different people
    and re-introduce the collision one level down.
    """
    from vicary.local_classifier import LocalNameClassifier

    # "Marguerite Delacroix-Whitfield" is the fixture student (identity pass);
    # "Terrence Okonkwo" is a third party (candidate pass).
    result = LocalNameClassifier(
        fixture_identity(), candidates=True, given_name=is_given
    ).mask("Marguerite Delacroix-Whitfield sat beside Terrence Okonkwo.")
    assert "{NAME_1}" in result.text and "{NAME_2}" in result.text, result.text
    assert result.restore(result.text) == (
        "Marguerite Delacroix-Whitfield sat beside Terrence Okonkwo."
    )


# ---------------------------------------------------------------------------
# Refusing corroboration where the context names someone in the writer's life


def _mask_corroborating(text: str, **kw) -> str:
    """Mask with the full gazetteer-shaped oracle set corroboration needs."""
    kw.setdefault("given_name", is_given)
    notable = frozenset({"jackie robinson", "richard wright", "toni morrison"})
    kw.setdefault("notable", lambda n: n.lower().strip(".,'’") in notable)
    kw.setdefault("notability_tier",
                  lambda n: "full_name" if n.lower() in notable else None)
    return _mask(text, **kw)


def test_a_neighbour_sharing_a_famous_surname_is_still_masked() -> None:
    """Corroboration is a document-level inference; this is its exception.

    Without this, a neighbour named Robinson is protected by Jackie Robinson's
    fame — the surname is genuinely ambiguous document-wide, and only the local
    context can break the tie.
    """
    text = ("Jackie Robinson broke the color line in 1947. Robinson, who lives "
            "two doors down from us, taught me how to throw.")
    masked = _mask_corroborating(text)
    assert "Jackie Robinson" in masked, masked
    assert masked.count("Robinson") == 1, masked


def test_the_author_an_essay_is_about_still_keeps_a_bare_surname() -> None:
    """The frame corroboration exists for. No relation cue, no refusal."""
    text = ("Richard Wright wrote about hunger without flinching. Wright never "
            "lets the reader look away from what it costs.")
    assert _mask_corroborating(text).count("Wright") == 2


def test_a_first_person_appositive_alone_does_not_refuse() -> None:
    """The guard on the discriminator, and the reason it is a cue list.

    "Wright, who taught me to look away" is how literary analysis reads. Keying
    refusal on "the appositive mentions the writer" re-destroys the author the
    essay is about, which is the defect corroboration was built to fix.
    """
    text = ("Richard Wright wrote about hunger without flinching. Wright, who "
            "taught me to look away from nothing, is why I write.")
    assert _mask_corroborating(text).count("Wright") == 2


def test_a_relation_noun_before_the_surname_also_refuses() -> None:
    """English puts the relation either side of the name."""
    text = ("Jackie Robinson broke the color line in 1947. My coach Robinson "
            "made us run the bases until dark.")
    assert _mask_corroborating(text).count("Robinson") == 1


def test_the_refusal_does_not_reach_across_a_sentence_boundary() -> None:
    """A cue in the NEXT sentence is not this surname's context.

    Without the terminal-punctuation stop the window would drag in an unrelated
    cousin from the following sentence and refuse every corroboration near one.
    """
    text = ("Richard Wright wrote about hunger without flinching. Wright is the "
            "one I go back to. My cousin never reads anything.")
    assert _mask_corroborating(text).count("Wright") == 2


def test_relation_refusal_off_restores_the_old_behaviour() -> None:
    """The control arm, so the recovery is a delta rather than a claim."""
    text = ("Jackie Robinson broke the color line in 1947. Robinson, who lives "
            "two doors down from us, taught me how to throw.")
    assert _mask_corroborating(text, relation_refusal=False).count("Robinson") == 2


# ---------------------------------------------------------------------------
# A work title is also somebody's name


#: Two-token title-tier keys, both of which are also perfectly ordinary American
#: names. "Alice Adams" is a 1921 novel; 589 keys in the shipped tier have this
#: shape, and no sitelink floor separates them from the curriculum.
TITLES: frozenset[str] = frozenset(
    {"alice adams", "atticus finch", "harry potter", "to kill a mockingbird"}
)


def _mask_titles(text: str, **kw) -> str:
    """Mask with the oracle set a title-tier keep needs, all of it stood in."""
    kw.setdefault("given_name", is_given)
    kw.setdefault("notable", lambda n: n.lower().strip(".,'’") in TITLES)
    kw.setdefault("title", lambda n: n.lower().strip(".,'’") in TITLES)
    kw.setdefault("notability_tier",
                  lambda n: "title" if n.lower().strip(".,'’") in TITLES else None)
    return _mask(text, **kw)


def test_a_neighbour_whose_name_is_also_a_novel_is_masked() -> None:
    """The hole row 5 closes: measured, 578 of 578 name-shaped keys sheltered one."""
    text = "My neighbor Alice Adams walked me to the bus stop every morning."
    assert _mask_titles(text) == (
        "My neighbor {NAME} walked me to the bus stop every morning."
    )


def test_the_appositive_form_refuses_too() -> None:
    """English puts the relation either side of the name."""
    text = "Alice Adams, my next-door neighbor, drove us all the way there."
    assert "Alice Adams" not in _mask_titles(text)


def test_a_relation_expressed_as_distance_refuses() -> None:
    """The shape that actually occurs, and it contains no relation noun at all."""
    text = "Alice Adams, who lives two doors down from us, taught me to throw."
    assert "Alice Adams" not in _mask_titles(text)


def test_a_character_described_by_a_relation_still_keeps() -> None:
    """THE GUARD, and the reason this rule is not the bare-surname rule.

    Characters are described *by* their relations. The surname-tier
    discriminator — any relation cue in the window — refuses six of the seven
    curriculum characters it must keep, this one included.
    """
    text = ("Atticus Finch is the kind of father who does the right thing even "
            "when it costs him everything.")
    assert "Atticus Finch" in _mask_titles(text)


def test_an_unattached_first_person_relation_still_keeps() -> None:
    """THE OTHER GUARD: first person is necessary and not sufficient.

    "my little brother" is a genuine first-person relation naming nobody. Without
    attachment the rule would redact a book every time a student says who they
    read it with.
    """
    text = "I read Harry Potter out loud with my little brother every night."
    assert "Harry Potter" in _mask_titles(text)


def test_a_prepositional_phrase_is_not_an_appositive() -> None:
    """The comma is load-bearing: an appositive is punctuated, a phrase is not."""
    text = "I read To Kill a Mockingbird with my mom over the summer."
    assert "To Kill a Mockingbird" in _mask_titles(text)


def test_title_relation_refusal_off_restores_the_old_behaviour() -> None:
    """The control arm, so the recovery is a delta rather than a claim."""
    text = "My neighbor Alice Adams walked me to the bus stop every morning."
    assert "Alice Adams" in _mask_titles(text, title_relation_refusal=False)


def test_the_refusal_needs_the_tier_not_just_the_boolean() -> None:
    """Without a tier oracle the rule stands down rather than guessing.

    ``notable`` cannot say *why* a name was kept, and overriding every tier would
    redact "my hero Abraham Lincoln". Standing down is the safe half of the
    trade — it costs recall on a hole that has always been open, where the other
    choice costs precision on every notable person a student is close to.
    """
    text = "My neighbor Alice Adams walked me to the bus stop every morning."
    assert "Alice Adams" in _mask_titles(text, notability_tier=None)


# ---------------------------------------------------------------------------
# A relation-led title on a document too short to have a capitalisation tell


#: "My Cousin Vinny" is the shape, so the stand-in tier has to contain it and a
#: control that is not relation-led. Kept separate from TITLES: every test above
#: asserts against that set's exact contents.
RELATION_TITLES: frozenset[str] = frozenset(TITLES | {"my cousin vinny"})


def _mask_relation_titles(text: str, **kw) -> str:
    def _is(name: str) -> bool:
        return name.lower().strip(".,'’") in RELATION_TITLES

    kw.setdefault("notable", _is)
    kw.setdefault("title", _is)
    kw.setdefault("notability_tier", lambda n: "title" if _is(n) else None)
    return _mask_titles(text, **kw)


def test_a_relation_led_title_refuses_on_a_document_with_no_capitalisation_tell(
) -> None:
    """The leak: the refusal was gated on evidence the shortest documents lack.

``marks_proper_nouns`` needs two capitalised names somewhere OTHER than
    a sentence start, and this sentence has none — so the gate read False, the
    1992 film kept the span, and the cousin's name shipped. The span's own mixed
    case ("Vinny" capitalised, "cousin" not) is the evidence that replaces it.
    """
    text = "My cousin Vinny came over that summer and never left."
    assert not capitalisation_habit(text).marks_proper_nouns, (
        "if this sentence ever grows a capitalisation tell the test passes for "
        "the wrong reason — it would be exercising the document-level gate"
    )
    assert "Vinny" not in _mask_relation_titles(text)


def test_the_film_itself_still_keeps_when_the_writer_title_cased_it() -> None:
    """The half that must NOT move, and the reason mixed case is the test.

    Title-cased throughout, so nothing in tokens[1:3] is lowercase and
    ``title_is_the_writers_own_relation`` returns False before mixed case is ever
    consulted. A rule that redacted this would eat every film a student names.
    """
    text = "My Cousin Vinny is the funniest movie I have ever seen."
    assert "My Cousin Vinny" in _mask_relation_titles(text)


def test_an_all_lowercase_relation_title_still_keeps_the_document_gate() -> None:
    """The row the fix deliberately does not claim.

    Nothing in "my cousin vinny" carries a capital, so the absent capital on
    "cousin" is not testimony about anything — the original docstring's reasoning
    applies in full and the document-level gate still governs. Written down as a
    test because "it also fixes this" is the tempting over-claim.
    """
    text = "my cousin vinny came over that summer and never left."
    assert "vinny" in _mask_relation_titles(text)


def test_the_mixed_case_route_reads_the_trailing_token_not_any_token() -> None:
    """Why the leading possessive cannot be the capital that counts.

    "My" is sentence-initial in every frame this shape occurs in, so accepting
    any capitalised token would make the all-lowercase row above indistinguishable
    from the mixed one the moment the sentence starts with the phrase. This is
    that case: capitalised only where orthography forces it.
    """
    text = "My cousin vinny came over that summer and never left."
    assert not relation_led_title_is_internally_mixed(text, 0, len("My cousin vinny"))
    text = "My cousin Vinny came over that summer and never left."
    assert relation_led_title_is_internally_mixed(text, 0, len("My cousin Vinny"))


# ---------------------------------------------------------------------------
# A heading's capitals are orthographic, so they are not evidence


HEADING_DOC = (
    "Horses\n"
    "by Gwen\n"
    "\n"
    "Breeds I Like\n"
    "\n"
    "I wrote about horses because I like to ride them every summer.\n"
)


def test_a_heading_capital_is_not_a_name() -> None:
    """The dominant over-fire class on real prose, copied from a real document.

    "Breeds I Like" is a literal heading in the Education Northwest horses paper,
    and "Like" reads as a deliberate mid-sentence capital to every earlier rule.
    "like" is a stop word, so "Ride" carries the heading rule's witness.
    """
    assert "Like" in _mask_lowercase(HEADING_DOC)
    doc = HEADING_DOC.replace("Breeds I Like", "Breeds I Ride")
    assert "Ride" in _mask_lowercase(doc)
    assert "Ride" not in _mask_lowercase(doc, headings_are_orthographic=False)


def test_a_multi_token_heading_is_not_a_shape() -> None:
    """Title case capitalises every word, so two capitals in a row prove nothing.

    Outside a heading "Horse Movement" is a name-shaped span and stays one; inside
    a heading the second capital is as orthographic as the first.
    """
    doc = "Intro\n\nHorse Movement\n\nA horse can walk, trot, canter or gallop.\n"
    assert "Horse Movement" in _mask_lowercase(doc)


def test_a_heading_that_names_somebody_is_still_masked() -> None:
    """The guard: the rule withholds evidence, it does not grant a licence.

    Students title sections after people. Inside a heading the span clears the
    same bar as any other unevidenced capital — the given-name tier.
    """
    doc = ("Intro\n\nMy Brother Terrence Okonkwo\n\nHe taught me how to ride "
           "a bike.\n")
    assert "Terrence" not in _mask_lowercase(doc)



def _redact(text: str) -> str:
    """The shipped redactor, real gazetteer, fresh per call (notable keeps carry across)."""
    return build_redactor_if_enabled("guard-native").redact_inbound(text).text


# Enough mid-sentence capitals that the writer is read as marking proper nouns,
# which is the only habit in which a lower-case use counts as testimony.
_ESSAY = ("In the novel by Charles Dickens, set in London, the story is full of {w}, "
          "and the {w} lasts.")


@pytest.mark.parametrize("heading, word", [
    ("Hope And Despair", "hope"),
    ("Love Conquers All", "love"),
    ("Grace Under Pressure", "grace"),
    ("Chapter One: Joy", "joy"),
])
def test_a_given_name_word_in_a_heading_the_writer_writes_lower_case_is_kept(
    heading: str, word: str,
) -> None:
    """Title case put the capital there and the body writes it as a word: the tier can't convict."""
    doc = f"{heading}\n\n{_ESSAY.format(w=word)}\n"
    assert _redact(doc).splitlines()[0] == heading


def test_a_trimmed_heading_does_not_take_the_word_after_the_trimmed_part() -> None:
    doc = f"Zorvath Kayaking Day\n\n{_ESSAY.format(w='kayaking')} I saw Zorvath there.\n"
    assert _redact(doc).splitlines()[0].endswith("} Kayaking Day")


def test_a_heading_that_names_a_relation_is_still_masked() -> None:
    doc = f"My Sister Hope\n\n{_ESSAY.format(w='hope')}\n"
    assert "Hope" not in _redact(doc).splitlines()[0]


def test_a_given_name_in_body_prose_keeps_its_exemption() -> None:
    """Outside a heading the capital is the writer's choice, so a lower-case use is no defence."""
    doc = f"Intro\n\nOn Saturday I went to the park with Hope. {_ESSAY.format(w='hope')}\n"
    assert "with Hope." not in _redact(doc)


def test_a_heading_trims_a_lower_cased_given_name_and_still_masks_the_surname() -> None:
    """The trade: "Hope" is a theme word to this writer, so only "Mitchell" goes."""
    doc = f"Hope Mitchell\n\n{_ESSAY.format(w='hope')}\n"
    assert "Mitchell" not in _redact(doc).splitlines()[0]


def test_a_hard_wrapped_prose_line_is_not_a_heading() -> None:
    """The blank line is load-bearing, not belt-and-braces.

    Body prose is hard-wrapped, so a short unpunctuated line is common. Without
    the blank-line test "Terrence Okonkwo lent me his bike" would read as a
    heading and lose the name's evidence with it.
    """
    doc = ("I had a long summer that year and it went by fast,\n"
           "Terrence Okonkwo lent me his bike\n"
           "and I rode it until the tires gave out.\n")
    assert "Terrence" not in _mask_lowercase(doc)


def test_a_heading_does_not_corroborate_its_own_words() -> None:
    """A title-cased heading must not supply the mid-sentence capital either.

    Counting "The First Horses" as a mid-sentence capital let the heading vouch
    for "Horses" one line removed, which is how the span survived every rule
    aimed at it.
    """
    doc = "Intro\n\nThe First Horses\n\nHorses eat hay, grass and oats.\n"
    assert "Horses" in _mask_lowercase(doc)


# ---------------------------------------------------------------------------
# Absence of capitals is not evidence of a writer who drops them
# ---------------------------------------------------------------------------

def test_well_capitalised_prose_with_no_names_does_not_get_the_lowercase_route() -> None:
    """The bug that put "line circles" in front of a student.

Counting mid-sentence capitals gives a **no** with two causes: the writer
    drops capitals, or the text contains no proper nouns. Only the first should
    reach the permissive path. Stage-5 feedback fields are the second — ordinary
    prose about an essay, scoring zero because there is nothing to capitalise —
    and they were being read as lower-case writing.

    `line` is a genuine given name, so the seed is legitimate; the missing guard
    was the whole defect. Scoped back (permissive whenever capitals are absent)
    this sentence masks "line circles".
    """
    text = "Your closing line circles back to the idea you opened with."
    assert capitalisation_habit(text) is CapitalisationHabit.SILENT
    assert _mask_lowercase(text, given_name={"line"}.__contains__) == text


def test_a_writer_who_drops_capitals_still_reaches_the_route() -> None:
    """The other side, so the guard cannot be satisfied by refusing everything.

    Both tells are exercised independently: a sentence opening in lower case,
    and a bare lower-case "i" in prose that otherwise capitalises its openings.
    """
    dropped_opening = "then terrence okonkwo showed up and everything changed."
    assert capitalisation_habit(dropped_opening) is CapitalisationHabit.LOWERCASE
    assert "terrence okonkwo" not in _mask_lowercase(dropped_opening)

    bare_i = "Last summer i met terrence okonkwo at the community pool."
    assert capitalisation_habit(bare_i) is CapitalisationHabit.LOWERCASE
    assert "terrence okonkwo" not in _mask_lowercase(bare_i)


def test_the_drop_rate_is_not_consulted_without_a_presence_signal() -> None:
    """The asymmetry, pinned on the case that forced it.

    A rate on the drop side is right where the writer marks proper nouns and wrong
    where they do not, and the wrong half costs a held-out name. Carrier essay
    20739 has one mid-sentence capital, one lower-case sentence opening in 59
    sentences and no bare "i" — a 1.7% drop rate. Read as a rate that is a typo,
    so the permissive path is withdrawn, and the ``lowercase-writing`` frame's
    "terrence okonkwo" leaks: held-out recall 28/28 to 27/28, bought with one span
    of over-firing. Wrong direction for a tool that over-redacts on purpose.

    Below the floor the document has offered one bit, so it is taken as given. The
    second half is the control: the SAME low rate above the floor is a typo, and
    the writer stays CONSISTENT.
    """
    below = "a long paragraph about nothing. " * 40 + "then it ended."
    assert capitalisation_habit(below) is CapitalisationHabit.LOWERCASE

    above = (
        "We drove to Denver in April. My uncle Carlos came along. "
        + "The road was long and the radio was loud. " * 20
        + "then we arrived."
    )
    assert capitalisation_habit(above) is CapitalisationHabit.CONSISTENT


def test_a_writer_who_does_both_is_inconsistent_not_one_or_the_other() -> None:
    """The cell two booleans could not represent, and why it matters.

    7 of 27 real documents satisfied BOTH old predicates at once, so the
    treatment they got depended on which one the call site happened to read.
    Here the writer marks two proper nouns mid-sentence and opens two of four
    sentences in lower case: they use capitals, and they drop them.

    INCONSISTENT must behave like a capitaliser where a capital is *present*
    (``marks_proper_nouns`` is true, so the span's own case is testimony) and must
    NOT reach the permissive path, because it has per-token evidence to offer and
    the permissive path throws that evidence away.
    """
    text = (
        "we drove to Denver last spring. My uncle Carlos came along too. "
        "he had never seen the mountains before. Denver was cold."
    )
    habit = capitalisation_habit(text)
    assert habit is CapitalisationHabit.INCONSISTENT
    assert habit.marks_proper_nouns and habit.drops_capitals


def test_the_habit_reads_headings_as_orthography() -> None:
    """A heading's capitals are title case, so they are not the writer's choice.

    This brings the document-level counter into line with
    ``_mid_sentence_capitals``, which the inconsistent band falls through to; the
    two were reading the same evidence through different rules. On the 27
    un-scrubbed documents it moves five counts and no verdict, so it is asserted
    on a constructed case rather than claimed as a fix.
    """
    text = "Horse Families and Breeds\n\nA horse family is a group. They stay."
    headings = _heading_spans(text)
    assert headings, "the fixture must actually contain a heading"
    assert capitalisation_habit(text, headings) is CapitalisationHabit.SILENT
    assert capitalisation_habit(text, ()) is CapitalisationHabit.CONSISTENT


def test_a_capital_inside_an_opening_quote_is_orthography_not_a_name() -> None:
    """Feedback quotes the student's own words, and that capital is required.

    "vivid words like 'Giggles filled the school'" put a capital on `Giggles`
    for the same reason a full stop does. The sentence-break pattern knew about
    a *closing* quote after terminal punctuation and not about an opening one,
    so the capital read as the writer's choice and masked in text a student
    reads. The control is the same words as a real sentence, which already
    emitted nothing.

    Asserted on the oracle path, because that is the only path the filter runs
    on: without a given-name list the document's capitals are the sole evidence
    channel, so the no-oracle arm deliberately stays recall-maximal and still
    emits ``Giggles``.
    """
    quoted = "You reach for vivid words like 'Giggles filled the school' here."
    assert _mask_lowercase(quoted) == quoted, _mask_lowercase(quoted)
    plain = "You reach for vivid words. Giggles filled the school. Good."
    assert _mask_lowercase(plain) == plain, _mask_lowercase(plain)


def test_a_real_name_in_quotes_is_still_caught() -> None:
    """The other half — the opening-quote rule discounts the capital, not the name.

    Only reachable because ``_corroborated`` now strips the token before asking
    the given-name tier. It did not, so `Terrence'` (the candidate pattern keeps
    the apostrophe, for O'Brien) was asked about verbatim and answered no.
    """
    masked = _mask_lowercase("Words like 'Terrence' stand out in your draft.")
    assert "Terrence" not in masked, masked


def test_masking_a_quoted_name_leaves_the_quotation_balanced() -> None:
    """A trailing apostrophe is the closing quote, not part of the name.

    Masking `Terrence'` produced "Words like '{NAME_1} stand out" — an
    unbalanced quotation in student-visible text. O'Brien and possessives must
    survive the trim, so both are pinned here too.
    """
    masked = _mask_lowercase("Words like 'Terrence' stand out in your draft.")
    assert masked.count("'") == 2, masked
    assert "O'Brien" not in _mask_lowercase(
        "Ask O'Brien Delgado about it.", given_name={"delgado"}.__contains__
    )


# ---------------------------------------------------------------------------
# Placeholder typing: {LOCATION} off the settlement tier
# ---------------------------------------------------------------------------

#: A stand-in for ``gazetteer.is_settlement``, which folds its argument before
#: looking it up. Spelling that out here rather than passing a bare
#: ``set.__contains__``: the candidate text arrives capitalised as written, and a
#: case-sensitive fake answers no to everything while looking like it works.
def _settles(*names: str):
    keys = {n.lower() for n in names}
    return lambda name: name.lower() in keys


def test_a_town_types_as_a_location_not_a_name() -> None:
    """The Akron defect, in one assertion.

    "Akron" was always *masked* — this was never a leak — but it was masked
    ``{NAME}``, so a host echoing the placeholder wrote "your trip to {NAME}".
    """
    masked, n = mask_candidates(
        "We drove from Akron that summer.", settlement=_settles("Akron"),
    )
    assert "{LOCATION}" in masked, masked
    assert "Akron" not in masked
    assert n == 1


def test_without_the_settlement_oracle_a_town_still_masks_as_a_name() -> None:
    """The tier changes a type, never a verdict.

    A caller that wires no settlement oracle gets exactly the prior behaviour:
    still redacted, typed ``{NAME}``. That is what makes the oracle safe to add
    to one arm at a time.
    """
    masked, n = mask_candidates("We drove from Akron that summer.")
    assert "{NAME}" in masked, masked
    assert "Akron" not in masked
    assert n == 1


def test_the_settlement_tier_cannot_keep_a_span_or_stop_one_masking() -> None:
    """Same span count, same characters masked, different label.

    This is the property that lets the recall, keep-precision and over-firing
    gates go unre-derived for this change: all three count masked spans, and this
    moves none of them. Red if typing ever gains the power to suppress a mask.
    """
    text = "We drove from Akron to see the Lincoln Memorial with Deshawn."
    plain, n_plain = mask_candidates(text, given_name=_settles("Deshawn"))
    typed, n_typed = mask_candidates(
        text, given_name=_settles("Deshawn"), settlement=_settles("Akron"),
    )
    assert n_plain == n_typed
    assert re.sub(r"\{[A-Z]+\}", "{X}", plain) == re.sub(
        r"\{[A-Z]+\}", "{X}", typed
    ), (plain, typed)
    assert plain != typed, "the settlement oracle changed nothing at all"
    assert "{LOCATION}" in typed and "{LOCATION}" not in plain


def test_an_organization_suffix_types_a_span_no_tier_vouches_for() -> None:
    """The case that actually occurs: an org name in nobody's settlement tier.

    The shipped oracle is an *exact* match, so "Akron Insurance" never reaches the
    LOCATION row — only a prefix-reading oracle would claim it, and the gazetteer
    is not one. This is what the ORGANIZATION row is for, and reordering the two
    masking rows costs it nothing.
    """
    masked, _ = mask_candidates(
        "She works at Akron Insurance downtown.",
        settlement=lambda name: name == "Akron",
    )
    assert "{ORGANIZATION}" in masked, masked


def test_the_settlement_tier_beats_an_organization_suffix() -> None:
    """A town whose name ends in an org suffix types LOCATION, not ORGANIZATION.

    Changed 2026-08-11 on Blake's call that a place is the more identifying
    reading. Both rows mask either way, so nothing about *whether* a span is
    redacted turns on this — only the word a student reads outbound. Measured on
    the real tier: of the 16 entries carrying both, 12 are ordinary towns (Falls
    Church, Cut Bank, Union, Agency, College, Council, ...) and 4 are tier noise,
    so LOCATION is the better label 12 times in 16.
    """
    masked, _ = mask_candidates(
        "We moved to Falls Church right before ninth grade.",
        settlement=lambda name: name == "Falls Church",
    )
    assert "{LOCATION}" in masked, masked


def test_a_landmark_the_settlement_tier_does_not_claim_is_kept() -> None:
    """The landmark row still does its job, which is the backstop case.

    "Lincoln Memorial" is a public landmark and the essay's subject. No gazetteer
    lookup vouches for it here — the suffix is the only evidence there is, and on
    that evidence alone the span is kept. This is the row's whole purpose: a
    landmark the tiers do not know still survives.
    """
    text = "We went to see the Lincoln Memorial."
    masked, n = mask_candidates(text, settlement=lambda name: False)
    assert masked == text, masked
    assert n == 0


def _known_first(token: str) -> bool:
    return token.lower() in {"priya", "jackson", "hope"}


@pytest.mark.parametrize("text, name", [
    ("My best friend is Priya Park.", "Priya Park"),
    ("We gave Priya Lake a card.", "Priya Lake"),
    ("I sat next to Minjun Park at lunch.", "Minjun Park"),
    ("P. Wall won the race.", "P. Wall"),
    ("Mr. Lake yelled at us.", "Lake"),
    ("Coach Bridge made us run.", "Bridge"),
    ("We hiked through Priya Park's yard.", "Priya Park"),
    ("We drove to Jackson Lake. Jackson Lake told me to sit.", "Jackson Lake"),
    ("My family loves Jackson Lake. We drove to Jackson Lake's dock.", "Jackson Lake"),
    ("I ran into Minjun Park.", "Minjun Park"),
    ("We went to visit Priya Park after her surgery.", "Priya Park"),
    ("Priya Park is my best friend. Yesterday I bumped into Priya Park.", "Priya Park"),
    ("Priya Park is a park ranger.", "Priya Park"),
    ("Priya Park was packed and ready to go.", "Priya Park"),
    ("My sister Min Park won.", "Min Park"),
    ("My teammate is Sunny Park.", "Sunny Park"),
    ("She talks to Memorial Park.", "Memorial Park"),
    ("Memorial Wall told me a joke.", "Memorial Wall"),
    ("My family loves Hope Park.", "Hope Park"),
    ("I sit by Priya Park. Priya Park is a girl from the lake.", "Priya Park"),
])
def test_a_person_whose_surname_is_a_landmark_word_is_masked(text: str, name: str) -> None:
    masked, _ = mask_candidates(text, given_name=_known_first, settlement=lambda n: False)
    assert name not in masked, masked


@pytest.mark.parametrize("text", [
    "We camped at Jackson Lake. Jackson Lake was cold.",
    "We went to Jackson Falls.",
    "Okafor Park is my favorite place.",
    "We love Memorial Park.",
    "They rode to a Zorvath Park.",
    "The Emma Library burned down.",
    "Priya Library burned down.",
    "My family loves Sunny Park.",
    "Jackson Lake was cold. We drove to Jackson Lake.",
    "We asked Yellowstone Park rangers for help.",
    "My friends are Memorial Park regulars.",
    "We camped at Jackson Lake. The ranger at Jackson Lake told us to leave.",
    "We hiked to Chief Mountain.",
    "She lives near Okafor Park.",
    "We camped at\nJackson Lake.",
    "We went to Yellowstone Park and I loved it.",
    "The sign at Memorial Park said to stay back.",
    "The sign on the way to visit Memorial Park told us to stop.",
    "I love Priya Creek State Park.",
])
def test_a_place_whose_first_word_is_a_first_name_is_kept(text: str) -> None:
    masked, _ = mask_candidates(text, given_name=_known_first, settlement=lambda n: False)
    assert masked == text


def test_a_famous_or_settled_first_word_keeps_its_landmark() -> None:
    text = "My family loves Zorvath Falls and Akron Lake."
    masked, _ = mask_candidates(
        text, given_name=_known_first, notable=lambda n: n.lower() == "zorvath",
        settlement=lambda n: n.lower() == "akron")
    assert masked == text


def test_a_hosts_own_title_makes_a_landmark_surname_a_person() -> None:
    text = "We camped at Zorblax Lake."
    bundled = build_redactor_if_enabled("guard-native")
    swapped = build_redactor_if_enabled("guard-native", lists={"honorifics": ["zorblax"]})
    assert bundled is not None and swapped is not None
    assert bundled.redact_inbound(text).text == text
    assert "Lake" not in swapped.redact_inbound(text).text


@pytest.mark.parametrize("text, expected", [
    ("I sat near Priya Young.", "I sat near {NAME}."),
    ("I saw Priya Young's dog.", "I saw {NAME} dog."),
    ("She said 'Priya Best' won.", "She said '{NAME}' won."),
    ("I sat near Zorvath Long.", "I sat near {NAME}."),
    ("Zorvath Young won.", "{NAME} won."),
    ("Zorvath Day told me.", "{NAME} told me."),
    ("I sat near Priya Do.", "I sat near {NAME}."),
    ("I sat near Zorvath Do.", "I sat near {NAME} Do."),
    ("Mr. Long yelled.", "{NAME} yelled."),
    ("Coach Young yelled.", "{NAME} yelled."),
    ("Uncle Will came.", "{NAME} came."),
    ("we saw mr. long today.", "we saw {NAME} today."),
    # Not a surname: another sentence, another line, an ordinary word before it.
    ("I saw Priya. Young kids ran.", "I saw {NAME}. Young kids ran."),
    ("I saw Priya\nLong ago it rained.", "I saw {NAME}\nLong ago it rained."),
    ("Car-Free Day is fun.", "Car-Free Day is fun."),
    ("They Best eat now.", "They Best eat now."),
    ("we saw mr. will today.", "we saw mr. will today."),
    ("I saw Priya Long-Smith.", "I saw {NAME}."),
    ("I saw Priya Good-hearted folk.", "I saw {NAME} Good-hearted folk."),
    ("I saw Priya’s Good dog.", "I saw {NAME} Good dog."),
    ("I saw James' Best friend.", "I saw {NAME}' Best friend."),
    ("I saw Priya LONG.", "I saw {NAME} LONG."),
    ("I saw PRIYA Long.", "I saw {NAME} Long."),
    ("The Laughter Way is fun.", "The {NAME} Way is fun."),
    ("I saw Priya Good https://a.co today.", "I saw {NAME} https://a.co today."),
])
def test_an_everyday_word_is_a_surname_after_a_name_or_a_title(
    text: str, expected: str,
) -> None:
    assert mask_candidates(text, given_name=_known_first)[0] == expected


@pytest.mark.parametrize("text, expected", [
    ("I like Jackson Day.", "I like Jackson Day."),
    ("We go to Jackson High.", "We go to Jackson High."),
    ("We go to Springfield High.", "We go to {LOCATION} High."),
    ("I told Jackson High.", "I told {NAME}."),
    ("I sat near Jackson Young.", "I sat near {NAME}."),
    ("I met Coach High.", "I met {NAME}."),
])
def test_a_famous_or_settled_head_gives_back_a_place_word(text: str, expected: str) -> None:
    famous = {"jackson", "jackson day", "coach"}
    assert mask_candidates(
        text, notable=lambda n: n.lower() in famous, given_name=_known_first,
        settlement=lambda n: n.lower() == "springfield",
    )[0] == expected


@pytest.mark.parametrize("text,masked", [
    ("I want to be a Coach. Long days are normal.", "I want to be a {NAME} Long days are normal."),
    ("We talked to the Officer. Her car was blue.", "We talked to the {NAME} Her car was blue."),
    ("I went to see the Dr. He was nice.", "I went to see the Dr. He was nice."),
    ("I asked the Dr. Will you come?", "I asked the Dr. Will you come?"),
    ("I saw Dr. Long and Mr. Will and Mx. Best.", "I saw {NAME} and {NAME} and {NAME}."),
    ("I emailed Deshawn March 3 about it.", "I emailed {NAME} March 3 about it."),
    ("I saw Deshawn May 12th.", "I saw {NAME} May 12th."),
    ("I saw Deshawn March on Friday.", "I saw {NAME} on Friday."),
    ("I asked Deshawn He's coming.", "I asked {NAME} He's coming."),
    ("He is a Dr. Young people trust him.", "He is a Dr. Young people trust him."),
    ("I saw the Prof. He was nice.", "I saw the {NAME} He was nice."),
    ("We met the Capt. So we left.", "We met the {NAME} So we left."),
    ("He is on Maple Dr. Back then it was new.", "He is on {NAME} Dr. Back then it was new."),
    ("Yesterday Dr. Long came.", "Yesterday {NAME} came."),
    ("Dr. Will Smith and Dr. An Tran came.", "{NAME} and {NAME} came."),
    ("We saw my Dr. He Zhang today.", "We saw my {NAME} today."),
    ("I saw the Rev. Long today.", "I saw the {NAME} today."),
    ("I saw Deshawn March, 2024.", "I saw {NAME} March, 2024."),
    ("I saw Deshawn May, 12, on Friday.", "I saw {NAME}, 12, on Friday."),
    ("the dr. may let us in and my dr. call was short.",
     "the dr. may let us in and my dr. call was short."),
    ("we like dr. long and mr. best.", "we like {NAME} and {NAME}."),
    ("I sat near JD Long.", "I sat near {NAME}."),
    ("I asked Deshawn He’s coming.", "I asked {NAME} He’s coming."),
])
def test_a_sentence_end_a_date_or_a_contraction_ends_the_name(text: str, masked: str) -> None:
    redacted = build_redactor_if_enabled("guard-native").redact_inbound(text).text
    assert re.sub(r"_\d+", "", redacted) == masked


def test_a_kept_name_with_an_everyday_ending_is_kept_whole() -> None:
    from vicary.sources import SourceAllowlist

    text = "I like Priya Young and Jackson High."
    keep = {"Priya Young", "Jackson"}
    assert mask_candidates(text, given_name=_known_first, keep=keep)[0] == text
    sources = SourceAllowlist(["Priya Young", "Jackson"])
    assert mask_candidates(text, given_name=_known_first, sources=sources)[0] == text
    text = "We go to Akron High."
    assert mask_candidates(text, given_name=_known_first, settlement=lambda n: n == "Akron",
                           keep={"Akron High"})[0] == text


def test_a_settlement_beats_the_landmark_suffix() -> None:
    """The redact-wins row, and the regression test for a real leak.

    "Allen Park" is a Michigan town of ~28,000 people whose name ends in a
    landmark suffix. Until 2026-08-11 the suffix guess outranked the settlement
    lookup and the span was kept, so a student's hometown leaked whenever it was
    named after a park, lake, valley or falls — 383 real settlements in the
    shipped tier. A guess must not beat a lookup when the guess keeps.
    """
    masked, n = mask_candidates(
        "We moved to Allen Park last summer.",
        settlement=lambda name: name == "Allen Park",
    )
    assert masked == "We moved to {LOCATION} last summer.", masked
    assert n == 1


def test_a_span_carries_every_tag_its_evidence_supports() -> None:
    """Tags are multi-label; the table, not the tag set, does the choosing."""
    settlement = {"Allen Park", "Falls Church"}.__contains__

    assert classify_tags(["Allen", "Park"], settlement) == frozenset(
        {"PERSON", "LOCATION", "LANDMARK"}
    )
    assert classify_tags(["Falls", "Church"], settlement) == frozenset(
        {"PERSON", "ORGANIZATION", "LOCATION"}
    )
    assert classify_tags(["Lincoln", "Memorial"], settlement) == frozenset(
        {"PERSON", "LANDMARK"}
    )
    # PERSON is unconditional, which is what makes the table total.
    assert classify_tags(["Terrence", "Okonkwo"], settlement) == frozenset(
        {"PERSON"}
    )
    # A bare category noun is a surname far more often than a place.
    assert classify_tags(["Park"], settlement) == frozenset({"PERSON"})


def test_the_precedence_table_is_total_and_ordered() -> None:
    """Every tag has exactly one row, and the order is the one we argued for."""
    assert [row.tag for row in _PRECEDENCE] == [
        "LOCATION", "ORGANIZATION", "LANDMARK", "PERSON",
    ]
    # The last row matches unconditionally, so no span reaches the end unresolved.
    assert _PRECEDENCE[-1].tag == "PERSON"
    # Exactly one row keeps. If a second one ever does, the argument in
    # :data:`_PRECEDENCE` about redact-wins needs rewriting, not extending.
    assert [row.tag for row in _PRECEDENCE if not row.mask] == ["LANDMARK"]
    # A keeping row has no placeholder; a masking one always does.
    for row in _PRECEDENCE:
        assert (row.kind is None) is (not row.mask), row


# ---------------------------------------------------------------------------
# The sentence-initial corroboration guard
#
# These pin the same answers `typescript/test/candidates.test.ts` pins, recorded
# by running both implementations over one corpus and diffing rather than by
# reading either source. They live here as well as there because the guard was
# extracted from a closure inside `find_candidates` and was previously reachable
# only through it — a rule with no direct test is a rule whose port has nothing
# to check itself against.
#
# ~98% precise on real prose: 133 occurrences over 101 distinct spans suppressed,
# 99 of the 101 correctly. NOT the defect and not to be "fixed" — the tier
# feeding it was, and that was addressed in 0.1.0 by adding SSA births.
# ---------------------------------------------------------------------------

#: The stand-in given-name tier the probe used.
_PROBE_GIVEN = frozenset({"terrence", "marisol", "sadie", "deshawn", "cade"})


def _is_given(name: str) -> bool:
    return name in _PROBE_GIVEN


def _channels(text: str) -> tuple[frozenset[int], tuple, tuple, frozenset[str]]:
    starts = _sentence_starts(text)
    emphasis = _emphasis_spans(text)
    headings = _heading_spans(text)
    return starts, emphasis, headings, _mid_sentence_capitals(
        text, starts, headings
    )


def test_an_unevidenced_sentence_initial_capital_is_suppressed() -> None:
    """The whole purpose: orthography put that capital there, not the writer."""
    text = "Words like 'Terrence' stand out in that chapter."
    starts, emphasis, headings, written = _channels(text)
    assert written == frozenset()
    assert suppressed_as_an_unevidenced_capital(
        ["Words"], 0, starts, emphasis, headings, written, _is_given
    )


def test_both_channels_see_the_same_stripped_token() -> None:
    """Including the closing quote the candidate pattern hands over.

    `'` is a name character so "words like 'Terrence'" arrives as `Terrence'`.
    Stripping `.,'’` on both channels is what lets the tier recognise it.
    """
    text = "Words like 'Terrence' stand out in that chapter."
    starts, emphasis, headings, written = _channels(text)
    assert corroborated(["Terrence'"], written, _is_given)
    assert not suppressed_as_an_unevidenced_capital(
        ["Terrence'"], 12, starts, emphasis, headings, written, _is_given
    )


def test_the_documents_own_capital_vouches_for_a_later_sentence_start() -> None:
    """Channel one, with no tier involvement."""
    text = "I saw Cade at lunch. Cade never sits with anyone else."
    starts, emphasis, headings, written = _channels(text)
    assert written == frozenset({"cade"})
    assert _capital_is_the_only_evidence(["Cade"], 21, starts, emphasis, headings)
    assert not suppressed_as_an_unevidenced_capital(
        ["Cade"], 21, starts, emphasis, headings, written, _is_given
    )


def test_the_given_name_tier_vouches_on_its_own() -> None:
    """Channel two, with no capital to read."""
    text = "Sadie came over. Later Johnson called. Nobody answered him."
    starts, emphasis, headings, written = _channels(text)
    assert written == frozenset({"johnson"})
    assert not suppressed_as_an_unevidenced_capital(
        ["Sadie"], 0, starts, emphasis, headings, written, _is_given
    )


def test_any_token_corroborates_not_just_the_first() -> None:
    """A heading span leads with an honorific, so "Brother" is not the answer."""
    text = "\n\nMy Brother Terrence Okonkwo\n\nHe taught me how to ride a bike.\n"
    starts, emphasis, headings, written = _channels(text)
    run = ["Brother", "Terrence", "Okonkwo"]
    assert _capital_is_the_only_evidence(run, 5, starts, emphasis, headings)
    assert not corroborated(["Brother"], written, _is_given)
    assert corroborated(run, written, _is_given)
    assert not suppressed_as_an_unevidenced_capital(
        run, 5, starts, emphasis, headings, written, _is_given
    )


def test_an_emphasis_shout_cannot_corroborate_itself() -> None:
    """An entirely upper-case token is excluded from the capital channel."""
    text = "And then *SLAM* the door shut behind us."
    starts, emphasis, headings, written = _channels(text)
    assert written == frozenset()
    assert suppressed_as_an_unevidenced_capital(
        ["SLAM"], 10, starts, emphasis, headings, written, _is_given
    )


def test_a_mid_sentence_multi_token_span_never_reaches_the_guard() -> None:
    """The shape is the evidence, so the channels are not consulted at all."""
    text = "I asked Marisol Ybarra what she thought about the ending."
    starts, emphasis, headings, written = _channels(text)
    assert not _capital_is_the_only_evidence(
        ["Marisol", "Ybarra"], 8, starts, emphasis, headings
    )
    assert not suppressed_as_an_unevidenced_capital(
        ["Marisol", "Ybarra"], 8, starts, emphasis, headings, written,
        lambda name: False,
    )


def test_no_tokens_corroborate_nothing() -> None:
    assert not corroborated([], frozenset({"terrence"}), _is_given)


def test_the_documents_own_capital_vouches_for_its_own_possessive() -> None:
    """"Terrence's" at a sentence start, corroborated by "Terrence" elsewhere.

    Added 2026-08-11 on Blake's call. The writer capitalised "Terrence"
    mid-sentence, which is testimony about the name; the `'s` is not part of the
    name. Before the fold, channel one could not vouch for its own possessive, so
    the span was suppressed and the name shipped — and only the gazetteer's own
    possessive folding in ``is_common_given_name`` was hiding it, through the
    *other* channel. Nothing moved on the shipped arm; this closes the case for a
    host whose given-name oracle does not fold.
    """
    text = "I saw Terrence at lunch. Terrence's brother stayed home that day."
    starts, emphasis, headings, written = _channels(text)
    assert written == frozenset({"terrence"})

    def no_oracle(name: str) -> bool:
        return False

    assert corroborated(["Terrence's"], written, no_oracle)
    assert not suppressed_as_an_unevidenced_capital(
        ["Terrence's"], 25, starts, emphasis, headings, written, no_oracle
    )


def test_the_possessive_fold_takes_one_tail_and_only_a_real_one() -> None:
    """It cannot invent corroboration for a word that has no clitic."""
    written = frozenset({"terrence"})

    def no_oracle(name: str) -> bool:
        return False

    # "Words" has no tail to remove, so the fold is a no-op and it stays
    # uncorroborated — the guard's whole purpose survives the change.
    assert not corroborated(["Words"], written, no_oracle)
    assert not corroborated(["Terrences"], written, no_oracle)


# ---------------------------------------------------------------------------
# The mid-sentence corroboration arm — built, measured, and OFF because of what
# the measurement found. See `suppressed_as_a_stray_mid_sentence_capital`.
# ---------------------------------------------------------------------------


def _spans(text: str, **kwargs) -> set[str]:
    from vicary import gazetteer

    return {c.text for c in nc.find_candidates(
        text, given_name=gazetteer.is_common_given_name, **kwargs)}


def test_the_mid_sentence_arm_is_on_and_both_entry_points_agree() -> None:
    """The default IS the shipped behaviour, and the two doors must not differ.

    Pinned as a test rather than left to the signature because the two entry
    points each carry their own default, and a change to one of them is a change
    to masked output for every host that never heard of this flag. It shipped off
    through 0.2.9 and on from 0.2.10, when the lexicon split closed the leak —
    either way the assertion is that the flag has one value, not two.
    """
    import inspect

    for fn in (nc.find_candidates, nc.mask_candidates):
        assert inspect.signature(fn).parameters[
            "mid_sentence_corroboration"].default is True


def test_a_stray_capital_on_a_stop_word_is_what_the_gate_reads() -> None:
    """A capital on a word that cannot be a name is the only unambiguous tell."""
    assert nc.capitalises_ordinary_words(
        "i went to the Store with my friend and Then we left.")
    assert not nc.capitalises_ordinary_words(
        "I went to the store with my friend and then we left.")


def test_the_arm_suppresses_a_lone_mid_sentence_capital_no_tier_knows() -> None:
    """What the arm is for: a capital the writer chose, in a document whose
    capitals have already been shown to mean nothing."""
    text = ("i like to build Things at home and Then i show my class. "
            "we went to the Nantahala last summer.")
    assert "Nantahala" in _spans(text, mid_sentence_corroboration=False)
    assert "Nantahala" not in _spans(text, mid_sentence_corroboration=True)


def test_a_name_no_tier_knows_is_the_failure_mode() -> None:
    """The equity exposure, stated as a test rather than a caveat.

    Three of the 18 true catches this arm leaves intact on the NWP corpus —
    `Amy`, `Barry`, `Whitney` — survive on the given-name tier and nothing else.
    Given-name coverage is systematically thinner for less common and non-Anglo
    names, so a surname mentioned once mid-sentence is the population this arm
    is most likely to leak, and it is not a random sample of children.
    """
    text = ("i went outside and Then it rained. "
            "we all waited for Okonkwo by the door.")
    assert "Okonkwo" in _spans(text, mid_sentence_corroboration=False)
    assert "Okonkwo" not in _spans(text, mid_sentence_corroboration=True)
    # A relation in the local context is the channel that saves the same name,
    # and it is the only one that does not need a tier to have heard of it.
    related = ("i went outside and Then it rained. "
               "my friend Okonkwo came over that day.")
    assert "Okonkwo" in _spans(related, mid_sentence_corroboration=True)


def test_a_month_is_a_stop_word_and_no_longer_evidence_about_the_writer() -> None:
    """The leak that kept this arm switched off, now closed at the lexicon.

    The stoplist carries months, weekdays, holidays, languages, nationalities
    and religions on purpose — they are proper nouns that identify nobody, and
    `English` was being masked in an English-language learner's essay about
    learning English. Every one of them is *correctly* capitalised, so a
    document writing "in July" used to trip `capitalises_ordinary_words` while
    having shown nothing at all about its writer, and `Alvarez` shipped: all-span
    recall 50/50 -> 49/50 on vicary's own fixture, with held-out recall at 100%
    throughout. The ship gate the arm was written against could not see it.

    The fix is a split, not a threshold: the signal reads
    `stop_words_never_capitalised` and the veto reads both halves. Word for word
    the veto is what it was, which is why nothing else in this file moved.
    """
    text = "We stayed with the Alvarez family in July."
    assert "Alvarez" in _spans(text)
    assert "Alvarez" in _spans(text, mid_sentence_corroboration=True)
    # Neither `July` nor `family` is testimony now. `family` matters as much as
    # the month: it fired on real papers where the capital belonged to a proper
    # name the writer got right.
    assert not capitalises_ordinary_words(text)


def test_a_capital_english_never_puts_there_is_still_evidence() -> None:
    """The narrowing must not have emptied the signal.

    The line between the two lexicons is orthographic rather than thematic: a
    capital on a function word, a verb or an adverb is a mistake, and a capital
    on a noun, an adjective or a month is a construction English supports. So
    the same sentence that keeps `Alvarez` above loses it once the writer has
    capitalised something no proper name could contain.
    """
    text = ("i stayed with the Alvarez family in July And it rained. "
            "we drove home Because it was late.")
    assert capitalises_ordinary_words(text)
    assert "Alvarez" in _spans(text, mid_sentence_corroboration=False)
    assert "Alvarez" not in _spans(text)


def test_the_two_lexicons_partition_the_stoplist() -> None:
    """Disjoint, and their union is the veto. Both halves of that matter.

    Overlap would put a word English capitalises back into the signal, which is
    the defect this split exists to close — `am` sat on two authored lines and
    was removed from one for exactly that reason. A gap would silently narrow
    the *veto*, which makes the redactor more aggressive: it looks privacy-safe,
    corrupts prose, and passes any check that only asks whether something was
    masked.
    """
    from vicary.name_candidates import _NEVER_CAPITALISED, _SOMETIMES_CAPITALISED

    assert not (_NEVER_CAPITALISED & _SOMETIMES_CAPITALISED)
    assert _NEVER_CAPITALISED | _SOMETIMES_CAPITALISED == _STOP_WORDS
    assert len(_STOP_WORDS) == 845
    # Spot-checks on the line itself, at the three shapes it has to get right.
    for orthographic in ("july", "friday", "mrs", "americans", "school", "dad"):
        assert orthographic in _SOMETIMES_CAPITALISED
        assert not _is_never_capitalised(orthographic)
    for mistake in ("because", "she", "came", "and", "just"):
        assert mistake in _NEVER_CAPITALISED
        assert _is_never_capitalised(mistake)
    # Folded the same way `_is_stop` folds, or the two lookups disagree on a
    # possessive and only one of them is consulted for the signal.
    assert _is_never_capitalised("She's")


# ---------------------------------------------------------------------------
# The writer's own lower case, and the capital inside a word
# ---------------------------------------------------------------------------

def test_a_word_the_writer_also_writes_lower_case_is_not_a_name() -> None:
    """The document's own testimony against its own capital.

    `_mid_sentence_capitals` reads a capital the writer chose as evidence a word
    is a name. This is the mirror: the writer also wrote the same letters as a
    word, so the capital is not testimony about anything.
    """
    text = ("Last year my class went to Chicago with Mrs Delgado. "
            "We ran out of space in the old classroom back then. "
            "Now we have Space for everyone to sit down.")
    assert "Space" in _spans(text, case_variance=False)
    assert "Space" not in _spans(text, case_variance=True)


def test_the_given_name_tier_still_rescues_a_word_written_lower_case() -> None:
    """The named failure mode, and the channel that closes it.

    A writer who also writes their friend's name in lower case is exactly what
    this rule could leak, so the given-name tier vetoes the veto — the same
    rescue :func:`corroborated` gives, for the same reason.
    """
    text = ("i asked bill about the trip and he said yes. "
            "we saw Bill again at the corner that night.")
    assert "Bill" in _spans(text, case_variance=True)
    # `Summer` is the same shape and the same rescue — which is why it is still
    # a false positive on the NWP corpus after this arm ships, and why the
    # post-hoc arm's 7 recovered spans became 3 live.
    seasonal = ("My favorite season is summer because of the pool. "
                "we go swimming every Summer at the lake.")
    assert "Summer" in _spans(seasonal, case_variance=True)


def test_case_variance_is_silent_where_a_missing_capital_means_nothing() -> None:
    """A writer who drops capitals has not testified by dropping one.

    The rule reads an ABSENCE of a capital as evidence, which
    :class:`CapitalisationHabit` says in as many words is unsound for a
    ``LOWERCASE`` or ``SILENT`` document. Without the habit gate the single
    capital such a writer did manage is the one thing this suppresses.
    """
    text = ("i went to okonkwo house yesterday. we played outside all day. "
            "then Okonkwo mom drove me home again.")
    assert nc.capitalisation_habit(text) is nc.CapitalisationHabit.LOWERCASE
    assert "Okonkwo" in _spans(text, case_variance=True)


def test_case_variance_reads_equality_and_not_similarity() -> None:
    """No fold, no edit distance, no stem — which is what keeps it free.

    A rule that matched "summers" against "Summer" would be importing a
    collision it cannot see, and the whole argument for this arm is that its
    evidence comes from the writer rather than from a list.
    """
    text = ("We had two summers at the lake before that. "
            "Every Summer we drive out there.")
    assert "Summer" in _spans(text, case_variance=True)


@pytest.mark.parametrize("word", ["ChoaCh", "PoSitive", "grandParints",
                                  "surPise", "dePenDs"])
def test_an_interior_capital_is_orthographic_noise(word: str) -> None:
    assert nc.has_interior_capital(word)


@pytest.mark.parametrize("word", ["BILL", "PRINCIPLES", "O'Brien", "Jean-Luc",
                                  "McDonald", "MacArthur", "DeShawn",
                                  "DiCaprio", "LaGrange", "VanHalen", "T",
                                  "Terrence", "summer"])
def test_a_name_shape_is_not_an_interior_capital(word: str) -> None:
    """Every exemption is a real name shape, not a hedge. See the docstring.

    `dePenDs` is the price of the particle exemption being one capital wide
    rather than unlimited, and it is asserted in the sibling test above.
    """
    assert not nc.has_interior_capital(word)


def test_the_ordinary_words_gate_has_a_second_channel_needing_no_list() -> None:
    """A capital inside a word is not a shape English produces under any rule.

    The curated channel can only speak about words someone thought to curate.
    Measured on the 56-paper NWP corpus the two channels overlap on 7 papers and
    the interior channel reaches 5 that the list cannot.
    """
    listless = "We read about the INternet in class and it was fun to learn."
    assert not any(nc._is_never_capitalised(m.group(1))
                   for m in nc._MID_SENTENCE_CAP.finditer(listless))
    assert nc.capitalises_ordinary_words(listless)


def test_the_interior_channel_counts_headings_and_says_why() -> None:
    """The one place a heading is not discounted, and the reason it is not.

    Title case capitalises every word in a heading, which is why a heading's
    capitals are orthographic everywhere else. Title case does not put a capital
    in the MIDDLE of a word, so that argument does not transfer — and excluding
    headings costs 2 of the 14 papers this fires on in the NWP corpus.
    """
    text = "SPecial Horses\n\nThe horses ran across the field and we watched."
    headings = nc._heading_spans(text)
    assert headings
    assert nc.capitalises_ordinary_words(text, headings)


@pytest.mark.parametrize("text", [
    "'ChoaCh' is what the sign said.",
    "-ChoaCh- is what the sign said.",
    "The sign said ChoaCh.",
    "We read about the ABc in class.",
    "It was a dePenDs kind of day.",
    "SPecial",
    "The word BILLo was on the board.",
])
def test_the_interior_channel_reads_the_document_the_word_scan_would_have(
    text: str,
) -> None:
    """The prefilter is a filter, never a second opinion.

    :func:`_capitalises_inside_a_word` no longer looks at every word token — it
    looks at :data:`_INTERIOR_CAP_HINT` and walks out from each hit to the word
    carrying it. The hint is a necessary condition for
    :func:`has_interior_capital`, so the answer is unchanged; this pins that
    against the shapes where a narrower scan could plausibly have started or
    stopped in the wrong place. A word sitting against an apostrophe or a hyphen
    is the one that matters — both characters are in :data:`_WORD_TOKEN`'s
    continuation class, so a word-boundary assertion would have skipped the
    token entirely, and ``'ChoaCh'`` hints at its own FIRST letter before it
    hints at the interior one.
    """
    expected = any(nc.has_interior_capital(m.group(0))
                   for m in nc._WORD_TOKEN.finditer(text))
    assert nc._capitalises_inside_a_word(text) is expected


# ---------------------------------------------------------------------------
# The corroboration-only given-name floor
# ---------------------------------------------------------------------------


def test_the_corroboration_floor_is_read_only_when_it_is_supplied() -> None:
    """Absent, the rule reads the generation oracle and nothing changes.

    This is the compatibility half of the dial, and it is the half a host
    depends on: a caller passing its own set-membership function must get the
    behaviour it got before the argument existed.
    """
    text = "Treyce came over after school."
    starts, emphasis, headings, written = _channels(text)
    run = ["Treyce"]
    assert _capital_is_the_only_evidence(run, 0, starts, emphasis, headings)
    # Generation floor alone: no channel vouches, so the span is suppressed.
    assert not corroborated(run, written, lambda name: False)
    assert suppressed_as_an_unevidenced_capital(
        run, 0, starts, emphasis, headings, written, lambda name: False
    )
    # Explicit None is the same as not passing it at all.
    assert not corroborated(run, written, lambda name: False, None)


def test_the_corroboration_floor_rescues_a_sentence_initial_capital() -> None:
    """The whole point: a wider tier, read ONLY as a second signal.

    `Treyce` carries 315 SSA births — under the 1,800 generation floor and over
    the 200 corroboration floor. With the second oracle supplied the span
    survives; with only the first it does not.
    """
    text = "Treyce came over after school."
    starts, emphasis, headings, written = _channels(text)
    run = ["Treyce"]
    wider = {"treyce"}.__contains__
    assert corroborated(run, written, lambda name: False, wider)
    assert not suppressed_as_an_unevidenced_capital(
        run, 0, starts, emphasis, headings, written, lambda name: False, wider
    )


def test_the_corroboration_floor_does_not_move_generation() -> None:
    """Two floors, and the lower one must NOT create candidates.

    The 1,800 knee was measured against generation, where a hit invents a span
    out of lower-case prose. If the wider tier leaked into that role it would be
    spending the knee's budget, and the over-fire measurement behind the
    corroboration floor would not describe what shipped.
    """
    from vicary.name_candidates import find_candidates

    text = "then treyce came over after school."
    generation_only = {"terrence", "deshawn"}.__contains__
    found = find_candidates(
        text,
        given_name=generation_only,
        given_name_corroboration={"treyce"}.__contains__,
    )
    assert [c.text for c in found] == []


def test_the_shipped_corroboration_tier_is_strictly_wider() -> None:
    """The union is what makes "never narrower" structural rather than checked.

    The asset stores the INCREMENT, so a reader that returned the increment
    alone would answer False for every name above the generation floor — a
    regression no recall gate would see, because those names are still reached
    by the generation channel.
    """
    from vicary import gazetteer

    index = gazetteer.load()
    assert index.given & index.given_corroboration == frozenset()
    assert index.vouches_for_a_given_name_in_corroboration("Treyce")
    assert not index.is_common_given_name("Treyce")
    # Above BOTH floors: the two answers agree.
    assert index.is_common_given_name("Deshawn")
    assert index.vouches_for_a_given_name_in_corroboration("Deshawn")
    # Below BOTH floors — the ordinary word that bounds the free window.
    assert not index.vouches_for_a_given_name_in_corroboration("Imagine")


# ---------------------------------------------------------------------------
# Stop words spelled by ear
#
# Young writers, and young Spanish-L1 writers most of all, spell the
# closed-class words by ear. Several of those spellings are also given names the
# tier knows, so the shipped redactor turned "dey sai ai smel" into "dey
# {NAME_2} smel" and "so ai dont get mai clos dirtier" into "so ai dont get
# {NAME_1} dirtier" — removing the content words a downstream reader needed, at
# 3.05 placeholders per child ``ell_es`` essay against 0.86 for the
# standard-English twin. The two passages are verbatim from that set.
# ---------------------------------------------------------------------------

PHONETIC_SMELL = (
    "one dai i rodi de bus to la escuela and de kids big start japping at mi. "
    "dey sai ai smel veri bad and mi clos is stinki. ai no sai notin bacause ai "
    "is sad in mi corazon.\n\n"
    "at nait ai take bath but de tub is beri dirty and no have sop most of time. "
    "De ticher sai she talk to dem but dey still bisper. Ai only wanna fit."
)

PHONETIC_CLOTHES = (
    "i dont laik it wen kids en de skool sai ai smel dey sai it en a min vois an "
    "ai shood play wid mai toys insted so ai dont get mai clos dirtier kos ai dont "
    "get nu wans an mi favrit shert is rip en de sleev."
)


@pytest.fixture(scope="module")
def redact_local():
    redactor = build_redactor_if_enabled("guard-native", identity=None)
    return lambda text: redactor.redact_inbound(text).text


def test_the_reported_smell_passage_keeps_its_words(redact_local) -> None:
    out = redact_local(PHONETIC_SMELL)
    assert "dey sai ai smel veri bad" in out
    assert "{NAME" not in out


def test_the_reported_clothes_passage_keeps_its_words(redact_local) -> None:
    out = redact_local(PHONETIC_CLOTHES)
    assert "sai ai smel" in out
    assert "so ai dont get mai clos dirtier" in out
    assert "wid mai toys insted" in out
    assert "mi favrit shert" in out
    assert "{NAME" not in out


def test_a_name_beside_the_phonetic_words_is_still_masked(redact_local) -> None:
    # The register switches the SPELLINGS off as names, nothing else.
    out = redact_local("yestedei jeni sai mi hair is greasi and dey sai ai smel. "
                 "Terrence Okonkwo sai no.")
    assert "jeni" not in out
    assert "Terrence" not in out and "Okonkwo" not in out


def test_one_spelling_alone_is_not_a_register(redact_local) -> None:
    # A friend called Mai, written in lower case, in otherwise standard prose:
    # one distinct spelling is a coincidence, so the route behaves as before.
    text = ("after school i went to the park with mai nguyen and her brother. "
            "we played til dark.")
    assert nc.phonetic_function_words(text) == frozenset()
    assert "nguyen" not in redact_local(text)


def test_a_mid_sentence_capital_is_testimony_that_wins() -> None:
    text = "dey sai ai can play wit Mai. Mai is nice an mai mom laik her."
    assert nc.phonetic_function_words(text, frozenset({"mai"})) == frozenset(
        {"dey", "sai", "ai"}
    )


def test_the_writer_must_write_the_spelling_in_lower_case() -> None:
    # "Mai" at a sentence start in a register document, never written in lower
    # case: no testimony that it is a word to this writer, so not a stop.
    text = "Mai is mi friend. dey sai she is nice."
    assert "mai" not in nc.phonetic_function_words(text)


def test_a_phonetic_spelling_does_not_seed_a_lowercase_span() -> None:
    given = {"sai", "mai", "jeni"}.__contains__
    text = "dey sai ai smel an mai clos is dirti"
    assert find_candidates(text, given_name=given) == []


def test_a_phonetic_spelling_is_trimmed_from_a_sentence_initial_capital() -> None:
    given = {"ai", "mi", "de"}.__contains__
    text = "dey sai ai cry an mi mama sai de bus. Ai cry. Mi mama sai no. De bus is late."
    assert find_candidates(text, given_name=given) == []


def test_without_the_register_the_capital_still_proposes() -> None:
    given = {"ai"}.__contains__
    text = "We met at the park. Ai said hello to everyone."
    assert [c.text for c in find_candidates(text, given_name=given)] == ["Ai"]


def test_a_particle_inside_a_name_survives_the_register() -> None:
    given = {"maria"}.__contains__
    text = "dey sai ai can go. Yesterday Maria de Cruz came."
    assert "Maria de Cruz" in [
        c.text for c in find_candidates(text, given_name=given)
    ]


def test_the_no_oracle_arm_is_unchanged() -> None:
    # The register only withdraws what the tier proposed or vouched for, so a
    # host that passes no given-name list gets exactly what it got before.
    text = "dey sai it. Ai cry."
    assert [c.text for c in find_candidates(text)] == ["Ai"]


def test_every_phonetic_spelling_targets_a_stop_word() -> None:
    # The rule is "a spelling of a stop word is a stop word". A target that is
    # not on the stoplist would make this a list of words someone saw masked.
    off = {w: t for w, t in nc._PHONETIC_FUNCTION_WORDS.items()
           if not nc._is_stop(t)}
    assert off == {}
    # ...and a spelling already on the stoplist needs no entry here.
    assert not set(nc._PHONETIC_FUNCTION_WORDS) & _STOP_WORDS


def test_the_list_is_sorted_and_the_floor_is_two() -> None:
    assert list(nc._PHONETIC_FUNCTION_WORDS) == sorted(nc._PHONETIC_FUNCTION_WORDS)
    assert nc._PHONETIC_REGISTER_MIN == 2


# A lone capital that is a label or a letter (row 277: 8 of the 39 placeholders
# a host's guard removed from 696 generated replies were these).
@pytest.mark.parametrize("text, word", [
    ("Look at the text message in E9 and fix it.", "E"),
    ("you wrote 'Christmas' with a capital C.", "C"),
    ("starts with a big M.", "M"),
    ("the letter 'B' is", "B"),
])
def test_a_lone_letter_that_is_a_label_or_a_letter_is_not_a_name(text, word):
    start = text.rindex(word)
    assert nc.is_a_letter_not_a_name(text, start, start + 1)


@pytest.mark.parametrize("text, word", [
    ("Ask Mr. B about it.", "B"),
    ("my friend J said so", "J"),
    ("tell Jake2009 too", "Jake"),
])
def test_an_initial_or_a_handle_stays_a_candidate(text, word):
    start = text.index(word)
    assert not nc.is_a_letter_not_a_name(text, start, start + len(word))


def test_question_words_after_a_colon_are_not_masked_outbound():
    red = build_redactor_if_enabled("guard-native")
    text = "You could answer: How did he beat you? Why is it better? Where do they stay?"
    assert red.redact_outbound_batch([text]).texts == [text]


# A surname written in lowercase behind a title, which neither the capitalised
# route nor the given-name-seeded lowercase route can reach.
TITLED_LOWERCASE_CASES = [
    ('I talked to mr. kowalski after class.', ['mr. kowalski']),
    ('Mr. kowalski was nice.', ['Mr. kowalski']),
    ('mrs smith gave us homework', ['mrs smith']),
    ('mr. and mrs. smith came', ['mrs. smith']),
    ('I used ms paint for it.', []),
    ('we met at 10 dr. so', []),
    ('dr. feldman read it', ['dr. feldman']),
]


@pytest.mark.parametrize("text, spans", TITLED_LOWERCASE_CASES)
def test_a_title_makes_the_lowercase_word_after_it_a_name(text, spans):
    found = nc._find_titled_lowercase_candidates(text, lambda start, end: False)
    assert [c.text for c in found] == spans


def test_a_lowercase_titled_surname_is_masked_end_to_end():
    redactor = build_redactor_if_enabled("guard-native")
    out = redactor.redact_inbound("I talked to mr. kowalski after class.")
    assert "kowalski" not in getattr(out, "text", out)


def test_mask_candidates_takes_skip_kinds_like_its_siblings():
    from vicary.name_candidates import mask_candidates

    text = "Yesterday Daniel Okafor and I walked home."
    plain, n_plain = mask_candidates(text)
    skipped, n_skipped = mask_candidates(text, skip_kinds=frozenset({"NAME"}))
    assert n_plain >= 1 and "Daniel" not in plain
    assert (skipped, n_skipped) == (text, 0)


# ---------------------------------------------------------------------------
# Mask unless vouched: a sentence-initial subject of a person verb
# ---------------------------------------------------------------------------

def _redact_lowercase(text: str) -> str:
    return build_redactor_if_enabled(
        "guard-native", names="gazetteer-lowercase", render="placeholder",
    ).redact_inbound(text).text


@pytest.mark.parametrize("text, end, leads", [
    ("Horus said, hello", 5, True),
    ("Zorvath always finishes", 7, True),
    ("Velmira quickly walked", 7, True),
    ("Velmira fly walked", 7, False),
    ("Boisterous laughs rang", 10, False),
    ("Odin\tsaid nothing", 4, True),
    ("Odin, said", 4, False),
    ("Technology changes everything", 10, False),
])
def test_leads_a_clause_reads_a_person_verb_after_the_span(text, end, leads) -> None:
    assert nc.leads_a_clause(text, end) is leads


@pytest.mark.parametrize("word, common", [
    ("Don", False), ("Bob", False), ("Will", True), ("Hope", True),
    ("Laughter", True), ("Hope's", True), ("Horus", False),
])
def test_the_lexicon_holds_ordinary_words_and_not_names(word, common) -> None:
    assert nc.is_a_common_lower_case_word(word) is common


@pytest.mark.parametrize("text, name", [
    ('We went home. Horus said, "I will go."', "Horus"),
    ("Zorvath always finishes the draft early.", "Zorvath"),
    ("Don said hello.", "Don"),
])
def test_an_unvouched_subject_of_a_person_verb_is_masked(text, name) -> None:
    assert name not in _redact_lowercase(text)


@pytest.mark.parametrize("text, kept", [
    ("Laughter played a big role in the story.", "Laughter"),
    ("Will said no.", "Will"),
    ("Gatsby walked to the dock in The Great Gatsby.", "Gatsby"),
    # The document writes the word lower case, so the capital is orthography.
    ("Frodo said hi. He liked frodo a lot.", "Frodo"),
    # Outside the rule: "waits" is not a closed-list person verb.
    ("Gatsby waits by the dock.", "Gatsby"),
])
def test_a_vouched_or_ordinary_subject_is_kept(text, kept) -> None:
    assert kept in _redact_lowercase(text)


def test_a_known_miss_an_author_subject_without_a_cue_is_masked() -> None:
    # Pinned so a change shows: "wrote" makes Homer a subject and nothing in the
    # sentence vouches for him (no cue, no title). Not a frame, because a KEEP
    # frame that misses would break the 100% KEEP-precision gate.
    assert "Homer" not in _redact_lowercase("Homer wrote the Iliad.")


# A first-person tie outweighs a notable-name keep: a comma may close the
# relation noun, and "me and X" / "X and I" is the tie itself (2026-12-18).
@pytest.mark.parametrize(("text", "name", "tied"), [
    ("My dad, Kevin Hill, is a nurse.", "Kevin Hill", True),
    ("My lab partner, John Clark, did the work.", "John Clark", True),
    ("Jennifer Brady and I walked home.", "Jennifer Brady", True),
    ("Me and Jennifer Brady stayed late.", "Jennifer Brady", True),
    ("My hero, Abraham Lincoln, freed slaves.", "Abraham Lincoln", False),
    ("Abraham Lincoln and the war changed it.", "Abraham Lincoln", False),
    ("Hawaii and Abraham Lincoln", "Abraham Lincoln", False),
])
def test_first_person_tie_survives_a_comma_and_coordination(text, name, tied):
    start = text.index(name)
    assert nc.names_someone_the_writer_knows(text, start, start + len(name)) is tied


def test_iconic_short_is_overridable_by_the_attached_tie():
    assert "iconic_short" in nc.OVERRIDABLE_TIERS
    assert "place" not in nc.OVERRIDABLE_TIERS


@pytest.mark.parametrize(("text", "found"), [
    ("My mom's maiden name was Bora.", ["Bora"]),
    ("Mom's maiden name: Bora", ["Bora"]),
    ("Her maiden name, Bora, is on the deed.", ["Bora"]),
    ("My maiden name:\nSmith", ["Smith"]),
    ("Her last name used to be Montoya.", ["Montoya"]),
    ("My last name is Ortiz Garcia.", ["Ortiz Garcia"]),
    ("Her last name was Ruiz before the wedding.", ["Ruiz"]),
    ("My abuela's maiden name was Dueñas.", ["Dueñas"]),
    ("Romeo's last name is Montague.", []),
    ("Her last name was Finch.", []),
    ("My maiden name\nwas Smith", []),
    ("Mother's maiden name - Moreno", ["Moreno"]),
    ("Mother's maiden name \u2014 Moreno", ["Moreno"]),
    ("My mom grew up with the last name Chandler.", ["Chandler"]),
    ("She was born with the family name Okafor.", ["Okafor"]),
    ("My mom kept her family name, Roberts, when she married.", ["Roberts"]),
    ("Her name before marriage was Ramos.", ["Ramos"]),
    ("Back when my mom was still Miss Prado, she taught.", ["Prado"]),
    ("My mother was born Lin and took my dad's name.", ["Lin"]),
    ("My mom was a Washington before she married my dad.", ["Washington"]),
    # Lower case: one word, and only one that is no English word.
    ("mother's maiden name - moreno", ["moreno"]),
    ("my mom's last name used to be iglesias.", ["iglesias"]),
    ("my mom was a riddle before she married my dad.", ["riddle"]),
    ("my mother's maiden name is l\u00f3pez and", ["l\u00f3pez"]),
    ("my last name is hard to spell", []),
    ("My last name is hyphenated.", []),
    ("my mom's maiden name was young.", ["young"]),
    ("Her maiden name is hard to spell.", []),
    ("her maiden name was a secret.", []),
    ("Q: Mother's maiden name?\nA: Trotsky", ["Trotsky"]),
    ("security question 2: what is your mother's maiden name?\nanswer: long", ["long"]),
    ("Q: What is your mother's maiden name?\nA: It is private.", []),
    ("the security question was what is your moms maiden name and i put macron lol", ["macron"]),
    ("it asked for her maiden name, so I typed it slowly.", []),
    ("Mom grew up as a Leopardi (that's her maiden name) on a farm.", ["Leopardi"]),
    ("mom grew up as a page (that's her maiden name) on a farm.", ["page"]),
    ("Parent/guardian's mother's name at birth: Waters (for account recovery)", ["Waters"]),
    ("mother's maiden name (for the form): Long, thanks", ["Long"]),
    ("my mom kept her maiden name cook for work", ["cook"]),
    ("my mom kept her maiden name because of her job", []),
    ("She asked about my mom's maiden name at dinner.", []),
    ("My mom used to be a Trotsky before she got married.", ["Trotsky"]),
    ("my mom was a Trotsky before she was a Smith.", ["Trotsky"]),
    ("my mom was a torres before she was a smith.", ["torres"]),
    ("my mom was a nurse before she was a teacher.", []),
    ("before she got married my mom's last name was petty.", ["petty"]),
    ("before she got married, my mom's last name was the hardest to spell.", []),
    ("Q: Mother's maiden name? A: Trotsky", ["Trotsky"]),
    ("Q: Mother's maiden name?\r\nA: Trotsky", ["Trotsky"]),
    ("Q: Mother's maiden name?\n\nA: Trotsky", ["Trotsky"]),
    ("Mother's maiden name:\nLopez", ["Lopez"]),
    ("Maiden name:\nAddress:", []),
    ("maiden name - Lopez", ["Lopez"]),
    ("her maiden name, which is Lopez, is on the form", ["Lopez"]),
    ("Okafor is her maiden name.", ["Okafor"]),
    ("a Kowalski, which is her maiden name.", ["Kowalski"]),
    ("maiden name is still Smith", ["Smith"]),
    ("maiden name is probably young", ["young"]),
    ("Honestly, her maiden name is Lopez", ["Lopez"]),
    ("In Texas, maiden name laws differ.", []),
    ("It was Tuesday (it's her maiden name day)", []),
    ("Dear (maiden name)", []),
    ("Mother's maiden name: required", []),
    ("Name at birth: Male", []),
    ("her maiden name field, so I put Mom down", []),
    ("My mom used to be a Teacher before she was a Principal", []),
    ("My mom was a Trotsky before she became a Smith.", ["Trotsky"]),
    ("My mom was a nurse before she married.", []),
    ("She was born early and then grew fast.", []),
    ("I miss texas.", []),
])
def test_cued_surnames(text, found):
    got = nc.cued_surnames(text)
    assert [c.text for c in got] == found
    assert all(text[c.start:c.end] == c.text and c.kind == "NAME" for c in got)


_GUARD = build_redactor_if_enabled("guard-native")


@pytest.mark.parametrize(("text", "word", "masked"), [
    # A salutation names who the letter is to; a role or a publication is no one.
    ("dear okonkwo,\ni hope you are well.", "okonkwo", True),
    ("hi tavita! see you soon.", "tavita", True),
    ("dear newspaper, computers are great.", "newspaper", False),
    ("dear newspaper editor, i think this.", "editor", False),
    ("dear newstimes, i really think that.", "newstimes", False),
    ("dear state legislator, you should vote.", "legislator", False),
    # A kin noun, then the name's own verb; a missing 's leaves a noun, not a name.
    ("my sister zheng is in college.", "zheng", True),
    ("my mom (aachal) works nights.", "aachal", True),
    ("the look on my mom face could never be replaced.", "face", False),
    # A peer's role, then the verb that names them.
    ("my partner for the science fair was dravid.", "dravid", True),
    ("the team captains were okafor and lindqvist.", "okafor", True),
    ("all of my friends were mirthful and talkative.", "mirthful", False),
    ("his family and friends are immigrants and how hard they worked.", "immigrants", False),
    # An opponent in a game, never the object of "a law against".
    ("i beat tavita at chess.", "tavita", True),
    ("we played against ruangsri in the final.", "ruangsri", True),
    ("i am against censorship in libraries.", "censorship", False),
    ("there was a law against airships in the city.", "airships", False),
    # A surname with its sisters or kids, read only in a mother or marriage sentence.
    ("my mom was the youngest of the okafor girls before she married.", "okafor", True),
    ("we don't want the littler kids to go home and tell their mom.", "littler", False),
])
def test_lowercase_frames_name_a_person_and_not_a_role(text, word, masked):
    out = _GUARD.redact_inbound(text).text
    assert (word not in out) is masked, out


@pytest.mark.parametrize(("text", "word", "masked"), [
    # The city right after a lowercase street, with no state or ZIP behind it.
    ("i sent a postcard to 50191 gutierrez squares, lubbock, and it took a month.",
     "lubbock", True),
    ("my address is 600 dunn junctions, new rebeccafurt and the zip is 16834.",
     "rebeccafurt", True),
    ("we live at 12 oak street, and it is nice.", "nice", False),
    # A mailing block puts the city, state and ZIP on the next line.
    ("mailing address:\n7915 richardson tunnel suite 994\nfarmermouth, mn 25089",
     "farmermouth", True),
    # A town later in the address's sentence closes its clause; a season does not name one.
    ("we lived at 233 johns river before we moved to a bigger place in bakersfield.",
     "bakersfield", True),
    ("we lived at 233 johns river before we moved to a place in south stephanie.",
     "stephanie", True),
    ("we live at 233 johns river in the summer.", "summer", False),
    # A lowercase town before its state by name needs no cue; a common word or a
    # division that is also a common word ("me", "in") is no town.
    ("the hospital where i was born is in lubbock, texas.", "lubbock", True),
    ("we drove to sioux falls, south dakota last summer.", "sioux", True),
    ("first, texas is a big state.", "first", False),
    ("the team won, ohio state lost.", "won", False),
    ("ask tavita, me and you can go.", "tavita", False),
    ("hindenburg was destroyed by fire in lakehurst, new jersey.", "lakehurst", False),
    ("in downtown new york, al smith ran for office.", "york", False),
])
def test_lowercase_city_after_an_address_or_before_its_state(text, word, masked):
    out = _GUARD.redact_inbound(text).text
    assert (word not in out) is masked, out


@pytest.mark.parametrize(("text", "masked", "kept"), [
    # One member masked as a person masks the rest: the fame keep ("Maria Martinez")
    # and the place keep ("Jordan") say nothing about a teammate.
    ("Teammates: Maya, Jordan, and Maria Martinez. We are presenting on Friday.",
     ["Maya", "Jordan", "Maria Martinez"], []),
    ("My friends Maya, Jordan and Ines came over.", ["Maya", "Jordan", "Ines"], []),
    # With no capitals anywhere in the clause, a member of uncommon words is a name.
    ("teammates: maya, jordan, and harshil wason. we are presenting on friday.",
     ["maya", "jordan", "harshil", "wason"], []),
    # A capitalised member no generator proposed says the list is not of people.
    ("Pizza, Maya, and Jordan came over.", ["Maya"], ["Pizza", "Jordan"]),
    # Common words stay, and a pair is not a list.
    ("i like pizza, tacos, and maya.", ["maya"], ["pizza", "tacos"]),
    ("we bought apples, bananas, and kiwis for maya.", ["maya"], ["apples", "bananas", "kiwis"]),
    # ASAP 12809: an unproposed lowercase member must be two words, a given name and a surname.
    ("breakfast was chocolate chip pancakes with maya, bacon, and sausage.", ["maya"],
     ["bacon", "sausage"]),
    ("Maya and Jordan came over.", ["Maya"], ["Jordan"]),
    # A comma pair is still a pair: the fame keep stands.
    ("Then Maya, and Maria Martinez, walked in, late.", ["Maya"], ["Maria Martinez"]),
    # The conjunction is matched whatever its case.
    ("Teammates: Maya, Jordan, And Maria Martinez.", ["Maya", "Jordan", "Maria Martinez"], []),
    # A writer who capitalises only "I" still writes a lowercase clause.
    ("my best friend is maya. I hung out with maya, jordan, and harshil wason.",
     ["maya", "harshil", "wason"], []),
    # A literary name the document vouches for keeps inside a list.
    ("We read The Great Gatsby. My friends Maya, Gatsby, and Ines Delgado came over.",
     ["Maya", "Ines", "Delgado"], ["Gatsby, and"]),
    # A semicolon separates members too, alone or mixed with commas.
    ("Teammates: Maya; Jordan and Maria Martinez came late.",
     ["Maya", "Jordan", "Maria Martinez"], []),
    ("My friends are Maya; Jordan and Maria Martinez.",
     ["Maya", "Jordan", "Maria Martinez"], []),
    ("Teammates: Maya, Jordan; and Maria Martinez.",
     ["Maya", "Jordan", "Maria Martinez"], []),
    ("I worked with Maya; Jordan; and Maria Martinez on Friday.",
     ["Maya", "Jordan", "Maria Martinez"], []),
    # A lone semicolon mid-clause joins two sentences, so the place keep stands.
    ("We visited Jordan; Maya and Ines came.",
     ["Maya", "Ines"], ["Jordan"]),
    # A sentence before the semicolon does not cost the comma list after it.
    ("Pizza; Maya, Jordan, and Maria Martinez came over.",
     ["Maya", "Jordan", "Maria Martinez"], ["Pizza"]),
])
def test_a_list_with_one_person_in_it_masks_its_other_members(text, masked, kept):
    out = _GUARD.redact_inbound(text).text
    assert [w for w in masked if w in out] == [], out
    assert [w for w in kept if w not in out] == [], out


def _list_text_masked(text: str, **kw) -> list[str]:
    from vicary.gazetteer import is_settlement
    from vicary.name_candidates import candidates_to_mask

    return sorted(c.text for c in candidates_to_mask(
        text, **_oracles(), settlement=is_settlement, **kw))


def test_a_list_member_the_keep_list_or_the_sources_keep_stays():
    from vicary.sources import SourceAllowlist

    text = "Teammates: Maya, Jordan, and Ines Delgado."
    assert _list_text_masked(text) == ["Ines Delgado", "Jordan", "Maya"]
    assert _list_text_masked(text, keep=frozenset({"Jordan"})) == ["Ines Delgado", "Maya"]
    sources = SourceAllowlist(["Jordan, A. (2019). The farm."])
    assert _list_text_masked(text, sources=sources) == ["Ines Delgado", "Maya"]
    # skip_kinds drops every NAME, so no list has a seed.
    assert _list_text_masked(text, skip_kinds=frozenset({"NAME"})) == []


def _cands(text: str, *words: str, kind: str = "NAME") -> list:
    from vicary.name_candidates import Candidate

    return [Candidate(w, text.index(w), text.index(w) + len(w), kind) for w in words]


def test_a_place_masked_as_a_name_seeds_no_list():
    from vicary.name_candidates import coordinated_list_members

    text = "Paris, Rome, and Jordan are lovely."
    proposed = _cands(text, "Paris", "Rome", "Jordan")
    seed = proposed[:1]
    spread = coordinated_list_members(text, seed, proposed)
    assert [c.text for c in spread] == ["Rome", "Jordan"]
    assert coordinated_list_members(
        text, seed, proposed, settlement=lambda name: name == "Paris") == []


def test_a_list_with_no_masked_person_in_it_spreads_nothing():
    from vicary.name_candidates import coordinated_list_members

    # Maya seeds, but not the list she stands outside.
    text = "We ate Pizza, Tacos, and Burgers. Maya came."
    proposed = _cands(text, "Pizza", "Tacos", "Burgers", "Maya")
    assert coordinated_list_members(text, proposed[3:], proposed) == []


def test_a_list_member_already_masked_is_not_added_again():
    from vicary.name_candidates import coordinated_list_members

    text = "Teammates: Maya, Jordan, and Ines."
    proposed = _cands(text, "Maya", "Jordan", "Ines")
    assert [c.text for c in coordinated_list_members(text, proposed[:2], proposed)] == ["Ines"]


def test_a_long_comma_run_is_read_in_linear_time():
    import time

    from vicary.name_candidates import coordinated_list_members

    # 5,000 commas took about 8 s when each failed run restarted one segment on.
    text = "My friend Maya, " + ", ".join(["Apple"] * 5000) + "."
    started = time.perf_counter()
    coordinated_list_members(text, _cands(text, "Maya"), _cands(text, "Maya"))
    assert time.perf_counter() - started < 1.0


def _inverted_name_cases():
    from vicary import lexicon

    path = Path(__file__).parents[2] / "conformance" / "inverted_names.json"
    for group in json.loads(path.read_text(encoding="utf-8"))["groups"]:
        for case in group["cases"]:
            each = case.get("each", [""])
            for word in sorted(lexicon.load(each)) if isinstance(each, str) else each:
                yield (case["text"].replace("{}", word),
                       *([w.replace("{}", word) for w in case[k]] for k in ("masked", "kept")))


@pytest.mark.parametrize(("text", "masked", "kept"), list(_inverted_name_cases()))
def test_an_inverted_name_with_one_half_masked_masks_the_other(text, masked, kept):
    out = _GUARD.redact_inbound(text).text
    assert [w for w in masked if w in out] == [], out
    assert [w for w in kept if w not in out] == [], out


def test_an_inverted_half_the_keep_list_or_the_sources_keep_stays():
    from vicary.sources import SourceAllowlist

    text = "My partner is Lincoln, Kevin."
    assert _list_text_masked(text) == ["Kevin", "Lincoln"]
    assert _list_text_masked(text, keep=frozenset({"Lincoln"})) == ["Kevin"]
    assert _list_text_masked(text, keep=frozenset({"Kevin Lincoln"})) == ["Kevin"]
    sources = SourceAllowlist(["Lincoln, A. (2019). The farm."])
    assert _list_text_masked(text, sources=sources) == ["Kevin"]
    assert _list_text_masked(text, skip_kinds=frozenset({"NAME"})) == []


def test_an_inverted_half_needs_a_masked_person_or_place_beside_it():
    from vicary.name_candidates import inverted_name_halves

    text = "I got paired with Zedd, Kevin for the fair."
    given = {"kevin"}.__contains__
    seed = _cands(text, "Kevin")
    assert [c.text for c in inverted_name_halves(text, seed, seed, given_name=given)] == ["Zedd"]
    # A place masked as a surname still seeds after "with"; another kind of mask does not.
    for kind, spread in (("LOCATION", ["Kevin"]), ("ORGANIZATION", [])):
        seed = _cands(text, "Zedd", kind=kind)
        assert [c.text for c in inverted_name_halves(text, seed, seed, given_name=given)] == spread
    # A half already masked is not added again.
    both = _cands(text, "Zedd", "Kevin")
    assert inverted_name_halves(text, both, both, given_name=given) == []


def test_an_inverted_half_is_the_widest_proposed_and_not_two_common_words():
    from vicary.name_candidates import inverted_name_halves

    text = "I got paired with Garcia Lopez, Kevin for the fair."
    seed = _cands(text, "Kevin")
    halves = inverted_name_halves(text, seed, _cands(text, "Lopez", "Garcia Lopez", "Kevin"))
    assert [c.text for c in halves] == ["Garcia Lopez"]
    # A place proposed as the given name comes out as a person.
    text = "I got paired with Garcia, Virginia for the fair."
    halves = inverted_name_halves(text, _cands(text, "Garcia"),
                                  _cands(text, "Virginia", kind="LOCATION"),
                                  given_name={"virginia"}.__contains__)
    assert [(c.text, c.kind) for c in halves] == [("Virginia", "NAME")]
    # A common word written with a capital is a word about them, not their surname's other half.
    text = "I sat with Kevin, Quiet for it."
    seed = _cands(text, "Kevin")
    assert inverted_name_halves(text, seed, seed, given_name={"kevin"}.__contains__) == []
    text = "i rode with rough, quiet for a mile."
    seed = _cands(text, "quiet")
    assert inverted_name_halves(text, seed, seed, given_name={"quiet"}.__contains__) == []


@pytest.mark.parametrize(
    ("text", "masked", "kept"),
    [
        ("My mom drove Lincoln to practice.", ["Lincoln"], []),
        ("my mom drove lincoln to practice.", ["lincoln"], []),
        ("In homeroom Lincoln threw a pencil.", ["Lincoln"], []),
        ("My cousin Jordan came over.", ["Jordan"], []),
        ("Georgia is in my homeroom.", ["Georgia"], []),
        ("My mom got a card from Virginia.", ["Virginia"], []),
        # A relative's settled praise keeps a famous name; news about a child does not.
        ("My dad says Lincoln was good.", [], ["Lincoln"]),
        ("my dad says lincoln was good.", [], ["lincoln"]),
        ("My grandma thinks Churchill was a great leader.", [], ["Churchill"]),
        ("My uncle always says that Gandhi was a hero!", [], ["Gandhi"]),
        ("My dad says Lincoln was good today.", ["Lincoln"], []),
        ("My mom said Lincoln was good.", ["Lincoln"], []),
        ("My dad says Lincoln is good.", ["Lincoln"], []),
        ("My dad says Lincoln was good to my cousin.", ["Lincoln"], []),
        ("My cousin Lincoln came over. My dad says Lincoln was good.", ["Lincoln"], []),
        ("My dad says Jordan was good.", ["Jordan"], []),
        ("I admire Gandhi because I want change too.", [], ["Gandhi"]),
        ("In my opinion Einstein is hard for my class to understand.", [], ["Einstein"]),
        ("I agree with Lincoln on this.", [], ["Lincoln"]),
        ("My mom read a book about Lincoln.", [], ["Lincoln"]),
        ("My dad quoted Lincoln at dinner.", [], ["Lincoln"]),
        ("My mom said Lincoln was elected. My cousin likes Lincoln.", [],
         ["Lincoln was", "likes Lincoln"]),
        ("After homework, Kevin and I read Shakespeare.", ["Kevin"], ["Shakespeare"]),
        ("My mom and I visited Jordan.", [], ["Jordan"]),
        ("My cousin lives in Georgia.", [], ["Georgia"]),
        ("My mom moved to Virginia.", [], ["Virginia"]),
        ("My aunt is from Jordan.", [], ["Jordan"]),
        ("my uncle drove through georgia.", [], ["georgia"]),
        ("My cousin lives in California.", [], ["California"]),
        ("My mom moved here from Vietnam.", [], ["Vietnam"]),
    ],
)
def test_a_one_word_famous_name_in_the_writers_life_masks_unless_cued(text, masked, kept):
    out = _redact(text)
    assert not [w for w in masked if w in out], out
    assert not [w for w in kept if w not in out], out


def test_a_one_word_name_whose_full_name_is_on_the_keep_list_stays():
    text = "My mom drove Lincoln to practice."
    assert _list_text_masked(text) == ["Lincoln"]
    assert _list_text_masked(text, keep=frozenset({"Abraham Lincoln"})) == []


def test_the_life_word_rule_is_what_masks_the_one_word_name(monkeypatch):
    from vicary import name_candidates

    text = "My mom drove Lincoln to practice."
    monkeypatch.setattr(name_candidates, "_WRITERS_LIFE", re.compile(r"(?!)"))
    assert _redact(text) == text
