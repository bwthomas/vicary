"""Unit tests for the local PII classifier.

Recall against injected ground truth is measured by
``python -m vicary.eval.recall``. Against the current fixture
(``src/vicary/eval/fixture.py`` v2026-08-05.1) the shipped classifier reads 35.6%
overall and **0.0% on the held-out frames**, at 0.6ms p50 and $0/essay. The
89.3% this file used to cite was a fixture-v1 figure: that fixture held one
third-party name in one sentence frame, so its headline measured the test set's
composition rather than the detector.

These tests pin the *behaviours* that measurement depends on, including the two
that are easy to regress silently: the false-positive guards, and the honest
boundary at third-party names. The per-frame verdicts and the structural
invariants live in ``test_fixture.py``.
"""

from __future__ import annotations

import re
import time
from typing import Any

import pytest

from vicary.local_classifier import (
    _ZIP_AFTER_CUE,
    LocalNameClassifier,
    StudentIdentity,
    _luhn_ok,
    _school_acronym,
)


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


def _mask(text: str, identity: StudentIdentity | None = None) -> str:
    """Masked text with placeholder indices stripped — see :func:`unnumber`.

    Every assertion below is about the entity TYPE, so the index is noise here.
    ``_mask_numbered`` is the raw path, for the tests that are about numbering.
    """
    return unnumber(_mask_numbered(text, identity))


def _mask_numbered(text: str, identity: StudentIdentity | None = None) -> str:
    return LocalNameClassifier(identity).mask(text).text


# ---------------------------------------------------------------------------
# Structured entities
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text,placeholder",
    [
        ("write me at m.delacroix2011@westfieldhigh.k12.oh.us ok", "{EMAIL}"),
        ("call (330) 555-0148 today", "{PHONE}"),
        ("call 330-555-0148 today", "{PHONE}"),
        ("call 330.555.0148 today", "{PHONE}"),
        ("ssn 287-44-9163 here", "{US_SOCIAL_SECURITY_NUMBER}"),
        ("card 4532 7891 2345 6789 here", "{CREDIT_DEBIT_CARD_NUMBER}"),
        ("at 1147 Beaumont Terrace now", "{ADDRESS}"),
        ("server 192.168.1.100 down", "{IP_ADDRESS}"),
        ("see https://example.com/students/x here", "{URL}"),
        ("my handle is @margie_dw2011 ok", "{USERNAME}"),
        ("I am 14 years old", "{AGE}"),
        ("date of birth: 03/14/2011", "{DATE_OF_BIRTH}"),
    ],
)
def test_structured_entities_are_masked(text: str, placeholder: str) -> None:
    out = _mask(text)
    assert placeholder in out


@pytest.mark.parametrize(
    "text,expected",
    [
        # Five digits before a full stop are a ZIP's shape; the cue says ID.
        ("My ID number is 48213.", "My ID number is {STUDENT_ID}."),
        ("student number 4471023 and ID# 88213 ok",
         "student number {STUDENT_ID} and ID# {STUDENT_ID} ok"),
        ("My lunch number was 4521 in 2010.", "My lunch number was {STUDENT_ID} in 2010."),
        # A bare state code is not a cue: Idaho's ZIPs stay ZIPs.
        ("We moved to Boise, ID 83702 last year.", "We moved to Boise, ID {ZIP_CODE} last year."),
        # "my idea" is not "my ID", and a newline ends the cue.
        ("my idea 12345 here", "my idea 12345 here"),
        ("my ID\n1234 here", "my ID\n1234 here"),
        # Six digits or more need no cue: an unlabelled number that long is an ID,
        # unless it is money or a count.
        ("I type 39397129 into the lunch machine.", "I type {STUDENT_ID} into the lunch machine."),
        ("Login: 30193507", "Login: {STUDENT_ID}"),
        ("my ID\n123456 here", "my ID\n{STUDENT_ID} here"),
        ("The city has 1000000 people.", "The city has 1000000 people."),
        ("He won $1000000 once.", "He won $1000000 once."),
        ("It weighs 250000 pounds.", "It weighs 250000 pounds."),
        # The cue after the number, in the same sentence.
        ("Put 4471023 on the top of the page, which is my student number.",
         "Put {STUDENT_ID} on the top of the page, which is my student number."),
        ("I scored 1450, which is my school record.", "I scored 1450, which is my school record."),
        ("Put 4471023 on top. That is my student number.",
         "Put {STUDENT_ID} on top. That is my student number."),
        # A comma after the cue, and where the ID is from.
        ("My student number, 4471023, was on the card.",
         "My student number, {STUDENT_ID}, was on the card."),
        ("My ID at school is 4471023.", "My ID at school is {STUDENT_ID}."),
        ("My ID card was lost in 2019.", "My ID card was lost in 2019."),
    ],
)
def test_a_cued_student_id_masks_only_its_digits(text: str, expected: str) -> None:
    out = _mask(text)
    assert out.replace("{LOCATION}", "Boise") == expected


@pytest.mark.parametrize("number", [
    "523-45-6789", "523 45 6789", "523456789", "555-234-5678", "(555) 234-5678", "2345678901",
    "٥٥٥-٢٣٤-٥٦٧٨", "10.0.0.1", "83702.", "I am 9", "١٢ years old",
])
def test_the_only_number_in_a_text_is_not_skipped_by_the_digit_checks(number: str) -> None:
    assert _mask(f"it says {number}") != f"it says {number}"


def test_the_literal_is_gone_not_merely_flagged() -> None:
    """Recall means the span is absent, not that we noticed it."""
    out = _mask("reach me at m.delacroix2011@westfieldhigh.k12.oh.us")
    assert "m.delacroix2011" not in out
    assert "westfieldhigh" not in out


# ---------------------------------------------------------------------------
# False-positive guards — the quality side. Over-masking deletes prose the
# scorer needs, so each of these is a real grading defect, not a nitpick.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "The essay scored 4532 points in 2011.",       # long digits, not a card
        "I ran 3 miles down the road that day.",       # no street suffix
        "Between 1999 and 2005 things changed.",       # years, not a phone
        "We read pages 100 200 300 in class.",         # digit runs
        "The population grew to 45000 people.",        # not a ZIP
        "Chapter 12 section 4 was the hardest.",
    ],
)
def test_ordinary_prose_is_left_alone(text: str) -> None:
    assert _mask(text) == text


