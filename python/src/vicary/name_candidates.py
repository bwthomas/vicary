"""Find the person-names a student wrote, so the notability filter can decide.

The shipped classifier masks only names it was *handed* — the student's own, from
their account — so it leaks every third-party name a student mentions: measured
at **0.0% on the held-out fixture frames**, in every frame, not sometimes. This
module is the other half: generate candidates from the text itself.

Precedence, and why it runs this way round
------------------------------------------
Finding capitalised name-shaped spans in English student prose is close to free.
The hard half is deciding which ones to *keep*, and the two cases look identical
syntactically:

    My cousin Terrence Okonkwo came over that summer     → redact
    My inspiration, Vincent van Gogh, painted for years  → keep

Both are first-person possessive, so a relational-trigger rule ("``my
<kinship-noun> <Name>``") gets van Gogh wrong. The discriminator has to be
**notability**, which is a lookup rather than a model. So: generate broadly here,
then ``notable → keep, everything else → redact``. Default-deny on names with an
allowlist of public figures, not the reverse.

Why generating broadly is the right bias
----------------------------------------
Essay-scoring corpora are distributed pre-anonymized: in ASAP, *all* proper nouns
are already placeholders — ``@PERSON``, ``@CAPS``, ``@ORGANIZATION``,
``@LOCATION`` at 22.6 tokens per essay. A model trained on such a corpus is not
perturbed by a redactor that masks proper nouns; masking moves its input *toward*
the training distribution, and text with real names in it is the
out-of-distribution case. So on the **inbound** path over-masking is
cheap, and recall is what to buy. Outbound is the opposite — a student reading
"great job describing your trip to ``{LOCATION}``" is a visible product defect —
which is why the notability oracle is injected rather than hardcoded, and can be
made stricter for the outbound pass.

Two routes in, and why the second one exists
--------------------------------------------
:data:`_CANDIDATE_RE` keys on capitalisation, which is free and covers the way
most students write. It scores **zero by construction** on ``then terrence
okonkwo showed up`` — there is no capital letter to key on — and the fixture says
so in as many words. So there is a second route: a case-insensitive scan seeded
on the gazetteer's given-name tier, wired in through :data:`GivenNameOracle`. See
:func:`_find_lowercase_candidates` for what it will and will not fire on.

Capitalisation is a clue, never the answer
------------------------------------------
Both routes weigh case rather than obeying it, because a writer who capitalises
most of their proper nouns still misses some and informal writers shout in ALL
CAPS. Three rules, each measured on 27 un-scrubbed student documents rather than
argued from the shape of English:

* A single-token span whose capital sits at a *sentence start* rests on a capital
  orthography required, so it needs a second signal — the given-name tier, or the
  document capitalising that same word mid-sentence somewhere else. See
  :func:`_capital_is_the_only_evidence` and :func:`_mid_sentence_capitals`.
* An all-caps run shorter than :data:`_ALLCAPS_RUN` inside mixed-case prose is
  emphasis. See :func:`_emphasis_spans`.
* :class:`CapitalisationHabit` raises the lowercase route's bar rather than
  closing the route, which is what suppressing it outright used to do. It is a
  four-state reading of the writer's own orthography and NOT a boolean, because
  the writer who both capitalises and drops capitals is 4 of 27 real documents
  and neither document-level treatment fits them.

All three are conditional on a given-name oracle being supplied: without one the
document's own capitals are the only evidence channel, and there is nothing to
corroborate a name mentioned once at a sentence start.

What runs *before* either route
-------------------------------
:func:`find_title_spans` protects the books, films and characters a student writes
*about*. It has to run against the raw text rather than against candidates,
because generation never produces a whole title: "To Kill a Mockingbird" splits on
the stoplisted "a" and comes back as "To {NAME} a {NAME}", which no lookup on
either half can undo.

``allcaps-writing`` remains partially handled by the first route. In an all-caps
sentence capitalisation carries no information, so the stoplist is doing all the
work and it will both miss names and over-fire on ordinary words. See
``eval_recall`` for both numbers.
"""

from __future__ import annotations

import bisect
import enum
import functools
import string
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import NamedTuple

from vicary import _re as re
from vicary import _whitespace as _ws
from vicary import fame as _fame
from vicary import lexicon
from vicary import lists as _lists
from vicary.sources import DocumentSources, SourceAllowlist, round_setting, without_possessive

#: Answers "is this a public figure, or otherwise topical?" ``True`` means keep.
#: Injected rather than hardcoded so the inbound pass (recall-biased) and the
#: outbound pass (precision-biased) can supply different oracles, and so the
#: offline gazetteer is a dependency rather than a hard import.
NotabilityOracle = Callable[[str], bool]

#: Answers "*which kind* of public thing is this?", returning the gazetteer's
#: tier name. A strictly richer signal than :data:`NotabilityOracle`, and needed
#: only where "keep" is too coarse an answer: surname corroboration must fire on
#: a human's full name and on nothing else. The boolean oracle cannot express
#: that, and the consequence was measured rather than imagined — "Pintos are from
#: America" let a kept *place* establish "america" as a surname, and the same
#: mechanism would have let "Lake Powell" license a classmate's bare "Powell".
NotabilityTierOracle = Callable[[str], str]

#: Answers "is this a town?" — the *typing* question, asked only about a span
#: that is already being masked. A separate boolean rather than a verdict from
#: :data:`NotabilityTierOracle`, and the reason is a safety property rather than
#: a style preference: ``notability()``'s contract is ``verdict != NOT_NOTABLE
#: => KEEP``, so teaching it to return a settlement would turn every student's
#: hometown into a keep the moment some caller asked ``is_notable``. A settlement
#: must redact and merely wants a better placeholder, which is a different
#: question and gets a different oracle — the same shape as
#: :data:`GivenNameOracle`, the other tier that is not a keep.
SettlementOracle = Callable[[str], bool]

#: The tier a candidate must resolve to before it may establish a surname.
#: A place, a landmark, a work title and an already-bare iconic surname are all
#: excluded: none of them is a person written first-name-then-surname, so none of
#: them carries evidence about what a bare surname in the same document means.
CORROBORATING_TIER: str = "full_name"

#: The tiers whose keeps a first-person relation may override. Both are built
#: from strings that are *also* ordinary people's names: 578 title keys and
#: **33,682 full-name keys** are a common given name beside an ordinary US
#: surname ("Alice Adams" is a 1921 novel; "Alan Ford" is a footballer), and each
#: one keeps whichever private individual happens to carry it — 33,269 of them
#: measured doing exactly that.
#:
#: `full_name` is in here on a measurement that RETRACTS the reason it was left
#: out. The stated reason was that overriding it would redact "my hero Abraham
#: Lincoln"; it does not, because *hero*, *muse*, *inspiration*, *role model* and
#: *favourite* are admiration invocations and none of them is in
#: :data:`_RELATION_CUES`. Those pair with public figures as readily as with
#: relatives, which is precisely why they are not evidence — and it is why the
#: cue list is closed and hand-written rather than "any noun before the name".
#:
#: `iconic_short` joined on 2026-12-18: the tier holds bare given names too
#: ("Teresa", "Peter", "Calvin"), and "My cousin Teresa" or "Me and Peter" kept
#: the writer's own relative or classmate. Only the strict attached tie of
#: :func:`names_someone_the_writer_knows` reaches it; a bare iconic surname
#: discussed impersonally still has its document-level rule
#: (:func:`names_someone_in_the_writers_life`). `place` stays excluded: a place is
#: not a person.
OVERRIDABLE_TIERS: frozenset[str] = frozenset(
    {"title", "full_name", "demonym", "literary", "iconic_short"}
)

#: Answers "do lots of notable people share this first name?" — the **inverse**
#: signal to :data:`NotabilityOracle`. ``True`` is evidence the token names a
#: person, which on the inbound path means redact rather than keep. Injected for
#: the same reason: the gazetteer stays a dependency rather than a hard import,
#: and supplying it is what turns the lowercase route on.
GivenNameOracle = Callable[[str], bool]

#: Answers "is this string a published work or a fictional character?" ``True``
#: means keep. Separate from :data:`NotabilityOracle` because a title cannot be
#: resolved by looking up a candidate — candidate generation never *produces* the
#: whole title. "To Kill a Mockingbird" splits on the stoplisted "a" and comes
#: back as "To {NAME} a {NAME}", so the title has to be matched against the raw
#: text before generation runs, not against a candidate afterwards.
TitleOracle = Callable[[str], bool]

#: A caller's own detector (an ONNX model, an LLM, a customer's list): returns
#: candidates over the text it is given, each carrying its kind. They join native's
#: candidates and then face every keep, source, notability and relation filter, so
#: a provider adds recall without bypassing them. Unset, nothing changes.
#:
#: * **Offsets are Python ``str`` indices (code points).** Ruby's port uses character
#:   indices and TypeScript's UTF-16 code units, so a host porting a source re-derives
#:   offsets with that language's own ``index``; an astral character (an emoji) before
#:   a name shifts TypeScript's offsets by one per character.
#: * **The text is the name pass's reading text,** not the writer's raw text: structured
#:   spans (emails, phone numbers, addresses) are already placeholders by then.
#: * **It is called once per classifier pass,** synchronously, with no timeout and no
#:   size cap: once inbound, and once per outbound text when outbound has its own
#:   classifier. A slow source slows every redaction by that much; bound it yourself.
#: * **A bad span fails the whole redaction** (``ValueError``, naming the source):
#:   wrong kind, offsets outside the text, or offsets that do not hold ``text``. So
#:   does returning something other than an iterable of :class:`Candidate`
#:   (``TypeError``). Masking the wrong characters would be worse than refusing; a
#:   host that would rather degrade catches it around ``redact_inbound`` and retries
#:   without the source.
CandidateSource = Callable[[str], "Iterable[Candidate]"]

#: How many tokens a title match may span. The tier's longest entry is 36 tokens,
#: but scanning that far costs 36 lookups per token position for titles nobody
#: writes in an essay. 8 covers "To Kill a Mockingbird", "The Curious Incident of
#: the Dog in the Night-Time" is 10 and is NOT matched — a named limit, not an
#: oversight.
_TITLE_MAX_TOKENS: int = 8

#: Role titles and honorifics that introduce a name. Part of the span: masking
#: "Okonkwo" out of "Mrs. Okonkwo" leaves the relationship and the surname's
#: position, and students name teachers and coaches constantly.
_HONORIFICS: tuple[str, ...] = (
    "Mr", "Mrs", "Ms", "Miss", "Mx", "Dr", "Prof", "Professor", "Coach",
    "Officer", "Principal", "Rev", "Reverend", "Sgt", "Sergeant", "Capt",
    "Captain", "Sir", "Madam", "Fr", "Sister", "Brother", "Nurse", "Chief",
    "Aunt", "Uncle", "Grandma", "Grandpa", "Grandmother", "Grandfather",
    "Cousin", "Auntie",
)

#: Lowercase particles that sit *inside* a name. Without these, "Vincent van
#: Gogh" generates two candidates and the gazetteer has to know both halves.
_PARTICLES: tuple[str, ...] = (
    "van", "von", "de", "del", "della", "der", "den", "di", "da", "du", "la",
    "le", "los", "bin", "ibn", "al", "of", "the", "y",
)

#: Suffixes that make a capitalised span an organisation rather than a person.
#: Typed separately because the placeholder is what a student reads outbound.
_ORG_SUFFIXES: frozenset[str] = frozenset(
    {
        "inc", "inc.", "llc", "ltd", "corp", "corp.", "corporation", "company",
        "co", "co.", "insurance", "bank", "hospital", "clinic", "university",
        "college", "school", "academy", "institute", "foundation", "church",
        "temple", "mosque", "synagogue", "association", "society", "union",
        "department", "agency", "bureau", "committee", "council", "league",
        "team", "club", "store", "market", "restaurant", "airlines", "motors",
        "industries", "systems", "technologies", "group", "partners", "holdings",
    }
)

#: Suffixes that make a capitalised span a public landmark — topical by
#: construction, so kept without consulting the gazetteer. "Lincoln Memorial"
#: is the essay's subject; "Akron" in the same sentence is the student's town.
_LANDMARK_SUFFIXES: frozenset[str] = frozenset(
    {
        "memorial", "monument", "museum", "cathedral", "capitol", "bridge",
        "tower", "stadium", "arena", "park", "gardens", "canyon", "falls",
        "island", "mountain", "mountains", "river", "lake", "ocean", "sea",
        "desert", "valley", "peninsula", "statue", "palace", "castle", "temple",
        "pyramid", "wall", "trail", "highway", "zoo", "aquarium", "planetarium",
        "observatory", "library",
    }
)

#: Landmark words over 900 people bear as a surname (2010 census); "Library" is not one.
_SURNAME_LANDMARKS: frozenset[str] = frozenset(
    {
        "park", "wall", "lake", "temple", "castle", "falls", "arena", "bridge",
        "valley", "tower", "trail", "mountain", "island", "river", "sea",
    }
)

#: Stop-listed words over 3,000 people bear as a surname (2010 census), read as the
#: surname right after a first name ("Emma Young") or a title ("Mr. Long").
_EVERYDAY_SURNAMES: frozenset[str] = frozenset(
    {
        "young", "long", "short", "small", "best", "good", "low", "hard", "true",
        "back", "read", "call", "parent", "friend", "person", "weeks", "million", "look",
    }
)
#: The same, for words that as often end a place, a date or a nationality ("Lincoln High").
_EVERYDAY_PLACE_SURNAMES: frozenset[str] = frozenset(
    {
        "day", "may", "house", "high", "way", "place", "french", "english", "irish",
        "march", "june", "august",
    }
)
#: The same, for small words: a surname only after a listed first name or a title.
_SMALL_WORD_SURNAMES: frozenset[str] = frozenset(
    {"do", "he", "her", "to", "see", "an", "so", "will", "still", "more", "just"}
)

#: Capitalised words that are not names, read from the vendored lexicon.
#:
#: Deliberately broad: this list is the only thing standing between candidate
#: generation and "mask every capitalised word", and a capitalised ordinary word
#: is overwhelmingly sentence-initial. Skewed toward over-inclusion on purpose — a
#: missed name is one span and shows up in the recall number, while a wrongly-masked
#: common word corrupts every essay that uses it and shows up nowhere unless
#: somebody reads the prose.
#:
#: It is *data*, not a literal, because all three front doors need the same 421
#: words and a hand-transliterated stoplist diverges silently — see
#: :mod:`vicary.lexicon`. Loaded at import so an incomplete install fails on
#: import rather than on the first essay.
#:
#: **The union of two files, and every veto must use the union.** The split is
#: not thematic: :data:`_NEVER_CAPITALISED` holds the words a mid-sentence
#: capital is a *mistake* on, and :data:`_SOMETIMES_CAPITALISED` the ones
#: correct English capitalises inside a proper name ("Lincoln School"), in a
#: date ("in July") or as a nationality. Only one consumer needs that
#: distinction — :func:`capitalises_ordinary_words`, which reads a capital as
#: testimony about the writer — and reading it off the whole stoplist is what
#: made a document saying "in July" look like a sloppy capitaliser. Nothing
#: about candidate generation changes: the union here is word-for-word the list
#: that shipped as one file.
_NEVER_CAPITALISED: frozenset[str] = lexicon.load(lexicon.NEVER_CAPITALISED)
_SOMETIMES_CAPITALISED: frozenset[str] = lexicon.load(lexicon.SOMETIMES_CAPITALISED)
#: Words beside a name that are no half of it; :func:`inverted_name_halves` reads it.
_WORDS_BESIDE_A_NAME: frozenset[str] = lexicon.load(lexicon.WORDS_BESIDE_A_NAME)
#: Words right before a landmark in US places ("Memorial Park");
#: :func:`landmark_shaped_person` reads it.
_WORDS_BEFORE_A_LANDMARK: frozenset[str] = lexicon.load(lexicon.WORDS_BEFORE_A_LANDMARK)
_STOP_WORDS: frozenset[str] = lexicon.stop_words()
#: Words whose capital at a sentence start is the sentence's, not a name's: the
#: measured lexicon :func:`_subject_of_a_clause` exempts ("Laughter played").
_COMMON_LOWER_CASE: frozenset[str] = lexicon.load(lexicon.COMMON_LOWER_CASE)
#: Name words the corpora mostly write lower case: never a lone lower-case name.
_NAME_WORDS_LOWER_CASE: frozenset[str] = lexicon.load(lexicon.NAME_WORDS_LOWER_CASE)
#: Every word of a country or first-level division ("jersey" of new_jersey,
#: "america"): never a lone lower-case name.
_PLACE_LEXICON_WORDS: frozenset[str] = frozenset(
    part for name in (lexicon.PLACE_COUNTRIES, lexicon.PLACE_FIRST_LEVEL)
    for entry in lexicon.load(name) for part in entry.split("_"))
#: What may follow a lone lower-case name: a space, the end, or clause punctuation.
#: "don\x92t" and "don`t" split at a stray apostrophe, and "don" is a given name.
_LONE_NAME_FOLLOWERS = frozenset(".,;:!?)\"”")

#: Contraction and possessive tails. ``[A-Z][A-Za-z'’]*`` matches "I'm" as one
#: token, so without stripping these the stoplist never sees the word — "I'm"
#: and "As" were the two most common over-fires on real prose. The
#: *un*-apostrophized spellings students actually type ("im", "dont", "thats")
#: cannot be stripped this way because there is no clitic boundary to find, so
#: they are listed in :data:`_STOP_WORDS` directly. "im" is a given name in
#: Wikidata, which is how "im faithfull" and "im going" became name candidates.
_CLITICS: tuple[str, ...] = (
    "n't", "n’t", "'s", "’s", "'m", "’m", "'re", "’re", "'ve", "’ve",
    "'ll", "’ll", "'d", "’d", "'t", "’t",
)

#: An all-caps run this long or longer means capitalisation is not a signal, so
#: the stoplist carries the whole decision and a capital neither helps nor hurts.
#: A run *shorter* than this in an otherwise mixed-case document is the opposite
#: case: informal writers put one or two words in caps to shout, and "SLAM",
#: "WHACK" and "Nooooooo" are not names. Measured on 27 un-scrubbed student
#: documents, short all-caps runs were emphasis in every instance.
_ALLCAPS_RUN: int = 3

#: The letters a word is made of, pinned as explicit ranges so all three ports
#: agree byte for byte: ASCII plus the Latin-1 letters (U+00C0-U+00FF less the
#: multiplication and division signs). Before these, every class was ``[A-Za-z]``
#: and "María José Dueñas" was cut at each accent into "Mar", "Jos" and "Due",
#: which masked the fragments and left "ía", "é" and "ñas" behind. Letters past
#: Latin-1 (Ł, Ž, ş) still break a word; see the CHANGELOG.
_UPPER = "A-Z\u00c0-\u00d6\u00d8-\u00de"
_LOWER = "a-z\u00df-\u00f6\u00f8-\u00ff"
_LETTER = _UPPER + _LOWER

#: Any word token, used to find all-caps runs and mid-sentence capitals.
_WORD_TOKEN = re.compile(rf"[{_LETTER}][{_LETTER}'’-]*")

#: Where a sentence begins: start of text, after terminal punctuation and any
#: closing quote, after a line break, or immediately inside an *opening* quote. A
#: capital in one of these positions is required by orthography, so it is
#: evidence of nothing — which is the whole of the objection to treating a
#: capital as proof that a word is a name.
#:
#: The opening-quote arm was missing, and quoted material is how feedback refers
#: to a student's own words: "vivid words like 'Giggles filled the school'" put a
#: capital on `Giggles` for the same orthographic reason a full stop does, and it
#: masked as a name in text a student reads. Only the *capital* is discounted —
#: a real name inside quotes still carries the given-name tier, so "words like
#: 'Marisol' stand out" is unaffected.
#:
#: An apostrophe inside a word cannot match: the quote must not be preceded by a
#: letter, so "don't" and "Narciso's" are untouched.
_SENTENCE_BREAK = re.compile(
    rf"(?:\A|[.!?][\"'’”\)]*\s+|\n+|(?:(?<=\s)|\A)[\"'‘“](?=[{_LETTER}]))\s*"
)

#: One entirely-lowercase word. The leading ``\b`` is what keeps this from
#: matching the tail of a capitalised word — there is no word boundary between
#: the "T" and the "errence" of "Terrence", so the capitalised route keeps
#: exclusive claim on anything it can see.
_LOWER_TOKEN = re.compile(rf"\b[{_LOWER}][{_LOWER}'’-]*")


@functools.lru_cache(maxsize=1)
def _lower_tokens(text: str) -> tuple[tuple[str, int, int], ...]:
    """Each :data:`_LOWER_TOKEN` in ``text`` with its offsets.

    Both lowercase routes read the same essay.
    """
    return tuple([(m[0], m.start(), m.end()) for m in _LOWER_TOKEN.finditer(text)])


#: Word-initial particles that legitimately carry an interior capital, so an
#: interior capital on one of them is a name shape rather than orthographic
#: noise. Closed and small, which is the whole of this signal's safety argument:
#: `McDonald`, `MacArthur`, `DeShawn`, `DiCaprio`, `LaGrange`, `VanHalen`.
#:
#: The exemption is paid for in misses and the price is named here rather than
#: discovered later — `LaTer` and `DeCide` are indistinguishable from `LaGrange`
#: and `DeShawn` by orthography alone. It allows the particle exactly ONE
#: capital, at the position right after it, so a second interior capital still
#: fires; `dePenDs` is caught that way.
_INTERIOR_CAPITAL_PREFIXES: tuple[str, ...] = (
    "mc", "mac", "de", "di", "la", "le", "van", "von", "du", "da", "del",
    "san", "st",
)

#: Splits a word into the pieces an apostrophe or hyphen makes. `O'Brien` and
#: `Jean-Luc` are two initial capitals rather than one interior capital, and
#: without this split both read as orthographic noise — which would veto two of
#: the commonest surname shapes there are.
_PIECE = re.compile(r"[^'’\-‐-―]+")

#: The only shape a word with an interior capital can carry: a capital with a
#: word character in front of it. Every capital :func:`has_interior_capital` is
#: allowed to fire on sits at word-index 1 or later, so it is preceded either by
#: the word's own first character or by one of ``[A-Za-z'’-]``, and both are
#: inside this class. A document that fails this has no interior capital and
#: needs no word scan at all; a document that passes has told the scan exactly
#: where to look. That makes this a filter and never a second opinion — the
#: answer stays :func:`has_interior_capital`'s.
#:
#: Two characters, and it cannot backtrack. It replaced a precise word pattern
#: (``[A-Za-z][a-z'’-]*[A-Z][A-Za-z'’-]*``) that did: ``[a-z'’-]*[A-Z]`` is
#: retried at every letter of every word that has no capital after it, which is
#: most words in most documents, and running it over the whole text cost
#: twelvefold what running this one and walking out from its hits costs. The
#: walk is in :func:`_capitalises_inside_a_word`; the word it reaches is the
#: same substring :data:`_WORD_TOKEN` would have produced, because the walk uses
#: that token's own continuation class.
_INTERIOR_CAP_HINT = re.compile(rf"[{_LETTER}'’-][{_UPPER}]")

#: The characters :data:`_WORD_TOKEN` continues a word through, and the ones it
#: can *begin* a word on. Sets rather than the patterns themselves because the
#: interior-capital walk reads one character at a time — see
#: :func:`_capitalises_inside_a_word`.
_WORD_CONTINUES = frozenset(string.ascii_letters + "'’-")
_WORD_BEGINS = frozenset(string.ascii_letters)

#: Tokens a lowercase span must reach before it is emitted at all. Set to 2
#: deliberately, and it is the single decision that makes this route affordable —
#: see :func:`_find_lowercase_candidates`.
_LOWERCASE_MIN_TOKENS: int = 2

#: Determiners that make the word after them a common noun rather than a name.
#: "a little bit", "the guy thats", "our joy" — English does not put a bare
#: determiner in front of a person's given name, so this is a clean structural
#: signal rather than a word blacklist, and it does not grow with the corpus.
#: Measured on 25 ASAP essays it accounted for 22 of ~34 lowercase over-fire
#: seeds, `a` alone for 12. Possessives are included: a student writes "my cousin
#: terrence", never "my terrence".
#: Subject pronouns: the lowercase word after one is a verb, never a name seed.
_SUBJECT_PRONOUNS = frozenset(("i", "we", "you", "they", "he", "she"))

_DETERMINERS: frozenset[str] = frozenset(
    """
    a an the this that these those
    my your his her its our their
    some any no every each either neither both all
    another other such one two three
    most much many few several enough
    """.split()
)

#: Phonetic spellings of English stop words, each paired with the stop word it
#: spells. Young writers, and young writers whose first language is Spanish in
#: particular, spell the closed-class words by ear: "dey sai ai smel", "so ai dont
#: get mai clos dirtier". Several of those spellings are also given names the
#: tier knows — ``mai`` and ``sai`` at the generation floor, ``ai``, ``mi``,
#: ``de``, ``da`` and ``dat`` at the corroboration floor — so the lowercase route
#: seeded on them and masked "sai ai" and "mai clos", and the sentence-initial
#: rule let the tier vouch for "Ai", "Mi" and "De". On a synthetic child-writing draw
#: that put 3.05 name placeholders in a child ``ell_es`` essay against 0.86 in
#: its standard-English twin, and the words it removed were the content words
#: ("smell", "clothes") a reader downstream needed.
#:
#: The rule this list serves is the one the stoplist already states: a stop word
#: is never a candidate. A spelling of a stop word is the same word, so in a
#: document that writes this way it is a stop word too. Every target is on the
#: stoplist (``test_every_phonetic_spelling_targets_a_stop_word`` holds it
#: there), which is what keeps this from growing into a list of words someone
#: once saw masked.
#:
#: Not applied everywhere, because ``Mai``, ``Sai``, ``Dan`` and ``Ai`` are
#: people. See :func:`phonetic_function_words` for when a document qualifies.
#: Sorted for the conformance spec; the pairing is documentation and the
#: spelling is what is read.
_PHONETIC_FUNCTION_WORDS: dict[str, str] = {
    "ai": "i", "becuz": "because", "bicuz": "because", "bot": "but",
    "cud": "could", "da": "the", "dan": "than", "dat": "that", "de": "the",
    "deir": "their", "dem": "them", "den": "then", "dere": "there",
    "dese": "these", "dey": "they", "dis": "this", "dose": "those",
    "frum": "from", "hiz": "his", "iz": "is", "mai": "my", "mi": "me",
    "sai": "say", "sed": "said", "shud": "should", "sum": "some", "tu": "to",
    "wat": "what", "wen": "when", "wud": "would", "wuz": "was", "yu": "you",
    "yur": "your",
}

#: Distinct phonetic spellings a document must write in lower case before any of
#: them is read as a word rather than a name. One is a coincidence — a friend
#: called Mai, a Spanish "mi" in a quotation; two different ones is a writer
#: spelling by ear. On a synthetic child-writing draw (576 essays, 144 per dialect) no
#: standard-English essay writes more than one, 71 of 144 ``ell_es`` essays
#: write two or more, and 7 of 144 ``aave`` essays do (``dem``, ``dat``, ``dis``,
#: which are that dialect's own function words and safe to read as such).
_PHONETIC_REGISTER_MIN: int = 2

_PHONETIC_ALT = "|".join(
    sorted(_PHONETIC_FUNCTION_WORDS, key=lambda w: (-len(w), w))
)
_PHONETIC_TOKEN = re.compile(rf"(?<![{_LETTER}'’-])(?:{_PHONETIC_ALT})(?![{_LETTER}'’-])")


def phonetic_function_words(
    text: str, written_as_a_capital: frozenset[str] | set[str] = frozenset(),
) -> frozenset[str]:
    """The phonetic spellings this document uses as words, to be read as stops.

    Empty unless the document writes at least :data:`_PHONETIC_REGISTER_MIN`
    distinct spellings from :data:`_PHONETIC_FUNCTION_WORDS` in lower case. When
    it does, the answer is the spellings it writes in lower case — the writer's
    own testimony, the same kind :func:`written_in_lower_case` reads, that the
    token is a word to them — less any the document also capitalises
    mid-sentence, which is the opposite testimony and wins. So "Mai" survives in
    a document that writes "dey sai" if it never writes "mai" in lower case, and
    survives in one that does if it also writes "and Mai came" somewhere.
    """
    seen = frozenset(m.group(0) for m in _PHONETIC_TOKEN.finditer(text))
    if len(seen) < _PHONETIC_REGISTER_MIN:
        return frozenset()
    return frozenset(w for w in seen if w not in written_as_a_capital)


@dataclass(frozen=True)
class Candidate:
    """A name-shaped span, with the placeholder it would be masked as."""

    text: str
    start: int
    end: int
    #: ``NAME``, ``ORGANIZATION`` or ``LOCATION``.
    #:
    #: ``LOCATION`` was absent until 2026-08-07 on the argument that telling a
    #: place from a person needs NER and the inbound path does not need the
    #: distinction — both are placeholders in the training distribution. The first
    #: half of that is what changed: a settlement gazetteer tier is not NER, and
    #: it types the case that actually occurs. The second half was always the
    #: weaker claim, because the inbound path is not the only reader — a host that
    #: echoes the placeholder back writes "your trip to {NAME}".
    #:
    #: Still no ``LOCATION`` for a place that is *kept* (a landmark, a country):
    #: a kept span is never masked, so it has no placeholder to type.
    kind: str = "NAME"

    @property
    def placeholder(self) -> str:
        if self.kind in ("ORGANIZATION", "LOCATION"):
            return f"{{{self.kind}}}"
        return "{NAME}"


_HONORIFIC_SET: frozenset[str] = frozenset(h.lower() for h in _HONORIFICS)
_PARTICLE_ALT = "|".join(_PARTICLES)
#: One capitalised word, hyphens and apostrophes included so
#: "Raghunathan-Bell" and "O'Brien" stay whole, and the possessive comes with
#: the name rather than being left behind as a fragment.
_WORD = rf"[{_UPPER}][{_LETTER}'’]*(?:-[{_UPPER}][{_LETTER}'’]*)*"

def _compile_candidate_re(honorifics: tuple[str, ...]) -> re.Pattern[str]:
    """The candidate pattern for one honorific list (swappable; see :mod:`vicary.lists`)."""
    alt = "|".join(re.escape(h) for h in honorifics)
    lead = rf"(?: (?: {alt} ) \.? \s+ )?" if honorifics else ""
    return re.compile(
        rf"""
        \b
        {lead}                                     # Mrs. / Coach
        (?: [{_UPPER}] \. \s* )*                  # J.
        {_WORD}
        (?: \s+ (?: (?: {_PARTICLE_ALT} ) \s+ )? {_WORD} )*
        """,
        re.VERBOSE,
    )


_CANDIDATE_RE = _compile_candidate_re(_HONORIFICS)

#: Spans that are already redacted and must be left strictly alone. Two kinds,
#: and both were live defects rather than hypotheticals:
#:
#: * ``{NAME}`` — our own placeholders. The bare word inside the braces is
#:   capitalised, so without this a second pass generates "NAME" as a candidate
#:   and masking stops being idempotent. Both directions run this classifier and
#:   the outbound pass sees text the inbound pass already masked.
#: * ``@PERSON1`` — an upstream anonymization marker. The ``@`` is not part of a
#:   capitalised-word match, so ``PERSON`` matched on its own and every ASAP
#:   marker's kind-word became a candidate: 23.24 spans/essay of "over-firing"
#:   that was really this. Anything still carrying an ``@`` at this point is
#:   either a marker or a handle the USERNAME pattern already had its chance at,
#:   and leaving both alone is correct.
_PROTECTED = re.compile(r"\{[A-Za-z_0-9]*\}|@[A-Za-z]+\d*")


def _without_clitic(word: str) -> str:
    """``word`` with one trailing contraction or possessive tail removed.

    Returns ``word`` unchanged when there is nothing to remove, so a caller can
    compare the two and tell whether the fold did anything. Only one tail comes
    off — "Terrence's" is a name plus a possessive, not a name plus two.
    """
    if "'" not in word and "’" not in word:  # every clitic carries an apostrophe
        return word
    for clitic in _CLITICS:
        if word.endswith(clitic) and len(word) > len(clitic):
            return word[: -len(clitic)]
    return word


def _is_stop(token: str) -> bool:
    """Whether ``token`` is an ordinary word that must never become a candidate.

    The one place inflection is folded at runtime, and it folds exactly one
    thing: a trailing clitic, so ``Nazi's`` is looked up as ``nazi``. Plurals are
    NOT folded here — they are written into the asset by
    ``python -m vicary_build lexicon``, which drops any form an American bears as
    a surname before emitting it. That split is deliberate. A runtime fold would
    have to be implemented three times and would need the census table on the
    request path to be safe; a build-time expansion is a pure set lookup that all
    three front doors inherit from the same bytes.
    """
    return _fold(token) in _stop_words()


