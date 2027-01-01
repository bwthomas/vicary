"""Swappable word lists: extend or replace any of the twelve bundled lists, per Redactor.

Every bundled list the name detector reads has a name here. A host passes
``Redactor(lists={...})``, or else sets ``VICARY_LISTS`` to a JSON file holding
the same mapping, or else gets the bundled lists unchanged:

* a list of entries, or a path to a file of them, **extends** the bundled list;
* ``{"replace": <entries or path>}`` **replaces** it (``{"extend": ...}`` is also
  accepted, and means the bare form).

A file holds one entry per line; ``#`` lines and blank lines are skipped. Entries
are folded the way the bundled list is keyed. An entry its list can never match
(two words in a one-word list, one word in ``works``, nothing left after
folding) is refused, as is an unknown list name: a typo there would otherwise
leave the bundled list in force without a word.

Scope is the Redactor, never the process: :func:`use` sets the active set for the
calls it wraps (a :class:`contextvars.ContextVar`, so threads and tasks don't see
each other's), and every lookup outside one reads the bundled lists. Identical
settings share one compiled :class:`ListSet`.
"""

from __future__ import annotations

import json
import os
import threading
from collections import OrderedDict
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from vicary import _re as re
from vicary import _whitespace as _ws
from vicary import config
from vicary._items import string_items

if TYPE_CHECKING:
    from vicary.gazetteer import Gazetteer

#: The twelve list names, one per bundled list.
GIVEN_NAMES = "given_names"
HONORIFICS = "honorifics"
WORKS = "works"
NOTABLE_PEOPLE = "notable_people"
LITERARY = "literary"
PLACES = "places"
DEMONYMS = "demonyms"
SETTLEMENTS = "settlements"
STOP_WORDS_NEVER_CAPITALISED = "stop_words_never_capitalised"
STOP_WORDS_SOMETIMES_CAPITALISED = "stop_words_sometimes_capitalised"
WORDS_BESIDE_A_NAME = "words_beside_a_name"
WORDS_BEFORE_A_LANDMARK = "words_before_a_landmark"
NAMES: tuple[str, ...] = (
    GIVEN_NAMES, HONORIFICS, WORKS, NOTABLE_PEOPLE, LITERARY, PLACES, DEMONYMS,
    SETTLEMENTS, STOP_WORDS_NEVER_CAPITALISED, STOP_WORDS_SOMETIMES_CAPITALISED,
    WORDS_BESIDE_A_NAME, WORDS_BEFORE_A_LANDMARK,
)

EXTEND = "extend"
REPLACE = "replace"
OPERATIONS: tuple[str, ...] = (EXTEND, REPLACE)

#: Lists whose every entry is one word; a longer entry could never match.
SINGLE_WORD: frozenset[str] = frozenset({
    GIVEN_NAMES, HONORIFICS, LITERARY, DEMONYMS,
    STOP_WORDS_NEVER_CAPITALISED, STOP_WORDS_SOMETIMES_CAPITALISED, WORDS_BESIDE_A_NAME,
    WORDS_BEFORE_A_LANDMARK,
})

_ACTIVE: ContextVar[ListSet | None] = ContextVar("vicary_lists", default=None)
#: Distinct settings kept compiled at once; each holds its own gazetteer copy (~7 MB).
CACHE_LIMIT = 16
_cache: OrderedDict[tuple, ListSet] = OrderedDict()
_cache_lock = threading.RLock()
#: The last ``VICARY_LISTS`` read: (absolute file + the list files it names, their stamps, set).
_env_memo: tuple[tuple[str, ...], tuple, ListSet | None] | None = None


def _fold(name: str, entry: str) -> str:
    """``entry`` as list ``name`` keys it, or a ValueError naming why it never could match."""
    from vicary import gazetteer, name_candidates

    if not isinstance(entry, str):
        raise ValueError(f"list {name!r}: entries are strings, got {entry!r}")
    if name == HONORIFICS:
        # "dr." and "Dr" both key as "Dr": the pattern takes the stop itself and
        # matches the title capitalised.
        word = _ws.strip(entry).removesuffix(".")
        if not word.isalpha():
            raise ValueError(f"list {name!r}: {entry!r} is not one word of letters")
        # A one-case entry ("hon", "HON") reads as the title is written; a mixed one
        # ("PhD") is kept.
        one_case = word in (word.lower(), word.upper())
        return word[:1].upper() + word[1:].lower() if one_case else word
    if name in (STOP_WORDS_NEVER_CAPITALISED, STOP_WORDS_SOMETIMES_CAPITALISED,
                WORDS_BESIDE_A_NAME, WORDS_BEFORE_A_LANDMARK):
        key = _ws.strip(entry).lower()
        if not key or len(_ws.split(key)) != 1 or name_candidates._fold(key) != key:
            raise ValueError(
                f"list {name!r}: {entry!r} can never match; a stop word is one word "
                "with no clitic or edge punctuation")
        return key
    key = gazetteer.normalize(entry)
    if not key:
        raise ValueError(f"list {name!r}: {entry!r} is empty once folded")
    words = len(key.split(" "))
    if name in SINGLE_WORD and words != 1:
        raise ValueError(
            f"list {name!r}: {entry!r} is {words} words; this list holds one-word entries")
    if name == WORKS and words < 2:
        raise ValueError(f"list {name!r}: {entry!r} is one word; titles are two words or more")
    return key