def test_a_failed_luhn_check_is_not_a_card() -> None:
    """The card pattern is loose by necessity; Luhn is what makes it usable."""
    assert _luhn_ok("4532789123456789")
    assert not _luhn_ok("4532789123456780")
    assert "{CREDIT_DEBIT_CARD_NUMBER}" not in _mask("the number 4532 7891 2345 6780")


def test_a_given_name_that_is_also_a_word_is_not_masked_alone() -> None:
    """'Will you go' must survive a student named Will.

    A missed first name is one span; masking every occurrence of a common word
    corrupts every essay that uses it.
    """
    identity = StudentIdentity(first_name="Will", last_name="Hastings")
    out = _mask("Will you go to the store? Hastings said yes.", identity)

    assert out.startswith("Will you go")
    assert "{NAME}" in out  # the surname still masks


def test_the_full_name_still_masks_even_when_the_given_name_is_ambiguous() -> None:
    identity = StudentIdentity(first_name="Will", last_name="Hastings")
    out = _mask("Will Hastings wrote this.", identity)

    assert "Will Hastings" not in out
    assert out.startswith("{NAME}")


# ---------------------------------------------------------------------------
# Identity interpolation
# ---------------------------------------------------------------------------


@pytest.fixture
def student() -> StudentIdentity:
    return StudentIdentity(
        first_name="Marguerite",
        last_name="Delacroix-Whitfield",
        school_name="Westfield High School",
    )


def test_the_students_own_name_is_masked(student: StudentIdentity) -> None:
    out = _mask("I remember when Marguerite Delacroix-Whitfield said so.", student)
    assert "Marguerite" not in out
    assert "Delacroix-Whitfield" not in out


def test_the_full_name_masks_as_one_span(student: StudentIdentity) -> None:
    """Not two adjacent placeholders — the full name is matched first."""
    assert _mask("Marguerite Delacroix-Whitfield", student) == "{NAME}"


def test_the_roster_order_is_masked(student: StudentIdentity) -> None:
    assert "Delacroix-Whitfield, Marguerite" not in _mask(
        "Delacroix-Whitfield, Marguerite", student
    )


def test_an_email_that_is_the_writers_own_name_masks_whole(
    student: StudentIdentity,
) -> None:
    """A school-issued address IS the writer's name, so ordering decides this.

    Identity interpolation is a literal-name substitution. Running it ahead of
    the email pattern shredded the address into
    ``{NAME_2}.{NAME_1}{USERNAME_1}.k12.oh.us`` — the wrong number of
    placeholders, of the wrong kinds, with the domain tail surviving in the clear
    and the span unrestorable on the round trip. EMAIL and URL therefore run
    before identity; both are anchored on structure a name cannot supply, so
    neither can take a bare surname out of prose.
    """
    assert _mask_numbered(
        "I sent it to marguerite.delacroix-whitfield@westfieldhigh.k12.oh.us"
        " by mistake.",
        student,
    ) == "I sent it to {EMAIL_1} by mistake."


def test_a_url_ending_in_the_writers_own_name_masks_whole(
    student: StudentIdentity,
) -> None:
    """The same defect through the other name-bearing pattern."""
    assert _mask_numbered(
        "My page is https://westfieldhigh.k12.oh.us/students/"
        "marguerite-delacroix-whitfield now.",
        student,
    ) == "My page is {URL_1} now."


def test_identity_still_precedes_the_loose_patterns(
    student: StudentIdentity,
) -> None:
    """The ordering that moving email and URL forward must not have cost.

    ADDRESS matches up to four capitalised words before a street suffix, so it
    would swallow a surname sitting in front of one. Identity runs ahead of it,
    and still does.

    The sentence's full stop is inside the address span, not after it — the
    pattern ends `{_STREET_SUFFIX}\\b\\.?` so that "St." keeps its abbreviating
    period, and restore puts the character back either way.
    """
    assert _mask_numbered("Marguerite lives at 1428 Elm Street.", student) == (
        "{NAME_1} lives at {ADDRESS_1}"
    )


def test_a_possessive_name_is_masked_with_the_name(student: StudentIdentity) -> None:
    """'Marguerite's essay' — how a name actually appears in student prose."""
    out = _mask("This is Marguerite's essay.", student)
    assert "Marguerite" not in out


def test_a_curly_possessive_is_masked_with_the_name(
    student: StudentIdentity,
) -> None:
    """A word processor turns every apostrophe curly, so this is the common form.

    The straight-apostrophe case above passed for a year while this one failed,
    because the pattern's second alternative repeated the first instead of being
    the curly form it resembled.
    """
    out = _mask("This is Marguerite’s essay.", student)
    assert "Marguerite" not in out
    assert "’s" not in out


def test_a_plural_family_possessive_is_masked_with_the_name(
    student: StudentIdentity,
) -> None:
    """The tail the pattern always claimed to cover and never could.

    "the Delacroix-Whitfields' house" — the ``s'`` alternative was dead code,
    because the boundary after its apostrophe had no word character to hold on
    to.
    """
    for text in (
        "I went to the Delacroix-Whitfields' house.",
        "I went to the Delacroix-Whitfields’ house.",
    ):
        assert "Delacroix-Whitfield" not in _mask(text, student)


def test_a_literal_ending_in_punctuation_is_masked() -> None:
    """Roster data arrives suffixed, and a trailing ``\\b`` can never hold after
    a closing paren — so this literal silently masked nothing at all."""
    suffixed = StudentIdentity(last_name="O'Brien (Jr.)")
    assert "O'Brien" not in _mask("O'Brien (Jr.) was here.", suffixed)


def test_a_punctuation_edged_literal_does_not_widen_an_ordinary_one() -> None:
    """The boundary is dropped only on the side that has no word character to
    assert against, so every ordinary name is bounded exactly as before."""
    plain = StudentIdentity(last_name="Okonkwo")
    # "Okonkwoville" must not match, and would if the trailing assertion were
    # dropped unconditionally rather than only where it cannot hold.
    unchanged = "I grew up near Okonkwoville."
    assert _mask(unchanged, plain) == unchanged


def test_the_school_and_its_acronym_are_masked(student: StudentIdentity) -> None:
    out = _mask("I go to Westfield High School. WHS is big.", student)
    assert "Westfield High School" not in out
    assert "WHS" not in out
    assert out.count("{SCHOOL}") == 2


def test_a_short_acronym_is_not_generated() -> None:
    """A two-letter acronym collides with state codes and ordinary words."""
    assert _school_acronym("Westfield High School") == "WHS"
    assert _school_acronym("North High") is None


