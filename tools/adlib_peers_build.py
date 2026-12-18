"""Build ``pools/peers.txt``: which literary-tier names may stand in for which.

A masked god or character reads as nonsense under a classmate's name ("Billy
raised the storm against Odysseus"), so a literary-tier token draws its stand-in
from its PEERS: the same tradition and kind (a Norse deity for a Norse deity),
the same work for a character, the same calling for a one-name author.

One line per token, sorted: ``token<TAB>group<TAB>1|0``. The flag says whether
the token may itself be handed out; a token that is an ordinary word or barely
known still draws from its group. The group carries the sex, so a stand-in never
contradicts the essay's pronouns. A token with no recorded sex, or in a group
under :data:`MIN_PEERS`, is left out and draws from the unisex pool as before.

Run ``python tools/adlib_peers_build.py --raw DIR``; replies are cached in DIR.
"""

from __future__ import annotations

import argparse
import gzip
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from difflib import SequenceMatcher
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "python" / "src" / "vicary" / "pools" / "peers.txt"

#: Fewer stand-ins than this and the draw is nearly a fixed, reversible swap.
MIN_PEERS = 4
#: An alternate spelling (Freya, Ganesh) is a god's unless more people carry it.
RARE_SPELLING_BIRTHS = 20_000
RARE_SURNAME_BEARERS = 2_000
SAME_NAME = 0.75
#: A character handed out must be one a reader may know.
CHARACTER_MIN_SITELINKS = 10
#: A one-word character outside the tier (Ophelia, Romeo) needs an article this
#: well linked and a first name this rare; below either it is a classmate.
FIRST_NAME_MIN_SITELINKS = 25
FIRST_NAME_MAX_BIRTHS = 40_000
#: Never handed out: a figure of worship, a name that would insult the person it
#: replaces, or a monster or villain that would turn a hero into one.
NEVER_STAND_IN = frozenset({
    "jesus", "christ", "allah", "muhammad", "mohammed", "yahweh", "jehovah",
    "satan", "lucifer", "abaddon", "azrael", "iscariot", "judas", "hitler",
    "stalin", "hirohito", "lecter", "nimrod", "ham",
    "ravana", "scylla", "charybdis", "medusa", "echidna", "typhon", "tiamat",
    "polyphemus", "ammit", "priapus", "hermaphroditus", "sauron", "gollum", "voldemort", "umbridge",
})

SEX = {"Q6581097": "m", "Q6581072": "f", "Q44148": "m", "Q43445": "f"}

MYTH_ROOTS = {"deity": "Q178885", "mythchar": "Q4271324", "legend": "Q13002315"}
#: Tradition, read off the labels of an item's class, religion, universe and works.
TRADITIONS = tuple((name, re.compile(pattern, re.I)) for name, pattern in (
    ("norse", r"norse|edda|lokasenna|german(ic)? (god|deity|myth)|hyndlulj|nibelung"),
    ("hindu", r"hindu|ramayana|mahabharata|vedic|rigveda"),
    ("egyptian", r"egypt|kemet"),
    ("mesopotamian", r"sumer|babylon|akkad|mesopotam|gilgamesh|assyri|ugarit|canaan"),
    ("celtic", r"celtic|irish|welsh|gaul|mabinogi|ulster"),
    ("arthurian", r"arthur|round table"),
    ("chinese", r"chinese|taois|journey to the west"),
    ("japanese", r"japan|shinto|kojiki"),
    ("mesoamerican", r"aztec|maya|inca\b|mesoameric"),
    ("biblical", r"biblical|christian|juda|gospel|genesis|qur|bible|angel|kings$|chronicles"),
    ("roman", r"roman\b|aeneid"),
    ("greek", r"greek|titan\b|olympian|iliad|odyssey|argonaut|theogony"),
))
WEIGHTS = {"cls": 3, "universe": 3, "worship": 2, "work": 1}
PROPS = {"cls": "P31", "worship": "P1049", "universe": "P1080", "work": "P1441"}

#: One-name people, by the first calling that matches.
CALLINGS = tuple((name, re.compile(pattern, re.I)) for name, pattern in (
    ("artist", r"painter|sculptor|architect"),
    ("musician", r"singer|rapper|disc jockey"),
    ("athlete", r"football|athlete"),
    ("philosopher", r"philosopher"),
    ("writer", r"writer|poet|playwright|novelist|historian"),
    ("ruler", r"monarch|sovereign|emperor|military|statesperson"),
))

PREFIXES = (
    "PREFIX wd: <http://www.wikidata.org/entity/> "
    "PREFIX wdt: <http://www.wikidata.org/prop/direct/> "
    "PREFIX wikibase: <http://wikiba.se/ontology#> "
    "PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#> "
)
EN = "FILTER(LANG({0}) IN ('en', 'mul'))"


