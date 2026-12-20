"""Measure which English words are written lower case far more often than capitalised.

Builds ``common_lower_case_words``, the lexicon a candidate rule consults before it
reads a lone sentence-initial capital as a name: "Laughter played a big role" is
an ordinary word whose capital is the sentence's, not the writer's testimony.

Membership is measured, never authored, so no word is in or out by somebody's
sense of what is common. For each case-folded word it counts the lower-case uses
and the Title-case uses in the middle of a sentence (a previous word, and no
sentence end, colon, semicolon, quote or newline between them) — the one position
where a capital is a choice rather than orthography. A word is a member when:

- at most 1 in 20 of those uses is capitalised, and the one-sided 95% Wilson upper
  bound on that share is at most 1 in 4, so a word seen a handful of times cannot
  get in on a lucky zero;
- for a word some gazetteer tier also holds (given name, place, iconic short name,
  literary name, demonym), at most 1 in 100, with an upper bound of 1 in 20.
  "Will" and "Hope" clear that; "Don" and "Bob" do not.

The corpora are operator-supplied and never committed:

- Persuade 2.0 (train), 6-12 grade argumentative essays, the writing vicary reads,
  less every essay the ``persuade-20`` gate corpus measures;
- CLEAR, ~4,700 edited reading-passage excerpts, for words student essays rarely use.

ASAP-AES is not read at all. Its anonymiser replaced capitalised words with
``@CAPS``/``@PERSON`` tags (about 26,000 in sets 1-7), which censors exactly the
mid-sentence capitals this measures and would bias every share toward lower case;
and its set 8 is a gate corpus, which a lexicon must not be fitted on.

The same counts build ``name_words_written_lower_case``, a much looser list: the
single-token name-tier entries the corpora write lower case at least
``LONE_MIN_LOWER`` times and at least as often as capitalised mid-sentence
("grace", "joy", "mark", "rose"). A document with no capitalisation signal at all
gives a lone lower-case given name ("help from elias") nothing to tell it from such
a word, so that rule masks only names off this list. "john" (16 lower, 357
capitalised: students dropping a capital) stays a name.
"""

from __future__ import annotations

import csv
import html
import io
import json
import math
import re
import zipfile
from collections import Counter
from pathlib import Path

from vicary_build import config, gazetteer, lexicon

#: A word, with internal apostrophes kept so "don't" never counts as "don".
_TOKEN = re.compile(r"[A-Za-z]+(?:['’][A-Za-z]+)*")
#: What may not stand between two words for the second to be mid-sentence.
_BOUNDARY = re.compile(r"[.!?:;\n\"“”]")
#: One-sided 95%.
_Z = 1.6449
#: (largest capital share, largest upper bound on it), per kind of word.
PLAIN_BAR = (0.05, 0.25)
TIER_BAR = (0.01, 0.05)
#: The tiers whose single-token entries count as "a name vicary knows".
_NAME_TIERS = ("given", "place", "short", "literary", "demonym")
#: Lower-case uses a name word needs before it counts as written lower case.
LONE_MIN_LOWER = 3


def persuade_texts(source: Path, exclude: frozenset[str]) -> list[str]:
    """Each Persuade essay once (the CSV repeats it per discourse row), less ``exclude``."""
    if source.suffix == ".zip":
        archive = zipfile.ZipFile(source)
        member = next(n for n in archive.namelist() if n.endswith(".csv"))
        handle = io.TextIOWrapper(archive.open(member), encoding="utf-8")
    else:
        handle = source.open(encoding="utf-8")
    csv.field_size_limit(1 << 30)
    seen: set[str] = set()
    texts = []
    with handle:
        for row in csv.DictReader(handle):
            key = row["essay_id_comp"]
            if key not in seen:
                seen.add(key)
                if key not in exclude:
                    texts.append(row["full_text"])
    return texts


def clear_texts(source: Path) -> list[str]:
    """The CLEAR excerpts: the workbook's long shared strings, read with the stdlib."""
    xml = zipfile.ZipFile(source).read("xl/sharedStrings.xml").decode("utf-8")
    texts = []
    for item in re.findall(r"<si>(.*?)</si>", xml, re.S):
        text = html.unescape("".join(re.findall(r"<t[^>]*>(.*?)</t>", item, re.S)))
        if len(text) > 400 and " the " in text:
            texts.append(text)
    return texts


