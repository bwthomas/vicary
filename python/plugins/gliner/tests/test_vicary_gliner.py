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
    var = vg.COMMON_WORD_FILTER_ENV_VAR
    monkeypatch.setenv(var, "OFF")
    assert vg._on_off(None, var) is False
    monkeypatch.setenv(var, "maybe")
    with pytest.raises(ValueError):
        vg._on_off(None, var)
    assert vg._on_off(True, var) is True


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


VOCABULARY = vg._load_vocabulary()


def _filtering_source(vocabulary: bool, common_words: bool = True) -> vg.GlinerSource:
    source = object.__new__(vg.GlinerSource)
    source.common_word_filter, source.vocabulary_filter = common_words, vocabulary
    source._common = frozenset({"my", "the", "and", "we", "met"}) if common_words else frozenset()
    source._words, source._surnames = VOCABULARY
    return source


def _keeps(source: vg.GlinerSource, text: str, span: str | None = None) -> bool:
    # whether the source keeps ``span`` where it first occurs in ``text`` (default: all of it)
    at = text.index(span) if span else 0
    return source._keep(text, at, at + len(span or text))


def test_kinship_words_alone_are_not_names():
    # GLiNER tags "great-grandpa" and "my dad" as names; a name beside them still is one
    source = _filtering_source(False)
    for span in ("great-grandpa", "my dad", "mom and dad", "Grandmother", "my step-mom"):
        assert not _keeps(source, span), span
    for span in ("great-grandpa martin", "Aunt Okafor", "sidhu"):
        assert _keeps(source, span), span


def test_kinship_dropping_belongs_to_the_common_word_filter():
    assert _keeps(_filtering_source(False, common_words=False), "great-grandpa")


def test_vocabulary_filter_drops_dictionary_words_and_their_plurals():
    on, off = _filtering_source(True), _filtering_source(False)
    for span in ("simple library", "the library", "Simple", "tables", "dishes"):
        assert not _keeps(on, span), span
        assert _keeps(off, span), span
    # a dictionary word that 2,000+ Americans carry as a surname is a name first
    for span in ("baker", "Mrs. Rice", "sidhu", "Hill", "urban areas"):
        assert _keeps(on, span), span


def test_a_word_capitalised_mid_sentence_is_a_name():
    on = _filtering_source(True)
    text = "Yesterday we met Iris and Dawn. Dawn came too.\nAmber"
    assert _keeps(on, text, "Iris") and _keeps(on, text, "Dawn")
    # at the start of a sentence or a line the capital says nothing
    assert not _keeps(on, text, "Dawn came too")
    assert not _keeps(on, text, "Amber")
    assert not _keeps(on, '("Lily')
    # an abbreviation's period does not start a sentence, and shouting is not a name
    assert _keeps(on, "we met Ms. Lily", "Lily")
    assert not _keeps(on, "we met THE LIBRARY", "THE LIBRARY")
    assert not _keeps(on, "yesterday we met dawn", "dawn")


def test_kinship_surnames_are_names_only_when_capitalised_mid_sentence():
    on = _filtering_source(True)
    assert "son" in VOCABULARY[1] and "parent" in VOCABULARY[1]
    for text, span in (("we met Mr. Son", "Son"), ("we met Ana Cousin", "Cousin")):
        assert _keeps(on, text, span), span
    for text, span in (("we met my son", "son"), ("we met my parents", "parents"),
                       ("Son came", "Son")):
        assert not _keeps(on, text, span), span


def test_plurals_of_common_surnames_and_possessives():
    on = _filtering_source(True)
    assert "bakers" not in VOCABULARY[1]
    assert _keeps(on, "bakers")
    # "my mom's" is kin once the 's goes; "Dawn’s" mid-sentence is a name like "Dawn"
    assert not _keeps(on, "we met my mom's", "my mom's")
    assert not _keeps(on, "we met my Mom’s", "my Mom’s")
    assert _keeps(on, "we met Dawn’s", "Dawn’s") and not _keeps(on, "Dawn’s")
    assert not _keeps(on, "tables'")


def test_vocabulary_lists_ship_with_the_package():
    words, surnames = VOCABULARY
    assert len(words) > 200_000 and "doctor" in words
    assert "baker" in surnames and "library" not in surnames