def _stop_words() -> frozenset[str]:
    """The stoplist in force: the bundled one, or this Redactor's swapped copy."""
    swapped = _lists.active()
    return _STOP_WORDS if swapped is None else swapped.stop_words


def _fold(token: str) -> str:
    """``token`` as the stoplists are keyed: lower-cased, clitic and edge
    punctuation off. Extracted so the two lookups cannot fold differently."""
    return _without_clitic(token.lower().strip(".,")).strip("'’")


def _is_never_capitalised(token: str) -> bool:
    """Whether a capital on ``token`` mid-sentence is a mistake rather than a
    construction.

    The narrow half of the stoplist — see :data:`_NEVER_CAPITALISED`. This is
    the question :func:`capitalises_ordinary_words` needs and :func:`_is_stop`
    does not answer: every word here is a stop word, but a stop word may be a
    month, a nationality or the noun in "Lincoln School", and English
    capitalises all three correctly.
    """
    swapped = _lists.active()
    return _fold(token) in (_NEVER_CAPITALISED if swapped is None else swapped.never_capitalised)


#: What a span can be. A span carries *every* tag its evidence supports, because
#: the world does not hand out one nature per name: "Allen Park" is a real town of
#: 28,000 people AND ends in a landmark suffix; "Falls Church" is a real town AND
#: ends in an organisation suffix. Choosing between them is a decision, and the
#: decision belongs in :data:`_PRECEDENCE` where it can be read, not in the order
#: of two ``if`` statements in two different functions — which is where it lived
#: until 2026-08-11, and which is how 383 real settlements came to be kept.
ORGANIZATION: str = "ORGANIZATION"
LOCATION: str = "LOCATION"
LANDMARK: str = "LANDMARK"
#: Carried by every candidate, unconditionally. A span reached the table at all
#: because it is name-shaped, so this tag is not evidence of a person — it records
#: that there is no evidence *beyond* the shape. Making it unconditional is what
#: makes the table total: some row always matches, so there is no unresolved span.
PERSON: str = "PERSON"


@dataclass(frozen=True)
class _Row:
    """One row of the precedence table: a tag, and what it decides."""

    tag: str
    #: Mask or keep. This is the safety half of the verdict.
    mask: bool
    #: The placeholder kind, when masking. ``None`` on a keeping row, because a
    #: span that is never masked has no placeholder to type.
    kind: str | None


#: The precedence table. The first row whose tag the span carries decides both the
#: mask/keep verdict and the placeholder, and that is the whole classification
#: policy — there is no second place where a span's nature is decided.
#:
#: **One principle orders the whole table: a lookup beats a guess, and a guess
#: that masks beats a guess that keeps.** Tier membership is a lookup — the
#: gazetteer positively asserts this exact string is a town. A suffix match is a
#: guess from a word ending. Ranking them the other way is what leaked 383
#: hometowns, and the same reasoning applies wherever the two meet.
#:
#: The order, and why each position is where it is:
#:
#: 1. ``LOCATION`` first, because it is the only row backed by a lookup.
#:    :func:`vicary.gazetteer.is_settlement` is an **exact** match on a normalised
#:    key, not a prefix reading, so a span reaches this row only where the tier
#:    vouches for the whole string. Measured on the real tier, of the 16 entries
#:    that also carry an org suffix, 12 are ordinary American towns — Falls
#:    Church, Cut Bank, Union, Agency, College, Council, Mount Union, West Union,
#:    New Market, East New Market, Country Club, South Bank — and 4 are tier noise
#:    (Byumba Hospital, Omkareshwar Temple, St Michael's Church, Zeyrek Mosque).
#:    So ``LOCATION`` is the better label 12 times in 16, and it is what Blake
#:    asked for on 2026-08-11: a place is the more identifying reading, so prefer
#:    it when the evidence genuinely supports both.
#: 2. ``ORGANIZATION`` second. The suffix is still direct evidence about *this*
#:    string rather than a substring of it, and it is what types the case that
#:    actually occurs — "Progressive Insurance" is not in anybody's settlement
#:    tier, so the reorder above costs it nothing. The collision is 16 entries in
#:    23,234 (0.07%), and both rows mask, so only the word a student reads
#:    outbound turns on it.
#: 3. ``LANDMARK`` third, and it is the row that keeps. A landmark suffix is a
#:    guess like an org suffix, but it keeps rather than masks, so it ranks below
#:    both — and below ``LOCATION`` for the reason this table exists: the old
#:    order kept 391 settlements whose last token is a landmark suffix, 8
#:    independently notable, so 383 real hometowns. By suffix: park 94, lake 82,
#:    valley 60, falls 49, island 32, river 30, mountain 12, gardens 12. This
#:    costs no real landmark, because a landmark the gazetteer knows is notable
#:    and is not in the settlement tier; the row is a backstop for landmarks it
#:    does *not* know, and those are not settlements either.
#: 4. ``PERSON`` last, and always matching, so the table is total. Ranking it
#:    below ``LANDMARK`` is not a redact-wins violation, because ``PERSON`` is the
#:    absence of evidence rather than evidence — keeping "Lincoln Memorial" is the
#:    landmark row's whole purpose.
#:
#: Nothing outside this table branches on the kind. It selects the placeholder
#: string and the minter's numbering namespace; the mask/keep verdict is the
#: ``mask`` column and nothing else reads it. So rows 1 and 2 trade label accuracy
#: only, and carry no recall or privacy risk either way.
_PRECEDENCE: tuple[_Row, ...] = (
    _Row(LOCATION, mask=True, kind="LOCATION"),
    _Row(ORGANIZATION, mask=True, kind="ORGANIZATION"),
    _Row(LANDMARK, mask=False, kind=None),
    _Row(PERSON, mask=True, kind="NAME"),
)


def classify_tags(
    tokens: list[str], settlement: SettlementOracle | None = None
) -> frozenset[str]:
    """Every tag the evidence supports for this span. Decides nothing.

    Separated from the decision on purpose: this function reads evidence and
    :data:`_PRECEDENCE` applies policy, so changing what we do about a collision
    is an edit to a table rather than to a detector.

    ``settlement`` absent means the ``LOCATION`` tag is never reachable — the
    behaviour before the tier existed, and the behaviour a caller that wires no
    oracles still gets.
    """
    # No tokens is no evidence, which is exactly what a bare PERSON tag means.
    # Guarded rather than left to raise because the predicate this replaced
    # (`is_public_landmark`) short-circuited on the length test and so answered
    # False for the empty string; callers reaching it that way must keep working.
    if not tokens:
        return frozenset({PERSON})
    tail = tokens[-1].lower().strip(".,")
    tags = {PERSON}
    if tail in _ORG_SUFFIXES:
        tags.add(ORGANIZATION)
    if settlement is not None and settlement(" ".join(tokens)):
        tags.add(LOCATION)
    # Multi-token only: a bare "Park" is a surname far more often than a place,
    # and the suffix rule is about a modifier plus a category noun.
    if len(tokens) > 1 and tail in _LANDMARK_SUFFIXES:
        tags.add(LANDMARK)
    return frozenset(tags)


def _resolve(tags: frozenset[str]) -> _Row:
    """The first row of :data:`_PRECEDENCE` this span carries the tag for."""
    for row in _PRECEDENCE:
        if row.tag in tags:
            return row
    # Unreachable: PERSON is unconditional, so the last row always matches.
    raise AssertionError(f"no precedence row matched {sorted(tags)}")


def _classify(
    tokens: list[str], settlement: SettlementOracle | None = None
) -> str:
    """Which placeholder kind this span would mask as.

    The kind half of the table's verdict. A span the table *keeps* has no
    placeholder, and types ``NAME`` here as an inert default — nothing reads it,
    because :func:`mask_candidates` asks the same table for the verdict first.
    """
    return _resolve(classify_tags(tokens, settlement)).kind or "NAME"


def _is_an_everyday_surname(token: str, *, small: bool = True) -> bool:
    """Whether ``token`` is a capitalised everyday word many people bear as a surname."""
    word = _fold(token)
    return token[:1].isupper() and not token.isupper() and (
        word in _EVERYDAY_SURNAMES or word in _EVERYDAY_PLACE_SURNAMES
        or (small and word in _SMALL_WORD_SURNAMES))


#: One space and the word after it: a line break or a full stop never joins a surname,
#: and neither does a date ("Sarah March 3") or a contraction ("I asked Max He's in").
_NEXT_WORD_RE = re.compile(
    r" (?!(?:March|May|June|August)(?: [0-9]|, [0-9]{4})|He['’]s)"
    rf"([{_LETTER}]+(?:['’]s)?)(?!['’]?[{_LETTER}-])")


#: Titles that are also nouns: after a determiner, "the Dr." is not the start of a name.
_NOUN_TITLES: frozenset[str] = frozenset({"dr", "prof", "sgt", "capt"})
_DETERMINER_BEFORE = re.compile(
    rf"(?<![{_LETTER}'’-])(?:[Tt]he|[Aa]n?|[Mm]y|[Yy]our|[Hh]is|[Hh]er|[Oo]ur|[Tt]heir)"
    r"[ \t\r\n]+\Z")
#: The capitalised word before "Dr.", and a preposition before that: "on Maple Dr.".
_STREET_BEFORE = re.compile(
    rf"(?<![{_LETTER}'’-])((?:on|at|off|down|along|near)[ \t\r\n]+)?"
    rf"([{_UPPER}][{_LETTER}'’-]*)[ \t\r\n]+\Z")


def _titles_a_noun(title: str, before: str) -> bool:
    """Whether ``title`` ends a phrase instead of opening a name: "the dr. may", or the
    street in "Oak Hill Dr. Young people" and "on Maple Dr. Back then"."""
    bare = title.lower().strip(".,")
    if bare in _NOUN_TITLES and _DETERMINER_BEFORE.search(before):
        return True
    street = _STREET_BEFORE.search(before) if bare == "dr" else None
    return street is not None and bool(street.group(1) or not _is_stop(street.group(2)))


def _titles_an_everyday_surname(tokens: list[str], index: int, before: str) -> bool:
    """Whether the title at ``index`` makes the word after it a surname: "Mr. Long", but
    not across a sentence end ("my Coach. Long days", "saw the Dr. He was nice"). A full
    name always counts: "Dr. Will Smith"."""
    title, word = tokens[index], tokens[index + 1]
    bare = title.lower().strip(".,")
    if title.endswith(".") and bare not in _TITLE_ABBREVIATIONS:
        return False
    if index + 2 < len(tokens) and not _is_stop(tokens[index + 2]):
        return _is_an_everyday_surname(word)
    if index == 0 and bare in _NOUN_TITLES and _DETERMINER_BEFORE.search(before):
        return False
    return _is_an_everyday_surname(word, small=not title.endswith(".") or bare != "dr")


def _everyday_surname_after(
    text: str, end: int, run: list[str], given_name: GivenNameOracle | None,
) -> str | None:
    """The everyday-word surname right after ``run``: "Young" in "Emma Young won"."""
    found = _NEXT_WORD_RE.match(text, end)
    if found is None or run[-1].isupper() and len(run[-1]) > 2 or (
            run[-1].endswith(("'", "’", "'s", "’s"))):
        return None
    head = _fold(run[-1])
    listed = given_name is not None and given_name(head)
    if not _is_an_everyday_surname(found.group(1), small=listed):
        return None
    return found.group(1) if listed or not is_a_common_lower_case_word(head) else None


def _trim(
    tokens: list[str], phonetic: frozenset[str] = frozenset(), before: str = "",
) -> list[list[str]]:
    """Drop stoplisted tokens, splitting the span where one sits inside it.

    "MY BEST FRIEND DESHAWN PRITCHARD WOULD NEVER" is one match, because in an
    all-caps sentence every token is capitalised. Trimming the edges is not
    enough — the name is in the middle — so an interior stopword ends the run
    and starts a new one.

    The exception is an honorific introducing a name. ``Mrs`` and ``Dr`` are in
    the stoplist so that a bare "Mrs." cannot become a candidate on its own, but
    "Mrs. Okonkwo" has to stay whole: masking only the surname leaves the
    relationship and the surname's position in the text. The word it introduces may
    be an everyday one: "Mr. Long", "Coach Young".

    ``phonetic`` is :func:`phonetic_function_words` for the document: spellings
    read as stop words here. Except a particle *inside* a run — "Maria de Cruz"
    keeps its ``de`` however the rest of the document spells "the".

    ``before`` is the text right before the span, which tells "the Dr. He" from
    "Dr. He".
    """
    runs: list[list[str]] = []
    current: list[str] = []
    swapped = _lists.active()
    honorific_set = _HONORIFIC_SET if swapped is None else swapped.honorific_set
    for index, token in enumerate(tokens):
        introduces_a_name = (
            token.lower().strip(".,") in honorific_set
            and index + 1 < len(tokens)
            and (not _is_stop(tokens[index + 1])
                 or _titles_an_everyday_surname(tokens, index, before))
        )
        introduced = (
            index > 0 and tokens[index - 1].lower().strip(".,") in honorific_set
            and _titles_an_everyday_surname(tokens, index - 1, before)
        )
        spelled_stop = bool(phonetic) and _fold(token) in phonetic and not (
            0 < index < len(tokens) - 1 and token in _PARTICLES
        )
        if (_is_stop(token) or spelled_stop) and not (introduces_a_name or introduced):
            if current:
                runs.append(current)
                current = []
            continue
        current.append(token)
    if current:
        runs.append(current)
    return runs


#: Any word token, either case. Used only by the title scan, which cannot key on
#: capitalisation because a student may write a title however they like.
_ANY_TOKEN = re.compile(rf"[{_LETTER}][{_LETTER}'’-]*")

#: The one fold the title scan applies before consulting the prefix index. A word
#: processor turns every apostrophe curly, so "Charlotte’s Web" tokenises with a
#: character the gazetteer's keys never contain and the walk would stop on its
#: first token. Deliberately not the gazetteer's full ``normalize``: that does an
#: NFKD decomposition and a per-character rebuild, and this runs once per word of
#: every essay. An accented title head still fails the walk, which loses a keep
#: and never a redaction.
_CURLY_APOSTROPHE = str.maketrans({"’": "'", "‘": "'", "ʼ": "'", "′": "'"})

#: A capitalised word that is *not* sentence-initial. "I" is excluded because
#: every writer capitalises it whether or not they capitalise names, so it is the
#: one capital that says nothing about their habits.
_MID_SENTENCE_CAP = re.compile(rf"(?<=[{_LOWER},;:]\s)([{_UPPER}][{_LOWER}]{{2,}})")

#: Mid-sentence capitals above which a document is taken to mark its proper nouns
#: with capitals — at which point a *lowercase* token is evidence against a name.
#:
#: Measured on 36 un-scrubbed essay documents (~3,300 chars each, Project
#: Gutenberg) against a lower-cased copy of the same text: as written the median
#: is 10.5 and 35/36 documents are non-zero; lower-cased every document is 0.
#: Clean separation, so the threshold is not delicate — 2 rather than 1 only to
#: tolerate a single stray capital.
#:
#: **A rate was measured against this floor and rejected.** A count is
#: length-blind, so the obvious repair is marks per 1,000 characters — and on the
#: 27 un-scrubbed student documents that does not separate the deciding band, it
#: only re-orders it. Both documents sitting at exactly 2 marks with the closest
#: rates are decided *the wrong way round* by a rate: ``141-693`` marks
#: "Powerball" twice in 3,478 characters (0.58 per 1k, a genuine capitaliser) and
#: ``141-433`` marks "The" and "There" in 1,144 (1.75 per 1k, both artefacts of a
#: sentence break the detector missed). A rate threshold demotes the real one and
#: promotes the false one. What actually separates them is the *content* of the
#: mark, which is per-token evidence — so the band falls through to
#: :func:`_mid_sentence_capitals` rather than being decided at document level,
#: and that is what :data:`CapitalisationHabit.INCONSISTENT` is for.
#:
#: This could not be measured on ASAP, whose authors replaced every proper noun
#: with an ``@CAPS``-style marker before release; there the median is 2 and the
#: lowercase fixture frame is 0, so no threshold separates them. That was a
#: property of the corpus, not of the signal.
_MARKS_PROPER_NOUNS_MIN: int = 2

#: A sentence opening on a lower-case letter, which is the writer telling us
#: directly that they are not keeping standard capitalisation. Matched at the
#: start of the text as well as after a sentence break.
_LOWERCASE_SENTENCE_START = re.compile(
    rf"(?:\A|(?<=[.!?]\s))\s*[{_LOWER}]", re.MULTILINE
)

#: A bare lower-case first-person "i" — the other unambiguous tell, and the one
#: that survives a writer who does capitalise sentence openings.
_BARE_LOWERCASE_I = re.compile(r"\bi\b")

#: One terminal-punctuation unit. The denominator for the drop rate, and it has
#: to be this rather than :func:`_sentence_starts`: that counts ``\n`` as a break
#: too, and these documents are hard-wrapped, so it would report a wrapped line as
#: a sentence and halve the rate. This is the population
#: :data:`_LOWERCASE_SENTENCE_START` actually draws from.
_SENTENCE_UNIT = re.compile(r"[^.!?]+[.!?]*")

#: Fraction of sentence openings that must be lower-case before a writer who
#: *does* mark proper nouns is read as also dropping capitals, rather than as
#: having made a typo. Read :func:`capitalisation_habit` for the reason this is
#: consulted on only one side of the floor — it is the load-bearing half.
#:
#: On the 27 un-scrubbed student documents the boolean "any lower-case opening"
#: fires on 8, and the openings split in two with a gap between 12.5% and 7%:
#:
#: * habit — ``my-fabit-book`` 2 of 3 openings (67%), ``141-433`` 6 of 35 (17%),
#:   ``121-816`` 1 of 8 (12.5%);
#: * not — ``my-first-tooth-gone`` 1 of 14 (7%), ``marching-to-his-own-beat``
#:   3 of 60 (5%), ``141-140`` 2 of 41 (5%), ``121-502`` 1 of 25 (4%).
#:
#: Every opening in the second group was read, and they are line wraps, citations
#: and one stylistic ``Boy! did we cry``. ``marching-to-his-own-beat`` is an NWP
#: anchor paper that marks 26 proper nouns correctly; the boolean called it a
#: writer who does not keep standard capitalisation, on three artefacts.
_DROPS_CAPITALS_MIN_RATE: float = 0.10


class CapitalisationHabit(enum.Enum):
    """What a document has told us about how its writer uses capital letters.

    This replaces two booleans — "does it capitalise its proper nouns" and "does
    it drop standard capitals" — which were consulted separately and *contradict
    each other on 7 of 27 un-scrubbed student documents*. ``141-433`` has two
    mid-sentence capitals and six lower-case sentence openings, so it was
    simultaneously a writer who capitalises and a writer who does not, and
    whichever predicate a call site happened to read decided the treatment.

    Four states, because the two signals are independent and all four cells occur:

    ``CONSISTENT``
        Marks its proper nouns, and does not drop sentence capitals. A lower-case
        token here is evidence *against* a name. 15 of the 27.
    ``INCONSISTENT``
        Does both. This is the writer the booleans had no cell for, and **both
        document-level treatments are wrong for them** — suppressing the lowercase
        route loses the names they wrote lower-case, and opening it wide fires on
        ordinary words. So there is no document-level answer here on purpose: the
        band falls through to per-token evidence (:func:`_mid_sentence_capitals`),
        which is the right granularity and already existed. 4 of the 27.
    ``LOWERCASE``
        Drops capitals and marks nothing. The given-name tier is the only handle
        left, and the lowercase route runs without corroboration. 1 of the 27.
    ``SILENT``
        Says nothing either way: no proper nouns to capitalise, and no dropped
        openings. **Silence is not consent.** Reading it as consent is what put
        "line circles" and "tone toward" in front of a student, because a 108-290
        character feedback field is ordinary prose with nothing in it to
        capitalise. Treated like ``INCONSISTENT``: per-token evidence, never the
        permissive path. 7 of the 27.

    **No metric moves.** Held-out recall, KEEP precision, round-trip, over-firing
    and Census exposure are identical to the two booleans on every arm, and that is
    the intended result rather than a disappointment: this replaces two predicates
    that disagreed with one that cannot, and the states they *both* got right are
    most of them. What changes is that ``INCONSISTENT`` now has a name and a
    defined treatment, so the next rule to weigh case has somewhere to attach.
    The instrument is not blind to this path — see :func:`capitalisation_habit` for
    a variant of it that moved held-out recall in the same harness.
    """

    CONSISTENT = "consistent"
    INCONSISTENT = "inconsistent"
    LOWERCASE = "lowercase"
    SILENT = "silent"

    @property
    def marks_proper_nouns(self) -> bool:
        """Whether the writer puts capitals on proper nouns at all.

        True for both ``CONSISTENT`` and ``INCONSISTENT``: an inconsistent writer
        who capitalised "Vinny" and left "cousin" lower-case made a choice, and
        that choice is testimony. It is the *absence* of a capital that means
        nothing in a ``LOWERCASE`` or ``SILENT`` document.
        """
        return self in (CapitalisationHabit.CONSISTENT,
                        CapitalisationHabit.INCONSISTENT)

    @property
    def drops_capitals(self) -> bool:
        """Whether the writer drops standard capitals as a habit."""
        return self in (CapitalisationHabit.INCONSISTENT,
                        CapitalisationHabit.LOWERCASE)


def capitalisation_habit(
    text: str,
    headings: tuple[tuple[int, int], ...] = (),
) -> CapitalisationHabit:
    """Classify how this document's writer uses capitals. See the enum.

    Two independent readings, each taken from evidence the writer supplied rather
    than inferred from what is missing.

    **Does it mark proper nouns?** Count mid-sentence capitals, excluding any that
    fall inside a heading. Sentence-initial capitals are not counted at all: a
    student who capitalises the start of each sentence but not the names inside
    them is exactly the case the lowercase route exists for, and counting those
    would suppress the route on them. The heading exclusion is new here and brings
    this counter into line with :func:`_mid_sentence_capitals`, which the
    inconsistent band falls through to — the two channels were reading the same
    evidence through different rules, which is a defect whatever the threshold is.
    Its measured effect on the 27 documents is **none**: it lowers five counts
    (``horses`` 52 to 27 is the largest) and none of them crosses the floor. It is
    a precision repair, not a fix, and is recorded as one.

    **Does it drop standard capitals?** A bare lower-case "i" anywhere, or a
    lower-case sentence opening. Both are the writer's own doing rather than an
    inference from what is missing.

    **The rate is consulted on only one side of the floor, and that asymmetry is
    the measurement, not an oversight.** Above the floor there is a presence signal
    to weigh the drop side against, so the rate can say "26 marks and 3 dropped
    openings is a writer who typed three typos" — which is
    ``marching-to-his-own-beat``, an NWP anchor paper the boolean libelled. Below
    the floor there is nothing to weigh it against, and applying it there **costs a
    held-out name**: the ``lowercase-writing`` fixture frame rides in two carrier
    essays, and in 20739 (one mid-sentence capital, one lower-case opening in 59
    sentences, no bare "i") a 1.7% drop rate demoted a genuine lower-case-writing
    document to ``SILENT``, withdrew the permissive path, and leaked "terrence
    okonkwo". Held-out recall 28/28 to 27/28 for one span of over-firing — the
    wrong direction for a tool whose whole bias is over-redact rather than leak.

    So below the floor the document has given us one bit and it is taken
    conservatively: any tell at all means ``LOWERCASE``. The cost of that is
    ``my-first-tooth-gone`` staying on the permissive path when it is really a
    capitaliser with nothing to capitalise — and that cost was measured at **zero**
    spans, because its only candidate is "Boy" from the capitalised route under
    either reading. A guard whose failing case costs nothing, against a rate whose
    correction costs a name, is not a guard worth having.

    Args:
        headings: Spans whose capitals are orthographic because title case put
            them there. Passed in rather than computed so the arm that turns the
            heading rule off stays coherent — with it off, this reads headings as
            prose, exactly like every other consumer of that flag.
    """
    marks = sum(
        1
        for m in _MID_SENTENCE_CAP.finditer(text)
        if not any(m.start(1) < h_end and m.end(1) > h_start
                   for h_start, h_end in headings)
    )
    openings = sum(1 for _ in _LOWERCASE_SENTENCE_START.finditer(text))
    # The bare "i" stays a boolean on both sides. It is the higher-precision tell —
    # 26 of the 27 un-scrubbed documents have none at all, and the one that does has
    # nine — so there is no noise for a rate to remove.
    bare_i = bool(_BARE_LOWERCASE_I.search(text))
    if marks >= _MARKS_PROPER_NOUNS_MIN:
        sentences = sum(
            1 for m in _SENTENCE_UNIT.finditer(text) if not _ws.blank(m.group(0))
        )
        habitual = openings / max(1, sentences) >= _DROPS_CAPITALS_MIN_RATE
        return (CapitalisationHabit.INCONSISTENT if bare_i or habitual
                else CapitalisationHabit.CONSISTENT)
    return (CapitalisationHabit.LOWERCASE if bare_i or openings
            else CapitalisationHabit.SILENT)


#: Words whose trailing period abbreviates rather than ends a sentence, and which
#: are followed by a name more often than not.
#:
#: Load-bearing for :func:`_sentence_starts`, and the reason is a leak. The break
#: pattern reads `[.!?]\s+` as a sentence boundary, so "Mrs. Okonkwo" put
#: "Okonkwo" in sentence-initial position — where a capital is orthographically
#: required and therefore proves nothing — and the document's one piece of
#: testimony about that surname was discarded. In a persuade-20 carrier essay that
#: withdrew the corroboration the lowercase route needed and leaked
#: "terrence okonkwo". An honorific is the exact case where the capital that
#: follows is *most* likely to be a name, so reading it as a sentence start
#: inverts the signal.
#:
#: Deliberately only titles, not every abbreviation. "etc." or "vs." are also not
#: sentence ends, but nothing follows them that this set exists to protect, and a
#: wider list costs precision everywhere for no recall.
_TITLE_ABBREVIATIONS: frozenset[str] = frozenset({
    "mr", "mrs", "ms", "mx", "dr", "prof", "rev", "fr", "sr", "jr", "st",
    "sgt", "capt", "lt", "col", "gen", "gov", "sen", "rep", "hon",
})

_WHITESPACE_CHAR = re.compile(r"\s")
_LETTER_CHAR = re.compile(rf"[{_LETTER}]")


def _trailing_word(text: str, end: int) -> str | None:
    """The abbreviation a break candidate sits directly behind.

    The letters before a final "." that only whitespace follows, as
    ``([LETTER]+)\\.\\s*\\Z`` would match on ``text[:end]``. Scanned backward
    from ``end`` so each break costs the length of that word, not of the prefix.
    """
    dot = end
    while dot > 0 and _WHITESPACE_CHAR.match(text, dot - 1):
        dot -= 1
    if dot == 0 or text[dot - 1] != ".":
        return None
    start = dot - 1
    while start > 0 and _LETTER_CHAR.match(text, start - 1):
        start -= 1
    return None if start == dot - 1 else text[start:dot - 1]

#: Words that name the letter after them as a letter: "a capital C", "a big M".
#: Feedback on spelling and capitals says this all the time, and the letter then
#: stood alone mid-sentence with nothing to tell it from an initial. Measured on
#: 696 generated replies: 4 of the 39 placeholders a host's guard had to remove.
LETTER_NAMING_WORDS: frozenset[str] = frozenset({
    "capital", "big", "small", "lowercase", "uppercase", "letter",
})

#: The word directly before a span, read back over whitespace and an opening quote.
_PRECEDING_WORD = re.compile(rf"([{_LETTER}]+)[\s'\"‘“]*\Z")
_LETTER_SET = frozenset(c for c in map(chr, range(0x100)) if _LETTER_CHAR.match(c))
_QUOTES_BEFORE = frozenset("'\"‘“")


def _preceding_word(text: str, start: int, floor: int = 0) -> str | None:
    """The letters :data:`_PRECEDING_WORD` finds in ``text[floor:start]``, read backwards.

    A search for that pattern tries every letter in the slice; this walks back over the
    spaces and quotes, then the word, so it costs the word's length.
    """
    end = start
    while end > floor and (text[end - 1].isspace() or text[end - 1] in _QUOTES_BEFORE):
        end -= 1
    begin = end
    while begin > floor and text[begin - 1] in _LETTER_SET:
        begin -= 1
    return text[begin:end] if begin < end else None


def is_a_letter_not_a_name(text: str, start: int, end: int) -> bool:
    """A lone capital that is a label or a letter, never an initial.

    Two shapes, both read off the characters around the span:

    * **Glued to a digit** — ``E9``, ``B12``: a quote or paragraph label. The
      word pattern stops at the digit, so the letter used to stand alone as a
      candidate and was masked as ``{NAME_1}9``.
    * **Named as a letter** — the word before it is one of
      :data:`LETTER_NAMING_WORDS`.

    Only a single character is ever released. A longer word glued to digits
    (``Jake2009``) is a handle and stays a candidate, and an initial with a
    period (``J. R. Tolkien``) never reaches here as a lone letter.
    """
    if end - start != 1:
        return False
    if end < len(text) and text[end].isdigit():
        return True
    preceding = _PRECEDING_WORD.search(text[:start])
    return preceding is not None and preceding.group(1).lower() in LETTER_NAMING_WORDS


def _sentence_starts(text: str) -> frozenset[int]:
    """Offsets at which a sentence begins.

    A break directly behind a title abbreviation is not one — see
    :data:`_TITLE_ABBREVIATIONS` for the leak that rule exists to close.
    """
    out: set[int] = set()
    for match in _SENTENCE_BREAK.finditer(text):
        preceding = _trailing_word(text, match.end())
        if preceding is not None and preceding.lower() in _TITLE_ABBREVIATIONS:
            continue
        out.add(match.end())
    return frozenset(out)


def _emphasis_spans(text: str) -> tuple[tuple[int, int], ...]:
    """Character ranges of all-caps runs SHORTER than :data:`_ALLCAPS_RUN`.

    A long all-caps run is a writer who has stopped using case at all, and the
    stoplist handles it. A one- or two-word run inside mixed-case prose is
    emphasis — the informal register's italics — and it is where "SLAM",
    "WHACK", "LAUGHTER" and "REDACT" came from on real student writing.

    Single-character tokens are excluded: "I" is upper-case for every writer, and
    the initials in "J. R. Tolkien" are part of a name rather than a shout.
    """
    runs: list[list[tuple[int, int]]] = []
    current: list[tuple[int, int]] = []
    for match in _WORD_TOKEN.finditer(text):
        token = match.group(0)
        if len(token) > 1 and token.isupper():
            current.append(match.span())
            continue
        if current:
            runs.append(current)
            current = []
    if current:
        runs.append(current)
    return tuple(
        (run[0][0], run[-1][1]) for run in runs if len(run) < _ALLCAPS_RUN
    )


def _mid_sentence_capitals(
    text: str,
    starts: frozenset[int],
    headings: tuple[tuple[int, int], ...] = (),
) -> frozenset[str]:
    """Lower-cased forms of every word this document capitalises mid-sentence.

    The document's own testimony about a particular word, which is the graded
    version of :func:`capitalisation_habit`, and what its ``INCONSISTENT`` state
    falls through to. A writer who put a capital on
    "Cade" somewhere other than a sentence start has told us "Cade" is a name in
    this document; one who only ever writes "Eventually" after a full stop has
    told us nothing, because orthography would have put that capital there
    anyway.

    An entirely upper-case token is excluded, and that exclusion is load-bearing
    rather than tidy. Without it "SLAM" corroborates itself — the token is its own
    mid-sentence capital — so every emphasis shout would clear the bar the
    emphasis rule had just raised. A capital is testimony only where the writer
    had a lower-case alternative and declined it.
    """
    return _document_casing(text, starts, headings,
                            lower_case=False).written_as_a_capital


class _DocumentCasing(NamedTuple):
    """What one pass over a document's words says about how it cases them."""

    #: See :func:`_mid_sentence_capitals`. Empty when the caller did not ask.
    written_as_a_capital: frozenset[str]
    #: See :func:`written_in_lower_case`. Empty when the caller did not ask.
    written_in_lower_case: frozenset[str]


