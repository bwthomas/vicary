"""The fixture and the gates as language-neutral data — the spec three ports share.

Why this module exists. The fixture is 54 frames of ground truth and the gates
are nine bars, and both lived only as Python literals. A TypeScript or Ruby port
that passed a fixture it *transcribed by hand* would prove nothing: the two
suites could disagree about what the right answer is and both stay green. So the
spec is emitted as JSON, once, from the implementation that defines it, and every
front door — Python included — runs against that file.

**The direction of truth, stated plainly.** The Python literals in
:mod:`vicary.eval.fixture` are the source; ``conformance/frames.json`` is the
export. Nothing here lets the JSON drift from them silently:
:mod:`tests.test_conformance` re-exports and compares byte-for-byte, so editing a
frame without running ``just sync-conformance`` fails the build. Generating the
file rather than moving the literals into it is the safer half of the same idea —
a generator cannot mistranscribe.

**Three layers, and they check different things.**

*Expectations* are semantic: this literal, of this entity type, must be masked or
must survive. They are what the fixture already asserted, and a port satisfying
them is a port that redacts the right things.

*Golden output* is exact: the byte string the reference arm produces, and the
placeholder tokens in order of first appearance. This is the layer that catches
what expectations cannot — **placeholder numbering**. Two implementations can
both mask "Deshawn" and "Marguerite" correctly and disagree about which becomes
``{NAME_1}``, because numbering follows iteration order over candidate spans. A
disagreement there breaks restoration across a service boundary, which is the one
property a cloud redaction API could not offer and the reason any of this exists.
So it is pinned as bytes, not described.

*Span translation* is arithmetic: given the masked bytes and the restore map,
where did each replacement come from, and what is a given offset in the other
coordinate system? Neither layer above constrains it — both are about WHAT is
masked and what it is called, and a port can reproduce every byte of both while
being unable to tell a host where to draw a highlight on the student's own
essay. It lives in ``conformance/spans.json``; see :func:`build_spans_document`.

Golden output is a snapshot of current behaviour, which means a legitimate
improvement to the detector will fail conformance until the snapshot is
regenerated. That is the intended cost: regenerating is one command and a diff a
human reads, and the alternative — a suite that tolerates output changes — cannot
detect the divergence it exists to detect.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import fields
from pathlib import Path
from typing import Any

from vicary import config
from vicary.eval import fixture as fx
from vicary.sources import (
    _ABBREVIATIONS,
    _MAX_PROXIMITY,
    ASSOCIATION_CUES,
    ASSOCIATION_TYPES,
    DEFAULT_ASSOCIATION_SETTINGS,
    DEFAULT_INTERACTION,
    DEFAULT_SOURCE_ASSOCIATIONS,
    DEFAULT_SOURCE_RULE,
    FUNCTION_WORDS,
    PROXIMITY_SENTENCE,
    SOURCE_RULES,
    DocumentSources,
    SourceAllowlist,
)

#: Schema version of the emitted document. Bumped when a *reader* would have to
#: change; a port refuses an unknown major rather than guessing, exactly as
#: :mod:`vicary.assets` refuses an unknown asset format.
DOCUMENT_VERSION = 1

#: The arm the golden output is produced by. Named in the document because a
#: golden string without its arm is unreproducible: `local-gazetteer-lowercase`
#: is the shippable configuration (candidate generation plus the offline
#: notability oracle plus the lowercase route), and it is what the gates measure.
#: A port implementing a different arm and comparing against these bytes is
#: measuring two changes at once.
REFERENCE_ARM = "local-gazetteer-lowercase"

#: Where the spec lives relative to the repository root. Not packaged: it is a
#: cross-language artifact of the repository, not of the Python distribution, and
#: a wheel that carried it would imply an installed copy was authoritative.
CONFORMANCE_DIRNAME = "conformance"
FRAMES_FILENAME = "frames.json"
GATES_FILENAME = "gates.json"
PRIMITIVES_FILENAME = "primitives.json"


def conformance_dir() -> Path | None:
    """The repo's ``conformance/`` directory, or ``None`` outside a checkout.

    ``None`` rather than a guess, and callers must treat it as "cannot run the
    conformance suite here" rather than "the suite passed" — an installed wheel
    has no repository to read the spec from, and a suite that quietly reports a
    pass on a missing spec is the failure this whole file guards against.
    """
    here = Path(__file__).resolve()
    for parent in here.parents:
        candidate = parent / CONFORMANCE_DIRNAME
        if candidate.is_dir():
            return candidate
    return None


# ---------------------------------------------------------------------------
# Export
# ---------------------------------------------------------------------------


def _span_to_json(span: fx.Span) -> dict[str, Any]:
    """One span, with defaulted fields omitted.

    Omission keeps the file readable — most spans set two of eight fields — and
    the reader below restores the same defaults, so a round-trip is exact.
    """
    out: dict[str, Any] = {"entity": span.entity, "literal": span.literal}
    defaults = {f.name: f.default for f in fields(fx.Span)}
    for name in ("verdict", "expect_count", "expect", "kept_by", "redacted_by",
                 "note"):
        value = getattr(span, name)
        if value != defaults[name]:
            out[name] = value
    return out


def _frame_to_json(frame: fx.Frame, group: str) -> dict[str, Any]:
    out: dict[str, Any] = {
        "frame_id": frame.frame_id,
        "group": group,
        "sentence": frame.sentence,
        "spans": [_span_to_json(s) for s in frame.spans],
    }
    if frame.held_out:
        out["held_out"] = True
    if frame.prompt_context:
        out["prompt_context"] = frame.prompt_context
    if frame.note:
        out["note"] = frame.note
    return out


def _groups() -> dict[str, tuple[fx.Frame, ...]]:
    return {
        "recall": fx.RECALL_FRAMES,
        "keep": fx.KEEP_FRAMES,
        "intersect": fx.INTERSECTION_FRAMES,
        "structured": fx.STRUCTURED_FRAMES,
    }


def _golden_for(frames: tuple[fx.Frame, ...]) -> dict[str, dict[str, Any]]:
    """Exact reference output per frame: the masked bytes and the numbering.

    Imported lazily because building the reference arm loads the 2.1 MB gazetteer,
    and every other function here is pure data movement that should stay cheap.
    """
    from vicary.eval.recall import build_redactor

    redactor = build_redactor(REFERENCE_ARM, None)
    golden: dict[str, dict[str, Any]] = {}
    for frame in frames:
        result = redactor._apply(frame.sentence, source="INPUT")
        alignment = fx.align(frame.sentence, result.text)
        # Placeholders in order of FIRST APPEARANCE, which is the numbering
        # contract a port has to reproduce. Recorded separately from `masked`
        # even though it is derivable from it, because a diff on this list names
        # the defect ("{NAME_1} and {NAME_2} are swapped") where a diff on a
        # whole sentence only shows that one exists.
        #
        # `align()` yields (placeholder_token, original_region) — element ZERO is
        # the token. Taking element one instead records the student's names as
        # "placeholders", which reads plausibly in a JSON diff and pins nothing:
        # the numbering this file exists to fix would be entirely unconstrained.
        seen: list[str] = []
        for placeholder, _ in alignment.pairs:
            if placeholder not in seen:
                seen.append(placeholder)
        golden[frame.frame_id] = {
            "masked": result.text,
            "placeholders": seen,
            # (placeholder_token, original_region) per emitted placeholder — the
            # restoration mapping. A port reproducing `masked` but not these has
            # numbered correctly and cannot put the words back.
            "mapping": [list(p) for p in alignment.pairs],
            "aligns": alignment.ok,
        }
    return golden


# ---------------------------------------------------------------------------
# The primitives layer — what a port checks BEFORE it can produce a frame
# ---------------------------------------------------------------------------
#
# `frames.json` scores finished output, which is the right final bar and a poor
# first one: a port with nothing implemented scores 0 of 35 and gets no signal at
# all about which of the forty-odd primitives underneath it is wrong. The first
# port paid that cost by hand — a throwaway probe that ran both implementations
# over a corpus and diffed the JSON, which found a real divergence (JavaScript's
# `\b` is ASCII-only where Python's is Unicode-aware) that no frame would have
# isolated. Every later port would otherwise re-derive the same expectations by
# hand, which is transcription, which is the thing this directory exists to avoid.
#
# So the probe becomes an export. Same direction of truth as the other two
# documents: the Python functions are the source, this is generated from them,
# and `tests/test_conformance.py` byte-compares the committed file against a fresh
# export so it cannot drift.
#
# It is deliberately NOT scored and NOT a gate. A port can be green here and mask
# nothing; the frames are still what says a port works. This layer only says which
# brick is crooked.

#: Coined first names no list has, one per clue word below.
_COINED = [a + b for a in ("Zorv", "Quib", "Plex", "Vrun", "Drosk", "Jub", "Kwist", "Trob")
           for b in ("ath", "ild", "omar", "esk", "undi", "arl", "ixo", "ebb", "onk", "ushi")]
#: Words places are named with, one per clue word below.
_PLACE_WORDS = ("Memorial Yellowstone Riverside Prairie Granite Beaver Buffalo Eagle "
                "Turkey Coyote Cottonwood Sandstone Pinewood Hillside Riverview Lakeview "
                "Oakwood Maplewood Sycamore Hickory Boulder Pebble Copper Quarry Veterans "
                "Centennial Pioneer Heritage Municipal Community Orchard Canyon Badger "
                "Bison Antelope").split()


def _clue_essay(clues: str, sentence: str, names: list[str]) -> str:
    """One ``sentence`` per clue, each about its own name, so no clue covers for another."""
    words = clues.split("|")
    return " ".join(sentence.format(clue=clue, name=name)
                    for clue, name in zip(words, names[:len(words)], strict=True))


#: Every word the landmark-surname frames read, by the sentence it decides.
_LANDMARK_CLUES = {
    "landmark_place_before": _clue_essay(
        "the|a|an|every|each|another|any|local|nearby|nearest|in|inside|"
        "across|explore|explores|explored|exploring|go to|goes to|going to|"
        "went to|gone to|drive to|drives to|drove to|driving to|trip to|trips to|"
        "hike to|biked to|travel to|travels to|traveled to|travelling to|camp at|"
        "camps on|camped by|camping near|fished at|fishing at|swims at|swimming at|"
        "swam at|hikes near|picnic at|picnics at|picnicked at|picnicking at|"
        "vacation at|vacationed at|party at|parties at|day at|weekend at|"
        "walk around|walks along|walked along|walking along|hiked to|hikes to|"
        "hiking to|bike to|bikes to|biking to|travelled to|traveling to|hike near|"
        "hiked by|hiking on|vacations at|vacationing at|live near|lives by|"
        "lived along|living around|house is near|home was by|school near|town near",
        "They {clue} {name} Park.", _COINED),
    "landmark_place_after": _clue_essay(
        "was crowded|is so closed|is very crowded|is really crowded|was too crowded|is a place|"
        "is an old park|is the big lake|is my river|is our bridge|is one of the falls|"
        "is one of my waterfalls|is one of our mountains|is a green island|is a valley|"
        "is a trail|is a tower|is a castle|is a spot|is the best place in Ohio|"
        "is a place where we play",
        "{name} Lake {clue}.", _COINED),
    "landmark_place_after_link": _clue_essay(
        "in|on|near|by|at|to|for|with|because|where|that|which|and|but|or|of|when|if|since|so|"
        "ever|around|from|I|we|you",
        "{name} Lake is a place {clue} others.", _COINED),
    "landmark_noun_not_place": _clue_essay(
        "a park ranger|the best trail runner|my mountain biking partner|a spot kicker|"
        "a girl from the lake|a boy at the park|a kid by the river|a kid near the bridge|"
        "a kid in the tower|a kid on the trail|a kid with the castle|a fan of the falls|"
        "a kid who the place|a kid that the park",
        "{name} Park is {clue}.", _COINED),
    "landmark_person_before": _clue_essay(
        "asked|told|texted|invited|thanked|hugged|talk to|talks with|talked to|talking to|"
        "spoke to|speak with|speaks to|speaking to|believe in|believed in|believes in|"
        "had faith in|had trust in|had confidence in|ran into|run into|running into|bump into|"
        "bumps into|bumped into|bumping into|partner|teammates are|classmate is|roommate was|"
        "friends were|buddy named|neighbor|neighbour called",
        "They {clue} {name} Park.", _PLACE_WORDS),
    "landmark_person_before_family": _clue_essay(
        "brother|sister|cousin|teacher|coach", "My {clue} {name} Park.", _PLACE_WORDS),
    "landmark_person_after": _clue_essay(
        "told|tells|asked|asks|replied|laughed|smiled|cried|yelled|shouted|whispered|texted|"
        "hugged", "{name} Park {clue} again.", _PLACE_WORDS),
    "landmark_object_before": _clue_essay(
        "at|in|on|of|near|by|from|to|around|along|into|through|inside|across|the|visit|visits|"
        "visited|visiting", "A sign {clue} {name} Park told us.", _PLACE_WORDS),
    "landmark_staff_after": _clue_essay(
        "staff|ranger|rangers|worker|workers|officials|employees|visitors|regulars|security|"
        "police", "They asked {name} Park {clue}.", _PLACE_WORDS),
    # Some titles name places too, but only a place frame says so.
    "landmark_title": "We hiked to Chief Mountain. We went to Coach Park. Sister Falls won.",
}


#: Every everyday word read as a surname; ``suffixes`` pins the three sets.
_EVERYDAY = (
    "young long short small best good low hard true back read call parent friend person "
    "weeks million look day may house high way place french english irish march june "
    "august do he her to see an so will still more just"
).split()


#: Texts every primitive is evaluated over. Chosen to exercise a named behaviour
#: each, not for coverage of English: an all-caps sentence, a shout inside
#: mixed-case prose, an opening quote, a hard-wrapped line that is not a heading,
#: our own placeholders, a curly possessive, an accented word, and one document
#: per capitalisation-habit state.
PRIMITIVE_CORPUS: dict[str, str] = {
    "empty": "",
    "plain": "My cousin Terrence Okonkwo came over that summer.",
    "honorific": "Mrs. Okonkwo taught us. Dr Ruiz did not.",
    "allcaps": "MY BEST FRIEND DESHAWN PRITCHARD WOULD NEVER.",
    "shout": "Then SLAM! the door closed and Marisol laughed.",
    "quoted": 'vivid words like "Giggles filled the school" stand out',
    "headings": (
        "Horse Families\n\nThe first horses were small. They lived in herds.\n\n"
        "Breeds I Like\n\nMy favourite is the Arabian."
    ),
    "wrapped": "The INternet as we know it today first\nappeared in a lab in Ohio.",
    # A heading's title case is no evidence, so a given-name word the body also
    # writes lower-case is a theme there ("Hope", "Love Conquers"); a relation in
    # the heading keeps it a name, and a surname left after trimming still goes.
    "theme_headings": (
        "Hope And Despair\n\nIn the novel by Charles Dickens, set in London, the "
        "hope fades.\n\nLove Conquers All\n\nThe love lasts for Oliver Twist."
    ),
    "relation_heading": (
        "My Sister Hope\n\nIn the novel by Charles Dickens, set in London, the hope fades."
    ),
    "surname_heading": (
        "Hope Mitchell\n\nIn the novel by Charles Dickens, set in London, the hope fades."
    ),
    "protected": "{NAME_1} met @PERSON2 and {LOCATION} last June.",
    "particle": "My inspiration, Vincent van Gogh, painted for years.",
    "initials": "J. R. R. Tolkien wrote it, and so did T.S. Eliot.",
    "hyphen": "Marguerite Delacroix-Whitfield and O'Brien were there.",
    "possessive": "Terrence's older brother, Narciso's friend, and Lincoln’s hat.",
    # The `\b` case. Python reads the diaeresis as a word character and emits
    # `na`; a reader whose word boundary is ASCII-only also emits `ve`.
    "accented": "naïve café Renée went home. i did too.",
    "lowercase_writer": "then terrence okonkwo showed up. i was so happy. we went home.",
    "bare_i": "The Dog barked at Marisol. i ran. Then Terrence came over.",
    "silent_prose": "Nothing here is capitalised mid sentence at all. It is only prose.",
    "inconsistent": (
        "My cousin Terrence came over. my aunt Marisol drove. "
        "we went to Akron. then Deshawn showed up. i was tired."
    ),
    "one_mark": "I met Marisol today. She was nice.",
    "two_marks": "I met Marisol today. I also saw Deshawn there.",
    # The rate asymmetry, as a pair one percentage point apart. Above the floor a
    # 8.3% drop rate reads as typos; below it a 9.1% rate is taken as the habit,
    # because there is no presence signal to weigh it against.
    "typo_capitaliser": (
        "Marisol went to Akron. She met Deshawn. They saw Terrence. We drove home. "
        "She waved. He smiled. They left. It rained. We slept. boy did we laugh. "
        "She called again. He answered."
    ),
    "below_floor": (
        "The dog barked. The cat ran. The bird flew. The fish swam. The cow mooed. "
        "The pig oinked. The hen clucked. The duck quacked. The goat bleated. "
        "The horse neighed. the sheep baaed."
    ),
    # The six entries below were added because a negative control survived
    # without them: each removes a rule from `find_candidates` that no corpus
    # text separated from its absence, so a port could drop the rule and pass.
    # The rule each one pins is named, because that is the only thing that says
    # why the text is worded the way it is.
    #
    # A bare seed that reaches no second token, and the same seed behind a
    # determiner. `_LOWERCASE_MIN_TOKENS` and the determiner guard.
    "determiner_seed": (
        "terrence and i stayed up late. the terrence okonkwo i knew moved away."
    ),
    # A lowercase span that would otherwise end on a particle.
    "lowercase_particle_tail": "marisol de and i went home. we stayed late.",
    # A single-quoted name: the trailing apostrophe is the closing quote, and
    # keeping it in the span eats the quotation mark out of the student's prose.
    "single_quoted": "He used words like 'Terrence' and 'Marisol' in the story.",
    # A hyphenated surname whose second half the writer left lowercase, followed
    # by another lowercase name. The lowercase route reaches *into* the
    # capitalised span here — the one shape where the two routes collide — and
    # emitting both would leave the inner placeholder's braces as debris.
    "hyphen_lowercase_tail": (
        "Marguerite Delacroix-marisol okonkwo waved at us. i waved back."
    ),
    # A capitalised possessive in a document whose habit is `lowercase`. The one
    # input that reaches the overlap guard, and it needs both halves: the `s` of
    # a possessive is a lowercase token sitting INSIDE a capitalised span (the
    # apostrophe is not a word character, so the lowercase scanner sees it), and
    # only a `lowercase` habit drops the corroboration requirement that would
    # otherwise reject the seed before the routes could collide. `possessive`
    # above has the first half and not the second.
    "possessive_lowercase_habit": "i saw Marisol's older brother. i waved back.",
    # The four below close the masking gates, on the same argument as the six
    # above: each removes a rule that no corpus text separated from its absence.
    #
    # A public landmark, which is the precedence table's only KEEP that reaches
    # the corpus. Without it the table's verdict can be ignored entirely and
    # nothing says so.
    "landmark": "We drove all the way to see the Lincoln Memorial.",
    # A relation attached to a name whose tier is NOT overridable. The refusal
    # must not fire here — a bare iconic surname has its own document-level rule
    # with its own guard, which is why the tier list excludes it.
    "iconic_relation": "My neighbor Robinson taught me how to throw a curveball.",
    # A full name the oracle keeps, and the bare surname it establishes later in
    # the same document. The shape literary analysis actually writes.
    "corroborated_surname": (
        "Richard Wright wrote that book. Wright knew exactly what he meant."
    ),
    # ...and the sentence-level exception to it: a neighbour who happens to share
    # the surname is not protected by the author's fame.
    "corroborated_surname_refused": (
        "Richard Wright wrote that book. Wright, who lives two doors down from "
        "us, taught me to throw."
    ),
    # A work title with a first-person relation attached in front of it, which
    # withdraws the title protection. Without this the refusal could be deleted
    # and every case still passed.
    "title_relation": "My neighbor Alice Adams walked me to the bus stop.",
    # ...and a title that IS the relation phrase, which is the other half of the
    # same rule and reads the writer's own capitals rather than the attachment.
    "title_is_relation": "My cousin Vinny came over that summer and never left.",
    "title_book": "I read To Kill a Mockingbird last year.",
    "title_nested": "The Lion King is my favourite film.",
    "title_curly": "We read Charlotte’s Web in class.",
    "title_lower": "i read to kill a mockingbird last year.",
    "title_none": "Nothing here matches any title at all.",
    # The two the mid-sentence rule needs, and it needs both. Without them no
    # corpus text tripped `capitalises_ordinary_words` at all, so a port could
    # have skipped the rule entirely and stayed green across every case here —
    # which is the shape of hole this block exists to close.
    #
    # A document that capitalises a word English never capitalises ("Then"),
    # carrying a lone mid-sentence capital no tier knows. The rule drops the
    # name; without the rule it is a candidate.
    "stray_capitaliser": (
        "i like to build Things at home and Then i show my class. "
        "we went to the Nantahala last summer."
    ),
    # ...and the control that says the gate reads orthography rather than
    # capitals in general: every capital here is one English requires — a month,
    # a weekday, a nationality, an honorific, a school's name — so the gate stays
    # shut and `Alvarez` survives. This is the leak that kept the rule switched
    # off until 0.2.10, pinned as a text every port must agree on.
    "orthographic_capitaliser": (
        "We stayed with the Alvarez family in July. On Friday Mrs. Ruiz took our "
        "class to Lincoln School and the Americans we met were kind."
    ),
    # A writer spelling stop words by ear: `sai`, `mai`, `ai`, `mi`
    # are all in the stand-in given-name tier, so before the register rule the
    # lowercase route masked "sai ai" and "mai clos" and the tier vouched for the
    # sentence-initial "Ai" and "Mi". "jeni sai" must still mask — a real seed may
    # reach a phonetic word — and "Maria de Cruz" keeps its interior particle.
    "phonetic_register": (
        "dey sai ai smel an so ai dont get mai clos dirtier. Ai cry. "
        "Mi mama sai no an mi brother sai it to. yestedei jeni sai mi hair is "
        "greasi. Maria de Cruz sai sorri."
    ),
    # A person whose surname is a landmark word: a first name, an initial, an
    # unknown first name and a title each outrank the word ending.
    "landmark_surname_person": (
        "Marisol Park is my best friend. Zorblatt Castle hugged me. M. Lake won. "
        "Mr. Bridge and Coach Wall clapped. Marisol Park’s dog barked."
    ),
    # ...and the control: a place frame, an ordinary first word and a town each
    # keep the landmark, and one framed mention answers for the whole essay.
    "landmark_surname_place": (
        "We hiked through Marisol Park. Marisol Park has swings. Zorblatt Castle "
        "was my favorite place. Memorial Park is big. We love Akron Lake."
    ),
    # A possessor is a person whatever stands before the name.
    "landmark_surname_possessor": (
        "We camped at Hope Lake. My friends live near Marisol Falls's house. "
        "My family loves Marisol Lake. We drove to Marisol Lake's dock."
    ),
    # Words only a person fits outrank an ordinary or listed first word, before the
    # name and after it...
    "landmark_surname_person_words": (
        "My teammate is Sunny Park. Memorial Wall told me a joke."
    ),
    # ...while "said" and "and I" fit a place too, the word right before the landmark
    # is the one looked up, and a line break is a space.
    "landmark_surname_place_words": (
        "We went to Yellowstone Park and I loved it. The sign on the way to visit Memorial "
        "Park told us to stop. I love Marisol Creek State Park. We camped at\nMarisol Lake."
    ),
    **_LANDMARK_CLUES,
    # An everyday word that is a surname right after a name or a title, one per word.
    "everyday_surname_listed": " ".join(
        f"I sat near Deshawn {w.capitalize()}." for w in _EVERYDAY),
    "everyday_surname_unlisted": " ".join(
        f"I sat near {a} {w.capitalize()}." for a, w in zip(_COINED, _EVERYDAY,
            strict=False)),
    "everyday_surname_titled": (
        "Mr. Long yelled. Coach Young's whistle broke. Uncle Will came. MR. LONG LEFT. "
        "Mr. New waved. We saw mr. long, mrs. day and mr. will. Then mr. and mrs. best came."
    ),
    "everyday_surname_starts": (
        "Zorvath Young won. Quibild Day told me. Quibomar Day of fun. Plexesk May won."
    ),
    "everyday_surname_edges": (
        "I met Deshawn Young's dog, 'Deshawn Best' and Deshawn Long-Smith. "
        "I saw Deshawn. Young kids ran. "
        "I met Marisol\nLong ago. I met Marisol  Small. I met DESHAWN Young and Deshawn YOUNG. "
        "I met Deshawn's Good dog, Deshawn’s Young dog and Deshawn Good-hearted. "
        "I met Deshawn Young Smith and J. Good. The College Work and Car-Free Day were fun."
    ),
    "everyday_surname_kept_head": (
        "I like Neil Young. We go to Akron High. In Robinson August is hot. I told Akron High. "
        "I met Akron Young. We saw the Milky Way. I met Marisol Day. I met Marisol Young. "
        "I met Coach High."
    ),
    "everyday_surname_trimmed_heading": (
        "Zorvath Kayaking Day\n\nIn the novel by Charles Dickens, set in London, "
        "the story is full of kayaking, and the kayaking lasts. I saw Zorvath there."
    ),
    # A sentence end, a date and a contraction each end the name before the word.
    "everyday_surname_boundaries": (
        "I want to be a Coach. Long days are normal. We told the Officer. Her car was blue. "
        "I went to see the Dr. He was nice. I asked the Dr. Will you come? Dr. Long and "
        "Mr. Will and Mx. Best came. Coach Young won. I emailed Deshawn March 3 and "
        "Deshawn May 12th, and Deshawn March won. I asked Deshawn He's coming."
    ),
    # A noun title or a street before the word, a full name after "Dr.", a year.
    "everyday_surname_noun_titles": (
        "He is a Dr. Young people trust him. I saw the Prof. He was nice. We live on Maple "
        "Dr. Back then it was quiet. Dr. Will Smith and Dr. An Tran came with my Dr. He "
        "Zhang. The Rev. Long won. I saw Deshawn March, 2024 and Deshawn May, 12, too."
    ),
    "everyday_surname_lowercase_noun_titles": (
        "the dr. may let us in. my dr. call was short. we like dr. long and mr. best."
    ),
    "everyday_surname_heading": "Deshawn Will Win\n\nI will win, and Deshawn knows I will.",
    # ...and the control: one spelling is a coincidence, not a register, so the
    # lowercase "mai nguyen" in otherwise lowercase prose is reached as before.
    "phonetic_one_spelling": (
        "after school i went to the park with mai nguyen and her brother. "
        "we played til dark."
    ),
}

#: Already-split spans, for the functions that take tokens rather than text.
PRIMITIVE_TOKEN_LISTS: dict[str, list[str]] = {
    "two_names": ["Terrence", "Okonkwo"],
    # Read by `trim_phonetic` against :data:`PRIMITIVE_PHONETIC`: a lone
    # spelled stop word, one leading a name, and one sitting inside a name as
    # a particle — which must survive.
    "phonetic_alone": ["Ai"],
    "phonetic_leading": ["Den", "Jake"],
    "phonetic_particle": ["Maria", "de", "Cruz"],
    "allcaps_run": ["My", "Best", "Friend", "Deshawn", "Pritchard", "Would", "Never"],
    "honorific_and_name": ["Mrs.", "Okonkwo"],
    "bare_honorific": ["Mrs."],
    "honorific_then_stop": ["Dr", "The"],
    "interior_stop": ["Coach", "Ruiz", "And", "Marisol"],
    "landmark": ["The", "Lincoln", "Memorial"],
    "civic": ["Akron", "Public", "Library"],
    "township": ["Springfield", "Township"],
    "org_suffix": ["Acme", "Inc."],
    "settlement": ["Akron"],
    "school": ["Westfield", "High", "School"],
    # The collision the precedence table exists to resolve: a real town whose
    # last token is a landmark suffix. Carried as a primitive because a port that
    # ordered the rows the other way would still pass every frame — the frame set
    # had no example of this shape for the detector's whole life, which is how
    # 383 real settlements leaked. See `precedence` below.
    "settlement_with_landmark_suffix": ["Allen", "Park"],
    "title_and_everyday_surname": ["Mr.", "Long", "Best"],
    "title_and_other_stop_word": ["Mr.", "New", "Okonkwo"],
    "title_and_all_caps_word": ["MR.", "LONG"],
    "settlement_with_org_suffix": ["Falls", "Church"],
}

#: Spans, for the relation-override predicates, which take ``(text, start, end)``
#: rather than a whole text or a token list. Carried as ``(text, needle)`` and
#: resolved to offsets at build time, so the committed file states the offsets a
#: port must use and no port has to reproduce this file's own index arithmetic.
#:
#: The set is what the piece-5 probe diffed the two languages over, kept rather
#: than thrown away: each id names the rule it separates, including the two
#: boundary cases that pin :data:`_RELATION_WINDOW` behaviourally (a cue 80
#: characters after the span is inside the window; one 92 characters after it is
#: not) and the two that pin the port's Unicode word-boundary spelling.
PRIMITIVE_SPAN_CASES: dict[str, tuple[str, str]] = {
    "kinship-possessive-mixed": (
        "My cousin Vinny came over that summer and never left.",
        "My cousin Vinny",
    ),
    "kinship-possessive-title": (
        "We stayed with the Alvarez family in July. My Cousin Vinny is my favorite movie and "
        "I have seen it four times.",
        "My Cousin Vinny",
    ),
    "kinship-possessive-lower": (
        "my cousin vinny is my favorite movie and i have seen it four times.",
        "my cousin vinny",
    ),
    "kinship-full-name": (
        "We stayed with the Alvarez family in July. My cousin Vinny Delgado came over that "
        "summer and never left.",
        "My cousin Vinny Delgado",
    ),
    "neighbour-appositive": (
        "Jackie Robinson broke the color line in 1947. Robinson, who lives two doors down "
        "from us, taught me how to throw.",
        "Robinson, who",
    ),
    "neighbour-bare-surname": (
        "Jackie Robinson broke the color line in 1947. Robinson, who lives two doors down "
        "from us, taught me how to throw.",
        "Robinson",
    ),
    "relation-before-attached": (
        "My neighbor Alice Adams walked me to the bus stop every morning that whole year.",
        "Alice Adams",
    ),
    "relation-after-appositive": (
        "Alice Adams, my next-door neighbor, drove us all the way there.",
        "Alice Adams",
    ),
    "relation-after-who-is": (
        "Alice Adams, who is my neighbor, drove us all the way there.",
        "Alice Adams",
    ),
    "relation-after-who-was": (
        "Alice Adams, who was my coach, drove us all the way there.",
        "Alice Adams",
    ),
    "relation-after-no-comma": (
        "Alice Adams my neighbor drove us all the way there.",
        "Alice Adams",
    ),
    "first-person-alone-keeps": (
        "I read Harry Potter with my little brother over the summer holiday.",
        "Harry Potter",
    ),
    "attachment-alone-keeps": (
        "Atticus Finch, a father who taught me to look away from nothing.",
        "Atticus Finch",
    ),
    "character-described-by-relation": (
        "Peter Parker lives with his aunt in a small apartment in Queens.",
        "Peter Parker",
    ),
    "modifiers-zero": (
        "My friend Deshawn Pritchard stayed after class to finish it.",
        "Deshawn Pritchard",
    ),
    "modifiers-one": (
        "My best friend Deshawn Pritchard stayed after class to finish it.",
        "Deshawn Pritchard",
    ),
    "modifiers-two": (
        "My old soccer coach Deshawn Pritchard stayed after class to finish it.",
        "Deshawn Pritchard",
    ),
    "modifiers-three-too-many": (
        "My very old soccer coach Deshawn Pritchard stayed after class to finish it.",
        "Deshawn Pritchard",
    ),
    "modifier-capitalised-not-swallowed": (
        "My Old soccer coach Deshawn Pritchard stayed after class to finish it.",
        "Deshawn Pritchard",
    ),
    "our-possessive": (
        "Our coach Bramwell made us run laps until it got dark.",
        "Bramwell",
    ),
    "proximity-first-person": (
        "Alice Adams, who lives two doors down from us, walked me to the bus stop.",
        "Alice Adams",
    ),
    "proximity-no-first-person": (
        "Alice Adams, who lives two doors down from the school, walked to the bus stop.",
        "Alice Adams",
    ),
    "proximity-in-my-class": (
        "Alice Adams, who is in my class, walked me to the bus stop every morning.",
        "Alice Adams",
    ),
    "proximity-across-the-street": (
        "Alice Adams, who lives across the street from me, walked me to the bus stop.",
        "Alice Adams",
    ),
    "sentence-break-stops-scan": (
        "Alice Adams walked to the bus stop. My cousin was there too on that morning.",
        "Alice Adams",
    ),
    "window-boundary-inside": (
        "Alice Adams walked me all the way to the bus stop on that cold morning, my cousin "
        "said later.",
        "Alice Adams",
    ),
    "window-boundary-outside": (
        "Alice Adams walked me all the way to the bus stop on that very cold winter morning "
        "again and again, my cousin said later.",
        "Alice Adams",
    ),
    "boundary-before-accented": (
        "naïmy cousin Terrence came over that summer and never left the house.",
        "Terrence",
    ),
    "boundary-after-accented": (
        "Alice Adams, my cousinä came over that summer and never left the house.",
        "Alice Adams",
    ),
    "boundary-before-ascii-run": (
        "roomy cousin Terrence came over that summer and never left the house.",
        "Terrence",
    ),
    "curly-apostrophe-modifier": (
        "My mom’s friend Alice Adams walked me to the bus stop every morning.",
        "Alice Adams",
    ),
    "single-token-span": (
        "My cousin Vinny came over that summer and never left.",
        "Vinny",
    ),
    "relation-cue-plural": (
        "My cousins Alice Adams and Deshawn came over that summer.",
        "Alice Adams",
    ),
    "no-relation-anywhere": (
        "Vincent van Gogh painted the sunflowers in Arles during that year.",
        "Vincent van Gogh",
    ),
    "title-leads-two-modifiers": (
        "My Best Friend Anne Frank is the book I read last spring for class.",
        "My Best Friend Anne Frank",
    ),
    "title-leads-mixed-case": (
        "My best Friend Anne Frank is the book I read last spring for class.",
        "My best Friend Anne Frank",
    ),
    "hero-is-not-a-cue": (
        "My hero Abraham Lincoln freed the slaves and saved the whole union.",
        "Abraham Lincoln",
    ),
    "favourite-is-not-a-cue": (
        "My favorite author Alice Adams wrote a book I read last spring.",
        "Alice Adams",
    ),
    "span-at-text-start": (
        "Robinson, my neighbor, taught me how to throw a curveball that year.",
        "Robinson",
    ),
    "span-at-text-end": (
        "The best throw I ever saw came from my neighbor Robinson",
        "Robinson",
    ),
    "newline-stops-clause": (
        "Alice Adams walked to the bus stop\nMy cousin was there too on that morning.",
        "Alice Adams",
    ),
    "teacher-cue": (
        "My teacher Mrs. Okonkwo taught me the trick with the index cards.",
        "Mrs. Okonkwo",
    ),
    "grandmother-cue": (
        "My grandmother Marisol Ybarra told me that story every single summer.",
        "Marisol Ybarra",
    ),
    "window-cue-at-80-inside-90": (
        "Alice Adams walked me to the bus stop every single morning of that whole long cold "
        "winter, my cousin said later.",
        "Alice Adams",
    ),
    "window-cue-at-92-outside-90": (
        "Alice Adams walked me to the bus stop every single morning of that whole long and "
        "very cold winter that year, my cousin said later.",
        "Alice Adams",
    ),
}


#: Single tokens for the stoplist predicate, each standing for a rule rather than
#: a word: a clitic, a curly clitic, an un-apostrophized spelling, a bare clitic.
PRIMITIVE_STOP_TOKENS: tuple[str, ...] = (
    "The", "the", "Mrs.", "Mrs", "I'm", "I’m", "As", "Terrence", "Okonkwo",
    "im", "dont", "thats", "n't", "'s", "Dr", "Coach", "SLAM", "a", "A",
    "Won't", "Won’t", "he'd", "'", "It's", "Favorite", "favorite", "I",
    # The six that separate `is_stop` from `is_never_capitalised`. Every one is
    # a stop word, and every one is a word English capitalises correctly
    # mid-sentence — a month, a weekday, a nationality, an honorific, and the
    # two nouns that sit inside "Lincoln School" and "my Dad". A port that
    # split the lexicon on a thematic line rather than an orthographic one
    # passes every other case in this file and disagrees here.
    "July", "Friday", "Americans", "Mrs", "School", "Dad",
)

#: The stand-in oracles, emitted as data so every port wires the SAME ones.
#: Real gazetteer tiers cannot be used here: they are 2.1 MB of asset, and a
#: primitive that disagrees would then be indistinguishable from a tier lookup
#: that disagreed. Semantics, which a port must implement exactly:
#:
#: * ``is_settlement(name)``   -> ``name.lower()`` is in ``settlements``
#: * ``is_title(text)``        -> ``text.lower()``, curly apostrophes folded to
#:                                ``'``, is in ``titles``
#: * ``is_title_prefix(key)``  -> some entry of ``titles`` equals ``key`` or
#:                                starts with ``key + " "``
PRIMITIVE_SETTLEMENTS: tuple[str, ...] = (
    "acme inc.", "akron", "akron public library", "allen park", "falls church",
    "springfield township", "westfield high school",
)
#: ``alice adams`` and ``my cousin vinny`` are the two that carry the relation
#: refusal: a novel whose title is an ordinary person's name, and a film whose
#: title is a kinship phrase. Both are real entries in the shipped title tier and
#: both are the shape the refusal exists for — without them in this list the
#: refusal can be deleted and every case here still passes.
PRIMITIVE_TITLES: tuple[str, ...] = (
    "alice adams", "charlotte's web", "my cousin vinny", "the lion",
    "the lion king", "to kill a mockingbird",
)

#: The given-name tier, as a stand-in. Supplying this is what turns the lowercase
#: route on, so a port handed the same seven tokens either reaches
#: "terrence okonkwo" in ``lowercase_writer`` or does not — and the difference is
#: a candidate rather than a count. It also feeds the corroboration guard, which
#: is the arm that *removes* capitalised candidates, so the same list is exercised
#: in both directions.
#:
#: * ``is_given(token)`` -> ``token.lower()`` is in ``given_names``
PRIMITIVE_GIVEN_NAMES: tuple[str, ...] = (
    "ai", "deshawn", "hope", "jeni", "love", "mai", "marguerite", "marisol", "mi", "narciso",
    "renée", "sai", "terrence", "vincent",
)

#: The document-level phonetic set ``trim_phonetic`` is evaluated under, fixed
#: rather than derived so the case tests `_trim` and nothing upstream of it.
#: `phonetic_function_words` is its own case, over the corpus.
PRIMITIVE_PHONETIC: frozenset[str] = frozenset({"ai", "de", "den"})

#: The notability *tier* oracle, as a stand-in — see
#: :data:`~vicary.name_candidates.CORROBORATING_TIER`. Only ``full_name`` may
#: establish a surname, so the settlements are carried here too, spelling the tier
#: that must NOT: a port that folded these two into one boolean would let "Akron"
#: license a classmate's bare surname, which is the defect the tier oracle exists
#: to prevent and which no boolean case above can show.
#:
#: * ``tier(name)`` -> ``"full_name"`` if ``name.lower()`` is in ``full_names``,
#:   ``"iconic_short"`` if it is in ``iconic_surnames``, ``"place"`` if it is in
#:   ``settlements``, otherwise ``"not_notable"`` — checked in that order
#: * ``is_notable(name)`` -> ``tier(name) != "not_notable"``
PRIMITIVE_FULL_NAMES: tuple[str, ...] = (
    "neil young",
    "j. r. r. tolkien", "narciso rodriguez", "richard wright", "t.s. eliot",
    "vincent van gogh",
)

#: The `iconic_short` tier: a bare surname famous enough to stand alone. Carried
#: because it is the tier a first-person relation may NOT override — it has its
#: own document-level rule and its own guard — so it is what separates the
#: overridable-tier check from a port that refuses every keep it can reach.
PRIMITIVE_ICONIC_SURNAMES: tuple[str, ...] = ("robinson",)

#: The ``keep`` set, as a stand-in for the assignment prompt's own names. Both
#: entries appear in the corpus in their bare form AND with a possessive tail, so
#: the arm that folds "Narciso's" into the keep is separated from one that matches
#: the citation form only — which was a live over-fire, not a hypothetical.
PRIMITIVE_KEEPS: tuple[str, ...] = ("Marisol", "Narciso")

#: Names for the surname-folding functions, which take a name rather than a text
#: or a token list. Each entry is here for a shape rather than for coverage: the
#: possessive that folds to the citation form, the particle run that yields two
#: forms, the three-particle run that yields three, the mononym that yields none,
#: the honorific-led and first-name-led spans that must NOT reduce to a bare
#: surname key, and the curly apostrophe a port reading only ``'`` gets wrong.
PRIMITIVE_NAME_FORMS: tuple[str, ...] = (
    "Richard Wright", "Wright", "Wright's", "Wright’s", "Vincent van Gogh",
    "van Gogh", "de la Cruz", "Coach Wright", "Priya Wright", "Mrs. Okonkwo",
    "T.S. Eliot", "",
)


#: What `LiteraryEvidence` is asked, as `(text, name, window)`. Distances are exact
#: (the cue is N words away), because a port that is off by one still passes every
#: frame. `None` is the whole document.
#: Texts whose first word is the span :func:`name_candidates.leads_a_clause` reads
#: after: a reporting verb, an action verb, an adverb then a verb, an -ly word
#: then a verb, a too-short "-ly", a plural-noun form left out, a tab, a
#: possessive tail on the verb, punctuation, and nothing at all.
PRIMITIVE_CLAUSE_QUESTIONS: tuple[str, ...] = (
    "Horus said, hello",
    "Zorvath walked home",
    "Zorvath always finishes",
    "Velmira quickly walked",
    "Velmira fly walked",
    "Boisterous laughs rang",
    "Odin\tsaid nothing",
    "Odin said's",
    "Odin, said",
    "Odin",
    "Technology changes everything",
    "Odin never",
    "Odin seriously considered",
)
#: Words the mask-unless-vouched rule asks the measured lexicon about. Don and
#: Bob are names English capitalises; Will and Hope are words it does not.
PRIMITIVE_COMMON_LOWER_CASE_QUESTIONS: tuple[str, ...] = (
    "Don", "Bob", "Will", "Hope", "Laughter", "Tears", "Instinct", "Hope's",
    "Iv", "Horus",
)


#: (text, place_of_birth_keep): which spans a first-person birth or origin cue masks.
#: City-states typed as a first-level division (Berlin, Tokyo) and "Washington" keep.
PRIMITIVE_PLACE_QUESTIONS: tuple[tuple[str, str], ...] = (
    *(("I was born in China.", level) for level in ("state", "country", "none")),
    *(("I was born in Ohio.", level) for level in ("state", "country", "none")),
    *(("I was born in Cook County.", level) for level in ("state", "country", "none")),
    *(("I was born in Joplin.", level) for level in ("state", "country", "none")),
    *(("I grew up in Mexico City.", level) for level in ("state", "none")),
    *(("I am from New South Wales.", level) for level in ("state", "country")),
    *(("I am from Jalisco.", level) for level in ("state", "country")),
    *(("I was born in Georgia.", level) for level in ("state", "country")),
    *(("I was born in Berlin.", level) for level in ("state", "country")),
    ("I was born in Washington.", "state"),
    ("I was born in Ohio.", "STATE"),
    ("I was born in Ohio.", "Country"),
    ("I am from Texas, but I was born in Joplin.", "state"),
    ("I am from Texas, but I was born in Joplin.", "none"),
    ("I was born in May 2009.", "state"),
)
#: Values the option refuses: an unknown level and every non-string.
PRIMITIVE_PLACE_REFUSALS: tuple[object, ...] = ("County", "states", "", 3, None, True, ["state"])

#: The fame dial: guard-native output at each ``full_name_min_sitelinks`` level.
#: Bands in the shipped fame asset: Obama 200, Rosa Parks 100, Jackie Robinson 50,
#: Malcolm Gladwell 20. The Robinson pair checks a dialled-out name does not
#: corroborate its bare surname.
PRIMITIVE_FAME_TEXTS: tuple[str, ...] = (
    "Rosa Parks refused to give up her seat on the bus.",
    "Jackie Robinson played for the Dodgers. Robinson stole home that year.",
    "Malcolm Gladwell writes about outliers.",
    "Barack Obama gave a speech.",
)
PRIMITIVE_FAME_REFUSALS: tuple[object, ...] = (15, 0, "20", 20.0, None, True, 400)


PRIMITIVE_LITERARY_QUESTIONS: tuple[tuple[str, str, int | None], ...] = (
    *(("The myth one two three Thor left.", "Thor", w) for w in (0, 3, 4, None)),
    *(("Thor one two three four novel.", "Thor", w) for w in (4, 5, None)),
    ("Thor left. Then a b c d e f g the gods met Thor.", "Thor", 4),
    ("The god Thor’s hammer fell.", "Thor", 4),
    ("The god Thor's hammer fell.", "Thor’s", 4),
    ("We prayed to God and Thor sat down.", "Thor", None),
    ("Oh my god, Thor was late.", "Thor", None),
    ("Thor is a good character.", "Thor", None),
    ("Thor is the main character.", "Thor", 4),
    ("A legendary chapter about Thor.", "Thor", None),
    ("Thor met Krishna.", "Thor", None),
    ("The Great Gatsby is long. Gatsby waits.", "Gatsby", 0),
    ("Jay Gatsby waits.", "Gatsby", 0),
    ("The myth is old.", "Thor", 4),
    ("", "Thor", 4),
    # A cue's possessive vouches; a name's own possessive never does.
    ("The poet's Thor fought the giants.", "Thor", 4),
    ("The author’s Thor fought the giants.", "Thor", 4),
    ("The authors' Thor fought the giants.", "Thor", 4),
    ("In god's hall Thor sat down.", "Thor", 4),
    ("In God's hall Thor sat down.", "Thor", 4),
    ("Thor's mom and Krishna went home.", "Krishna", 4),
    # A longer name reaches five words, the bare name first or last; six never vouch.
    ("Thor one two three four left.", "Thor", 0),
    ("We read one two three four Thor today.", "Thor", 0),
    ("Thor uno dos tres cuatro cinco left.", "Thor", 0),
    ("We read uno dos tres cuatro cinco Thor today.", "Thor", 0),
    # Every cue word, spelled out rather than read from the code, and "hero" is none.
    *((f"Thor and one {cue} ran.", "Thor", 4) for cue in (
        "myth", "myths", "mythology", "mythological", "god", "gods", "goddess",
        "goddesses", "deity", "deities", "legend", "legends", "epic", "novel", "novels",
        "novella", "poem", "poems", "poet", "playwright", "author", "authors",
        "protagonist", "antagonist", "character", "characters", "narrator", "hero",
    )),
)
#: A classmate named for a figure, in a sentence with no cue: every port redacts each
#: name in the frame with no identity, and the names left showing must be these.
PRIMITIVE_CLASSMATE_FRAME = "Yesterday {name} and I walked home from school together."
PRIMITIVE_CLASSMATE_NAMES: tuple[str, ...] = tuple("""
Krishna Lakshmi Parvati Rama Sita Indra Arjuna Shiva Ganesh Durga Kali Vishnu Lakshman
Hanuman Radha Saraswati Surya Agni Uma Devi Ravi Arun Karna Bhima Nala Damayanti Savitri
Ganga Yamuna Kama Min Mei Lin Wei Guan Yu Nuwa Fuxi Mulan Juno Hera Apollo Thor Loki Odin
Freya Frigg Balder Calliope Clio Ariadne Persephone Achilles Nike Athena Artemis Diana
Venus Mars Mercury Minerva Aurora Luna Penelope Hector Helen Paris Ajax Jason Medea
Electra Orion Atlas Iris Phoebe Daphne Echo Narcissus Psyche Cupid Pandora Hermes Zeus
Ares Gaia Rhea Leda Cassandra Andromeda Perseus Theseus Odysseus Ulysses Aeneas Dido
Thalia Selene Eos Hebe Hestia Demeter Dionysus Pan Midas Osiris Isis Horus Anubis Ra Set
Bes Maui Pele Gatsby Romeo Juliet Ophelia Portia Othello Hamlet Atticus Scout Heathcliff
Darcy Elizabeth Beowulf Gilgamesh Merlin Arthur Lancelot Galahad Tristan Isolde Sinbad
Aladdin Homer Virgil Dante
""".split())
#: Sources the allowlist cases below read. "Daniel" is only ever the front of a longer
#: name, "Boone" also stands alone, "hope" is an ordinary word, "Ra" is two letters.
PRIMITIVE_SOURCES: tuple[str, ...] = (
    "Thor’s hammer was made by dwarves in a house. The giants feared Thor, and Ra never "
    "met him.",
    "Daniel Boone walked to Kentucky. Boone had hope. Hope is free. Zoë O'Brien "
    "wrote the poem.\nAkron, Ohio makes tires, and Akron is on the Cuyahoga River.",
    # A companion ("his mentor Don"), an owner ("godmother Katie’s farm"), a planet
    # and a full name, for the association cases that keep a source's own people.
    "His mentor Don Reist invited him to go to Europe. Luke and Don signed up. "
    "Her godmother Katie’s farm had cattle. Venus is a sister planet. Jim Garvin studied it. "
    "The farmer saw May at the fair.",
)

def _source_question(row: tuple) -> tuple:
    """A :data:`PRIMITIVE_SOURCE_QUESTIONS` row with its associations and settings filled in."""
    text, name, rule, *rest = row
    return text, name, rule, rest[0] if rest else (), rest[1] if len(rest) > 1 else {}


#: ``(essay, name, rule)``, then optionally ``associations``, then optionally ``settings``.
_ROLE = ("familial", "social", "academic", "professional")

PRIMITIVE_SOURCE_QUESTIONS: tuple[tuple, ...] = (
    ("Thor is brave.", "Thor", "strict"),
    ("Thor's brave.", "Thor's", "strict"),
    ("i like thor", "thor", "strict"),
    ("Ra is the sun.", "Ra", "strict"),
    ("Loki is sly.", "Loki", "strict"),
    ("Loki is sly.", "Loki", "every"),
    ("Hope is free.", "Hope", "every"),
    ("Daniel was brave.", "Daniel", "strict"),
    ("Daniel was brave.", "Daniel", "every"),
    ("Daniel Boone was brave.", "Daniel Boone", "strict"),
    ("Boone was brave.", "Boone", "strict"),
    ("Zoë O'Brien wrote it.", "Zoë O'Brien", "strict"),
    ("Thor is brave. My friend Thor left.", "Thor", "strict"),
    ("Thor is brave. My friend Thor left.", "Thor", "every"),
    ("Thor and I walked home.", "Thor", "strict"),
    ("Thor and icicles.", "Thor", "strict"),
    ("Me and Thor walked home.", "Thor", "strict"),
    ("Some and Thor walked home.", "Thor", "strict"),
    ("Akron makes tires.", "Akron", "strict"),
    ("I live in Akron.", "Akron", "strict"),
    ("My family moved to Akron.", "Akron", "strict"),
    ("We’re from Akron.", "Akron", "strict"),
    ("People live in Akron.", "Akron", "strict"),
    ("I read it. People live in Akron.", "Akron", "strict"),
    # The associations: each case once without the type and once with it.
    ("I lent my calculator to Thor.", "Thor", "strict"),
    ("I lent my calculator to Thor.", "Thor", "strict", _ROLE),
    ("I borrowed my old notes from Thor.", "Thor", "strict", _ROLE),
    ("Thor told me a joke.", "Thor", "strict"),
    ("Thor told me a joke.", "Thor", "strict", _ROLE),
    ("Thor, my lab partner, left.", "Thor", "strict", _ROLE),
    ("My older brother, Thor, left.", "Thor", "strict", _ROLE),
    ("I read about Thor.", "Thor", "strict", _ROLE),
    ("Thor told the giants.", "Thor", "strict", _ROLE),
    ("Thor sat at lunch.", "Thor", "strict"),
    ("Thor sat at lunch.", "Thor", "strict", ("setting",)),
    ("Thor sat at lunch.", "Thor", "strict", _ROLE),
    ("Thor fought the giants.", "Thor", "strict", ("setting",)),
    ("Thor’s house was big.", "Thor", "strict", ("setting",)),
    ("Thor fought. We ate lunch.", "Thor", "strict", ("setting",)),
    ("Thor told me at lunch.", "Thor", "strict", _ROLE + ("setting",)),
    # The school-life sentence starts after the previous one ends.
    ("We ate lunch. Thor fought.", "Thor", "strict", ("setting",)),
    # A relation term right beside the name fires even when the sources use the term
    # ("mentor" is in the third source), where only the sentence-wide cue would not.
    ("My mentor Thor came.", "Thor", "strict"),
    ("My mentor Thor came.", "Thor", "strict", _ROLE),
    ("Thor, my mentor, left.", "Thor", "strict"),
    ("Thor, my mentor, left.", "Thor", "strict", _ROLE),
    ("My mentor saw that Thor came.", "Thor", "strict", _ROLE),
    # A companion the source names acts on the writer in a retelling when the sentence
    # shares a word with the source's sentences about them; not otherwise.
    ("I was excited when Don asked me to go with him.", "Don", "strict", _ROLE),
    # The source's "mentor" is professional; the companion holds with only familial on.
    ("I was excited when Don asked me to go with him.", "Don", "strict", ("familial",)),
    ("Don called me about the math homework.", "Don", "strict", _ROLE),
    ("I showed Don my outline.", "Don", "strict", _ROLE),
    # An owner ("godmother Katie’s farm") is not a companion.
    ("Katie asked me to go to the farm.", "Katie", "strict", _ROLE),
    # A source word after the relation term makes it a description, not a relation.
    ("We are exploring Venus our sister planet.", "Venus", "strict"),
    ("We are exploring Venus our sister planet.", "Venus", "strict", _ROLE),
    ("We are exploring Venus our sister now.", "Venus", "strict", _ROLE),
    ("We are exploring Venus our sister, who glows.", "Venus", "strict", _ROLE),
    # A full name answers only to the cues beside it, not to a relation in its sentence.
    ("My cousin says it is fake, from Jim Garvin.", "Jim Garvin", "strict", _ROLE),
    ("Jim Garvin asked me.", "Jim Garvin", "strict", _ROLE),
    ("My cousin says Don is wrong.", "Don", "strict", _ROLE),
    # "named", and a relation after the name with "was".
    ("My friend named Thor came.", "Thor", "strict", _ROLE),
    ("Thor was my cousin.", "Thor", "strict"),
    ("Thor was my cousin.", "Thor", "strict", _ROLE),
    # Up to two words between the name and what it does to the writer, not three.
    ("Thor really quickly helped me.", "Thor", "strict", _ROLE),
    ("Thor very really quickly helped me.", "Thor", "strict", _ROLE),
    # The writer's action is read in the last 70 characters before the name: the
    # same four words after "lent" are caught at 68 characters and missed at 71.
    (
        "I lent indistinguishably incomprehensible counterrevolutionaries to Thor.",
        "Thor",
        "strict",
        _ROLE,
    ),
    (
        "I lent indistinguishably incomprehensibility counterrevolutionaries to Thor.",
        "Thor",
        "strict",
        _ROLE,
    ),
    # An abbreviation's period and a decimal point do not end a sentence, so the
    # relation in the sentence still reaches the name after them.
    ("My cousin saw Dr. Thor.", "Thor", "strict", _ROLE),
    ("My cousin saw Thor.", "Thor", "strict", _ROLE),
    ("My cousin asked Prof. Thor.", "Thor", "strict", _ROLE),
    ("My cousin plays tag vs. Thor.", "Thor", "strict", _ROLE),
    ("My cousin, e.g. Thor, came.", "Thor", "strict", _ROLE),
    ("My cousin, i.e. Thor, came.", "Thor", "strict", _ROLE),
    ("My cousin got 3.5 hours with Thor.", "Thor", "strict", _ROLE),
    ("My cousin got 3. Thor got 4.", "Thor", "strict", _ROLE),
    ("My cousin saw Mr. Thor. He was kind.", "Thor", "strict", _ROLE),
    # A newline ends a sentence and stops the words between a relation and its name.
    ("My cousin saw it.\nThor came.", "Thor", "strict", _ROLE),
    ("I lent it to Thor.", "Thor", "strict", _ROLE),
    ("I lent it\nto Thor.", "Thor", "strict", _ROLE),
    ("Thor helped me.", "Thor", "strict", _ROLE),
    ("Thor\nhelped me.", "Thor", "strict", _ROLE),
    # A hyphen or an apostrophe joins the words between a relation and its name.
    ("I lent well-made pens to Thor.", "Thor", "strict", _ROLE),
    ("I lent teacher's pens to Thor.", "Thor", "strict", _ROLE),
    ("I lent teacher’s pens to Thor.", "Thor", "strict", _ROLE),
    # The 70-character cut drops a word it split: "awe" is not "we".
    (
        "ax awe lent bbbbbbbbbbbbbb bbbbbbbbbbbbbb bbbbbbbbbbbbbb bbbbbbbbbbbbbbbb Thor came.",
        "Thor",
        "strict",
        _ROLE,
    ),
    (
        "ax we lent bbbbbbbbbbbbbb bbbbbbbbbbbbbb bbbbbbbbbbbbbb bbbbbbbbbbbbbbbb Thor came.",
        "Thor",
        "strict",
        _ROLE,
    ),
    # A role cue beside the name ties it in any case; a sentence-wide clue only a capital.
    ("My friend thor came.", "Thor", "strict", _ROLE),
    ("My friend THOR came.", "Thor", "strict", _ROLE),
    ("My friend Thor came.", "Thor", "strict", _ROLE),
    ("Thor is brave. thor is my friend.", "Thor", "strict", _ROLE),
    ("Thor is brave. Thor helped me.", "Thor", "strict", _ROLE),
    # A lower-case English word ("may") ties only capitalised mid-sentence; "don" isn't one.
    ("My friend may came.", "May", "strict", _ROLE),
    ("May helped me.", "May", "strict", _ROLE),
    ("My friend May came.", "May", "strict", _ROLE),
    ("My friend don came.", "Don", "strict", _ROLE),
    ("Don helped me.", "Don", "strict", _ROLE),
    # The 70-character writer-action window cuts inside "rabbi": its tail "i" is no writer.
    (
        "The rabbi lent ccccccccccccccc ccccccccccccccc ccccccccccccccc cccccccccccccc Thor came.",
        "Thor",
        "strict",
        _ROLE,
    ),
    # A later writer action ties every mention; a possessive mention still counts.
    ("Thor fought. I lent my calculator to Thor.", "Thor", "strict", _ROLE),
    ("Thor’s mom told me.", "Thor", "strict", _ROLE),
    ("Thor's mom told me.", "Thor", "strict", _ROLE),
    # "İ" lower-cases to two characters and "K" (Kelvin) is not a "K": neither
    # shifts a word window or ties a name by its case folding.
    (
        "İİİİ İİİİ a b c my cousin a Thor came.", "Thor", "strict", _ROLE,
        {"familial": {"proximity": 3}},
    ),
    ("My friend Lu\u212Ae came.", "Luke", "strict", _ROLE),
    # The same folding in a context window and inside a "my … relation" span.
    (
        "Thor sat \u0130\u0130\u0130\u0130 \u0130\u0130\u0130\u0130 at lunch.", "Thor", "strict",
        ("setting",), {"setting": {"proximity": 5}},
    ),
    (
        "Thor sat \u0130\u0130\u0130\u0130 \u0130\u0130\u0130\u0130 at lunch.", "Thor", "strict",
        ("setting",), {"setting": {"proximity": 4}},
    ),
    ("My \u0130\u0130\u0130\u0130 cousin Thor came.", "Thor", "strict", _ROLE),
    ("My \u212Aind cousin Thor came.", "Thor", "strict", _ROLE),
    ("My kind cousin Thor came.", "Thor", "strict", _ROLE),
    ("My friend Luke came.", "Luke", "strict", _ROLE),
    # A caller's word list replaces that one list and leaves the others.
    ("My sidekick Thor came.", "Thor", "strict", _ROLE),
    ("My sidekick Thor came.", "Thor", "strict", _ROLE, {"social": {"terms": ("sidekick",)}}),
    (
        "I lent my calculator to Thor.", "Thor", "strict", _ROLE,
        {"social": {"terms": ("sidekick",)}},
    ),
    (
        "I zapped my notes to Thor.", "Thor", "strict", _ROLE,
        {"interaction": {"writer_actions": ("zapped … to",)}},
    ),
    (
        "Thor zapped me.", "Thor", "strict", _ROLE,
        {"interaction": {"actions_on_writer": ("zapped",)}},
    ),
    ("Thor sat at our lunch.", "Thor", "strict", ("setting",), {"setting": {"terms": ("recess",)}}),
    (
        "Thor sat at our recess.", "Thor", "strict", ("setting",),
        {"setting": {"terms": ("recess",)}},
    ),
    # "my" + a relation word anywhere in the sentence, unless the sources use that word.
    ("My cousin called Thor a legend.", "Thor", "strict"),
    ("My cousin called Thor a legend.", "Thor", "strict", _ROLE),
    # A clue is the term anywhere in the sentence, however many words follow "my".
    ("My dear old cousin called Thor a legend.", "Thor", "strict", _ROLE),
    ("My dear old wise cousin called Thor a legend.", "Thor", "strict", _ROLE),
    # A caller's multi-word action on the writer allows any run of spaces between its words.
    (
        "Thor stood  up\tfor me.", "Thor", "strict", _ROLE,
        {"interaction": {"actions_on_writer": ("stood up for",)}},
    ),
    ("The group had my cousin, a teacher, and Thor.", "Thor", "strict", _ROLE),
    ("My cousin left. Thor came.", "Thor", "strict", _ROLE),
    ("A cousin called Thor a legend.", "Thor", "strict", _ROLE),
    (
        "My dwarves called Thor home.", "Thor", "strict", _ROLE,
        {"social": {"terms": ("dwarves",)}},
    ),
    (
        "My elves called Thor home.", "Thor", "strict", _ROLE,
        {"social": {"terms": ("elves",)}},
    ),
    ("Our teacher said Thor won.", "Thor", "strict", ("setting",)),
    ("Thor and my brother came.", "Thor", "strict", ("setting",)),
    # Organizational and professional terms, and the knobs every type shares.
    ("Thor came to practice.", "Thor", "strict", ("organizational",)),
    ("Thor came to our church.", "Thor", "strict", ("organizational",)),
    ("My coach called Thor a legend.", "Thor", "strict", ("organizational",)),
    ("Thor stopped by my workplace.", "Thor", "strict", ("professional",)),
    ("Thor stopped by my workplace.", "Thor", "strict", ("social",)),
    ("Thor fought the giants far from our lunch.", "Thor", "strict", ("setting",),
     {"setting": {"proximity": 2}}),
    ("Thor fought the giants far from our lunch.", "Thor", "strict", ("setting",),
     {"setting": {"proximity": 7}}),
    # The same window to the left of the name.
    ("At our lunch the giants were far from Thor.", "Thor", "strict", ("setting",),
     {"setting": {"proximity": 2}}),
    ("At our lunch the giants were far from Thor.", "Thor", "strict", ("setting",),
     {"setting": {"proximity": 7}}),
    ("Thor sat at our lunch.", "Thor", "strict", ("setting",), {"setting": {"ignore": ("lunch",)}}),
    ("Thor sat at lunch.", "Thor", "strict", ("setting",), {"setting": {"cue": "role"}}),
    ("Thor sat at my lunch.", "Thor", "strict", ("setting",), {"setting": {"cue": "role"}}),
    ("Thor met my best friend.", "Thor", "strict", ("social",),
     {"social": {"ignore": ("best friend",)}}),
)

PRIMITIVE_LITERARY_TIERS: dict[str, str] = {
    "the great gatsby": "title", "jay gatsby": "full_name",
    "thor one two three four": "title", "one two three four thor": "title",
    "thor uno dos tres cuatro cinco": "title", "uno dos tres cuatro cinco thor": "title",
}


def _primitive_settlement(name: str) -> bool:
    return name.lower() in PRIMITIVE_SETTLEMENTS


def _primitive_title(text: str) -> bool:
    return text.lower().replace("’", "'") in PRIMITIVE_TITLES


def _primitive_title_prefix(key: str) -> bool:
    return any(t == key or t.startswith(key + " ") for t in PRIMITIVE_TITLES)


def _primitive_given(token: str) -> bool:
    return token.lower() in PRIMITIVE_GIVEN_NAMES


def _primitive_tier(name: str) -> str:
    if name.lower() in PRIMITIVE_FULL_NAMES:
        return "full_name"
    if name.lower() in PRIMITIVE_ICONIC_SURNAMES:
        return "iconic_short"
    if name.lower() in PRIMITIVE_SETTLEMENTS:
        return "place"
    return "not_notable"


def _primitive_notable(name: str) -> bool:
    return _primitive_tier(name) != "not_notable"


def _finds(pattern: Any, text: str) -> list[list[Any]]:
    """``[start, end, matched]`` per match — the shape every port can produce."""
    return [[m.start(), m.end(), m.group(0)] for m in pattern.finditer(text)]


#: Detector-category questions (D2): (text, settings, name pass on). Each runs the
#: guard-native classifier with :data:`PRIMITIVE_CATEGORY_IDENTITY` and no
#: oracles, so the name pass is the recall-maximal arm every port builds alike.
PRIMITIVE_CATEGORY_IDENTITY: dict[str, str] = {
    "first_name": "Jane", "last_name": "Smith", "school_name": "Lincoln High",
}
_STRUCTURED_KINDS_TEXT = (
    "Card 4111 1111 1111 1111 and SSN 123-45-6789; call 555-123-4567 at "
    "42 Maple Street, zip 62704, ok."
)
PRIMITIVE_CATEGORY_QUESTIONS: tuple[tuple[str, str, bool], ...] = (
    # Today's behaviour, spelled out and left empty: the two must agree.
    ("Write to jane.smith@example.com, Jane.", "", False),
    ("Write to jane.smith@example.com, Jane.", "contact=on,people=on", False),
    # Skip: the detector never ran, so identity reaches the email's local part.
    ("Write to jane.smith@example.com today.", "contact=skip", False),
    # Keep: whole, unminted, and nothing after it renumbers.
    ("Write to jane.smith@example.com, Jane.", "contact=keep", False),
    # A type beats its category, in both directions.
    ("Mail jane@example.com or call 555-123-4567.", "contact=skip,EMAIL=keep", False),
    ("Mail jane@example.com or call 555-123-4567.", "contact=keep,PHONE=on", False),
    # A kept span is not prose to the name pass, and names after it land at
    # their own offsets once the kept text is longer than its token.
    ("See www.Google.com for it. Maria Lopez helped.", "online=keep", True),
    ("Mail jane.smith@example.com now; Maria Lopez and Carlos Ruiz came.",
     "contact=keep", True),
    # Skipped SCHOOL leaves its words to the name pass; kept AGE is the digits only.
    ("I am 14 years old and go to Lincoln High.", "identity=keep,affiliation=skip", True),
    # The one text where all three modes differ: on masks the name, skip lets the
    # address pattern take the whole line, keep shields it from that pattern.
    ("Visit 12 Jane Smith Road today.", "", False),
    ("Visit 12 Jane Smith Road today.", "people=skip", False),
    ("Visit 12 Jane Smith Road today.", "people=keep", False),
    # Every name-pass kind skipped: the pass does not run; identity names keep.
    ("Maria Lopez and Jane met in Springfield.",
     "people=skip,location=skip,affiliation=skip", True),
    ("Maria Lopez and Jane met in Springfield.", "people=keep", True),
    # One skip per hard-wired structured kind, set on the TYPE so a claim filed
    # under a sibling type in the same category (card as PIN, ZIP as ADDRESS)
    # would still mask and fail the case.
    (_STRUCTURED_KINDS_TEXT, "", False),
    (_STRUCTURED_KINDS_TEXT, "CREDIT_DEBIT_CARD_NUMBER=skip", False),
    (_STRUCTURED_KINDS_TEXT, "CREDIT_DEBIT_CARD_NUMBER=keep", False),
    (_STRUCTURED_KINDS_TEXT, "US_SOCIAL_SECURITY_NUMBER=skip", False),
    (_STRUCTURED_KINDS_TEXT, "PHONE=skip", False),
    (_STRUCTURED_KINDS_TEXT, "ADDRESS=skip", False),
    (_STRUCTURED_KINDS_TEXT, "ZIP_CODE=skip", False),
    (_STRUCTURED_KINDS_TEXT, "ZIP_CODE=keep", False),
    # A trailing no-break space is whitespace in every port's parse.
    ("Write to jane.smith@example.com today.", "contact=skip\u00a0", False),
    # IBAN (mod-97) and VIN (check digit): the checksum is the whole claim, so a
    # near-miss and a lookalike code must pass through unmasked.
    ("Pay GB82WEST12345698765432 by Friday.", "", False),
    ("Pay GB82 WEST 1234 5698 7654 32 by Friday.", "", False),
    ("Pay GB83WEST12345698765432 by Friday.", "", False),
    ("Order AB12 3456 7890 1234 5678 shipped.", "", False),
    ("Pay GB82WEST12345698765432 by Friday.", "INTERNATIONAL_BANK_ACCOUNT_NUMBER=skip", False),
    ("Pay GB82WEST12345698765432 by Friday.", "INTERNATIONAL_BANK_ACCOUNT_NUMBER=keep", False),
    ("Pay GB82WEST12345698765432 by Friday.", "finance=skip", False),
    ("Car 1M8GDM9AXKP042788 parked.", "", False),
    ("Car 1M8GDM9A1KP042788 parked.", "", False),
    ("Car 12345678901234567 parked.", "", False),
    ("Car 1M8GDM9AXKP04278I parked.", "", False),
    ("Car 1m8gdm9axkp042788 parked.", "", False),
    ("Car 1M8GDM9AXKP042788 parked.", "VEHICLE_IDENTIFICATION_NUMBER=skip", False),
    ("Car 1M8GDM9AXKP042788 parked.", "vehicle=keep", False),
    ("Car 1M8GDM9AXKP042788 parked.", "vehicle=skip", False),
    ("Write to jane.smith@example.com today.", "contact=SKIP", False),
    ("Maria Lopez went to Springfield and Lincoln Park.", "", True),
    ("Maria Lopez went to Springfield and Lincoln Park.", "location=skip", True),
    ("Maria Lopez went to Springfield and Lincoln Park.", "location=keep", True),
)
#: Settings a port must refuse, as a string (``VICARY_CATEGORIES``'s form).
PRIMITIVE_CATEGORY_REFUSALS: tuple[str, ...] = (
    "contct=skip", "contact=off", "email=keep", "Contact=skip", "contact",
    # A key no plain-object lookup may swallow.
    "__proto__=keep",
    # A key given twice is ambiguous, not last-wins.
    "contact=skip,contact=keep",
)

#: Word-list cases (0.4.0 D3): ``(text, lists settings)``. Each runs through the
#: production default — guard-native, ``gazetteer-lowercase`` names, placeholder
#: rendering, the category identity — so every list is read through the gazetteer
#: and lexicons a port actually ships. Every list appears extended and replaced.
PRIMITIVE_LIST_QUESTIONS: tuple[tuple[str, dict[str, Any]], ...] = (
    # Today's behaviour, spelled out and left empty: the two must agree.
    ("I loved Crimson Zorblax so much.", {}),
    ("I loved Crimson Zorblax so much.", {"works": []}),
    ("I loved Crimson Zorblax so much.", {"works": ["Crimson Zorblax"]}),
    # Entries fold like the bundled list: case and accents do not matter.
    ("I loved Crimson Zorblax so much.", {"works": {"extend": ["crimson zórblax"]}}),
    ("Harry Potter taught me about friendship.", {"works": {"replace": []}}),
    ("then zorblax okafor showed up", {"given_names": ["zorblax"]}),
    ("then terrence okonkwo showed up", {"given_names": {"replace": ["zorblax"]}}),
    ("I asked Hon. Okafor for help.", {"honorifics": ["hon."]}),
    ("I asked Dr. Okafor for help.", {"honorifics": {"replace": []}}),
    ("I asked Dr. Okafor for help.", {"honorifics": {"replace": ["Hon"]}}),
    ("I went to the mall with Zorblax yesterday.", {"notable_people": ["Zorblax"]}),
    ("I read about Zorblax Quentaro in class.", {"notable_people": ["Zorblax Quentaro"]}),
    ("I read about Marie Curie in class.", {"notable_people": {"replace": []}}),
    ("In the myth, Zorblax fights the giant.", {"literary": ["Zorblax"]}),
    ("In the myth, Zeus throws lightning.", {"literary": {"replace": []}}),
    ("We flew to Zorbia for vacation.", {"places": ["Zorbia"]}),
    ("We flew to Antarctica for vacation.", {"places": {"replace": []}}),
    ("My Zorbian friend came over.", {"demonyms": ["Zorbian"]}),
    ("My Cuban friend came over.", {"demonyms": {"replace": []}}),
    ("We moved to Zorbaville last year.", {"settlements": ["Zorbaville"]}),
    ("I live in Akron with my mom.", {"settlements": {"replace": []}}),
    ("I went with Zorblax to the park.", {"stop_words_never_capitalised": ["zorblax"]}),
    ("I went With Bob.", {"stop_words_never_capitalised": {"replace": []}}),
    ("I went with Zorblax to the park.", {"stop_words_sometimes_capitalised": ["Zorblax"]}),
    ("I saw Monday Bob.", {"stop_words_sometimes_capitalised": {"replace": []}}),
    ("Zedd, Kevin", {"words_beside_a_name": ["Zedd"]}),
    ("Cheers, Kevin", {"words_beside_a_name": {"replace": []}}),
    ("We love Zorvath Park.", {"words_before_a_landmark": ["Zorvath"]}),
    ("We love Memorial Park.", {"words_before_a_landmark": {"replace": []}}),
    # Two lists at once, and an extension that is already bundled.
    ("My Zorbian friend Zorblax came over.",
     {"demonyms": ["Zorbian"], "notable_people": ["Zorblax"]}),
    ("Harry Potter taught me about friendship.", {"works": ["Harry Potter"]}),
)
#: Values for the two numeric options, in JSON-representable form: whole numbers, ones
#: that round (2.5 goes to 3, half away from zero) and ones that do not parse as a number.
#: NaN and Infinity are not JSON and are pinned in each port's own tests.
PRIMITIVE_NORMALIZE_NAMES: tuple[str, ...] = (
    "ΟΔΟΣ", "ΟΔΟΣ ΑΒ", "Σ", "ΣΑ", "ΑΣΣ", "ΑΣ1", "ΑΣ.Β", "ΑΣ'Β", "Ὀδυσσεύς", "José O'Keeffe",
)
PRIMITIVE_PROXIMITY_VALUES: tuple[Any, ...] = (
    "sentence", 1, 2, 50, 0, -1, 51, 1.5, 2.5, 4.0, 4.3, 0.4, 0.5, 50.4, 50.5, -0.4, "4",
    "paragraph", "", True, False, None,
)
PRIMITIVE_WINDOW_VALUES: tuple[Any, ...] = (
    0, 1, 4, 100, None, -1, 1.5, 2.5, 4.0, 4.3, 0.4, -0.4, -0.5, 1e18, "4", True, False,
)
#: What each list-of-strings option does with a value: any iterable but a string is a list,
#: a mapping warns and its values are used, anything else is refused. JSON holds the lists and
#: mappings; each port pins its own sets, generators and Maps.
PRIMITIVE_STRING_LIST_VALUES: tuple[Any, ...] = (
    [], ["a", "b"], ["a", "a"], {"a": "v", "b": "w"}, {}, {"k": 1}, "abc", "", 5, None, True,
    ["a", 1], ["a", None], [["a"]],
)
#: Redactor options, run on empty text: a bad option refuses on any input, in every mode.
PRIMITIVE_REDACT_OPTIONS: tuple[dict[str, Any], ...] = (
    {}, {"sources": ["Thor and the hammer"]}, {"sources": {"k": "Thor and the hammer"}},
    {"sources": "Thor"}, {"sources": 5}, {"sources": [1]}, {"sources": {"k": 1}},
    {"source_associations": ["social"]}, {"source_associations": {"k": "social"}},
    {"source_associations": "social"}, {"source_associations": ["nope"]},
    {"literary_cue_window": 2}, {"literary_cue_window": None}, {"literary_cue_window": 2.5},
    {"literary_cue_window": -1}, {"literary_cue_window": "4"},
    {"source_rule": "every"}, {"source_rule": "nope"},
)
#: Byte strings, as hex, for the invalid-UTF-8 offset every port reports. Python's decoder
#: is the reference: the offset is where the bad sequence starts, counted from the file's
#: first byte, so a BOM's three bytes are counted.
PRIMITIVE_UTF8_FILES: tuple[str, ...] = (
    "", "41", "e282ac", "f09f9880", "efbbbf41", "c0", "c1", "ff", "80", "c3", "e282", "e228a1",
    "eda080", "e08080", "f0808080", "f4908080", "f5", "4142f5", "efbbbf41ff", "efbbbfe282",
    "c328", "f09f98", "f09f9828",
)
#: Settings a port must refuse at construction.
PRIMITIVE_LIST_REFUSALS: tuple[Any, ...] = (
    {"work": ["Crimson Zorblax"]},
    {"__proto__": ["x"]},
    {"Works": ["Crimson Zorblax"]},
    {"works": {"replace": [], "extend": []}},
    {"works": {"swap": []}},
    {"works": {}},
    {"works": 7},
    {"works": [7]},
    {"works": ["Zorblax"]},
    {"given_names": ["Zorblax Okafor"]},
    {"literary": ["  "]},
    {"honorifics": ["Dr.."]},
    {"honorifics": ["Vice Principal"]},
    {"stop_words_never_capitalised": ["zorblax's"]},
    {"stop_words_sometimes_capitalised": ["two words"]},
    {"words_beside_a_name": ["two words"]},
    {"words_before_a_landmark": ["two words"]},
    ["works"],
)


def _numeric_settings_section() -> dict[str, Any]:
    """What each numeric option does with a value, derived from Python and checked by every port.

    A row is ``accepted`` or refused; an accepted row carries the whole ``rounded`` value
    used (half away from zero, so 2.5 is 3) and whether it ``warns`` (it was not whole).
    """
    import logging

    from vicary.name_candidates import check_literary_cue_window
    from vicary.sources import check_association_settings

    def proximity(value: Any) -> Any:
        types, _ = check_association_settings({"social": {"proximity": value}})
        return types["social"]["proximity"]

    class Count(logging.Handler):
        warnings = 0

        def emit(self, record: logging.LogRecord) -> None:
            self.warnings += 1

    def row(check: Any, value: Any) -> dict[str, Any]:
        handler = Count()
        logger = logging.getLogger("vicary.sources")
        logger.addHandler(handler)
        try:
            rounded = check(value)
        except ValueError:
            return {"value": value, "accepted": False}
        finally:
            logger.removeHandler(handler)
        return {"value": value, "accepted": True, "rounded": rounded, "warns": handler.warnings > 0}

    return {
        "proximity": [row(proximity, v) for v in PRIMITIVE_PROXIMITY_VALUES],
        "literary_cue_window": [row(check_literary_cue_window, v) for v in PRIMITIVE_WINDOW_VALUES],
    }


def _string_lists_section() -> dict[str, Any]:
    """What a list-of-strings option does with a value, and what a bad option does to Redactor."""
    import logging

    from vicary._items import string_items
    from vicary.redaction import Redactor

    class Count(logging.Handler):
        warnings = 0

        def emit(self, record: logging.LogRecord) -> None:
            self.warnings += 1

    def run(call: Any, **extra: Any) -> dict[str, Any]:
        handler = Count()
        loggers = [logging.getLogger(n) for n in ("vicary._items", "vicary.sources")]
        for logger in loggers:
            logger.addHandler(handler)
        try:
            out = call()
        except (TypeError, ValueError):
            return {**extra, "accepted": False}
        finally:
            for logger in loggers:
                logger.removeHandler(handler)
        return {**extra, "accepted": True, "warns": handler.warnings > 0, **(out or {})}

    return {
        "values": [
            run(lambda v=v: {"items": list(string_items("x", v))}, value=v)
            for v in PRIMITIVE_STRING_LIST_VALUES
        ],
        "redactor_options": [
            run(lambda o=o: Redactor(local=True, **o) and None, options=o)
            for o in PRIMITIVE_REDACT_OPTIONS
        ],
    }


def _classmate_probe() -> dict[str, Any]:
    # The shipped pipeline, not a stand-in oracle: a leak here is a real classmate's name.
    from vicary.redaction import build_redactor_if_enabled

    redactor = build_redactor_if_enabled("guard-native", names="gazetteer-lowercase")
    assert redactor is not None
    frame = PRIMITIVE_CLASSMATE_FRAME
    return {
        "frame": frame,
        "names": list(PRIMITIVE_CLASSMATE_NAMES),
        "leaks": [name for name in PRIMITIVE_CLASSMATE_NAMES
                  if name in redactor.redact_inbound(frame.replace("{name}", name)).text],
    }


def _fame_dial_section() -> dict[str, Any]:
    from vicary import fame
    from vicary.redaction import build_redactor_if_enabled

    cases = []
    for level in fame.FAME_LEVELS:
        redactor = build_redactor_if_enabled("guard-native", full_name_min_sitelinks=level)
        assert redactor is not None
        cases += [{"text": text, "level": level,
                   "output": redactor.redact_inbound(text).text}
                  for text in PRIMITIVE_FAME_TEXTS]
    return {
        "levels": list(fame.FAME_LEVELS),
        "default": fame.DEFAULT_FULL_NAME_MIN_SITELINKS,
        "cases": cases,
        "refusals": list(PRIMITIVE_FAME_REFUSALS),
    }


def build_primitives_document() -> dict[str, Any]:
    """Every tokenisation and capitalisation primitive, over the shared corpus.

    One entry per function, keyed by corpus name, so a failing port is told which
    primitive disagrees on which input rather than which frame came out wrong.
    """
    from vicary import gazetteer
    from vicary import name_candidates as nc

    corpus = PRIMITIVE_CORPUS
    lists = PRIMITIVE_TOKEN_LISTS

    def over_corpus(fn: Any) -> dict[str, Any]:
        return {name: fn(text) for name, text in corpus.items()}

    def over_lists(fn: Any) -> dict[str, Any]:
        return {name: fn(tokens) for name, tokens in lists.items()}

    def over_names(fn: Any) -> dict[str, Any]:
        return {name: fn(name) for name in PRIMITIVE_NAME_FORMS}

    def candidates(**kwargs: Any) -> Any:
        return lambda text: [
            [c.start, c.end, c.text, c.kind]
            for c in nc.find_candidates(text, **kwargs)
        ]

    def masked(numbered: bool = True, **kwargs: Any) -> Any:
        # A fresh minter per text, because numbering is per-document: one minter
        # shared across the corpus would make every case depend on the iteration
        # order of the case before it.
        def run(text: str) -> list[Any]:
            minter = nc.PlaceholderMinter() if numbered else None
            out, n = nc.mask_candidates(text, minter=minter, **kwargs)
            return [out, n]

        return run

    def over_spans(fn: Any) -> dict[str, Any]:
        return {
            name: fn(text, text.index(needle), text.index(needle) + len(needle))
            for name, (text, needle) in PRIMITIVE_SPAN_CASES.items()
        }

    def spans(fn: Any) -> Any:
        return lambda text: [list(s) for s in fn(text)]

    return {
        "document_version": DOCUMENT_VERSION,
        "corpus": corpus,
        "token_lists": lists,
        "stop_tokens": list(PRIMITIVE_STOP_TOKENS),
        "name_forms": list(PRIMITIVE_NAME_FORMS),
        "keeps": list(PRIMITIVE_KEEPS),
        "oracles": {
            "settlements": list(PRIMITIVE_SETTLEMENTS),
            "titles": list(PRIMITIVE_TITLES),
            "given_names": list(PRIMITIVE_GIVEN_NAMES),
            "full_names": list(PRIMITIVE_FULL_NAMES),
            "iconic_surnames": list(PRIMITIVE_ICONIC_SURNAMES),
            # Not an oracle but an input of the same kind: the fixed set
            # `trim_phonetic` runs under. Sorted, as a set.
            "phonetic": sorted(PRIMITIVE_PHONETIC),
        },
        # The classification policy itself, as data. Emitted because it is the
        # one part of the detector a port can get wrong while passing every
        # frame: the rows are a total order, reordering two of them changes which
        # spans survive, and only a colliding span can tell. A port reads these
        # rows in order and takes the first whose tag the span carries.
        "precedence": [
            {"tag": row.tag, "mask": row.mask, "kind": row.kind}
            for row in nc._PRECEDENCE
        ],
        # The two word lists the classification arms read, emitted in full for
        # the reason the precedence rows are: they are the last data in the
        # classification path a port types by hand. Measured on this spec at the
        # time they were added, the token lists exercise 3 of 46 organisation
        # suffixes and 3 of 36 landmark suffixes — so a port could omit
        # `hospital`, `university` or `valley` and pass every case above, every
        # frame, and every gate. Counts alone would not do either: a port with
        # 46 suffixes, one of them misspelled, is a port that keeps a town.
        #
        # Sorted so the comparison is over a set rather than an iteration order.
        # `_STOP_WORDS` is deliberately NOT here — it is a lexicon asset with its
        # own sha256 and its own declared count, so `constants["stop_words"]`
        # pins it without restating 421 words in a second place.
        "suffixes": {
            "organization": sorted(nc._ORG_SUFFIXES),
            "landmark": sorted(nc._LANDMARK_SUFFIXES),
            "surname_landmark": sorted(nc._SURNAME_LANDMARKS),
            "surname_everyday": sorted(nc._EVERYDAY_SURNAMES),
            "surname_everyday_place": sorted(nc._EVERYDAY_PLACE_SURNAMES),
            "surname_small_word": sorted(nc._SMALL_WORD_SURNAMES),
        },
        # The three remaining hand-typed lists, and the last data in candidate
        # generation a port could get wrong while staying green. Measured on this
        # spec: its inputs exercise 7 of 32 honorifics, 3 of 19 particles and 2 of
        # 16 clitics, so most of each was checked by nothing.
        #
        # **Emitted in source order, and compared in order.** These are not sets
        # like `suffixes`: `_HONORIFICS` and `_PARTICLES` are joined into regex
        # alternations, where the order of the branches decides which one matches
        # first, and `_without_clitic` strips the first clitic that matches. A
        # port that sorted any of them would build a different regex.
        "word_lists": {
            "honorifics": list(nc._HONORIFICS),
            "particles": list(nc._PARTICLES),
            "clitics": list(nc._CLITICS),
            # Spellings only, in source order (sorted there). The stop word each
            # one spells is documentation in the reference; no port reads it.
            "phonetic_function_words": list(nc._PHONETIC_FUNCTION_WORDS),
        },
        # The span cases the relation predicates run over, with offsets resolved
        # here so a port compares answers rather than reproducing this file's
        # index arithmetic.
        "span_cases": {
            name: {
                "text": text,
                "start": text.index(needle),
                "end": text.index(needle) + len(needle),
            }
            for name, (text, needle) in PRIMITIVE_SPAN_CASES.items()
        },
        # The relation override's word lists, on the same argument as `suffixes`:
        # 38 cues, 13 proximity phrases and 6 pronouns, every one of them typed by
        # hand in each port. `overridable_tiers` is here because it is the policy
        # half — a port that let the override reach `place` would redact a town
        # the tier deliberately keeps, and no case above would say so.
        "relation": {
            "cues": sorted(nc._RELATION_CUES),
            # Order matters: this one is a tuple scanned in order, not a set.
            "proximity_cues": list(nc._PROXIMITY_CUES),
            "first_person": sorted(nc._FIRST_PERSON),
            "overridable_tiers": sorted(nc.OVERRIDABLE_TIERS),
        },
        # The one tier a candidate may establish a surname from, as data for the
        # same reason `overridable_tiers` is: it is a policy string, and a port
        # that compared against `"person"` or `"notable"` would corroborate
        # nothing and pass every case above, because a corroboration that never
        # fires is invisible in output that was already going to be masked.
        # Mask unless vouched: a lone sentence-initial capital stays a candidate
        # when a person verb follows it ("Horus said") and the measured lexicon
        # does not hold it ("Laughter played"). Both word lists are typed by hand
        # in each port; the questions pin the -ly reach, the adverb slot and the
        # possessive fold the lexicon lookup takes.
        "subject_of_a_clause": {
            "verbs": sorted(nc._CLAUSE_VERBS),
            "adverbs": sorted(nc._CLAUSE_ADVERBS),
            "leads_a_clause": [
                {"text": t, "end": end, "leads": nc.leads_a_clause(t, end)}
                for t in PRIMITIVE_CLAUSE_QUESTIONS
                for end in (next(i for i, c in enumerate(t + " ") if not c.isalpha()),)
            ],
            "common_lower_case": [
                {"word": w, "common": nc.is_a_common_lower_case_word(w)}
                for w in PRIMITIVE_COMMON_LOWER_CASE_QUESTIONS
            ],
        },
        "corroboration": {"tier": nc.CORROBORATING_TIER},
        # What an assignment's sources let an essay keep.
        "source_allowlist": {
            "rules": list(SOURCE_RULES),
            "sources": list(PRIMITIVE_SOURCES),
            "terms": sorted(SourceAllowlist(PRIMITIVE_SOURCES).terms),
            "front_only": sorted(SourceAllowlist(PRIMITIVE_SOURCES).front_only),
            "function_words": sorted(FUNCTION_WORDS),
            "default_rule": DEFAULT_SOURCE_RULE,
            "association_types": list(ASSOCIATION_TYPES),
            "default_associations": sorted(DEFAULT_SOURCE_ASSOCIATIONS),
            "cues": list(ASSOCIATION_CUES),
            "proximity_sentence": PROXIMITY_SENTENCE,
            "max_proximity": _MAX_PROXIMITY,
            "abbreviations": list(_ABBREVIATIONS),
            "association_settings": {
                name: {key: list(value) if isinstance(value, tuple) else value
                       for key, value in settings.items()}
                for name, settings in DEFAULT_ASSOCIATION_SETTINGS.items()
            },
            "interaction": {key: list(value) for key, value in DEFAULT_INTERACTION.items()},
            "cases": [
                {"text": text, "name": name, "rule": rule, "associations": list(checks),
                 **({"settings": dict(words)} if words else {}),
                 "keeps": DocumentSources(
                     SourceAllowlist(PRIMITIVE_SOURCES, rule, checks, words or None), text
                 ).keeps(name)}
                for text, name, rule, checks, words
                in map(_source_question, PRIMITIVE_SOURCE_QUESTIONS)
            ],
        },
        # A bare literary name's evidence, outside `cases` because each question
        # carries its own window rather than sharing the corpus.
        "literary_evidence": {
            "default_window": nc.DEFAULT_LITERARY_CUE_WINDOW,
            "cues": sorted(nc._LITERARY_CUES),
            "tiers": PRIMITIVE_LITERARY_TIERS,
            "cases": [
                {"text": text, "name": name, "window": window,
                 "vouches": nc.LiteraryEvidence(
                     text, lambda n: PRIMITIVE_LITERARY_TIERS.get(n.lower(), "not_notable"),
                     window,
                 ).vouches_for(name)}
                for text, name, window in PRIMITIVE_LITERARY_QUESTIONS
            ],
        },
        # How far up the place hierarchy a birth or origin cue keeps a place.
        "cued_place_keep": {
            "levels": list(nc.PLACE_KEEP_LEVELS),
            "default": nc.DEFAULT_PLACE_OF_BIRTH_KEEP,
            "cases": [
                {"text": text, "level": level,
                 "masks": [c.text for c in reversed(
                     nc.candidates_to_mask(text, place_of_birth_keep=level))]}
                for text, level in PRIMITIVE_PLACE_QUESTIONS
            ],
            "refusals": list(PRIMITIVE_PLACE_REFUSALS),
        },
        # The fame dial: a full_name-tier keep needs this many sitelinks.
        "full_name_fame_dial": _fame_dial_section(),
        "numeric_settings": _numeric_settings_section(),
        "string_lists": _string_lists_section(),
        # The gazetteer's fold, on names where Unicode's Final_Sigma rule decides the key.
        "gazetteer_normalize": [
            [name, gazetteer.normalize(name)] for name in PRIMITIVE_NORMALIZE_NAMES
        ],
        "classmate_probe": _classmate_probe(),
        "constants": {
            "allcaps_run": nc._ALLCAPS_RUN,
            "drops_capitals_min_rate": nc._DROPS_CAPITALS_MIN_RATE,
            "heading_max_chars": nc._HEADING_MAX_CHARS,
            "lowercase_min_tokens": nc._LOWERCASE_MIN_TOKENS,
            "marks_proper_nouns_min": nc._MARKS_PROPER_NOUNS_MIN,
            "phonetic_register_min": nc._PHONETIC_REGISTER_MIN,
            "relation_window": nc._RELATION_WINDOW,
            "stop_words": len(nc._STOP_WORDS),
            # The halves as well as the union, because the union alone cannot
            # tell a port that split the list correctly from one that put `july`
            # on the wrong side of it — and which side a word lands on decides
            # whether a document reads as a sloppy capitaliser.
            "stop_words_never_capitalised": len(nc._NEVER_CAPITALISED),
            "stop_words_sometimes_capitalised": len(nc._SOMETIMES_CAPITALISED),
            "title_max_tokens": nc._TITLE_MAX_TOKENS,
        },
        "cases": {
            "is_stop": {t: nc._is_stop(t) for t in PRIMITIVE_STOP_TOKENS},
            # The narrower question, on the same tokens. Emitted as its own case
            # because the union alone cannot tell a port that split the stoplist
            # correctly from one that put `july` on the wrong side of it, and
            # which side a word lands on decides whether a document reads as a
            # sloppy capitaliser.
            "is_never_capitalised": {
                t: nc._is_never_capitalised(t) for t in PRIMITIVE_STOP_TOKENS
            },
            "trim": over_lists(lambda t: nc._trim(t)),
            "trim_phonetic": over_lists(lambda t: nc._trim(t, PRIMITIVE_PHONETIC)),
            # Sorted: a set. Read against the document's own mid-sentence
            # capitals, which is what `find_candidates` passes.
            "phonetic_function_words": over_corpus(
                lambda x: sorted(nc.phonetic_function_words(
                    x, nc._mid_sentence_capitals(x, nc._sentence_starts(x))
                ))
            ),
            "classify": over_lists(lambda t: nc._classify(t)),
            "classify_with_settlement": over_lists(
                lambda t: nc._classify(t, _primitive_settlement)
            ),
            # Sorted so the comparison is over a set, not an iteration order.
            "classify_tags": over_lists(lambda t: sorted(nc.classify_tags(t))),
            "classify_tags_with_settlement": over_lists(
                lambda t: sorted(nc.classify_tags(t, _primitive_settlement))
            ),
            # The verdict the table returns for each span — the half of
            # classification that `classify` cannot show, because a kept span and
            # a span typed NAME are the same string there.
            "masks_with_settlement": over_lists(
                lambda t: nc._resolve(
                    nc.classify_tags(t, _primitive_settlement)
                ).mask
            ),
            "word_token": over_corpus(lambda x: _finds(nc._WORD_TOKEN, x)),
            "lower_token": over_corpus(lambda x: _finds(nc._LOWER_TOKEN, x)),
            "any_token": over_corpus(lambda x: _finds(nc._ANY_TOKEN, x)),
            "candidate_re": over_corpus(lambda x: _finds(nc._CANDIDATE_RE, x)),
            "protected": over_corpus(lambda x: _finds(nc._PROTECTED, x)),
            "sentence_starts": over_corpus(lambda x: sorted(nc._sentence_starts(x))),
            "emphasis_spans": over_corpus(spans(nc._emphasis_spans)),
            "heading_spans": over_corpus(spans(nc._heading_spans)),
            "title_spans": over_corpus(
                lambda x: [
                    list(s)
                    for s in nc.find_title_spans(
                        x, _primitive_title, _primitive_title_prefix
                    )
                ]
            ),
            "title_spans_requires_capital": over_corpus(
                lambda x: [
                    list(s)
                    for s in nc.find_title_spans(
                        x, _primitive_title, _primitive_title_prefix, True
                    )
                ]
            ),
            "capitalisation_habit": over_corpus(
                lambda x: nc.capitalisation_habit(x).value
            ),
            "capitalisation_habit_with_headings": over_corpus(
                lambda x: nc.capitalisation_habit(x, nc._heading_spans(x)).value
            ),
            "mid_sentence_capitals": over_corpus(
                lambda x: sorted(nc._mid_sentence_capitals(x, nc._sentence_starts(x)))
            ),
            # The relation override. Four predicates over the span cases: the
            # window scan for a bare surname, the strict attached-phrase test for
            # a title-tier hit, and the two that read the writer's own capitals
            # inside a relation-led span.
            "names_someone_in_the_writers_life": over_spans(
                nc.names_someone_in_the_writers_life
            ),
            "names_someone_the_writer_knows": over_spans(
                nc.names_someone_the_writer_knows
            ),
            "title_is_the_writers_own_relation": over_spans(
                nc.title_is_the_writers_own_relation
            ),
            "relation_led_title_is_internally_mixed": over_spans(
                nc.relation_led_title_is_internally_mixed
            ),
            "mid_sentence_capitals_with_headings": over_corpus(
                lambda x: sorted(
                    nc._mid_sentence_capitals(
                        x, nc._sentence_starts(x), nc._heading_spans(x)
                    )
                )
            ),
            # Surname folding. Three functions over the same names, because the
            # difference between them is the whole rule and each one alone reads
            # as the other two: `surname_tokens` folds the possessive,
            # `bare_surname_key` says which spans a corroborated surname may
            # reach, and `surname_forms` says which forms a full name licenses —
            # and it deliberately does NOT license the bare first name, which is
            # the leg that would keep every "Terrence" in a document.
            "surname_tokens": over_names(nc._surname_tokens),
            "bare_surname_key": over_names(nc._bare_surname_key),
            "surname_forms": over_names(lambda n: list(nc.surname_forms(n))),
            # Candidate generation, end to end, as `[start, end, text, kind]` per
            # span. This is the function every primitive above feeds, so it is the
            # first case here that can fail for a reason no other case names — and
            # the last one a port can pass by reproducing a regex.
            #
            # Both arms are emitted because they are different detectors. Without
            # oracles the capitalised route runs alone, recall-maximal, and the
            # corroboration guard is unreachable by construction; with them the
            # lowercase route turns on, titles are protected before generation,
            # and the guard starts *removing* capitalised spans. A port that wired
            # the oracles into only one of those two would pass the other.
            "find_candidates_without_oracles": over_corpus(candidates()),
            # The lowercase route at its limit, with an oracle that calls every
            # lowercase token a given name. Not a system anyone runs — it is the
            # arm that reaches the overlap guard, and nothing else does.
            #
            # A capitalised span contains a lowercase token in exactly two
            # places: a name particle, and the `s` left dangling by a possessive
            # ("Terrence's" -> the `s` is preceded by an apostrophe, which is not
            # a word character, so the lowercase scanner sees a token). The
            # particle case cannot reach two tokens — the span may not end on a
            # particle, so it trims back to one and falls under the minimum. That
            # leaves the possessive, which the shipped given-name tier does not
            # seed on, so the guard is unreachable under any realistic oracle and
            # a port could delete it and pass everything. It stays because the
            # tier is data and the next one may well contain the token; this arm
            # is what makes deleting it fail.
            "find_candidates_permissive_given": over_corpus(
                candidates(given_name=lambda _token: True)
            ),
            "find_candidates": over_corpus(
                candidates(
                    given_name=_primitive_given,
                    title=_primitive_title,
                    title_prefix=_primitive_title_prefix,
                    settlement=_primitive_settlement,
                )
            ),
            # What each document establishes about a bare surname written later in
            # it, sorted so the comparison is over a set. Emitted over the corpus
            # rather than over hand-written candidate lists so the tier oracle is
            # exercised through the generator that actually feeds it.
            "corroborated_surnames": over_corpus(
                lambda x: sorted(
                    nc.corroborated_surnames(
                        nc.find_candidates(
                            x,
                            given_name=_primitive_given,
                            title=_primitive_title,
                            title_prefix=_primitive_title_prefix,
                            settlement=_primitive_settlement,
                        ),
                        _primitive_notable,
                        tier=_primitive_tier,
                    )
                )
            ),
            # Masking, as `[masked_text, spans_masked]`. The end of the detector,
            # and the only section where the placeholder NUMBERS are visible —
            # which is the property ports diverge on first, because indices follow
            # discovery order and discovery order is an iteration detail.
            #
            # Four arms, and each isolates one gate that the others cannot see:
            # the full wiring; the same without a minter, which pins the
            # unnumbered arm the numbered one is supposed to reproduce; a `keep`
            # set, which is the only arm where the possessive fold into the keep
            # is reachable; and no notability oracle, which is the recall-maximal
            # posture a caller gets by supplying nothing.
            "mask_candidates": over_corpus(
                masked(
                    notable=_primitive_notable,
                    notability_tier=_primitive_tier,
                    given_name=_primitive_given,
                    title=_primitive_title,
                    title_prefix=_primitive_title_prefix,
                    settlement=_primitive_settlement,
                )
            ),
            "mask_candidates_unnumbered": over_corpus(
                masked(
                    numbered=False,
                    notable=_primitive_notable,
                    notability_tier=_primitive_tier,
                    given_name=_primitive_given,
                    title=_primitive_title,
                    title_prefix=_primitive_title_prefix,
                    settlement=_primitive_settlement,
                )
            ),
            "mask_candidates_with_keeps": over_corpus(
                masked(
                    keep=frozenset(PRIMITIVE_KEEPS),
                    notable=_primitive_notable,
                    notability_tier=_primitive_tier,
                    given_name=_primitive_given,
                    title=_primitive_title,
                    title_prefix=_primitive_title_prefix,
                    settlement=_primitive_settlement,
                )
            ),
            "mask_candidates_without_notability": over_corpus(
                masked(
                    given_name=_primitive_given,
                    title=_primitive_title,
                    title_prefix=_primitive_title_prefix,
                    settlement=_primitive_settlement,
                )
            ),
            # The outbound counterpart, which includes the first name that
            # `surname_forms` refuses to carry inbound. Kept adjacent to it on
            # purpose: the two differ by exactly that token, and a port that made
            # them agree has broken one of them.
            "established_name_tokens": over_corpus(
                lambda x: sorted(
                    nc.established_name_tokens(
                        x, _primitive_notable, tier=_primitive_tier
                    )
                )
            ),
        },
        # Detector categories (D2): the table, the modes, and the classifier's
        # output under each setting. `modes` is the resolved per-type map, so a
        # port that resolves an override wrongly is told which type, not just
        # that some text came out different.
        "detector_categories": _category_section(),
        # Word lists (D3): each case's output under the production default with
        # the lists swapped; `refusals` are settings every port must reject.
        "swappable_lists": _list_section(),
    }


def _primitive_identity() -> Any:
    from vicary.local_classifier import StudentIdentity

    who = PRIMITIVE_CATEGORY_IDENTITY
    return StudentIdentity(first_name=who["first_name"], last_name=who["last_name"],
                           school_name=who["school_name"])


def _list_section() -> dict[str, Any]:
    from vicary import lists
    from vicary.redaction import build_redactor_if_enabled

    identity = _primitive_identity()

    def case(text: str, settings: dict[str, Any]) -> dict[str, Any]:
        redactor = build_redactor_if_enabled("guard-native", identity=identity,
                                             lists=settings)
        assert redactor is not None
        result = redactor.redact_inbound(text)
        return {"text": text, "lists": settings, "masked": result.text,
                "restore_map": dict(result.restore_map)}

    return {
        "names": list(lists.NAMES),
        "operations": list(lists.OPERATIONS),
        "env_var": config.LISTS_ENV_VAR,
        "identity": PRIMITIVE_CATEGORY_IDENTITY,
        "cases": [case(*q) for q in PRIMITIVE_LIST_QUESTIONS],
        "refusals": list(PRIMITIVE_LIST_REFUSALS),
        "utf8_files": [
            {"hex": hex_, "bad_byte": _bad_byte(hex_)} for hex_ in PRIMITIVE_UTF8_FILES
        ],
    }


def _bad_byte(hex_: str) -> int | None:
    """The offset at which a list file of these bytes stops being UTF-8, or ``None``."""
    from vicary import lists

    try:
        lists._decode(bytes.fromhex(hex_))
    except ValueError as exc:
        return int(str(exc).rsplit(" ", 1)[1])
    return None


def _category_section() -> dict[str, Any]:
    from vicary import categories
    from vicary.local_classifier import LocalNameClassifier

    identity = _primitive_identity()

    def case(text: str, settings: str, names: bool) -> dict[str, Any]:
        modes = categories.resolve(settings)
        result = LocalNameClassifier(
            identity, candidates=names, detector_modes=modes
        ).mask(text)
        return {"text": text, "settings": settings, "candidates": names,
                "modes": modes, "masked": result.text,
                "n_masked": result.n_masked,
                "restore_map": dict(result.restore_map)}

    return {
        "categories": {k: list(v) for k, v in categories.CATEGORIES.items()},
        "modes": list(categories.MODES),
        "default_category_modes": categories.DEFAULT_CATEGORY_MODES,
        "env_var": config.CATEGORIES_ENV_VAR,
        "identity": PRIMITIVE_CATEGORY_IDENTITY,
        "cases": [case(*q) for q in PRIMITIVE_CATEGORY_QUESTIONS],
        "refusals": list(PRIMITIVE_CATEGORY_REFUSALS),
    }


def build_frames_document() -> dict[str, Any]:
    """The whole fixture as a JSON-ready dict, golden output included."""
    grouped = _groups()
    frames = [
        _frame_to_json(frame, group)
        for group, pool in grouped.items()
        for frame in pool
    ]
    identity = fx.fixture_identity()
    return {
        "document_version": DOCUMENT_VERSION,
        "fixture_version": fx.FIXTURE_VERSION,
        "reference_arm": REFERENCE_ARM,
        "verdicts": {"keep": fx.VERDICT_KEEP, "redact": fx.VERDICT_REDACT},
        # The student whose own name the detector is TOLD. Every arm interpolates
        # these three strings, so a port that omits them measures a different
        # system and will miss on exactly the spans that are easiest to catch.
        "identity": {
            "first_name": identity.first_name,
            "last_name": identity.last_name,
            "school_name": identity.school_name,
        },
        "frames": frames,
        "golden": _golden_for(fx.ALL_FRAMES),
    }


def build_gates_document() -> dict[str, Any]:
    """The nine gates as data: what is measured, against what bar, on what data.

    ``requires`` is the load-bearing field. Four gates need data no repository
    ships, and a port that silently omitted them would publish a green badge
    meaning less than the Python one — so each gate declares its dependency and
    a conformance runner must report ``NOT MEASURED`` by name rather than
    reducing the count.
    """
    return {
        "document_version": DOCUMENT_VERSION,
        "reference_arm": REFERENCE_ARM,
        "requirements": {
            "corpus": "An essay corpus. Which one is declared in "
                      "conformance/corpora/ and selected per the registry there: "
                      "VICARY_EVAL_CORPUS names one outright, else a configured "
                      "VICARY_EVAL_CORPUS_TSV / _DIR keeps the operator on "
                      "ASAP-AES, else the registry default. ASAP-AES is "
                      "operator-supplied and not shipped by any package here; "
                      "persuade-20 ships its essays, so these gates are "
                      "measurable without operator setup once it becomes the "
                      "default.",
            "census": "US surname frequencies. `conformance/census/` ships the "
                      "two columns this scores against — all 162,253 rows of the "
                      "2010 release, so the rate is identical to the upstream's "
                      "to the last bearer — because census.gov stopped serving "
                      "the file and this gate reported NOT MEASURED everywhere "
                      "but on one machine. VICARY_EVAL_CENSUS_CSV overrides with "
                      "an operator's own copy. Repository only: like the rest of "
                      "conformance/, it ships in no package, and the redaction "
                      "path never reads it.",
            "latency_baseline": "A PAIRED measurement, taken on the machine "
                                "running the gate: tools/latency_pair.py checks "
                                "the previous release out of this repository's "
                                "own history and times it and this checkout "
                                "alternately, then leaves both numbers in a "
                                "record VICARY_LATENCY_PAIR points at. Nothing "
                                "is stored between releases, because a stored "
                                "number assumes the machine is a constant and it "
                                "is not: identical code spread 67% across six "
                                "ubuntu-latest runners in Ruby, 26% in Python "
                                "and 21% in TypeScript, from a runner label that "
                                "served five different CPU models. Measuring "
                                "both sides here cancels all of that. Without "
                                "the record the number is still measured and "
                                "printed — only the verdict is withheld, because "
                                "one side of a comparison is not a gate.",
        },
        "gates": [
            {
                "id": "held_out_recall",
                "label": "held-out recall",
                "unit": "%",
                "op": ">=",
                "bar": 100.0,
                "requires": [],
                "why": "A private name reaching a model is the failure this "
                       "library exists to prevent, so this one is 100% and the "
                       "others are allowed slack.",
            },
            {
                "id": "held_out_recall_carrier",
                "label": "held-out recall (carrier)",
                "unit": "%",
                "op": ">=",
                "bar": 100.0,
                "requires": ["corpus"],
                "why": "The same spans inside a real essay rather than an "
                       "isolated frame. Isolated frames went green while a "
                       "carrier essay leaked; eight passes hid one leak.",
            },
            {
                "id": "all_span_recall_carrier",
                "label": "all-span recall (carrier)",
                "unit": "%",
                "op": ">=",
                "bar": 100.0,
                "requires": ["corpus"],
                "why": "Held-out recall is blind to a span the detector was "
                       "SHOWN. A suppression rule can drop a visible name, leave "
                       "held-out recall at 100%, and pass every other gate — "
                       "`mid_sentence_corroboration` did, dropping `Alvarez`, "
                       "and only the golden bytes caught it, because a fixture "
                       "sentence happened to contain a month. This is that "
                       "failing case as a gate rather than as a lesson.",
            },
            {
                "id": "keep_precision",
                "label": "KEEP precision",
                "unit": "%",
                "op": ">=",
                "bar": 100.0,
                "requires": [],
                "why": "Recall alone rewards a redactor that masks everything. "
                       "This is what stops that being a passing score.",
            },
            {
                "id": "round_trip",
                "label": "round-trip",
                "unit": "%",
                "op": ">=",
                "bar": 100.0,
                "requires": [],
                "why": "Masked text must map back one-to-one. Below 100% a "
                       "student cannot be shown their own words, which is the "
                       "property numbered placeholders exist for.",
            },
            {
                "id": "unaccounted_violations",
                "label": "unaccounted violations",
                "unit": "count",
                "op": "==",
                "bar": 0.0,
                "requires": [],
                "why": "Known violations are listed with reasons. The gate is "
                       "that no UNLISTED one appears, and a second test fails "
                       "when a listed one stops occurring, so a stale exemption "
                       "cannot shelter the next defect of the same shape.",
            },
            {
                "id": "over_fire_prose",
                "label": "over-fire on prose",
                "unit": "spans/essay",
                "op": "<=",
                "bar": 0.61,
                "bars_by_corpus": {
                    "asap-aes-set8": 0.61,
                    "persuade-20": 7.40,
                },
                "requires": ["corpus"],
                "why": "Over-redaction is the cost side of recall. A FLOOR, not "
                       "a rate: the measured corpus is pre-scrubbed, so real "
                       "prose offers more to over-fire on. The only gate whose "
                       "bar is a property of the PROSE rather than the "
                       "detector, so it is set per corpus: ASAP-AES set 8 is a "
                       "personal narrative whose names were already @PERSON "
                       "tokens, while PERSUADE's prompts are source-based and "
                       "its essays name real entities constantly (Venus, "
                       "Vauban, Paris, Earth). One bar cannot hold both, and a "
                       "single bar loose enough for PERSUADE would retire the "
                       "gate on ASAP-AES. `bar` is the fallback for a corpus "
                       "with no entry, and it is deliberately the tighter of "
                       "the two so a new corpus fails loudly rather than "
                       "passing quietly.",
            },
            {
                "id": "bare_surname_exposure",
                "label": "bare-surname exposure",
                "unit": "%",
                "op": "<=",
                "bar": 1.25,
                "requires": ["census"],
                "why": "How many ordinary US surnames a bare mention would keep "
                       "by mistake. Watches every new single-token tier.",
            },
            {
                "id": "latency_regression",
                "label": "latency vs last release",
                "unit": "%",
                "op": "<=",
                "bar": 8.0,
                "requires": ["corpus", "latency_baseline"],
                "why": "How much slower this port redacts the corpus than the "
                       "last release does, per implementation, with both "
                       "measured on the same machine minutes apart. Two "
                       "designs preceded this one and each decided a release "
                       "wrongly. An absolute 10 ms bar passed on a laptop and "
                       "failed on the runner enforcing it, so 0.2.3 published "
                       "to PyPI and npm while RubyGems refused the same "
                       "commit. A stored per-release baseline then red-lit "
                       "main on unchanged code at +8.33%, because the profile "
                       "it pinned — ubuntu-latest — is not a machine: 36 "
                       "processes over six runners spread 67% in Ruby, 26% in "
                       "Python and 21% in TypeScript on identical code, and "
                       "the label served five CPU models. Timing the previous "
                       "release HERE cancels every one of those terms, "
                       "leaving within-process noise of 0.7-3.3%. The figure "
                       "is the median of every essay x every repeat pooled — "
                       "100 samples, asset load and a full warmup pass "
                       "excluded — NOT a percentile: at n=20 essays a p95 IS "
                       "the maximum, and a maximum moves on a scheduling "
                       "pause rather than on code. Without a paired record the "
                       "gate reports NOT MEASURED and says why, because one "
                       "side of a comparison is not a gate.",
            },
            {
                "id": "asset_entries",
                "label": "asset entries",
                "unit": "count",
                "op": ">=",
                "bar": 1.0,
                "requires": [],
                "why": "A gazetteer that reads back empty redacts every public "
                       "figure in every essay — privacy-safe, product-hostile, "
                       "and invisible to every other gate.",
            },
        ],
    }


# ---------------------------------------------------------------------------
# The span layer — can a port put an offset back in the student's coordinates?
# ---------------------------------------------------------------------------
#
# `frames.json` pins the masked bytes and `golden.mapping` pins the restoration
# pairs, and between them they still say nothing about WHERE anything sits. That
# is the gap this document closes, and it is not a cosmetic one: a host that
# renders a highlight over a student's own essay is working in original
# coordinates, the detector produced its spans in masked coordinates, and
# `{NAME_1}` is not the width of the name it replaced. Every offset after the
# first replacement is displaced by the cumulative delta.
#
# So the arithmetic that undoes that displacement is a third thing a port has to
# reproduce, alongside the bytes and the numbering — and unlike those two it is
# pure: given the masked text and the restore map, the answer is a walk with an
# accumulator and no gazetteer, no oracle and no asset in sight. A port can pass
# this document before it can mask anything, which is why the cases here are
# generated from the fixture frames AND from a table of hand-built degenerates
# that no essay would produce.
#
# **Why it is a separate file rather than a section of `frames.json`.** The
# degenerate cases have no frame — "a placeholder the map does not cover" is not
# a sentence, it is a state a caller can be handed by a mode that produces no map
# at all. Filing them under a frame would mean inventing a frame, and an invented
# frame is transcription wearing ground truth's clothes.

SPANS_FILENAME = "spans.json"

#: Masked text and restore map for the states no essay produces, each named for
#: the rule it pins. These are the cases that decide whether two ports agree
#: about *declining*, which is the half of the contract a real frame cannot
#: exercise: a frame always has a complete map, so a frame can never say what
#: happens without one.
SPAN_EDGE_CASES: dict[str, tuple[str, dict[str, str]]] = {
    # No map at all — the guard-bedrock mode's state. The honest answer is no spans
    # and identity translation, NOT "nothing was masked": the text plainly
    # contains a placeholder and we cannot say how wide the name behind it was.
    "no_map": ("I sat next to {NAME_1} in class.", {}),
    # A map that covers one placeholder and not the other. Refused wholesale
    # rather than answered for the half it can place, because a caller can
    # handle "no spans" and cannot detect a wrong offset.
    "partial_map": (
        "{NAME_1} and {NAME_2} walked home.",
        {"{NAME_1}": "Marguerite"},
    ),
    # A map with nothing to apply it to. Yields no spans and must not raise.
    "map_without_placeholders": ("Nobody in this sentence.", {"{NAME_1}": "Ada"}),
    "empty_text": ("", {"{NAME_1}": "Ada"}),
    # The same person twice. TWO spans off ONE map entry, and the second span's
    # original offset depends on the first's delta — the case that catches an
    # implementation keyed on map entries instead of on occurrences in the text.
    "repeated_placeholder": (
        "{NAME_1} told me what {NAME_1} thought.",
        {"{NAME_1}": "Deshawn"},
    ),
    # Nothing between two placeholders, so the second's new_start equals the
    # first's new_end. Catches an off-by-one in the walk that a gap would hide.
    "adjacent_placeholders": (
        "{NAME_1}{NAME_2} sat together.",
        {"{NAME_1}": "Bo", "{NAME_2}": "Jo"},
    ),
    "placeholder_at_start": ("{NAME_1} spoke first.", {"{NAME_1}": "Ada"}),
    "placeholder_at_end": ("The last word was {NAME_1}", {"{NAME_1}": "Ada"}),
    "whole_text_is_placeholder": ("{NAME_1}", {"{NAME_1}": "Ada Lovelace"}),
    # A placeholder WIDER than what it replaced, so the running delta is
    # positive and original offsets run BEHIND masked ones. Every real frame
    # has some of each; a port that assumed one sign would pass a corpus and
    # fail here.
    "placeholder_wider_than_original": ("{NAME_1} won.", {"{NAME_1}": "Bo"}),
    # Above the Basic Multilingual Plane, and the reason these are here rather
    # than in a port's own suite: an offset is the one output that crosses the
    # language boundary — our pipeline computes spans in Python and renders the
    # highlight in a browser. JavaScript's `.length` and a regex `index` count
    # UTF-16 code units, so a transliterated port is exactly right on ASCII and
    # one-per-astral-character wrong above the BMP. Every other case in this
    # table is ASCII, which means without these the spec could not catch the one
    # divergence this layer is most likely to have. Same class of defect as the
    # ASCII-only `\b` the primitives layer was built to catch.
    "astral_before_placeholder": ("\U0001f389 {NAME_1} won.", {"{NAME_1}": "Bo"}),
    "astral_between_placeholders": (
        "{NAME_1} \U0001f389 {NAME_2} tied.",
        {"{NAME_1}": "Bo", "{NAME_2}": "Jo"},
    ),
    "astral_inside_the_original": (
        "Signed, {NAME_1}",
        {"{NAME_1}": "Bo \U0001f984 Jo"},
    ),
    # BMP but multi-byte — the case that separates a code-POINT bug from a
    # BYTE-offset bug. A port indexing UTF-8 bytes is wrong here and right on
    # the astral cases above only by accident.
    "accented_before_placeholder": ("Café with {NAME_1}.", {"{NAME_1}": "Bo"}),
    "mixed_entity_types": (
        "Call {PHONE_1} or write {EMAIL_1} at {SCHOOL_1}.",
        {
            "{PHONE_1}": "555-867-5309",
            "{EMAIL_1}": "a@b.example",
            "{SCHOOL_1}": "P.S. 118",
        },
    ),
}


def _span_probe_offsets(bound: int, edges: Sequence[tuple[int, int]]) -> list[int]:
    """Every offset worth asking about, given the text length and the spans.

    Boundaries plus one either side of each, because the two translations are
    half-open and every disagreement between two implementations of a half-open
    interval lives within one character of an edge. Interiors are included
    because an offset INSIDE a placeholder is the one input with no faithful
    answer — it has no counterpart in the other coordinate system — and the two
    functions resolve it by a stated convention rather than by arithmetic, so a
    port could get every boundary right and still disagree here.
    """
    wanted = {0, bound}
    for start, end in edges:
        wanted.update((start - 1, start, start + 1, (start + end) // 2,
                       end - 1, end, end + 1))
    return sorted(o for o in wanted if 0 <= o <= bound)


def _span_case(case_id: str, masked: str, restore_map: dict[str, str]
               ) -> dict[str, Any]:
    """One case, answered by the reference for every question a port must answer."""
    from vicary.redaction import RedactionResult, derive_spans
    from vicary.redaction import to_original as _to_original
    from vicary.redaction import to_redacted as _to_redacted

    spans = derive_spans(masked, restore_map)
    result = RedactionResult(text=masked, intervened=bool(spans), char_units=0,
                             restore_map=restore_map)
    original = result.original()
    return {
        "case_id": case_id,
        "masked": masked,
        "restore_map": dict(restore_map),
        # The reconstruction, recorded even though it is derivable from the two
        # fields above: a port whose spans are right and whose slicing is wrong
        # produces correct spans and garbled text, and only this field says so.
        "original": original,
        "spans": [
            {
                "orig_start": span.orig_start,
                "orig_end": span.orig_end,
                "new_start": span.new_start,
                "new_end": span.new_end,
            }
            for span in spans
        ],
        "to_original": [
            [offset, _to_original(offset, spans)]
            for offset in _span_probe_offsets(
                len(masked), [(s.new_start, s.new_end) for s in spans]
            )
        ],
        "to_redacted": [
            [offset, _to_redacted(offset, spans)]
            for offset in _span_probe_offsets(
                len(original), [(s.orig_start, s.orig_end) for s in spans]
            )
        ],
    }


def build_spans_document() -> dict[str, Any]:
    """The offset-translation contract as data: cases in, answers out.

    Two sources, deliberately. The fixture frames give real masker output —
    multi-pass, mixed entity types, deltas of both signs — and
    :data:`SPAN_EDGE_CASES` gives the states a frame cannot reach, including the
    two where the contract is to *refuse*. Frames that redacted nothing are
    skipped: a case with no placeholders is already covered once by
    ``map_without_placeholders`` and adding thirty of them would pad the file
    without constraining anything.
    """
    from vicary.eval.recall import build_redactor

    redactor = build_redactor(REFERENCE_ARM, None)
    cases = [
        _span_case(f"edge:{name}", masked, restore_map)
        for name, (masked, restore_map) in SPAN_EDGE_CASES.items()
    ]
    for frame in fx.ALL_FRAMES:
        applied = redactor._apply(frame.sentence, source="INPUT")
        if not applied.restore_map:
            continue
        cases.append(
            _span_case(f"frame:{frame.frame_id}", applied.text,
                       dict(applied.restore_map))
        )
    return {
        "document_version": DOCUMENT_VERSION,
        "fixture_version": fx.FIXTURE_VERSION,
        "reference_arm": REFERENCE_ARM,
        # Stated in the document because a port reading it needs to know that
        # an offset landing inside a placeholder is answered by convention. Both
        # conventions collapse the placeholder's interior onto its own leading
        # edge in the OTHER coordinate system, which is the only choice that
        # keeps the two functions inverse at every boundary.
        "conventions": {
            "to_original": "an offset inside a placeholder maps to the start of "
                           "the span the placeholder replaced",
            "to_redacted": "an offset inside a replaced span maps to the start "
                           "of its placeholder",
            "absent_or_partial_map": "no spans, and both translations are the "
                                     "identity",
        },
        "cases": cases,
    }

# ---------------------------------------------------------------------------
# The placeholder guard: what a host must never show a reader
# ---------------------------------------------------------------------------
#
# The other documents here specify how text is MASKED. This one specifies the
# opposite boundary: whether a string a host is about to display still carries a
# placeholder, including the shapes a model writes when it paraphrases one back.
# It is pure — text in, answers out — and the cases are hand-built, because a
# leak is a state the masker never produces on purpose.
#
# Each case carries its INTENT (`leaks`), written by hand, beside the reference's
# answers. `tools/tests/test_conformance.py` asserts the two agree, so a pattern
# change that starts matching "Ms. Name" fails on the intent rather than being
# re-exported as the new truth. The pattern's source text is recorded too: all
# three ports compile the same bytes, and a port that drifts fails there first.

PLACEHOLDERS_FILENAME = "placeholders.json"

#: ``case_id -> (text, leaks)``. ``leaks`` is the hand-written intent.
PLACEHOLDER_CASES: dict[str, tuple[str, bool]] = {
    # vicary's own grammar, as minted.
    "canonical:numbered": ("How exactly does microplastic affect a specific "
                           "{NAME_1}?", True),
    "canonical:unnumbered": ("Contact me at {EMAIL} after class.", True),
    "canonical:long_kind": ("My number is {US_SOCIAL_SECURITY_NUMBER}.", True),
    "canonical:location": ("We drove to {LOCATION_2} last summer.", True),
    # An upper-case token in braces that names no kind is still the grammar —
    # reported as OTHER so its letters are not echoed.
    "canonical:unknown_kind": ("The {FOO_BAR} was unexpected.", True),
    # What a model writes when it paraphrases one back.
    "paraphrase:square": ("Ask [NAME_1] about the essay.", True),
    "paraphrase:angle": ("You mention <LOCATION_1> twice.", True),
    "paraphrase:mixed_case": ("Your friend {Name_1} helped.", True),
    "paraphrase:lower_case": ("Your friend {name_1} helped.", True),
    "paraphrase:inner_spaces": ("Your friend { NAME_1 } helped.", True),
    "paraphrase:tab_inside": ("Your friend [\tNAME_1\t] helped.", True),
    "paraphrase:mismatched_brackets": ("Your friend {NAME_1] helped.", True),
    "paraphrase:bare_numbered": ("Your friend NAME_1 helped.", True),
    "paraphrase:bare_at_end": ("The essay names NAME_12", True),
    "paraphrase:bare_compound_kind": ("Logged from IP_ADDRESS_1 today.", True),
    "paraphrase:person": ("This reminds me of [Person].", True),
    "paraphrase:unfilled_template": ("Dear {name}, great work!", True),
    "paraphrase:double_brace": ("Dear {{name}}, great work!", True),
    "mixed:several_kinds": ("{NAME_1} emailed [EMAIL] from <location_2>.", True),
    # Above the Basic Multilingual Plane: offsets count code points in every
    # port, so a JavaScript port reporting UTF-16 code units fails here.
    "offsets:astral": ("🦭 waves at {NAME_1} 🦭 and NAME_2.", True),
    # Prose the guard must leave alone.
    "negative:plain_text": ("A clear thesis and three strong examples.", False),
    "negative:empty": ("", False),
    "negative:code_braces": ("Use {x} and {0} and {} in the formula.", False),
    "negative:word_name": ("Write your NAME at the top.", False),
    "negative:title_name": ("Ms. Name graded the quiz.", False),
    "negative:bracketed_word": ("See [Name of the book] for details.", False),
    "negative:parentheses": ("Fill in (NAME) on the form.", False),
    "negative:lower_bare": ("Set name_1 = 3 in the code.", False),
    "negative:longer_word": ("FILENAME_1 and NAMES_1 are variables.", False),
    "negative:unnumbered_bare": ("PHONE and EMAIL are fields.", False),
    "negative:kind_inside_word": ("[NAMEPLATE] and <NAMES> are not kinds.", False),
    "negative:html": ("Use <b>bold</b> and [1] citations.", False),
    "negative:bare_number_attached": ("NAME_1x and xNAME_1 are not tokens.", False),
    "negative:student_ellipsis": ("I waited … and waited.", False),
    # Sentence handling for the prose scrub: the honorific must not split.
    "scrub:honorific": ("Great work. Unlike Ms. {NAME_1}, you cite sources. "
                        "Keep going!", True),
    "scrub:initial_and_eg": ("Cite e.g. your sources. J. {NAME_1} said so. "
                             "Well done.", True),
    "scrub:every_sentence": ("Ask {NAME_1} about {LOCATION_2}.", True),
    "scrub:other_kind_fallback": ("Mention {EMAIL} here.", True),
    "scrub:quote_before_punct": ("He met {NAME_1}.", True),
    "scrub:newlines": ("First point.\n{NAME_1} disagrees!\nLast point?", True),
}


def _placeholder_case(case_id: str, text: str, leaks: bool) -> dict[str, Any]:
    from vicary.placeholders import find_placeholders, scrub_placeholders

    prose = scrub_placeholders(text)
    quote = scrub_placeholders(text, quote=True)
    return {
        "case_id": case_id,
        "text": text,
        "leaks": leaks,
        "matches": [
            {"text": m.text, "kind": m.kind, "start": m.start, "end": m.end}
            for m in find_placeholders(text)
        ],
        "scrub_prose": {"text": prose.text, "removed": prose.removed},
        "scrub_quote": {"text": quote.text, "removed": quote.removed},
    }


def build_placeholders_document() -> dict[str, Any]:
    """The placeholder guard's contract as data: the pattern, cases, answers."""
    from vicary import placeholders as ph

    return {
        "document_version": DOCUMENT_VERSION,
        "kinds": list(ph.PLACEHOLDER_KINDS),
        "other_kind": ph.OTHER_KIND,
        "generic_stand_ins": dict(ph.GENERIC_STAND_INS),
        # Source text, compiled by every port as-is. Written in the dialect the
        # three engines share, so the bytes can be the same.
        "pattern": ph.PLACEHOLDER_LIKE.pattern,
        "sentence_end": ph.SENTENCE_END.pattern,
        "conventions": {
            "offsets": "start and end count code points, not UTF-16 code units",
            "kind": "upper-cased, brackets and spaces stripped, any _n suffix "
                    "dropped; a kind not in `kinds` is reported as `other_kind`",
            "scrub_prose": "drop each sentence carrying a placeholder and join "
                           "the rest with single spaces; when every sentence "
                           "carries one, replace each placeholder with its "
                           "generic stand-in (`this` when none is listed)",
            "scrub_quote": "replace each placeholder with an ellipsis, collapse "
                           "the whitespace around every ellipsis to one space, "
                           "close it up before punctuation, and trim",
        },
        "cases": [
            _placeholder_case(case_id, text, leaks)
            for case_id, (text, leaks) in PLACEHOLDER_CASES.items()
        ],
    }