def _decode(raw: bytes) -> str:
    """``raw`` as UTF-8 without a BOM, or a ValueError naming the offset of the first bad byte."""
    bom = 3 if raw.startswith(b"\xef\xbb\xbf") else 0
    try:
        return raw[bom:].decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(f"invalid UTF-8 at byte {exc.start + bom}") from None


def _read(name: str, path: str | os.PathLike[str], base: Path | None) -> list[str]:
    target = Path(path)
    if base is not None and not target.is_absolute():
        target = base / target
    try:
        text = _decode(target.read_bytes())
    except (OSError, ValueError) as exc:
        raise ValueError(f"list {name}: cannot read word list {target}: {exc}") from exc
    return [_ws.strip(line) for line in text.splitlines()
            if not _ws.blank(line) and not _ws.strip(line).startswith("#")]


def _entries(name: str, value: Any, base: Path | None) -> tuple[str, tuple[str, ...]]:
    """``(operation, folded entries)`` for one list's setting."""
    operation = EXTEND
    if isinstance(value, Mapping):
        if len(value) != 1 or next(iter(value)) not in OPERATIONS:
            raise ValueError(
                f"list {name!r}: a mapping holds exactly one of {OPERATIONS}, got {sorted(value)}")
        operation, value = next(iter(value.items()))
    if isinstance(value, (str, os.PathLike)):
        raw: list[Any] = _read(name, value, base)
    elif isinstance(value, Iterable):
        raw = list(string_items(f"list {name!r}", value, only_strings=False))
    else:
        raise ValueError(
            f"list {name!r}: expected entries, a path, or {{'replace': ...}}, "
            f"got {type(value).__name__}")
    folded = tuple(sorted({_fold(name, entry) for entry in raw}))
    return operation, folded


def parse(settings: Mapping[str, Any], *, base: Path | None = None) -> tuple:
    """Canonical, hashable form of ``settings``: ``((name, operation, entries), ...)``."""
    if not isinstance(settings, Mapping):
        raise ValueError(
            f"lists must be a mapping of list name to entries, got {type(settings).__name__}")
    out = []
    for name in sorted(settings):
        if name not in NAMES:
            raise ValueError(f"unknown word list {name!r}; known: {', '.join(NAMES)}")
        out.append((name, *_entries(name, settings[name], base)))
    return tuple(out)


@dataclass(frozen=True)
class ListSet:
    """The twelve lists after a host's settings, compiled once per distinct setting."""

    key: tuple
    _built: dict = field(default_factory=dict, compare=False, repr=False)
    # This set's own, as in Ruby: a build under the module lock stalled every other set's resolve.
    _build_lock: threading.RLock = field(default_factory=threading.RLock,
                                         compare=False, repr=False)

    def _setting(self, name: str) -> tuple[str, tuple[str, ...]] | None:
        for listed, operation, entries in self.key:
            if listed == name:
                return operation, entries
        return None

    def _apply(self, name: str, bundled: frozenset[str]) -> frozenset[str]:
        setting = self._setting(name)
        if setting is None:
            return bundled
        operation, entries = setting
        return frozenset(entries) if operation == REPLACE else bundled | frozenset(entries)

    def _memo(self, slot: str, build):
        if slot not in self._built:
            with self._build_lock:
                if slot not in self._built:
                    self._built[slot] = build()
        return self._built[slot]

    @property
    def gazetteer(self) -> Gazetteer:
        return self._memo("gazetteer", self._build_gazetteer)

    def _build_gazetteer(self) -> Gazetteer:
        import dataclasses

        from vicary import gazetteer

        base = gazetteer._load_base()
        replaced_given = (self._setting(GIVEN_NAMES) or (EXTEND,))[0] == REPLACE
        people = self._setting(NOTABLE_PEOPLE)
        full, short = base.full, base.short
        if people is not None:
            operation, entries = people
            single = frozenset(e for e in entries if _is_short(e))
            multi = frozenset(entries) - single
            full = multi if operation == REPLACE else full | multi
            short = single if operation == REPLACE else short | single
        return dataclasses.replace(
            base,
            full=full, short=short,
            given=self._apply(GIVEN_NAMES, base.given),
            # Replacing the given names replaces the corroboration increment too,
            # so the list a host wrote is the whole of what vouches for a name.
            given_corroboration=frozenset() if replaced_given else base.given_corroboration,
            title=self._apply(WORKS, base.title),
            literary=self._apply(LITERARY, base.literary),
            place=self._apply(PLACES, base.place),
            demonym=self._apply(DEMONYMS, base.demonym),
            settlement=self._apply(SETTLEMENTS, base.settlement),
            _heads=None, _prefixes=None,
        )

    @property
    def never_capitalised(self) -> frozenset[str]:
        from vicary import name_candidates
        return self._memo("never", lambda: self._apply(
            STOP_WORDS_NEVER_CAPITALISED, name_candidates._NEVER_CAPITALISED))

    @property
    def stop_words(self) -> frozenset[str]:
        from vicary import name_candidates
        return self._memo("stop", lambda: self.never_capitalised | self._apply(
            STOP_WORDS_SOMETIMES_CAPITALISED, name_candidates._SOMETIMES_CAPITALISED))

    @property
    def words_beside_a_name(self) -> frozenset[str]:
        from vicary import name_candidates
        return self._memo("beside", lambda: self._apply(
            WORDS_BESIDE_A_NAME, name_candidates._WORDS_BESIDE_A_NAME))

    @property
    def words_before_a_landmark(self) -> frozenset[str]:
        from vicary import name_candidates
        return self._memo("before_landmark", lambda: self._apply(
            WORDS_BEFORE_A_LANDMARK, name_candidates._WORDS_BEFORE_A_LANDMARK))

    @property
    def honorifics(self) -> tuple[str, ...]:
        from vicary import name_candidates

        def build() -> tuple[str, ...]:
            bundled = name_candidates._HONORIFICS
            setting = self._setting(HONORIFICS)
            if setting is None:
                return bundled
            operation, entries = setting
            if operation == REPLACE:
                return entries
            return bundled + tuple(e for e in entries if e not in bundled)
        return self._memo("honorifics", build)

    @property
    def honorific_set(self) -> frozenset[str]:
        return self._memo("honorific_set", lambda: frozenset(h.lower() for h in self.honorifics))

    @property
    def candidate_re(self) -> re.Pattern[str]:
        from vicary import name_candidates
        return self._memo("candidate_re",
                          lambda: name_candidates._compile_candidate_re(self.honorifics))