def _document_casing(
    text: str,
    starts: frozenset[int] = frozenset(),
    headings: tuple[tuple[int, int], ...] = (),
    *,
    capitals: bool = True,
    lower_case: bool = True,
) -> _DocumentCasing:
    """Both halves of the document's casing testimony, from ONE pass over its
    words.

    :func:`_mid_sentence_capitals` and :func:`written_in_lower_case` ask
    opposite questions of the same tokens — one reads the words a writer
    capitalised where orthography would not have, the other the words they left
    lower-case — and a token answers exactly one of them, because a word's first
    character is either a capital or it is not. Run separately they tokenised
    every document twice.

    That second tokenisation is what this exists to remove, and it is worth a
    function rather than a comment: the pair was most of what the two
    orthography channels added to the release latency gate.

    Each half is opt-in because each has a caller that does not want it. The
    lower-case set is evidence only where the writer marks proper nouns at all
    (see ``lower_cased`` in :func:`find_candidates`), and asking for a set that
    will be discarded is the cost this function was written to avoid.
    """
    capitalised: set[str] = set()
    lowered: set[str] = set()
    for match in _WORD_TOKEN.finditer(text):
        token = match.group(0)
        # :data:`_WORD_TOKEN`'s first character is ``[A-Za-z]``, so it is
        # lower-case exactly when it is not upper-case — which is what splits
        # the two halves, at one test rather than two.
        if not token[0].isupper():
            if lower_case:
                lowered.add(token.lower().strip("'’"))
            continue
        if not capitals:
            continue
        if match.start() in starts:
            continue
        if len(token) > 1 and token.isupper():
            continue
        # A heading is title-cased, so its non-initial capitals are orthographic
        # too. Counting them let "The First Horses" vouch for "Horses" as a name
        # -- the heading corroborating itself, one line removed.
        if any(match.start() < h_end and match.end() > h_start
               for h_start, h_end in headings):
            continue
        capitalised.add(token.lower().strip("'’"))
    return _DocumentCasing(frozenset(capitalised), frozenset(lowered))


#: Longest line still readable as a heading. Body prose in these documents is
#: hard-wrapped at ~60–590 chars per line, so length alone does not separate a
#: heading from a wrapped line — the blank line above it is what does.
_HEADING_MAX_CHARS: int = 60


def _heading_spans(text: str) -> tuple[tuple[int, int], ...]:
    """Character ranges of lines that are section headings, not prose.

    A heading is title-cased by convention, so **every capital in it is
    orthographic** and none of it is testimony about any word. This replaces a
    rule that read the same spans as emphasis, which the data does not support:
    across the 27 un-scrubbed documents there was not one instance of a writer
    capitalising an initial letter for emphasis. Emphasis in student prose is
    ALL CAPS ("this is BULLSHIT") or mixed caps, and :func:`_emphasis_spans`
    already has it. What actually generates these spans is layout — "Horses" on
    its own line, "Horse Families", "Breeds I Like", "My Description of a Horse".

    Three conditions, all structural and none of them a word list:

    * short — under :data:`_HEADING_MAX_CHARS`;
    * no terminal punctuation — a heading is not a sentence;
    * preceded by a blank line, or first in the document.

    The blank line is load-bearing rather than belt-and-braces. Body prose here
    is hard-wrapped, so "The INternet as we know it today first" is a short
    unpunctuated line too, and without the blank-line test it would read as a
    heading and take a real name's evidence with it.
    """
    out: list[tuple[int, int]] = []
    offset = 0
    previous_blank = True  # start of document counts
    for line in text.split("\n"):
        stripped = _ws.strip(line)
        if stripped and (
            len(stripped) < _HEADING_MAX_CHARS
            and stripped[-1] not in ".!?"
            and previous_blank
        ):
            out.append((offset, offset + len(line)))
        previous_blank = not stripped
        offset += len(line) + 1
    return tuple(out)


def _capital_is_the_only_evidence(
    tokens: list[str],
    start: int,
    starts: frozenset[int],
    emphasis: tuple[tuple[int, int], ...],
    headings: tuple[tuple[int, int], ...] = (),
) -> bool:
    """Whether this span rests on a capital that had to be there anyway.

    Three shapes are excluded, because each carries evidence beyond the capital:
    a multi-token span ("Sadie Johnson") is a *shape*; an honorific in front of
    the name is a relationship; and a capital in the middle of a sentence is a
    choice the writer made rather than one orthography made for them.

    A heading is the exception to the first of those. Title case capitalises every
    word, so "Horse Families" is not a shape there — the second capital is as
    orthographic as the first, and a multi-token span inside a heading has no more
    evidence than a single-token one. So the multi-token exemption does not apply
    inside a heading, and "My Brother Terrence Okonkwo" as a heading is still
    caught: it needs the given-name tier rather than its own capitals, which is
    exactly the bar every other unevidenced capital has to clear.
    """
    end = start + len(" ".join(tokens))
    in_heading = any(start < h_end and end > h_start for h_start, h_end in headings)
    if len(tokens) > 1 and not in_heading:
        return False
    if in_heading:
        return True
    if any(start < e and end > s for s, e in emphasis):
        return True
    return start in starts


def corroborated(
    tokens: list[str],
    written_as_a_capital: frozenset[str] | set[str],
    is_given: GivenNameOracle,
    is_given_for_corroboration: GivenNameOracle | None = None,
) -> bool:
    """A second signal, for a span whose capital proves nothing on its own.

    Two channels: the document's own mid-sentence capitalisation of the word
    (``written_as_a_capital``, from :func:`_mid_sentence_capitals`), and the
    given-name tier. ``is_given`` is passed in rather than read from a default so
    this is only reachable on the path where an oracle exists.

    **The tier is read at a lower floor here than it is for generation**, when
    the caller supplies ``is_given_for_corroboration``. Absent, it defaults to
    ``is_given`` and this function behaves exactly as it did before the dial
    existed — a host passing a plain set-membership function is unaffected. The
    argument for two floors is that the two roles cost differently: a generation
    hit invents a span out of lower-case prose, a corroboration hit can only
    restore one the writer's own capital already proposed, and the shipped
    1,800-birth knee was measured against the first. See
    :meth:`vicary.gazetteer.Gazetteer.vouches_for_a_given_name_in_corroboration`
    for the floor and the two names that bound the window it sits in.

    **This is the only rule that reads the lower floor.** The mid-sentence stray
    rule and the case-variance rule both consult the same tier and both keep the
    generation floor, because the measurement that priced this channel priced it
    here: on the 56-paper NWP corpus the mid-sentence rule's suppressed set
    contains **zero** true catches, so a wider tier there buys nothing and can
    only restore ordinary words.

    ANY token counts, not just the first, and the heading rule is what made that
    distinction load-bearing. Before it, this was only ever reached for
    single-token spans, so "first token" and "any token" were the same thing. A
    heading is title-cased, so a multi-token span inside one also arrives here —
    and "My Brother Terrence Okonkwo" leads with an honorific, so checking only
    the first token consulted "Brother" and leaked the name.
    """
    # Both channels see the same stripped token. They did not: the capital
    # channel stripped `.,'’` and the given-name channel got the raw token, so a
    # name against a closing quote — "words like 'Terrence'", which the candidate
    # regex hands over as `Terrence'` because an apostrophe is a name character —
    # asked the tier about `Terrence'` and was told no. Only reachable once the
    # capital is the sole evidence, which is why an opening quote counting as a
    # sentence start is what surfaced it.
    vouches = is_given if is_given_for_corroboration is None else (
        is_given_for_corroboration
    )
    for token in tokens:
        stripped = token.lower().strip(".,'’")
        if stripped in written_as_a_capital or vouches(stripped):
            return True
        # ...and again with the possessive off. "Terrence's" at a sentence start
        # is the shape this is for: the writer capitalised "Terrence" elsewhere in
        # the document, which is testimony about the name, and the `'s` is not
        # part of it. Without this the document's own capital cannot vouch for its
        # own possessive, so the span is suppressed and the name ships.
        #
        # The gazetteer's `is_common_given_name` folds possessives itself, so the
        # shipped arm already behaved this way through channel two and nothing
        # here changes for it. What the fold buys is the *first* channel, which
        # had no such normalisation, and independence from an oracle contract that
        # was never written down — a host passing a plain set membership function
        # got the suppression.
        #
        # Strictly additive: it can turn a False into a True and never the
        # reverse, so it can only reduce suppression, never increase it.
        folded = _without_clitic(stripped)
        if folded != stripped and (
            folded in written_as_a_capital or vouches(folded)
        ):
            return True
    return False


#: How many ordinary words a document must capitalise mid-sentence before its
#: capitals stop counting as testimony. One is enough, and the reason it is not
#: a rate: a word on :data:`_NEVER_CAPITALISED` is not a name AND is not a word
#: English capitalises, so a capital on one is neither orthographic nor
#: ambiguous. It is the least deniable evidence a document can give that its
#: writer capitalises for reasons other than naming, and a writer who does it
#: once has shown the habit exists. A floor of one is only defensible while the
#: list stays that clean, which is what the sibling file is for.
_STRAY_CAPITALS_MIN: int = 1


def has_interior_capital(word: str) -> bool:
    """A capital in a non-initial position that no name form explains.

    Four exemptions, and each one is a real name shape rather than a hedge:

    * **All-caps pieces.** `BILL` and `PRINCIPLES` are a writer who stopped
      using case, which is a different defect with a different rule — and one
      :func:`_mid_sentence_capitals` already excludes for the same reason.
    * **Apostrophes and hyphens split.** `O'Brien` and `Jean-Luc` are two
      initial capitals; see :data:`_PIECE`.
    * **Particles.** See :data:`_INTERIOR_CAPITAL_PREFIXES`.
    * **Single characters.** `T.V` splits to `T` and `V`; an initial has no
      interior.

    What survives is `ChoaCh`, `PoSitive`, `grandParints`, `surPise` —
    orthographic noise, and unlike a mid-sentence capital it cannot be confused
    with correct English, because correct English has no such form.
    """
    for piece in _PIECE.findall(word):
        if len(piece) < 2 or not piece.isalpha() or piece.isupper():
            continue
        lowered = piece.lower()
        start = 1
        for prefix in _INTERIOR_CAPITAL_PREFIXES:
            if (lowered.startswith(prefix) and len(piece) > len(prefix)
                    and piece[len(prefix)].isupper()):
                start = max(start, len(prefix) + 1)
        if any(c.isupper() for c in piece[start:]):
            return True
    return False


def _capitalises_inside_a_word(text: str) -> bool:
    """Whether this document puts a capital in the middle of a word.

    The second channel of :func:`capitalises_ordinary_words`, and the one that
    needs no list at all.

    **Headings are NOT excluded here, and that is a departure with a reason.**
    Everywhere else a heading's capitals are discounted because title case put
    them there, so they are orthographic and say nothing about the writer. Title
    case does not put a capital in the *middle* of a word, so the argument does
    not transfer — and excluding headings anyway costs signal that is measured
    rather than hypothetical: on the 56-paper NWP corpus 14 papers carry an
    interior capital and 2 of them (`SPecial`, `AFter`) carry it only inside a
    heading.

    The scan is driven off :data:`_INTERIOR_CAP_HINT` rather than run over every
    word token, which is a filter and not a change of answer — see that pattern.
    Each hit names a capital and the walk reaches the word carrying it; the hit
    need not be interior itself (``'ChoaCh'`` hints at its own first letter), so
    the WHOLE token is handed over rather than the position being judged here.
    """
    length = len(text)
    hint = _INTERIOR_CAP_HINT.search(text)
    while hint is not None:
        capital = hint.start() + 1
        start = capital
        while start > 0 and text[start - 1] in _WORD_CONTINUES:
            start -= 1
        # A word begins on a letter, so a run of leading apostrophes or hyphens
        # the walk crossed belongs to no word — `'Abc` tokenises to `Abc`.
        while start < capital and text[start] not in _WORD_BEGINS:
            start += 1
        end = capital + 1
        while end < length and text[end] in _WORD_CONTINUES:
            end += 1
        if has_interior_capital(text[start:end]):
            return True
        # Past the whole word: it has just been read in full, so a second
        # capital inside it would ask the same question again.
        hint = _INTERIOR_CAP_HINT.search(text, end)
    return False


def written_in_lower_case(text: str) -> frozenset[str]:
    """Lower-cased forms of every word this document writes with a lower-case
    initial.

    The mirror of :func:`_mid_sentence_capitals`: the same scan read for the
    opposite testimony. That function records the words a document capitalises
    where orthography would not have, and reads them as evidence those words are
    names; this records the words the writer themself also wrote as words.

    Case-insensitively **equal**, not merely similar — no plural fold, no edit
    distance, no stem. The evidence is the writer's own hand on the same
    letters, which is what keeps the rule free of any imported collision: it
    consults no list, so it cannot inherit one's mistakes.
    """
    return _document_casing(text, capitals=False).written_in_lower_case


def capitalises_ordinary_words(
    text: str, headings: tuple[tuple[int, int], ...] = ()
) -> bool:
    """Whether this document capitalises words that cannot be names.

    Counts mid-sentence capitals landing on the **never-capitalised** half of
    the stoplist (:data:`_NEVER_CAPITALISED`), which is a narrower question than
    :func:`_is_stop` answers and the reason that list is a file of its own.

    It used to read the whole stoplist, and that was wrong in a way no threshold
    fixes. The stoplist carries months, weekdays, honorifics, nationalities,
    religions and ordinary nouns — `English` is on it because a 34-word paper by
    an English-language learner had the word masked — and **every one of those is
    correctly capitalised**. A document writing "in July" tripped this having
    told us nothing, which suppressed `Alvarez` in *"We stayed with the Alvarez
    family in July."* On the 56-paper NWP corpus the whole-stoplist reading fired
    on 23 of 56 papers and the evidence included `July`, `Friday`, `Christmas`,
    `Americans`, `Dad` and `School` — the last on four papers, every one of them
    a school's name.

    Unlike :func:`capitalisation_habit`'s ``marks_proper_nouns`` — which counts
    every mid-sentence capital and therefore counts the names too — this cannot
    be satisfied by a document that simply names a lot of people.

    Headings are excluded for the same reason they are excluded everywhere else:
    title case capitalises every word in one, so a stop word inside a heading is
    orthographic and says nothing about the writer. Measured on the 56-paper NWP
    corpus, counting them recovers one more false positive and one more public
    entity — and does it by reading title case as a habit, which it is not. That
    is the same mistake as the July one, one level down.

    **Two channels.** The stray-capital channel above needs a
    mid-sentence capital to land on a hand-curated list, so it can only ever
    speak about words someone thought to curate. The second channel —
    :func:`_capitalises_inside_a_word` — needs no list, because a capital in
    the middle of a word is not a shape English produces under any rule.

    Measured on the 56-paper NWP corpus: the curated channel fires on 10
    papers, the interior channel on 12 (14 counting headings, which it does
    count — see that function), they overlap on 7, and **5 papers are reached
    by the interior channel alone.** That is a 50% increase in the population
    this gate can speak about, bought from no list.
    """
    if sum(
        1
        for m in _MID_SENTENCE_CAP.finditer(text)
        if _is_never_capitalised(m.group(1))
        and not any(m.start(1) < h_end and m.end(1) > h_start
                    for h_start, h_end in headings)
    ) >= _STRAY_CAPITALS_MIN:
        return True
    return _capitalises_inside_a_word(text)


def suppressed_as_a_stray_mid_sentence_capital(
    tokens: list[str],
    start: int,
    end: int,
    text: str,
    starts: frozenset[int],
    is_given: GivenNameOracle,
) -> bool:
    """The mid-sentence guard: drop a lone capital a sloppy capitaliser chose.

    The mirror of :func:`suppressed_as_an_unevidenced_capital`, and it exists
    because that rule guards the smaller hole. A sentence-initial capital is
    orthographically required, so it proves nothing — that is the rule already
    here, and on the NWP corpus it is **4 of 66** false-positive spans. A
    *mid-sentence* capital is currently taken as sufficient evidence on its own
    (:func:`_capital_is_the_only_evidence` returns False for one), and that is
    **41 of 66**. The existing rule guards the smallest bucket and trusts the
    largest, which is sound for competent prose and backwards for the writing
    this library is pointed at.

    So a mid-sentence capital stops being self-sufficient, but **only in a
    document that has shown its capitals are unreliable** — see
    :func:`capitalises_ordinary_words`, whose evidence is a capital on a word
    that cannot be a name. In every other document nothing changes.

    Two channels can still keep the span, and the document's own capitalisation
    is deliberately not one of them: ``written_as_a_capital`` *is* the
    mid-sentence capital, so consulting it here would be the span vouching for
    itself. What is left is evidence from outside the document —

    * the given-name tier, and
    * a first-person relation in the local context ("my friend Cade"), which is
      testimony that the token names a person whatever its case.

    ...and notability is deliberately absent, which is a choice rather than an
    omission. This function runs during candidate *generation*, before any
    notability oracle exists, and it only ever fires on a single-token span — so
    a public figure it drops is one the notability gate would have KEPT anyway,
    and the masked text is identical either way. Nothing that consumes a kept
    span is reachable from here: :func:`corroborated_surnames` and
    :func:`established_name_tokens` both key on multi-token full names, and both
    build their candidates without a given-name oracle, which is what
    :func:`find_candidates` gates this rule on. Measured over the NWP corpus,
    adding a notability channel changes nothing at all — the same 19 false
    positives recovered, the same one public entity, the same zero PII.

    **The measured weakness, which is an equity exposure and not just a coverage
    one.** Of the 18 true catches this leaves intact on that corpus, three —
    ``Amy``, ``Barry``, ``Whitney`` — survive on the given-name tier alone.
    Given-name coverage is systematically thinner for less common and non-Anglo
    names, so the population this rule is most likely to leak is not a random
    sample of children. ``test_a_name_no_tier_knows_is_the_failure_mode`` states
    that in a test rather than a comment.
    """
    if len(tokens) != 1:
        return False
    # A sentence-initial capital belongs to the other rule, which already
    # consults a channel this one must not.
    if any(s <= start <= s + 2 for s in starts):
        return False
    stripped = tokens[0].lower().strip(".,'’")
    if is_given(stripped):
        return False
    folded = _without_clitic(stripped)
    if folded != stripped and is_given(folded):
        return False
    return not names_someone_in_the_writers_life(text, start, end)


def _without_lower_cased_edges(
    run: list[str], lower_cased: frozenset[str] | set[str]
) -> list[str]:
    """``run`` less its leading and trailing words the document also writes lower-case."""
    def lowered(token: str) -> bool:
        return token.lower().strip(".,'’") in lower_cased
    lo, hi = 0, len(run)
    while lo < hi and lowered(run[lo]):
        lo += 1
    while hi > lo and lowered(run[hi - 1]):
        hi -= 1
    return run[lo:hi]


def _in_a_heading_unrelated(
    text: str, start: int, end: int, headings: tuple[tuple[int, int], ...]
) -> bool:
    """A span inside a heading that no relation ("my sister") ties to the writer's life.

    Title case pulls the relation into the run ("Sister Hope"), so each word's
    suffix of the span is asked, not just the span.
    """
    if not any(start < h_end and end > h_start for h_start, h_end in headings):
        return False
    word_starts = [start] + [
        start + i + 1 for i, ch in enumerate(text[start:end]) if ch == " "]
    return not any(names_someone_in_the_writers_life(text, s, end) for s in word_starts)


def suppressed_as_a_word_the_writer_also_writes_lower_case(
    tokens: list[str],
    lower_cased: frozenset[str] | set[str],
    is_given: GivenNameOracle,
    in_a_heading: bool = False,
) -> bool:
    """Drop a lone capital on a word this same document also writes lower-case.

    The third of the capital-discounting rules, and the only one that needs
    neither a position nor a list. :func:`suppressed_as_an_unevidenced_capital`
    asks whether orthography required the capital;
    :func:`suppressed_as_a_stray_mid_sentence_capital` asks whether the writer
    is a sloppy capitaliser in general. This asks the narrowest question of the
    three and the one with the best evidence behind it: *did the writer, in this
    document, write this exact word as a word?* If they did, a capital
    elsewhere on the same letters is not testimony about a name — whatever
    :func:`_mid_sentence_capitals` would otherwise have read into it.

    **The given-name tier still rescues**, exactly as it does in
    :func:`corroborated`, and it is the reason this is safe to run outside the
    stray-capital gate. `Bill` in a document that also writes "bill" survives on
    the tier; `Summer`, `Space`, `Love` and `Fight` do not, because no tier
    knows them and the writer already told us they are words.

    **Except in a heading** (``in_a_heading``, which the caller sets only when no
    relation names the span): title case put the capital there, so the tier is
    the only evidence left, and the writer's own lower-case use of the word
    outweighs it. "Hope And Despair" over an essay that writes "hope" is a theme,
    not a person; "My Sister Hope" keeps the tier's rescue through the relation.

    Measured on the 56-paper NWP corpus as a post-hoc arm over the recorded
    spans: **+7 false positives recovered, 0 public entities, 0 PII lost**, and
    it is the only free arm that moves papers-damaged-for-nothing on its own
    (23 → 20). It consults no table, so it cannot import a collision from one.

    Its failure mode is named rather than discovered: a writer who also writes
    their friend's name in lower case, where that name is on no tier. Zero
    instances in 56 papers bounds that at a few percent of papers by rule of
    three, not at zero — which is why :func:`find_candidates` carries a flag to
    turn it off, and why it does not run at all on a document whose absence of a
    capital means nothing (see :meth:`CapitalisationHabit.marks_proper_nouns`).
    """
    if len(tokens) != 1:
        return False
    stripped = tokens[0].lower().strip(".,'’")
    if stripped not in lower_cased:
        return False
    if in_a_heading:
        return True
    if is_given(stripped):
        return False
    folded = _without_clitic(stripped)
    return not (folded != stripped and is_given(folded))


def suppressed_as_an_unevidenced_capital(
    tokens: list[str],
    start: int,
    starts: frozenset[int],
    emphasis: tuple[tuple[int, int], ...],
    headings: tuple[tuple[int, int], ...],
    written_as_a_capital: frozenset[str] | set[str],
    is_given: GivenNameOracle,
    is_given_for_corroboration: GivenNameOracle | None = None,
) -> bool:
    """The sentence-initial guard: drop a span whose only evidence is a capital
    that orthography required, unless a second channel vouches for it.

    The two halves are separate functions because they answer separate questions
    — "is the capital all we have?" and "is there anything else?" — and this is
    the conjunction that :func:`find_candidates` applies.

    **Requiring a second signal is only sound when there is a second signal to
    require.** Without a given-name list the document's own capitalisation is the
    sole channel, and a name mentioned once at a sentence start is then genuinely
    indistinguishable from "Eventually" — so the no-oracle arm keeps its
    recall-maximal, precision-minimal character rather than becoming quietly
    stricter. That is why :func:`find_candidates` reaches this only when an
    oracle was passed, and why this function takes ``is_given`` rather than
    treating its absence as a permissive default.

    Measured on real prose: 133 occurrences over 101 distinct spans suppressed,
    99 of the 101 correctly — about 98% precise. The two it gets wrong are names
    written once, at a sentence start, that no tier knows. **Do not "fix" it**;
    the tier feeding it was the defect, and that was addressed in 0.1.0 by adding
    SSA births to the given-name tier.
    """
    return _capital_is_the_only_evidence(
        tokens, start, starts, emphasis, headings
    ) and not corroborated(
        tokens, written_as_a_capital, is_given, is_given_for_corroboration
    )


#: Verbs whose subject is almost always a person: reporting verbs and the common
#: things people do, in the past and third-person present forms a sentence-initial
#: subject takes. Closed on purpose: an open class ("any word ending -s") would read
#: "Technology changes" as a person, and a present form that is also a plural noun
#: ("laughs", "screams", "studies") is left out because "Boisterous laughs rang"
#: reads as a subject and verb. Pinned in ``conformance/primitives.json``.
_CLAUSE_VERBS: frozenset[str] = frozenset({
    "said", "says", "asked", "asks", "told", "tells", "replied", "answered",
    "explained", "explains", "shouted", "yelled", "whispered", "wrote",
    "writes", "added", "laughed", "smiled", "cried", "nodded", "agreed",
    "agrees", "argued", "argues", "insisted", "insists", "admitted", "admits",
    "warned", "warns", "promised", "mentioned", "exclaimed", "muttered",
    "screamed", "sighed", "thinks", "believes", "knew", "wants", "wanted",
    "wondered", "wonders", "finishes", "finished", "walked", "ran", "went",
    "came", "played", "lived", "sat", "stood", "ate", "slept", "studied",
    "learned", "met", "visited", "loves", "loved", "liked", "hates", "hated",
    "decided", "decides", "tried", "texted", "drove", "called",
})
#: Adverbs that may stand between the subject and the verb ("X always finishes"),
#: beside any lower-case word ending in -ly.
_CLAUSE_ADVERBS: frozenset[str] = frozenset({
    "always", "never", "often", "also", "just", "then", "still", "even",
    "sometimes", "once", "soon", "already", "again", "almost", "seldom",
})
_FOLLOWING_WORDS = re.compile(rf"[ \t]+([{_LOWER}]+)(?:[ \t]+([{_LOWER}]+))?(?![{_LETTER}'’-])")


def _subject_of_a_clause(
    run: list[str], start: int, end: int, text: str, starts: frozenset[int],
    emphasis: tuple[tuple[int, int], ...],
) -> bool:
    """A lone sentence-initial capital, outside emphasis, that :func:`leads_a_clause`
    or that a first-person contact frame ties to the writer ("Minfong is my best
    friend", "Minfong and I"), and that the document never writes lower-case. A
    heading does not exempt it: the lower-case verb shows the line is not in title
    case, so its first capital is a sentence start's."""
    return (len(run) == 1 and start in starts
            and not is_a_common_lower_case_word(run[0])
            and not any(start < e and end > s for s, e in emphasis)
            and (leads_a_clause(text, end) or (
                len(run[0]) > 1 and not run[0].lower().endswith("ly")  # "Thirdly, my friend"
                and names_someone_the_writer_knows(text, start, end)))
            and not _written_lower_case_elsewhere(text, run[0]))


def is_a_common_lower_case_word(word: str) -> bool:
    """Whether English writes ``word`` lower case far more often than capitalised
    mid-sentence, per the measured ``common_lower_case_words`` lexicon. "Laughter",
    "Will" and "Hope" are; "Don" and "Bob" are not."""
    return without_possessive(word).lower() in _COMMON_LOWER_CASE


def _written_lower_case_elsewhere(text: str, word: str) -> bool:
    """Whether ``text`` also writes ``word`` as a lower-case word: "Laughter played
    a big role" in an essay about laughter. Read whatever the writer's habit, since
    it only ever leaves a capital as dropped as it was before."""
    lowered = without_possessive(word.lower())
    return any(without_possessive(w) == lowered for w, _, _ in _lower_tokens(text))


def leads_a_clause(text: str, end: int) -> bool:
    """Whether the span ending at ``end`` is followed by a verb a person does:
    "Horus said", "Zorvath always finishes". Such a capital is the subject of its
    sentence, which a name is far more often than an ordinary word, so a
    sentence-initial capital here is masked unless something vouches for it (a
    title, a genre word, the sources) rather than dropped as orthography."""
    match = _FOLLOWING_WORDS.match(text, end)
    if match is None:
        return False
    first, second = match.group(1), match.group(2)
    if first in _CLAUSE_VERBS:
        return True
    return (second is not None and second in _CLAUSE_VERBS
            and (first in _CLAUSE_ADVERBS or (first.endswith("ly") and len(first) > 3)))


def find_title_spans(
    text: str,
    is_title: TitleOracle,
    is_prefix: TitleOracle | None = None,
    requires_capital: bool = False,
) -> list[tuple[int, int]]:
    """Character ranges covered by a work title or a fictional character name.

    Runs against the raw text *before* candidate generation, longest match first,
    and the ranges it returns are protected exactly like an upstream anonymization
    marker. That ordering is the whole point: the notability oracle cannot save a
    title, because generation never hands it one. "To Kill a Mockingbird" is split
    by the stoplisted "a" into two candidates, and no lookup on either half
    recovers the book.

    Matches do not overlap — once a span is claimed the scan resumes after it — so
    "The Lion King" cannot also match a shorter title inside itself.

    Args:
        is_prefix: Answers "does some title start with these folded tokens?" and
            is the automaton this scan walks. It doubles as the first-token
            prefilter, since a length-1 prefix *is* a title head. Supplied, the
            walk stops as soon as no title can still be reached — one or two
            tokens on ordinary prose, against the eight-lookup worst case the
            length-descending scan paid at every position whose first word happens
            to head some title ("the", "a", "my"). Absent, every length up to
            :data:`_TITLE_MAX_TOKENS` is tried and the result is identical; only
            the cost differs.
    """
    tokens = [
        (m.start(), m.end(), m.group(0).lower().translate(_CURLY_APOSTROPHE))
        for m in _ANY_TOKEN.finditer(text)
    ]
    spans: list[tuple[int, int]] = []
    index = 0
    while index < len(tokens):
        head_start, head_end, _ = tokens[index]
        # Two prefilters, because the scan is the most expensive thing in the
        # module and it runs over every word of every essay.
        #
        # 1. In a document that capitalises its proper nouns, a title's first word
        #    is capitalised too — "The Lion King", not "the lion king". Requiring
        #    that skips almost every position in ordinary prose, where "the", "a"
        #    and "my" are extremely common title heads and each one otherwise costs
        #    a lookup per candidate length. Documents that do NOT capitalise are
        #    scanned at every position, because there the case carries nothing.
        # 2. Most remaining tokens start no title at all, which is the length-1
        #    case of the prefix walk below and costs one frozenset miss.
        if requires_capital and not text[head_start].isupper():
            index += 1
            continue
        longest = 0
        longest_end = head_end
        key = ""
        limit = min(_TITLE_MAX_TOKENS, len(tokens) - index)
        for length in range(1, limit + 1):
            _, token_end, token_key = tokens[index + length - 1]
            key = token_key if length == 1 else f"{key} {token_key}"
            # Multi-token only: see the module docstring on why "It" and "Up"
            # must not make ordinary words permanently notable.
            if length > 1 and is_title(text[head_start:token_end]):
                longest = length
                longest_end = token_end
            if is_prefix is not None and not is_prefix(key):
                break
        if longest:
            spans.append((head_start, longest_end))
        index += longest if longest else 1
    return spans