def count(texts: list[str]) -> tuple[Counter, Counter]:
    """``(lower-case uses, mid-sentence Title-case uses)`` per case-folded word."""
    lower: Counter = Counter()
    capital: Counter = Counter()
    for text in texts:
        previous_end = None
        for match in _TOKEN.finditer(text):
            word = match.group(0)
            gap = None if previous_end is None else text[previous_end:match.start()]
            previous_end = match.end()
            if word.islower():
                lower[word.lower()] += 1
            elif (word[0].isupper() and (len(word) == 1 or word[1:].islower()) and gap is not None
                  and not _BOUNDARY.search(gap)):
                capital[word.lower()] += 1
    return lower, capital


def upper_bound(capitals: int, uses: int) -> float:
    """One-sided 95% Wilson upper bound on a capital share of ``capitals / uses``."""
    share = capitals / uses
    centre = share + _Z * _Z / (2 * uses)
    spread = _Z * math.sqrt(share * (1 - share) / uses + _Z * _Z / (4 * uses * uses))
    return (centre + spread) / (1 + _Z * _Z / uses)


def is_member(lower: int, capital: int, *, named: bool) -> bool:
    uses = lower + capital
    if uses == 0:
        return False
    share_bar, bound_bar = TIER_BAR if named else PLAIN_BAR
    return capital / uses <= share_bar and upper_bound(capital, uses) <= bound_bar


def name_tokens() -> frozenset[str]:
    """Single-token entries of the shipped gazetteer's name tiers."""
    _, _, tiers = gazetteer.read_asset(config.DATA_DIR / gazetteer.ASSET_NAME)
    return frozenset(key for tier in _NAME_TIERS for key in tiers.get(tier, ())
                     if " " not in key)


def measure(
    persuade: Path, clear: Path, exclude_profile: Path
) -> tuple[list[str], list[str], dict]:
    exclude = frozenset(e["id"] for e in json.loads(exclude_profile.read_text())["essays"])
    lower: Counter = Counter()
    capital: Counter = Counter()
    stats = {}
    for label, texts in (("persuade", persuade_texts(persuade, exclude)),
                         ("clear", clear_texts(clear))):
        low, cap = count(texts)
        lower.update(low)
        capital.update(cap)
        stats[label] = len(texts)
    named = name_tokens()
    members = sorted(w for w in set(lower) | set(capital)
                     if "'" not in w and "’" not in w
                     and is_member(lower[w], capital[w], named=w in named))
    lowered = sorted(w for w in named
                     if lower[w] >= LONE_MIN_LOWER and lower[w] >= capital[w])
    return members, lowered, stats


def render_lowered(lowered: list[str], stats: dict) -> str:
    head = [
        "#!lexicon 1",
        f"#!list {lexicon.NAME_WORDS_LOWER_CASE} {len(lowered)}",
        "# Single-token name-tier words the corpora write lower case at least",
        f"# {LONE_MIN_LOWER} times and at least as often as capitalised mid-sentence.",
        "# MEASURED, not authored: regenerate with `python -m vicary_build",
        "# common-words`, never by hand. Method in asset/vicary_build/casing.py.",
        f"# Corpora: Persuade 2.0 train ({stats['persuade']} essays, less the",
        f"# persuade-20 gate essays) and CLEAR ({stats['clear']} excerpts).",
    ]
    return "\n".join(head + lowered) + "\n"


def render(members: list[str], stats: dict) -> str:
    head = [
        "#!lexicon 1",
        f"#!list {lexicon.COMMON_LOWER_CASE} {len(members)}",
        "# English words written lower case far more often than capitalised",
        "# mid-sentence. MEASURED, not authored: regenerate with",
        "# `python -m vicary_build common-words`, never by hand. Method, bars and the",
        "# reasons ASAP-AES is not read are in asset/vicary_build/casing.py.",
        f"# Corpora: Persuade 2.0 train ({stats['persuade']} essays, less the",
        f"# persuade-20 gate essays) and CLEAR ({stats['clear']} excerpts).",
        f"# Bars: capital share <= {PLAIN_BAR[0]} with a 95% upper bound <= {PLAIN_BAR[1]};",
        f"# <= {TIER_BAR[0]} and <= {TIER_BAR[1]} for a word a gazetteer name tier holds.",
    ]
    return "\n".join(head + members) + "\n"


def write(persuade: Path, clear: Path, exclude_profile: Path) -> tuple[Path, int]:
    members, lowered, stats = measure(persuade, clear, exclude_profile)
    target = lexicon.lexicon_path(lexicon.COMMON_LOWER_CASE)
    target.write_text(render(members, stats), encoding="utf-8")
    lexicon.lexicon_path(lexicon.NAME_WORDS_LOWER_CASE).write_text(
        render_lowered(lowered, stats), encoding="utf-8")
    return target, len(members)