def test_the_built_wheel_carries_the_vocabulary(tmp_path):
    import shutil
    import subprocess
    import sys
    import zipfile
    from pathlib import Path

    # build from a clean copy: a stale build/ or egg-info would carry the data in anyway
    plugin = tmp_path / "plugin"
    shutil.copytree(Path(__file__).resolve().parents[1], plugin,
                    ignore=shutil.ignore_patterns("build", "*.egg-info", "__pycache__"))
    subprocess.run([sys.executable, "-m", "pip", "wheel", "--no-deps", "--no-build-isolation",
                    "-q", "-w", str(tmp_path), str(plugin)], check=True)
    names = zipfile.ZipFile(next(tmp_path.glob("vicary_gliner-*.whl"))).namelist()
    for data in ("common_surnames.txt", "dictionary_words.txt.gz"):
        assert f"vicary_gliner/data/{data}" in names, names


@pytest.mark.skipif(not os.path.exists("/usr/share/dict/words"), reason="no web2 here")
def test_the_vocabulary_rebuilds_byte_for_byte(tmp_path):
    import hashlib
    import runpy
    from pathlib import Path

    plugin = Path(__file__).resolve().parents[1]
    words = Path("/usr/share/dict/words")
    build = runpy.run_path(str(plugin / "scripts" / "build_vocabulary.py"))
    if hashlib.sha256(words.read_bytes()).hexdigest() != build["WORDS_SHA256"]:
        pytest.skip("this host's words file is not the pinned web2")
    build["build"](words, build["REPO"] / "conformance/census/surnames.txt.gz", tmp_path)
    data = plugin / "src" / "vicary_gliner" / "data"
    for name in ("common_surnames.txt", "dictionary_words.txt.gz"):
        assert (tmp_path / name).read_bytes() == (data / name).read_bytes(), name


def test_new_knobs_read_on_or_off(monkeypatch):
    for var in (vg.VOCABULARY_FILTER_ENV_VAR, vg.CUE_PASS_ENV_VAR):
        monkeypatch.setenv(var, "off")
        assert vg._on_off(None, var) is False
        monkeypatch.setenv(var, "")
        assert vg._on_off(None, var) is True
        monkeypatch.setenv(var, "sometimes")
        with pytest.raises(ValueError, match=var):
            vg._on_off(None, var)


def test_cue_pass_reruns_only_cued_sentences_and_never_overlaps():
    # the window call misses "sidhu"; only the cued sentence's own call finds it
    text = "We read a book. My mom's maiden name is sidhu. Then lunch."
    calls = []

    def entities(chunk, threshold):
        calls.append(chunk)
        at = chunk.find("sidhu")
        return [(at, at + 5, "name", 0.9)] if at >= 0 and len(chunk) < 40 else []

    source = _cue_source(entities)
    source.cue_pass = False
    assert list(source(text)) == []
    source.cue_pass = True
    found = list(source(text))
    assert [(c.text, text[c.start:c.end]) for c in found] == [("sidhu", "sidhu")]
    assert calls[-1] == " My mom's maiden name is sidhu."


def test_cue_sentence_ending_in_a_colon_takes_the_next_line():
    text = "Mother's maiden name:\nOkafor\nGrade: 7"
    seen = []
    _cue_source(lambda chunk, _: seen.append(chunk) or [])(text)
    assert seen[-1] == "Mother's maiden name:\nOkafor\n"


def _cue_source(entities, vocabulary: bool = False) -> vg.GlinerSource:
    source = _filtering_source(vocabulary)
    source.labels, source.window_sentences, source.cue_pass = dict(vg.DEFAULT_LABELS), 6, True
    source.threshold, source.lowercase_threshold, source.lowercase_window_sentences = 0.4, 0.3, 1
    source.entities = entities
    return source


def _spans_of(text: str, *spans: str, cue_only: bool = False):
    # an ``entities`` stub that finds ``spans``; with cue_only, only in calls shorter than text
    def entities(chunk, threshold):
        if cue_only and len(chunk) >= len(text):
            return []
        return [(chunk.find(w), chunk.find(w) + len(w), "name", 0.9) for w in spans if w in chunk]
    return entities


