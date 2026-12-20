"""Read an assignment's sources into an explicit list of names redaction should keep.

A student asked to write about "The Story of Thor" will write "Thor", and nothing in
the essay alone separates him from a classmate. The source does. The list holds every
capitalised name the sources use, and :class:`DocumentSources` decides, for one essay,
which of those names to honour.
"""

from __future__ import annotations

import logging
import math
from bisect import bisect_left
from collections.abc import Iterable, Mapping
from types import MappingProxyType
from typing import cast

from vicary import _re as re
from vicary import _whitespace as _ws
from vicary import dates
from vicary._items import string_items

#: Keep a listed name unless the essay ties it to the writer, or the sources only
#: ever use it as the front of a longer name.
RULE_STRICT = "strict"
#: Keep every listed name, whoever the essay says it is.
RULE_EVERY = "every"
SOURCE_RULES = (RULE_STRICT, RULE_EVERY)
DEFAULT_SOURCE_RULE = RULE_STRICT

# ---- Associations: more ways strict ties a source name to the writer -------------
# Every type is off by default. Each names a kind of tie a student has to someone they
# write about, and fires when one of its terms stands near a source name, unless the
# sources themselves use that term. Turn types on where a leak costs more than a lost name.

#: A type fires on "my"/"our" before one of its terms ("my cousin Luke", "my coach
#: called Luke"), and on the shared writer-action cues ("I lent my notes to Luke",
#: "Luke told me").
CUE_ROLE = "role"
#: A type fires on one of its terms anywhere near the name ("Luke sat with us at lunch").
CUE_CONTEXT = "context"
ASSOCIATION_CUES = (CUE_ROLE, CUE_CONTEXT)
#: How near a term must stand: anywhere in the name's sentence, or a number of words.
PROXIMITY_SENTENCE = "sentence"
_MAX_PROXIMITY = 50

FAMILIAL = "familial"
SOCIAL = "social"
ACADEMIC = "academic"
PROFESSIONAL = "professional"
ORGANIZATIONAL = "organizational"
SETTING = "setting"
ASSOCIATION_TYPES = (FAMILIAL, SOCIAL, ACADEMIC, PROFESSIONAL, ORGANIZATIONAL, SETTING)
DEFAULT_SOURCE_ASSOCIATIONS: frozenset[str] = frozenset()

#: The word lists of the shared writer-action cues, read whenever a role type is on.
INTERACTION = "interaction"

FAMILIAL_TERMS = (
    "mom", "mother", "mommy", "dad", "father", "daddy", "parent", "parents", "stepmom",
    "stepmother", "stepdad", "stepfather", "stepbrother", "stepsister", "brother",
    "brothers", "sister", "sisters", "sibling", "siblings", "twin", "cousin", "cousins",
    "aunt", "auntie", "uncle", "niece", "nephew", "grandma", "grandmother", "granny",
    "nana", "grandpa", "grandfather", "grandparent", "grandparents", "godmother",
    "godfather", "abuela", "abuelo", "tia", "tio", "husband", "wife", "son", "daughter",
)
SOCIAL_TERMS = (
    "friend", "friends", "best friend", "bestie", "bff", "buddy", "pal", "neighbor",
    "neighbour", "neighbors", "neighbours", "roommate", "bunkmate", "pen pal",
    "girlfriend", "boyfriend", "crush", "ex",
)
ACADEMIC_TERMS = (
    "classmate", "classmates", "lab partner", "study partner", "partner", "deskmate",
    "seatmate", "tutor", "teacher", "teachers", "principal", "counselor", "counsellor",
    "librarian", "bus driver",
)
#: "work" is left out: "my work" in an essay is nearly always the essay itself.
PROFESSIONAL_TERMS = (
    "boss", "manager", "supervisor", "coworker", "coworkers", "colleague", "colleagues",
    "employer", "customer", "client", "doctor", "dentist", "nurse", "therapist",
    "babysitter", "nanny", "company", "job", "workplace", "office", "shift", "store",
    "business", "firm", "agency", "internship", "intern", "mentor",
)
ORGANIZATIONAL_TERMS = (
    "teammate", "teammates", "coach", "captain", "team", "club", "band", "orchestra",
    "choir", "squad", "crew", "league", "tournament", "practice", "rehearsal",
    "rehearsals", "concert", "game", "games", "theater", "theatre", "drama", "church",
    "youth group", "pastor", "priest", "rabbi", "imam", "temple", "synagogue", "mosque",
    "congregation", "scouts", "troop", "scoutmaster", "camp", "gym", "ymca",
)
SETTING_TERMS = (
    "homeroom", "lunch", "recess", "cafeteria", "hallway", "playground", "locker",
    "backpack", "bus", "library", "class", "period", "homework", "quiz", "quizzes",
    "test", "exam", "midterm", "project", "notes", "markers", "calculator", "charger",
    "phone", "hoodie", "hoodies", "sleepover", "birthday", "weekend", "summer", "mall",
    "movie", "movies", "party", "house", "yard", "backyard", "porch", "bedroom",
    "dinner", "pizza",
)
#: "I ___ Luke": what the writer does with someone they know. "…" stands for up to
#: four words ("I borrowed my old textbook from Luke").
WRITER_ACTIONS = (
    "met", "saw", "asked", "told", "helped", "thanked", "called", "texted", "visited",
    "invited", "hugged", "beat", "lent", "gave", "showed", "borrowed … from",
    "traded … with", "argued with", "sat next to", "sat with", "sat beside",
    "went … with", "played … with", "hung out with", "talked to", "talked with",
    "studied with", "worked with", "walked with", "grew up with", "shared … with",
    "waved … to", "owe", "miss", "love", "hate", "trust",
)
#: "Luke ___ me": what someone the writer knows does to them.
ACTIONS_ON_WRITER = (
    "told", "asked", "helped", "showed", "gave", "lent", "texted", "called", "invited",
    "taught", "reminded", "convinced", "bet", "owes", "owed", "let", "made", "sent",
    "bought", "handed", "dared", "teased", "beat", "joined", "met", "hugged",
    "thanked", "saved", "drove", "picked", "walked", "ignored", "bugs", "annoys",
    "understands", "understood",
)