def _find_lowercase_candidates(
    text: str,
    is_given: GivenNameOracle,
    protected: Callable[[int, int], bool],
    corroborate: frozenset[str] | None = None,
    settlement: SettlementOracle | None = None,
    phonetic: frozenset[str] = frozenset(),
) -> list[Candidate]:
    """Names written in lowercase, seeded on the gazetteer's given-name tier.

    A given-name hit says "a person is being named", which inbound means redact.
    But a hit on its own is not enough to fire on, and this is the whole design
    problem: plenty of common given names are also ordinary English words — hope,
    grace, mark, rose, art, may — so a single lowercase hit in prose is
    indistinguishable from prose. Firing on one token would put the given-name
    tier's 10,469 entries directly into the over-firing number.

    So a span has to reach a second adjacent token that is not stoplisted, which
    is the given-name-plus-surname shape ("terrence okonkwo"), with one exception.
    In a document with no capitalisation signal (``corroborate`` is ``None``) a
    lone token stands when English does not write it lower case: it is in neither
    ``common_lower_case_words`` nor the measured ``name_words_written_lower_case``
    ("grace", "mark", "rose"), and it is not a month. "help from elias" masks; "i
    had hope that day" still emits nothing. A possessive seed ("sherry's") is
    always lone, masked without its suffix.

    Adjacency is strict: only whitespace may sit between two tokens of one span.
    "terrence, my cousin" therefore stops at the comma and drops to one token.

    The span reaches exactly one token past the seed — a surname — and a third
    only across a name particle ("maria de cruz"). Reaching two ordinary tokens
    masks "terrence okonkwo showed" out of "then terrence okonkwo showed up",
    because the stoplist is a few hundred words and English is not.

    A seed sitting directly after a determiner is dropped: see
    :data:`_DETERMINERS`. That is where most of the remaining over-firing lives,
    and it is structural rather than a word list, so it does not need extending
    every time a new corpus turns up a new ordinary word.

    ``corroborate`` is how :func:`capitalisation_habit` participates without
    being a kill switch. In a document that marks its proper nouns with capitals a
    lowercase token is weak evidence, so the seed must additionally appear
    *capitalised mid-sentence somewhere in the same document* — the writer's own
    testimony that this particular word is a name they sometimes slip on. Passing
    ``None`` means the document supplies no capitalisation signal, and the seed
    stands on the given-name tier alone.

    That replaced suppressing the route outright, which cost every uncapitalised
    occurrence of a name in a document that capitalises the rest. Both legs are in
    ``eval_recall`` and in the student-prose audit rather than argued.

    ``phonetic`` (:func:`phonetic_function_words`) may not SEED a span: "sai ai
    smel" is "say I smell", and "mai clos" is "my clothes", and a stop word is no
    more a name for being spelled by ear. It may still be the token a real seed
    reaches, and that half is deliberate. The second token has never had to be a
    surname, only a non-stop word ("jake laughed" masks), and on a synthetic LE
    stress set the phonetic word was the only second token reachable for 27
    lowercase spans — "jeni sai", "sam mi", "jake sed" — about ten of them real
    children's names. Breaking there as well bought 0.05 placeholders per essay
    and leaked those names, so the seed is the whole of the change.
    """
    tokens = _lower_tokens(text)
    particles = frozenset(_PARTICLES)
    # Resolved once: this loop asks it of every lowercase word in the essay.
    stop_words = _stop_words()
    out: list[Candidate] = []
    index = 0
    while index < len(tokens):
        word, start, _ = tokens[index]
        if _fold(word) in stop_words or word in phonetic:
            index += 1
            continue
        # A possessive seed ("sherry's little brother") is its own whole span.
        base = without_possessive(word)
        possessive = base != word
        if not is_given(base):
            index += 1
            continue
        if index and tokens[index - 1][0] in _DETERMINERS:
            preceding = text[tokens[index - 1][2] : start]
            # Only a directly-adjacent determiner counts. "the day terrence
            # arrived" must stay reachable, and punctuation between the two means
            # they are not one noun phrase.
            if preceding and _ws.blank(preceding):
                index += 1
                continue
        # A contraction cut by an odd apostrophe ("don\x92t", "don'{username_1}") is no name.
        tail = text[tokens[index][2] : tokens[index][2] + 2]
        if (word[-1] in "'’" and tail[:1] and not tail[0].isspace()
                and tail[0] not in _LONE_NAME_FOLLOWERS) or (
                    tail[:1] in ("\x92", "`") and tail[1:2].isalpha()):
            index += 1
            continue
        # A word straight after a subject pronoun is its verb ("i love music"), not a name.
        if index and tokens[index - 1][0] in _SUBJECT_PRONOUNS:
            between = text[tokens[index - 1][2] : start]
            if between and _ws.blank(between):
                index += 1
                continue
        reach = index
        while not possessive and reach + 1 < len(tokens):
            if reach > index and tokens[reach][0] not in particles:
                break
            next_word, next_start, _ = tokens[reach + 1]
            gap = text[tokens[reach][2] : next_start]
            if not gap or not _ws.blank(gap) or len(next_word) < 2 or (
                _fold(next_word) in stop_words
            ):
                break
            reach += 1
        # A span may not end on a particle: "maria de," is the name plus a
        # fragment of the next clause, and masking the fragment is a visible
        # defect on the outbound path.
        while reach > index and tokens[reach][0] in particles:
            reach -= 1
        span_end = start + len(base) if possessive else tokens[reach][2]
        # A lone given name ("help from elias") stands only where the document gives
        # no capitalisation signal and English does not write the word lowercase.
        folded = _fold(base)
        after = text[span_end : span_end + 1]
        lone = (reach == index and corroborate is None and len(folded) >= 3
                and folded not in _COMMON_LOWER_CASE and folded not in _NAME_WORDS_LOWER_CASE
                and folded not in _MONTHS and folded not in _PLACE_LEXICON_WORDS
                and (not after or after.isspace() or after in _LONE_NAME_FOLLOWERS
                     or possessive)
                and not (index and _fold(tokens[index - 1][0]) in _PLACE_PREFIXES_LC))
        if (reach - index + 1 < _LOWERCASE_MIN_TOKENS and not lone) or protected(start, span_end):
            index += 1
            continue
        # Corroboration is asked of the WHOLE span, not of its first token, and it
        # is asked here rather than before `reach` is known because the span's
        # extent is what decides which tokens may vouch for it.
        #
        # Checking only the given name is what leaked "terrence okonkwo" out of a
        # persuade-20 carrier essay. That document is INCONSISTENT, so this route
        # runs with corroboration required; it capitalises "Okonkwo" mid-sentence
        # and never writes "Terrence" at all, so the one token consulted was the
        # one the writer happened not to capitalise — while the surname of the same
        # person sat in the same document as exactly the evidence being asked for.
        # `corroborated` already settled this question the other way ("ANY token
        # counts, not just the first"); this channel simply never adopted it.
        if corroborate is not None and not any(
            tokens[i][0].strip("'’") in corroborate
            for i in range(index, reach + 1)
        ):
            index += 1
            continue
        joined = text[start:span_end]
        out.append(
            Candidate(
                text=joined,
                start=start,
                end=span_end,
                kind=_classify(_ws.split(joined), settlement),
            )
        )
        index = reach + 1
    return out


#: A title abbreviation and the word it introduces, the title in any case. With a
#: period every title in the set counts; without one only ``mr`` and ``mrs``,
#: because a bare ``ms`` or ``dr`` is as often "ms paint" or "dr" for drive.
_TITLED_WORD_RE = re.compile(
    r"\b(?:(?:mrs|mr|ms|dr|prof)\.[ \t]+|(?:mrs|mr)[ \t]+)"
    rf"([{_LETTER}][{_LETTER}'’]*(?:-[{_LETTER}][{_LETTER}'’]*)*)",
    re.IGNORECASE,
)


def _find_titled_lowercase_candidates(
    text: str,
    protected: Callable[[int, int], bool],
    settlement: SettlementOracle | None = None,
) -> list[Candidate]:
    """A surname written in lowercase behind a title: "mr. kowalski".

    The lowercase route seeds on the given-name tier, so a surname alone never
    reaches it, and the capitalised route needs the capital the writer left off.
    A title is the one place the word after it is a name whatever its case, so
    the title stands in for both: the span is the title and that one word, as the
    capitalised route masks "Mrs. Alvarez" whole. A stop word or a single letter
    after the title ("mr. and mrs. smith") is not a name, and the scan moves on,
    unless many people bear it as a surname ("mr. long").
    """
    out: list[Candidate] = []
    for match in _TITLED_WORD_RE.finditer(text):
        word = match.group(1)
        everyday = _is_an_everyday_surname(word.capitalize(), small=False) and not _titles_a_noun(
            _ws.split(match.group(0))[0], text[max(0, match.start() - 40):match.start()])
        if len(word) < 2 or (_is_stop(word.lower()) and not everyday) or protected(
                match.start(), match.end()):
            continue
        joined = match.group(0)
        out.append(Candidate(text=joined, start=match.start(), end=match.end(),
                             kind=_classify(_ws.split(joined), settlement)))
    return out


#: A kin word used as a title right before a lowercase name: "grandma yochana
#: kalita", "uncle ravi". Read by the framed lowercase route only; the capitalised
#: route already has the name's capital.
_KIN_TITLE_BEFORE = re.compile(
    r"(?<![a-z'’])(?:grandma|grandpa|granny|nana|abuela|abuelo|aunt|auntie|uncle|cousin"
    r"|t[ií]o|t[ií]a|primo|prima)\s+\Z"
)


#: Words that follow a verb, not a name: "my cousin goes to", "my dad complains
#: about". A span the relation or kin frame points at and one of these follows is
#: the frame's verb.
_AFTER_A_VERB = frozenset({
    "to", "the", "a", "an", "my", "his", "her", "their", "our", "your", "with",
    "on", "in", "at", "about", "it", "me", "him", "them", "us", "up", "out",
    "home", "that", "this", "for", "from", "into", "so", "too", "back", "over",
})

#: Games, apps and devices a contact frame points at as if they were friends ("me
#: and fortnite"). Authored, read by the framed lowercase route only.
_NOT_A_PERSON = frozenset({
    "fortnite", "minecraft", "roblox", "youtube", "tiktok", "instagram", "snapchat",
    "facebook", "netflix", "xbox", "playstation", "nintendo", "google", "iphone",
    "ipad", "discord", "twitter", "spotify",
})

#: Lowercase-only frames around a peer's name, which a capital makes unnecessary on
#: cased text: the speaker of a line of dialogue before it; the writer coordinated
#: with or told by the name after it.
_LOWERCASE_PEER_BEFORE = re.compile(
    r"[\"”]\s*(?:yelled|said|asked|shouted|screamed|whispered|replied|called)\s+\Z"
)
_LOWERCASE_PEER_AFTER = re.compile(
    r"^ +(?:and +(?:i|me)|(?:told|tells|texted|showed) +(?:me|us))(?![a-z])"
)
#: Those hold only where a clause's subject (or "with"'s object) goes: after "i
#: love", "summer and i" is a season, and "my cusin told me" is the cousin.
_SUBJECT_OR_COMPANION_SLOT = re.compile(
    r"(?:\A|[.!?\n]\s*|,\s+|(?<![a-z])with\s+"
    r"|(?<![a-z])(?:yesterday|today|tonight|then|last +(?:week|night|year|summer)|one +day"
    r"|after +school)\s+)\Z"
)
#: "do you know x?": asked about by name, so a person.
_ASKED_ABOUT_BEFORE = re.compile(r"(?<![a-z])(?:do|did) +you +(?:know|remember|like) +\Z")

#: A letter or note's salutation: "dear luis,", "hi charan!". The word after is who it is to.
_VOCATIVE_BEFORE = re.compile(r"(?:\A|[\n.!?:]\s*)(?:dear|hi|hey|hello)\s+\Z")
_NOT_ADDRESSED = frozenset({"sir", "madam", "diary", "reader", "readers", "everyone", "everybody",
                            "all", "guys", "friend", "friends", "mom", "dad", "teacher",
                            "principal",
                            "team", "class", "world", "there", "future", "self", "parents",
                            "editor", "editors", "journalist", "company", "legislator",
                            "senator", "governor", "mayor", "superintendent", "board",
                            "council", "committee", "community", "citizens", "people",
                            "residents", "students", "staff", "family", "librarian",
                            "librarians", "officials", "state", "local", "mr", "mrs", "ms"})
#: A letter's addressee that is a publication, not a person: "dear newspaper,", "dear newstimes,".
_PUBLICATION = re.compile(r"news|papers?\Z|times\Z|journal")
#: A kin noun of the writer's right before a name, no comma: "my sister zheng is",
#: "my mom (aachal) works". Read with what follows (:data:`_AFTER_A_NAME`).
_KIN_BEFORE_LC = re.compile(
    r"(?<![a-z])(?:my|our)\s+(?:(?:little|big|older|younger|baby|twin|step|half|best)\s+)?"
    r"(?:sister|brother|sis|bro|mom|mother|mum|mama|dad|father|papa|cousin|aunt|auntie|uncle"
    r"|grandma|grandpa|granny|stepmom|stepdad|stepsister|stepbrother|son|daughter|niece|nephew"
    r"|friend|bff|neighbor|neighbour)\s+(\(\s*)?\Z"
)
#: What a kin's missing 's leaves before a verb: "my mom face could", "my dad car was".
_POSSESSED_NOUN = frozenset({
    "face", "car", "truck", "house", "home", "room", "phone", "job", "work", "birthday", "hair",
    "voice", "eyes", "hand", "hands", "dog", "cat", "friend", "friends", "boss", "boyfriend",
    "girlfriend", "wife", "husband", "side", "family", "name", "cooking", "food", "office",
    "computer", "laptop", "garden", "yard", "bike", "favorite", "idea", "rule", "rules",
})
#: What a name's own clause goes on with: an auxiliary or a past tense, never an object.
_AFTER_A_NAME = frozenset({
    "is", "was", "has", "had", "will", "would", "can", "could", "does", "did", "isn't", "wasn't",
    "doesn't", "didn't", "can't", "won't", "always", "never", "just", "also", "still",
    "ate", "went", "came", "made", "took", "got", "gave", "saw", "ran", "said", "told", "left",
    "fell", "broke", "drove", "rode", "won", "lost", "sang", "threw", "wrote", "bought", "brought",
    "caught", "taught", "found", "kept", "slept", "sat", "stood", "built", "felt", "heard", "held",
    "knew", "met", "paid", "sent", "thought", "wore", "hid", "fought", "flew", "grew", "drew",
    "became", "began", "forgot", "works", "lives", "likes", "loves", "says", "wants", "gets",
    "goes",
})
#: A relation or a peer's role, then the verb that names them: "my partner for the
#: science fair was x", "the smartest person in our class is probably x".
_PREDICATE_NAMES_BEFORE = re.compile(
    r"(?:(?<![a-z])(?:my|our)\s+(?:[a-z'’-]+\s+){0,2}"
    r"(?:partner|friend|bff|buddy|teammate|classmate|neighbor|neighbour|crush|cousin|tutor|coach"
    r"|lab\s+partner|seat\s+partner|best\s+friend)"
    r"(?:\s+(?:for|in|on|at|from)\s+(?:[a-z'’-]+\s+){0,3}?[a-z'’-]+)?"
    r"|(?:person|kid|student|one|girl|boy|guy|player)\s+(?:in|on|at)\s+(?:my|our)\s+"
    r"(?:class|grade|school|team|bus|street))"
    r"\s+(?:is|was|will\s+be)\s+(?:probably\s+|definitely\s+|still\s+|now\s+)?\Z"
)
_AUXILIARIES = frozenset({"is", "was", "has", "had", "will", "would", "can", "could", "does",
                          "did"})
#: Who the writer or a peer plays against: "nobody can beat nelson at four square".
_OPPONENT_BEFORE = re.compile(
    r"(?<![a-z])(?:beat|beats|versus|vs\.?"
    r"|(?:play|plays|played|playing|race|raced|racing|wrestled|competed|went\s+up)\s+against)\s+\Z"
)
#: A form's or list's label right before a name, or an earlier entry of its list: "parent/guardian:
#: irena netto", "group members: rosa; dana; me".
_LABEL_BEFORE_LC = re.compile(
    r"(?:\A|[\n.!?][ \t]*)(?:[a-z'’]+[ /]+){0,3}?"
    r"(?:name|guardian|parent|members?|partners?|contact|teammates?)[ \t]*:(?:[^\n:]*[;,])?[ \t]*\Z"
)
#: Who the writer or peers call or choose by name: "the new kid is called x", "we elected x (".
_CALLED_BEFORE = re.compile(r"(?<![a-z])(?:is|was|'s|’s|are|were)\s+(?:called|named)\s+\Z")
#: Only a person is called by a name here: "the new kid is called x", "my cousin is named
#: x", "she is called x". A definition ("this is called sexting") or a pet stays.
_CALLED_PERSON = re.compile(
    r"(?<![a-z])(?:(?:he|she)|(?:the|a|my|our|this|that|his|her|their)\s+(?:[a-z]+\s+){0,2}"
    r"(?:kid|boy|girl|guy|man|woman|lady|baby|student|teacher|coach|friend|neighbou?r|"
    r"brother|sister|cousin|aunt|uncle|grandma|grandpa|grandmother|grandfather|son|daughter|"
    r"classmate|teammate|roommate|tutor|principal|nurse|doctor|person))\s+\Z"
)
_CHOSEN_BEFORE = re.compile(
    r"(?<![a-z])(?:we|they|i|everyone|everybody)\s+(?:elected|voted\s+for|picked|chose|nominated)\s+\Z"
)
#: What everyone says of a person, before the name's own verb: "everyone says x y is the fastest".
_HEARSAY_BEFORE = re.compile(
    r"(?<![a-z])(?:everyone|everybody|people|kids)\s+(?:says?|said)"
    r"\s+(?:that\s+)?\Z"
)
_NOT_A_PREDICATE_NAME = frozenset({"hilarious", "bossy", "rich", "absent", "gone", "home"})
#: Two people who are the same kind of thing: "team captains were x and jaylen".
_ROLE_PAIR_BEFORE = re.compile(
    r"(?<![a-z])(?:captains|partners|winners|leaders|teammates|twins|finalists)"
    r"\s+(?:were|are)\s+\Z"
)

#: Endings that make a second word a verb or an adverb ("me and libni skedaddled").
_VERB_SHAPED = ("ed", "ing", "ly")


def _frames_a_lowercase_name(text: str, start: int, end: int) -> bool:
    """The contact frames that hold up on lowercase text, without a capital to help.

    Besides the shared frames: the writer after the name ("x and i", "x told me"),
    a line of dialogue's speaker ('"wait up!" yelled x'), "do you know x?" and
    "playing with x". A relation or kin frame also needs the next word not to be a
    verb's object, and a relation a comma on either side of the name.
    """
    before = text[max(0, start - _RELATION_WINDOW):start].lower()
    after = text[end:end + _RELATION_WINDOW].lower()
    word = _fold(text[start:end].split(" ")[0])
    if _VOCATIVE_BEFORE.search(before) and after[:1] in (",", "!") and not any(
            w in _NOT_ADDRESSED or _PUBLICATION.search(w)
            for w in map(_fold, text[start:end].lower().split())):
        return True
    kin = _KIN_BEFORE_LC.search(before)
    if kin is not None and word not in _POSSESSED_NOUN:
        nxt = _LOWER_TOKEN.match(after.lstrip())
        if (kin.group(1) and after.lstrip().startswith(")")) or (
                " " in text[start:end].strip() and re.match(r"(?: and |[,.;!?]|$)", after)) or (
                after[:1] == " " and nxt is not None and nxt.group(0) in _AFTER_A_NAME
                and (nxt.group(0) in _AUXILIARIES or not word.endswith(("s", "ed", "ing")))):
            return True
    if (_PREDICATE_NAMES_BEFORE.search(before) and word not in _NOT_A_PREDICATE_NAME
            and re.match(r"\s*(?:[,.!?;]|$|\s+and\s)", after)):
        return True
    if _ROLE_PAIR_BEFORE.search(before) and after.startswith(" and "):
        return True
    if _LABEL_BEFORE_LC.search(before) and re.match(r"[ \t]*(?:[\n;,.]|$)", after):
        return True
    # The identity frames of names_someone_the_writer_knows, closed by punctuation.
    if re.match(r"\s*(?:[\n;,.!?()]|$)", after) and (
            _PERSON_FIELD_BEFORE.search(before) or _PERSON_FIELD_VALUE_BEFORE.search(before) or (
            _NAMED_AS_BEFORE.search(before)
            and puts_the_writer_beside_an_uncued_name(text, start, end))):
        return True
    called = _CALLED_BEFORE.search(before)
    if (called and _CALLED_PERSON.search(before[: called.start()])) or (
            _CHOSEN_BEFORE.search(before) and re.match(
            r"[ \t]*(?:[\n;,.!?(]|$|as\s|and\s)", after)):
        return True
    if _HEARSAY_BEFORE.search(before) and (nxt := _LOWER_TOKEN.match(after.lstrip())) is not None \
            and after[:1] == " " and nxt.group(0) in _AUXILIARIES:
        return True
    if _OPPONENT_BEFORE.search(before) and re.match(r" (?:at|in) ", after):
        return True
    if writer_meets(before, after) or _COORDINATED_BEFORE.search(before) or (
            more_contact_frames(before, after)) or _LOWERCASE_PEER_BEFORE.search(before) or (
            _LOWERCASE_PEER_AFTER.match(after)
            and _SUBJECT_OR_COMPANION_SLOT.search(before)) or (
            _ASKED_ABOUT_BEFORE.search(before) and after.lstrip().startswith("?")):
        return True
    relation = _RELATION_ATTACHED_BEFORE.search(before)
    # "my friend, x," but not "my friends face," (a plural relation is a possessive).
    if relation and after.startswith(",") and not relation.group(0).rstrip().endswith("s"):
        return True
    if not (_KIN_TITLE_BEFORE.search(before[-16:]) or (relation and "," in relation.group(0))):
        return False
    following = _LOWER_TOKEN.match(_ws.strip(after))
    # "my aunt libni's the best": the 's is the name's own, so "the" is no verb's object.
    if following is None or text[start:end].endswith(("'s", "\u2019s")):
        return True
    return following.group(0) not in _AFTER_A_VERB


def _find_framed_lowercase_candidates(
    text: str,
    protected: Callable[[int, int], bool],
    settlement: SettlementOracle | None = None,
    corroborate: frozenset[str] | None = None,
    given_name: GivenNameOracle | None = None,
) -> list[Candidate]:
    """A name written in lowercase where a first-person contact frame points at it.

    A span is one or two adjacent plain words, the two-word reading first. A span
    right after one of :data:`_DETERMINERS` is a common noun, and an "-ly" first word
    an adverb unless ``given_name`` knows it. ``corroborate`` is the lowercase route's.
    """
    # U+0092 is a cp1252 apostrophe decoded as Latin-1: "wasn\x92t" is "wasn't".
    # Swapped one-for-one, so offsets still index ``text``.
    source = text.replace("\x92", "'")
    # A span is kept only with a word of ``corroborate`` in it, so a text holding none has none.
    if corroborate is not None and not any(w in source for w in corroborate):
        return []
    tokens = _lower_tokens(source)
    stop_words = _stop_words()

    seen: dict[str, bool] = {}  # an essay repeats most of its words

    def plain(word: str) -> bool:
        answer = seen.get(word)
        if answer is None:
            folded = _fold(word)
            answer = seen[word] = (
                len(folded) >= 2 and not word.endswith(("n't", "n’t")) and folded not in stop_words
                and folded not in _COMMON_LOWER_CASE and folded not in _PARTICLES
                and folded not in _FRAME_WORDS and folded not in _NOT_A_PERSON)
        return answer

    def known(word: str) -> bool:
        return bool(given_name and given_name(_fold(word)))

    # Only a word of ``corroborate``, or the word before one, opens a span that can be kept.
    openers = None if corroborate is None else sorted({
        j for i, (w, _, _) in enumerate(tokens) if w.strip("'’") in corroborate
        for j in (i - 1, i) if j >= 0})
    out: list[Candidate] = []
    index = 0
    while index < len(tokens):
        if openers is not None:
            at = bisect.bisect_left(openers, index)
            if at == len(openers):
                break
            index = openers[at]
        word, start, end = tokens[index]
        if not plain(word):
            index += 1
            continue
        # The word right before, capitalised or not: _LOWER_TOKEN skips "The".
        previous = (_preceding_word(text, start, max(0, start - 40)) or "").lower()
        if previous in _DETERMINERS or (word.endswith("ly") and not known(word)):
            index += 1
            continue
        spans = [(end, 1)]
        # A possessive first word owns the next one ("libni's dog"), and a verb- or
        # adverb-shaped second word is what the name did ("libni skedaddled").
        if index + 1 < len(tokens) and not word.endswith(("'s", "’s")):
            following, following_start, following_end = tokens[index + 1]
            gap = text[end:following_start]
            if gap and _ws.blank(gap) and plain(following) and (
                    not following.endswith(_VERB_SHAPED) or known(following)):
                spans.insert(0, (following_end, 2))
        for span_end, width in spans:
            if protected(start, span_end):
                continue
            if corroborate is not None and not any(
                tokens[i][0].strip("'’") in corroborate for i in range(index, index + width)
            ):
                continue
            if _frames_a_lowercase_name(text, start, span_end):
                joined = text[start:span_end]
                out.append(Candidate(text=joined, start=start, end=span_end,
                                     kind=_classify(_ws.split(joined), settlement)))
                index += width
                break
        else:
            index += 1
    return out


def find_candidates(
    text: str,
    *,
    given_name: GivenNameOracle | None = None,
    given_name_corroboration: GivenNameOracle | None = None,
    title: TitleOracle | None = None,
    title_prefix: TitleOracle | None = None,
    settlement: SettlementOracle | None = None,
    headings_are_orthographic: bool = True,
    title_relation_refusal: bool = True,
    mid_sentence_corroboration: bool = True,
    case_variance: bool = True,
) -> list[Candidate]:
    """Every name-shaped span, before any notability decision.

    High recall and deliberately poor precision — precision is what the
    notability filter buys. Offsets are into ``text``.

    Args:
        given_name: Turns on the lowercase route. Absent, this function keys on
            capitalisation alone and misses lowercase writing by construction.
        given_name_corroboration: The same tier at its permissive floor, read by
            the sentence-initial rule ONLY — see :func:`corroborated`. Absent,
            that rule reads ``given_name`` and nothing changes, which is what a
            host passing its own set-membership function gets. Inert without
            ``given_name``: every rule that could consult it is already gated on
            an oracle being supplied at all.
        title: Protects work titles and fictional-character names from generation
            entirely. Absent, a student writing about a book has the book redacted.
        settlement: Types a masked span ``{LOCATION}`` instead of ``{NAME}``.
            Changes no verdict — it cannot make a span keep or stop a span
            masking, only relabel one that was already going to be masked. Absent,
            every town types ``{NAME}``.
        title_relation_refusal: Withdraw that protection from a title span with a
            first-person relation attached to it — "My neighbor Alice Adams". The
            protection is applied *here*, before generation, so the refusal has
            to be applied here too; the notability gate in
            :func:`mask_candidates` is the second half of the same rule and
            neither half works alone.
        headings_are_orthographic: Treat a section heading's capitals as required
            by title case rather than chosen by the writer. On by default; the flag
            exists so the arm stays measurable against its control.
        mid_sentence_corroboration: Require evidence beyond the capital for a
            lone mid-sentence capital, in a document that capitalises ordinary
            words. See :func:`suppressed_as_a_stray_mid_sentence_capital`. ON by
            default since 0.2.10, when the lexicon split closed the leak that
            had kept it off — the gate it depends on used to read "in July" as
            proof of a sloppy capitaliser and suppressed `Alvarez`. Needs
            ``given_name`` for the same reason the sentence-initial rule does:
            requiring a second signal is only sound where there is a second
            signal to require.
        case_variance: Discount a capital on a word the same document also
            writes with a lower-case initial. See
            :func:`suppressed_as_a_word_the_writer_also_writes_lower_case`. ON
            by default; the flag exists so the arm stays measurable against its
            control, and because the rule reads an *absence* of a capital as
            evidence — which is exactly the reading that is unsound for a
            writer who drops capitals, so it is also gated on the habit.
    """
    blocked = [m.span() for m in _PROTECTED.finditer(text)]
    starts = _sentence_starts(text)
    emphasis = _emphasis_spans(text)
    headings = _heading_spans(text) if headings_are_orthographic else ()
    # Read before the title pass, because the title pass needs it. The habit is a
    # property of the whole document, so it is computed once and every consumer
    # reads the same verdict — which two separate booleans could not guarantee.
    habit = capitalisation_habit(text, headings)
    if title is not None:
        title_spans = find_title_spans(
            text, title, title_prefix,
            requires_capital=habit.marks_proper_nouns,
        )
        if title_relation_refusal:
            title_spans = [
                (s, e) for s, e in title_spans
                if not names_someone_the_writer_knows(text, s, e)
                # ...and the title is not itself a relation phrase the writer is
                # using literally. The document's capitalisation signal answers
                # this, EXCEPT on a document too short to have one — where the
                # span's own mixed case answers it instead, and the missing
                # answer used to ship a cousin's name. See
                # :func:`relation_led_title_is_internally_mixed`.
                and not ((habit.marks_proper_nouns
                          or relation_led_title_is_internally_mixed(text, s, e))
                         and title_is_the_writers_own_relation(text, s, e))
            ]
        blocked += title_spans

    def _protected(start: int, end: int) -> bool:
        return any(start < b_end and end > b_start for b_start, b_end in blocked)

    # Both casing questions, read once from one pass over the words, for the
    # same reason `habit` is read once: two call sites computing it separately
    # could disagree.
    #
    # The lower-case half is asked for only where the writer marks proper nouns
    # at all: that rule reads the ABSENCE of a capital as testimony, and
    # `CapitalisationHabit` says in as many words that an absence means nothing
    # in a LOWERCASE or SILENT document. Running it there would suppress every
    # capital the writer did manage.
    written_as_a_capital, lower_cased = _document_casing(
        text, starts, headings,
        lower_case=(case_variance and given_name is not None
                    and habit.marks_proper_nouns),
    )
    # Read off the same casing pass, so a spelling the writer capitalises
    # mid-sentence is never one of them. Needs ``given_name`` for the reason the
    # sentence-initial rule does: it only ever withdraws what the tier proposed or
    # vouched for, and the no-oracle arm keeps its recall-maximal character.
    phonetic = (
        phonetic_function_words(text, written_as_a_capital)
        if given_name is not None else frozenset()
    )
    stray_capitals = (
        mid_sentence_corroboration
        and given_name is not None
        and capitalises_ordinary_words(text, headings)
    )

    out: list[Candidate] = []
    swapped = _lists.active()
    for match in (_CANDIDATE_RE if swapped is None else swapped.candidate_re).finditer(text):
        span = match.group(0)
        if _protected(match.start(), match.end()):
            continue
        tokens = _ws.split(span)
        # A long all-caps run means the capitalisation told us nothing, so the
        # stoplist is carrying the whole decision. Recorded here rather than
        # silently: this is where the allcaps frame's misses come from.
        for run in _trim(tokens, phonetic, text[max(0, match.start() - 8):match.start()]):
            if not run:
                continue
            joined = " ".join(run)
            # Locate the run inside the original span so offsets stay exact.
            offset = span.find(joined)
            if offset < 0:
                continue
            start = match.start() + offset
            if _protected(start, start + len(joined)):
                continue
            if is_a_letter_not_a_name(text, start, start + len(joined)):
                continue
            surname = _everyday_surname_after(text, start + len(joined), run, given_name)
            # "Milky Way", "Car-Free Day": a place or date word is no evidence of a
            # name, so an unlisted head is judged alone and takes the word after.
            if surname is not None and (_fold(surname) in _EVERYDAY_SURNAMES or (
                    given_name is not None and given_name(_fold(run[-1])))):
                run, joined, surname = [*run, surname], f"{joined} {surname}", None
            head_end = start + len(joined)
            in_a_heading = bool(lower_cased) and _in_a_heading_unrelated(
                text, start, start + len(joined), headings)
            # Title case capitalises every word of a heading, so "Love Conquers"
            # reaches here as one run. Edge words the writer also writes
            # lower-case are themes, not names: the remainder is judged alone.
            if in_a_heading and len(run) > 1:
                kept = _without_lower_cased_edges(run, lower_cased)
                if not kept:
                    continue
                if kept != run:
                    start += joined.find(" ".join(kept))
                    run, joined = kept, " ".join(kept)
            # Cheapest of the three capital-discounting rules and the only
            # one that reads neither position nor list, so it goes first.
            if lower_cased and given_name is not None and (
                suppressed_as_a_word_the_writer_also_writes_lower_case(
                    run, lower_cased, given_name, in_a_heading=in_a_heading,
                )
            ):
                continue
            # Requiring a second signal is only sound when there is a second
            # signal to require, which is why this is reached only where an
            # oracle exists — see :func:`suppressed_as_an_unevidenced_capital`.
            # ...except a sentence-initial subject of a verb a person does, which
            # is masked unless a title, a genre word or the sources vouch for it.
            if given_name is not None and suppressed_as_an_unevidenced_capital(
                run, start, starts, emphasis, headings,
                written_as_a_capital, given_name, given_name_corroboration,
            ) and not _subject_of_a_clause(
                run, start,
                start + len(joined) + (len(surname) + 1 if surname is not None else 0),
                text, starts, emphasis,
            ):
                continue
            # ...and the other half of the same question, for the capital the
            # rule above reads as evidence. Only in a document that has shown
            # its capitals are worth less than that. A town the settlement tier
            # knows is evidence from outside the document, so it is not dropped.
            if (stray_capitals and given_name is not None
                    and not (settlement is not None and settlement(joined))
                    and suppressed_as_a_stray_mid_sentence_capital(
                        run, start, start + len(joined), text, starts,
                        given_name,
                    )):
                continue
            if surname is not None and start + len(joined) == head_end:
                run, joined = [*run, surname], f"{joined} {surname}"
            # A *trailing* apostrophe is the closing quote, not part of the name.
            # The candidate pattern treats `'` as a name character so O'Brien
            # survives, which also means "words like 'Terrence'" arrives as
            # `Terrence'` — and masking that ate the quote: "Words like
            # '{NAME_1} stand out". Possessives are untouched because they end in
            # `s`. The one case this trims wrongly is a plural possessive ("the
            # Smiths'"), which loses the apostrophe from the masked span and
            # reads `the {NAME_1}'` — cosmetically odd, against a defect that
            # unbalances a quotation in text a student reads.
            masked_text = joined.rstrip("'’")
            if not masked_text:
                continue
            out.append(
                Candidate(
                    text=masked_text,
                    start=start,
                    end=start + len(masked_text),
                    kind=_classify(run, settlement),
                )
            )

    if given_name is not None:
        # The capitalised route claimed first, so a lowercase span overlapping
        # one it already found is dropped rather than merged: two candidates over
        # the same characters would mask the outer one and leave the inner
        # placeholder's braces as debris.
        claimed = [(c.start, c.end) for c in out]
        lone: list[Candidate] = []
        # `None` here is the permissive path: "no capitalisation signal, so the
        # given-name tier stands alone". Exactly one of the four habits reaches
        # it. It is NOT reached on the mere absence of capitals — absence is what
        # a text with no names in it looks like, and reading its silence as
        # consent is what put "line circles" in front of a student — and it is not
        # reached by the INCONSISTENT writer either, who has per-token evidence to
        # offer and is better served by it. See :class:`CapitalisationHabit`.
        for candidate in _find_lowercase_candidates(
            text, given_name, _protected, settlement=settlement,
            phonetic=phonetic,
            corroborate=(
                None
                if habit is CapitalisationHabit.LOWERCASE
                else written_as_a_capital
            ),
        ):
            if any(candidate.start < end and candidate.end > start
                   for start, end in claimed):
                continue
            # A lone token waits for the titled and framed routes, which may take it
            # with its surname: "some days megha dani lets me" is one person.
            (lone if len(_ws.split(candidate.text)) == 1 else out).append(candidate)
        claimed = [(c.start, c.end) for c in out]
        for candidate in _find_titled_lowercase_candidates(text, _protected, settlement):
            if any(candidate.start < end and candidate.end > start
                   for start, end in claimed):
                continue
            out.append(candidate)
        claimed = [(c.start, c.end) for c in out]
        # A claimed span is protected rather than filtered afterwards, so the route steps
        # past it: "maría josé aguayo lives two doors down" still frames "aguayo".
        def _protected_or_claimed(start: int, end: int) -> bool:
            return _protected(start, end) or any(
                start < c_end and end > c_start for c_start, c_end in claimed)

        for candidate in _find_framed_lowercase_candidates(
            text, _protected_or_claimed, settlement,
            corroborate=(
                None if habit is CapitalisationHabit.LOWERCASE else written_as_a_capital
            ),
            given_name=given_name,
        ):
            out.append(candidate)
        out.extend(c for c in lone
                   if not any(c.start < o.end and c.end > o.start for o in out))
    return out