def test_an_absent_identity_still_masks_structured_pii() -> None:
    """The honest degrade: no identity costs names, not everything."""
    out = _mask("call (330) 555-0148 or write jo@example.com", None)
    assert "{PHONE}" in out
    assert "{EMAIL}" in out


def test_an_empty_identity_contributes_no_patterns() -> None:
    assert StudentIdentity().is_empty()
    assert not StudentIdentity(last_name="Okonkwo").is_empty()


# ---------------------------------------------------------------------------
# The documented boundary
# ---------------------------------------------------------------------------


def test_a_third_party_name_is_NOT_masked(student: StudentIdentity) -> None:
    """This is the known gap, pinned deliberately rather than left implied.

    Interpolation can only mask names we were given. A classmate the student
    mentions needs candidate generation plus a notability filter, so that a
    public figure the student writes *about* survives.

    This is one frame. ``test_fixture.py`` measures the same leg across every
    frame narrative prose actually uses and finds it at 0.0% in all of them —
    the classifier does not miss third-party names sometimes, it misses them
    always.

    If this test starts FAILING, the detector leg has landed: update the recall
    numbers in local_classifier.py, production_config.md and
    transparency_artifact.md rather than just deleting the test.
    """
    out = _mask("My cousin Terrence Okonkwo came over.", student)
    assert "Terrence Okonkwo" in out


# ---------------------------------------------------------------------------
# Cost and latency posture
# ---------------------------------------------------------------------------


def test_masking_is_reported_and_counted(student: StudentIdentity) -> None:
    result = LocalNameClassifier(student).mask(
        "Marguerite Delacroix-Whitfield, (330) 555-0148, jo@example.com"
    )
    assert result.intervened
    assert result.n_masked == 3


def test_clean_text_reports_no_intervention() -> None:
    result = LocalNameClassifier().mask("The author argues for shorter commutes.")
    assert not result.intervened
    assert result.n_masked == 0


def test_empty_text_is_handled() -> None:
    result = LocalNameClassifier().mask("")
    assert result.text == ""
    assert not result.intervened


# --- D4 (0.4.0): collect structured spans, then names on the rendered text ---


def _default_classifier() -> LocalNameClassifier:
    from vicary.redaction import Redactor, _gazetteer_oracles, name_detection

    redactor = Redactor(local=True, **_gazetteer_oracles(name_detection(None)))
    assert redactor._classifier is not None
    return redactor._classifier


def test_a_candidate_inside_another_is_masked_whole_not_spliced_twice() -> None:
    # Generation emits "TEENAGE GIRL" and "AGE" inside it. Sequential splicing
    # wrote the second over the first's placeholder.
    text = ("SOME BOOKS TALK ABOUT THE REAL DEAL. LIKE HOW TEENAGE GIRL BEING A "
            "MOTHER AT A YOUNG AGE IS HARD.")
    result = _default_classifier().mask(text)
    assert "TEEN" not in result.text
    assert not re.search(r"\}[A-Z_0-9]*\}|\w\{|\}\w", result.text), result.text
    assert result.restore(result.text) == text


def test_a_url_is_not_evidence_for_a_name_in_the_prose() -> None:
    # Read raw, the capitalised "Google" inside the URL corroborates the
    # sentence-initial one; names read the text with the URL already replaced.
    text = ("Do you ever have a question? www.Google.com has the answer! It finds "
            "videos, pictures, translators, etc. Google is not the only search engine.")
    out = _default_classifier().mask(text).text
    assert "{URL_1}" in out
    assert "etc. Google is" in out


def test_overlapping_structured_spans_go_to_the_earlier_pass() -> None:
    # The email's local part is also a name; EMAIL is listed first and wins.
    clf = LocalNameClassifier(StudentIdentity(first_name="Maya", last_name="Lopez"))
    result = clf.mask("Write to maya.lopez@example.com or Maya Lopez.")
    assert result.text == "Write to {EMAIL_1} or {NAME_1}."
    assert result.restore_map == {"{EMAIL_1}": "maya.lopez@example.com",
                                  "{NAME_1}": "Maya Lopez"}


def _span(start: int, end: int) -> Any:
    from vicary.name_candidates import Candidate

    return Candidate(text="x" * (end - start), start=start, end=end, kind="NAME")


def test_widest_wins_whichever_starts_first_and_ties_go_left() -> None:
    from vicary.name_candidates import _widest_first

    def spans(kept: list[Any]) -> list[tuple[int, int]]:
        return [(c.start, c.end) for c in kept]

    # A wider span that starts later beats the narrower earlier one.
    assert spans(_widest_first([_span(0, 4), _span(2, 10)])) == [(2, 10)]
    # A partial overlap keeps only the wider; a disjoint span survives beside it.
    assert spans(_widest_first([_span(0, 6), _span(4, 8), _span(12, 14)])) == [(12, 14), (0, 6)]
    # Equal widths: the leftmost wins.
    assert spans(_widest_first([_span(3, 7), _span(1, 5)])) == [(1, 5)]


# Held-out gaps: bare-digit SSN/phone, a ZIP after a state code, DOBs in prose.
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("My SSN is 123456789 ok.", "My SSN is {US_SOCIAL_SECURITY_NUMBER_1} ok."),
        ("Call 5125550142 tonight.", "Call {PHONE_1} tonight."),
        ("Boise, ID 83702 please write.", "Boise, ID {ZIP_CODE_1} please write."),
        ("I was born on June 25, 2012 in Ohio.", "I was {DATE_OF_BIRTH_1} in Ohio."),
        ("My birthday is 3/14/2011 and", "My {DATE_OF_BIRTH_1} and"),
        ("born 4 July 2010", "{DATE_OF_BIRTH_1}"),
        # Negatives: none of these is PII, and the widened patterns must leave them.
        ("We paid 40000 dollars.", "We paid 40000 dollars."),
        ("Score 0123456789 here.", "Score 0123456789 here."),
        ("It was 123456789.5 long.", "It was 123456789.5 long."),
        ("I was born in May.", "I was born in May."),
        ("The area is 9001234567 wide.", "The area is 9001234567 wide."),
    ],
)
def test_held_out_gap_shapes_are_masked_and_lookalikes_are_not(text: str, expected: str) -> None:
    from vicary import build_redactor_if_enabled

    redactor = build_redactor_if_enabled("guard-native", render="placeholder")
    assert redactor.redact_inbound(text).text == expected


