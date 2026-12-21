"""Rebuild the vocabulary filter's two lists in src/vicary_gliner/data.

usage: python scripts/build_vocabulary.py [WORDS] [SURNAMES_GZ] [OUT_DIR]
  WORDS        Webster's Second word list as macOS ships it (default /usr/share/dict/words;
               public domain). Linux's words file is a different list, so it is refused.
  SURNAMES_GZ  vicary's Census 2010 surname counts (default conformance/census/surnames.txt.gz)
  OUT_DIR      where to write (default src/vicary_gliner/data)
"""

import gzip
import hashlib
import sys
from pathlib import Path

from vicary_gliner import singulars

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]
DATA = HERE.parent / "src" / "vicary_gliner" / "data"
#: SHA-256 of macOS's web2 (235,976 lines, 210,773 of them lowercase).
WORDS_SHA256 = "be41ad97963bf8dabedd5871d5d691596175269d540956b0f9965a885c2bbab9"
#: A surname this common is a name before it is a word ("baker", "rice").
SURNAME_BEARERS = 2000
#: Fewer than this means the census file is truncated or the wrong one.
MIN_COMMON_SURNAMES = 3000


def build(words_path: Path, surnames_path: Path, out: Path) -> tuple[int, int]:
    raw = words_path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != WORDS_SHA256:
        raise SystemExit(f"{words_path} is not the pinned web2 list (sha256 {WORDS_SHA256})")
    words = {w.strip() for w in raw.decode("utf-8").splitlines() if w.strip().islower()}
    common = set()
    with gzip.open(surnames_path, "rt", encoding="utf-8") as f:
        for line in f:
            name, bearers = line.rstrip("\n").split("\t")
            if int(bearers) >= SURNAME_BEARERS and any(w in words for w in singulars(name)):
                common.add(name)
    if len(common) < MIN_COMMON_SURNAMES:
        raise SystemExit(f"only {len(common)} common surnames; is {surnames_path} complete?")
    out.mkdir(parents=True, exist_ok=True)
    with gzip.GzipFile(out / "dictionary_words.txt.gz", "wb", compresslevel=9, mtime=0) as f:
        f.write("".join(w + "\n" for w in sorted(words)).encode("utf-8"))
    (out / "common_surnames.txt").write_text("".join(n + "\n" for n in sorted(common)),
                                             encoding="utf-8")
    return len(words), len(common)


def main() -> None:
    args = sys.argv[1:]
    words, common = build(Path(args[0] if args else "/usr/share/dict/words"),
                          Path(args[1]) if len(args) > 1
                          else REPO / "conformance/census/surnames.txt.gz",
                          Path(args[2]) if len(args) > 2 else DATA)
    print(f"{words} dictionary words, {common} common surnames that are also words")


if __name__ == "__main__":
    main()