# ---------------------------------------------------------------------------
# Candidate sources — a host detector's spans through the reference arm
# ---------------------------------------------------------------------------
#
# A source is a callable, so the file cannot hold one. It holds what each port
# builds one from: every occurrence of `word`, found with that port's own string
# index, as `kind`, in the listed order. Offsets therefore differ by port on an
# astral character (code points, characters, UTF-16 units) and `masked` must not.

CANDIDATE_SOURCE_FILENAME = "candidate_source.json"

#: ``case_id -> (text, ((word, kind), ...))``.
CANDIDATE_SOURCE_CASES: dict[str, tuple[str, tuple[tuple[str, str], ...]]] = {
    # A kept native name absorbs a source span lying wholly inside it: a source
    # that splits "John Steinbeck" (RoBERTa does) must not mask "John".
    "fragment_inside_kept_notable": (
        "In class we read Of Mice and Men by John Steinbeck, and I liked it.",
        (("John", "NAME"),)),
    "split_name_inside_kept_notable": (
        "In class we read Of Mice and Men by John Steinbeck, and I liked it.",
        (("John", "NAME"), ("Steinbeck", "NAME"))),
    # The same for a native span the keep list kept, and a span reaching past it
    # still masks.
    "fragment_inside_keep_entry": ("We read the poem by Dana Okafor in class.",
                                   (("Dana", "NAME"),)),
    "source_extends_past_keep_entry": ("We read the poem by Dana Okafor in class.",
                                       (("Okafor in", "NAME"),)),
    # The same for a native span the landmark table kept and one surname
    # corroboration kept (a tokenizer splits "O'Connor" at the apostrophe); a span
    # reaching past either still masks.
    "fragment_inside_kept_landmark": ("We hiked through Okafor Park last summer.",
                                      (("Okafor", "NAME"),)),
    "source_extends_past_kept_landmark": ("We hiked through Okafor Park last summer.",
                                          (("Okafor Park last", "NAME"),)),
    "fragment_inside_corroborated_surname": (
        "We read Flannery O'Connor in class. O'Connor wrote about faith.",
        (("Connor", "NAME"),)),
    "source_extends_past_corroborated_surname": (
        "We read Flannery O'Connor in class. O'Connor wrote about faith.",
        (("Connor wrote", "NAME"),)),
    # A native span skip_kinds dropped absorbs nothing: with affiliation off, a
    # name inside the organisation still masks.
    "name_inside_skipped_organization": ("My aunt runs Dana Okafor Industries in town.",
                                         (("Dana Okafor", "NAME"),)),
    "empty_source": ("My friend kowalski and Maria Lopez went to the park.", ()),
    "native_missed": ("My friend kowalski and Maria Lopez went to the park.",
                      (("kowalski", "NAME"),)),
    "native_wins_overlap": ("My friend kowalski and Maria Lopez went to the park.",
                            (("Lopez went", "NAME"),)),
    # Native's "Mark Twain" is kept as notable, so it must not block a source span
    # it overlaps: overlaps resolve among the spans that survive the filters.
    "kept_native_partial_overlap": ("We studied Mark Twain okafor.",
                                    (("Twain okafor", "NAME"),)),
    "kept_native_inside_source": ("We studied Mark Twain okafor.",
                                  (("Mark Twain okafor", "NAME"),)),
    "widest_wins_either_order": ("My friend jan kowalski came over.",
                                 (("kowalski", "NAME"), ("jan kowalski", "NAME"))),
    "location": ("We drove to springfield on Sunday.", (("springfield", "LOCATION"),)),
    "organization": ("I volunteer at sunnyvale robotics every week.",
                     (("sunnyvale robotics", "ORGANIZATION"),)),
    "every_kind": ("kowalski drove to springfield for sunnyvale robotics.",
                   (("kowalski", "NAME"), ("springfield", "LOCATION"),
                    ("sunnyvale robotics", "ORGANIZATION"))),
    "repeated_name_one_placeholder": ("kowalski said hi. Later kowalski left.",
                                      (("kowalski", "NAME"),)),
    "astral_before_name": ("\U0001f389\U0001f389 My friend kowalski came over.",
                           (("kowalski", "NAME"),)),
    "notable_lowercase": ("We studied lincoln and his speeches in class.",
                          (("lincoln", "NAME"),)),
    "writer_named_by_source": ("Marguerite wrote this with kowalski.",
                               (("Marguerite", "NAME"), ("kowalski", "NAME"))),
}


