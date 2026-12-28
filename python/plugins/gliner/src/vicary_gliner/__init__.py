"""GLiNER-PII as a vicary candidate source: an opt-in, out-of-core name and place detector.

vicary's core stays dependency-free and byte-identical across ports. This plugin is
where a model lives instead. It returns :class:`vicary.name_candidates.Candidate`
spans for ``build_redactor_if_enabled("guard-native", candidate_source=...)``, and
those spans then face every keep, source, notability and relation filter native
applies to its own candidates.

It runs a token-level GLiNER ONNX export (``knowledgator/gliner-pii-edge-v1.0``,
quint8, 46 MB) on onnxruntime and ``tokenizers`` alone: no torch, no ``gliner``
package, no network. The host supplies the model directory.

Native's filters do not drop a common word a source contributes ("she", "mother",
"library"), so the plugin brings its own precision step: a confidence threshold, a
common-word filter that drops a span when every word in it is on vicary's
``common_lower_case_words`` list or a kinship word, and a vocabulary filter that also
drops a span made only of dictionary words that are not common surnames. A word
capitalised mid-sentence ("met Hope", "Mr. Son") is taken as a name and skips the
dictionary and kinship-surname checks; a possessive ``'s`` is stripped first.

A six-sentence window misses a name the sentence alone would show, most often a
mother's maiden name. The cue pass re-runs the model on each sentence that mentions
a mother, a marriage or a family name, and adds what it finds.

Text typed all in lower case gives the model no capitals to go on, so it is read one
sentence at a time at a lower threshold. Text with any capital is unaffected.

Configuration, most specific first: the constructor argument, then the
``VICARY_GLINER_*`` environment variable, then the default. An empty variable counts
as unset, as it does in :mod:`vicary.config`.
"""

from __future__ import annotations

import gzip
import json
import math
import os
import re
from collections.abc import Iterable, Mapping
from pathlib import Path

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

from vicary import lexicon
from vicary.name_candidates import Candidate

__all__ = [
    "DEFAULT_LABELS", "DEFAULT_LOWERCASE_THRESHOLD", "DEFAULT_LOWERCASE_WINDOW_SENTENCES",
    "DEFAULT_ONNX_FILE", "DEFAULT_THRESHOLD", "DEFAULT_WINDOW_SENTENCES",
    "LOWERCASE_THRESHOLD_ENV_VAR", "MODEL_DIR_ENV_VAR", "THRESHOLD_ENV_VAR", "COMMON_WORD_FILTER_ENV_VAR",
    "VOCABULARY_FILTER_ENV_VAR", "CUE_PASS_ENV_VAR",
    "GlinerSource", "decode_token_level", "singulars", "split_words",
]

#: Directory holding ``gliner_config.json``, ``tokenizer.json`` and the ONNX file.
MODEL_DIR_ENV_VAR = "VICARY_GLINER_MODEL_DIR"
#: Confidence a span needs on its start, end and every inside word (0 < t < 1).
THRESHOLD_ENV_VAR = "VICARY_GLINER_THRESHOLD"
#: The same, for text typed all in lower case.
LOWERCASE_THRESHOLD_ENV_VAR = "VICARY_GLINER_LOWERCASE_THRESHOLD"
#: ``on`` (default) or ``off``: drop spans made only of common lower-case words.
COMMON_WORD_FILTER_ENV_VAR = "VICARY_GLINER_COMMON_WORD_FILTER"
#: ``on`` (default) or ``off``: also drop spans made only of dictionary words that are
#: not common surnames ("libraries", "simple"; "baker" and "Hope" mid-sentence stay names).
VOCABULARY_FILTER_ENV_VAR = "VICARY_GLINER_VOCABULARY_FILTER"
#: ``on`` (default) or ``off``: re-run the model on each sentence with a maiden-name cue.
CUE_PASS_ENV_VAR = "VICARY_GLINER_CUE_PASS"