class PlaceholderMinter:
    """Hands out ``{KIND_n}`` placeholders, stable per distinct original.

    Why numbering, stated as a measurement rather than a preference: a bare
    ``{NAME}`` standing for every person in a document is **not reversible**. On
    25 injected essays the shipped masker produced 37 ``not-restorable``
    violations and only 36% of essays round-tripped — one token meant "Marisol"
    in one paragraph and "Terrence Okonkwo" in the next, so no map keyed on the
    token can put either back. Numbering is the fix ``check_frame``'s docstring
    has named since the harness was written.

    Two properties, and the second is the one that needs care:

    * **Injective** — distinct originals never share a placeholder, which is what
      makes restore well-defined.
    * **Stable within a document** — the *same* original always gets the same
      index, so a name written five times masks to one placeholder rather than
      five. That matters beyond restorability: a scoring model reading
      ``{NAME_1} argued … {NAME_1} concluded`` can still see one person doing two
      things, where ``{NAME_1} … {NAME_5}`` reads as two strangers and quietly
      costs coherence on exactly the essays that mention somebody a lot.

    Keyed on the exact original text, because restore must return the exact
    bytes. "Terrence" and "Terrence's" are therefore different keys — correct but
    unsatisfying, and the reason ``surname_forms``-style folding does NOT belong
    here: folding them together would make the mapping non-injective again.
    """

    def __init__(self, *, number: bool = True) -> None:
        #: Off reproduces the previous unnumbered output byte for byte, so the
        #: two arms stay separately measurable.
        self.number = number
        self._assigned: dict[tuple[str, str], int] = {}
        self._high: dict[str, int] = {}

    def mint(self, kind: str, original: str) -> str:
        """The placeholder ``original`` should be replaced by."""
        if not self.number:
            return f"{{{kind}}}"
        key = (kind, original)
        index = self._assigned.get(key)
        if index is None:
            index = self._high.get(kind, 0) + 1
            self._high[kind] = index
            self._assigned[key] = index
        return f"{{{kind}_{index}}}"

    def substitute(self, kind: str, pattern: re.Pattern[str], text: str) -> tuple[str, int]:
        """``pattern.subn`` with a minted placeholder per distinct match."""
        return pattern.subn(lambda m: self.mint(kind, m.group(0)), text)

    @property
    def assigned(self) -> dict[str, str]:
        """``{placeholder: original}`` — the restore map, for free."""
        return {
            self.mint(kind, original): original
            for (kind, original) in self._assigned
        }


def is_public_landmark(name: str) -> bool:
    """Whether ``name`` carries the ``LANDMARK`` tag — a suffix guess, no lookup.

    A tag, not a verdict. It says the span *looks* like a landmark, which is all a
    word ending can say; whether that keeps the span is :data:`_PRECEDENCE`'s
    call, and since 2026-08-11 a settlement lookup outranks it. Callers that
    consult this directly are the ones with no settlement oracle in scope
    (:func:`corroborated_surnames`, :func:`established_name_tokens`), where the
    tag is the only evidence available and excluding is the safe direction.
    """
    return LANDMARK in classify_tags(_ws.split(name))


#: Right before a place and hardly ever before a person: "talked to" and "yelled at" take a
#: person, so "to" and "at" need a verb.
_PLACE_BEFORE = re.compile(
    r"(?<![" + _LETTER + r"'’-])(?:the|an?|every|each|another|any|local|nearby|nearest|in|inside"
    r"|across|explor(?:e|es|ed|ing)|(?:go|goes|going|went|gone|drive|drives|drove"
    r"|driving|trips?|hik(?:e|es|ed|ing)|bik(?:e|es|ed|ing)|travel(?:s|ed|led|ing"
    r"|ling)?)\s+to|(?:camp(?:s|ed|ing)?|fish(?:ed|ing)?|swim(?:s|ming)?|swam"
    r"|hik(?:e|es|ed|ing)|picnic(?:s|ked|king)?|vacation(?:s|ed|ing)?|part(?:y|ies)"
    r"|day|weekend)\s+(?:at|on|by|near)|walk(?:s|ed|ing)?\s+(?:around|along)"
    r"|(?:lives?|lived|living|house|home|school|town)(?:\s+(?:is|was))?\s+(?:near"
    r"|around|by|along))\s+\Z",
    re.IGNORECASE,
)
#: Right after a place: "was crowded", "is my favorite place", but not "is a park ranger".
_PLACE_AFTER = re.compile(
    r"\s+(?:is|was)\s+(?:(?:so|very|really|too)\s+)?(?:crowded|closed|(?:an?|the|my"
    r"|our|one\s+of\s+(?:the|my|our))\s+(?:(?!(?:from|at|by|near|in|on|with|of|who"
    r"|that)\s)[" + _LOWER + r"]+\s+){0,3}(?:places?|parks?|lakes?|rivers?|bridges?|falls"
    r"|waterfalls?|mountains?|islands?|valleys?|trails?|towers?|castles?"
    r"|spots?))(?![" + _LETTER + r"'’-])(?!\s+(?!(?:in|on|near|by|at|to|for|with|because|where"
    r"|that|which|and|but|or|of|when|if|since|so|ever|around|from|I|we"
    r"|you)(?![" + _LETTER + r"'’-]))[" + _LETTER + r"])",
    re.IGNORECASE,
)
#: Words that only a person fits, for a first name no list knows ("Minjun Park").
_PERSON_BEFORE = re.compile(
    r"(?<![" + _LETTER + r"'’-])(?:asked|told|texted|invited|thanked|hugged|(?:talk(?:s|ed|ing)?"
    r"|spoke|speak(?:s|ing)?)\s+(?:to|with)|(?:believed?|believes|faith|trust"
    r"|confidence)\s+in|(?:ran|run|running|bump(?:s|ed|ing)?)\s+into|(?:partner"
    r"|teammate|classmate|roommate|friend|buddy|neighbou?r|cousin|brother|sister"
    r"|teacher|coach)s?(?:\s+(?:is|was|are|were|named|called))?)\s+\Z",
    re.IGNORECASE,
)
#: The same, right after the name.
_PERSON_AFTER = re.compile(
    r"\s+(?:told|tells|asked|asks|replied|laughed|smiled|cried|yelled|shouted"
    r"|whispered|texted|hugged)(?![" + _LETTER + r"'’-])",
    re.IGNORECASE,
)
#: Before a name that is not who acts: "the sign at Memorial Park told us".
_OBJECT_BEFORE = re.compile(
    r"(?<![" + _LETTER + r"'’-])(?:at|in|on|of|near|by|from|to|around|along|into|through|inside"
    r"|across|the|visit(?:s|ed|ing)?)\s+\Z",
    re.IGNORECASE,
)
#: After a place that only describes the next word: "Memorial Park rangers".
_STAFF_AFTER = re.compile(
    r"\s+(?:staff|rangers?|workers?|officials|employees|visitors|regulars|security"
    r"|police)(?![" + _LETTER + r"'’-])",
    re.IGNORECASE,
)
#: How far before a name the frames above read, in characters.
_LANDMARK_BEFORE_REACH = 40


def _in_a_person_frame(text: str, c: Candidate) -> bool:
    """Whether the words around this mention fit only a person."""
    if _STAFF_AFTER.match(text, c.end):
        return False
    before = text[max(0, c.start - _LANDMARK_BEFORE_REACH):c.start]
    return (_PERSON_BEFORE.search(before) is not None
            or (_PERSON_AFTER.match(text, c.end) is not None
                and _OBJECT_BEFORE.search(before) is None))


def _in_a_place_frame(text: str, c: Candidate) -> bool:
    """Whether the words around this mention say it is a place, and it owns nothing."""
    if c.text.endswith(("'s", "’s")) or text[c.end:c.end + 2] in ("'s", "’s"):
        return False
    before = text[max(0, c.start - _LANDMARK_BEFORE_REACH):c.start]
    return (_PLACE_BEFORE.search(before) is not None
            or _PLACE_AFTER.match(text, c.end) is not None)


def without_an_everyday_ending(
    text: str, c: Candidate,
    keeps: Callable[[str], bool],
    given_name: GivenNameOracle | None = None,
    settlement: SettlementOracle | None = None,
) -> Candidate:
    """``c``, or only its head where its last word is no surname: "Lincoln High",
    "China August". ``keeps`` says which names stay readable on their own."""
    head, _, last = c.text.rpartition(" ")
    if not head or not _is_an_everyday_surname(last) or keeps(c.text):
        return c
    words = _surname_tokens(head)
    swapped = _lists.active()
    if words[0] in (_HONORIFIC_SET if swapped is None else swapped.honorific_set):
        return c
    if not (keeps(head) or (settlement is not None and settlement(head))):
        return c
    if _in_a_person_frame(text, c) or (
            _fold(last) in _EVERYDAY_SURNAMES
            and given_name is not None and given_name(words[-1])):
        return c
    return Candidate(text=head, start=c.start, end=c.start + len(head),
                     kind=_classify(_ws.split(head), settlement))


def landmark_shaped_person(
    text: str, name: str, mentions: list[Candidate],
    given_name: GivenNameOracle | None = None,
    known: NotabilityOracle | None = None,
) -> bool:
    """Whether a landmark-shaped ``name`` ("Priya Park", "Mr. Lake") is a person here."""
    words = _surname_tokens(name)
    if len(words) < 2 or words[-1] not in _SURNAME_LANDMARKS:
        return False
    swapped = _lists.active()
    listed = (_WORDS_BEFORE_A_LANDMARK if swapped is None
              else swapped.words_before_a_landmark)
    heads = words[:-1]
    if words[0] in (_HONORIFIC_SET if swapped is None else swapped.honorific_set):
        # "Chief Mountain", "Sister Falls": some titles name places too.
        return heads[-1] not in listed or not any(_in_a_place_frame(text, c) for c in mentions)
    if any(_in_a_person_frame(text, c) for c in mentions):
        return True
    if given_name is None or heads[-1] in listed:
        return False
    # "Yosemite Park": a first word that is famous, a town or an ordinary word names the place.
    if not all(len(w) == 1 or given_name(w) for w in heads) and any(
            is_a_common_lower_case_word(w) or _is_stop(w) or (known is not None and known(w))
            for w in heads):
        return False
    return not any(_in_a_place_frame(text, c) for c in mentions)


def _surname_tokens(name: str) -> list[str]:
    """Lower-cased tokens of ``name`` with the possessive tail removed.

    "Wright’s" and "Wright" must fold together or corroboration reaches the
    citation form of the name and not the one literary analysis actually writes —
    on the un-scrubbed corpus the possessive was 10 of the 27 masked "Wright"
    spans, so this is most of the effect rather than an edge case.
    """
    folded = name.translate(_CURLY_APOSTROPHE).lower()
    tokens = []
    for token in re.split(r"\s+", _ws.strip(folded)):
        token = token.strip(".,;:!?'\"")
        if token.endswith("'s") and len(token) > 3:
            token = token[:-2]
        if token:
            tokens.append(token)
    return tokens


def _bare_surname_key(name: str) -> str | None:
    """``name`` as a corroboration key, or ``None`` if it is not a bare form.

    A bare surname is one token, or a particle-led run ("van Gogh", "de Beauvoir")
    where every token but the last is a particle. Anything else — "Coach Wright",
    "Priya Wright" — is a *different* candidate that happens to share a surname,
    and must not be reached by another name's corroboration.
    """
    tokens = _surname_tokens(name)
    if not tokens:
        return None
    if len(tokens) == 1:
        return tokens[0]
    if len(tokens) <= 3 and all(t in _PARTICLES for t in tokens[:-1]):
        return " ".join(tokens)
    return None


def surname_forms(name: str) -> tuple[str, ...]:
    """The bare surface forms a writer may substitute for ``name`` later on.

    ``"Richard Wright"`` yields ``("wright",)``; ``"Vincent van Gogh"`` yields
    ``("gogh", "van gogh")``. The bare *first* name is never a form, for the same
    reason the builder refuses to emit one: a first name is the commonest private
    surface form in student prose, and corroborating it would make one notable
    full name keep every "Terrence" in the document.

    Returns ``()`` for a single-token name — a mononym corroborates nothing,
    because it is already the bare form.
    """
    tokens = _surname_tokens(name)
    if len(tokens) < 2:
        return ()
    forms = [tokens[-1]]
    if tokens[-2] in _PARTICLES:
        forms.append(" ".join(tokens[-2:]))
        if len(tokens) >= 3 and tokens[-3] in _PARTICLES:
            forms.append(" ".join(tokens[-3:]))
    return tuple(forms)


def established_name_tokens(
    text: str,
    notable: NotabilityOracle,
    keep: frozenset[str] = frozenset(),
    tier: NotabilityTierOracle | None = None,
) -> frozenset[str]:
    """Every bare token of every notable full name ``text`` establishes.

    ``"Narciso Rodriguez's memoir"`` yields ``{"narciso", "rodriguez"}``. The
    **first** name is included, which is exactly what :func:`surname_forms`
    refuses to do, so the difference has to be justified rather than assumed.

    :func:`surname_forms` is for the INBOUND pass, over prose a student wrote,
    where a bare first name is the commonest private surface form there is —
    corroborating it would let one notable full name keep every "Terrence" in the
    document. That argument does not survive the trip to the outbound pass, and
    the reason is structural rather than a judgement call: **outbound text was
    generated from already-redacted input.** A classmate named Narciso was masked
    on the way in, so the model never saw the token and cannot have written it
    back. The only "Narciso" that can appear in feedback about this essay is the
    one the essay kept.

    That is the whole safety argument for :meth:`Redactor.carried_keeps`, and it
    is conditional on the pipeline shape — inbound first, outbound over text
    derived only from the inbound result. A host that redacts outbound text from
    some *other* source must not feed it this set.

    Only multi-token names contribute. A mononym is already the bare form and
    establishes nothing new.
    """
    out: set[str] = set()
    lowered_keep = {k.lower() for k in keep}
    for candidate in find_candidates(text):
        name = candidate.text
        if len(_ws.split(name)) < 2:
            continue
        if name.lower() in lowered_keep:
            pass
        elif tier is not None:
            if tier(name) != CORROBORATING_TIER:
                continue
        elif not notable(name) or is_public_landmark(name):
            continue
        for token in _surname_tokens(name):
            if len(token) > 1 and token not in _PARTICLES:
                out.add(token)
    return frozenset(out)


#: Words that make a nearby bare surname somebody in the WRITER'S life rather than
#: the public figure the document established. Two kinds, and both are needed:
#: relation nouns ("my cousin", "our coach") and *proximity* phrases, because the
#: shape that actually occurs is "lives two doors down from us" — a relation
#: expressed as distance, with no relation noun in it anywhere.
#:
#: Deliberately NOT "the appositive contains a first-person pronoun", which was the
#: first design and is wrong: literary prose writes "Wright, who taught me to look
#: away from nothing", and refusing corroboration there re-destroys the author the
#: essay is about — the exact defect corroboration was built to fix. A first-person
#: pronoun says the sentence is personal; only these cues say the *person* is.
_RELATION_CUES: frozenset[str] = frozenset(
    """
    neighbor neighbour neighbors neighbours
    cousin cousins brother brothers sister sisters
    uncle aunt grandma grandpa grandmother grandfather
    mom mother dad father stepdad stepmom
    coach teacher tutor principal babysitter
    friend friends bestfriend classmate classmates roommate
    teammate teammates boss coworker partner partners
    """.split()
)

#: Multi-word proximity phrases, matched on the folded context string.
_PROXIMITY_CUES: tuple[str, ...] = (
    "doors down",
    "door down",
    "down the street",
    "next door",
    "across the street",
    "up the block",
    "down the block",
    "in my class",
    "in my grade",
    "on my team",
    "at my school",
    "in my neighborhood",
    "in my neighbourhood",
)

#: How far around a bare surname to look for the cues. One clause either side:
#: long enough for "Robinson, who lives two doors down from us," and short enough
#: that the next sentence's unrelated cousin does not reach back.
_RELATION_WINDOW: int = 90


def names_someone_in_the_writers_life(text: str, start: int, end: int) -> bool:
    """Whether the local context marks this surname as personal, not public.

    Checked only for a bare surname the document has otherwise *established* as a
    public figure's, and it is the one signal that can separate the two readings
    of "Robinson" in a document containing "Jackie Robinson": the neighbour
    carries an appositive about the writer's own life, and the ballplayer does not.

    Looks after the span for an appositive or relative clause, and before it for a
    possessive introduction ("my neighbour Robinson"). Both sides matter — English
    puts the relation either place — and neither reaches past one clause.
    """
    after = text[end : end + _RELATION_WINDOW].lower()
    before = text[max(0, start - _RELATION_WINDOW) : start].lower()
    if writer_meets(before, after):
        return True

    # After: only an appositive or relative clause counts. A new sentence does
    # not, so the scan stops at terminal punctuation.
    clause = re.split(r"[.!?\n]", after, maxsplit=1)[0]
    for window in (clause, before):
        if any(cue in window for cue in _PROXIMITY_CUES):
            return True
        if any(token in _RELATION_CUES for token in _ANY_TOKEN.findall(window)):
            return True
    return False


#: The relation nouns as a regex alternation, for the *attached-phrase* patterns
#: below. Sorted so the pattern is stable across runs and diffs.
_RELATION_ALTERNATION: str = "|".join(sorted(_RELATION_CUES))

#: The frame's own nouns, never the name it points at: "my aunt, uncle and cousin".
_FRAME_WORDS: frozenset[str] = _RELATION_CUES | frozenset({
    "grandma", "grandpa", "granny", "nana", "abuela", "abuelo", "auntie", "aunt",
    "girls", "boy", "guy", "lady", "doctor", "name", "girlfriend", "wife", "baby", "author",
})

#: Up to two words may sit between the possessive and the relation noun — "my
#: next-door neighbor", "my best friend", "my old soccer coach". Lower-case only,
#: so a capitalised name cannot be swallowed as a modifier.
_MODIFIERS: str = rf"(?:[{_LOWER}][{_LOWER}'’-]*\s+){{0,2}}"

#: "my cousin " immediately before the span. Anchored at the end: the relation
#: phrase has to run right up to the name, which is what makes it name *that*
#: person rather than merely appear in the same sentence. One comma may close the
#: relation noun, because the appositive "My dad, Kevin Hill, is a nurse" is the
#: commonest way a student introduces a relative, and without it every relative
#: who shares a notable person's name shipped unmasked.
_RELATION_ATTACHED_BEFORE = re.compile(
    rf"\b(?:my|our)\s+{_MODIFIERS}(?:{_RELATION_ALTERNATION}),?\s+$"
)

#: The writer coordinated with the name: "me and Jennifer Brady", "Jennifer
#: Brady and I". The writer is in the clause with this person, which is the
#: first-person tie itself rather than a clue about it. Same shape as
#: ``sources._WITH_WRITER_BEFORE`` / ``_WITH_WRITER_AFTER``.
_COORDINATED_BEFORE = re.compile(r"(?<![a-z])(?:me|i) and \Z")
_COORDINATED_AFTER = re.compile(r" and (?:i|me)(?![a-z])")

#: The writer did something to the person, right before the name: "I asked
#: Oviya", "we texted Cathy". Contact verbs only: "I read Lincoln", "I loved Harry
#: Potter" or "I beat Mario" never match, so a book or public figure stays kept.
_CONTACT_VERBS: str = (
    "asked|texted|told|called|messaged|emailed|hugged|invited|thanked"
    "|sat with|talked to|talked with|walked with|hung out with"
)
_WRITER_CONTACTS_BEFORE = re.compile(rf"\b(?:i|we)\s+(?:{_CONTACT_VERBS})\s+$")

#: The person did something to the writer, right after the name: "Cathy texted
#: me", "Ashley sat next to me". Physical or messaging contact only, because a
#: book or a public figure "taught", "showed" or "told" a student things too.
_CONTACT_TO_WRITER: str = "texted|called|messaged|emailed|hugged|pushed|invited|tagged|dared"
_PERSON_CONTACTS_WRITER_AFTER = re.compile(
    rf"^\s+(?:[a-z]+\s+){{0,1}}(?:(?:{_CONTACT_TO_WRITER})\s+(?:me|us)\b"
    rf"|sat\s+(?:next\s+to|beside|by|with)\s+(?:me|us)\b)"
)

#: A peer introduced by role and then name: "a kid in my class named Thomas Hill",
#: "The new kid, James Henry,". The role has to be the writer's own ("in my
#: class") or new to the writer; a bare "a girl named Katniss Everdeen" or "the
#: boy, Tom Sawyer," is how a student retells a book, so it stays kept.
_PEER: str = "kid|student|boy|girl|guy|classmate"
_PEER_INTRODUCED_BEFORE = re.compile(
    rf"\b(?:the|a|an|this|that|one)\s+(?:new\s+(?:{_PEER})"
    rf"|{_MODIFIERS}(?:{_PEER})\s+(?:in|from|at|on)\s+(?:my|our)\s+[a-z]+)"
    rf"(?:\s+(?:named|called)\s+|\s*,\s+|\s*\(\s*)$"
)


#: The sentence names the person outright: "(his name is Trotsky)". Not first
#: person by itself, so it needs the writer's life in the sentence too (see
#: :func:`puts_the_writer_beside_an_uncued_name`); "the boy's father, his name is
#: Atticus" retells a book.
_NAMED_AS_BEFORE = re.compile(
    r"(?<![a-z])(?:his|her|their|my|our)\s+(?:first\s+|full\s+|real\s+)?name\s+(?:is|was)"
    r"\s*[:,-]?\s*\(?\s*$"
)

#: A form field that only ever holds a private person: "Emergency contact:",
#: "mother's name at birth:". A form names nobody famous there.
_PERSON_FIELD_BEFORE = re.compile(
    r"(?<![a-z])(?:emergency\s+contact|name\s+at\s+birth|maiden\s+name)\s*\??\s*:\s*$"
)

#: The same field with the value's first words already read: lowercase splits
#: "emergency contact: julio césar castellanos" into two candidates, so the last
#: one sees the cue only through the earlier ones.
_PERSON_FIELD_VALUE_BEFORE = re.compile(
    r"(?<![a-z])(?:emergency\s+contact|name\s+at\s+birth|maiden\s+name)\s*\??\s*:\s*"
    r"(?:[^\W\d_](?:[^\W\d_]|['’\-])*\s+){1,3}$"
)


def writer_meets(before: str, after: str) -> bool:
    """Whether the lower-cased context puts the writer in contact with this person.

    The attached, first-person shapes :data:`_RELATION_ATTACHED_BEFORE` misses
    because no relation noun is used: the writer acting on the person, the person
    acting on the writer, or a peer introduced by role. Each is attached to the
    name, so it is safe for the strict check as well as the window one.
    """
    return bool(
        _WRITER_CONTACTS_BEFORE.search(before)
        or _PEER_INTRODUCED_BEFORE.search(before)
        or _PERSON_CONTACTS_WRITER_AFTER.match(after)
    )

#: ", my next-door neighbor" immediately after it. The comma is required — an
#: appositive is punctuated and a prepositional phrase is not, and that is the
#: whole difference between "Alice Adams, my neighbor," and "Harry Potter … with
#: my little brother".
_RELATION_ATTACHED_AFTER = re.compile(
    rf"^\s*,\s*(?:who\s+(?:is|was)\s+)?(?:my|our)\s+{_MODIFIERS}"
    rf"(?:{_RELATION_ALTERNATION})\b"
)

#: First-person tokens, for the proximity leg. A proximity phrase says somebody
#: lives nearby; only a first-person pronoun says nearby *to the writer*.
_FIRST_PERSON: frozenset[str] = frozenset({"i", "me", "my", "we", "us", "our"})

#: A title whose own first words are a first-person relation — "My Cousin Vinny",
#: "My Sister Eileen", "My Best Friend Anne Frank". 41 keys in the shipped tier,
#: and they are the most dangerous shape in it: the phrase they occupy is
#: ``kinship-possessive``, the single commonest frame a student names somebody in.
#: The tier match is case-insensitive, so "My cousin Vinny Delgado came over"
#: matched the 1992 film, blocked generation over the whole phrase, and shipped
#: the name. See :func:`title_is_the_writers_own_relation`.
_TITLE_LEADS_WITH_RELATION = re.compile(
    rf"^(?:my|our)\s+{_MODIFIERS}(?:{_RELATION_ALTERNATION})\b"
)


def title_is_the_writers_own_relation(text: str, start: int, end: int) -> bool:
    """Whether a relation-led title span is really the writer naming somebody.

    "My Cousin Vinny is my favorite movie" and "My cousin Vinny Delgado came over
    that summer" fold to the same lookup key, and the tier keeps both. The
    difference is one the writer supplied: a title is title-cased, so its relation
    word carries a capital, and a sentence about a relative does not.

    That is the same evidence the heading rule reads and the same evidence rule 1
    of the capitalisation rules reads — the document's own orthography, not a
    guess about intent. Callers gate this on
    :attr:`CapitalisationHabit.marks_proper_nouns`, because in a document that
    capitalises nothing the absent capital is not testimony about anything. An
    INCONSISTENT writer passes that gate: they put a capital on "Vinny" and left
    "cousin" lower-case, and that is a choice rather than an absence.

    The cost of being wrong is a student who writes "my cousin vinny is my
    favorite movie" losing the film to a placeholder inbound. The cost of the
    other error is a cousin's name reaching a third-party model.
    """
    span = text[start:end]
    if not _TITLE_LEADS_WITH_RELATION.match(span.lower()):
        return False
    # Everything after the leading possessive: "Cousin Vinny" in the title,
    # "cousin Vinny" in the sentence. The relation word is the one that differs.
    tokens = _ANY_TOKEN.findall(span)
    return any(token.islower() for token in tokens[1:3])


def relation_led_title_is_internally_mixed(text: str, start: int, end: int) -> bool:
    """Whether the span alone proves the writer used capitals and skipped one.

    The document-level gate on :func:`title_is_the_writers_own_relation` costs a
    leak on the shortest documents. ``marks_proper_nouns`` needs two capitalised
    names *somewhere else* to be true, and "My cousin Vinny came
    over that summer and never left." has none — the only other capital is
    sentence-initial. So the refusal switched off, the 1992 film kept the span,
    and the cousin's name shipped. Measured, not supposed: adding one unrelated
    name ("the Alvarez family") to the same sentence flips the document tell and
    the same cousin masks correctly. A leak that depends on how much *else* the
    student wrote is a leak.

    What this reads instead is confined to the span, so it needs no document:

        My Cousin Vinny   -- every token capitalised; the film. Already excluded
                             by title_is_the_writers_own_relation.
        My cousin Vinny   -- the name carries a capital and the relation word
                             does not. MIXED: the writer uses capitals, and
                             chose not to put one on "cousin". A relative.
        my cousin vinny   -- nothing carries a capital. Not mixed, and the
                             docstring above applies in full: the absent capital
                             on "cousin" is not testimony about anything, because
                             nothing here is capitalised. Keep the document gate.

    Only the middle row is new. The trailing token is the test rather than "any
    token", because the leading possessive is sentence-initial in every frame
    this shape occurs in, and a sentence-initial capital is orthography, not
    evidence — reading it as evidence is the mistake this whole module is built
    around avoiding.
    """
    span = text[start:end]
    tokens = _ANY_TOKEN.findall(span)
    if len(tokens) < 2:
        return False
    return tokens[-1][:1].isupper() and any(t.islower() for t in tokens[1:3])


#: Words that say an essay is about literature or myth. Closed and hand-written,
#: like :data:`_RELATION_CUES`: "story", "hero", "chapter" and "legendary" are left
#: out because a narrative about a classmate writes them as readily as an essay on
#: a myth does. "god" counts only in lower case, so church ("God") is no cue.
_LITERARY_CUES: frozenset[str] = frozenset({
    "myth", "myths", "mythology", "mythological", "gods", "goddess", "goddesses",
    "deity", "deities", "legend", "legends", "epic", "novel", "novels", "novella",
    "poem", "poems", "poet", "playwright", "author", "authors", "protagonist",
    "antagonist", "character", "characters", "narrator",
})
#: Each cue as written with a possessive too ("the poet's Thor"), so the read stays a
#: set lookup per word; "god" in lower case only. A name's own possessive is no cue.
_LITERARY_CUE_SPELLINGS: frozenset[str] = frozenset(
    cue + ending for cue in _LITERARY_CUES for ending in ("", "'s", "’s", "'", "’")
)
_GOD_SPELLINGS: frozenset[str] = frozenset(
    "god" + ending for ending in ("", "'s", "’s", "'", "’")
)
#: Everyday phrases that spell a cue word without being about literature.
_NOT_A_LITERARY_CUE = re.compile(
    rf"(?<![{_LETTER}])(?:oh,? my god|oh,? god|my god|thank god|thank the gods|god knows"
    r"|swear to god|for god'?s sake|god forbid|god bless"
    r"|(?:great|good|strong|bad|real|nice|such a|what a|of|in|out of) characters?"
    r"|(?:a|the|total|living|absolute|local) legend|legend (?:in|on|at|of our)"
    r"|(?:so|was|is|pretty|really|totally|super|kind of|kinda) epic"
    r"|epic (?:fail|win|day|time|night|game|moment|party)|novel idea)(?![{_LETTER}])",
    re.IGNORECASE,
)
_LITERARY_WORD = re.compile(rf"[{_LETTER}][{_LETTER}'’]*")
_NON_CUE_WORDS: tuple[str, ...] = ("god", "character", "legend", "epic", "novel")


def _may_hold_a_non_cue(text: str) -> bool:
    """False only when :data:`_NOT_A_LITERARY_CUE` cannot match ``text``: its every
    phrase spells one of these words, and dotless ı and dotted İ are the letters an
    IGNORECASE ``i`` matches that ``lower()`` does not turn into one."""
    lowered = text.lower()
    return ("ı" in lowered or "\u0307" in lowered
            or any(word in lowered for word in _NON_CUE_WORDS))


#: How many words may separate a bare literary name from its cue. Measured
#: 2026-12-16 on 599 held-out names: 4 leaks 48 classmates where 8 leaks 86.
DEFAULT_LITERARY_CUE_WINDOW = 4


def check_literary_cue_window(window: float | None) -> int | None:
    """``window`` as a count of words (any finite number, rounded), or ``None`` for all the text."""
    if window is None:
        return None
    return round_setting(
        "literary_cue_window", window, 0, None, "a finite number that rounds to 0 or more, or None"
    )


#: How far up the place hierarchy a first-person birth or origin cue keeps a place.
#: ``state``: countries and US and Canadian first-level divisions (states, DC,
#: territories, provinces); ``country``: countries only; ``none``: nothing. Foreign
#: first-level divisions, counties, parishes, cities and towns always mask: the
#: worldwide division list shares names with US cities (Toledo, Savannah, Yuma).
PLACE_KEEP_LEVELS = ("state", "country", "none")
DEFAULT_PLACE_OF_BIRTH_KEEP = "state"


def check_place_of_birth_keep(level: object) -> str:
    """``level`` folded to one of :data:`PLACE_KEEP_LEVELS`, or raise ``ValueError``."""
    if not isinstance(level, str):
        raise ValueError(
            f"place_of_birth_keep must be a string, one of {', '.join(PLACE_KEEP_LEVELS)}; "
            f"got {type(level).__name__}"
        )
    folded = level.lower()
    if folded not in PLACE_KEEP_LEVELS:
        raise ValueError(
            f"place_of_birth_keep {level!r} is not one of {', '.join(PLACE_KEEP_LEVELS)}"
        )
    return folded