def queries() -> dict[str, str]:
    out: dict[str, str] = {}
    scopes = {n: f"?i wdt:P31/wdt:P279* wd:{q} ; wikibase:sitelinks ?s . FILTER(?s >= 50)"
              for n, q in MYTH_ROOTS.items()}
    scopes["mono"] = "?i wdt:P106 ?o ; wikibase:sitelinks ?s . FILTER(?s >= 150)"
    scopes["chars"] = "?i wdt:P1441 ?o . ?o wikibase:sitelinks ?w . FILTER(?w >= 50)"
    for name, scope in scopes.items():
        links = "" if name != "chars" else " ?i wikibase:sitelinks ?s ."
        out[f"{name}.label"] = (f"SELECT DISTINCT ?i ?l ?s (LANG(?l) AS ?g) WHERE {{ {scope}{links} "
                                f"?i rdfs:label ?l . {EN.format('?l')} }}")
        out[f"{name}.sex"] = f"SELECT DISTINCT ?i ?c WHERE {{ {scope} ?i wdt:P21 ?c }}"
    for name in MYTH_ROOTS:
        out[f"{name}.alias"] = (
            f"SELECT DISTINCT ?i ?l ?s WHERE {{ {scopes[name]} "
            "?i <http://www.w3.org/2004/02/skos/core#altLabel> ?l . "
            f"{EN.format('?l')} }}")
        for prop, pid in PROPS.items():
            out[f"{name}.{prop}"] = (
                f"SELECT DISTINCT ?i ?l WHERE {{ {scopes[name]} ?i wdt:{pid} ?c . "
                f"?c rdfs:label ?l . {EN.format('?l')} }}")
    out["mono.calling"] = (f"SELECT DISTINCT ?i ?l WHERE {{ {scopes['mono']} "
                           f"?o rdfs:label ?l . {EN.format('?l')} }}")
    out["chars.work"] = f"SELECT DISTINCT ?i ?o ?w WHERE {{ {scopes['chars']} }}"
    out["chars.human"] = f"SELECT DISTINCT ?i WHERE {{ {scopes['chars']} ?i wdt:P31 wd:Q5 }}"
    out["scripture"] = ("SELECT DISTINCT ?o WHERE { ?o wdt:P31/wdt:P279* wd:Q179461 ; "
                        "wikibase:sitelinks ?w . FILTER(?w >= 50) }")
    out["manga"] = ("SELECT DISTINCT ?o WHERE { ?o wdt:P31/wdt:P279* wd:Q8274 ; "
                    "wikibase:sitelinks ?w . FILTER(?w >= 50) }")
    out["chars.biblical"] = (f"SELECT DISTINCT ?i WHERE {{ {scopes['chars']} "
                             "?i wdt:P31 wd:Q20643955 }")
    out["book"] = ("SELECT DISTINCT ?o WHERE { ?o wdt:P31/wdt:P279* wd:Q7725634 ; "
                   "wikibase:sitelinks ?w . FILTER(?w >= 50) }")
    return out


def fetch(raw: Path) -> dict[str, list[dict[str, str]]]:
    sys.path.insert(0, str(REPO / "asset"))
    from vicary_build.gazetteer import SPARQL_ENDPOINT, user_agent

    raw.mkdir(parents=True, exist_ok=True)
    out = {}
    for name, sparql in queries().items():
        path = raw / f"{name}.json"
        if not path.exists():
            request = urllib.request.Request(
                SPARQL_ENDPOINT,
                data=urllib.parse.urlencode({"query": PREFIXES + sparql}).encode(),
                headers={"Accept": "application/sparql-results+json",
                         "User-Agent": user_agent()})
            for attempt in range(5):
                try:
                    with urllib.request.urlopen(request, timeout=300) as reply:
                        rows = json.load(reply)["results"]["bindings"]
                    break
                except (OSError, ValueError) as error:
                    print(f"{name}: {error!r}, retrying", file=sys.stderr)
                    time.sleep(10 * (attempt + 1))
            else:
                raise SystemExit(f"{name}: five failed fetches")
            path.write_text(json.dumps(
                [{k: v["value"].rsplit("/entity/", 1)[-1] for k, v in r.items()}
                 for r in rows]))
            time.sleep(2)
        out[name] = json.loads(path.read_text())
    return out


def _tradition(qid: str, labels: dict[str, dict[str, set[str]]]) -> str | None:
    votes: Counter[str] = Counter()
    for prop, weight in WEIGHTS.items():
        for label in labels[prop].get(qid, ()):
            for name, pattern in TRADITIONS:
                if pattern.search(label):
                    votes[name] += weight
                    break
    return votes.most_common(1)[0][0] if votes else None