def test_text_left_unread_holds_no_word_the_filter_would_keep():
    # the stub finds every word, so a name missing below was skipped, not missed by the model
    read = []

    def entities(chunk, threshold):
        read.append(chunk)
        return [(m.start(), m.end(), "name", 0.9) for m in vg._WORD.finditer(chunk)]

    source = _cue_source(entities, vocabulary=True)
    source.cue_pass = False
    for text, names in (
            ("We met the library. We met Okafor.", ["Okafor"]),
            ("The library\nand the O'Malley's garden", ["O", "Malley"]),
            ("my friend's library: Sidhu", ["friend", "Sidhu"]),
            ("We met the teacher’s dog. My library's garden.", []),
            ("we met the teacher and\nmet okafor", ["okafor"])):
        want = [(m.start(), m.end()) for m in vg._WORD.finditer(text)
                if source._keep(text, m.start(), m.end())]
        assert [(c.start, c.end) for c in source(text)] == want, text
        assert [text[s:e] for s, e in want] == names, text
    assert not any("teacher’s dog" in chunk for chunk in read)


def test_cue_words_and_their_boundaries():
    for line in ("my stepmom kept it", "Step-mother", "our mommy's name", "both mothers came",
                 "my moms", "his surname", "née", "nee", "old name", "last names", "family name",
                 "they married", "the wedding", "grandmas"):
        assert vg._CUE.search(line), line
    for line in ("momentum", "summary", "nameless", "a renee"):
        assert not vg._CUE.search(line), line


def test_cue_line_ending_in_a_question_mark_or_bare_newline_takes_the_next_line():
    for text, want in (("What was your mom's maiden name? Okafor. Grade 7.",
                        "What was your mom's maiden name? Okafor."),
                       ("Mother's maiden name\nOkafor\nGrade 7",
                        "Mother's maiden name\nOkafor\n")):
        seen = []
        _cue_source(lambda chunk, _, seen=seen: seen.append(chunk) or [])(text)
        assert seen[-1] == want, text


def test_cue_line_that_ends_a_sentence_or_the_text_stands_alone():
    for text, want in (("My mom is kind.\nOkafor came.", "My mom is kind.\n"),
                       ("Grade 7. Mother's maiden name:", " Mother's maiden name:")):
        seen = []
        _cue_source(lambda chunk, _, seen=seen: seen.append(chunk) or [])(text)
        assert seen[-1] == want, text


def test_cued_span_never_covers_a_placeholder():
    text = "Hi. My mom's name is {NAME_1} Okafor."
    found = _cue_source(_spans_of(text, "{NAME_1} Okafor", cue_only=True))(text)
    assert list(found) == []


def test_cued_span_still_faces_the_keep_filter():
    text = "Hi. My mom's maiden name was the library."
    cue = _spans_of(text, "the library", cue_only=True)
    assert list(_cue_source(cue, vocabulary=True)(text)) == []
    assert [c.text for c in _cue_source(cue)(text)] == ["the library"]


def test_cued_span_replaces_a_window_span_it_contains():
    text = "Hi. My mom's maiden name is Mary Okafor."
    window, cue = _spans_of(text, "Mary"), _spans_of(text, "Mary Okafor", cue_only=True)
    found = list(_cue_source(lambda *call: window(*call) + cue(*call))(text))
    assert [c.text for c in found] == ["Mary Okafor"]


def test_cued_span_that_only_partly_overlaps_a_window_span_is_dropped():
    text = "Hi. My mom's maiden name is Mary Okafor Lee."
    window, cue = _spans_of(text, "Okafor Lee"), _spans_of(text, "Mary Okafor", cue_only=True)
    found = list(_cue_source(lambda *call: window(*call) + cue(*call))(text))
    assert [c.text for c in found] == ["Okafor Lee"]


class _FakeTokenizer:
    @staticmethod
    def from_file(path):
        return _FakeTokenizer()


@pytest.fixture
def fake_model(tmp_path, monkeypatch):
    # a model directory the constructor accepts without onnxruntime or a real export
    import json

    (tmp_path / "gliner_config.json").write_text(json.dumps(
        {"span_mode": "token_level", "ent_token": "<<ENT>>", "sep_token": "<<SEP>>"}))
    monkeypatch.setattr(vg, "Tokenizer", _FakeTokenizer)
    monkeypatch.setattr(vg.ort, "InferenceSession", lambda *a, **k: None)
    for var in (vg.VOCABULARY_FILTER_ENV_VAR, vg.CUE_PASS_ENV_VAR, vg.COMMON_WORD_FILTER_ENV_VAR):
        monkeypatch.delenv(var, raising=False)
    return tmp_path


def test_knobs_default_on_when_unset(fake_model):
    source = vg.GlinerSource(fake_model)
    assert source.cue_pass and source.vocabulary_filter and source.common_word_filter