#: Chosen on the tenth FERPA held-out draw and a 300-essay ASAP slice
#: on 2026-12-20: with the common-word filter it caught about 90% of the leaks
#: native left, for about +0.7 false masks per essay. 0.3 catches about 94% for
#: about +2.
DEFAULT_THRESHOLD = 0.4
#: For text typed all in lower case, chosen 2026-12-27 on 1,680 lowercase held-out cases and
#: 480 lowercased ASAP essays: leaks fell from 62 to 29 with none new, and ordinary words
#: hidden rose from 0.38 to 1.21 an essay. 0.2 left 26 leaks and hid 1.82.
DEFAULT_LOWERCASE_THRESHOLD = 0.3
DEFAULT_ONNX_FILE = "onnx/model_quint8.onnx"
#: Sentences per model call. The model sees a window, not the whole essay.
DEFAULT_WINDOW_SENTENCES = 6
DEFAULT_LOWERCASE_WINDOW_SENTENCES = 1
#: GLiNER label → the Candidate kind it becomes.
DEFAULT_LABELS: Mapping[str, str] = {
    "name": "NAME", "first name": "NAME", "last name": "NAME",
    "location address": "LOCATION", "location street": "LOCATION", "location city": "LOCATION",
}

#: GLiNER's whitespace word splitter, character for character.
_WORD = re.compile(r"\w+(?:[-_]\w+)*|\S")
_SENTENCE = re.compile(r"[^.!?\n]+[.!?\n]*")
_LETTERS = re.compile(r"[^\W\d_]+(?:['’-][^\W\d_]+)*")
_PLACEHOLDER = re.compile(r"\{[A-Za-z_]+(?:_\d+)?\}")  # vicary's mask shape, either case
# relation words GLiNER tags as names on their own ("great-grandpa", "my dad")
_KIN = frozenset("""
    mom mommy mum mama mother dad daddy papa father parent parents grandma grandpa granny
    nana grandmother grandfather aunt auntie uncle cousin brother sister son daughter
    niece nephew step great
""".split())
# a sentence that may carry a mother's maiden name
_CUE = re.compile(r"(?<![a-z])(?:(?:step-?)?(?:mom|mommy|mother|mum|mama|grandma|grandmother)s?"
                  r"|married|marriage|wedding|maiden|surnames?|n[ée]e|(?:family|last|old) +names?)"
                  r"(?![a-z])", re.I)
_POSSESSIVE = re.compile(r"['’]s$", re.I)
# a period after these ends an abbreviation, not a sentence
_TITLES = frozenset("mr mrs ms dr st jr sr prof".split())
_DATA = Path(__file__).resolve().parent / "data"


def split_words(text: str) -> list[tuple[str, int, int]]:
    """``(word, start, end)`` for each word GLiNER's whitespace splitter yields."""
    return [(m.group(), m.start(), m.end()) for m in _WORD.finditer(text)]


def singulars(word: str) -> tuple[str, ...]:
    """``word`` and what it is with a plural ``s`` or ``es`` stripped."""
    out = [word]
    if word.endswith("s"):
        out.append(word[:-1])
    if word.endswith("es"):
        out.append(word[:-2])
    return tuple(out)


def _sentence_initial(text: str, at: int) -> bool:
    """Whether the word at ``at`` opens a sentence or a line (quotes and brackets skipped)."""
    j = at - 1
    while j >= 0 and (text[j].isspace() or text[j] in "\"'“‘(["):
        if text[j] == "\n":
            return True
        j -= 1
    if j < 0:
        return True
    if text[j] in "!?":
        return True
    if text[j] != ".":
        return False
    before = re.search(r"([A-Za-z]+)$", text[:j])
    return not (before and before.group(1).lower() in _TITLES)


def _capitalised(word: str) -> bool:
    # an all-caps word is shouting, not a name: "THE LIBRARY" still meets the dictionary
    return word[:1].isupper() and not (len(word) > 1 and word.isupper())


def _sigmoid(x: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-x))


def decode_token_level(probs: np.ndarray, threshold: float) -> list[tuple[int, int, int, float]]:
    """GLiNER's token-level decode over one text: ``(first_word, last_word, class, score)``.

    ``probs`` is ``[words, classes, 3]`` after the sigmoid, the last axis being start,
    end and inside. A span runs from a start above the threshold to an end above it
    of the same class, every word between scoring above it as inside. Its score is
    the least of those. Spans are then chosen greedily by score, dropping any that
    overlaps one already chosen (flat NER, one label per span).
    """
    start, end, inside = probs[..., 0], probs[..., 1], probs[..., 2]
    starts = list(zip(*np.nonzero(start > threshold), strict=True))
    ends = list(zip(*np.nonzero(end > threshold), strict=True))
    spans = []
    for st, c in starts:
        for ed, c_end in ends:
            if ed < st or c != c_end:
                continue
            ins = inside[st:ed + 1, c]
            if (ins < threshold).any():
                continue
            score = float(min(ins.min(), start[st, c], end[ed, c]))
            spans.append((int(st), int(ed), int(c), score))
    chosen: list[tuple[int, int, int, float]] = []
    for span in sorted(spans, key=lambda s: -s[3]):
        if all(span[0] > o[1] or o[0] > span[1] for o in chosen):
            chosen.append(span)
    return sorted(chosen, key=lambda s: s[0])


