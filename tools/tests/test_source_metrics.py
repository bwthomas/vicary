"""The pure parts of `tools/source_metrics.py`: injection, the bound, the arms and inputs."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

from vicary.sources import ASSOCIATION_TYPES

ROOT = Path(__file__).resolve().parents[2]


def _load():
    spec = importlib.util.spec_from_file_location(
        "source_metrics", ROOT / "tools" / "source_metrics.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


sm = _load()


def test_inject_lands_after_the_middle_sentence_break():
    assert sm.inject("A b. C d. E f.", "X.") == "A b. C d. X. E f."


def test_inject_appends_to_text_without_a_break():
    assert sm.inject("no break here", "X.") == "no break here X. "


def test_zero_classmates_is_the_rule_of_three():
    assert sm.upper_95(0, 739) == 3 / 739


def test_a_seen_classmate_gives_the_exact_binomial_bound():
    # Clopper-Pearson one-sided 95% for 1 in 100 is 0.0466.
    assert abs(sm.upper_95(1, 100) - 0.0466) < 0.0005


def test_the_bound_grows_with_each_classmate_seen():
    assert sm.upper_95(0, 739) < sm.upper_95(1, 739) < sm.upper_95(2, 739)


def test_every_association_type_is_an_arm():
    assert set(ASSOCIATION_TYPES) <= set(sm.ARMS)
    assert sm.ARMS["all6"] == tuple(ASSOCIATION_TYPES)
    assert sm.ARMS["none"] == ()


def test_shipped_inputs_have_the_counts_the_docs_quote():
    inputs = ROOT / "tools" / "source_metrics"
    assert len(json.loads((inputs / "classmates_dev.json").read_text())) == 40
    assert len(json.loads((inputs / "classmates_test.json").read_text())) == 89
    lit = [json.loads(line) for line in (inputs / "literary_essays.jsonl").open()]
    assert len(lit) == 30 and sum(len(d["labels"]) for d in lit) == 45


def test_every_classmate_sentence_names_its_slot():
    inputs = ROOT / "tools" / "source_metrics"
    for name in ("classmates_dev.json", "classmates_test.json"):
        assert all("{N}" in s for s in json.loads((inputs / name).read_text()))
