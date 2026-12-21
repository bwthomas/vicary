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
"library"), so the plugin brings its own precision step: a confidence threshold and a
common-word filter that drops a span when every word in it is on vicary's
``common_lower_case_words`` list.

Configuration, most specific first: the constructor argument, then the
``VICARY_GLINER_*`` environment variable, then the default. An empty variable counts
as unset, as it does in :mod:`vicary.config`.
"""

from __future__ import annotations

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
    "DEFAULT_LABELS", "DEFAULT_ONNX_FILE", "DEFAULT_THRESHOLD", "DEFAULT_WINDOW_SENTENCES",
    "MODEL_DIR_ENV_VAR", "THRESHOLD_ENV_VAR", "COMMON_WORD_FILTER_ENV_VAR",
    "GlinerSource", "decode_token_level", "split_words",
]

#: Directory holding ``gliner_config.json``, ``tokenizer.json`` and the ONNX file.
MODEL_DIR_ENV_VAR = "VICARY_GLINER_MODEL_DIR"
#: Confidence a span needs on its start, end and every inside word (0 < t < 1).
THRESHOLD_ENV_VAR = "VICARY_GLINER_THRESHOLD"
#: ``on`` (default) or ``off``: drop spans made only of common lower-case words.
COMMON_WORD_FILTER_ENV_VAR = "VICARY_GLINER_COMMON_WORD_FILTER"

#: Chosen on the tenth FERPA held-out draw and a 300-essay ASAP slice
#: on 2026-12-20: with the common-word filter it caught about 90% of the leaks
#: native left, for about +0.7 false masks per essay. 0.3 catches about 94% for
#: about +2.
DEFAULT_THRESHOLD = 0.4
DEFAULT_ONNX_FILE = "onnx/model_quint8.onnx"
#: Sentences per model call. The model sees a window, not the whole essay.
DEFAULT_WINDOW_SENTENCES = 6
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


def split_words(text: str) -> list[tuple[str, int, int]]:
    """``(word, start, end)`` for each word GLiNER's whitespace splitter yields."""
    return [(m.group(), m.start(), m.end()) for m in _WORD.finditer(text)]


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


def _threshold(value: float | None) -> float:
    if value is None:
        raw = _env(THRESHOLD_ENV_VAR)
        value = DEFAULT_THRESHOLD if raw is None else float(raw)
    if not (0.0 < value < 1.0) or math.isnan(value):
        raise ValueError(f"GLiNER threshold must be between 0 and 1, not {value!r}")
    return float(value)


def _common_word_filter(value: bool | None) -> bool:
    if value is not None:
        return value
    raw = (_env(COMMON_WORD_FILTER_ENV_VAR) or "on").lower()
    if raw not in ("on", "off"):
        raise ValueError(f"{COMMON_WORD_FILTER_ENV_VAR} must be on or off, not {raw!r}")
    return raw == "on"


class GlinerSource:
    """A :data:`vicary.name_candidates.CandidateSource` backed by a GLiNER ONNX export.

    Load once and reuse: building the session reads the model from disk.
    """

    def __init__(self, model_dir: str | os.PathLike[str] | None = None, *,
                 threshold: float | None = None,
                 common_word_filter: bool | None = None,
                 labels: Mapping[str, str] | None = None,
                 onnx_file: str = DEFAULT_ONNX_FILE,
                 window_sentences: int = DEFAULT_WINDOW_SENTENCES) -> None:
        where = model_dir if model_dir is not None else _env(MODEL_DIR_ENV_VAR)
        if where is None:
            raise ValueError(
                f"GlinerSource needs a model directory: pass model_dir or set {MODEL_DIR_ENV_VAR}")
        root = Path(where)
        config = json.loads((root / "gliner_config.json").read_text())
        if config.get("span_mode") != "token_level":
            raise ValueError("GlinerSource runs token-level GLiNER exports, "
                             f"not span_mode={config.get('span_mode')!r}")
        if window_sentences < 1:
            raise ValueError(f"window_sentences must be at least 1, not {window_sentences}")
        self.threshold = _threshold(threshold)
        self.common_word_filter = _common_word_filter(common_word_filter)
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

    def entities(self, text: str) -> list[tuple[int, int, str, float]]:
        """``(start, end, label, score)`` character spans in one model call over ``text``."""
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
                for st, ed, c, score in decode_token_level(probs[:, :len(names)], self.threshold)]

    def _keep(self, span: str) -> bool:
        tokens = [t.lower() for t in _LETTERS.findall(span)]
        only_common = self.common_word_filter and all(t in self._common for t in tokens)
        return bool(tokens) and not only_common

    def __call__(self, text: str) -> Iterable[Candidate]:
        sentences = list(_SENTENCE.finditer(text))
        # masks an earlier classifier pass already wrote
        held = [(m.start(), m.end()) for m in _PLACEHOLDER.finditer(text)]
        out: list[Candidate] = []
        for i in range(0, len(sentences), self.window_sentences):
            off = sentences[i].start()
            end = sentences[min(i + self.window_sentences, len(sentences)) - 1].end()
            for s, e, label, _ in self.entities(text[off:end]):
                s, e = off + s, off + e
                inside_mask = any(s < he and hs < e for hs, he in held)
                if not inside_mask and self._keep(text[s:e]):
                    out.append(Candidate(text=text[s:e], start=s, end=e, kind=self.labels[label]))
        return out
