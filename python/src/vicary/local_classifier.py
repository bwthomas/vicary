"""Local, zero-cost PII classifier — the default redactor in production.

Why this exists
---------------
The Bedrock Guardrail is a good detector with two problems for this pipeline:
it costs money on every essay, and it is a network hop on the latency-critical
path (measured +690ms p50). Measured against 75 known PII spans in 25 injected
set-8 essays, the Guardrail's OUTPUT pass caught 73/75 (97.3%).

This classifier splits that work by what each method is actually good at:

* **Structured entities** (EMAIL, PHONE, SSN, CARD, IP, ZIP, street ADDRESS)
  are *syntax*, and regex already scored **100%** on them in the same harness.
  No model can beat 100%, and a regex is free and sub-millisecond.
* **The student's own name and school** are the NAME/ADDRESS spans that
  actually matter, and we are not guessing at them — the caller knows who
  submitted the essay and which school they attend. Interpolating those into
  patterns turns the hardest category for a detector into an exact match.

What it does NOT cover
----------------------
**Third-party names.** A classmate, a teacher, or a public figure the student
mentions is not in the identity we were handed, and no regex finds it. In the
ASAP corpus that is a real population — 2,108 ``@PERSON`` tokens, ~4 name
mentions per essay. Closing it needs a NER pass (the co-located encoder is the
intended home, since it is already on the box and already paid for). Until that
lands, :data:`MODE_GUARD_BEDROCK` remains available and the Bedrock Guardrail is
still the more complete detector for names it has never been told about.

So: this is the default because it is free, fast, and exact on the spans we can
name. It is not a claim to have beaten the Guardrail on recall. Re-run
``python -m vicary.eval.recall`` against both before asserting otherwise
(MUST #6 — a detector's opinion of itself is not a measurement).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from vicary import _re as re
from vicary import _whitespace as _ws
from vicary import categories, dates, identifiers
from vicary.fame import DEFAULT_FULL_NAME_MIN_SITELINKS, check_full_name_min_sitelinks
from vicary.gazetteer import bound
from vicary.name_candidates import (
    _STOP_WORDS,
    DEFAULT_LITERARY_CUE_WINDOW,
    DEFAULT_PLACE_OF_BIRTH_KEEP,
    Candidate,
    CandidateSource,
    GivenNameOracle,
    NotabilityOracle,
    NotabilityTierOracle,
    PlaceholderMinter,
    SettlementOracle,
    TitleOracle,
    _folded,
    candidates_to_mask,
    check_literary_cue_window,
    check_place_of_birth_keep,
    is_a_common_lower_case_word,
    literary_reading,
)
from vicary.sources import SourceAllowlist

# ---------------------------------------------------------------------------
# Structured entities — syntax, so regex is the right tool and scores 100%.
# ---------------------------------------------------------------------------

# Order matters: the first pattern to claim a span wins, so the most specific
# and least ambiguous run first. EMAIL before PHONE (an email can contain
# digits that look like a phone); SSN and CARD before the generic digit runs.

#: Practical email shape. Deliberately not RFC 5322 — the full grammar matches
#: strings no student writes and is a known source of catastrophic backtracking.
_EMAIL = re.compile(
    r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}\b"
)

#: US SSN. Excludes the never-issued ranges (000/666/9xx area, 00 group,
#: 0000 serial) so dates and score ranges don't trip it.
_SSN = re.compile(
    r"\b(?!000|666|9\d{2})\d{3}[-\s](?!00)\d{2}[-\s](?!0000)\d{4}\b"
    # Bare nine digits too: 0 of 15,593 Persuade 2.0 essays hold one, so it costs no prose.
    r"|(?<![\w$.,/-])(?!000|666|9\d{2})\d{3}(?!00)\d{2}(?!0000)\d{4}(?![\w-]|[.,/]\d)"
)

#: Candidate payment-card runs, 13–19 digits with optional space/hyphen
#: grouping. Luhn-checked below, because an un-checked pattern this loose
#: eats any long number a student writes.
_CARD_CANDIDATE = re.compile(r"\b(?:\d[ -]?){12,18}\d\b")

#: NANP phone, plus common international prefix. Requires separators or
#: parens somewhere so a bare 10-digit number isn't assumed to be a phone.
_PHONE = re.compile(
    r"""(?x)
    (?<![\w-])
    (?:\+?\d{1,3}[-.\s]?)?          # optional country code
    (?:
        \(\d{3}\)[-.\s]*\d{3}[-.\s]?\d{4}   # (555) 555-5555
      | \d{3}[-.\s]\d{3}[-.\s]\d{4}         # 555-555-5555 / 555.555.5555
      | (?<![$.,/])[2-9]\d{2}[2-9]\d{6}(?![.,/]\d)  # bare NANP; 0 in 15,593 Persuade essays
    )
    (?:\s*(?:x|ext\.?|extension)\s*\d{1,6})?
    (?![\w-])
    """
)

_IP = re.compile(
    r"\b(?:(?:25[0-5]|2[0-4]\d|1\d{2}|[1-9]?\d)\.){3}"
    r"(?:25[0-5]|2[0-4]\d|1\d{2}|[1-9]?\d)\b"
)

#: USPS state, district, territory and military codes.
_USPS_STATES = (
    "AL|AK|AZ|AR|CA|CO|CT|DE|DC|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|MN|MS|MO|MT|NE|NV"
    "|NH|NJ|NM|NY|NC|ND|OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VT|VA|WA|WV|WI|WY|PR|GU|VI|AS|MP"
    "|FM|MH|PW|AA|AE|AP"
)

#: US street address: number + street words + a suffix. The suffix list is what
#: keeps this from matching "I ran 3 miles down the road" — a bare
#: number-plus-words pattern has an unacceptable false-positive rate in prose.
_STREET_SUFFIX = (
    r"(?:Street|St|Avenue|Ave|Boulevard|Blvd|Road|Rd|Drive|Dr|Lane|Ln|Court|Ct"
    r"|Circle|Cir|Place|Pl|Terrace|Ter|Way|Parkway|Pkwy|Highway|Hwy|Trail|Trl"
    r"|Square|Sq|Loop|Alley|Commons"
    # USPS Publication 28 primary suffixes, full names only (an abbreviation such as
    # "Mt" or "Pt" collides with prose). Held-out 0.5.1 address leaks were these.
    r"|Annex|Arcade|Bayou|Beach|Bend|Bluffs?|Bottom|Branch|Bridge|Brooks?|Burgs?"
    r"|Bypass|Camp|Canyon|Cape|Causeway|Centers?|Cliffs?|Club|Common|Corners?|Course"
    r"|Courts|Coves?|Creek|Crescent|Crest|Crossing|Crossroad|Curve|Dale|Dam|Divide"
    r"|Drives|Estates?|Expressway|Extensions?|Falls?|Ferry|Fields?|Flats?"
    r"|Forest|Forge|Forks?|Fort|Freeway|Gardens?|Gateway|Glens?|Greens?|Groves?"
    r"|Harbors?|Haven|Heights|Hills?|Hollow|Inlet|Island|Islands|Isle|Junctions?"
    r"|Knolls?|Lakes?|Landing|Light|Lights|Lodge|Manors?|Meadows?|Mews|Mills?"
    r"|Motorway|Mount|Mountains?|Neck|Orchard|Oval|Overpass|Parks|Pass"
    r"|Passage|Path|Pike|Pines?|Plains?|Plaza|Points?|Ports?|Prairie|Radial|Ramp"
    r"|Ranch|Rapids?|Rest|Ridges?|River|Roads|Route|Row|Rue|Run|Shoals?|Shores?"
    r"|Skyway|Springs?|Spurs?|Squares|Station|Stravenue|Stream|Streets|Summit"
    r"|Throughway|Trace|Track|Trafficway|Tunnel|Turnpike|Underpass|Unions?|Valleys?"
    r"|Viaduct|Views?|Villages?|Ville|Vista|Walks?|Wall|Ways|Wells?|Park"
    # The rest of Publication 28's suffixes, which Faker's addresses use as well.
    r"|Circles|Fords?|Forges|Keys?|Land|Loaf|Locks?|Mall|Mission|Parkways|Via)"
)
#: Prepositions that make a four-digit year a date rather than a house number. One
#: fixed-width lookbehind each, so every port compiles them alike.
_YEAR_NOT_AFTER = "".join(
    rf"(?<!\b{w}\s)"
    for w in ("in", "In", "IN", "by", "By", "of", "Of", "since", "Since", "until", "Until",
              "from", "From", "after", "After", "before", "Before", "during", "During",
              "around", "Around", "circa", "Circa", "year", "Year", "the", "The", "a", "A",
              "new", "New")
)
#: A number a document cites is not a house number: "paragraph 24 Carlos Arturo Plaza".
_NUM_NOT_AFTER = "".join(
    rf"(?<!\b{w}\s)"
    for w in ("paragraph", "Paragraph", "page", "Page", "chapter", "Chapter", "section",
              "Section", "line", "Line", "figure", "Figure", "verse", "Verse")
)
_ADDRESS = re.compile(
    rf"""(?x)
    # A year after a preposition is a date, not a house number: "In 1998 Jurassic Park".
    \b(?=\d){_NUM_NOT_AFTER}(?:(?!(?:1[5-9]|20)\d\d\b)\d{{1,6}}
    |{_YEAR_NOT_AFTER}(?:1[5-9]|20)\d\d)\s+
    (?:[NSEW]\.?|North|South|East|West|Northeast|Northwest|Southeast|Southwest)?\s*
    (?:[A-Z][A-Za-z.'-]*\s+){{0,4}}
    {_STREET_SUFFIX}\b\.?
    (?:\s*,?\s*(?:Apt|Apartment|Suite|Ste|Unit|\#)\.?\s*[\w-]+)?
    # The city of a full address: ", Joplin, MO". Only when a USPS state code follows,
    # which stays (the ZIP after it is its own span).
    (?:,\s*(?:[A-Z][A-Za-z.'-]*\s+){{0,2}}[A-Z][A-Za-z.'-]*(?=,?\s+(?:{_USPS_STATES})\b))?
    """
)

#: Suffixes common enough in prose that a lowercase address needs a name-like street
#: word before them; the rest of the USPS list reads as a street on its own.
_CORE_STREET_SUFFIXES = frozenset((
    "street", "st", "avenue", "ave", "road", "rd", "drive", "dr", "lane", "ln", "court",
    "ct", "boulevard", "blvd", "way", "place", "pl", "circle", "cir", "terrace", "ter",
    "trail", "trl", "parkway", "pkwy", "highway", "hwy",
))
#: The street address written in lowercase: "1234 smith lane apt. 5, boise, id".
#: Words are read in code (:func:`_lowercase_address_ok`), so "3 miles down the road"
#: stays. The city is taken after a comma or "in" when a state code or a ZIP follows.
_ADDRESS_LC = re.compile(
    rf"""(?x)
    \b(?=\d){_NUM_NOT_AFTER}(?:(?!(?:1[5-9]|20)\d\d\b)\d{{1,6}}
    |{_YEAR_NOT_AFTER}(?:1[5-9]|20)\d\d)\s+
    (?:(?:[nsew]\.?|north|south|east|west|northeast|northwest|southeast|southwest)\s+)?
    ((?:[a-z][a-z.'-]*\s+){{1,3}}?)
    ({_STREET_SUFFIX.lower()})\b\.?
    (?:\s*,?\s*(?:apt|apartment|suite|ste|unit|\#)\.?\s*[\w-]+)?
    (?:(?:,|\s+in)\s+(?:[a-z][a-z.'-]*\s+){{0,2}}[a-z][a-z.'-]*
       (?=,?\s+(?:{_USPS_STATES.lower()})\b|,?\s+\d{{5}}\b))?
    """
)
#: A plural right after a number means it is a count ("12000 ants"); these words do not.
_PLURAL_NEXT = (
    r"[ \t]+(?:people|children|men|women|feet|rpm|mph|percent"
    r"|(?!(?:is|was|has|as|this|its|us|does|says|means|always|sometimes|besides"
    r"|afterwards|nowadays|plus|unless"
    r"|across|perhaps|works|stays|covers|starts)\b)[a-z]+s)\b"
)
#: A lowercase word that opens no new clause or phrase means the same ("12000 angry people").
_NOUN_NEXT = (
    r"[ \t]+(?!(?:and|is|was|has|had|as|in|on|at|near|by|but|so|because|with|where"
    r"|which|when|while|since|for|that"
    r"|if|until|till|before|after|though|although|next|across|we|i|he|she|they|it"
    r"|you|my|our|his|her|their|your|this"
    r"|the|a|now|please|right|not|just|from|also|still|there|here|too|usa|us|always"
    r"|sometimes|perhaps|unless|plus"
    r"|does|says|means|besides|who|close|down|up|around|between|inside|outside"
    r"|behind|during|last|every|then|forever"
    r"|to(?![ \t]+[0-9]))\b)[a-z]"
)
#: A ZIP within a few words after an address the lowercase pass found: ", id 83702".
_ZIP_AFTER_ADDRESS = re.compile(
    rf"[\s,]*(?:(?:[a-z.'-]+[\s,]+){{1,3}}?(?!\d+{_PLURAL_NEXT})|(?!\d+{_NOUN_NEXT}))"
    r"(\d{5}(?:-\d{4})?)\b"
)

#: The city, state and ZIP later in an address's sentence: "... and it's in boise id
#: 83702". Only the city word (with a leading "new", "san", ...) and the ZIP are claimed.
_CITY_STATE_ZIP_LC = re.compile(
    rf"(?P<city>(?:\b(?:north|south|east|west|new|port|lake|fort|mount|saint|san|santa|los|las|el)\s+)?"
    rf"\b[a-z][a-z.'-]*),?\s+(?:{_USPS_STATES.lower()}),?\s+(?P<zip>\d{{5}}(?:-\d{{4}})?)\b"
)
_SENTENCE_END = re.compile(r"[.!?\n]")
#: Where an address's city stops being looked for: a mailing block runs onto the next
#: line ("7915 richardson tunnel\nfarmermouth, mn 25089"), so a single newline doesn't end it.
#: An abbreviation's "." ("oak st. in springfield", "apt. 4") is consumed, not an end: group 1 is.
_ADDRESS_BLOCK_END = re.compile(
    r"(?<![a-z])(?:apt|ste|no|st|ave|rd|dr|ln|blvd|ct|hwy|pkwy|mt|ft|[nsew])\.(?=[ \t]+[a-z0-9#])"
    r"|([.!?]|\n[ \t]*\n)"
)


def _address_block_limit(text: str, start: int, cap: int) -> int:
    """Where an address's sentence or mailing block ends, an abbreviation's "." aside."""
    for m in _ADDRESS_BLOCK_END.finditer(text, start, cap):
        if m.group(1) is not None:
            return m.start()
    return min(len(text), cap)


#: The ZIP-less last line of a mailing block, right after the street line: "\ndouglasberg or".
_CITY_STATE_LINE_LC = re.compile(
    rf"[ \t,]*\n[ \t]*([a-z][a-z.'-]*(?:[ \t]+[a-z][a-z.'-]*){{0,2}}?),?[ \t]+"
    rf"(?:{_USPS_STATES.lower()})\b"
)
#: The city right after an address, with no state or ZIP behind it: "50191 gutierrez
#: squares, lubbock, and it took ...", "600 dunn junctions, kevinburgh and the zip is".
_ADDRESS_CITY_TAIL_LC = re.compile(
    r",[ \t]+([a-z][a-z.'-]*(?:[ \t]+[a-z][a-z.'-]*){0,2})(?=[ \t]*(?:[,.!?;:\n]|\Z|[ \t]and\b))"
)
#: A town later in the address's sentence: "... at 233 johns river before we moved to a
#: bigger place in bakersfield." The run after "in" must close the clause, or stop at a stop
#: word that goes on with it ("in springfield before the 12th"): see :func:`_sentence_towns`.
_ADDRESS_SENTENCE_TOWN_LC = re.compile(
    r"(?<![a-z])in[ \t]+([a-z][a-z.'-]*(?:[ \t]+[a-z][a-z.'-]*){0,2})"
    r"(?:(?=[ \t]*(?:[,.!?;:\n]|\Z|\d{5}\b))|[ \t]+([a-z][a-z'-]*))?"
)
#: Words that lead a town's name but are ordinary words alone ("south stephanie", "port lisa").
_TOWN_PREFIXES_LC = frozenset((
    "north", "south", "east", "west", "new", "port", "lake", "fort", "mount", "saint",
    "san", "santa", "los", "las", "el",
))


def _lowercase_town(run: str) -> bool:
    """A run of words that reads as a town's name: no stop word, and a word no dictionary holds.

    A leading prefix ("south", "port") may stand before the name-like word.
    """
    words = [w.strip(".'-") for w in run.split()]
    if len(words) > 1 and words[0] in _TOWN_PREFIXES_LC:
        words = words[1:]
    stops = _STOP_WORDS
    if not words or any(w in stops for w in words):
        return False
    return not is_a_common_lower_case_word(words[0])


_TOWN_WORD_LC = re.compile(r"[a-z][a-z.'-]*")
_CLAUSE_CLOSES = re.compile(r"[ \t]*(?:[,.!?;:\n]|\Z|\d{5}\b)")


def _sentence_towns(text: str, start: int, limit: int):
    """Each (start, end) of a town after "in" in an address's sentence, up to ``limit``.

    The town closes its clause or stops at a stop word ("in springfield before the 12th").
    Every "in" is tried, so a rejected run ("in it in boise") does not hide the next one.
    """
    stops = _STOP_WORDS
    pos = start
    while (m := _ADDRESS_SENTENCE_TOWN_LC.search(text, pos, limit)) is not None:
        pos = m.start() + 2
        words = list(_TOWN_WORD_LC.finditer(text, m.start(1), m.end(1)))
        # A leading prefix ("new tracy") is no stop: _lowercase_town reads it.
        lead = 1 if len(words) > 1 and words[0].group(0) in _TOWN_PREFIXES_LC else 0
        cut = next((k for k, w in enumerate(words) if k >= lead
                    and w.group(0).strip(".'-") in stops), None)
        if cut is None and not _CLAUSE_CLOSES.match(text[:limit], m.end(1)) and (
                m.group(2) is None or m.group(2) not in stops):
            continue
        run = words[:cut]
        if run and _lowercase_town(text[run[0].start():run[-1].end()]):
            yield run[0].start(), run[-1].end()


def _lowercase_address_ok(words: str, suffix: str, confirmed: bool = False) -> bool:
    """No stop word among the street words, and a name-like one before a rare suffix.

    ``confirmed`` (an address cue before it, or a unit, city, state or ZIP after it)
    stands in for the name-like word: "we live at 010 petty drives in garciahaven, sc".
    """
    tokens = words.split()
    stops = _STOP_WORDS
    if any(t.strip(".'-") in stops for t in tokens):
        return False
    # A common plural after the number counts things: "2 kids per court".
    if tokens[0].endswith("s") and is_a_common_lower_case_word(tokens[0]) and not confirmed:
        return False
    return confirmed or suffix.rstrip(".") in _CORE_STREET_SUFFIXES or any(
        not is_a_common_lower_case_word(t.strip(".'-")) for t in tokens)


#: What says a lowercase number-and-street run is an address: a cue right before it
#: ("we live at", "our house at", "ship it to", "return to:", "come over it is"), or a
#: unit, a state code or a ZIP right after it.
_ADDRESS_CUE_BEFORE_LC = re.compile(
    r"(?:(?<![a-z])(?:live|lives|lived|living|stay|stays|staying|house|home|address|apartment"
    r"|party|located|moved|move)(?:[ \t]+(?:is|was|at|to|on))?"
    r"|(?<![a-z])(?:ship|send|mail|deliver|bring|return)[ \t]+"
    r"(?:it|them|this|that|everything)?[ \t]*to:?"
    r"|(?<![a-z])return[ \t]+to[ \t]*:"
    r"|(?<![a-z])come[ \t]+over[ \t]+(?:it|it's|its)(?:[ \t]+is)?"
    r")[ \t]+\Z"
)
_ADDRESS_CONFIRMED_AFTER_LC = re.compile(
    rf"\s*,?\s*(?:apt|apartment|suite|ste|unit|\#)\b"
    rf"|(?:,|\s+in)?\s+(?:[a-z][a-z.'-]*\s+){{0,2}}[a-z][a-z.'-]*,?\s+(?:{_USPS_STATES.lower()}),?\s+\d{{5}}\b"
)


#: US ZIP, with the optional +4. Bounded so it can't eat a 5-digit year range.
_ZIP = re.compile(
    r"\b\d{5}(?:-\d{4})?\b(?=\s*$|\s*[,.]|\s+[A-Z]{2}\b)"
    # After a USPS state code the ZIP is a ZIP whatever follows ("ID 83702 please").
    rf"|(?<=\s)(?=\d)(?<=\b(?:{_USPS_STATES})\s)\d{{5}}(?:-\d{{4}})?\b"
)

#: A ZIP the word "zip" names, on either side: "zip code is 44301", "the 44301 zip code".
_ZIP_AFTER_CUE = re.compile(
    r"(?<![0-9_A-Za-zÀ-ÖØ-öø-ɏ])zip(?:[ \t-]?codes?(?![0-9_A-Za-zÀ-ÖØ-öø-ɏ])|"
    r"(?![0-9_A-Za-zÀ-ÖØ-öø-ɏ])(?![ \t]+(?:to|there|here)\b"
    r"|[^0-9]{0,40}[0-9]{5}[ \t]+"
    r"(?:people|children|men|women|feet|percent|miles|times|years|days|dollars)\b))"
    r"(?:['’]s\b)?"
    r"(?:[ \t\r\n]*(?:[:#=,(-]|(?:there|here|now|also|is|are|was|were|number|to"
    r"|of)\b)){0,4}"
    r"[ \t\r\n]*([0-9]{5}(?:-[0-9]{4})?)(?![0-9A-Za-z_-]|[.,/][0-9])",
    re.IGNORECASE,
)
_ZIP_BEFORE_CUE = re.compile(
    r"(?<![0-9A-Za-z_$£€.,/-])([0-9]{5}(?:-[0-9]{4})?)(?:,?[ \t]+|[ \t]*=[ \t]*)"
    r"(?:(?:is|was)[ \t]+)?(?:also[ \t]+)?"
    r"(?:(?:my|our|the|his|her|their|your)[ \t]+)?(?:(?:home|old|new)[ \t]+)?zip"
    r"(?![0-9_A-Za-zÀ-ÖØ-öø-ɏ])"
    r"(?![ \t-]*(?:codes|lines?|ties?|files?|bags?|locks?)\b)",
    re.IGNORECASE,
)
#: A ZIP after a state, or after "in" or "from" and a place: "from Akron 44301 and".
_ZIP_AFTER_PLACE = re.compile(
    r"(?<![0-9_A-Za-zÀ-ÖØ-öø-ɏ])(?:(?:"
    r"[Aa]labama|[Aa]laska|[Aa]rizona|[Aa]rkansas|[Cc]alifornia|[Cc]olorado"
    r"|[Cc]onnecticut"
    r"|[Dd]elaware|[Ff]lorida|[Gg]eorgia|[Hh]awaii|[Ii]daho|[Ii]llinois|[Ii]ndiana"
    r"|[Ii]owa"
    r"|[Kk]ansas|[Kk]entucky|[Ll]ouisiana|[Mm]aine|[Mm]aryland|[Mm]assachusetts"
    r"|[Mm]ichigan"
    r"|[Mm]innesota|[Mm]ississippi|[Mm]issouri|[Mm]ontana|[Nn]ebraska|[Nn]evada"
    r"|[Nn]ew[ \t]+(?:[Hh]ampshire|[Jj]ersey|[Mm]exico|[Yy]ork)"
    r"|[Nn]orth[ \t]+(?:[Cc]arolina|[Dd]akota)|[Oo]hio|[Oo]klahoma|[Oo]regon"
    r"|[Pp]ennsylvania|[Rr]hode[ \t]+[Ii]sland|[Ss]outh[ \t]+(?:[Cc]arolina"
    r"|[Dd]akota)"
    r"|[Tt]ennessee|[Tt]exas|[Uu]tah|[Vv]ermont|(?:[Ww]est[ \t]+)?[Vv]irginia"
    r"|[Ww]ashington"
    r"|[Ww]isconsin|[Ww]yoming"
    r"),?|(?:[Ii]n|[Ff]rom|[Nn]ear|to)[ \t]+(?!(?:Room|Page|Unit|Number|Route"
    r"|Highway|Building|Level)\b)"
    r"[A-ZÀ-ÖØ-Þ][A-Za-zÀ-ÖØ-öø-ɏ'’-]*"
    r"(?:[ \t]+[A-ZÀ-ÖØ-Þ][A-Za-zÀ-ÖØ-öø-ɏ'’-]*){0,2},?)[ \t]+\(?([0-9]{5}"
    r"(?:-[0-9]{4})?)(?![0-9A-Za-z_-]|[.,/][0-9])(?!" + _NOUN_NEXT + r")"
)
#: A ZIP in an address: right after the street, or after "in", a city or a state soon after.
_ZIP_IN_ADDRESS = re.compile(
    r"(?:(?<!\.)|(?=,))[ \t\r\n,]*(?:(?:(?:(?:[A-Z]\.)+|(?:[Ss]t|[Mm]t|[Ff]t|[Aa]pt"
    r"|[Ss]te|[Nn]o|[a-z])\."
    r"|[A-Za-zÀ-ÖØ-öø-ɏ][A-Za-zÀ-ÖØ-öø-ɏ'’-]*|[0-9]{1,4}[A-Za-z]?)[ \t\r\n,]+){0,4}?"
    r"(?:(?:(?:[A-Z]\.)+|(?!(?:The|Then|About|Over|Nearly|Almost|When|With|And|But"
    r"|So)\b)[A-ZÀ-ÖØ-Þ][A-Za-zÀ-ÖØ-öø-ɏ'’-]*)[ \t\r\n,]+"
    r"(?=\(?[0-9]{5}(?:-[0-9]{4})?(?!" + _PLURAL_NEXT +
    r"))|in[ \t\r\n,]+(?=\(?[0-9]{5}(?:-[0-9]{4})?(?!" + _NOUN_NEXT + r")))"
    r"|(?=\(?[0-9]{5}(?:-[0-9]{4})?(?!" + _NOUN_NEXT +
    r")))\(?([0-9]{5}(?:-[0-9]{4})?)(?![0-9A-Za-z_-]|[.,/][0-9])"
)
#: A bracketed ZIP within three words after a street address: "42 birch lane, akron (44301)".
_ZIP_NEAR_ADDRESS = re.compile(
    r"[ \t,]*(?:[A-Za-zÀ-ÖØ-öø-ɏ][A-Za-zÀ-ÖØ-öø-ɏ'’-]*[ \t,]+){1,3}?\(([0-9]{5}"
    r"(?:-[0-9]{4})?)(?=\)(?!" + _NOUN_NEXT + r"))"
)

#: Explicit age statements. Bare numbers are not ages; the phrasing is.
_AGE = re.compile(
    r"\b(?:(?:I\s+am|I'm|aged?|age(?:d)?\s+of)\s+)(\d{1,2})\b(?=\s*(?:years?\s+old)?)"
    r"|\b(\d{1,2})\s+years?\s+old\b",
    re.IGNORECASE,
)

#: A student, school, lunch or library number the sentence names as one: "my ID
#: number is 12345", "student # 4471023", "ID# 88213", "my ID at school is 12345",
#: "my student number, 4471023,". Only the digits are the
#: identifier; the cue stays as the writer's prose. A bare "ID" is a cue only
#: before a marker (number, no, #, :) or after a possessive, so "Boise, ID 83702"
#: stays a ZIP. Spaces and tabs only, so a newline ends the cue.
_STUDENT_ID = re.compile(
    r"\b(?:(?:student|school|lunch|pupil|library)[ \t]+"
    r"(?:id|i\.d\.|identification|number|num|no\.?|#|code)"
    r"|(?:my|his|her|their|your|our)[ \t]+(?:id|i\.d\.)"
    r"|(?:id|i\.d\.)(?=[ \t]*(?:number|num\b|no\b|#|:)))"
    r"(?:[ \t]*(?:number|num|no\.?|#|code))?"
    r"(?:[ \t]+(?:at|for|in)[ \t]+(?:school|lunch|class|the[ \t]+library))?"
    r"[ \t]*(?:(?:is|was|:|-|,)[ \t]*)*#?[ \t]*"
    r"([0-9]{4,10})(?![0-9A-Za-z_-]|[.,/][0-9])",
    re.IGNORECASE,
)

#: The same number with its cue after it, in the same sentence: "Put 4471023 on the
#: page, which is my student number." Only the digits are claimed.
_STUDENT_ID_TRAIL = re.compile(
    r"\b([0-9]{4,10})(?![0-9A-Za-z_-]|[.,/][0-9])"
    r"(?=[^.!?\n]{0,60}?\b(?:is|was)\s+(?:my|his|her|their|our)\s+"
    r"(?:student|school|lunch|pupil|library)\s+(?:id\b|i\.d\.|identification\b|number\b|num\b|no\b|code\b))",
    re.IGNORECASE,
)

#: A bare "ID" straight before its number ("Show me ID 4829173"). A state's "ID"
#: ("Boise, ID 83702", "boise id 83702") is told apart in code: see
#: :func:`_is_a_state_id`.
_STUDENT_ID_BARE = re.compile(
    r"\b(?:id|i\.d\.)[ \t]+([0-9]{4,10})(?![0-9A-Za-z_-]|[.,/][0-9])", re.IGNORECASE
)
#: A bare run of six to nine digits with no label at all ("I type 39397129 into the lunch
#: machine", "Login: 30193507"): too long for a year or a ZIP, and a student writes a
#: count that large with commas or words. Money ("$1000000") and a count the next word
#: names ("1000000 people") stay; a phone or a card claims its digits first.
_UNLABELLED_ID = re.compile(
    r"(?<![0-9A-Za-z_$£€.,/-])([0-9]{6,9})(?![0-9A-Za-z_%-]|[.,/][0-9])"
    r"(?![ \t]*(?:dollars?|bucks|cents|pounds?|euros?|people|persons|miles?|meters?|metres?"
    r"|kilometers?|km|feet|foot|inches|yards?|acres?|tons?|gallons?|liters?|years?|days?"
    r"|hours?|minutes?|seconds?|times|points?|views|followers|likes|subscribers|copies|votes"
    r"|users|kids|students|cells|degrees|percent|light)(?![a-z]))",
    re.IGNORECASE,
)
#: A city's last word and an optional comma, ending where the "ID" starts.
_CITY_BEFORE = re.compile(r"[A-Za-z]{2,},?[ \t]+$")
_NOT_A_CITY = frozenset(("me", "my", "the", "an", "his", "her", "their", "our", "your",
                         "is", "was", "use", "show", "see", "new", "this", "that", "with"))


def _is_a_state_id(text: str, start: int, digits: str) -> bool:
    """Whether "ID <digits>" at ``start`` is Idaho before a ZIP, not a student ID."""
    if len(digits) != 5:
        return False
    head = text[max(0, start - 30):start]
    city = _CITY_BEFORE.search(head)
    if city is None:
        return False
    return head.rstrip().endswith(",") or city.group(0).strip(" \t,").lower() not in _NOT_A_CITY


#: The cheap test that lets most essays skip :data:`_STUDENT_ID`: no run of
#: four digits, no student ID.
_FOUR_DIGITS = re.compile(r"[0-9]{4}")
_FIVE_DIGITS = re.compile(r"[0-9]{5}")

#: What a number pattern cannot match without. ``\d``, like theirs, reads any script's digits.
_ANY_DIGIT = re.compile(r"\d")
_DIGIT_RUN = re.compile(r"\d{4}")
_NEEDS_DIGIT_RUN = frozenset({_SSN, _PHONE})

#: URLs. Student essays cite them, and a personal profile URL is PII.
_URL = re.compile(
    r"\bhttps?://[^\s<>\"']+|\bwww\.[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+[^\s<>\"']*"
)

#: Anonymization markers somebody upstream already substituted for real PII.
#: Text arriving with these in it has *already been redacted*, so masking them
#: again is not a privacy win — it destroys information while adding none, which
#: is the definition of a no-op we should skip.
#:
#: The kinds are the closed set the ASAP corpus authors used, measured over the
#: full training set rather than taken from their documentation: 14 distinct
#: kinds across 64,166 occurrences (@CAPS 36,765 · @NUM 7,288 · @PERSON 6,106 ·
#: @LOCATION 3,734 · @ORGANIZATION 3,601 · @MONTH 2,918 · @DATE 1,895 ·
#: @PERCENT 958 · @TIME 535 · @MONEY 328 · @DR 17 · @STATE 12 · @CITY 8 ·
#: @EMAIL 1). Always uppercase, optionally numbered.
#:
#: Why this is in the shipped classifier and not just the eval harness: real
#: student prose contains none of these, so production behaviour is unchanged.
#: What changes is every measurement taken over ASAP text with redaction ON. A
#: model trained on that corpus saw these tokens at ~22 per essay; rewriting them
#: to {USERNAME} hands it a token it has never seen and moves its input away from
#: the training distribution, so an experiment run in that state measures the
#: rewrite rather than whatever it meant to vary.
_UPSTREAM_ANON_KINDS: tuple[str, ...] = (
    "CAPS", "NUM", "PERSON", "LOCATION", "ORGANIZATION", "MONTH", "DATE",
    "PERCENT", "TIME", "MONEY", "EMAIL", "STATE", "CITY", "DR",
)
_ANON_ALT: str = "|".join(_UPSTREAM_ANON_KINDS)

#: @handles. Requires the @ so it can't eat ordinary words, and a length floor
#: so it can't eat an email's local part (email runs first anyway). The
#: lookahead spares upstream anonymization markers; a genuine all-caps handle
#: colliding with one of those 14 words is the accepted cost, and it is the
#: right way round — a missed handle is one span, and eating @PERSON1 corrupts
#: every essay in the evaluation corpus.
_USERNAME = re.compile(
    rf"(?<![\w@.])@(?!(?:{_ANON_ALT})\d*\b)[A-Za-z0-9_]{{3,30}}\b"
)

#: Date of birth, explicitly labelled.
_MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"
#: The date that follows a DOB cue: numeric, "June 25, 2012" or "25 June 2012".
_DOB_DATE = (
    r"(?:\d{1,2}[/-]\d{1,2}[/-]\d{2,4}"
    rf"|{_MONTH}\s+\d{{1,2}}(?:st|nd|rd|th)?(?:,?\s+\d{{4}})?"
    rf"|\d{{1,2}}(?:st|nd|rd|th)?\s+(?:of\s+)?{_MONTH}(?:,?\s+\d{{4}})?)"
)
#: A leading DOB cue: "date of birth is", "birthdate:", "born on", "my birthday
#: was on", "came into the world on". The cue is masked with the date, as before.
_DOB_LEAD = (
    r"(?:(?:date\s+of\s+birth|birth\s*date|d\.?o\.?b\.?|birthday)(?:\s+(?:is|was))?(?:\s+on)?"
    r"|born(?:\s+on)?|came\s+into\s+(?:this|the)\s+world(?:\s+on)?)"
)
#: A trailing birth cue in the same clause: "June 3, 2011, the day I was born",
#: "6/3/2011 is my birthday". Only the date is masked; the cue stays as prose. The
#: cue must be first person, so "July 4, 1776, the nation was born" and a
#: biography's "he was born" stay.
_DOB_TRAIL = (
    r"(?=[^.!?\n]{0,60}?\b(?:(?:i\s+was|we\s+were)\s+born"
    r"|(?:my\s+(?:mom|mother|mum|parents?)\s+had|gave\s+birth\s+to)\s+me\b(?!\s+(?!(?:at|in)\b)[a-z])"
    r"|(?:is|was)\s+(?:my|our)\s+(?:birthday|b-?day|birth\s*date|date\s+of\s+birth))\b)"
)
_DOB = re.compile(
    rf"\b{_DOB_LEAD}\s*[:,]?\s*{_DOB_DATE}\b|\b(?=\d|[jfmasond]){_DOB_DATE}\b{_DOB_TRAIL}",
    re.IGNORECASE,
)
#: :data:`_DOB` by its leading cue alone, for a text without a word the trailing cue needs.
_DOB_LED = re.compile(rf"\b{_DOB_LEAD}\s*[:,]?\s*{_DOB_DATE}\b", re.IGNORECASE)
_HAD_ME = re.compile(r"had\s+me")


def _dob_trail_possible(folded: str) -> bool:
    """False only when :data:`_DOB_TRAIL` cannot match: read on :func:`_folded` text."""
    return ("born" in folded or "birth" in folded or "bday" in folded or "b-day" in folded
            or _HAD_ME.search(folded) is not None)


#: A date the clause before it names as the writer's birth: "The day I was born was
#: June 3, 2011", "the morning we were born is 6/3/2011". Only the date (group 1) is
#: claimed; the clause stays as prose.
_DOB_CLAUSE = re.compile(
    r"\b(?:day|date|night|morning)\s+(?:that\s+)?(?:i\s+was|we\s+were)\s+born\s+(?:was|is)"
    rf"(?:\s+on)?\s+({_DOB_DATE})\b",
    re.IGNORECASE,
)


def _luhn_ok(digits: str) -> bool:
    """Luhn checksum. Cuts the card pattern's false positives on long numbers."""
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = ord(ch) - 48
        if i % 2:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


#: The two structured patterns that run BEFORE identity interpolation, because
#: their match text can legitimately *contain* the writer's own name:
#: ``first.last@district.org`` and a profile URL ending in a name slug. Identity
#: interpolation is a literal-name substitution, so running it first left these
#: shredded rather than masked — ``{NAME_2}.{NAME_1}{USERNAME_1}.k12.oh.us``
#: instead of ``{EMAIL_1}``, with the domain tail surviving in the clear and the
#: span unrestorable on the round trip.
#:
#: Putting them first is safe in the direction that matters, and that asymmetry
#: is the whole argument. Both are anchored on structure a name cannot supply —
#: EMAIL needs an ``@`` and a dotted TLD, URL needs a scheme or a ``www.`` — so
#: neither can reach into prose and take a bare surname out of it. The general
#: ordering rule below is unchanged: patterns that *could* eat a name out of
#: running text still run after identity.
_STRUCTURED_BEFORE_IDENTITY: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("{EMAIL}", _EMAIL),
    ("{URL}", _URL),
)

#: (placeholder, pattern) in application order, running AFTER identity
#: interpolation. CARD is handled separately because it needs the Luhn gate.
#:
#: Every pattern here is either bare digits (SSN, IP, PHONE) or loose enough to
#: swallow a surname it should not (ADDRESS matches four capitalised words before
#: a street suffix), which is exactly why identity goes first. Numbering is
#: unaffected by where a pattern sits in these two tuples: the minter counts per
#: kind, so ``{EMAIL_1}`` is the first email whether emails are matched before or
#: after names.
_STRUCTURED: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("{US_SOCIAL_SECURITY_NUMBER}", _SSN),
    ("{IP_ADDRESS}", _IP),
    ("{PHONE}", _PHONE),
    ("{ADDRESS}", _ADDRESS),
    ("{DATE_OF_BIRTH}", _DOB),
    ("{USERNAME}", _USERNAME),
)


# ---------------------------------------------------------------------------
# Identity interpolation — the leg regex alone cannot do.
# ---------------------------------------------------------------------------

#: Given names that are also ordinary English words. A bare first-name match on
#: one of these destroys prose ("Will you go", "the Art of war", "a Grace
#: period"), so a standalone occurrence of one is left alone; the full name and
#: the surname still mask. Skewed toward over-inclusion on purpose: a missed
#: first name is one span, a wrongly-masked common word corrupts every essay
#: that uses it.
_AMBIGUOUS_GIVEN_NAMES = frozenset(
    {
        "art", "bill", "brook", "chase", "dawn", "drew", "faith", "frank",
        "grace", "grant", "hope", "jack", "joy", "june", "mark", "may",
        "mercy", "miles", "nick", "pat", "patience", "penny", "rich",
        "robin", "rose", "sky", "summer", "sunny", "trinity", "will", "wills",
    }
)

#: Surnames common enough as words to need the same treatment.
_AMBIGUOUS_SURNAMES = frozenset({"young", "white", "black", "green", "brown",
                                 "king", "moore", "price", "rich", "stone"})


@dataclass(frozen=True)
class StudentIdentity:
    """Who wrote the essay, so their own PII can be masked exactly.

    ``first_name`` / ``last_name`` come from the student's account;
    ``school_name`` from the LEA associated with their teacher. Every field is
    optional — an absent field simply contributes no patterns, so a caller that
    knows only the surname still gets the surname masked.
    """

    first_name: str | None = None
    last_name: str | None = None
    school_name: str | None = None
    #: Extra strings to mask verbatim (preferred names, a district name, a
    #: second surname). Masked as {NAME} unless the caller says otherwise.
    extra_names: tuple[str, ...] = field(default_factory=tuple)

    def is_empty(self) -> bool:
        return not any(
            (self.first_name, self.last_name, self.school_name, self.extra_names)
        )


#: Possessive tails, straight and curly. A word processor turns every
#: apostrophe curly, so the straight forms alone miss the majority of real
#: prose; ``name_candidates`` folds both and this has to agree with it.
#: ``s'`` is the plural-family form ("the Delacroix-Whitfields' house").
_POSSESSIVE_TAIL = r"(?:['’]s|s['’])?"


def _literal_boundaries(literal: str) -> tuple[str, str]:
    """Leading and trailing boundary assertions appropriate to ``literal``.

    ``\\b`` is a boundary only when there is a word character beside it, so a
    literal *ending* in punctuation — "O'Brien (Jr.)", which is exactly the
    shape roster data arrives in — can never satisfy a trailing ``\\b`` and
    silently matches nothing at all. Asserting only on the side that has a word
    character to assert against masks that literal, and is identical to ``\\b``
    for every literal that does not, which is why this is not a behaviour
    change for ordinary names.

    The cost is that a punctuation-edged literal is no longer protected from
    matching mid-token on that side. Nothing better is available: the boundary
    that would protect it is the one that cannot hold.
    """
    lead = r"(?<!\w)" if _is_word_char(literal[:1]) else ""
    trail = r"(?!\w)" if _is_word_char(literal[-1:]) else ""
    return lead, trail


def _is_word_char(ch: str) -> bool:
    """``\\w`` as Python's ``re`` sees it, for a single character."""
    return bool(ch) and (ch.isalnum() or ch == "_")


def _word_pattern(literal: str) -> re.Pattern[str]:
    """Case-insensitive whole-token match for a literal, possessive-tolerant.

    A bare boundary mis-handles a trailing apostrophe-s, which is exactly how a
    name appears in student prose ("Sarah's essay"), so the possessive is part
    of the match and gets masked with the name.
    """
    lead, trail = _literal_boundaries(literal)
    escaped = re.escape(literal)
    # The lead is asserted after the literal, so the engine skips ahead to the literal.
    behind = rf"(?<!\w{escaped})" if lead else ""
    return re.compile(
        rf"{escaped}{behind}{_POSSESSIVE_TAIL}{trail}", re.IGNORECASE
    )


def _school_acronym(name: str) -> str | None:
    """``"Lincoln High School"`` → ``"LHS"``. None when it would be too short.

    Students write the acronym far more often than the full name, and a
    two-letter acronym collides with ordinary words and state codes.
    """
    initials = [w[0] for w in re.findall(r"[A-Za-z][\w'-]*", name) if w]
    acronym = "".join(initials).upper()
    return acronym if len(acronym) >= 3 else None


def identity_patterns(
    identity: StudentIdentity,
) -> list[tuple[str, re.Pattern[str]]]:
    """Patterns masking this student's own identifying strings.

    Ordered most-specific-first: the full name is matched before either part of
    it, so "Jane Quincy-Adams" becomes one ``{NAME}`` rather than two adjacent
    placeholders.
    """
    out: list[tuple[str, re.Pattern[str]]] = []
    first = _ws.strip(identity.first_name or "")
    last = _ws.strip(identity.last_name or "")
    school = _ws.strip(identity.school_name or "")

    if first and last:
        out.append(("{NAME}", _word_pattern(f"{first} {last}")))
        # "Adams, Jane" — the roster/header order.
        out.append(("{NAME}", _word_pattern(f"{last}, {first}")))

    if last and last.lower() not in _AMBIGUOUS_SURNAMES:
        out.append(("{NAME}", _word_pattern(last)))
    if first and first.lower() not in _AMBIGUOUS_GIVEN_NAMES:
        out.append(("{NAME}", _word_pattern(first)))

    for extra in identity.extra_names:
        extra = _ws.strip(extra)
        if extra:
            out.append(("{NAME}", _word_pattern(extra)))

    if school:
        out.append(("{SCHOOL}", _word_pattern(school)))
        acronym = _school_acronym(school)
        if acronym:
            # Case-SENSITIVE for the acronym: lowercasing it would match
            # ordinary words ("lhs" is not a word, but "was"/"his"-shaped
            # three-letter acronyms are a real hazard).
            out.append(("{SCHOOL}", re.compile(rf"\b{re.escape(acronym)}\b")))

    return out


# ---------------------------------------------------------------------------
# The classifier
# ---------------------------------------------------------------------------


#: The kinds the name pass emits. With all three skipped it does not run.
_NAME_PASS_KINDS: frozenset[str] = frozenset({"NAME", "LOCATION", "ORGANIZATION"})


@dataclass
class LocalRedactionResult:
    text: str
    n_masked: int
    #: ``{placeholder: original}`` for this document — what restore needs. Falls
    #: out of numbering for free, and is empty when numbering is off because an
    #: unnumbered map cannot be inverted: one ``{NAME}`` stands for everybody.
    restore_map: dict[str, str] = field(default_factory=dict)

    @property
    def intervened(self) -> bool:
        return self.n_masked > 0

    def restore(self, text: str) -> str:
        """Put the originals back. Longest placeholder first, so ``{NAME_1}``
        cannot be partially consumed while ``{NAME_11}`` is pending."""
        for placeholder in sorted(self.restore_map, key=len, reverse=True):
            text = text.replace(placeholder, self.restore_map[placeholder])
        return text


class LocalNameClassifier:
    """Regex + interpolated-identity PII masker. Free, offline, deterministic.

    Construct one per request (identity is per-student) and reuse it for the
    inbound and outbound passes.

    Third-party names — a classmate, a relative, a teacher — need
    ``candidates=True``, which turns on generation from the text itself
    (:mod:`vicary.name_candidates`) plus a notability filter. It is
    **off by default** and that is a sequencing decision, not caution for its own
    sake: generation without a notability oracle masks every public figure a
    student writes *about*, so precision on the fixture's KEEP spans goes to zero.
    Turn it on with an oracle, or turn it on knowingly for the inbound path where
    over-masking is distributionally native (see the module docstring in
    ``name_candidates``).
    """

    def __init__(
        self,
        identity: StudentIdentity | None = None,
        *,
        candidates: bool = False,
        notable: NotabilityOracle | None = None,
        topical: frozenset[str] = frozenset(),
        given_name: GivenNameOracle | None = None,
        given_name_corroboration: GivenNameOracle | None = None,
        title: TitleOracle | None = None,
        title_prefix: TitleOracle | None = None,
        settlement: SettlementOracle | None = None,
        corroborate: bool = True,
        notability_tier: NotabilityTierOracle | None = None,
        number_placeholders: bool = True,
        headings_are_orthographic: bool = True,
        relation_refusal: bool = True,
        title_relation_refusal: bool = True,
        literary_cue_window: int | None = DEFAULT_LITERARY_CUE_WINDOW,
        sources: SourceAllowlist | None = None,
        detector_modes: Mapping[str, str] | None = None,
        candidate_source: CandidateSource | None = None,
        place_of_birth_keep: str = DEFAULT_PLACE_OF_BIRTH_KEEP,
        full_name_min_sitelinks: int = DEFAULT_FULL_NAME_MIN_SITELINKS,
    ) -> None:
        self.identity = identity or StudentIdentity()
        self.candidates = candidates
        self.notable = notable
        #: Keeps a bare surname the document itself established — "Wright" where
        #: "Richard Wright" is also present and kept. On by default because the
        #: alternative is destroying the author an essay is about; overridable so
        #: the two arms stay separately measurable.
        self.corroborate = corroborate
        #: Which tier a kept name resolved to. Corroboration needs it because
        #: only a human full name may license a bare surname.
        self.notability_tier = notability_tier
        #: Emit {NAME_1} rather than {NAME}, so masking is reversible. On by
        #: default: unnumbered output round-tripped 36% of injected essays.
        self.number_placeholders = number_placeholders
        #: Treats a section heading's capitals as required by title case rather
        #: than chosen by the writer. Headings are the bulk of over-firing on real
        #: student prose ("Horses", "Horse Movement", "Breeds I Like"). On by
        #: default; overridable so the arm stays measurable.
        self.headings_are_orthographic = headings_are_orthographic
        #: Refuses corroboration for a bare surname the local context marks as
        #: someone in the writer's life — the neighbour who shares a famous
        #: person's surname. On by default; overridable so the arm stays measurable.
        self.relation_refusal = relation_refusal
        #: Refuses a title-tier keep when a first-person relation is attached
        #: to the name — the neighbour whose name is also a novel. On by
        #: default; overridable so the arm stays measurable.
        self.title_relation_refusal = title_relation_refusal
        #: How near a genre word must be to keep a bare literary name, in words;
        #: ``None`` accepts one anywhere in the document.
        self.literary_cue_window = check_literary_cue_window(literary_cue_window)
        self.sources = sources
        self.candidate_source = candidate_source
        self.place_of_birth_keep = check_place_of_birth_keep(place_of_birth_keep)
        self.full_name_min_sitelinks = check_full_name_min_sitelinks(full_name_min_sitelinks)
        #: Entity type -> ``on``/``skip``/``keep`` (:mod:`vicary.categories`).
        #: Absent, every type is on: the classifier never reads the environment;
        #: :class:`~vicary.redaction.Redactor` resolves it. Re-resolved so a
        #: misspelt type or mode refuses here as it would in the Redactor.
        self.detector_modes: dict[str, str] = categories.resolve(
            detector_modes if detector_modes is not None else {}
        )
        #: Turns on the lowercase route through candidate generation, which is
        #: the only one that reaches a student who writes without capitals.
        self.given_name = given_name
        #: The same tier at its permissive floor, read only by the
        #: sentence-initial corroboration rule. None leaves that rule reading
        #: ``given_name``, which is the pre-dial behaviour.
        self.given_name_corroboration = given_name_corroboration
        #: Keeps the books, films and characters a student writes *about*. The
        #: notability tier holds real people only, so without this every work
        #: title and fictional character is redacted.
        self.title = title
        #: Cheap prefilter for the title scan; see gazetteer.title_heads.
        self.title_prefix = title_prefix
        #: Types a masked town ``{LOCATION}`` rather than ``{NAME}``. The only
        #: oracle here that decides no verdict — a settlement redacts either way,
        #: and this decides which mask the student reads.
        self.settlement = settlement
        #: Names the assignment prompt or source passage supplies. Topical by
        #: construction, so exact, free and zero-false-positive — the first rung
        #: of the notability filter, ahead of any gazetteer.
        self.topical = topical
        # Identity patterns run early: a name is the span most likely to be
        # partially consumed by a looser pattern (an address line can swallow a
        # surname), and masking it first makes that impossible.
        #
        # Early, not first. Email and URL precede it, because those two are the
        # patterns whose own match text contains a name — see
        # `_STRUCTURED_BEFORE_IDENTITY` for why that direction is the safe one.
        self._patterns: list[tuple[str, re.Pattern[str]]] = [
            *_STRUCTURED_BEFORE_IDENTITY,
            *identity_patterns(self.identity),
            *_STRUCTURED,
        ]

    @staticmethod
    def _kind(placeholder: str) -> str:
        """``"{NAME}"`` -> ``"NAME"``. The pattern tables carry the braced form."""
        return placeholder.strip("{}")

    def mask(
        self, text: str, extra_keep: frozenset[str] = frozenset()
    ) -> LocalRedactionResult:
        """Replace every detected span with a typed ``{PLACEHOLDER}``.

        ``extra_keep`` is unioned with :attr:`topical` for this call only. It
        carries per-document evidence the constructor cannot know — see
        :meth:`Redactor.carried_keeps`.
        """
        if not text:
            return LocalRedactionResult(text=text, n_masked=0)

        # The structured detectors read the writer's text and report spans; an
        # overlap goes to whichever pass is listed first. Pass order is
        # precedence, not sequencing: no pattern reads another's placeholder.
        spans: list[tuple[int, int, str]] = []

        modes = self.detector_modes

        def _claim(start: int, end: int, kind: str) -> None:
            # A skipped type never ran, so it claims nothing and a later pass may
            # mask the same text. A kept type claims its span like any other.
            if modes.get(kind, categories.ON) == categories.SKIP:
                return
            if not any(start < e and s < end for s, e, _ in spans):
                spans.append((start, end, kind))

        # Identity patterns run early: a name is the span most likely to be
        # partially claimed by a looser pattern (an address line can swallow a
        # surname). Email and URL precede it — see _STRUCTURED_BEFORE_IDENTITY.
        dob_led_only = not _dob_trail_possible(_folded(text))
        any_digit = _ANY_DIGIT.search(text) is not None
        digit_run = any_digit and _DIGIT_RUN.search(text) is not None
        for placeholder, pattern in self._patterns:
            if not digit_run and pattern in _NEEDS_DIGIT_RUN or not any_digit and pattern is _IP:
                continue
            if dob_led_only and pattern is _DOB:
                pattern = _DOB_LED
            for m in pattern.finditer(text):
                _claim(m.start(), m.end(), self._kind(placeholder))

        # IBAN and VIN claim only on a valid checksum. They run before cards so a
        # spaced IBAN's digit groups are not taken as a Luhn-passing card.
        for start, end in identifiers.iban_spans(text):
            _claim(start, end, "INTERNATIONAL_BANK_ACCOUNT_NUMBER")
        for start, end in identifiers.vin_spans(text):
            _claim(start, end, "VEHICLE_IDENTIFICATION_NUMBER")

        # A street address written in lowercase, after the cased pattern had its turn.
        for m in _ADDRESS_LC.finditer(text):
            confirmed = bool(_ADDRESS_CUE_BEFORE_LC.search(text[max(0, m.start() - 30):m.start()])
                             or _ADDRESS_CONFIRMED_AFTER_LC.match(text, m.end(2)))
            if _lowercase_address_ok(m.group(1), m.group(2), confirmed):
                _claim(m.start(), m.end(), "ADDRESS")
                z = _ZIP_AFTER_ADDRESS.match(text, m.end(), m.end() + 40)
                if z is not None:
                    _claim(z.start(1), z.end(1), "ZIP_CODE")
                # The address may take its sentence's period ("crest."), or end in an abbreviation's
                # ("oak st."): look from its start, which holds no sentence end.
                limit = _address_block_limit(text, m.start(), m.end() + 80)
                c = _CITY_STATE_ZIP_LC.search(text, m.end(), limit)
                if c is not None:
                    _claim(c.start("city"), c.end("city"), "ADDRESS")
                    _claim(c.start("zip"), c.end("zip"), "ZIP_CODE")
                t = _ADDRESS_CITY_TAIL_LC.match(text, m.end())
                if t is not None and _lowercase_town(t.group(1)):
                    _claim(t.start(1), t.end(1), "ADDRESS")
                t = _CITY_STATE_LINE_LC.match(text, m.end())
                if t is not None and _lowercase_town(t.group(1)):
                    _claim(t.start(1), t.end(1), "ADDRESS")
                for start, end in _sentence_towns(text, m.end(), limit):
                    _claim(start, end, "ADDRESS")

        # A cased address's town later in its sentence or block: "537 Stark Summit in
        # Dominicmouth before the 12th", "Suite 195\nDouglasberg OR". Read on a lowercased copy.
        lowered = text.lower()
        if len(lowered) == len(text):
            for m in _ADDRESS.finditer(text):
                limit = _address_block_limit(lowered, m.start(), m.end() + 80)
                t = _CITY_STATE_LINE_LC.match(lowered, m.end())
                towns = (
                    [(t.start(1), t.end(1))]
                    if t is not None and _lowercase_town(t.group(1))
                    else []
                )
                for start, end in [*towns, *_sentence_towns(lowered, m.end(), limit)]:
                    if text[start].isupper():
                        _claim(start, end, "ADDRESS")

        for m in _DOB_CLAUSE.finditer(text):
            _claim(m.start(1), m.end(1), "DATE_OF_BIRTH")

        # Any other full date from the last 64 years may be a birth date with no cue
        # ("My mom wrote 3/14/2011 in my baby book"), unless the sources print it.
        source_dates = self.sources.dates if self.sources is not None else frozenset()
        for start, end, date in dates.full_dates(text):
            if dates.is_recent(date) and date not in source_dates:
                _claim(start, end, "DATE_OF_BIRTH")

        # Cards need the Luhn gate.
        for m in _CARD_CANDIDATE.finditer(text):
            if _luhn_ok(re.sub(r"\D", "", m.group(0))):
                _claim(m.start(), m.end(), "CREDIT_DEBIT_CARD_NUMBER")

        # A cued student ID before ZIP, which would take "My ID number is
        # 12345." for a ZIP. Only the digits are claimed.
        if _FOUR_DIGITS.search(text) is not None:
            for m in _STUDENT_ID.finditer(text):
                _claim(m.start(1), m.end(1), "STUDENT_ID")
            for m in _STUDENT_ID_TRAIL.finditer(text):
                _claim(m.start(1), m.end(1), "STUDENT_ID")
            for m in _STUDENT_ID_BARE.finditer(text):
                if not _is_a_state_id(text, m.start(), m.group(1)):
                    _claim(m.start(1), m.end(1), "STUDENT_ID")
            for m in _UNLABELLED_ID.finditer(text):
                _claim(m.start(1), m.end(1), "STUDENT_ID")

        # ZIP and AGE come last: both are bare digits and would otherwise claim
        # characters belonging to a phone, SSN, card or street address.
        for m in _ZIP.finditer(text) if digit_run else ():
            _claim(m.start(), m.end(), "ZIP_CODE")
        if _FIVE_DIGITS.search(text) is not None:
            for cue in (_ZIP_AFTER_CUE, _ZIP_BEFORE_CUE, _ZIP_AFTER_PLACE):
                for m in cue.finditer(text):
                    _claim(m.start(1), m.end(1), "ZIP_CODE")
            for _, end, kind in tuple(spans):
                if kind != "ADDRESS":
                    continue
                z = _ZIP_IN_ADDRESS.match(text, end) or _ZIP_NEAR_ADDRESS.match(text, end)
                if z is not None:
                    _claim(z.start(1), z.end(1), "ZIP_CODE")

        # Only the digits are the age; "I am … years old" is the student's prose.
        for m in _AGE.finditer(text) if any_digit else ():
            digits = re.search(r"\d{1,2}", m.group(0))
            if digits is not None:
                _claim(m.start() + digits.start(), m.start() + digits.end(), "AGE")

        # ONE minter for the whole document, shared with the name pass, so
        # {NAME_1} never means two people. Minting in claim order (pass by pass,
        # left to right within a pass) keeps every index where it was.
        minter = PlaceholderMinter(number=self.number_placeholders)
        masked_spans = [(s, e, kind) for s, e, kind in spans
                        if modes.get(kind, categories.ON) != categories.KEEP]
        rendered = {s: minter.mint(kind, text[s:e]) for s, e, kind in masked_spans}
        # Two texts out of one splice. `masked` is the output, a kept span left as
        # written. `reading` is what the name pass reads: a kept span stands there
        # as its bare ``{KIND}``, unminted, so a kept URL or email is no more prose
        # to the name pass than a masked one. With nothing kept they are one text.
        pieces: list[str] = []
        reading_pieces: list[str] = []
        #: (start, end) of each kept span in `reading`, and the output's offset
        #: minus the reading's just past it.
        kept_tokens: list[tuple[int, int, int]] = []
        reading_at = 0
        shift = 0
        cursor = 0
        for s, e, kind in sorted(spans):
            gap = text[cursor:s]
            reading_at += len(gap)
            if s in rendered:
                pieces += [gap, rendered[s]]
                reading_pieces += [gap, rendered[s]]
                reading_at += len(rendered[s])
            else:
                token = "{" + kind + "}"
                pieces += [gap, text[s:e]]
                reading_pieces += [gap, token]
                shift += (e - s) - len(token)
                kept_tokens.append((reading_at, reading_at + len(token), shift))
                reading_at += len(token)
            cursor = e
        pieces.append(text[cursor:])
        reading_pieces.append(text[cursor:])
        masked = "".join(pieces)
        reading = "".join(reading_pieces) if kept_tokens else masked

        # Names read the text with structured spans already replaced: a URL or
        # email is not prose, and "www.Google.com" must not corroborate
        # "Google" as a name. Running last also means a broad capitalised-word
        # match can never claim part of an address or an email's local part.
        names: list[Candidate] = []
        skipped = frozenset(kind for kind in _NAME_PASS_KINDS
                            if modes.get(kind, categories.ON) == categories.SKIP)
        if self.candidates and skipped != _NAME_PASS_KINDS:
            names = candidates_to_mask(
                reading,
                notable=bound(self.notable),
                keep=self.topical | extra_keep,
                given_name=bound(self.given_name),
                given_name_corroboration=bound(self.given_name_corroboration),
                title=bound(self.title),
                title_prefix=bound(self.title_prefix),
                settlement=bound(self.settlement),
                corroborate=self.corroborate,
                notability_tier=bound(self.notability_tier),
                headings_are_orthographic=self.headings_are_orthographic,
                relation_refusal=self.relation_refusal,
                title_relation_refusal=self.title_relation_refusal,
                literary_cue_window=self.literary_cue_window,
                sources=self.sources,
                skip_kinds=skipped,
                candidate_source=self.candidate_source,
                place_of_birth_keep=self.place_of_birth_keep,
                full_name_min_sitelinks=self.full_name_min_sitelinks,
                # A literary cue's distance is the writer's, not the placeholders'.
                literary_text=(literary_reading(text, [(s, e) for s, e, _ in spans])
                               if spans else None),
            )
            # A kept kind won its overlaps and stays as written; a candidate
            # inside a kept structured span is part of text already exempted.
            names = [
                c for c in names
                if modes.get(c.kind, categories.ON) != categories.KEEP
                and not any(c.start < te and ts < c.end for ts, te, _ in kept_tokens)
            ]
            # Right to left, non-overlapping: the order names are numbered in,
            # and earlier offsets stay valid as the text changes length.
            for c in names:
                offset = next((sh for _, te, sh in reversed(kept_tokens)
                               if te <= c.start), 0)
                start, end = c.start + offset, c.end + offset
                masked = (masked[:start] + minter.mint(c.kind, c.text)
                          + masked[end:])

        return LocalRedactionResult(text=masked,
                                    n_masked=len(masked_spans) + len(names),
                                    restore_map=minter.assigned)