#: Terms that are no clue by default: fit on 350 essays plus 40 tuning sentences,
#: each masked more source names than classmates it saved. A role cue beside the name
#: ("my friend Thor") still reads them. Each type's default ``ignore`` holds its own.
PRUNED_TERMS = (
    "job", "test", "crew", "birthday", "friends", "teachers", "friend", "games", "shift",
    "wife", "teacher",
)
#: A clue's weight: a term in the name's sentence, pointed when the sentence has a
#: first-person word ("Thor was my team's hero"), impersonal when not ("Thor was the
#: team's hero"). Each sentence counts once; a name masks once its essay's clues sum
#: to :data:`TIE_SCORE`.
POINTED_CLUE = 2
IMPERSONAL_CLUE = 1
TIE_SCORE = 2
#: Endings a term's last word may take: -s, -es, -ed, -d, -ing, and -ing for a final e.
INFLECTIONS = ("s", "es", "ed", "d", "ing")

#: Each type's settings: ``terms``, ``cue``, ``proximity`` and ``ignore``.
#: Read-only, so a host that mutates what it reads cannot change every later call.
DEFAULT_ASSOCIATION_SETTINGS: Mapping[str, Mapping[str, object]] = MappingProxyType({
    name: MappingProxyType({
        **given, "proximity": PROXIMITY_SENTENCE,
        "ignore": tuple(
            term for term in cast("tuple[str, ...]", given["terms"]) if term in PRUNED_TERMS
        ),
    })
    for name, given in {
        FAMILIAL: {"terms": FAMILIAL_TERMS, "cue": CUE_ROLE},
        SOCIAL: {"terms": SOCIAL_TERMS, "cue": CUE_ROLE},
        ACADEMIC: {"terms": ACADEMIC_TERMS, "cue": CUE_ROLE},
        PROFESSIONAL: {"terms": PROFESSIONAL_TERMS, "cue": CUE_ROLE},
        ORGANIZATIONAL: {"terms": ORGANIZATIONAL_TERMS, "cue": CUE_CONTEXT},
        SETTING: {"terms": SETTING_TERMS, "cue": CUE_CONTEXT},
    }.items()
})
DEFAULT_INTERACTION: Mapping[str, tuple[str, ...]] = MappingProxyType(
    {"writer_actions": WRITER_ACTIONS, "actions_on_writer": ACTIONS_ON_WRITER}
)