#: ``case_id -> redact options`` for the cases that need any: ``keep`` (the
#: keep list) and ``categories``, as each port's redact entry point takes them.
CANDIDATE_SOURCE_OPTIONS: dict[str, dict[str, Any]] = {
    "fragment_inside_keep_entry": {"keep": ["Dana Okafor"]},
    "source_extends_past_keep_entry": {"keep": ["Dana Okafor"]},
    "name_inside_skipped_organization": {"categories": {"affiliation": "skip"}},
}


def _occurrences(text: str, word: str, kind: str) -> list[Any]:
    from vicary.name_candidates import Candidate

    out, at = [], text.find(word)
    while at >= 0:
        out.append(Candidate(word, at, at + len(word), kind))
        at = text.find(word, at + 1)
    return out


def build_candidate_source_document() -> dict[str, Any]:
    """The reference arm's bytes with a fixture candidate source, per case."""
    from vicary.eval.recall import build_redactor, fixture_identity

    identity = fixture_identity()
    cases = []
    for case_id, (text, contribute) in CANDIDATE_SOURCE_CASES.items():
        def source(t: str, contribute=contribute) -> list[Any]:
            return [c for word, kind in contribute for c in _occurrences(t, word, kind)]

        options = CANDIDATE_SOURCE_OPTIONS.get(case_id, {})
        redactor = build_redactor(REFERENCE_ARM, None, candidate_source=source,
                                  keep=frozenset(options.get("keep", ())),
                                  categories=options.get("categories"))
        case = {
            "case_id": case_id,
            "text": text,
            "contribute": [{"word": w, "kind": k} for w, k in contribute],
            "masked": redactor._apply(text, source="INPUT").text,
        }
        if options:
            case["options"] = options
        cases.append(case)
    return {
        "document_version": DOCUMENT_VERSION,
        "reference_arm": REFERENCE_ARM,
        "identity": {"first_name": identity.first_name, "last_name": identity.last_name,
                     "school_name": identity.school_name},
        "conventions": ("Build the source from `contribute`: every occurrence of each "
                        "`word`, case-sensitive, found with the port's own string index, "
                        "as `kind`, in the listed order. Redact `text` with the identity "
                        "through the port's default redact entry point, passing any "
                        "`options` (`keep`: the keep list; `categories`: the category "
                        "modes); the output must equal `masked` byte for byte."),
        "cases": cases,
    }


