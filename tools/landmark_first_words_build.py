"""Build ``words_before_a_landmark``: the words US parks, lakes and falls are named with.

Inputs are operator-supplied and never committed: GeoNames' US.zip
(download.geonames.org/export/dump, CC BY 4.0) and the SSA's national names.zip.

    python tools/landmark_first_words_build.py --geonames US.zip --ssa names.zip
"""

from __future__ import annotations

import argparse
import io
import zipfile
from collections import Counter
from pathlib import Path

from vicary.name_candidates import _SURNAME_LANDMARKS

MIN_PLACES = 2
MAX_BIRTHS_PER_PLACE = 20
FIRST_YEAR = 1960
TARGET = Path(__file__).parents[1] / "asset/lexicon/words_before_a_landmark.txt"

HEADER = """#!lexicon 1
#!list words_before_a_landmark {count}
# Words US places are named with that are seldom first names: "Memorial Park", "Cedar Falls".
# MEASURED, not authored: regenerate with tools/landmark_first_words_build.py, never by hand.
# In: at least {places} US places have it right before "Park", "Lake" or the like (GeoNames, CC BY
# 4.0, geonames.org), and at most {births} US babies per such place were given it since {year} (SSA).
# "Jackson" and "Crystal" stay out: too many people have them.
"""


def place_counts(path: Path) -> Counter[str]:
    counts: Counter[str] = Counter()
    with zipfile.ZipFile(path) as archive, archive.open("US.txt") as raw:
        for line in io.TextIOWrapper(raw, "utf-8"):
            words = line.split("\t", 2)[1].lower().split()
            if (len(words) >= 2 and words[-1] in _SURNAME_LANDMARKS
                    and words[-2].isascii() and words[-2].isalpha() and len(words[-2]) > 1):
                counts[words[-2]] += 1
    return counts


def birth_counts(path: Path) -> Counter[str]:
    counts: Counter[str] = Counter()
    with zipfile.ZipFile(path) as archive:
        for member in archive.namelist():
            if member.endswith(".txt") and int(member[3:7]) >= FIRST_YEAR:
                for line in archive.read(member).decode().split():
                    name, _, births = line.split(",")
                    counts[name.lower()] += int(births)
    return counts


def select(places: Counter[str], births: Counter[str]) -> list[str]:
    return sorted(word for word, n in places.items()
                  if n >= MIN_PLACES and births[word] <= MAX_BIRTHS_PER_PLACE * n)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--geonames", type=Path, required=True)
    parser.add_argument("--ssa", type=Path, required=True)
    args = parser.parse_args()
    words = select(place_counts(args.geonames), birth_counts(args.ssa))
    header = HEADER.format(count=len(words), places=MIN_PLACES,
                           births=MAX_BIRTHS_PER_PLACE, year=FIRST_YEAR)
    TARGET.write_text(header + "\n".join(words) + "\n")
    print(f"wrote {TARGET} ({len(words)} words)")


if __name__ == "__main__":
    main()