# SCRIBLE-678: a DOB cue with "is"/"was" after it, more cue words, and a first-person
# birth cue AFTER the date (the 0.5.1 held-out leak). Only the date is masked then.
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("My date of birth is 5/3/2010.", "My {DATE_OF_BIRTH_1}."),
        ("Birthdate: 05/03/2010", "{DATE_OF_BIRTH_1}"),
        ("My birthday was on March 4, 2011.", "My {DATE_OF_BIRTH_1}."),
        ("I came into this world on March 4, 2011.", "I {DATE_OF_BIRTH_1}."),
        ("Since March 4, 2011, the day I was born, we lived here.",
         "Since {DATE_OF_BIRTH_1}, the day I was born, we lived here."),
        ("March 4, 2011 is my birthday.", "{DATE_OF_BIRTH_1} is my birthday."),
        ("On 3/4/2011 we were born, my twin and me.",
         "On {DATE_OF_BIRTH_1} we were born, my twin and me."),
        # Negatives: no birth cue, not first person, or the cue is in another sentence.
        ("Ever since May 31, 2009, the day we moved, I liked it.",
         "Ever since {DATE_OF_BIRTH_1}, the day we moved, I liked it."),
        # Older than 64 years: a history date, never a birth date.
        ("On July 4, 1776, the nation was born.", "On July 4, 1776, the nation was born."),
        ("On July 4, 1776, the nation was born.", "On July 4, 1776, the nation was born."),
        ("On February 12, 1809 he was born in a cabin.",
         "On February 12, 1809 he was born in a cabin."),
        ("We left on May 3, 2010. Years later I was born.",
         "We left on {DATE_OF_BIRTH_1}. Years later I was born."),
        # A comma after a lead cue; a "day I was born" clause; the parent had me.
        ("My birth date, May 3, 2012, is soon.", "My {DATE_OF_BIRTH_1}, is soon."),
        ("The day I was born was June 3, 2012.", "The day I was born was {DATE_OF_BIRTH_1}."),
        ("It was 6/3/2012 when my mom had me.", "It was {DATE_OF_BIRTH_1} when my mom had me."),
        ("The day the war ended was May 8, 1945.", "The day the war ended was May 8, 1945."),
        ("On 6/3/2012 my mom had me clean my room.",
         "On {DATE_OF_BIRTH_1} my mom had me clean my room."),
        ("I was born in Ohio, and on 6/3/2012 we moved.",
         "I was born in Ohio, and on {DATE_OF_BIRTH_1} we moved."),
    ],
)
def test_dob_cues_before_and_after_the_date(text: str, expected: str) -> None:
    from vicary import build_redactor_if_enabled

    redactor = build_redactor_if_enabled("guard-native", render="placeholder")
    assert redactor.redact_inbound(text).text == expected


# SCRIBLE-678: USPS suffixes, the city before a state code, territory codes; a year after
# a preposition or a cited paragraph number is not a house number. Names are another
# detector's business, so only the ADDRESS and ZIP spans are asserted.
@pytest.mark.parametrize(
    ("text", "masked", "kept"),
    [
        ("Mail it to 120 Schmidt Well, Suite 643, Joplin, MO 64801 please.",
         "Mail it to {ADDRESS_1}, MO {ZIP_CODE_1} please.", ""),
        ("We live at 51 Buckley Falls now.", "We live at {ADDRESS_1} now.", ""),
        ("Write to Koror, PW 96940 soon.", "{ZIP_CODE_1}", ""),
        ("In 1998 Jurassic Park came out.", "", "1998 Jurassic Park"),
        ("The 2017 Ford Focus parks itself.", "", "2017"),
        ("In paragraph 6 Dr. Huang says so.", "", "6"),
    ],
)
def test_address_suffixes_city_and_lookalikes(text: str, masked: str, kept: str) -> None:
    from vicary import build_redactor_if_enabled

    out = build_redactor_if_enabled("guard-native", render="placeholder").redact_inbound(text).text
    assert masked in out
    if kept:
        assert kept in out and "{ADDRESS" not in out
    else:
        assert "96940" not in out


def test_a_first_person_birth_cue_masks_the_place_unless_a_country_or_state() -> None:
    from vicary.name_candidates import cued_places
    assert [c.text for c in cued_places("I was born in Joplin, Missouri.")] == ["Joplin"]
    assert [c.text for c in cued_places("My hometown is St. Louis now.")] == ["St. Louis"]
    assert [c.text for c in cued_places("I was born in Toledo. Then we moved.")] == ["Toledo"]
    assert cued_places("I was born in May 2009.") == []
    assert cued_places("Lincoln was born in Kentucky.") == []
    assert [c.text for c in cued_places("I am from Texas, but I was born in Joplin.")] == [
        "Texas", "Joplin"]  # the caller keeps Texas: a first-level division


def test_place_of_birth_keep_levels_and_refusals() -> None:
    import json
    from pathlib import Path

    from vicary.name_candidates import candidates_to_mask, check_place_of_birth_keep

    path = Path(__file__).resolve().parents[2] / "conformance" / "primitives.json"
    spec = json.loads(path.read_text(encoding="utf-8"))["cued_place_keep"]
    for row in spec["cases"]:
        got = [c.text for c in reversed(candidates_to_mask(
            row["text"], place_of_birth_keep=row["level"]))]
        assert got == row["masks"], row
    for bad in spec["refusals"]:
        with pytest.raises(ValueError):
            check_place_of_birth_keep(bad)
    from vicary import build_redactor_if_enabled
    for mode in ("off", "stub", "guard-native"):
        with pytest.raises(ValueError):
            build_redactor_if_enabled(mode, place_of_birth_keep="bogus")
    for mode in ("stub", "guard-bedrock"):
        with pytest.raises(ValueError):
            build_redactor_if_enabled(mode, place_of_birth_keep="country")
    assert build_redactor_if_enabled("off", place_of_birth_keep="NONE") is None
    redactor = build_redactor_if_enabled("guard-native", place_of_birth_keep="country")
    assert redactor.redact_inbound("I was born in Ohio.").text == "I was born in {LOCATION_1}."