_PLACE_KEEP_SETS: dict[str, frozenset[str]] = {}


def place_keep_names(level: str) -> frozenset[str]:
    """The lexicon keys (lower case, ``_`` between words) a cue keeps at ``level``."""
    if level not in _PLACE_KEEP_SETS:
        countries = lexicon.load(lexicon.PLACE_COUNTRIES)
        _PLACE_KEEP_SETS.update({
            "none": frozenset(),
            "country": countries,
            "state": countries | lexicon.load(lexicon.PLACE_US_CA),
        })
    return _PLACE_KEEP_SETS[level]


def place_keep_key(text: str) -> str:
    """How a place's text is looked up in :func:`place_keep_names`."""
    return text.lower().replace("’", "'").replace(" ", "_")


_LETTER_RE = re.compile(f"[{_LETTER}]")


def literary_reading(text: str, spans: Iterable[tuple[int, int]]) -> str:
    """The writer's ``text`` as :class:`LiteraryEvidence` reads it beside placeholders.

    Each letter inside a span (an identity, email or phone the structured pass
    claimed) is overwritten in place, so the span keeps the words the writer wrote:
    a placeholder can't move a name into or out of the cue window ("The myth of
    Marguerite Delacroix-Whitfield and Thor" stays six words from the cue, not four),
    but no word of it is a cue, a mention or part of a longer name.
    """
    pieces: list[str] = []
    cursor = 0
    for start, end in sorted(spans):
        pieces += [text[cursor:start], _LETTER_RE.sub("x", text[start:end])]
        cursor = end
    pieces.append(text[cursor:])
    return "".join(pieces)


class LiteraryEvidence:
    """Which bare literary-tier names one document vouches for.

    The literary tier keeps "Zeus" and "Gatsby", but the same tokens are real
    classmates' first names (Krishna, Juno, Thor, Min), and in "Yesterday Thor and
    I walked home" nothing but the bare name is there to judge. So a single token
    keeps only on evidence: it also stands inside a title or full name ("The Great
    Gatsby", "Jay Gatsby"), or a word from :data:`_LITERARY_CUES` is within
    ``window`` words of one of its mentions (anywhere, when ``window`` is ``None``).
    A cue's possessive counts ("the poet's Thor"); a name's own possessive is no
    cue: "Thor's mom and Krishna" would vouch for both.

    The text is read once, on the first question, and each name answered once, so
    a long essay costs its length rather than its square.
    """

    def __init__(
        self, text: str, notability_tier: NotabilityTierOracle,
        window: int | None = DEFAULT_LITERARY_CUE_WINDOW,
    ) -> None:
        self._text = text
        self._tier = notability_tier
        self._window = check_literary_cue_window(window)
        self._answers: dict[str, bool] = {}
        self._words: list[tuple[int, int]] | None = None
        self._lowered: list[str] = []
        self._cues: list[int] = []

    def vouches_for(self, name: str) -> bool:
        """Whether a bare ``name`` should keep in this document."""
        key = without_possessive(name.lower())
        if key not in self._answers:
            self._answers[key] = self._decide(key)
        return self._answers[key]

    def _read(self) -> list[tuple[int, int]]:
        # Blanked, not cut, so every offset still points into the writer's text.
        text = self._text
        if _may_hold_a_non_cue(text):
            text = _NOT_A_LITERARY_CUE.sub(lambda m: " " * len(m.group(0)), text)
        # Whole-list passes, not a loop per word: every essay with a bare literary name runs it.
        found = _LITERARY_WORD.findall(text)
        self._lowered = lowered = [word.lower() for word in found]
        self._cues = [i for i, word in enumerate(lowered)
                      if word in _LITERARY_CUE_SPELLINGS or found[i] in _GOD_SPELLINGS]
        return [match.span() for match in _LITERARY_WORD.finditer(text)]

    def _mentions(self, key: str) -> list[int]:
        # Only these five spellings can lose a possessive and leave `key`.
        spellings = {key, key + "'s", key + "’s", key + "'", key + "’"}
        return [i for i, word in enumerate(self._lowered)
                if word in spellings and without_possessive(word) == key]

    def _decide(self, key: str) -> bool:
        if self._words is None:
            self._words = self._read()
        if self._window is None and self._cues:
            return True
        return any(
            self._cue_near(i) or self._inside_a_longer_name(i, self._words)
            for i in self._mentions(key)
        )

    def _cue_near(self, i: int) -> bool:
        if self._window is None:
            return False
        at = bisect.bisect_left(self._cues, i - self._window)
        return at < len(self._cues) and self._cues[at] <= i + self._window

    def _inside_a_longer_name(self, i: int, words: list[tuple[int, int]]) -> bool:
        for lo in range(max(0, i - 4), i + 1):
            for hi in range(max(i, lo + 1), min(len(words), lo + 5)):
                span = self._text[words[lo][0]: words[hi][1]]
                if self._tier(span) in ("title", "full_name"):
                    return True
        return False


#: Words that put a person in the public record — what they made, did or are
#: known for, or where a student meets them (class, a book, a screen). A
#: ``full_name``-tier notable keeps only with one of these in its sentence: on the
#: held-out draws 96% of whole-name leaks were that tier, a classmate or relative
#: who shares a famous name ("Taylor Swift lives two doors down from me"), and the
#: sentence that writes about the famous one almost always says why they are known.
#: Plain ASCII, matched on the lower-cased sentence, so every port reads it alike.
_PUBLIC_CUE = re.compile(
    r"(?<![a-z])(?:"
    r"(?:learned|learning|read|reading|heard|wrote|writing|report|reports|article"
    r"|essay|(?:research|school|term|history) +paper|documentary|movie|film|book|video)"
    r" +(?:about|on)"
    r"|according +to|once +said|famously|quoted?|quotes|known +for|author|novel"
    r"|poem|poet|history|historical|historian|president|king|queen|emperor|famous"
    r"|celebrity|documentary|movie|film|actor|actress|singer|songs?|album|rapper"
    r"|comedian|concert|diary"
    r"|nba|nfl|mlb|olympics?|championships?|scientist|invented|inventor|discovered"
    r"|theory|textbook|chapter|biography|speech|war|century|painting|painted|artist"
    r"|composer|civil +rights|senator|governor|congress|elected|election|news"
    r"|youtube|nobel|award|museum|statue|hero|legend|studied|studying"
    r")(?![a-z])"
    # A year dates the sentence to history: "broke the color line in 1947".
    r"|(?<![0-9])(?:1[0-9]|20)[0-9]{2}s?(?![0-9])"
)

#: The name read or cited as a source: "I read Toni Morrison the way…", "As
#: Malcolm Gladwell argues, …". Checked on the text either side of the name.
_READ_BEFORE = re.compile(r"(?<![a-z])(?:i|we|you) +(?:read|reread|quote|cite) +\Z")
#: An author named after the work: "we read Of Mice and Men by John Steinbeck".
_READ_BY = re.compile(r"(?<![a-z])(?:read|reading|reread)(?![a-z]).* by +\Z")
#: One encounter is the public figure's mark, not a contact's: "I met Barack
#: Obama once", "we got to see Simone Biles in person".
_MET_BEFORE = re.compile(r"(?<![a-z])(?:met|meet|see|saw|seen) +\Z")
_MET_ONCE = re.compile(r"^ +(?:once|one +time|in +person)(?![a-z])")
_CITED_AS = re.compile(r"(?:^|,) *as +\Z")
_CITED_VERB = re.compile(
    r"^(?:'s)? +(?:argues|argued|writes|wrote|says|said|puts +it|notes|noted"
    r"|explains|explained|observes|observed|claims|claimed)(?![a-z])"
)


#: A school day or the family's own words for itself, which put the writer's life
#: in a sentence as surely as "I" does: "At the science fair, Mark Jackson beat
#: everyone", "Grandma Ann Young turned ninety". Informal kin words only: a
#: biography says "his mother" and "her brother" too. A public cue still outranks
#: it. School words that public stories use too are left out: bus (Rosa Parks),
#: lunch counter, camp, class (working class), coach, practice, gym, grade.
_WRITERS_LIFE = re.compile(
    r"(?<![a-z])(?:science +fair|spelling +bee|classmates?"
    r"|homeroom|recess|cafeteria|tryouts|field +trip|sleepover"
    r"|playground|locker|homework"
    r"|mom|moms|mommy|dad|dads|daddy|grandma|grandpa|granny|nana|abuela|abuelo"
    r"|uncle|aunt|auntie|cousin|cousins|stepmom|stepdad|stepbrother|stepsister)(?![a-z])"
)


def _sentence_around(text: str, start: int, end: int) -> tuple[str, str]:
    """The lower-cased text of the name's sentence either side of it."""
    left = re.split(r"[.!?\n]", text[max(0, start - _RELATION_WINDOW):start])[-1].lower()
    right = re.split(r"[.!?\n]", text[end:end + _RELATION_WINDOW], maxsplit=1)[0].lower()
    return left, right


def puts_the_writer_beside_an_uncued_name(text: str, start: int, end: int) -> bool:
    """Whether the name's sentence has the writer's life in it and no sign the name is public.

    This is when a ``full_name``-tier notable is masked: such a sentence is about
    someone in the writer's life who shares a famous name. A sentence with neither
    the writer nor a public cue ("Rosa Parks did not plan to be the story") gives
    no reason to doubt the famous reading, and keeps it.
    """
    left, right = _sentence_around(text, start, end)
    sentence = left + " " + right
    return bool(
        (
            any(token in _FIRST_PERSON for token in _ANY_TOKEN.findall(sentence))
            or _WRITERS_LIFE.search(sentence)
        )
        and not has_public_cue(text, start, end)
    )


#: The writer read or toured it: "My cousin and I read Austen", "we visited Jordan".
_READ_OR_VISITED = re.compile(
    r"(?<![a-z])(?:i|we) +(?:(?:also|once|then|just|have|had) +)?"
    r"(?:read|reread|visited|toured)(?![a-z])"
)


#: The words before a place that make it a place, not a person who shares its name:
#: "my cousin lives in Georgia", "my mom moved to Jordan", "my aunt is from Virginia".
_WHERE_BEFORE = re.compile(
    r"(?<![a-z])(?:in|through|across"
    r"|(?:(?:mov|driv|com)(?:e|es|ing)|moved|drove|came|go|goes|going|went|fly|flies|flying"
    r"|flew|trips?|travel(?:s|ed|ing)?|back) +(?:to|from)"
    r"|(?:is|are|was|were|family|relatives) +from) +\Z"
)


#: A relative's settled praise of a famous person: "My dad says Lincoln was good."
#: Present "says" and a past "was" that ends the sentence: "said he was good today" is
#: about a child.
_RELATIVE_SAYS = re.compile(
    r"(?<![a-z])(?:my|our) +(?:mom|mommy|dad|daddy|grandma|grandpa|granny|nana|abuela|abuelo"
    r"|uncle|aunt|auntie|cousin|stepmom|stepdad|stepbrother|stepsister)"
    r"(?: +always)? +(?:says|thinks|believes)(?: +that)? +\Z"
)
_WAS_PRAISED = re.compile(
    r"^ +was +(?:(?:a|an|the|one +of +the|so|very|really) +)*"
    r"(?:(?:good|great|brave|wise|honest|important|famous|best|greatest)"
    r"(?: +(?:man|woman|person|people|presidents?|leaders?|writers?|scientist))?"
    r"|hero|genius|legend) *\Z"
)


def is_a_relatives_praise(text: str, start: int, end: int) -> bool:
    """Whether the name's sentence is only a relative's praise: "My dad says X was good"."""
    left, right = _sentence_around(text, start, end)
    return bool(_RELATIVE_SAYS.search(left) and _WAS_PRAISED.match(right))


def puts_a_short_name_in_the_writers_life(
    text: str, start: int, end: int, *, place: bool = False,
) -> bool:
    """Whether a one-word famous name sits in a sentence about the writer's home or school.

    A ``place`` also needs to be used as a person: "my cousin lives in Georgia" keeps.

    Stricter than :func:`puts_the_writer_beside_an_uncued_name`: "I" alone is not
    enough, because "I admire Gandhi" is what an essay about Gandhi says.
    """
    left, right = _sentence_around(text, start, end)
    return bool(
        _WRITERS_LIFE.search(left + " " + right)
        and not _READ_OR_VISITED.search(left)
        and not _READ_OR_VISITED.search(right)
        and not (place and _WHERE_BEFORE.search(left))
        and not has_public_cue(text, start, end)
    )


def has_public_cue(text: str, start: int, end: int) -> bool:
    """Whether the name's own sentence, the name excluded, says it is a public one."""
    left, right = _sentence_around(text, start, end)
    if _PUBLIC_CUE.search(left) or _PUBLIC_CUE.search(right):
        return True
    if _READ_BEFORE.search(left) or _READ_BY.search(left):
        return True
    if _MET_BEFORE.search(left) and _MET_ONCE.match(right):
        return True
    return bool(_CITED_AS.search(left) and _CITED_VERB.match(right))


#: More first-person contact shapes around a name, beyond the relation noun and
#: the contact verb: a superlative "the funniest kid I know is", "my buddy", "in
#: my class,", "me and", "partners with" before it; "is my", "lives two doors
#: down", "lets me" after it. "X is my favorite/hero/idol/role model/inspiration"
#: is admiration, not contact, and stays out — "My Cousin Vinny is my favorite
#: movie" too.
_PEOPLE = r"(?:person|people|kid|kids|friend|girl|boy|guy|player|student|teacher|man|woman|lady)"
_MORE_BEFORE = re.compile(
    r"(?:(?<![a-z])the +(?:[a-z]+est|most +[a-z]+|best|worst) +" + _PEOPLE
    + r" +(?:i +(?:know|knew|have +ever +met|ever +met)|in +my +[a-z]+|at +my +[a-z]+)"
    r" +(?:is|was) +"
    r"|(?<![a-z])(?:my|our) +(?:buddy|pal|bff|bestie|partner|teammate|lab +partner) +"
    r"|(?<![a-z])(?:in|from) +my +(?:class|grade|school|neighborhood|street|team|church),? +"
    r"|(?<![a-z])me +and +|(?<![a-z])partners? +with +)\Z"
)
_MORE_AFTER = re.compile(
    r"^(?:'s)? +(?:is|was) +(?:my|our) +"
    r"(?!(?:all[ -]+time +)?(?:favou?rite|hero|idol|role +model|inspiration)(?![a-z]))"
    r"|^ +(?:is|was) +the +(?:[a-z]+est|best|worst|most +[a-z]+) +" + _PEOPLE
    + r" +(?:in|at|i)(?![a-z])"
    r"|^ +(?:lives|lived) +(?:next +door|down +the +street|across +the +street"
    r"|near +(?:me|us)|by +(?:me|us)|on +my +street|[a-z]+ +doors? +down)"
    r"|^ +(?:always +|sometimes +|never +)?(?:lets|let|lent|lends|gave|gives|drove"
    r"|drives|picked|picks|beat|beats) +(?:me|us)(?![a-z])"
)


def more_contact_frames(before: str, after: str) -> bool:
    """Whether a superlative, buddy, classmate or neighbour frame ties the name to the writer.

    ``before`` and ``after`` are the lower-cased text either side of the name.
    """
    return bool(_MORE_BEFORE.search(before) or _MORE_AFTER.match(after))


def names_someone_the_writer_knows(text: str, start: int, end: int) -> bool:
    """Whether a first-person relation is syntactically attached to this name.

    The strict sibling of :func:`names_someone_in_the_writers_life`, and strict
    for a measured reason. That function scans a window for any relation cue,
    which is right for a bare surname the document itself established — but
    applied to the title tier it refuses six of the seven curriculum characters
    it must keep, because characters are *described by* their relations: Atticus
    Finch is a father, Peter Parker lives with his aunt, Tom Sawyer talks his
    friends into whitewashing a fence. A relation noun in the window is therefore
    no evidence at all about a work title.

    Two things separate "My neighbor Alice Adams" from those. The relation is
    **first-person** — the writer's own — and it is **attached** to the name,
    either immediately before it or inside the appositive immediately after it.
    Both are required. First person alone keeps "I read Harry Potter with my
    little brother"; attachment alone keeps "Atticus Finch, a father who…".

    The error costs are asymmetric and that is what makes the rule affordable at
    all: a title hit overridden wrongly over-redacts a book the student wrote
    about, which the inbound placeholder absorbs; a title hit honoured wrongly
    ships a classmate's name to a third-party model.
    """
    before = text[max(0, start - _RELATION_WINDOW) : start].lower()
    after = text[end : end + _RELATION_WINDOW].lower()
    if _RELATION_ATTACHED_BEFORE.search(before):
        return True
    if _RELATION_ATTACHED_AFTER.match(after):
        return True
    if writer_meets(before, after):
        return True
    if _COORDINATED_BEFORE.search(before) or _COORDINATED_AFTER.match(after):
        return True
    if more_contact_frames(before, after):
        return True
    # An identity frame outranks fame: the sentence says who this person is to the writer.
    if _PERSON_FIELD_BEFORE.search(before):
        return True
    if _NAMED_AS_BEFORE.search(before) and puts_the_writer_beside_an_uncued_name(
        text, start, end
    ):
        return True
    # The relation expressed as distance — "Alice Adams, who lives two doors down
    # from us". Same attachment requirement (the clause is the appositive that
    # follows the name), plus a first-person pronoun, because "two doors down"
    # on its own says nothing about whose street it is.
    if _ws.strip(after).startswith(","):
        clause = re.split(r"[.!?\n]", after, maxsplit=1)[0]
        if any(cue in clause for cue in _PROXIMITY_CUES) and any(
            token in _FIRST_PERSON for token in _ANY_TOKEN.findall(clause)
        ):
            return True
    return False


def corroborated_surnames(
    candidates: list[Candidate],
    notable: NotabilityOracle,
    keep: frozenset[str] = frozenset(),
    tier: NotabilityTierOracle | None = None,
    refuse: Callable[[Candidate], bool] | None = None,
) -> frozenset[str]:
    """Surnames this document has already established belong to a public figure.

    The observation is narrow and it is free: if a document writes "Richard
    Wright" somewhere, and the gazetteer keeps "Richard Wright", then a bare
    "Wright" elsewhere in *that document* is that person. Literary-analysis
    convention makes this the dominant shape of the problem — a student names the
    author once and writes the surname for the rest of the essay. On the 27
    un-scrubbed student essays the shipped arm masked "Wright" or "Wright's" 27
    times in a single document that also contained "Richard Wright's".

    Why this rather than moving the short tier's thresholds: a famous person with
    a common surname cannot clear ``SHORT_MIN_SITELINKS`` and
    ``SHORT_MAX_US_SURNAME_POPULATION`` at once, by construction, and relaxing
    either one keeps "Robinson" for every document in the corpus. This keeps it
    only where the document itself supplied the first name, which is per-document
    evidence rather than a global bet, and it moves no threshold and changes no
    asset.

    What it deliberately cannot do: corroborate from a name the gazetteer does
    *not* keep. A student's own "Terrence Okonkwo" establishes nothing, so bare
    "Okonkwo" still redacts. The residual risk is amplification of an existing
    full-tier false positive — if some obscure footballer makes "Jose Rodriguez"
    keep, bare "Rodriguez" in that document now keeps too — which is scored as a
    fixture frame (``private-surname-shadowed-by-a-notable-one``) rather than
    left as a caveat.

    Args:
        tier: Restricts corroboration to human full names — see
            :data:`CORROBORATING_TIER`. Strongly recommended: without it a kept
            *place* can license a surname, which is a measured defect and not a
            hypothetical one. Absent, landmark-shaped names are excluded as a
            partial substitute and the rest of the place tier is not.
    """
    out: set[str] = set()
    lowered_keep = {k.lower() for k in keep}
    for candidate in candidates:
        name = candidate.text
        if len(_ws.split(name)) < 2:
            continue
        if name.lower() in lowered_keep:
            # A name the assignment prompt supplied. Topical by construction, and
            # the prompt naming "Richard Wright" is the same evidence as the essay
            # naming him — arguably better, since it is not the student's writing.
            pass
        elif tier is not None:
            # `notable` and `refuse` too: a full name the fame dial or a namesake
            # sentence masks must not vouch for its bare surname elsewhere.
            if tier(name) != CORROBORATING_TIER or not notable(name) or (
                    refuse is not None and refuse(candidate)):
                continue
        elif not notable(name) or is_public_landmark(name):
            continue
        out.update(surname_forms(name))
    return frozenset(out)


_SOURCE_KINDS = frozenset({"NAME", "ORGANIZATION", "LOCATION"})


def source_name(source: object) -> str:
    """How an error names a candidate source: its qualified name, else its type."""
    return getattr(source, "__qualname__", None) or type(source).__name__


def check_contributions(
    text: str, contributed: Iterable[Candidate], source: object = None,
) -> list[Candidate]:
    """``contributed`` as a list, after checking every span against ``text``.

    A span whose offsets do not hold its text is a provider bug and raises rather
    than masking the wrong characters, and so does a kind outside
    NAME/ORGANIZATION/LOCATION, which no category setting governs. Every error
    names ``source`` (the callable that returned ``contributed``).
    """
    name = f"candidate source {source_name(source)}" if source is not None else "candidate source"
    try:
        items = iter(contributed)
    except TypeError:
        raise TypeError(f"{name} returned {type(contributed).__name__}; "
                        f"expected an iterable of Candidate") from None
    valid: list[Candidate] = []
    for c in items:
        if not isinstance(c, Candidate):
            raise TypeError(f"{name} yielded {c!r}; expected a Candidate")
        if c.kind not in _SOURCE_KINDS:
            raise ValueError(f"{name} span {c!r} has kind {c.kind!r}; "
                             f"expected one of {sorted(_SOURCE_KINDS)}")
        if not (0 <= c.start < c.end <= len(text)) or text[c.start:c.end] != c.text:
            raise ValueError(f"{name} span {c!r} does not match the text")
        valid.append(c)
    return valid


def join_candidates(
    text: str, found: list[Candidate], contributed: Iterable[Candidate],
    source: object = None,
) -> list[Candidate]:
    """``found`` plus each contributed candidate that overlaps none kept so far, by start.

    Contributions are considered widest first, then leftmost, then by kind.
    ``found`` comes back unchanged when nothing is added. ``found`` wins every
    overlap, and so does a wider (then leftmost) contribution. Contributions are
    checked as :func:`check_contributions` checks them.

    :func:`candidates_to_mask` joins only after every filter has run, so ``found``
    there is the native spans that survived: a native span a keep filter drops
    blocks no source span here, though :func:`candidates_to_mask` has already
    dropped any source span lying wholly inside a kept one.
    """
    valid = check_contributions(text, contributed, source)
    joined = list(found)
    # Widest first, then leftmost, so the order a source returns spans in never
    # decides which of two overlapping contributions survives.
    added = False
    for c in sorted(valid, key=lambda c: (c.start - c.end, c.start, c.kind)):
        if not any(c.start < j.end and j.start < c.end for j in joined):
            joined.append(c)
            added = True
    return sorted(joined, key=lambda c: c.start) if added else list(found)


def candidates_to_mask(
    text: str,
    *,
    notable: NotabilityOracle | None = None,
    keep: frozenset[str] = frozenset(),
    given_name: GivenNameOracle | None = None,
    given_name_corroboration: GivenNameOracle | None = None,
    title: TitleOracle | None = None,
    title_prefix: TitleOracle | None = None,
    settlement: SettlementOracle | None = None,
    corroborate: bool = True,
    notability_tier: NotabilityTierOracle | None = None,
    relation_refusal: bool = True,
    title_relation_refusal: bool = True,
    literary_cue_window: int | None = DEFAULT_LITERARY_CUE_WINDOW,
    sources: SourceAllowlist | None = None,
    headings_are_orthographic: bool = True,
    mid_sentence_corroboration: bool = True,
    skip_kinds: frozenset[str] = frozenset(),
    candidate_source: CandidateSource | None = None,
    literary_text: str | None = None,
    place_of_birth_keep: str = DEFAULT_PLACE_OF_BIRTH_KEEP,
    full_name_min_sitelinks: int = _fame.DEFAULT_FULL_NAME_MIN_SITELINKS,
) -> list[Candidate]:
    """The candidates :func:`mask_candidates` would mask, right to left.

    Reads ``text`` and never rewrites it, so a caller can resolve these spans
    against other detectors' before rendering once. Arguments are as for
    :func:`mask_candidates`, plus ``skip_kinds``: kinds whose detector is
    switched off, dropped before overlaps resolve so a name inside a skipped
    organisation still masks. ``candidate_source`` contributes spans that face
    every filter native's do; overlaps resolve after the filters, so a source span
    loses to a native span that is itself masked (:func:`join_candidates`), and is
    dropped when it lies wholly inside a native span the keep list, the
    document's sources, the landmark/settlement table, the notability filter or
    surname corroboration kept. A span reaching past that
    kept span still masks, and a span ``skip_kinds`` dropped absorbs nothing.
    ``literary_text`` is the text a bare literary name's cue distance is counted
    on, when ``text`` has placeholders in it (see :func:`literary_reading`); it
    defaults to ``text``. ``place_of_birth_keep`` is how far up the hierarchy a
    first-person birth or origin cue keeps a place (see :data:`PLACE_KEEP_LEVELS`).
    ``full_name_min_sitelinks`` is the fame dial: a ``full_name``-tier name whose
    human has fewer Wikidata sitelinks is not notable (see :mod:`vicary.fame`);
    10, the default, is the tier as shipped.
    """
    literary_cue_window = check_literary_cue_window(literary_cue_window)
    place_of_birth_keep = check_place_of_birth_keep(place_of_birth_keep)
    if notable is not None and notability_tier is not None:
        notable = _fame.dialled(notable, notability_tier, full_name_min_sitelinks)
    else:
        _fame.check_full_name_min_sitelinks(full_name_min_sitelinks)
    lowered_keep = {k.lower() for k in keep}
    candidates = find_candidates(
        text, given_name=given_name,
        given_name_corroboration=given_name_corroboration,
        title=title, title_prefix=title_prefix,
        settlement=settlement,
        headings_are_orthographic=headings_are_orthographic,
        title_relation_refusal=title_relation_refusal,
        mid_sentence_corroboration=mid_sentence_corroboration,
    )
    from_sources = DocumentSources(sources, text) if sources is not None else None

    def stays_readable(name: str) -> bool:
        return (" ".join(_surname_tokens(name)) in lowered_keep
                or (from_sources is not None and from_sources.keeps(name))
                or (notable is not None and notable(name)))

    candidates = [without_an_everyday_ending(text, c, stays_readable, given_name, settlement)
                  for c in candidates]
    contributed: list[Candidate] = []
    if candidate_source is not None:
        contributed = check_contributions(text, candidate_source(text), candidate_source)
        candidates = candidates + contributed
    # By identity: a source span can equal a native one and must still lose to it.
    from_source = {id(c) for c in contributed}
    # A full name the document cues as public once is the public one everywhere in it:
    # "a research paper on Walt Disney" vouches for "Walt Disney died before…".
    # Read a spelling at a time, only for the names ``uncued_namesake`` is asked about.
    cue_pool = candidates
    mentions: dict[str, list[Candidate]] = {}

    def mentions_of(key: str) -> list[Candidate]:
        if not mentions:
            for c in cue_pool:
                mentions.setdefault(" ".join(_surname_tokens(c.text)), []).append(c)
        return mentions.get(key, [])

    public_cue_memo: dict[str, bool] = {}

    def publicly_cued(name: str) -> bool:
        key = " ".join(_surname_tokens(name))
        if key not in public_cue_memo:
            public_cue_memo[key] = any(has_public_cue(text, c.start, c.end)
                                       for c in mentions_of(key))
        return public_cue_memo[key]

    # One mention beside the writer masks them all: a name left readable once hides nobody.
    namesake_memo: dict[str, bool] = {}

    def uncued_namesake(c: Candidate) -> bool:
        key = " ".join(_surname_tokens(c.text))
        if key not in namesake_memo:
            namesake_memo[key] = not publicly_cued(c.text) and any(
                puts_the_writer_beside_an_uncued_name(text, other.start, other.end)
                for other in mentions_of(key))
        return namesake_memo[key]

    landmark_memo: dict[str, bool] = {}

    def landmark_person(name: str) -> bool:
        key = " ".join(_surname_tokens(name))
        if key not in landmark_memo:
            landmark_memo[key] = landmark_shaped_person(
                text, name, mentions_of(key), given_name, lambda w: bool(
                (notable is not None and notable(w)) or (settlement is not None and settlement(w))
            ))
        return landmark_memo[key]

    established: frozenset[str] = frozenset()
    if corroborate and notable is not None:
        established = corroborated_surnames(
            candidates, notable, keep, tier=notability_tier, refuse=uncued_namesake,
        )
    # Built on the writer's text, before any of it is masked.
    literary = (
        LiteraryEvidence(
            text if literary_text is None else literary_text,
            notability_tier, literary_cue_window,
        )
        if notability_tier is not None else None
    )
    masked: list[Candidate] = []
    # Native spans the keep list, the document's sources, the landmark/settlement
    # table, notability or surname corroboration kept; a source span wholly inside
    # one is a fragment of a kept name and is dropped.
    absorbing: list[Candidate] = []
    # Right to left: the order mask_candidates mints in.
    for candidate in sorted(candidates, key=lambda c: c.start, reverse=True):
        name = candidate.text
        native_span = id(candidate) not in from_source
        # The possessive folds into the keep, for the same reason it folds into
        # corroboration: literary analysis writes "Wright's" far more often than
        # "Wright", and a keep list that only matched the citation form would miss
        # the shape students actually use. On the Stage-5 corpus "Narciso's" was a
        # *separate* over-fire span from "Narciso", surviving the keep that had
        # already rescued its bare neighbour two sentences earlier.
        if (name.lower() in lowered_keep
                or " ".join(_surname_tokens(name)) in lowered_keep):
            if native_span:
                absorbing.append(candidate)
            continue
        if from_sources is not None and from_sources.keeps(name):
            if native_span:
                absorbing.append(candidate)
            continue
        # The table decides keep-or-mask, and it is the only thing that does.
        # Before 2026-08-11 this line was a bare `is_public_landmark(name)`, which
        # kept a span on a word ending alone and so kept 383 real settlements —
        # a student's hometown leaked whenever it was named after a park, lake,
        # valley or falls. The settlement tier now outranks the suffix; see
        # :data:`_PRECEDENCE` for why that row sits where it does.
        row = _resolve(classify_tags(_ws.split(name), settlement))
        if not row.mask and not (row.tag == LANDMARK and landmark_person(name)):
            if native_span:
                absorbing.append(candidate)
            continue
        if notable is not None and notable(name):
            # A bare literary token keeps only where the document vouches for it.
            uncued_literary = (
                literary is not None
                and notability_tier is not None
                and " " not in name
                and notability_tier(name) == "literary"
                and not literary.vouches_for(name)
            )
            # ...unless a work title is standing in for a person the writer
            # knows. "Alice Adams" is a 1921 novel and also 589 real people's
            # names in this tier alone; no threshold separates them from the
            # curriculum (Atticus Finch sits BELOW the hole in sitelinks), so the
            # separation has to come from the sentence.
            # A full_name-tier notable in a sentence about the writer keeps only
            # where the sentence says it is a public one; otherwise it is masked
            # as the namesake it usually is.
            uncued_full = (
                notability_tier is not None
                and notability_tier(name) == "full_name"
                and uncued_namesake(candidate)
            )
            # A one-word famous name or given-name place beside the writer's family or
            # school day is a namesake too, unless the keep list holds its full name.
            # A relative's praise keeps, unless the name is someone in the writer's life elsewhere.
            uncued_short = (
                notability_tier is not None
                and " " not in name
                and (
                    (tier := notability_tier(name)) == "iconic_short"
                    or (tier == "place" and given_name is not None and given_name(name))
                )
                and puts_a_short_name_in_the_writers_life(
                    text, candidate.start, candidate.end, place=tier == "place",
                )
                # As typed only: "Lincoln's speech" says nothing about a friend called Lincoln.
                and not any(has_public_cue(text, c.start, c.end)
                            for c in mentions_of(" ".join(_surname_tokens(name)))
                            if c.text.lower() == name.lower())
                and not any(k.split()[-1:] == [name.lower()] for k in lowered_keep)
                and not (
                    tier == "iconic_short"
                    and is_a_relatives_praise(text, candidate.start, candidate.end)
                    and not any(
                        puts_a_short_name_in_the_writers_life(text, c.start, c.end)
                        and not is_a_relatives_praise(text, c.start, c.end)
                        for c in cue_pool if c.text.lower() == name.lower()
                    )
                )
            )
            if not uncued_literary and not uncued_full and not uncued_short and not (
                title_relation_refusal
                and notability_tier is not None
                and notability_tier(name) in OVERRIDABLE_TIERS
                and names_someone_the_writer_knows(
                    text, candidate.start, candidate.end
                )
            ):
                if native_span:
                    absorbing.append(candidate)
                continue
        # Only the bare form corroborates. "Coach Wright" and "Priya Wright" stay
        # masked even where "Wright" is established — the whole-candidate rule
        # that keeps "Priya Lincoln" out of the short tier applies here too.
        if established and _bare_surname_key(name) in established:
            # ...unless the local context says this one is someone in the
            # writer's life who happens to share the surname. Corroboration is a
            # document-level inference and this is the sentence-level exception to
            # it; without it a neighbour named Robinson is protected by Jackie
            # Robinson's fame.
            if not (relation_refusal and names_someone_in_the_writers_life(
                text, candidate.start, candidate.end
            )):
                if native_span:
                    absorbing.append(candidate)
                continue
        if candidate.kind in skip_kinds:
            continue
        masked.append(candidate)
    if "NAME" not in skip_kinds:
        masked.extend(
            c for c in cued_surnames(text)
            if c.text.lower() not in lowered_keep
        )
        masked.extend(labelled_names(text))
    if "LOCATION" not in skip_kinds:
        kept_places = place_keep_names(place_of_birth_keep)
        cued = [c for c in cued_places(text) if c.text.lower() not in lowered_keep]
        # A place the level keeps stays as written, whatever else read it as a name
        # ("China" is also a given name): its inner candidates are dropped too.
        kept_spans = [c for c in cued if place_keep_key(c.text) in kept_places
                      and not _place_reads_as_a_city(text, c)]
        masked = [c for c in masked
                  if not any(k.start <= c.start and c.end <= k.end for k in kept_spans)]
        absorbing.extend(kept_spans)
        masked.extend(c for c in cued if c not in kept_spans)

    # A list member keeps on what keeps a bare name: the keep list, the sources, a vouched
    # literary name.
    def list_keeps(name: str) -> bool:
        return (
            name.lower() in lowered_keep
            or (from_sources is not None and from_sources.keeps(name))
            or (literary is not None and notability_tier is not None
                and notability_tier(name) == "literary" and literary.vouches_for(name))
        )

    def with_list_members(joined: list[Candidate]) -> list[Candidate]:
        if "NAME" in skip_kinds:
            return joined
        added = coordinated_list_members(
            text, joined, candidates, settlement=settlement, keeps=list_keeps,
        )
        added += inverted_name_halves(
            text, joined + added, candidates, settlement=settlement,
            given_name=given_name, notable=notable, keeps=list_keeps,
        )
        return sorted(joined + added, key=lambda c: c.start, reverse=True)

    if not from_source:
        return with_list_members(_widest_first(masked))
    native = _widest_first([c for c in masked if id(c) not in from_source])
    # A kept name absorbs its fragments: a source that split "John Steinbeck" must
    # not mask "John" where native kept the whole name. A span reaching past the
    # kept one still masks, and a span skip_kinds dropped absorbs nothing.
    contributed_masked = [
        c for c in masked
        if id(c) in from_source
        and not any(k.start <= c.start and c.end <= k.end for k in absorbing)
    ]
    return with_list_members(join_candidates(text, native, contributed_masked))