def _multimap(rows, key: str, value: str) -> dict[str, set[str]]:
    out: dict[str, set[str]] = defaultdict(set)
    for row in rows:
        out[row[key]].add(row[value])
    return out


def build(data, tier: frozenset[str], maybe_person, rare, first_name, normalize,
          unfit, unfit_character) -> dict[str, tuple[str, bool]]:
    """``token -> (group, may stand in)`` for every token that has a peer group.

    ``maybe_person`` admits a name the tier leaves out, usually because enough
    children carry it (Odin, Athena, Ophelia): always masked, and the name a
    reader is least sure about. Only a myth or a book character named by one word
    gets that route, and no biblical name, since those are everyday names.
    """
    sexes: dict[str, str] = {}
    for name in (*MYTH_ROOTS, "mono", "chars"):
        for qid, codes in _multimap(data[f"{name}.sex"], "i", "c").items():
            known = {SEX[c] for c in codes if c in SEX}
            if len(known) == 1:
                sexes[qid] = known.pop()

    # token -> the best-linked item behind it, myth before mononym before character.
    chosen: dict[str, tuple[int, str, str]] = {}

    def offer(token: str, rank: int, links: int, qid: str,
              open_to_people: bool) -> None:
        if (token in tier or open_to_people and maybe_person(token)) and (
                token not in chosen
                              or (rank, -links, qid) < (chosen[token][0], chosen_links[token],
                                                        chosen[token][1])):
            chosen[token] = (rank, qid, source)
            chosen_links[token] = -links

    chosen_links: dict[str, int] = {}
    links_of: dict[str, int] = {}
    humans = {row["i"] for row in data["chars.human"]}
    books = {row["o"] for row in data["book"]} - {row["o"] for row in data["manga"]}
    biblical = {row["i"] for row in data["chars.biblical"]}
    scripture = {row["o"] for row in data["scripture"]}
    works: dict[str, dict[str, int]] = defaultdict(dict)
    for row in data["chars.work"]:
        works[row["i"]][row["o"]] = int(row["w"])

    def shelf(qid: str) -> str:
        if qid in biblical or scripture & works[qid].keys():
            return "scripture"
        return "book" if books & works[qid].keys() else "screen"

    has_english = {row["i"] for source in (*MYTH_ROOTS, "mono", "chars")
                   for row in data[f"{source}.label"] if row["g"] == "en"}
    english: set[str] = set()
    for rank, sources in enumerate((tuple(MYTH_ROOTS), ("mono",), ("chars",))):
        for source in sources:
            for row in data[f"{source}.label"]:
                parts = row["l"].split()
                if rank < 2 and len(parts) != 1 or not 1 <= len(parts) <= 3:
                    continue
                links_of[row["i"]] = int(row["s"])
                if rank == 2 and row["i"] in humans:
                    continue
                token = normalize(parts[-1])
                if rank == 2 and " of " in row["l"]:
                    continue
                # 'mul' is the only label some items have (Krishna) and a Latin
                # variant on others (Ovidius beside Ovid).
                if row["g"] == "en" or row["i"] not in has_english:
                    english.add(token)
                offer(token, rank, int(row["s"]), row["i"],
                      rank == 0 or rank == 2 and len(parts) == 1
                      and int(row["s"]) >= FIRST_NAME_MIN_SITELINKS
                      and shelf(row["i"]) == "book" and first_name(token))
    # Other spellings (Balder, Ganesh) draw from the group but are not handed out.
    # An epithet (Ravi, Govind) is somebody's everyday name, so only spellings count.
    names = defaultdict(set)
    for source in MYTH_ROOTS:
        for row in data[f"{source}.label"]:
            names[row["i"]].add(normalize(row["l"]))
    for source in MYTH_ROOTS:
        for row in data[f"{source}.alias"]:
            token = normalize(row["l"])
            if token not in chosen and rare(token) and any(
                    SequenceMatcher(None, token, name).ratio() >= SAME_NAME
                    for name in names[row["i"]]):
                offer(token, 0, int(row["s"]), row["i"], True)

    myth = {p: defaultdict(set) for p in PROPS}
    for root in MYTH_ROOTS:
        for prop in PROPS:
            for qid, labels in _multimap(data[f"{root}.{prop}"], "i", "l").items():
                myth[prop][qid] |= labels
    deities = {row["i"] for row in data["deity.label"]}
    callings = _multimap(data["mono.calling"], "i", "l")

    groups: dict[str, str] = {}
    cast: dict[str, set[str]] = defaultdict(set)
    for token, (rank, qid, _) in chosen.items():
        sex = sexes.get(qid)
        if sex is None:
            continue
        if rank == 0 and (tradition := _tradition(qid, myth)):
            kind = "deity" if qid in deities else "figure"
            if tradition != "biblical" or token in tier:
                groups[token] = f"{tradition}-{kind}-{sex}"
        elif rank == 1:
            calling = next((name for name, pattern in CALLINGS
                            if any(pattern.search(x) for x in callings[qid])), None)
            if calling:
                groups[token] = f"{calling}-{sex}"
        elif rank == 2 and shelf(qid) == "scripture":
            groups[token] = f"biblical-figure-{sex}"
        elif rank == 2:
            for work in works[qid]:
                cast[f"{work}-{sex}"].add(token)
            groups[token] = f"{shelf(qid)}-{sex}"

    def fits(token: str) -> bool:
        rank, qid, _ = chosen[token]
        return (token in english and token not in NEVER_STAND_IN and not unfit(token)
                and (rank < 2 or links_of[qid] >= CHARACTER_MIN_SITELINKS
                     and not unfit_character(token)))

    # A character moves from the general pool to its best-known work with enough cast.
    for token, (rank, qid, _) in chosen.items():
        if rank != 2 or token not in groups or shelf(qid) == "scripture":
            continue
        sex = sexes[qid]
        for work in sorted(works[qid], key=lambda w: (-works[qid][w], w)):
            if sum(map(fits, cast[f"{work}-{sex}"] - {token})) >= MIN_PEERS:
                groups[token] = f"{work}-{sex}"
                break

    out = {}
    for token, group in groups.items():
        out[token] = (group, fits(token))
    sizes = Counter(group for group, ok in out.values() if ok)
    # "x-figure" and "x-deity" back each other up before a token is dropped.
    for token, (group, ok) in list(out.items()):
        if sizes[group] >= MIN_PEERS + ok:
            continue
        other = re.sub(r"-(deity|figure)-", lambda m: "-figure-" if m[1] == "deity"
                       else "-deity-", group)
        fallback = other if sizes[other] >= MIN_PEERS else None
        if fallback is None and token in chosen and chosen[token][0] == 0 \
                and not group.startswith("biblical"):
            # Too few Norse goddesses: another tradition's goddess still reads.
            fallback = re.sub(r"^\w+-", "greek-", group)
        if fallback is None and re.match(r"Q\d", group):
            fallback = f"{shelf(chosen[token][1])}-{group[-1]}"
        if fallback is None:
            del out[token]
        else:
            out[token] = (fallback, False)
    return out


