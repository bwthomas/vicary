"""The GLiNER plugin's speed check, run on a throwaway repository with stand-in plugins."""
from __future__ import annotations

import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    "gliner_latency_pair", Path(__file__).resolve().parents[1] / "gliner_latency_pair.py")
pair = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pair)

#: Spends ``lower`` or ``cased`` ms a text, so each casing's time is known.
PLUGIN = """
import time
{setting} = 0.3
class GlinerSource:
    def __call__(self, text):
        end = time.perf_counter() + ({lower} if text == text.lower() else {cased}) / 1000
        while time.perf_counter() < end:
            pass
"""


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setattr(pair, "ROOT", tmp_path)
    (tmp_path / pair.PACKAGE).mkdir(parents=True)
    corpus = tmp_path / "conformance/corpora/persuade-20/essays.json"
    corpus.parent.mkdir(parents=True)
    corpus.write_text(json.dumps({"essays": [{"text": f"Essay {i}"} for i in range(4)]}))
    (tmp_path / "conformance/latency_baseline.json").write_text('{"tolerance_pct": 8.0}')
    _git("init", "-q")
    return tmp_path


def _git(*args: str) -> None:
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com",
                    "-c", "commit.gpgsign=false", *args], cwd=pair.ROOT, check=True)


def _plugin(lower: float, cased: float, tag: str = "", setting: str = pair.SETTING) -> None:
    (pair.ROOT / pair.PACKAGE / "__init__.py").write_text(
        PLUGIN.format(lower=lower, cased=cased, setting=setting))
    _git("add", "-A")
    _git("commit", "-q", "--allow-empty", "-m", "x")
    if tag:
        _git("tag", tag)


@pytest.mark.parametrize("lower, cased, fails", [
    (2.0, 2.0, 0), (1.0, 1.0, 0), (2.5, 2.0, 1), (2.0, 2.5, 1)])
def test_more_than_8_percent_slower_in_either_casing_fails(repo, lower, cased, fails):
    _plugin(2.0, 2.0, "v1.0.0")
    _plugin(lower, cased)
    assert pair.main(["--rounds", "5"]) == fails


def test_the_benchmark_is_the_newest_final_release_with_the_setting(repo, capsys):
    _plugin(0.1, 0.1, "v0.9.0")
    _plugin(0.2, 0.2, "v0.10.0")
    _plugin(0.3, 0.3, "v1.0.0-rc1")
    _plugin(0.4, 0.4, "v1.0.0", setting="OTHER")
    _plugin(0.5, 0.5, "v1.1.0")
    assert pair.benchmark_ref() == "v0.10.0"
    pair.main(["--rounds", "1"])
    assert json.loads(capsys.readouterr().out)["benchmark"] == "v0.10.0"


def test_no_release_with_the_setting_holds_nothing_to_a_limit(repo):
    _plugin(0.1, 0.1, "v1.0.0", setting="OTHER")
    _plugin(5.0, 5.0)
    assert pair.main(["--rounds", "1"]) == 0


def test_edits_on_top_of_the_release_itself_are_held_to_it(repo):
    _plugin(0.1, 0.1, "v0.9.0", setting="OTHER")
    _plugin(1.0, 1.0, "v1.0.0")
    assert pair.benchmark_ref() is None
    (pair.ROOT / pair.PACKAGE / "__init__.py").write_text(
        PLUGIN.format(lower=9.0, cased=9.0, setting=pair.SETTING))
    assert pair.benchmark_ref() == "v1.0.0"
    assert pair.main(["--rounds", "1"]) == 1


def test_a_checkout_without_release_tags_is_an_error_not_a_pass(repo):
    _plugin(0.1, 0.1)
    with pytest.raises(SystemExit, match="no earlier release tag"):
        pair.main(["--rounds", "1"])


def test_a_failing_git_is_an_error_not_a_missing_benchmark(repo, monkeypatch):
    _plugin(0.1, 0.1, "v1.0.0")
    _plugin(0.2, 0.2)
    monkeypatch.setattr(pair, "SETTING", r"\(")  # no valid pattern: git grep exits 128
    with pytest.raises(SystemExit, match="git grep failed"):
        pair.benchmark_ref()


@pytest.mark.parametrize("delta,code", [(7.9, 0), (8.1, 1)])
def test_the_limit_is_eight_percent(repo, monkeypatch, delta, code):
    _plugin(0.1, 0.1, "v1.0.0")
    _plugin(0.2, 0.2)
    monkeypatch.setattr(pair, "compare", lambda *_: {"delta_pct": delta})
    assert pair.main([]) == code


def test_the_plugin_has_the_setting_the_benchmark_is_chosen_by():
    assert f"\n{pair.SETTING} = " in (pair.ROOT / pair.PACKAGE / "__init__.py").read_text()