#: What separates the members of a coordinated list: a comma or semicolon, either with a
#: conjunction, or a conjunction alone ("Maya, Jordan, and Ines", "Maya; Jordan & Ines").
_LIST_SEPARATOR = re.compile(r"[,;] *(?:(?:and|or|&) +)?| +(?:and|or|&) +", re.IGNORECASE)
#: Where a list stops: a sentence end, a line, or a clause mark ("Teammates: Maya, ...").
_LIST_CLAUSE = re.compile(r"[^.!?\n:;()\[\]\"“”]+")
#: The same, read across semicolons, for a list a semicolon separates.
_LIST_SEMICOLON_CLAUSE = re.compile(r"[^.!?\n:()\[\]\"“”]+")
_LIST_TOKEN = re.compile(r"[" + _LETTER + r"][" + _LETTER + r"'’-]*")
#: The longest member a list rule reads as one name ("Maria de la Cruz" is four).
_LIST_MEMBER_MAX_TOKENS = 4
_LIST_CAPITAL = re.compile(r"[" + _UPPER + r"]")
#: The pronoun "I" (and "I'm"): a writer who capitalises nothing else still writes it.
_LIST_PRONOUN_I = re.compile(r"(?<![" + _LETTER + r"'’-])I(?![" + _LETTER + r"])")


def _list_name_shaped(token: str, lower_clause: bool) -> bool:
    """Whether ``token`` can be part of a person's name in a list: capitalised, or, where
    the writer does not capitalise at all, a word that is neither a stop word nor common."""
    folded = _fold(token)
    if folded in _stop_words():
        return False
    if _LIST_CAPITAL.match(token):
        return True
    return lower_clause and folded not in _COMMON_LOWER_CASE


def coordinated_list_members(
    text: str,
    masked: list[Candidate],
    candidates: list[Candidate],
    *,
    settlement: SettlementOracle | None = None,
    keeps=lambda name: False,
) -> list[Candidate]:
    """The other members of a list one of whose members is masked as a person.

    "Teammates: Maya, Jordan, and Maria Martinez" names three people the writer knows;
    once Maya is masked, the fame keep on "Maria Martinez" and the place keep on
    "Jordan" say nothing about them. A list is three or more members joined by commas
    and ending in "and", "or" or "&", inside one clause. A seed is a masked ``NAME``
    the settlement table does not read as a place, so "Paris, Rome, and Jordan" does
    not spread from a city masked as a name. In written-with-capitals text a member is
    masked only where a generator already proposed a name in it; in a clause with no
    capitals a member of name-shaped words is proposed outright ("harshil wason"). The
    keep list, the document's sources and a vouched literary name still keep.

    Commas are read first, inside semicolons; a second pass reads across them, for
    "Maya; Jordan and Ines". It only adds, so a semicolon that joins two sentences
    never costs the comma list on either side of it.
    """
    if not masked or ("," not in text and ";" not in text):
        return []
    seeds = [
        c for c in masked
        if c.kind == "NAME" and not (settlement is not None and settlement(c.text))
    ]
    if not seeds:
        return []
    added: list[Candidate] = []
    taken = list(masked)

    def within(s: int, e: int, found: list[Candidate]) -> bool:
        return any(s <= c.start and c.end <= e for c in found)

    clauses = [c for c in _LIST_CLAUSE.finditer(text) if "," in c.group()]
    if ";" in text:
        clauses += [c for c in _LIST_SEMICOLON_CLAUSE.finditer(text) if ";" in c.group()]
    for clause in clauses:
        # A clause no seed is in has nothing to spread from; skipping it only saves time.
        if not within(clause.start(), clause.end(), seeds):
            continue
        body = clause.group()
        lower_clause = not _LIST_CAPITAL.search(_LIST_PRONOUN_I.sub("i", body))
        for spans in _list_runs(body, clause.start(), lower_clause):
            if not any(within(s, e, seeds) for s, e in spans):
                continue
            # With capitals, every member must hold a name a generator proposed: a
            # capitalised member none did ("Earth, Venus, and Mars") says the list is
            # not of people, so nothing spreads.
            if not lower_clause and not all(within(s, e, candidates) for s, e in spans):
                continue
            for s, e in spans:
                if any(s < c.end and c.start < e for c in taken):
                    continue
                name = text[s:e]
                # A lowercase member no generator proposed needs a given name and a
                # surname's shape: "chocolate chip, bacon, and sausage" names no one.
                if " " not in name and not within(s, e, candidates):
                    continue
                if keeps(name):
                    continue
                member = Candidate(name, s, e, "NAME")
                added.append(member)
                taken.append(member)
    return added


def _list_runs(body: str, base: int, lower_clause: bool):
    """The coordinated lists in one clause, each as its members' ``(start, end)`` in
    the document: three or more, the last after "and", "or" or "&". A lone semicolon
    more often joins two sentences ("We visited Paris; Maya and Jordan came"), so a run
    with exactly one must open or close the clause."""
    # Segments between separators, with the separator that ends each one.
    segments: list[tuple[int, int, str]] = []
    at = 0
    for sep in _LIST_SEPARATOR.finditer(body):
        segments.append((at, sep.start(), sep.group()))
        at = sep.end()
    segments.append((at, len(body), ""))

    def shaped_tokens(s: int, e: int):
        tokens = list(_LIST_TOKEN.finditer(body, s, e))
        return tokens, [_list_name_shaped(t.group(), lower_clause) for t in tokens]

    def span(tokens) -> tuple[int, int] | None:
        if not tokens or len(tokens) > _LIST_MEMBER_MAX_TOKENS:
            return None
        return base + tokens[0].start(), base + tokens[-1].end()

    i = 0
    while i < len(segments) - 2:
        tokens, shaped = shaped_tokens(segments[i][0], segments[i][1])
        k = len(tokens)
        while k > 0 and shaped[k - 1]:
            k -= 1
        # The first member is the name-shaped tail of its segment ("with Maya").
        run = [span(tokens[k:])]
        opens = i == 0 and k == 0
        j = i + 1
        while run[-1] is not None and j < len(segments):
            sep = segments[j - 1][2]
            tokens, shaped = shaped_tokens(segments[j][0], segments[j][1])
            if sep.strip(",; ").lower() in ("and", "or", "&"):
                # The last member is the name-shaped head of its segment.
                k = 0
                while k < len(tokens) and shaped[k]:
                    k += 1
                run.append(span(tokens[:k]))
                break
            # A middle member is a whole segment of name-shaped words.
            run.append(span(tokens) if all(shaped) else None)
            j += 1
        if len(run) >= 3 and None not in run and j < len(segments):
            closes = j == len(segments) - 1 and k == len(tokens)
            if opens or closes or sum(";" in s[2] for s in segments[i:j]) != 1:
                yield run
            i = j + 1
        else:
            # Every start before the segment that failed reaches it the same way and
            # fails there too; resuming at it keeps a long clause linear.
            i = max(i + 1, i + len(run) - 1)


#: After the given half: no verb ("According to Smith, Hamlet is") and no citation year.
_INVERTED_NAME_END = re.compile(
    r"(?: [" + _LETTER + r"](?![" + _LETTER + r"])\.?)?"
    r"(?: *(?:$|[.!?\r\n\t:;)|\"”]|\((?![0-9]{4})|[-–—] |, *[0-9])"
    r"| +(?:for|in|at|on|from|to|with|about|who|because|during|after|before|as|when|while"
    r"|and +(?:i|we|he|she|they))(?![" + _LETTER + r"'’]))",
    re.IGNORECASE,
)
#: What comes right before a person and not before a place or a plain noun.
_INVERTED_PERSON_BEFORE = re.compile(
    r"(?<![" + _LETTER + r"])(?:with|named|asked|told|texted|invited|helped|thanked"
    r"|(?:talked|spoke|(?:sat|sits?|sitting) +next) +to"
    r"|(?:partner|teammate|classmate|friend|buddy)s? +(?:is|was|are|were)"
    r")(?: +| *\r?\n *)\Z",
    re.IGNORECASE,
)
#: Where a "Surname, Given" entry opens: a sentence, a line, a label or a list item.
_INVERTED_ENTRY_OPENS = re.compile(r"(?:^|[.!?\n:;(|•*–—-]|[0-9][.)])[ \t]*\Z")
#: Where an entry that holds one name ends, a period, grade or status included.
_INVERTED_ENTRY_ENDS = re.compile(
    r"(?: [" + _UPPER + r"])?\.? *(?:[;\r\n\t(|]|[-–—] |, *[0-9]|\Z)")
_INVERTED_WORD_BEFORE = re.compile(
    r"(?<![" + _LETTER + r"'’-])[" + _LETTER + r"][" + _LETTER + r"'’-]*\Z")
#: How far either side of the comma a half and its context are read, in characters.
_INVERTED_REACH = 60


def inverted_name_halves(
    text: str,
    masked: list[Candidate],
    candidates: list[Candidate],
    *,
    settlement: SettlementOracle | None = None,
    given_name: GivenNameOracle | None = None,
    notable: NotabilityOracle | None = None,
    keeps=lambda name: False,
) -> list[Candidate]:
    """The unmasked half of a "Surname, Given" name whose other half is masked."""
    if not masked or ", " not in text:
        return []
    added: list[Candidate] = []
    swapped = _lists.active()
    no_half = _FRAME_WORDS | (
        _WORDS_BESIDE_A_NAME if swapped is None else swapped.words_beside_a_name)

    def is_given(name: str) -> bool:
        return given_name is not None and given_name(name.split(" ")[0].lower())

    def is_place(name: str) -> bool:
        return (settlement is not None and settlement(name)) or (
            place_keep_key(name) in _first_level_divisions()
            or place_keep_key(name) in place_keep_names("country"))

    for seed in masked:
        if seed.kind not in ("NAME", "LOCATION"):
            continue
        for leads in (True, False):
            # ``leads``: the masked half is the surname, before the comma.
            if (text[seed.end:seed.end + 2] if leads
                    else text[max(0, seed.start - 2):seed.start]) != ", ":
                continue
            half = _inverted_half(text, seed, candidates, leads)
            if half is None or any(half.start < c.end and c.start < half.end
                                   for c in masked + added):
                continue
            if _fold(half.text) in no_half or _fold(seed.text) in _FRAME_WORDS:
                continue
            surname, given = (seed, half) if leads else (half, seed)
            # "with rough, quiet kids": a common word is a surname only beside one given name.
            if not _LIST_CAPITAL.match(half.text) and is_a_common_lower_case_word(half.text) and (
                    leads or " " in given.text or is_a_common_lower_case_word(given.text)):
                continue
            if not _INVERTED_NAME_END.match(text, given.end):
                continue
            before = text[max(0, surname.start - _INVERTED_REACH):surname.start]
            if _INVERTED_PERSON_BEFORE.search(before):
                if _is_never_capitalised(half.text) or (
                        is_place(given.text) and not is_given(given.text)):
                    continue
            elif (
                not _INVERTED_ENTRY_OPENS.search(before)
                or not is_given(given.text)
                or is_place(given.text)
            ):
                continue
            elif not any(half.start == c.start and half.end == c.end for c in candidates) and (
                # "Luckily, Kevin for once": a half no generator proposed needs its own entry.
                is_a_common_lower_case_word(half.text)
                or not _INVERTED_ENTRY_ENDS.match(text, given.end)
            ):
                continue
            whole = given.text + " " + surname.text
            famous = notable is not None and notable(whole)
            # "with Kevin, goalie" is a noun about them; "jack, badou" is a famous person.
            if is_given(surname.text) and not is_given(given.text) and not famous and (
                    not _LIST_CAPITAL.match(given.text)
                    or is_a_common_lower_case_word(given.text)):
                continue
            if keeps(half.text) or keeps(whole):
                continue
            if famous and not puts_the_writer_beside_an_uncued_name(
                    text, surname.start, given.end):
                continue
            added.append(half)
    return added


def _inverted_half(
    text: str, seed: Candidate, candidates: list[Candidate], leads: bool,
) -> Candidate | None:
    """The widest name proposed across ``seed``'s comma, else one word cased as the seed is."""
    at = seed.end + 2 if leads else seed.start - 2
    proposed = [c for c in candidates if (c.start if leads else c.end) == at]
    if proposed:
        widest = max(proposed, key=lambda c: c.end - c.start)
        return Candidate(widest.text, widest.start, widest.end, "NAME")
    word = (_LIST_TOKEN.match(text, at) if leads
            else _INVERTED_WORD_BEFORE.search(text[max(0, at - _INVERTED_REACH):at]))
    if word is None or bool(_LIST_CAPITAL.match(word.group())) != bool(
            _LIST_CAPITAL.match(seed.text)):
        return None
    start = at if leads else at - len(word.group())
    return Candidate(word.group(), start, start + len(word.group()), "NAME")


#: A surname the sentence itself declares to be one: "my mom's maiden name was
#: Bora", "Mom's maiden name: Bora", "her last name used to be Montoya", "my last
#: name is Ortiz". The cue is syntax, not a lookup, so it masks whatever
#: capitalised word follows, notable or not: on the held-out maiden-name
#: templates 184 of 215 leaks were surnames no oracle knew, and no other
#: generator proposes a bare mid-sentence surname.
#: Graded like the relation tie: "maiden name" and "used to be" are personal by
#: themselves; a plain "last name is" needs the writer's own "my"/"our", because
#: "Romeo's last name is Montague" is literary analysis — unless the sentence
#: dates the name to "before" something, which only a changed name needs ("her
#: last name was Ruiz before the wedding"), as does a name kept through a
#: marriage ("kept her family name, Day,"), a name "before marriage", a "still
#: Miss Prado", "was born Lin and took my dad's name" and "was a Washington
#: before she married". Words are joined by spaces only, so a
#: newline ends the cue. A label may end in a colon, comma or dash ("Mother's
#: maiden name - Moreno"), and "grew up with the last name" or "was born with the
#: last name" declares one too.
#: The surname may be lower case, because students often write it so ("my mom's
#: maiden name is poole"): on the held-out maiden-name templates every lower-case
#: surname leaked. A lower-case one is one word and is masked only when it is no
#: English word (:data:`_SURNAME_NOT_WORDS`), so "my last name is hard to spell"
#: keeps "hard"; the cost is the 3% of surnames that are words ("young", "day").
_SURNAME_WORD = r"[" + _UPPER + r"][" + _LETTER + r"'’-]*"
_SURNAME_ANY = r"[" + _LETTER + r"][" + _LETTER + r"'’-]*"
_SURNAME_CUE = re.compile(
    r"(?<![" + _LETTER + r"])(?:(?:"
    r"[Mm]aiden +[Nn]ame(?: +(?:was|is)| *[:,\-–—])(?: *(?:which|that|and +it) +(?:is|was))?"
    r"|(?:(?:[Ll]ast|[Ff]amily|[Mm]aiden|[Oo]ld|[Hh]er|[Mm]y +[Mm]om(?:'s|’s)) +[Nn]ame|[Ss]urname)"
    r" +used +to +be"
    r"|(?:[Mm]om|[Mm]other|[Mm]um) +grew +up +as"
    r"|(?:grew +up|was +born|were +born) +with +(?:the|a|her|his|their|my|our)"
    r" +(?:last|family|maiden) +name(?: *[:,\-–—])?"
    r"|(?:[Mm]y|[Oo]ur) +(?:[" + _LOWER + r"][" + _LOWER + r"'’]* +){0,2}"
    r"(?:[Ll]ast +[Nn]ame|[Ss]urname) +(?:was|is)"
    r") +(" + _SURNAME_ANY + r"(?: " + _SURNAME_WORD + r")?)"
    r"|(?:[Ll]ast +[Nn]ame|[Ss]urname) +was +("
    + _SURNAME_ANY + r"(?: " + _SURNAME_WORD + r")?) +before(?![" + _LETTER + r"])"
    r"|(?:"
    r"(?:[Kk]ept|[Kk]eeps|[Kk]eep) +(?:her|his|their|my|our) +(?:(?:old|original) +)?"
    r"(?:family|maiden|last|old)"
    r" +name *[:,\-–—]?"
    r"|[Nn]ame +before +(?:marriage|(?:she|he|they) +(?:got +)?married|the +wedding)"
    r" +(?:was|is) *[:,\-–—]?"
    r"|(?:still|was|is|called|named) +(?:[Mm]iss|[Mm]s\.?|[Mm]rs\.?)"
    r") +(" + _SURNAME_ANY + r"(?: " + _SURNAME_WORD + r")?)"
    r"|(?:was|were) +born +(" + _SURNAME_ANY + r")"
    r"(?=,? +(?:and|but) +(?:took|changed|kept|became|then))"
    r"|(?:was|were|used +to +be) +an? +(" + _SURNAME_ANY + r")"
    r" +before +(?:she|he|they) +(?:(?:got +)?married|(?:was|became) +an? +[" + _LETTER + r"])"
    r"|(?:was|were) +an? +(" + _SURNAME_ANY + r") +first"
    r"(?![" + _LETTER + r"])"
    r"(?=[^.!?\n]{0,40}?(?<![" + _LETTER + r"])(?:[Mm]om|[Mm]other|[Mm]um)(?![" + _LETTER + r"]))"
    r"|married,? +(?:my +(?:mom|mother|mum)|she) +was +an? +("
    + _SURNAME_ANY + r")"
    r")"
)

#: Words, lowercased, one of which every :data:`_SURNAME_CUE` alternative holds.
_SURNAME_CUE_WORDS = (
    "name", "grew", "born", "married", "mom", "mum", "mother", " miss", " ms", " mrs",
)

#: Lower-case words after a surname cue that describe the name rather than give
#: it, and that neither lexicon lists: "my last name is hyphenated".
_SURNAME_NOT_WORDS = frozenset(("hyphenated", "spelled", "spelt", "pronounced"))


def _is_cued_surname(word: str) -> bool:
    """Whether a cue's lower-case ``word`` reads as a surname, not an English word."""
    folded = _fold(word)
    return not (
        folded in _stop_words()
        or folded in _COMMON_LOWER_CASE
        or folded in _SURNAME_NOT_WORDS
    )


#: Surname cues that hold only in a sentence about a mother or a marriage: "before my
#: mom married my dad, her last name was king", "everybody knew her as the youngest
#: khurana girl". Without that sentence, "his last name is Capulet" is a book report.
_SURNAME_CUE_IN_CONTEXT = re.compile(
    r"(?<![" + _LETTER + r"])(?:(?:[Hh]er|[Hh]is|[Tt]heir) +(?:(?:old|original|real) +)?"
    r"(?:last|family|maiden) +name +(?:was|is) *[:,\-–—]? *(" + _SURNAME_ANY + r")"
    r"|(?:as|was|were|is|of) +(?:the +|one +of +the +)?"
    r"(?:(?:youngest|oldest|eldest|middle|only|little|baby|last|first) +)?(" + _SURNAME_ANY + r")"
    r" +(?:girls?|sisters?|kids?|children|family|clan|household)(?![" + _LETTER + r"])"
    r")"
)
#: Frames that name the mother's surname outright, so a lowercase one is masked even when it is
#: an English word ("brown", "mall"): a maiden-name label with words before its colon ("maiden
#: name of mother: berry", "mother's maiden name (for the form): cooke"), "on mom's side, the
#: dorham family", and a word the sentence then calls her old name ("the answer is mall, because
#: that is my mom's old family name"), and a last name the sentence dates to a marriage
#: ("before she got married my mom's last name was petty").
_SURNAME_STRONG = re.compile(
    r"(?<![" + _LETTER + r"])(?:[Mm]aiden +[Nn]ame[^:\n.!?]{1,30}?: *("
    + _SURNAME_ANY
    + r")(?![" + _LETTER + r"])"
    r"|(?:side|family),? +the +("
    + _SURNAME_ANY
    + r") +family(?![" + _LETTER + r"])"
    r"|("
    + _SURNAME_ANY
    + r"),? +(?:because +|since +|as +)?(?:that|which|it)"
    r"(?:'s|’s| +is| +was) +(?:my +|her +)?(?:mom|mother|mum)(?:'s|’s) +(?:(?:old|original|first)"
    r" +)?(?:family|maiden|last) +name(?![" + _LETTER + r"])"
    r"|[Bb]efore +(?:she|he|they) +(?:got +)?married[^.!?\n]{0,40}?(?:last|family|maiden) +name"
    r" +(?:was|is) *[:,\-–—]? *(" + _SURNAME_ANY + r")(?![" + _LETTER + r"])"
    r")"
)
#: "my mom was born a valdivia": a surname at birth, in a sentence about a mother or a marriage.
_BORN_A_SURNAME = re.compile(
    r"(?<![" + _LETTER + r"])(?:was|were) +born +an? +(" + _SURNAME_ANY + r")(?![" + _LETTER + r"])"
)
_MOTHER_OR_MARRIAGE = re.compile(
    r"(?<![a-z])(?:mom|mother|mum|mama|grandma|grandmother|married|marriage|wedding|maiden)"
    r"(?![a-z])", re.IGNORECASE
)


def _sentence_text(text: str, start: int, end: int) -> str:
    """The sentence holding ``text[start:end]``: from the last terminator before to the next."""
    head = max(text.rfind(c, 0, start) for c in ".!?\n") + 1
    tails = [i for i in (text.find(c, end) for c in ".!?\n") if i >= 0]
    return text[head:min(tails) if tails else len(text)]


#: A form field that holds a person's name, written with capitals: "Parent/Guardian: Juan
#: Antonio Iribarren". The value's capitals are forced after a label, so no corroboration is
#: owed; a field names someone in the writer's life, so a namesake is masked too.
_NAME_LABEL = re.compile(
    r"(?:\A|(?<=[\n.!?])[ \t]*)[ \t]*(?:[A-Z][a-z]*[ /]+){0,3}?"
    r"(?:Name|Guardian|Parent|Mother|Father|Contact|Members?|Partners?)[ \t]*:[ \t]*"
    r"(" + _SURNAME_WORD + r"(?: (?!" + _SURNAME_WORD + r"[ \t]*:)" + _SURNAME_WORD + r"){0,3})"
    r"(?![" + _LETTER + r"])"
)


def labelled_names(text: str) -> list[Candidate]:
    """Every capitalised name a form's person label holds, as NAME candidates.

    A title is no name: a run holding a stop word ("Name: The Giver") is skipped.
    """
    return [
        Candidate(m.group(1), m.start(1), m.end(1))
        for m in (_NAME_LABEL.finditer(text) if ":" in text and _has(
            text, "Name", "Guardian", "Parent", "Mother", "Father", "Contact", "Member", "Partner",
        ) else ())
        if not any(_fold(w) in _stop_words() for w in m.group(1).split(" "))
    ]


#: The only non-ASCII characters an ignore-case pattern matches to an ASCII letter. Mapped
#: before ``lower()``, a word an ignore-case match spells is in the copy as written.
_FOLD_ONTO_ASCII = str.maketrans({"\u0130": "i", "\u0131": "i", "\u017f": "s", "\u212a": "k"})
_FOLD_KEYS = tuple(map(chr, _FOLD_ONTO_ASCII))


def _folded(text: str) -> str:
    """``text`` lowered, after the characters an ignore-case ASCII letter also matches."""
    # A text holding none of the four is its own translation, and translate is the slow part.
    if text.isascii() or not any(k in text for k in _FOLD_KEYS):
        return text.lower()
    return text.translate(_FOLD_ONTO_ASCII).lower()


def _has(text: str, *words: str) -> bool:
    return any(w in text for w in words)


#: What every :data:`_SURNAME_CUE` alternative spells, read on the lowered text, beyond
#: the words :func:`_surname_cue_possible` checks alone.
_SURNAME_CUE_LITERALS = tuple(re.compile(p) for p in (
    r"used +to +be", r"grew +up +as", r"name +(?:was|is|before)",
    r"with +(?:the|a|her|his|their|my|our) +(?:last|family|maiden) +name",
    r"ke(?:pt|eps?) +(?:her|his|their|my|our)", r"m(?:iss|rs|s)[. ]",
    r"before +(?:she|he|they) +(?:was|became) +an? ",
))


def _surname_cue_possible(lowered: str) -> bool:
    """False only when no :data:`_SURNAME_CUE` alternative can match: each needs one of these."""
    return (_has(lowered, "maiden", "born", "married")
            or ("first" in lowered and _has(lowered, "mom", "mother", "mum"))
            or any(rx.search(lowered) for rx in _SURNAME_CUE_LITERALS))


#: The slot a maiden-name cue governs, wherever it sits: beside the cue ("maiden name is
#: young", "name at birth: Long"), the answer turn of a question ("Q: Mother's maiden
#: name?\nA: Trotsky"), a clause later ("what is your moms maiden name and i put macron"),
#: or before it ("grew up as a Leopardi (that's her maiden name)"). The cue asserts a
#: surname, so fame and the English-word lists do not apply in the slot: only a function
#: word or a word that describes a name (:data:`_MAIDEN_SLOT_NOT_NAMES`) is kept. Each
#: shape is its own scan, so one shape's miss cannot consume the text another needs; the
#: cue-before-name connectors (dash, "is", comma) start differently, so they share one.
_MAIDEN_CUE = r"(?:maiden +name|name +at +birth)"
_MAIDEN_MOTHERS = r"(?:mom|mother|mum)(?:'s|’s|s)"
_MAIDEN_POSS = (
    r"(?:(?:her|his|their|my|our|your)(?: +" + _MAIDEN_MOTHERS + r")?|" + _MAIDEN_MOTHERS + r"|the)"
)
_MAIDEN_HEDGE = r"(?:actually|just|still|also|probably|originally|now|really|spelled|spelt)"
_MAIDEN_SAYS = r"(?:that['’]s|that +(?:is|was)|which +(?:is|was)|it['’]s|it +(?:is|was))"
_MAIDEN_SLOT = tuple(re.compile(p, re.IGNORECASE) for p in (
    r"(?<![a-z])" + _MAIDEN_CUE + r"[^:\n.!?]{0,30}?:[ \t]*(?:\r?\n[ \t]*)?(" + _SURNAME_ANY
    + r")(?![" + _LETTER + r"]| *:)",
    r"(?<![a-z])" + _MAIDEN_CUE + r"(?: *[\-–—] *| +(?:is|was)(?: +" + _MAIDEN_HEDGE
    + r")? *[,\-–—]? *| *, *(?:(?:which|that|and +it) +(?:is|was) +)?)(" + _SURNAME_ANY + r")",
    r"(?<![a-z])ke(?:pt|eps?) +(?:her|his|their|my|our) +(?:(?:old|original) +)?maiden +name +("
    + _SURNAME_ANY + r")",
    r"(?<![a-z])" + _MAIDEN_CUE + r"[^\n]{0,40}\?[ \t]*(?:\r?\n[ \t]*){0,3}"
    r"(?:a|answer|ans|my +answer)[ \t]*[:.)\-–—][ \t]*(" + _SURNAME_ANY + r")",
    r"(?<![a-z])" + _MAIDEN_CUE + r"[^.!?\n]{0,40}?(?<![a-z])(?:i|we) +(?:typed|put|wrote|entered"
    r"|said|answered|chose|picked|used|gave)(?: +(?:in|down))? +(" + _SURNAME_ANY + r")",
    r"(?<![" + _LETTER + r"])(" + _SURNAME_ANY + r") *(?:\( *(?:" + _MAIDEN_SAYS + r" *(?:"
    + _MAIDEN_POSS + r" +)?|" + _MAIDEN_POSS + r" +)|, *" + _MAIDEN_SAYS + r" *(?:" + _MAIDEN_POSS
    + r" +)?)maiden +name(?= *[).,;:!?\r\n]|$)",
    r"(?<![" + _LETTER + r"])(" + _SURNAME_ANY + r") +(?:that['’]s|which +(?:is|was)|is|was) +"
    + _MAIDEN_POSS + r" +maiden +name",
))

#: Words a maiden-name slot holds that describe the name rather than give it.
_MAIDEN_SLOT_NOT_NAMES = _SURNAME_NOT_WORDS | frozenset((
    "different", "same", "secret", "unknown", "unusual", "weird", "funny", "unique", "special",
    "cool", "complicated", "common", "rare", "private", "blank", "wrong", "correct", "fake",
    "real", "important", "easy", "hard", "confidential", "nothing", "none", "idk", "something",
    "whatever", "pretty", "beautiful", "interesting", "changed", "required", "optional",
    "available", "male", "female", "mom", "dad", "mother", "father", "mum", "of", "on", "at",
    "for", "to", "from", "with", "by", "as", "also", "probably", "originally", "now", "really",
    "spelled", "spelt",
))
_MAIDEN_SLOT_DESCRIBES = re.compile(r" +(?:to|than)(?![a-z])", re.IGNORECASE)


def maiden_slot_surnames(text: str) -> list[Candidate]:
    """Every surname a maiden-name cue governs, beside it, after it or in its answer turn."""
    lowered = text.lower()
    if "maiden" not in lowered and "at birth" not in lowered:
        return []
    found: list[Candidate] = []
    for rx in _MAIDEN_SLOT:
        for m in rx.finditer(text):
            start, end = m.start(1), m.end(1)
            word = text[start:end]
            folded = _fold(word)
            if (len(folded) < 2 or _is_never_capitalised(word) or folded in _MAIDEN_SLOT_NOT_NAMES
                    or folded in ("maiden", "name") or _MAIDEN_SLOT_DESCRIBES.match(text, end)):
                continue
            if not any(f.start == start and f.end == end for f in found):
                found.append(Candidate(word, start, end))
    return found


#: "was a X before she was a Smith" names a role as often as a surname, so X keeps the
#: English-word filter even when capitalised ("a Teacher before she was a Principal").
_BEFORE_A_ROLE = re.compile(r"before +(?:she|he|they) +(?:was|became) +an? +\S+$")