_LETTER = "A-Za-zÀ-ÿ"
_WORD = rf"[A-Z][{_LETTER}]*(?:['’\-][{_LETTER}]+)*"
_RUN = re.compile(rf"{_WORD}(?: {_WORD}){{0,4}}")
_LOWER_WORD = re.compile(rf"(?<![{_LETTER}])[a-z][a-z'’\-]*(?![{_LETTER}])")
#: Text that ends this way leaves the next capital to grammar, not to a name.
_SENTENCE_START = re.compile(r"(?:^|[.!?:\n])[ \"“‘'(\[]*\Z")
#: Words that never begin or end a name, however they are capitalised.
FUNCTION_WORDS = frozenset(
    "the a an and or but of in on at to for from by with as it he she they we i you "
    "his her their this that these those when where what who why how if then so not "
    "no is was are were be do does did after before while since because during "
    "despite although however one two my our your its there here all some many most"
    .split()
)
#: "me and Daniel", "Daniel and I".
_WITH_WRITER_BEFORE = re.compile(r"(?<![a-z])(?:me|i) and \Z")
_WITH_WRITER_AFTER = re.compile(r" and (?:i|me)(?![a-z])")
#: "I live in Akron", "my family moved to Akron", "we're from Akron".
_WRITERS_HOME = re.compile(
    r"(?<![a-z])(?:i|we|my|our)(?![a-z])[^.!?\n]{0,40}(?:(?<![a-z])(?:"
    r"(?:live|lives|lived|living|born|raised|grew up|moved|moving|stay|stayed)"
    r" (?:in|to|near|from|around)"
    r"|(?:am|are|is|was|were|come|comes|came) from"
    r"|hometown(?: of| is|,)?)|'(?:m|re) from) \Z"
)
_CONTEXT = 90
#: Whether a clue's sentence is read in any case ("My cousin", "I'm", "Mom"), or as
#: written and lower case only, as the measured prototype read it (no capital "I",
#: sentence-initial "My" or "We", or capitalised term, and no "I'm"). Open, for Blake.
CLUE_READS_ANY_CASE = True
#: "I", "my", "we", ...: a sentence with one makes its clue pointed.
_FIRST_PERSON = re.compile(r"(?<![a-z])(?:i|me|my|mine|myself|we|us|our|ours|ourselves)(?![a-z])")
#: The prototype's reading: as written, and "I'm" or "we're" is none.
_FIRST_PERSON_AS_WRITTEN = re.compile(
    r"(?<![a-z])(?:i|me|my|mine|myself|we|us|our|ours|ourselves)(?![a-z'])"
)
#: What may stand between a sentence's head and its first word.
_OPENING = re.compile(r"[ \t\r\n\f\v\"“‘'(\[]*")


#: Spelled out rather than ``\\s``/``\\w`` so the three ports read the same characters.
_S = r"[ \t\r\n\f\v]"
_W = r"[a-z0-9_]"
#: Gap whitespace is the same set without the newline, which ends a sentence and stops a relation.
_G = r"[ \t\r\f\v]"
#: One filler word of a relation: it may carry apostrophes ("teacher's") and hyphens ("step-").
_GW = r"[a-z0-9_à-öø-ÿ]"
_GAP = rf"{_GW}+(?:['’]{_GW}+)*(?:{_G}+|-)"


def _phrase(words: str) -> str:
    """One entry of :data:`WRITER_ACTIONS` as a pattern; "…" allows up to four words."""
    gap = rf"{_G}+(?:{_GAP}){{0,4}}"
    return gap.join(f"{_G}+".join(part.split()) for part in words.split("…"))


#: One entry of a list, as its cue reads it: lower-case words separated by single
#: spaces; only ``writer_actions`` takes "…" between two of them.
_PHRASE = re.compile(r"[a-z0-9_]+(?: [a-z0-9_]+)*\Z")
_ACTION = re.compile(r"[a-z0-9_]+(?: (?:… )?[a-z0-9_]+)*\Z")
_SETTING_KEYS = ("terms", "cue", "proximity", "ignore")

logger = logging.getLogger(__name__)


def round_setting(
    where: str, value: object, minimum: int, maximum: int | None, expected: str
) -> int:
    """``value`` as a whole number in ``minimum..maximum``, rounding any finite number.

    Rounds half away from zero (2.5 is 3, -2.5 is -3), the same in every port, and
    the range applies to the rounded value. A value that was not whole logs a warning.
    NaN, infinity, booleans, strings and ``None`` raise ``ValueError`` saying ``expected``.
    """
    refusal = ValueError(f"{where} must be {expected}, got {value!r}")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise refusal
    if isinstance(value, float):
        if not math.isfinite(value):
            raise refusal
        magnitude = math.floor(abs(value))
        if abs(value) - magnitude >= 0.5:
            magnitude += 1
        rounded = -magnitude if value < 0 else magnitude
    else:
        rounded = value
    if rounded < minimum or (maximum is not None and rounded > maximum):
        raise refusal
    if rounded != value:
        logger.warning("%s is not a whole number (%r); using %d", where, value, rounded)
    return rounded