def dumps(document: dict[str, Any]) -> str:
    """Canonical serialisation: sorted keys, two-space indent, trailing newline.

    Fixed so that "the committed file equals a fresh export" is a byte
    comparison. Any formatting freedom here turns that check into a parse-and-
    compare, and a parse-and-compare cannot tell a reformat from an edit.
    """
    return json.dumps(document, indent=2, sort_keys=True,
                      ensure_ascii=False) + "\n"


# ---------------------------------------------------------------------------
# Read back
# ---------------------------------------------------------------------------


def frames_from_document(document: dict[str, Any]) -> tuple[fx.Frame, ...]:
    """Rebuild :class:`~vicary.eval.fixture.Frame` objects from the document.

    Exists so Python runs the conformance suite the way a port does — off the
    file — rather than off the literals it exported. Otherwise Python is not a
    participant in its own parity check, and the file could be wrong in a way
    only the other two languages would discover.
    """
    version = document.get("document_version")
    if version != DOCUMENT_VERSION:
        raise ValueError(
            f"conformance document version {version!r} is not "
            f"{DOCUMENT_VERSION}; refusing to read it rather than guessing "
            f"which fields moved"
        )
    out = []
    for raw in document["frames"]:
        spans = tuple(
            fx.Span(
                entity=s["entity"],
                literal=s["literal"],
                verdict=s.get("verdict", fx.VERDICT_REDACT),
                expect_count=s.get("expect_count"),
                expect=s.get("expect"),
                kept_by=s.get("kept_by", "notability"),
                redacted_by=s.get("redacted_by", "absence"),
                note=s.get("note", ""),
            )
            for s in raw["spans"]
        )
        out.append(fx.Frame(
            frame_id=raw["frame_id"],
            sentence=raw["sentence"],
            spans=spans,
            held_out=raw.get("held_out", False),
            prompt_context=raw.get("prompt_context", ""),
            note=raw.get("note", ""),
        ))
    return tuple(out)