def test_a_place_of_birth_cued_after_the_place() -> None:
    """SCRIBLE-678: "Toledo is the town where I was born"; someone else's birthplace stays."""
    from vicary.name_candidates import cued_places
    assert [c.text for c in cued_places("Toledo is the town where I was born.")] == ["Toledo"]
    assert [c.text for c in cued_places("I said Kearney was my hometown.")] == ["Kearney"]
    nyc = "New York City is the place that I was born in."
    assert [c.text for c in cued_places(nyc)] == ["New York City"]
    assert cued_places("Paris is the city where he was born.") == []
    assert cued_places("Toledo is the town. I was born in May.") == []


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # A US city named like a foreign province (Spain's Toledo) masks.
        ("I was born in Toledo.", None),
        # US states, Canadian provinces and countries stay.
        ("I was born in Georgia.", "I was born in Georgia."),
        ("I'm from Ontario, Canada.", "I'm from Ontario, Canada."),
        ("I was born in Ohio, USA.", "I was born in Ohio, USA."),
        # A kept name followed by a division, or called a town, is a city.
        ("I was born in New York, NY.", "I was born in {LOCATION_1}, NY."),
        ("Ohio is the state where I was born.", "Ohio is the state where I was born."),
        # A form label cues the place.
        ("Birthplace: Tulsa, OK", "Birthplace: {LOCATION_1}, OK"),
        ("Birthplace: Georgia", "Birthplace: Georgia"),
    ],
)
def test_place_of_birth_keeps_us_ca_divisions_not_their_city_homonyms(
    text: str, expected: str | None
) -> None:
    """SCRIBLE-678: the worldwide division list kept Toledo, Savannah and Yuma as provinces."""
    from vicary import build_redactor_if_enabled
    redactor = build_redactor_if_enabled("guard-native")
    out = redactor.redact_inbound(text).text
    if expected is None:  # masked; which placeholder type is the typing pass's call
        assert "Toledo" not in out and "{" in out
    else:
        assert out == expected


@pytest.mark.parametrize(
    ("text", "kept"),
    [
        # The writer is in contact with the person: masked, notable or not.
        ("A kid in my class named Thomas Hill disagreed with me.", None),
        ("The new kid, James Henry, sits in the back row.", None),
        ("Rough Road Ahead: Do Not Exceed Posted Speed Limit. I asked Oviya what they thought.",
         None),
        ("I asked Peter what they thought.", None),
        ("Cathy then texted me.", None),
        ("When Ashley sat next to me at lunch, we argued.", None),
        # A book or public figure the writer learned from stays kept.
        ("Harry Potter taught me about friendship.", "Harry Potter"),
        ("Atticus Finch showed me what courage is.", "Atticus Finch"),
        ("In the story the boy, Tom Sawyer, tricks his friends.", "Tom Sawyer"),
        ("The main character, a girl named Katniss Everdeen, volunteers.", "Katniss Everdeen"),
        ("I met Barack Obama once.", "Barack Obama"),
    ],
)
def test_a_name_the_writer_is_in_contact_with_masks(text: str, kept: str | None) -> None:
    """SCRIBLE-678: classmates sharing a notable name, or named after a stray capital, leaked."""
    from vicary import build_redactor_if_enabled
    out = build_redactor_if_enabled("guard-native").redact_inbound(text).text
    if kept is None:
        assert "{NAME_" in out
    else:
        assert kept in out


@pytest.mark.parametrize(
    ("text", "kept"),
    [
        # A famous full name in the writer's life, with no sign it is the famous
        # one: the namesake it usually is, masked.
        ("Taylor Swift lives two doors down from me.", None),
        ("At the science fair, Taylor Swift beat everyone.", None),
        ("Grandma Rosa Parks turned ninety in May.", None),
        ("The funniest kid I know is Michael Jordan.", None),
        ("Some days Michael Jordan lets me borrow a pencil.", None),
        # The same names where the sentence says why they are known, or never
        # mentions the writer: kept.
        ("We learned about Rosa Parks in history class.", "Rosa Parks"),
        ("I did my report on Taylor Swift and her albums.", "Taylor Swift"),
        ("Jackie Robinson broke the color line in 1947.", "Jackie Robinson"),
        ("Rosa Parks did not plan to be the story, and that is the point.", "Rosa Parks"),
        ("As Malcolm Gladwell argues, the trend is older than it looks.", "Malcolm Gladwell"),
        ("I read Toni Morrison the way my cousin reads box scores.", "Toni Morrison"),
        ("Michael Jordan is my hero.", "Michael Jordan"),
        # ASAP essays the rule over-fired on: a comedian, a concert, a diary, a paper.
        ("My favorite comedian is Adam Sandler because he is funny.", "Adam Sandler"),
        ("my favorite comedian is adam sandler because he is funny.", "adam sandler"),
        ("Dad, Mom and I were going to see Buddy Guy and it was a long concert.", "Buddy Guy"),
        ("Think where we would be if Anne Frank did not write her diary.", "Anne Frank"),
        # A bare "paper on" is a desk, not an assignment.
        ("At the science fair, I left the paper on the desk and Walt Disney beat everyone.",
         None),
        # Cued once, kept everywhere in the document.
        ("We got a research paper on Walt Disney. I didn't know Walt Disney died first.",
         "know Walt Disney died"),
    ],
)
def test_a_famous_full_name_in_the_writers_life_masks_unless_cued(
    text: str, kept: str | None
) -> None:
    """SCRIBLE-678: 96% of held-out whole-name leaks were full_name-tier namesakes."""
    from vicary import build_redactor_if_enabled
    out = build_redactor_if_enabled("guard-native").redact_inbound(text).text
    if kept is None:
        assert "{NAME_" in out, out
    else:
        assert kept in out, out


def test_a_famous_name_masked_once_is_masked_at_every_mention() -> None:
    from vicary import build_redactor_if_enabled
    name = "Albert Einstein"
    redact = build_redactor_if_enabled("guard-native").redact_inbound
    essay = f"The best thinker was {name}. I like {name}. Many people admire {name}."
    assert name not in redact(essay).text
    # The first sentence alone never mentions the writer, so it keeps the name.
    assert name in redact(f"The best thinker was {name}.").text
    # A possessive is the same name, whichever form sits beside the writer.
    assert name not in redact(f"My mom likes {name}’s work. The best thinker was {name}.").text
    assert name not in redact(f"The best thinker was {name}'s son. I like {name}.").text
    assert "EINSTEIN" not in redact(f"The best thinker was {name.upper()}. I like {name}.").text
    # Once masked, the full name no longer vouches for its bare surname.
    parks = "The speaker was Rosa Parks. I like Rosa Parks. The words of Parks matter."
    assert "Parks" not in redact(parks).text
    cued = f"I read a research paper on {name}. I like {name}'s hair."
    assert redact(cued).text == cued
    # A one-word name matches as typed: "Lincoln's speech" doesn't make the friend public.
    friend = "My mom drove Lincoln to practice. Lincoln's speech was long."
    assert "drove Lincoln" not in redact(friend).text