def _entries(
    where: str, entries: object, shape: re.Pattern[str], *, empty: bool
) -> tuple[str, ...]:
    entries = string_items(where, entries, only_strings=False)
    bad = [entry for entry in entries if not isinstance(entry, str) or not shape.match(entry)]
    if bad or not (entries or empty):
        raise ValueError(
            f"{where} must be a {'' if empty else 'non-empty '}list matching "
            f"{shape.pattern!r}, got {bad or entries}"
        )
    return entries


def check_association_settings(
    settings: Mapping[str, Mapping[str, object]] | None,
) -> tuple[dict[str, dict], dict[str, tuple[str, ...]]]:
    """Each type's settings and the interaction cues, with ``settings``' keys in place.

    ``settings`` maps a type of :data:`ASSOCIATION_TYPES` to any of ``terms``, ``cue``,
    ``proximity`` and ``ignore``, or :data:`INTERACTION` to ``writer_actions`` and
    ``actions_on_writer``; whatever it leaves out keeps its default.
    """
    types = {name: dict(value) for name, value in DEFAULT_ASSOCIATION_SETTINGS.items()}
    interaction = dict(DEFAULT_INTERACTION)
    if settings is None:
        return types, interaction
    if not isinstance(settings, Mapping):
        raise TypeError("source_association_settings must map type names to settings")
    unknown = sorted(set(settings) - set(ASSOCIATION_TYPES) - {INTERACTION})
    if unknown:
        raise ValueError(
            f"source_association_settings keys must be drawn from "
            f"{ASSOCIATION_TYPES + (INTERACTION,)}, got {unknown}"
        )
    for name, given in settings.items():
        if not isinstance(given, Mapping):
            raise TypeError(f"source_association_settings[{name!r}] must be a mapping")
        keys = tuple(DEFAULT_INTERACTION) if name == INTERACTION else _SETTING_KEYS
        extra = sorted(set(given) - set(keys))
        if extra:
            raise ValueError(
                f"source_association_settings[{name!r}] keys must be drawn from {keys}, got {extra}"
            )
        where = f"source_association_settings[{name!r}]"
        if name == INTERACTION:
            for key, entries in given.items():
                shape = _ACTION if key == "writer_actions" else _PHRASE
                interaction[key] = _entries(f"{where}[{key!r}]", entries, shape, empty=False)
            continue
        chosen = types[name]
        for key, value in given.items():
            if key in ("terms", "ignore"):
                chosen[key] = _entries(f"{where}[{key!r}]", value, _PHRASE, empty=key == "ignore")
            elif key == "cue":
                if value not in ASSOCIATION_CUES:
                    raise ValueError(
                        f"{where}['cue'] must be one of {ASSOCIATION_CUES}, got {value!r}"
                    )
                chosen[key] = value
            elif value == PROXIMITY_SENTENCE:
                chosen[key] = value
            else:
                chosen[key] = round_setting(
                    f"{where}['proximity']", value, 1, _MAX_PROXIMITY,
                    f"{PROXIMITY_SENTENCE!r} or a number of words that rounds to "
                    f"1 to {_MAX_PROXIMITY}",
                )
    return types, interaction


def _alternation(terms: Iterable[str]) -> str:
    """Longest first, so "best friend" is tried before "friend"; ties in code-point order."""
    return "|".join(
        f"{_G}+".join(term.split()) for term in sorted(terms, key=lambda t: (-len(t), t))
    )


def _inflections(term: str) -> list[str]:
    """``term`` and, when its last word has three letters or more, that word's endings."""
    *head, last = term.split(" ")
    forms = [last]
    if len(last) >= 3:
        forms += [last + ending for ending in INFLECTIONS]
        if last.endswith("e"):
            forms.append(last[:-1] + "ing")
    return [" ".join([*head, form]) for form in forms]


