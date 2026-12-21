import importlib.util
import os
import re

import numpy as np
import pytest
import vicary_gliner as vg


def _probs(words: int, classes: int, marks: dict[tuple[int, int, int], float]) -> np.ndarray:
    p = np.full((words, classes, 3), 0.01)
    for (w, c, axis), v in marks.items():
        p[w, c, axis] = v
    return p


def test_a_span_needs_start_end_and_every_inside_word_above_the_threshold():
    p = _probs(4, 1, {(1, 0, 0): 0.9, (2, 0, 1): 0.8, (1, 0, 2): 0.7, (2, 0, 2): 0.6})
    assert vg.decode_token_level(p, 0.5) == [(1, 2, 0, pytest.approx(0.6))]
    p[2, 0, 2] = 0.4
    assert vg.decode_token_level(p, 0.5) == []


def test_start_and_end_must_share_a_class():
    p = _probs(3, 2, {(0, 0, 0): 0.9, (1, 1, 1): 0.9, (0, 0, 2): 0.9, (1, 0, 2): 0.9})
    assert vg.decode_token_level(p, 0.5) == []


def test_overlapping_spans_keep_the_higher_score():
    p = _probs(3, 2, {(0, 0, 0): 0.9, (1, 0, 1): 0.9, (0, 0, 2): 0.9, (1, 0, 2): 0.9,
                      (1, 1, 0): 0.95, (1, 1, 1): 0.95, (1, 1, 2): 0.95})
    assert [s[:3] for s in vg.decode_token_level(p, 0.5)] == [(1, 1, 1)]


def test_words_split_like_gliner():
    assert [w for w, _, _ in vg.split_words("Mrs. O'Neil-Park lives at 12 Elm_St.")] == \
        ["Mrs", ".", "O", "'", "Neil-Park", "lives", "at", "12", "Elm_St", "."]


def test_threshold_resolves_argument_then_env_then_default(monkeypatch):
    monkeypatch.delenv(vg.THRESHOLD_ENV_VAR, raising=False)
    assert vg._threshold(None) == vg.DEFAULT_THRESHOLD
    monkeypatch.setenv(vg.THRESHOLD_ENV_VAR, "")
    assert vg._threshold(None) == vg.DEFAULT_THRESHOLD
    monkeypatch.setenv(vg.THRESHOLD_ENV_VAR, "0.3")
    assert vg._threshold(None) == 0.3
    assert vg._threshold(0.55) == 0.55
    for bad in (0.0, 1.0, float("nan")):
        with pytest.raises(ValueError):
            vg._threshold(bad)


def test_common_word_filter_reads_on_or_off(monkeypatch):
    monkeypatch.setenv(vg.COMMON_WORD_FILTER_ENV_VAR, "OFF")
    assert vg._common_word_filter(None) is False
    monkeypatch.setenv(vg.COMMON_WORD_FILTER_ENV_VAR, "maybe")
    with pytest.raises(ValueError):
        vg._common_word_filter(None)
    assert vg._common_word_filter(True) is True


def test_no_model_dir_is_refused(monkeypatch):
    monkeypatch.delenv(vg.MODEL_DIR_ENV_VAR, raising=False)
    with pytest.raises(ValueError, match=vg.MODEL_DIR_ENV_VAR):
        vg.GlinerSource()


MODEL_DIR = os.environ.get(vg.MODEL_DIR_ENV_VAR)
needs_model = pytest.mark.skipif(not MODEL_DIR, reason=f"set {vg.MODEL_DIR_ENV_VAR}")
needs_reference = pytest.mark.skipif(importlib.util.find_spec("gliner") is None,
                                     reason="install the parity extra")

TEXTS = (
    "my mom, born sidhu, grew up near east robert with eleven cousins.",
    "Emergency contact: Forum Chopra (mother)\nWork: hospital",
    "i walk home to 565 mark street, south mark, ak every day after the last bell",
    "Thank you, Mahika: your card made my whole week.",
    "We went to the public library and read about the old factory in town.",
)


@needs_model
@needs_reference
def test_entities_match_the_reference_gliner_exactly():
    from gliner import GLiNER

    ref = GLiNER.from_pretrained(MODEL_DIR, load_onnx_model=True, load_tokenizer=True,
                                 onnx_model_file=vg.DEFAULT_ONNX_FILE)
    ours = vg.GlinerSource(MODEL_DIR, threshold=0.3, common_word_filter=False)
    for text in TEXTS:
        want = sorted((e["start"], e["end"], e["label"], round(e["score"], 6))
                      for e in ref.predict_entities(text, list(vg.DEFAULT_LABELS), threshold=0.3))
        got = sorted((s, e, label, round(score, 6)) for s, e, label, score in ours.entities(text))
        assert got == want, text


@needs_model
def test_candidates_hold_their_text_and_drop_common_words():
    source = vg.GlinerSource(MODEL_DIR, threshold=0.3)
    text = TEXTS[4] + " " + TEXTS[0]
    found = list(source(text))
    assert all(text[c.start:c.end] == c.text for c in found)
    assert not {"library", "public", "town", "factory"} & {c.text.lower() for c in found}
    assert "sidhu" in {c.text for c in found}


@needs_model
def test_masks_an_earlier_pass_wrote_are_never_candidates():
    # a later classifier pass sees native's placeholders; GLiNER tags USERNAME_1 without the braces
    text = "my friend {USERNAME_1} met {name_1} and jim sidhu at the {LOCATION_2} library."
    held = [(m.start(), m.end()) for m in re.finditer(r"\{[^}]*\}", text)]
    found = list(vg.GlinerSource(MODEL_DIR, threshold=0.3)(text))
    assert any(c.text == "jim sidhu" for c in found)
    assert not [c for c in found if any(c.start < e and s < c.end for s, e in held)]