def load_frames_document(path: Path | None = None) -> dict[str, Any]:
    """Read ``conformance/frames.json``. Raises when it is absent."""
    if path is None:
        directory = conformance_dir()
        if directory is None:
            raise FileNotFoundError(
                "no conformance/ directory above this module — the spec lives in "
                "the repository, not in an installed distribution"
            )
        path = directory / FRAMES_FILENAME
    return json.loads(Path(path).read_text(encoding="utf-8"))


def load_gates_document(path: Path | None = None) -> dict[str, Any]:
    """Read ``conformance/gates.json``. Raises when it is absent."""
    if path is None:
        directory = conformance_dir()
        if directory is None:
            raise FileNotFoundError(
                "no conformance/ directory above this module — the spec lives in "
                "the repository, not in an installed distribution"
            )
        path = directory / GATES_FILENAME
    return json.loads(Path(path).read_text(encoding="utf-8"))


def load_placeholders_document(path: Path | None = None) -> dict[str, Any]:
    """Read ``conformance/placeholders.json``. Raises when it is absent."""
    if path is None:
        directory = conformance_dir()
        if directory is None:
            raise FileNotFoundError(
                "no conformance/ directory above this module — the spec lives in "
                "the repository, not in an installed distribution"
            )
        path = directory / PLACEHOLDERS_FILENAME
    return json.loads(Path(path).read_text(encoding="utf-8"))