class _Association:
    """One type's settings, compiled."""

    def __init__(self, settings: Mapping[str, object]) -> None:
        # check_association_settings has already validated every value's shape.
        self.cue = cast(str, settings["cue"])
        self.proximity = cast("str | int", settings["proximity"])
        self.ignore = tuple(cast("tuple[str, ...]", settings["ignore"]))
        listed = cast("tuple[str, ...]", settings["terms"])
        terms = _alternation(listed)
        #: Each written form of a term -> the terms it may be ("games" is "games" or "game").
        self.forms: dict[str, list[str]] = {}
        for term in listed:
            for form in _inflections(term):
                self.forms.setdefault(form, []).append(term)
        #: A clue: any form of a term, anywhere in the span read.
        self.clue = re.compile(rf"(?<![a-z])(?:{_alternation(self.forms)})(?![a-z])")
        if self.cue == CUE_ROLE:
            #: "my cousin Luke", "Luke, my coach": a term right beside the name
            #: fires whatever the sources say.
            self.before = re.compile(
                rf"(?<![a-z])(?:my|our){_G}+(?:{_GAP}){{0,2}}(?:{terms})"
                rf"{_G}*,?{_G}*(?:named{_G}+)?\Z"
            )
            self.after = re.compile(
                rf"\A{_G}*(?:,{_G}*)?(?:who{_G}+is{_G}+|was{_G}+)?(?:my|our){_G}+"
                rf"(?:{_GAP}){{0,2}}(?:{terms})(?![a-z])"
            )
            #: In a source, "his friend Don" or "Don, her coach": a companion the
            #: source names (group 1 or 2), not an owner ("his aunt Katie's farm").
            role = rf"(?:{_W}+{_S}+){{0,2}}(?:{terms})"
            self.companion = re.compile(
                rf"(?<![a-zA-Z])(?i:his|her|their|my|our){_S}+(?i:{role})(?![a-z]){_S}*,?{_S}*"
                rf"([A-Z][a-z]+)(?![a-zA-Z'’])"
                rf"|(?<![a-zA-Z])([A-Z][a-z]+),?{_S}+(?i:his|her|their){_S}+(?i:{role})(?![a-z])"
            )


class _InteractionPatterns:
    """The shared writer-action cues, read whenever a role type is on."""

    def __init__(self, words: Mapping[str, tuple[str, ...]]) -> None:
        self.writer_acts = re.compile(
            rf"(?<![a-z])(?:i|we){_G}+(?:{_GAP}){{0,3}}?(?:"
            + "|".join(_phrase(action) for action in words["writer_actions"])
            + rf"){_G}+(?:{_GAP}){{0,4}}\Z"
        )
        self.acts_on_writer = re.compile(
            rf"\A[^a-z0-9_\n]*(?:{_GAP}){{0,2}}?(?:"
            + "|".join(f"{_G}+".join(word.split()) for word in words["actions_on_writer"])
            + rf"){_G}+(?:me|us)(?![a-z])"
        )


_SENTENCE_END = re.compile(r"[.!?\n]")
#: Abbreviations whose period never ends a sentence. Spelled with two-case classes,
#: not a case-insensitive flag, because the ports fold case differently ("ſ" is "s").
_ABBREVIATIONS = (
    "mr", "mrs", "ms", "mx", "dr", "prof", "st", "jr", "sr", "vs", "etc", "e.g", "i.e",
)


def _two_case(char: str) -> str:
    """``char`` as a class of itself and its single-character upper case, when they round-trip."""
    upper = char.upper()
    if len(upper) == 1 and upper != char and upper.lower() == char:
        return f"[{char}{upper}]"
    return re.escape(char)


_NOT_AN_END = re.compile(
    r"(?<![A-Za-z])(?:" + "|".join("".join(_two_case(c) for c in abbr) for abbr in _ABBREVIATIONS)
    + r")\."
)
#: The period leads, the lookbehind second, so the regex engine can skip ahead to a period.
_DIGIT_POINT = re.compile(r"\.(?<=[0-9]\.)(?=[0-9])")


def _whole_words(before: str, size: int) -> str:
    """The last ``size`` characters of ``before``, less a word the cut left half of."""
    tail = before[-size:]
    if len(before) > size and not re.match(_S, before[-size - 1]):
        cut = re.search(_S, tail)
        return tail[cut.end():] if cut else ""
    return tail


def _sentence_ends(text: str) -> list[int]:
    """Where each sentence of ``text`` ends, bar an abbreviation's period and "3.5"."""
    skipped = {
        at for match in _NOT_AN_END.finditer(text)
        for at in range(match.start(), match.end()) if text[at] == "."
    }
    skipped.update(match.start() for match in _DIGIT_POINT.finditer(text))
    return [match.start() for match in _SENTENCE_END.finditer(text) if match.start() not in skipped]
_SOURCE_SENTENCE = re.compile(r"(?<=[.!?])[ \t\r\n\f\v]+")
_ESSAY_SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+")
#: Words that make a bare front-only name a peer ("narciso told me"), not the source's.
_PEER_WORDS = re.compile(
    r"(?<![a-z])(me|we|us|our|kids?|class|classmates?|grade|school|play|plays|played|sits|sat"
    r"|yelled|told|besties?|friends?|lunch|recess|fun)(?![a-z])"
)
#: Not evidence that an essay sentence retells a source one.
_PRONOUNS = frozenset(
    "i me my mine you your he him his she her hers we us our they them their it its up s"
    .split()
)