def test_the_constructor_argument_beats_the_env_var(fake_model, monkeypatch):
    monkeypatch.setenv(vg.CUE_PASS_ENV_VAR, "on")
    monkeypatch.setenv(vg.VOCABULARY_FILTER_ENV_VAR, "on")
    source = vg.GlinerSource(fake_model, cue_pass=False, vocabulary_filter=False)
    assert source.cue_pass is False and source.vocabulary_filter is False
    monkeypatch.setenv(vg.CUE_PASS_ENV_VAR, "off")
    monkeypatch.setenv(vg.VOCABULARY_FILTER_ENV_VAR, "off")
    source = vg.GlinerSource(fake_model)
    assert source.cue_pass is False and source.vocabulary_filter is False
    assert vg.GlinerSource(fake_model, cue_pass=True).cue_pass is True


def test_cue_pass_off_makes_no_cued_calls(fake_model, monkeypatch):
    monkeypatch.setenv(vg.CUE_PASS_ENV_VAR, "off")
    source = vg.GlinerSource(fake_model)
    calls = []
    source.entities = lambda chunk, _: calls.append(chunk) or []
    source("We read. My mom's maiden name is Okafor.")
    assert len(calls) == 1


def _calls(text: str) -> list[tuple[str, float]]:
    # each model call a source makes over ``text``, with the cue pass off
    calls = []
    source = _cue_source(lambda chunk, threshold: calls.append((chunk, threshold)) or [])
    source.cue_pass = False
    source(text)
    return calls


def test_lower_case_text_is_read_a_sentence_at_a_time_at_its_own_threshold():
    assert _calls("we met sidhu. then lunch.") == [("we met sidhu.", 0.3), (" then lunch.", 0.3)]


def test_one_capital_keeps_the_usual_window_and_threshold():
    text = "we met Sidhu. then lunch."
    assert _calls(text) == [(text, 0.4)]


def test_vicarys_own_masks_are_not_capitals():
    text = "we met {USERNAME_1}. then lunch."
    assert _calls(text) == [("we met {USERNAME_1}.", 0.3), (" then lunch.", 0.3)]


def test_the_cue_pass_uses_the_lower_case_threshold_too():
    calls = []
    _cue_source(lambda chunk, threshold: calls.append((chunk, threshold)) or [])(
        "we read. my mom's maiden name:\nsidhu.")
    assert calls[-1] == (" my mom's maiden name:\nsidhu.", 0.3) and len(calls) == 4


def test_a_cued_sentence_the_window_pass_already_read_is_not_read_again():
    calls = []
    _cue_source(lambda chunk, _: calls.append(chunk) or [])(
        "we read. my mom's maiden name is sidhu.")
    assert calls == ["we read.", " my mom's maiden name is sidhu."]


@pytest.mark.parametrize("text, reads", [
    ("the library was quiet.", 0),
    ("the library was quiet with sidhu.", 1),
    ("the library's quiet.", 0),
    # "qz" is no word, and a span may start after the apostrophe
    ("the library'qz quiet.", 1),
    ("THE LIBRARY. Quiet.", 0),
    ("we saw Quiet there.", 1),
])
def test_only_text_the_keep_filter_could_keep_a_span_of_is_read(text, reads):
    calls = []
    _cue_source(lambda chunk, _: calls.append(chunk) or [], vocabulary=True)(text)
    assert len(calls) == reads


def test_the_lower_case_threshold_resolves_argument_then_env_then_default(fake_model, monkeypatch):
    monkeypatch.delenv(vg.LOWERCASE_THRESHOLD_ENV_VAR, raising=False)
    monkeypatch.setenv(vg.THRESHOLD_ENV_VAR, "0.6")
    source = vg.GlinerSource(fake_model)
    assert (source.threshold, source.lowercase_threshold) == (0.6, vg.DEFAULT_LOWERCASE_THRESHOLD)
    monkeypatch.setenv(vg.LOWERCASE_THRESHOLD_ENV_VAR, "0.25")
    assert vg.GlinerSource(fake_model).lowercase_threshold == 0.25
    assert vg.GlinerSource(fake_model, lowercase_threshold=0.5).lowercase_threshold == 0.5
    with pytest.raises(ValueError, match="lowercase_window_sentences"):
        vg.GlinerSource(fake_model, lowercase_window_sentences=0)