def test_a_recent_full_date_masks_unless_the_sources_print_it() -> None:
    """Any full date from the last 64 years may be a birth date; a source's is not."""
    from vicary.redaction import build_redactor_if_enabled

    r = build_redactor_if_enabled("guard-native", sources=("Safewise, 7 May 2019.",))
    assert r.redact_inbound("Mom wrote 3/14/2011 in my baby book.").text == (
        "Mom wrote {DATE_OF_BIRTH_1} in my baby book.")
    assert r.redact_inbound("Safewise said so on 7 May 2019.").text == (
        "Safewise said so on 7 May 2019.")
    assert r.redact_inbound("It was 2/30/2011 or so.").text == "It was 2/30/2011 or so."


def _guard(text: str, sources: tuple[str, ...] = ()) -> str:
    from vicary.redaction import build_redactor_if_enabled

    return build_redactor_if_enabled("guard-native", sources=sources).redact_inbound(text).text


_MEMOIR = ("Describe the mood the author creates in the memoir.",
           "Narciso Rodriguez, from Home: The Blueprints of Our Lives")


def test_a_front_only_source_name_keeps_beside_its_full_name_unless_a_peer() -> None:
    """"Narciso" fronts "Narciso Rodriguez": kept when the essay prints the full name
    and no sentence naming it bare reads as a classmate; masked otherwise."""
    kept = "Narciso Rodriguez wrote a memoir. Narciso shows his home was warm."
    assert _guard(kept, _MEMOIR) == kept
    assert "{NAME_" in _guard("Narciso shows his home was warm.", _MEMOIR)
    assert "{NAME_" in _guard(
        "Narciso Rodriguez wrote a memoir. Narciso told me we should be besties!", _MEMOIR)
    assert "{NAME_" in _guard(
        "Narciso Rodriguez wrote a memoir. Narciso is my best friend.", _MEMOIR)


def test_a_bare_id_before_its_number_is_a_student_id_but_idaho_stays_a_zip() -> None:
    assert _guard("show me id 4829173 and i showed it.") == (
        "show me id {STUDENT_ID_1} and i showed it.")
    assert _guard("The ID 48291 is my number.") == "The ID {STUDENT_ID_1} is my number."
    assert _guard("I live in Boise, ID 83702 now.") == (
        "I live in {LOCATION_1}, ID {ZIP_CODE_1} now.")
    assert "STUDENT_ID" not in _guard("Boise ID 83702")


@pytest.mark.parametrize(
    "text,expected",
    [
        ("Our zip is 44301 and it rains.",
         "Our zip is {ZIP_CODE_1} and it rains."),
        ("Zip code: 44301-1234!",
         "Zip code: {ZIP_CODE_1}!"),
        ("44301 is my zip code.",
         "{ZIP_CODE_1} is my zip code."),
        ("i live in the 44301 zip code.",
         "i live in the {ZIP_CODE_1} zip code."),
        ("We moved to 42 Birch Lane, Akron (44301) last year.",
         "We moved to {ADDRESS_1}, {LOCATION_1} ({ZIP_CODE_1}) last year."),
        ("You can find me at 42 Birch Lane, 44301 Akron.",
         "You can find me at {ADDRESS_1}, {ZIP_CODE_1} {LOCATION_1}."),
        ("I live at 42 Birch Lane with 12000 ants.",
         "I live at {ADDRESS_1} with 12000 ants."),
        ("The park had 12345 zip lines.",
         "The park had 12345 zip lines."),
        ("Write to 42 Birch Lane, Akron 44301 and I will answer.",
         "Write to {ADDRESS_1}, {LOCATION_1} {ZIP_CODE_1} and I will answer."),
        ("Send it to 42 Birch Lane, Akron, Ohio, U.S.A. 44301 please.",
         "Send it to {ADDRESS_1}, {LOCATION_1}, Ohio, U.S.A. {ZIP_CODE_1} please."),
        ("We left 42 Birch Lane. Then 12000 people came.",
         "We left {ADDRESS_1} Then 12000 people came."),
        ("At 42 Birch Lane, the crowd of 12000 people sang.",
         "At {ADDRESS_1}, the crowd of 12000 people sang."),
    ],
)
def test_a_zip_named_as_one_or_beside_an_address_masks(text: str, expected: str) -> None:
    assert _guard(text) == expected