def check_source_associations(types: Iterable[str], rule: str = RULE_STRICT) -> frozenset[str]:
    """``types`` as a set, if each is one of :data:`ASSOCIATION_TYPES` and ``rule`` uses them."""
    chosen = frozenset(string_items("source_associations", types, only_strings=False))
    unknown = sorted(chosen - set(ASSOCIATION_TYPES), key=str)
    if unknown:
        raise ValueError(
            f"source_associations must be drawn from {ASSOCIATION_TYPES}, got {unknown}"
        )
    if chosen and rule != RULE_STRICT:
        raise ValueError(f"source_associations only apply to source_rule {RULE_STRICT!r}")
    return chosen


def check_source_rule(rule: str) -> str:
    """``rule`` if it is one of :data:`SOURCE_RULES`."""
    if rule not in SOURCE_RULES:
        raise ValueError(f"source_rule must be one of {SOURCE_RULES}, got {rule!r}")
    return rule


def without_possessive(word: str) -> str:
    """``Homer's``, ``Homer’s`` or ``Achilles'`` without the possessive; case is the caller's."""
    # No regex: it runs on every word of the literary-evidence read, as in TypeScript.
    if word.endswith(("'s", "’s")):
        return word[:-2]
    if word.endswith(("'", "’")):
        return word[:-1]
    return word


class SourceAllowlist:
    """The names one assignment's sources supply.

    ``terms`` is the explicit list, lower-cased, so a host can log or review it: it is
    the assignment's vocabulary and holds nothing a student wrote. ``front_only`` is
    the part of it the sources never use alone ("Daniel" where they write "Daniel
    Boone" and then "Boone"), which :data:`RULE_STRICT` does not honour.
    """

    def __init__(
        self,
        sources: Iterable[str],
        rule: str = DEFAULT_SOURCE_RULE,
        associations: Iterable[str] = DEFAULT_SOURCE_ASSOCIATIONS,
        association_settings: Mapping[str, Mapping[str, object]] | None = None,
    ) -> None:
        texts = [text for text in string_items("sources", sources) if text]
        self.rule = check_source_rule(rule)
        #: Which of :data:`ASSOCIATION_TYPES` are on.
        self.associations = check_source_associations(associations, self.rule)
        #: Every type's settings and the interaction cues, defaults unless replaced.
        self.settings, self.interaction = check_association_settings(association_settings)
        self._types = {
            name: _Association(self.settings[name]) for name in sorted(self.associations)
        }
        self._interaction = (
            _InteractionPatterns(self.interaction)
            if any(t.cue == CUE_ROLE for t in self._types.values()) else None
        )
        terms: set[str] = set()
        front: set[str] = set()
        alone: set[str] = set()
        lower = {word for text in texts for word in _LOWER_WORD.findall(text)}
        for text in texts:
            for match in _RUN.finditer(text):
                raw = match.group(0).split(" ")
                words = [without_possessive(word.lower()) for word in raw]
                first = 0
                if _SENTENCE_START.search(text[max(0, match.start() - 8):match.start()]):
                    while first < len(words) and (
                        words[first] in FUNCTION_WORDS or words[first] in lower
                    ):
                        first += 1
                for i in range(first, len(words)):
                    if i + 1 < len(words) and raw[i].lower() == words[i]:
                        front.add(words[i])
                    else:
                        alone.add(words[i])
                    for j in range(i + 1, len(words) + 1):
                        if words[i] in FUNCTION_WORDS or words[j - 1] in FUNCTION_WORDS:
                            continue
                        if j == i + 1 and (len(words[i]) < 2 or words[i] in lower):
                            continue
                        terms.add(" ".join(words[i:j]))
        self.terms = frozenset(terms)
        self.front_only = frozenset((front - alone) & terms)
        #: Each front-only word's longer source terms ("narciso" -> "narciso rodriguez").
        self.fronts = {
            word: tuple(t for t in terms if t.startswith(word + " ")) for word in self.front_only
        }
        #: Every full date the sources print: the source's dates, never a birth date.
        self.dates = dates.dates_in(texts)
        #: Every word the sources use, lower-cased; a term whose last word is here never fires.
        self.vocabulary = frozenset(
            word.lower() for text in texts for word in re.findall(rf"[{_LETTER}]+", text)
        ) if self.associations else frozenset()
        #: One-word interaction verbs: "our sister told" is a role, "our sister planet" is not.
        self._verbs = frozenset(
            action for actions in self.interaction.values() for action in actions
            if " " not in action
        )
        #: A companion's first name -> the words of the source sentences naming them.
        self._companions = self._find_companions(texts)

    def _find_companions(self, texts: list[str]) -> dict[str, frozenset[str]]:
        # Every role type's terms, on or off: who the sources call a companion is a fact about them.
        if self._interaction is None:
            return {}
        roles = [
            (self._types.get(name) or _Association(settings)).companion
            for name, settings in self.settings.items() if settings["cue"] == CUE_ROLE
        ]
        names = {
            (match.group(1) or match.group(2)).lower()
            for text in texts for role in roles for match in role.finditer(text)
        }
        echoes: dict[str, set[str]] = {name: set() for name in names}
        for text in texts:
            for sentence in _SOURCE_SENTENCE.split(text):
                words = {word.lower() for word in re.findall(rf"[{_LETTER}]+", sentence)}
                for name in names & words:
                    echoes[name] |= words - FUNCTION_WORDS - _PRONOUNS - {name}
        return {name: frozenset(words) for name, words in echoes.items()}