def _census() -> dict[str, int]:
    with gzip.open(REPO / "conformance" / "census" / "surnames.txt.gz", "rt") as fh:
        return {k: int(v) for k, v in (line.split("\t") for line in fh)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--raw", type=Path, required=True, help="cache of raw query replies")
    parser.add_argument("--words", type=Path, default=Path("/usr/share/dict/words"))
    args = parser.parse_args(argv)

    from vicary import gazetteer
    from vicary_build import gazetteer as builder
    from vicary.lexicon import stop_words

    tier = gazetteer.load().literary
    words = {w.strip() for w in args.words.read_text().splitlines() if w[:1].islower()}
    stops = stop_words()
    births, census = builder.fetch_ssa_given_names(), _census()
    peers = build(
        fetch(args.raw), tier,
        lambda t: (t.isalpha() and t.isascii()
                   and births.get(t, 0) <= builder.LITERARY_MAX_GIVEN_BIRTHS
                   and census.get(t, 0) < builder.SHORT_MAX_US_SURNAME_POPULATION),
        lambda t: (births.get(t, 0) <= RARE_SPELLING_BIRTHS
                   and census.get(t, 0) < RARE_SURNAME_BEARERS),
        lambda t: births.get(t, 0) <= FIRST_NAME_MAX_BIRTHS,
        gazetteer.normalize,
        lambda t: (t in words or t in stops or not t.isascii() or len(t) < 3
                   or re.fullmatch(r"[ivxl]+", t) is not None),
        lambda t: t.removesuffix("s") in words or gazetteer.is_settlement(t))
    OUT.write_text("".join(f"{t}\t{g}\t{int(ok)}\n" for t, (g, ok) in sorted(peers.items())),
                   encoding="utf-8")
    sizes = Counter(g for g, ok in peers.values() if ok)
    print(f"peers.txt: {len(peers)} of {len(tier)} literary tokens, {len(sizes)} groups")
    for group, n in sizes.most_common():
        print(f"  {group}\t{n}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