@pytest.mark.parametrize(
    "masked,texts",
    [
        (True, [
            "My zip code is: 44301 ok",
            "My zipcode is: 44301 ok",
            "My zip code is, 44301 ok",
            "Zip code:\n44301 is where",
            "my zip code's 44301 so",
            "zip codes are 44301 and",
            "zip (44301) and",
            "44301 is also my zip",
            "44301 = my zip",
            "I live at 42 Birch Lane, San José 95112 with them",
            "I live at 42 Birch Lane, O’Fallon 63366 with them",
            "We moved to 42 Birch Lane, Montréal 44301 with them",
            "OUR ZIP CODE IS 44301 AND",
            "my zip is 44301 and it rains",
            "zip 75201 Dallas",
            "I live at 42 Birch Lane, Akron 44301 and my mom",
            "I live at 42 Birch Lane, 44301 and my mom",
            "I live at 42 birch lane in akron 44301.",
            "42 Birch Lane, 44301 Dallas is home",
            "Our house is 42 Birch Lane, Akron, OH 44301 where we live",
            "We live at 42 Birch Lane, 44301 is the zip",
            "I live at 42 Birch Lane, Akron, in 44301 now.",
            "I live at 42 Birch Lane, St. Paul 44301 now.",
            "I live at 42 Birch Lane, Building 7 Akron 44301 now.",
            "44301 is my new zip.",
            "We live in Ohio 44301 now.",
            "She is from Akron 44301 and likes it.",
            "We live in Akron, Ohio 44301 now.",
            "i am from akron, ohio 44301 and it rains.",
            "I live in New York 10001 with them.",
            "We moved to Akron, 44301 last year.",
            "I live at 42 Birch Lane, Akron 44301 sometimes.",
            "i live at 42 birch lane, akron (44301) and",
            "I am from Fort Wayne (46801) and",
        ]),
        (False, [
            "There are 42000 zip codes in the US.",
            "The park sold 12000 zip-lines rides.",
            "Cars zip to 40000 miles away.",
            "The plane can zip there 10000 times.",
            "With one zip, 10000 people cheered.",
            "I live on 42 Birch Lane and in 10000 years it will be gone.",
            "We left 42 Birch Lane\n\nIn 10000 years nobody came.",
            "At 42 Birch Lane, 12000 people sang.",
            "We met at 42 Birch Lane and had fun. Then 12000 people came.",
            "I left 42 Birch Lane to see the dog. The 12000 ants were gone.",
            "I live at 42 Birch Lane\n\n12000 people came.",
            "It cost $44301 zip and all.",
            "Zip 44301ab is a part.",
            "They sold 44301 zip ties.",
            "At 42 Birch Lane, 12000 angry people sang.",
            "At 42 Birch Lane, 12000 fish swam.",
            "We met at 42 Birch Lane and had fun. Then 12000 loud fans came.",
            "I left 42 Birch Lane for 10000 Days and more.",
            "At 42 Birch Lane, we counted (12000) ants.",
            "Watch the files zip to 25000 bytes.",
            "i live at 42 birch lane with 12000 ants.",
            "at 42 birch lane, 12000 people sang.",
            "at 42 birch lane, 12000 angry people sang.",
            "Dézip 44301 ok",
            "44301 my zipé ok",
            "In Texas, 12000 people voted.",
            "In Ohio 12000 angry people voted.",
            "I got from Room 12345 and on.",
            "From Ohio 12000 to 15000 left.",
            "I live at 42 Birch Lane, 44301-x is a part.",
        ]),
    ],
)
def test_a_named_zip_masks_and_a_count_stays(masked: bool, texts: list[str]) -> None:
    assert [t for t in texts if ("{ZIP_CODE_1}" in _guard(t)) is not masked] == []


def test_a_long_run_of_spaces_after_zip_stays_fast() -> None:
    # a pattern that retries every split of the run takes seconds here; a linear one, under 1 ms
    text = "My zip" + " " * 5000 + "x 12345"
    start = time.perf_counter()
    assert _ZIP_AFTER_CUE.search(text) is None
    assert time.perf_counter() - start < 0.5


def test_a_lowercase_town_before_a_bare_zip_masks_with_it() -> None:
    assert _guard("i live at 412 maple street and it's in akron 44305 now.") == (
        "i live at {ADDRESS_1} and it's in {ADDRESS_2} {ZIP_CODE_1} now.")


def test_a_lowercase_city_and_zip_later_in_an_address_sentence_mask() -> None:
    assert _guard("i live at 920 contreras crest and it's in gutierreztown sc 93659 ok.") == (
        "i live at {ADDRESS_1} and it's in {ADDRESS_2} sc {ZIP_CODE_1} ok.")
    # The sentence ends first: a later number is no ZIP.
    assert "ZIP_CODE" not in _guard("i live at 920 contreras crest. we were in me 12345 times")


@pytest.mark.parametrize(
    "text,expected",
    [
        ("born in sawyerborough, i am happy.", "born in {LOCATION_1}, i am happy."),
        ('"i live in sawyerborough!" i said.', '"i live in {LOCATION_1}!" i said.'),
        ("I live in Boise.", "I live in {LOCATION_1}."),
        # Coarse places, ordinary words, a biography and pronouns stay.
        ("I live in America.", "I live in America."),
        ("we lived in a van.", "we lived in a van."),
        ("Lincoln, born in Kentucky, was tall.", "Lincoln, born in Kentucky, was tall."),
        ("This is my hometown.", "This is my hometown."),
        ("Mom is my home.", "Mom is my home."),
    ],
)
def test_lowercase_and_subjectless_places_of_birth_and_residence(text: str, expected: str) -> None:
    assert _guard(text) == expected


