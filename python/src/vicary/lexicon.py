"""Read a language-neutral word list that ships beside the gazetteer.

The stoplist used to be a literal in :mod:`vicary.name_candidates`, which was
fine while there was one front door. With three, a hand-transliterated word list
is a second detector wearing the first one's name: the divergence shows up as
prose corruption in one language and not the others, and no parity check on
*masked output* would catch it, because a stop word going missing changes what
gets masked in essays nobody put in a fixture.

So the list is authored once, language-neutrally, under ``asset/lexicon/`` in the
repository, and vendored into each package the same way the gazetteer is. The
build mechanism owns the file; every front door just reads it.

Format
------
``#!`` lines are directives, ``#`` lines are comments, blank lines are skipped,
and every other line contributes whitespace-separated words. One directive is
required::

    #!lexicon 1               format version
    #!list <name> <count>     the list's name, and its DISTINCT word count

The count is asserted, not trusted. A short read here makes the redactor **more**
aggressive — fewer stop words means more capitalised ordinary words become name
candidates — which looks privacy-safe, corrupts prose, and passes any check that
only asks whether something was masked. Same reasoning as the gazetteer's
per-tier counts; same failure mode if it is skipped.
"""

from __future__ import annotations

from pathlib import Path

from vicary import _whitespace as _ws
from vicary.assets import DATA_DIR, AssetError

#: On-disk format version for a lexicon file. Bump when the parse changes, so a
#: stale vendored copy fails loudly rather than parsing to a different list.
LEXICON_FORMAT = 1

#: Filename suffix. Named so a second list costs a file rather than a refactor.
SUFFIX = ".txt"


def lexicon_path(name: str) -> Path:
    """Path to the vendored copy of ``name``, whether or not it exists."""
    return DATA_DIR / f"{name}{SUFFIX}"


def load(name: str) -> frozenset[str]:
    """The case-folded distinct words of lexicon ``name``.

    Raises :class:`AssetError` rather than returning a partial list. An empty or
    truncated stoplist is the quiet failure this whole module exists to prevent.
    """
    path = lexicon_path(name)
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise AssetError(
            f"lexicon {name!r} missing at {path}. The installed vicary package is "
            "incomplete — reinstall it, or vendor the asset with "
            "`just asset-sync` from a checkout."
        ) from exc
    except OSError as exc:
        raise AssetError(f"cannot read lexicon at {path}: {exc}") from exc

    declared: int | None = None
    words: set[str] = set()
    saw_format = False
    for lineno, line in enumerate(text.splitlines(), start=1):
        stripped = _ws.strip(line)
        if stripped.startswith("#!"):
            parts = _ws.split(stripped[2:])
            if not parts:
                raise AssetError(f"{path}:{lineno}: empty directive")
            if parts[0] == "lexicon":
                saw_format = True
                if len(parts) != 2 or parts[1] != str(LEXICON_FORMAT):
                    raise AssetError(
                        f"{path}:{lineno}: lexicon format {' '.join(parts[1:])!r}, "
                        f"this build reads {LEXICON_FORMAT}"
                    )
            elif parts[0] == "list":
                if len(parts) != 3 or parts[1] != name:
                    raise AssetError(
                        f"{path}:{lineno}: expected `#!list {name} <count>`, "
                        f"got {stripped!r}"
                    )
                declared = int(parts[2])
            else:
                # Refused rather than ignored: an unrecognised directive means the
                # file was written by something that knows more than this reader,
                # and guessing which lines are still words is how a partial list
                # loads as a whole one.
                raise AssetError(f"{path}:{lineno}: unknown directive {parts[0]!r}")
            continue
        if not stripped or stripped.startswith("#"):
            continue
        words.update(word.lower() for word in _ws.split(stripped))

    if not saw_format:
        raise AssetError(f"{path}: no `#!lexicon` directive; not a lexicon file")
    if declared is None:
        raise AssetError(f"{path}: no `#!list {name} <count>` directive")
    if len(words) != declared:
        raise AssetError(
            f"{path}: declares {declared} distinct words, parsed {len(words)}. A "
            "short read makes the redactor more aggressive, which is why this is "
            "an error and not a warning."
        )
    return frozenset(words)


#: The two files whose union is the stoplist, in the order a reader should think
#: about them. Named here rather than at each call site because the *veto* needs
#: both and exactly one consumer needs one — a document-level signal that reads a
#: mid-sentence capital as testimony about the writer, and that must not read
#: "in July" that way. A call site free to load one half is a call site free to
#: narrow the veto by accident, which makes the redactor more aggressive: it
#: looks privacy-safe, corrupts prose, and passes any check that only asks
#: whether something was masked.
NEVER_CAPITALISED = "stop_words_never_capitalised"
SOMETIMES_CAPITALISED = "stop_words_sometimes_capitalised"
STOP_WORD_LISTS: tuple[str, str] = (NEVER_CAPITALISED, SOMETIMES_CAPITALISED)
#: Words English writes lower case far more often than capitalised mid-sentence,
#: measured from corpus casing by ``vicary_build.casing``. Not a stop word list.
COMMON_LOWER_CASE = "common_lower_case_words"
#: Name-tier words the same corpora mostly write lower case ("grace", "mark").
NAME_WORDS_LOWER_CASE = "name_words_written_lower_case"
#: Words written beside a name with a comma that are no half of it ("Cheers, Kevin").
WORDS_BESIDE_A_NAME = "words_beside_a_name"
#: Words US places put right before a landmark word ("Memorial Park"), measured.
WORDS_BEFORE_A_LANDMARK = "words_before_a_landmark"
#: Countries and first-level divisions, multi-word names joined with ``_``.
PLACE_COUNTRIES = "place_countries"
PLACE_FIRST_LEVEL = "place_first_level_divisions"
#: The first-level divisions the default ``state`` keep level keeps: US and Canadian.
PLACE_US_CA = "place_us_ca_divisions"


def stop_words() -> frozenset[str]:
    """Every word that must never become a name candidate: both halves, unioned.

    Word for word the list that shipped as a single ``stop_words.txt`` through
    0.2.9. Anything vetoing candidates wants this; only
    ``capitalises_ordinary_words`` wants a half.
    """
    return frozenset().union(*(load(name) for name in STOP_WORD_LISTS))