def _is_short(key: str) -> bool:
    """Whether a notable-people entry is short-tier: one token, or a particle-led pair."""
    from vicary.gazetteer import PARTICLES

    tokens = key.split(" ")
    return len(tokens) == 1 or (len(tokens) <= 3 and tokens[0] in PARTICLES)


def resolve(lists: Mapping[str, Any] | ListSet | None = None) -> ListSet | None:
    """The list set for ``lists``, else ``VICARY_LISTS``, else ``None`` (the bundled lists).

    A resolved :class:`ListSet` passes straight through, as in the other ports.
    """
    if isinstance(lists, ListSet):
        return lists
    if lists is not None:
        return _compiled(parse(lists))
    global _env_memo
    path = os.environ.get(config.LISTS_ENV_VAR, "").strip()
    if not path:
        return None
    file = os.path.abspath(path)
    with _cache_lock:
        memo = _env_memo
    if memo is not None and memo[0][0] == file and _stamp_of(memo[0]) == memo[1]:
        return memo[2]
    # Stamp each file before reading it, so an edit that lands mid-read forces a re-read next call.
    file_stamp = _stamp_of((file,))
    base = Path(file).parent
    try:
        settings = json.loads(_decode(Path(path).read_bytes()))
        named = _list_files(settings, base)
        stamp = file_stamp + _stamp_of(named)
        found = _compiled(parse(settings, base=base))
    except (OSError, ValueError) as exc:
        raise ValueError(f"{config.LISTS_ENV_VAR}={path}: {exc}") from exc
    with _cache_lock:
        _env_memo = ((file, *named), stamp, found)
    return found


def _list_files(settings: Any, base: Path) -> tuple[str, ...]:
    """The list files a parsed ``VICARY_LISTS`` mapping names, resolved beside it."""
    if not isinstance(settings, Mapping):
        return ()
    inners = (next(iter(v.values()), None) if isinstance(v, Mapping) else v
              for v in settings.values())
    return tuple(os.path.join(base, inner) for inner in inners if isinstance(inner, str))


def _stamp_of(files: Iterable[str]) -> tuple:
    """Each file's mtime and size; a missing file stamps as such, so the next call re-reads."""
    stamps: list[Any] = []
    for file in files:
        try:
            stat = os.stat(file)
            stamps.append((stat.st_mtime_ns, stat.st_size))
        except OSError:
            stamps.append("missing")
    return tuple(stamps)


def _compiled(key: tuple) -> ListSet | None:
    """The one compiled set for ``key``, least recently used evicted past ``CACHE_LIMIT``."""
    if not key:
        return None
    with _cache_lock:
        found = _cache.pop(key, None) or ListSet(key)
        _cache[key] = found
        while len(_cache) > CACHE_LIMIT:
            _cache.popitem(last=False)
    return found


#: The list set in force for this call, or ``None`` for the bundled lists.
#: The bare getter, since names read it once per word.
active = _ACTIVE.get


@contextmanager
def use(list_set: ListSet | None) -> Iterator[None]:
    """Run the wrapped calls against ``list_set`` (``None``: the bundled lists)."""
    token = _ACTIVE.set(list_set)
    try:
        yield
    finally:
        _ACTIVE.reset(token)