class DocumentSources:
    """Which of an allowlist's names to keep in one essay.

    A name is answered once for the whole essay. Under :data:`RULE_STRICT`, one
    "my friend Daniel" is enough to mask every "Daniel" in it.
    """

    def __init__(self, allowlist: SourceAllowlist, text: str) -> None:
        self._allowlist = allowlist
        self._text = text
        self._answers: dict[str, bool] = {}
        self._sentence_near: dict[tuple[int, int, int], bool] = {}
        # Where each sentence ends, so a mention's sentence is two bisects, not a scan;
        # found on first use, since most essays never ask for a sentence.
        self._ends: list[int] | None = None
        self._lowered: dict[int, str] = {}

    def keeps(self, name: str) -> bool:
        """Whether the sources vouch for ``name`` here."""
        key = " ".join(without_possessive(word) for word in _ws.split(name.lower()))
        if key not in self._allowlist.terms:
            return False
        if self._allowlist.rule == RULE_EVERY:
            return True
        if key not in self._answers:
            self._answers[key] = (
                (key not in self._allowlist.front_only or self._front_is_the_sources(key))
                and not self._is_tied_to_the_writer(key)
            )
        return self._answers[key]

    def _front_is_the_sources(self, key: str) -> bool:
        """Whether a front-only ``key`` ("narciso") is the source's own here.

        Only when the essay also prints a longer source term it fronts ("narciso
        rodriguez") and no sentence naming it bare carries a peer word.
        """
        fronts = self._allowlist.fronts.get(key, ())
        low = self._text.lower()
        bare = re.compile(rf"(?<![{_LETTER}]){re.escape(key)}(?![{_LETTER}])")
        whole = (rf"(?<![{_LETTER}]){re.escape(f)}(?![{_LETTER}])" for f in fronts)
        if not any(re.search(pattern, low) for pattern in whole):
            return False
        for sentence in _ESSAY_SENTENCE.split(low):
            for front in fronts:
                sentence = sentence.replace(front, " ")
            if bare.search(sentence) and _PEER_WORDS.search(sentence):
                return False
        return True

    def _is_tied_to_the_writer(self, key: str) -> bool:
        from vicary.name_candidates import (
            is_a_common_lower_case_word,
            names_someone_the_writer_knows,
        )

        # A strong tie reads a mention in any case ("my friend thor"); a clue only a
        # capitalised one. A word English writes lower case ("will", "hope") ties only
        # capitalised mid-sentence, whatever stands beside it.
        common = " " not in key and is_a_common_lower_case_word(key)
        cased = _two_case(key[0]).startswith("[")
        mention = re.compile(
            rf"(?<![{_LETTER}]){''.join(_two_case(c) for c in key)}(?![{_LETTER}])"
        )
        score = 0
        weights: dict[int, int] = {}
        for match in mention.finditer(self._text):
            start, end = match.span()
            capital = not cased or self._text[start] != key[0]
            if common and not (capital and not self._opens_a_sentence(start, end)):
                continue
            before = self._text[max(0, start - _CONTEXT):start].lower().replace("’", "'")
            after = self._text[end:end + _CONTEXT].lower()
            if (_WITH_WRITER_BEFORE.search(before) or _WITH_WRITER_AFTER.match(after)
                    or _WRITERS_HOME.search(before)
                    or names_someone_the_writer_knows(self._text, start, end)
                    or self._is_decisive(start, end, before, after)):
                return True
            # A full name ("Jim Garvin") is the source's; only a cue beside it ties it.
            if not capital or " " in _ws.strip(self._text[start:end]):
                continue
            sentence = self._sentence(start, end)
            weight = self._clue(sentence, start, end)
            if weight > weights.get(sentence[1], 0):
                score += weight - weights.get(sentence[1], 0)
                weights[sentence[1]] = weight
                if score >= TIE_SCORE:
                    return True
        return False

    def _opens_a_sentence(self, start: int, end: int) -> bool:
        """Whether only spaces, quotes and brackets precede ``start`` in its sentence."""
        head = self._sentence(start, end)[1]
        return _OPENING.fullmatch(self._text[head:start]) is not None

    def _is_decisive(self, start: int, end: int, before: str, after: str) -> bool:
        """Whether a role cue beside ``start:end`` or a writer-action cue ties it to the writer."""
        allowlist = self._allowlist
        interaction = allowlist._interaction
        if interaction is not None:
            if interaction.writer_acts.search(_whole_words(before, 70)):
                return True
            if interaction.acts_on_writer.match(after):
                # "Don asked me" retells the source when Don is a companion it names
                # and the sentence shares a word with the source's sentences on him.
                echo = allowlist._companions.get(_ws.split(self._text[start:end])[0].lower())
                if echo is None:
                    return True
                sentence = self._sentence(start, end)
                if not echo & set(re.findall(rf"[{_LETTER}]+", sentence[0].lower())):
                    return True
        for association in allowlist._types.values():
            if association.cue == CUE_ROLE:
                if association.before.search(before):
                    return True
                role = association.after.match(after)
                # "Venus, our sister planet": a source word after the term makes it a description.
                if role and not self._describes(after[role.end():]):
                    return True
        return False

    def _clue(self, sentence: tuple[str, int], start: int, end: int) -> int:
        """The weight of the clue ``start:end``'s sentence carries: pointed, impersonal or none."""
        read = self._lower(sentence) if CLUE_READS_ANY_CASE else sentence[0]
        first_person = _FIRST_PERSON if CLUE_READS_ANY_CASE else _FIRST_PERSON_AS_WRITTEN
        for association in self._allowlist._types.values():
            proximity = association.proximity
            if isinstance(proximity, str):
                # Sentence proximity: the answer is the same for every mention in it.
                key = (id(association), sentence[1], len(sentence[0]))
                if key not in self._sentence_near:
                    self._sentence_near[key] = self._names_a_clue(association, read)
                found = self._sentence_near[key]
            else:
                window = self._window(sentence, start, end, proximity)
                found = self._names_a_clue(association, window)
            if found:
                return POINTED_CLUE if first_person.search(read) else IMPERSONAL_CLUE
        return 0

    def _names_a_clue(self, association: _Association, span: str) -> bool:
        """Whether ``span`` holds a form of one of ``association``'s terms that is a clue.

        Neither the word written nor the term may be the sources' word, and a term
        whose tail is an ``ignore`` phrase is none ("my best friend" with "best friend").
        """
        vocabulary = self._allowlist.vocabulary
        for match in association.clue.finditer(span):
            written = _ws.split(match.group(0))
            if written[-1] in vocabulary:
                continue
            for term in association.forms[" ".join(written)]:
                words = _ws.split(span[:match.start()]) + term.split(" ")
                if words[-1] not in vocabulary and not any(
                    words[-len(phrase.split(" ")):] == phrase.split(" ")
                    for phrase in association.ignore
                ):
                    return True
        return False

    def _describes(self, rest: str) -> bool:
        """Whether ``rest`` opens with a source content word, not a function word or verb."""
        match = re.match(rf"{_S}+([a-z]+)", rest)
        if match is None:
            return False
        word = match.group(1)
        allowlist = self._allowlist
        return word in allowlist.vocabulary and not (
            word in FUNCTION_WORDS or word in allowlist._verbs
        )

    def _sentence(self, start: int, end: int) -> tuple[str, int]:
        """The sentence holding ``start:end`` as written, and where it begins."""
        ends = self._ends
        if ends is None:
            ends = self._ends = _sentence_ends(self._text)
        before = bisect_left(ends, start)
        head = ends[before - 1] + 1 if before else 0
        after = bisect_left(ends, end)
        return self._text[head:ends[after] + 1 if after < len(ends) else len(self._text)], head

    def _lower(self, sentence: tuple[str, int]) -> str:
        """``sentence``'s text lower-cased, once per sentence."""
        text, head = sentence
        if head not in self._lowered:
            self._lowered[head] = text.lower()
        return self._lowered[head]

    @staticmethod
    def _window(sentence: tuple[str, int], start: int, end: int, words: int) -> str:
        """Up to ``words`` words either side of ``start:end``, inside its sentence."""
        text, head = sentence
        left = _ws.split(text[:start - head].lower())
        right = _ws.split(text[end - head:].lower())
        return " ".join(left[len(left) - words:] if words < len(left) else left) + " " + \
            text[start - head:end - head].lower() + " " + " ".join(right[:words])