def _env(name: str) -> str | None:
    value = os.environ.get(name, "")
    return value or None


def _threshold(value: float | None, var: str = THRESHOLD_ENV_VAR,
               default: float = DEFAULT_THRESHOLD) -> float:
    if value is None:
        raw = _env(var)
        value = default if raw is None else float(raw)
    if not (0.0 < value < 1.0) or math.isnan(value):
        raise ValueError(f"GLiNER threshold must be between 0 and 1, not {value!r}")
    return float(value)


def _all_lower_case(text: str) -> bool:
    """Whether ``text`` was typed all in lower case, ignoring the masks vicary already wrote."""
    return _PLACEHOLDER.sub("", text).islower()


def _on_off(value: bool | None, var: str) -> bool:
    if value is not None:
        return value
    raw = (_env(var) or "on").lower()
    if raw not in ("on", "off"):
        raise ValueError(f"{var} must be on or off, not {raw!r}")
    return raw == "on"


def _load_vocabulary() -> tuple[frozenset[str], frozenset[str]]:
    with gzip.open(_DATA / "dictionary_words.txt.gz", "rt") as f:
        words = frozenset(f.read().split())
    return words, frozenset((_DATA / "common_surnames.txt").read_text().split())


class GlinerSource:
    """A :data:`vicary.name_candidates.CandidateSource` backed by a GLiNER ONNX export.

    Load once and reuse: building the session reads the model from disk.
    """

    def __init__(self, model_dir: str | os.PathLike[str] | None = None, *,
                 threshold: float | None = None,
                 common_word_filter: bool | None = None,
                 vocabulary_filter: bool | None = None,
                 cue_pass: bool | None = None,
                 labels: Mapping[str, str] | None = None,
                 onnx_file: str = DEFAULT_ONNX_FILE,
                 window_sentences: int = DEFAULT_WINDOW_SENTENCES,
                 lowercase_threshold: float | None = None,
                 lowercase_window_sentences: int = DEFAULT_LOWERCASE_WINDOW_SENTENCES) -> None:
        where = model_dir if model_dir is not None else _env(MODEL_DIR_ENV_VAR)
        if where is None:
            raise ValueError(
                f"GlinerSource needs a model directory: pass model_dir or set {MODEL_DIR_ENV_VAR}")
        root = Path(where)
        config = json.loads((root / "gliner_config.json").read_text())
        if config.get("span_mode") != "token_level":
            raise ValueError("GlinerSource runs token-level GLiNER exports, "
                             f"not span_mode={config.get('span_mode')!r}")
        for name, size in (("window_sentences", window_sentences),
                           ("lowercase_window_sentences", lowercase_window_sentences)):
            if size < 1:
                raise ValueError(f"{name} must be at least 1, not {size}")
        self.threshold = _threshold(threshold)
        self.lowercase_threshold = _threshold(
            lowercase_threshold, LOWERCASE_THRESHOLD_ENV_VAR, DEFAULT_LOWERCASE_THRESHOLD)
        self.lowercase_window_sentences = lowercase_window_sentences
        self.common_word_filter = _on_off(common_word_filter, COMMON_WORD_FILTER_ENV_VAR)
        self.labels = dict(labels if labels is not None else DEFAULT_LABELS)
        self.window_sentences = window_sentences
        self._temperature = float(config.get("logit_temperature") or 1.0)
        self._bias = float(config.get("logit_bias") or 0.0)
        self._prompt = [w for label in self.labels for w in (config["ent_token"], label)]
        self._prompt.append(config["sep_token"])
        self._tokenizer = Tokenizer.from_file(str(root / "tokenizer.json"))
        self._session = ort.InferenceSession(str(root / onnx_file),
                                             providers=["CPUExecutionProvider"])
        self._common = (lexicon.load(lexicon.COMMON_LOWER_CASE) if self.common_word_filter
                        else frozenset())
        self.vocabulary_filter = _on_off(vocabulary_filter, VOCABULARY_FILTER_ENV_VAR)
        self.cue_pass = _on_off(cue_pass, CUE_PASS_ENV_VAR)
        self._words, self._surnames = _load_vocabulary()

    def entities(self, text: str,
                 threshold: float | None = None) -> list[tuple[int, int, str, float]]:
        """``(start, end, label, score)`` character spans in one model call over ``text``.

        ``threshold`` defaults to the source's own."""
        threshold = self.threshold if threshold is None else threshold
        words = split_words(text)
        if not words:
            return []
        enc = self._tokenizer.encode(self._prompt + [w for w, _, _ in words], is_pretokenized=True)
        skip = len(self._prompt)
        mask, prev = [], None
        for wid in enc.word_ids:
            mask.append(0 if wid is None or wid == prev or wid < skip else wid - skip + 1)
            prev = wid
        feeds = {
            "input_ids": np.array([enc.ids], dtype=np.int64),
            "attention_mask": np.array([enc.attention_mask], dtype=np.int64),
            "words_mask": np.array([mask], dtype=np.int64),
            "text_lengths": np.array([[len(words)]], dtype=np.int64),
        }
        logits = self._session.run(None, feeds)[0][0, :len(words)]
        probs = _sigmoid(logits / self._temperature + self._bias)
        names = list(self.labels)
        return [(words[st][1], words[ed][2], names[c], score)
                for st, ed, c, score in decode_token_level(probs[:, :len(names)], threshold)]

    def _dull_part(self, part: str, initial: bool) -> bool:
        low = part.lower()
        named = _capitalised(part) and not initial
        surname = self.vocabulary_filter and any(w in self._surnames for w in singulars(low))
        if self.common_word_filter and low in _KIN:
            # "son" and "cousin" are surnames too, but only "Mr. Son" is one
            return not (surname and named)
        if not self.vocabulary_filter or surname or named:
            return False
        return any(w in self._words for w in singulars(low))

    def _dull(self, token: str, initial: bool) -> bool:
        token = _POSSESSIVE.sub("", token)
        if token.lower() in self._common:
            return True
        return all(self._dull_part(p, initial and i == 0) for i, p in enumerate(token.split("-")))

    def _keep(self, text: str, start: int, end: int) -> bool:
        """Whether ``text[start:end]`` holds a word that is not common, kin or plain dictionary."""
        tokens = list(_LETTERS.finditer(text, start, end))
        return bool(tokens) and not all(
            self._dull(t.group(), _sentence_initial(text, t.start())) for t in tokens)

    def __call__(self, text: str) -> Iterable[Candidate]:
        window, threshold = self.window_sentences, self.threshold
        if _all_lower_case(text):
            window, threshold = self.lowercase_window_sentences, self.lowercase_threshold
        sentences = list(_SENTENCE.finditer(text))
        # masks an earlier classifier pass already wrote
        held = [(m.start(), m.end()) for m in _PLACEHOLDER.finditer(text)]
        out: list[Candidate] = []
        read: dict[tuple[int, int], list[tuple[int, int, str, float]]] = {}

        def find(start: int, end: int) -> list[tuple[int, int, str, float]]:
            if (start, end) not in read:
                # with no word worth keeping here, no span inside it could be kept either
                read[start, end] = (self.entities(text[start:end], threshold)
                                    if self._keep(text, start, end) else [])
            return read[start, end]

        def add(off: int, found: list[tuple[int, int, str, float]], *, cued: bool) -> None:
            for s, e, label, _ in found:
                s, e = off + s, off + e
                if any(s < he and hs < e for hs, he in held):
                    continue
                hit = [c for c in out if c.start < e and s < c.end] if cued else []
                # a cued span replaces the window spans it contains ("Mary" → "Mary Okafor")
                if any(not (s <= c.start and c.end <= e) or (s, e) == (c.start, c.end)
                       for c in hit):
                    continue
                if self._keep(text, s, e):
                    out[:] = [c for c in out if c not in hit]
                    out.append(Candidate(text=text[s:e], start=s, end=e, kind=self.labels[label]))

        for i in range(0, len(sentences), window):
            off = sentences[i].start()
            end = sentences[min(i + window, len(sentences)) - 1].end()
            add(off, find(off, end), cued=False)
        if self.cue_pass:
            for i, m in enumerate(sentences):
                if not _CUE.search(m.group()):
                    continue
                # "My mother's maiden name:" or a bare line puts the name in the next one
                body = m.group().rstrip()
                follows = i + 1 < len(sentences) and bool(body) and (
                    body[-1] in "?:" or (m.group().endswith("\n") and body[-1] not in ".!"))
                last = sentences[i + 1] if follows else m
                add(m.start(), find(m.start(), last.end()), cued=True)
        return out