_SURNAME_STRONG_MOTHERS = re.compile(
    r"(?:mom|mother|mum)['’]s +(?:(?:old|original|first) +)?(?:family|maiden|last) +name")


def cued_surnames(text: str) -> list[Candidate]:
    """Every surname a maiden-name or last-name cue declares, as NAME candidates."""
    found: list[Candidate] = []
    lowered = text.lower()
    # Each scan's cue words must be somewhere in the text before the scan can match.
    folded = _folded(text)
    contextual = [m for rx in (_SURNAME_CUE_IN_CONTEXT, _BORN_A_SURNAME) for m in rx.finditer(text)
                  if _MOTHER_OR_MARRIAGE.search(_sentence_text(text, m.start(), m.end()))
                  ] if _has(folded, "mom", "mother", "mum", "mama", "grandma", "marri", "wedding",
                            "maiden") and _MOTHER_OR_MARRIAGE.search(text) else []
    # Each alternative's own words: "maiden" before a colon, "family", "married", a mother's name.
    strong = _SURNAME_STRONG.finditer(text) if ("aiden" in text and ":" in text) \
        or "family" in text or "married" in lowered \
        or _SURNAME_STRONG_MOTHERS.search(lowered) else ()
    cued = _SURNAME_CUE.finditer(text) if any(w in lowered for w in _SURNAME_CUE_WORDS) \
        and _surname_cue_possible(lowered) else ()
    for m in [*strong, *cued, *contextual]:
        group = next(g for g in range(1, m.re.groups + 1) if m.group(g) is not None)
        start, end = m.start(group), m.end(group)
        if m.re is _SURNAME_STRONG:
            folded = _fold(m.group(group))
            if folded in _stop_words() or folded in _SURNAME_NOT_WORDS:
                continue
        elif not text[start].isupper():
            end = start + len(m.group(group).split(" ")[0])
            if not _is_cued_surname(text[start:end]):
                continue
        elif _BEFORE_A_ROLE.search(m.group(0)) and not _is_cued_surname(m.group(group)):
            continue
        if not any(f.start == start and f.end == end for f in found):
            found.append(Candidate(text[start:end], start, end))
    found.extend(c for c in maiden_slot_surnames(text)
                 if not any(f.start <= c.start and c.end <= f.end for f in found))
    return found


#: A place the writer says they were born in, grew up in or come from: "I was
#: born in Murphyfurt", "I'm originally from Toledo, Ohio", "my hometown is
#: Kearney". The cue is first-person syntax, so it masks the capitalised run after
#: it as a LOCATION whatever the oracles think of it: on held-out place-of-birth
#: templates most leaks were towns no oracle knew, or a notable short name
#: ("Joplin") the keep let through. Only the gazetteer's ``place`` tier — a
#: country or state, too coarse to identify a student — is kept, and so is a
#: month ("born in May"). "Lincoln was born in …" is a biography, not the writer,
#: so the cue needs "I", "we", "my" or "our". Words are joined by single spaces
#: and "." joins nothing but St./Ft./Mt., so "Toledo. Then" stays "Toledo".
_PLACE_WORD = r"(?:(?:St|Ft|Mt)\. +)?[" + _UPPER + r"][" + _LETTER + r"'’-]*"
_PLACE_CUE_HEAD = (
    r"(?<![" + _LETTER + r"])(?:"
    r"(?:[Ii]|[Ww]e) +(?:was|were) +(?:born(?: +and +raised)?|raised) +in"
    r"|(?:[Ii]|[Ww]e) +grew +up +in"
    r"|(?:[Ii]|[Ww]e) +(?:live|lived|have +lived|am +living|are +living) +in"
    r"|(?:[Ii]'m|[Ii]’m|[Ii] +am|[Ii] +was|[Ww]e're|[Ww]e’re|[Ww]e +are|[Ww]e +were)"
    r" +(?:originally +)?from"
    r"|(?:[Mm]y|[Oo]ur) +(?:family|parents|ancestors?) +(?:is|are|was|were|came|comes|come)"
    r" +(?:originally +)?from"
    r"|(?:[Mm]y|[Oo]ur) +(?:hometown|home +town|birthplace|birth +place) +(?:is|was)(?: +in)?"
    r"|(?:[Mm]y|[Oo]ur) +(?:very +)?(?:first|old|original|childhood|baby|real)"
    r" +(?:home|house|apartment|town) +(?:is|was)(?: +in)?"
    r"|(?:[Bb]irth ?[Pp]lace|[Pp]lace +of +[Bb]irth|[Hh]ome ?[Tt]own) *:"
    r"|(?:[Mm]y|[Oo]ur) +(?:mom|mother|mum|dad|father|parents) +had +(?:me|us) +in"
    r"|(?:[Ii]|[Ww]e) +(?:was|were) +(?:a +baby|babies|little|tiny) +in"
    r"|(?:[Ii]|[Ww]e) +(?:first +)?opened +(?:my|our) +eyes +in"
    r"|[Ww]here +(?:[Ii]|we) +(?:am|are|come|came) +from +[^.!?\n]{0,30}?(?:[Ii]|[Ww]e)"
    r" +(?:say|said|tell +(?:them|people)|answer|reply)"
    r"(?! +(?:[Hh]ello|[Hh]i|[Hh]ey|[Hh]ola|[Bb]ye|[Gg]oodbye|[Hh]owdy)(?![a-z]))"
    r"|[Ww]here +(?:was|were) +(?:[Ii]|we|you) +born *[?:!]"
    r"(?= +(?!(?:[Aa]n?|[Tt]he|[Ii]n|[Aa]t|[Oo]n|[Mm]y|[Oo]ur|[Tt]his|[Tt]hat)(?![a-z])))"
    r")"
)
_PLACE_CUE = re.compile(
    _PLACE_CUE_HEAD + r" +(" + _PLACE_WORD + r"(?: " + _PLACE_WORD + r"){0,2})"
)
#: Any cue head in either case. Every cue match opens with one, so a text without one skips
#: both cue scans. Each head opens with one of these letters; the lookahead lets the engine
#: skip to them rather than try the lookbehind at every character.
_PLACE_CUE_HEAD_ANY = re.compile(r"(?i:(?=[iwmobph])" + _PLACE_CUE_HEAD + r")")

#: The same cues before a place written in lowercase ("i was born in boise"). The
#: words are read in code: see :func:`_lowercase_place_span`.
_PLACE_WORD_LC = r"[" + _LOWER + r"][" + _LOWER + r"'’-]*"
_PLACE_CUE_LC = re.compile(
    r"(?i:" + _PLACE_CUE_HEAD + r") +(" + _PLACE_WORD_LC + r"(?: " + _PLACE_WORD_LC + r"){0,2})"
)
_PLACE_TRAIL_LC = re.compile(
    r"(?<![" + _LETTER + r"])(" + _PLACE_WORD_LC + r"(?: " + _PLACE_WORD_LC + r"){0,2})"
    r"(?=(?:, +" + _PLACE_WORD_LC + r"(?: " + _PLACE_WORD_LC + r")?)?,? +(?:"
    r"(?:is|was) +(?:my|our) +(?:hometown|home +town|home|birthplace|birth +place)"
    r"(?![" + _LETTER + r"])"
    r"|(?:is|was) +(?:the|a) +[^.!?\n]{0,30}?(?:where|that) +(?:i|we) +(?:was|were) +born"
    r"|(?:where|that) +(?:i|we) +(?:was|were) +born"
    r"|(?:is|was) +where +(?:(?:my|our) +(?:life|lives) +(?:started|began|begins|starts)"
    r"|(?:i|we) +(?:was|were) +born|it +all +(?:started|began))"
    r"))"
)
#: What every trailing frame above holds, in either case, so a text without it skips both
#: trailing scans: "is my home…", "where i was born", "where my life started",
#: "where it all began".
#: Read on :func:`_folded` text, where a case-sensitive literal matches as ignore-case
#: does on the original.
#: One pattern per opening word, since sre skips ahead to a literal head but not to an alternation.
_PLACE_TRAIL_FRAME = tuple(re.compile(p) for p in (
    r"is +(?:my|our) +(?:home|birth)", r"was +(?:my|our) +(?:home|birth)",
    r"where +(?:i|we) +(?:was|were) +born", r"that +(?:i|we) +(?:was|were) +born",
    r"where +(?:my|our) +(?:life|lives) +(?:start|began|begin)",
    r"where +it +all +(?:started|began)",
))
#: A parallel participle after "Born in X," shares its subject: "born in boise, raised in texas".
_BORN_LEAD_GOES_ON = r"(?:and +)?(?:[Rr]aised|[Gg]rew +up|[Mm]oved|[Ll]ived)"
#: A sentence that opens "Born in X," and goes on as the writer ("Born in Boise, I
#: ..."): the participle's subject is the "I" or "we" after the comma.
#: The lookbehinds follow the "B" so the engine skips ahead to a "b" rather than try
#: them everywhere.
_PLACE_BORN_LEAD = re.compile(
    r"[Bb](?<![" + _LETTER + r"] .)(?<![" + _LETTER + r"].)orn(?: +and +raised)? +in +("
    + _PLACE_WORD + r"(?: " + _PLACE_WORD + r"){0,2})"
    r"(?=, +(?:I|[Ww]e|" + _BORN_LEAD_GOES_ON + r")(?![" + _LETTER + r"]))"
)
_PLACE_BORN_LEAD_LC = re.compile(
    r"[Bb](?<![" + _LETTER + r"] .)(?<![" + _LETTER + r"].)orn(?: +and +raised)? +in +("
    + _PLACE_WORD_LC + r"(?: " + _PLACE_WORD_LC + r"){0,2})"
    r"(?=, +(?:[Ii]|[Ww]e|" + _BORN_LEAD_GOES_ON + r")(?![" + _LETTER + r"]))"
)
#: What opens a trailing cue but is no place: "This is my hometown", "Mom is my home".
_NOT_A_TRAIL_PLACE = frozenset(("this", "that", "it", "here", "there", "which", "what", "where"))

#: Words that lead a town's name but are ordinary words on their own ("new lisa",
#: "port kevin"): one may open a lowercase place when a place word follows it.
_PLACE_PREFIXES_LC = frozenset((
    "north", "south", "east", "west", "new", "port", "lake", "fort", "mount", "saint",
    "san", "santa", "los", "las", "el",
))

#: The same place with its cue after it: "Toledo is the town where I was born",
#: "Kearney was my hometown". The cue still needs "I", "we", "my" or "our".
_PLACE_TRAIL = re.compile(
    r"(?<![" + _LETTER + r"])(" + _PLACE_WORD + r"(?: " + _PLACE_WORD + r"){0,2})"
    r"(?=(?:, +" + _PLACE_WORD + r"(?: " + _PLACE_WORD + r")?)?,? +(?:"
    r"(?:is|was) +(?:my|our) +(?:hometown|home +town|home|birthplace|birth +place)"
    r"(?![" + _LETTER + r"])"
    r"|(?:is|was) +(?:the|a) +[^.!?\n]{0,30}?(?:where|that) +(?:I|we) +(?:was|were) +born"
    r"|(?:where|that) +(?:I|i|[Ww]e) +(?:was|were) +born"
    r"|(?:is|was) +where +(?:(?:my|our) +(?:life|lives) +(?:started|began|begins|starts)"
    r"|(?:I|i|[Ww]e) +(?:was|were) +born|it +all +(?:started|began))"
    r"))"
)

#: Months, which follow "born in" as often as places do.
_MONTHS = frozenset((
    "january", "february", "march", "april", "may", "june", "july", "august",
    "september", "october", "november", "december",
    "jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec",
))

#: The words every :data:`_PLACE_CUE` alternative contains; a text with none of
#: them skips the regex.
_PLACE_CUE_WORDS = (
    "born", "eyes", "raised", "grew", "from", "home", "live", "living",
    "birth", "Birth", "Home", "lace of",
    "had me", "had us", "baby", "babies", "little", "tiny", "started", "began", "begins", "starts",
)
_PLACE_CUE_WORDS_LOWER = tuple(dict.fromkeys(w.lower() for w in _PLACE_CUE_WORDS))

#: What follows a kept-level place and makes it a city of the same name instead:
#: ", <state or postal code>" ("Toledo, Ohio", "Yuma, AZ"), or a trailing cue that
#: calls it a town ("Savannah is the town where I was born"). The first-level
#: lexicon holds foreign divisions that share a US city's name (Toledo, Savannah,
#: Yuma): on two held-out draws they were every cued place-of-birth leak in a sentence.
_PLACE_THEN_DIVISION = re.compile(
    r",? +(" + _PLACE_WORD + r"(?: " + _PLACE_WORD + r"){0,2})(?![" + _LETTER + r"])"
)
_PLACE_THEN_TOWN = re.compile(
    r",? +(?:is|was) +(?:the|a|my|our) +(?:[" + _LOWER + r"]+ +){0,3}?"
    r"(?:town|city|village|hometown)(?![" + _LETTER + r"])"
)
#: Whether :data:`_PLACE_THEN_TOWN` matches anywhere: a match holds " is" or " was" at its
#: last space, and one pattern per verb lets the engine skip ahead to it.
_PLACE_THEN_TOWN_ANYWHERE = tuple(re.compile(
    r" " + verb + r" +(?:the|a|my|our) +(?:[" + _LOWER + r"]+ +){0,3}?"
    r"(?:town|city|village|hometown)(?![" + _LETTER + r"])"
) for verb in ("is", "was"))


def _place_reads_as_a_city(text: str, place: Candidate) -> bool:
    """True when what follows ``place`` says it is a city, not the division it is named like."""
    rest = text[place.end:place.end + 80]
    if _PLACE_THEN_TOWN.match(rest):
        return True
    m = _PLACE_THEN_DIVISION.match(rest)
    if not m or not rest.startswith(","):
        return False
    divisions = _first_level_divisions()
    words = m.group(1).split(" ")
    # The longest prefix that names a division ("Savannah, Georgia" counts though
    # Georgia is also a country); a country alone after it ("Ohio, USA") does not.
    return any(place_keep_key(" ".join(words[:n])) in divisions
               for n in range(len(words), 0, -1))


def _lowercase_place_word(word: str) -> bool:
    """A lowercase word no dictionary or stop list holds, so it reads as a name."""
    folded = _fold(word)
    return (len(folded) >= 2 and folded not in _stop_words() and folded not in _COMMON_LOWER_CASE
            and folded not in _MONTHS)


#: Verbs that take a place as their object and are missing from the word lists
#: ("i miss tulsa where i was born"), so a trailing cue's run stops at them.
_PLACE_OBJECT_VERBS_LC = frozenset({"miss", "missed", "misses", "love", "loved", "visit",
                                    "visited", "left", "leave", "remember"})


def _lowercase_place_span(words: list[str], trailing: bool) -> tuple[int, int] | None:
    """Which of a cue's lowercase words are the place, as a (first, last+1) word range.

    Before the cue the place ends the run ("we moved, but boise is my hometown"), so
    the range is read from the right; after it the place opens the run.
    """
    good = [_lowercase_place_word(w) for w in words]
    if trailing:
        good = [g and _fold(w) not in _PLACE_OBJECT_VERBS_LC
                for g, w in zip(good, words, strict=True)]
        if not good[-1]:
            return None
        first = len(words) - 1
        while first and (good[first - 1] or _fold(words[first - 1]) in _PLACE_PREFIXES_LC):
            first -= 1
        while first < len(words) - 1 and not good[first]:
            first += 1  # a prefix may lead a place, not stand alone at its edge
        return first, len(words)
    first = 1 if not good[0] and len(words) > 1 and _fold(words[0]) in _PLACE_PREFIXES_LC else 0
    last = first
    while last < len(words) and good[last]:
        last += 1
    return (0, last) if last > first else None


#: A lowercase town before ", <state or province by name>": "lubbock, texas", "sioux
#: falls, south dakota", in a sentence about the writer ("i", "my", "we", "our"): a
#: source's "fire in lakehurst, new jersey" stays. The town is read from the right like a
#: trailing cue's run; a postal code or a common word ("al", "me") is no division.
_CITY_DIVISION_LC = re.compile(
    r"(?<![" + _LETTER + r"])(" + _PLACE_WORD_LC + r"(?: " + _PLACE_WORD_LC + r"){0,2})"
    r", +(" + _PLACE_WORD_LC + r"(?: " + _PLACE_WORD_LC + r"){0,2})(?![" + _LETTER + r"])"
)
#: What follows each comma, read the way ``_CITY_DIVISION_LC``'s second group reads it. Its
#: literal comma lets the engine jump between commas, so a text whose commas precede no
#: division skips the scan, which tries every word.
_AFTER_COMMA_LC = re.compile(
    r", +(" + _PLACE_WORD_LC + r"(?: " + _PLACE_WORD_LC + r"){0,2})(?![" + _LETTER + r"])"
)
#: Ordinary words that end a town's name ("sioux falls", "palm springs").
_FIRST_PERSON_LC = re.compile(r"(?<![a-z'’])(?:i|my|me|we|our|us)(?![a-z'’])")
_TOWN_TAILS_LC = frozenset((
    "falls", "springs", "city", "beach", "heights", "park", "rapids", "creek", "rock",
    "bluffs", "harbor", "valley", "hills", "island", "point", "junction", "grove", "ridge", "bay",
))


@functools.cache
def _first_level_divisions() -> frozenset[str]:
    """The first-level divisions (states, provinces), read once.

    A read per call cost 4 ms an essay, half of all redaction time.
    """
    return lexicon.load(lexicon.PLACE_FIRST_LEVEL)


@functools.cache
def _division_first_words(divisions: frozenset[str]) -> frozenset[str]:
    """The key of each division's first word: a run whose first word is none of them names none."""
    return frozenset(d.split("_")[0] for d in divisions)


def _division_opening(run: str, divisions: frozenset[str]) -> str | None:
    """The longest leading words of ``run`` that name a first-level division, if any."""
    after = run.split(" ")
    if place_keep_key(after[0]) not in _division_first_words(divisions):
        return None
    return next((" ".join(after[:n]) for n in range(len(after), 0, -1)
                 if place_keep_key(" ".join(after[:n])) in divisions), None)


def _division_named(run: str, divisions: frozenset[str]) -> str | None:
    """The division ``run`` opens with, unless a postal code or a common word ("al", "me")."""
    named = _division_opening(run, divisions)
    if named is None or len(named) < 3 or named in _stop_words() \
            or (" " not in named and is_a_common_lower_case_word(named)):
        return None
    return named


def _lowercase_city_divisions(text: str) -> list[Candidate]:
    """Every lowercase town written before its state or province, as LOCATION candidates."""
    if ", " not in text:
        return []
    divisions = _first_level_divisions()
    if not any(_division_named(m.group(1), divisions) for m in _AFTER_COMMA_LC.finditer(text)):
        return []
    found = []
    for m in _CITY_DIVISION_LC.finditer(text):
        if _division_named(m.group(2), divisions) is None \
                or not _FIRST_PERSON_LC.search(_sentence_text(text, m.start(), m.end())):
            continue
        words = m.group(1).split(" ")
        tail = len(words) > 1 and _fold(words[-1]) in _TOWN_TAILS_LC
        span = _lowercase_place_span(words[:-1] if tail else words, trailing=True)
        if span is None:
            continue
        start = m.start(1) + sum(len(w) + 1 for w in words[:span[0]])
        end = m.end(1) if tail else start + len(" ".join(words[span[0]:span[1]]))
        found.append(Candidate(text[start:end], start, end, "LOCATION"))
    return found


#: A place the sentence goes to or visits, when it later says that is where the writer was
#: born: "we drove back to biloxi last summer to see where i was born".
_PLACE_GONE_TO = re.compile(
    r"(?<![" + _LETTER + r"])(?:back +to|return(?:ed)? +to|visit(?:ed)?|went +to|go +to|in)"
    r" +(" + _PLACE_WORD + r"(?: " + _PLACE_WORD + r"){0,2}|" + _PLACE_WORD_LC + r"(?: "
    + _PLACE_WORD_LC + r"){0,2})"
)
_WHERE_BORN_LATER = re.compile(r"(?i:(?:where|that) +(?:i|we) +(?:was|were) +born)")
#: A place the sentence calls a town, in a sentence about the writer or their family: "my
#: grandfather always says that lake adamfurt is the best town in the world".
_PLACE_IS_A_TOWN = re.compile(
    r"(?<![" + _LETTER + r"])(" + _PLACE_WORD + r"(?: " + _PLACE_WORD + r"){0,2}|" + _PLACE_WORD_LC
    + r"(?: " + _PLACE_WORD_LC + r"){0,2}) +(?:is|was) +(?:the|a|my|our) +(?:[" + _LOWER
    + r"]+ +){0,3}?(?:town|city|village|hometown)(?![" + _LETTER + r"])"
)


def _sentence_scoped_places(text: str) -> list[Candidate]:
    """Places a sentence ties to the writer from further off than a cue's own frame."""
    found = []
    for rx, needs in ((_PLACE_GONE_TO, _WHERE_BORN_LATER), (_PLACE_IS_A_TOWN, _FIRST_PERSON_LC)):
        # Each frame's own words must be somewhere in the text before its scan can match.
        if rx is _PLACE_IS_A_TOWN:
            if not (_has(text, "town", "city", "village")
                    and any(f.search(text) for f in _PLACE_THEN_TOWN_ANYWHERE)):
                continue
        elif "born" not in text.lower() or not _WHERE_BORN_LATER.search(text):
            continue
        for m in rx.finditer(text):
            sentence = _sentence_text(text, m.start(), m.end())
            if not needs.search(sentence.lower() if needs is _FIRST_PERSON_LC else sentence):
                continue
            if rx is _PLACE_GONE_TO and not _WHERE_BORN_LATER.search(text, m.end(1),
                                                                     m.end(1) + len(sentence)):
                continue
            run = m.group(1)
            if run[0].isupper():
                if run.lower() in _MONTHS or _is_no_trail_place(run):
                    continue
                found.append(Candidate(run, m.start(1), m.end(1), "LOCATION"))
                continue
            words = run.split(" ")
            span = _lowercase_place_span(words, trailing=rx is _PLACE_IS_A_TOWN)
            if span is None:
                continue
            start = m.start(1) + sum(len(w) + 1 for w in words[:span[0]])
            end = start + len(" ".join(words[span[0]:span[1]]))
            found.append(Candidate(text[start:end], start, end, "LOCATION"))
    return found


_MY_HOME_OR_BIRTH = (re.compile(r"my +(?:home|birth)"), re.compile(r"our +(?:home|birth)"))
_IT_ALL_BEGAN = re.compile(r"all +(?:started|began)")


def _place_trail_possible(folded: str) -> bool:
    """False only when :data:`_PLACE_TRAIL_FRAME` cannot match: each alternative's words."""
    return ("born" in folded or any(rx.search(folded) for rx in _MY_HOME_OR_BIRTH)
            or ("where" in folded and (_has(folded, "life", "lives")
                                       or bool(_IT_ALL_BEGAN.search(folded)))))


#: What every :data:`_PLACE_CUE_HEAD` alternative spells, on the folded text, beyond the
#: words :func:`_place_cue_possible` checks alone. "from" is checked by what precedes it.
#: Each opens on a literal word, as :data:`_PLACE_TRAIL_FRAME` does.
_PLACE_CUE_LITERALS = tuple(re.compile(p) for p in (
    r"raised +in", r"grew +up +in", r"liv(?:e|ed|ing) +in", r"home *(?:town|place)",
    r"birth *(?:town|place)", r"place +of +birth", r"home +(?:is|was)", r"house +(?:is|was)",
    r"apartment +(?:is|was)", r"town +(?:is|was)", r"had +(?:me|us) +in", r"bab(?:y|ies) +in",
    r"little +in", r"tiny +in",
))
#: The words a "from" alternative puts before "from" (and an optional "originally").
_BEFORE_FROM = ("'m", "’m", "am", "was", "'re", "’re", "are", "were", "is", "came", "comes", "come")


def _place_cue_possible(folded: str) -> bool:
    """False only when no :data:`_PLACE_CUE_HEAD` alternative can match."""
    if _has(folded, "born", "eyes") or any(rx.search(folded) for rx in _PLACE_CUE_LITERALS):
        return True
    at = folded.find("from")
    while at != -1:
        before = folded[:at].rstrip(" ")
        if before.endswith("originally"):
            before = before[:-len("originally")].rstrip(" ")
        if before.endswith(_BEFORE_FROM):
            return True
        at = folded.find("from", at + 4)
    return False


def cued_places(text: str) -> list[Candidate]:
    """Every place a first-person birth or origin cue names, as LOCATION candidates.

    A place written in lowercase is read too, a word at a time (see
    :func:`_lowercase_place_word`), so "i was born in a tiny town" masks nothing.
    A lowercase town before its state needs no cue (:func:`_lowercase_city_divisions`).
    """
    lowered = text.lower()
    if not any(word in lowered for word in _PLACE_CUE_WORDS_LOWER):
        return _lowercase_city_divisions(text) + _sentence_scoped_places(text)
    folded = _folded(text)
    trails = _place_trail_possible(folded) and any(rx.search(folded) for rx in _PLACE_TRAIL_FRAME)
    cues = _place_cue_possible(folded) and _PLACE_CUE_HEAD_ANY.search(text) is not None
    born = "orn" in text
    found = _lowercase_city_divisions(text) + _sentence_scoped_places(text) + [
        Candidate(m.group(1), m.start(1), m.end(1), "LOCATION")
        for rx in (_PLACE_CUE, _PLACE_TRAIL, _PLACE_BORN_LEAD)
        if (trails or rx is not _PLACE_TRAIL) and (cues or rx is not _PLACE_CUE)
        and (born or rx is not _PLACE_BORN_LEAD)
        for m in rx.finditer(text)
        if m.group(1).lower() not in _MONTHS
        and not (rx is _PLACE_TRAIL and _is_no_trail_place(m.group(1)))
    ]
    for rx, trailing in ((_PLACE_CUE_LC, False), (_PLACE_TRAIL_LC, True),
                         (_PLACE_BORN_LEAD_LC, False)):
        if (trailing and not trails) or (rx is _PLACE_CUE_LC and not cues) \
                or (rx is _PLACE_BORN_LEAD_LC and not born):
            continue
        for m in rx.finditer(text):
            words = m.group(1).split(" ")
            span = _lowercase_place_span(words, trailing)
            if span is None:
                continue
            start = m.start(1) + sum(len(w) + 1 for w in words[:span[0]])
            end = start + len(" ".join(words[span[0]:span[1]]))
            found.append(Candidate(text[start:end], start, end, "LOCATION"))
    # A sentence-scoped rule may restate a cue's own find ("Toledo is the town where I was born").
    seen: set[tuple[int, int]] = set()
    unique = []
    for c in found:
        if (c.start, c.end) not in seen:
            seen.add((c.start, c.end))
            unique.append(c)
    return unique


def _is_no_trail_place(run: str) -> bool:
    """Whether a trailing cue's one-word run is a pronoun or a common word ("This", "Mom")."""
    return " " not in run and (
        run.lower() in _NOT_A_TRAIL_PLACE or is_a_common_lower_case_word(run.lower())
    )


def _widest_first(masked: list[Candidate]) -> list[Candidate]:
    """Overlapping spans resolved widest first, then leftmost; returned right to left.

    Generation can emit a span twice, or one inside another ("TEENAGE GIRL" and
    "AGE"). The widest wins, so no fragment of a masked span is left showing and no
    placeholder is spliced into another.
    """
    kept: list[Candidate] = []
    for candidate in sorted(masked, key=lambda c: (c.start - c.end, c.start)):
        if not any(candidate.start < k.end and k.start < candidate.end for k in kept):
            kept.append(candidate)
    return sorted(kept, key=lambda c: c.start, reverse=True)


def mask_candidates(
    text: str,
    *,
    notable: NotabilityOracle | None = None,
    keep: frozenset[str] = frozenset(),
    given_name: GivenNameOracle | None = None,
    given_name_corroboration: GivenNameOracle | None = None,
    title: TitleOracle | None = None,
    title_prefix: TitleOracle | None = None,
    settlement: SettlementOracle | None = None,
    corroborate: bool = True,
    notability_tier: NotabilityTierOracle | None = None,
    minter: PlaceholderMinter | None = None,
    relation_refusal: bool = True,
    title_relation_refusal: bool = True,
    literary_cue_window: int | None = DEFAULT_LITERARY_CUE_WINDOW,
    sources: SourceAllowlist | None = None,
    headings_are_orthographic: bool = True,
    mid_sentence_corroboration: bool = True,
    skip_kinds: frozenset[str] = frozenset(),
    candidate_source: CandidateSource | None = None,
    place_of_birth_keep: str = DEFAULT_PLACE_OF_BIRTH_KEEP,
    full_name_min_sitelinks: int = _fame.DEFAULT_FULL_NAME_MIN_SITELINKS,
) -> tuple[str, int]:
    """Mask every candidate the notability filter does not keep.

    Args:
        notable: Returns True for a public figure. Defaults to keeping nothing,
            which is the recall-maximal, precision-minimal posture — supply the
            gazetteer for production.
        keep: Exact strings to keep regardless, case-insensitively. This is the
            ``prompt_context`` leg: a name in the assignment prompt or source
            passage is topical by construction, exact, and free.
        given_name: Turns on the lowercase route. Lowercase spans go through the
            same keep / landmark / notability gates as capitalised ones, so a
            student who writes "van gogh" is treated like one who writes "Van
            Gogh".
        given_name_corroboration: Forwarded to :func:`find_candidates`, where the
            sentence-initial rule reads it in place of ``given_name``. Absent,
            behaviour is unchanged.
        title: Keeps work titles and fictional-character names whole. Applied
            before generation rather than after, so it also protects titles that
            generation would otherwise split on an interior stopword.
        settlement: Types a masked town ``{LOCATION}``. Purely a relabelling —
            passing it changes which placeholder appears and never whether one
            appears, so it cannot move recall, keep precision or over-firing.
        corroborate: Keep a bare surname when the same document also writes a
            full name the oracle keeps. See :func:`corroborated_surnames`. No
            effect without ``notable``, since there is nothing to corroborate
            from.
        minter: Numbers the placeholders so masking is reversible — see
            :class:`PlaceholderMinter`. Shared with the caller's identity and
            structured passes so indices do not collide across them. Absent, the
            unnumbered ``{NAME}`` is emitted and the output is not restorable.
        relation_refusal: Refuse corroboration for a bare surname whose local
            context marks it as someone in the writer's life. See
            :func:`names_someone_in_the_writers_life`. No effect without
            ``corroborate``, since there is nothing to refuse.
        title_relation_refusal: Refuse a *title-tier* keep when a first-person
            relation is attached to the name. See
            :func:`names_someone_the_writer_knows`. Needs ``notability_tier``:
            the boolean oracle cannot say which tier vouched for a name, and
            overriding every tier would redact "my hero Abraham Lincoln".
        literary_cue_window: How near a genre word must be, in words, to keep a
            bare literary name. ``None`` accepts one anywhere. See
            :class:`LiteraryEvidence`.
        sources: Names the assignment's sources supply. See
            :class:`~vicary.sources.DocumentSources`.
        mid_sentence_corroboration: Forwarded to :func:`find_candidates`. A
            measurement control rather than a host knob — it is deliberately not
            exposed on :class:`~vicary.redaction.Redactor`, because a flag that
            changes masked output and can be set per host is a way for two hosts
            to redact the same essay differently.
        skip_kinds: Kinds whose detector is switched off, as for
            :func:`candidates_to_mask`.
        candidate_source: A caller's own detector, as for
            :func:`candidates_to_mask`.
        place_of_birth_keep: As for :func:`candidates_to_mask`.
        full_name_min_sitelinks: As for :func:`candidates_to_mask`.

    Returns:
        ``(masked_text, spans_masked)``.
    """
    masked = candidates_to_mask(
        text,
        notable=notable,
        keep=keep,
        given_name=given_name,
        given_name_corroboration=given_name_corroboration,
        title=title,
        title_prefix=title_prefix,
        settlement=settlement,
        corroborate=corroborate,
        notability_tier=notability_tier,
        relation_refusal=relation_refusal,
        title_relation_refusal=title_relation_refusal,
        literary_cue_window=literary_cue_window,
        sources=sources,
        headings_are_orthographic=headings_are_orthographic,
        mid_sentence_corroboration=mid_sentence_corroboration,
        skip_kinds=skip_kinds,
        candidate_source=candidate_source,
        place_of_birth_keep=place_of_birth_keep,
        full_name_min_sitelinks=full_name_min_sitelinks,
    )
    # Right to left so earlier offsets stay valid as the text shrinks.
    for candidate in masked:
        placeholder = (
            candidate.placeholder if minter is None
            else minter.mint(candidate.kind, candidate.text)
        )
        text = text[: candidate.start] + placeholder + text[candidate.end :]
    return text, len(masked)