def test_a_word_after_a_subject_pronoun_or_a_cut_contraction_is_no_name() -> None:
    for prose in ("i love music, sports, and art.", "i don\x92t like it.",
                  "i don't like it, don'{username_3} ok."):
        assert _guard(prose) == prose
    assert _guard("i love jake.") == "i love {NAME_1}."
    assert _guard("that is don's car.") == "that is {NAME_1}'s car."


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # Place-of-birth cues the sixth held-out draw used; the look-alikes stay.
        ("Where was I born? Tulsa! It was hot.", "Where was I born? {LOCATION_1}! It was hot."),
        ("Where was I born? A hospital! It was hot.", "Where was I born? A hospital! It was hot."),
        ("My mom had me in Tulsa during a storm.", "My mom had me in {LOCATION_1} during a storm."),
        ("My mom had me in the car.", "My mom had me in the car."),
        ("I was a baby in Tulsa when we moved.", "I was a baby in {LOCATION_1} when we moved."),
        ("I was a baby in the photo.", "I was a baby in the photo."),
        ("Tulsa, Oklahoma is where my life started.",
         "{LOCATION_1}, Oklahoma is where my life started."),
        ("i really miss tulsa where i was born.", "i really miss {LOCATION_1} where i was born."),
        # Maiden names a "used to be" or "grew up as" cue; not someone's job.
        ("my mom's last name used to be fennimore.", "my mom's last name used to be {NAME_1}."),
        ("My mom grew up as Mary Fennimore in Ohio.", "My mom grew up as {NAME_1} in Ohio."),
        ("She grew up as a farmer.", "She grew up as a farmer."),
        ("I was a nerd first and an athlete second.", "I was a nerd first and an athlete second."),
        # A given name no gazetteer holds, in a frame that ties it to the writer.
        ("Minfong is my best friend. We walk to school.",
         "{NAME_1} is my best friend. We walk to school."),
        ("Minfong and I went to the park.", "{NAME_1} and I went to the park."),
        ("Today is the best day of my life.", "Today is the best day of my life."),
        ("the new kid (Minfong) sat next to me.", "the new kid ({NAME_1}) sat next to me."),
        ("i went to the park with minfong and i was happy.",
         "i went to the park with {NAME_1} and i was happy."),
        ("we ate. minfong and i left.", "we ate. {NAME_1} and i left."),
        ("i love summer and i love fall.", "i love summer and i love fall."),
        ('"wait up!" yelled minfong as we ran. it was fun.',
         '"wait up!" yelled {NAME_1} as we ran. it was fun.'),
        ("minfong told me a secret. i kept it.", "{NAME_1} told me a secret. i kept it."),
        ("she told me the answer.", "she told me the answer."),
        ("do you know minfong? she is nice.", "do you know {NAME_1}? she is nice."),
        ("minfong is the nicest person in my class.", "{NAME_1} is the nicest person in my class."),
        ("mom and i went home.", "mom and i went home."),
        ("last week minfong and i built a fort.", "last week {NAME_1} and i built a fort."),
        # Over-redactions these frames first made on ASAP essays.
        ("Even at ten I still played with toys, and that was fun.",
         "Even at ten I still played with toys, and that was fun."),
        ("i looked at my friends face, she was shocked.",
         "i looked at my friends face, she was shocked."),
        ("Thirdly, my friend was watching a movie.", "Thirdly, my friend was watching a movie."),
        ("my ten year old cusin told me that she was happy.",
         "my ten year old cusin told me that she was happy."),
    ],
)
def test_the_sixth_draws_place_maiden_and_peer_frames(text: str, expected: str) -> None:
    assert _guard(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # An abbreviation's dot ends no address block, and the town after "in" masks
        # though a word follows it.
        ("we live at 12 oak st. in springfield before school starts.",
         "we live at {ADDRESS_1} in {ADDRESS_2} before school starts."),
        ("We live at 12 Oak St. in Springfield before school starts.",
         "We live at {ADDRESS_1} in {ADDRESS_2} before school starts."),
        ("we went to the park on main st. and played.",
         "we went to the park on main st. and played."),
        # Places of birth and origin.
        ("i first opened my eyes in fresno and my mom cried.",
         "i first opened my eyes in {LOCATION_1} and my mom cried."),
        ("i first opened my eyes in the morning and it was cold.",
         "i first opened my eyes in the morning and it was cold."),
        ("people ask me where i am from and i say modesto",
         "people ask me where i am from and i say {NAME_1}"),
        ("where i am from we say hello to everyone.", "where i am from we say hello to everyone."),
        # Maiden names and family surnames.
        ("Mother's maiden name (for the form): Mammen, thanks",
         "Mother's maiden name (for the form): {NAME_1}, thanks"),
        ("on my mom's side, the okafor family came from lagos",
         "on my mom's side, the {NAME_1} family came from lagos"),
        ("the smith family next door is nice.", "the smith family next door is nice."),
        # Names a label, a kin title or a calling frame holds; a pet or a title stays.
        ("Parent/Guardian: Juan Antonio Iribarren", "Parent/Guardian: {NAME_1}"),
        ("Name: The Giver", "Name: The Giver"),
        ("my tio ramon and i went fishing.", "my tio {NAME_1} and i went fishing."),
        ("the new kid is called dario and he is tall.",
         "the new kid is called {NAME_1} and he is tall."),
        ("my cat is called fluffy and she is soft.", "my cat is called fluffy and she is soft."),
        ("the book is called holes.", "the book is called holes."),
        ("this is called sexting. it is bad.", "this is called sexting. it is bad."),
        ("they think censorship is a good idea.", "they think censorship is a good idea."),
        ("everyone says advay bath is the fastest", "everyone says {NAME_1} is the fastest"),
        ("our old apartment was at 2857 ryan village before we moved to a bigger place in "
         "new tracy.",
         "our old apartment was at {ADDRESS_1} before we moved to a bigger place in {ADDRESS_2}."),
        ("name: the main idea of the story is courage.",
         "name: the main idea of the story is courage."),
    ],
)
def test_the_ninth_draws_address_place_maiden_and_name_frames(text: str, expected: str) -> None:
    assert _guard(text) == expected


def test_a_called_frame_masks_nothing_when_the_rule_is_reverted(monkeypatch) -> None:
    """Negative control: the calling frame is what masks "dario", not some other rule."""
    from vicary import name_candidates

    text = "we met at recess and the new kid is called advay"
    assert _guard(text) == "we met at recess and the new kid is called {NAME_1}"
    monkeypatch.setattr(name_candidates, "_CALLED_BEFORE", re.compile(r"(?!)"))
    assert _guard(text) == text


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # An identity frame outranks a famous name: the eleventh draw's fame-tier leaks.
        ("The new kid in our class (his name is Trotsky) moved here from Ohio.",
         "The new kid in our class (his name is {NAME_1}) moved here from Ohio."),
        ("the new kid in our class (his name is trotsky) moved here from ohio.",
         "the new kid in our class (his name is {NAME_1}) moved here from ohio."),
        ("Parent/guardian's mother's name at birth: Lenin (for account recovery)",
         "Parent/guardian's mother's name at birth: {NAME_1} (for account recovery)"),
        ("Emergency contact: Thatcher (my aunt)", "Emergency contact: {NAME_1} (my aunt)"),
        # Unframed or public mentions keep the famous name.
        ("In history we read about Trotsky and Lenin.",
         "In history we read about Trotsky and Lenin."),
        ("The philosopher's name is Kant, and he wrote about duty.",
         "The philosopher's name is Kant, and he wrote about duty."),
    ],
)
def test_the_eleventh_draws_identity_frames_outrank_fame(text: str, expected: str) -> None:
    assert _guard(text) == expected


def test_a_lowercase_name_at_birth_is_masked() -> None:
    # Masked, though as {LOCATION_1}: the place-of-birth reader claims a span after "birth:".
    text = "parent/guardian's mother's name at birth: kant (for account recovery)"
    assert "kant" not in _guard(text)


def test_a_lowercase_field_value_of_three_words_leaves_no_half() -> None:
    # The tenth draw's regression: "julio césar" masked, "castellanos" left behind.
    out = _guard("emergency contact: julio césar castellanos (mother)")
    assert not any(w in out for w in ("julio", "césar", "castellanos"))


def test_identity_frames_mask_nothing_when_the_rule_is_reverted(monkeypatch) -> None:
    """Negative control: the two identity-frame cues are what mask the famous names."""
    from vicary import name_candidates

    texts = ["The new kid in our class (his name is Trotsky) moved here from Ohio.",
             "Emergency contact: Thatcher (a neighbor)"]
    assert all("{NAME_1}" in _guard(t) for t in texts)
    for attr in ("_NAMED_AS_BEFORE", "_PERSON_FIELD_BEFORE"):
        monkeypatch.setattr(name_candidates, attr, re.compile(r"(?!)"))
    assert [_guard(t) for t in texts] == texts