def load_spans_document(path: Path | None = None) -> dict[str, Any]:
    """Read ``conformance/spans.json``. Raises when it is absent.

    Absent is an error rather than an empty document for the reason
    ``_conformance-check`` exists: a port that finds no spec and reports success
    has checked its offset arithmetic against nothing.
    """
    if path is None:
        directory = conformance_dir()
        if directory is None:
            raise FileNotFoundError(
                "no conformance/ directory above this module — the spec lives in "
                "the repository, not in an installed distribution"
            )
        path = directory / SPANS_FILENAME
    return json.loads(Path(path).read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# CLI — `python -m vicary.eval.conformance --write`
# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(
        prog="vicary-conformance",
        description="Emit the fixture and the gates as language-neutral JSON.",
    )
    ap.add_argument("--write", action="store_true",
                    help="write conformance/frames.json and gates.json in place "
                         "(default: print frames.json to stdout)")
    ap.add_argument("--dir", default="",
                    help="conformance directory (default: found above this "
                         "module)")
    args = ap.parse_args(argv)

    frames_doc = dumps(build_frames_document())
    gates_doc = dumps(build_gates_document())
    primitives_doc = dumps(build_primitives_document())
    spans_doc = dumps(build_spans_document())
    placeholders_doc = dumps(build_placeholders_document())
    candidate_source_doc = dumps(build_candidate_source_document())
    from vicary.eval.adlib_conformance import ADLIB_FILENAME, build_adlib_document
    adlib_doc = dumps(build_adlib_document())

    if not args.write:
        print(frames_doc, end="")
        return 0

    directory = Path(args.dir) if args.dir else conformance_dir()
    if directory is None:
        print("no conformance/ directory found; pass --dir", flush=True)
        return 2
    directory.mkdir(parents=True, exist_ok=True)
    (directory / FRAMES_FILENAME).write_text(frames_doc, encoding="utf-8")
    (directory / GATES_FILENAME).write_text(gates_doc, encoding="utf-8")
    (directory / PRIMITIVES_FILENAME).write_text(primitives_doc, encoding="utf-8")
    (directory / SPANS_FILENAME).write_text(spans_doc, encoding="utf-8")
    (directory / PLACEHOLDERS_FILENAME).write_text(placeholders_doc,
                                                   encoding="utf-8")
    print(f"wrote {directory / FRAMES_FILENAME}")
    print(f"wrote {directory / GATES_FILENAME}")
    print(f"wrote {directory / PRIMITIVES_FILENAME}")
    print(f"wrote {directory / SPANS_FILENAME}")
    print(f"wrote {directory / PLACEHOLDERS_FILENAME}")
    (directory / CANDIDATE_SOURCE_FILENAME).write_text(candidate_source_doc,
                                                       encoding="utf-8")
    print(f"wrote {directory / CANDIDATE_SOURCE_FILENAME}")
    (directory / ADLIB_FILENAME).write_text(adlib_doc, encoding="utf-8")
    print(f"wrote {directory / ADLIB_FILENAME}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
