"""A previous release reads this checkout's frames and plan, and times the same essays.

The pair stages the previous release with this checkout's `conformance/`
(`latency_pair.worktree`, then `prepare`), and `latency_measure.plan_cases` then builds the cases
with the previous release's own reader. A frame or plan field that reader cannot
parse kills the pair before it measures; one it parses differently times other
text, which the pair only notices by digest. So each baseline release must build
exactly the cases this checkout builds.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

# Releases the pair has timed against; a newer frames.json must stay readable by each.
BASELINES = ("v0.3.2", "v0.4.0")

PROBE = """
import hashlib, json, sys
sys.path.insert(0, sys.argv[1])
import latency_measure
corpus_id, cases = latency_measure.plan_cases()
text = "".join(c.text for c in cases)
print(json.dumps({"corpus": corpus_id, "cases": len(cases),
                  "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest()}))
"""


def _latency_pair():
    path = ROOT / "tools" / "latency_pair.py"
    spec = importlib.util.spec_from_file_location("latency_pair", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["latency_pair"] = module
    spec.loader.exec_module(module)
    return module


def _plan(src: Path) -> dict:
    env = dict(os.environ, VICARY_MEASURE_SRC=str(src))
    proc = subprocess.run(
        [sys.executable, "-c", PROBE, str(ROOT / "tools")],
        cwd=ROOT / "python", env=env, capture_output=True, text=True, check=False,
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout.strip().splitlines()[-1])


def _has_tag(tag: str) -> bool:
    return subprocess.run(
        ["git", "rev-parse", "--verify", "--quiet", f"{tag}^{{commit}}"],
        cwd=ROOT, capture_output=True, check=False,
    ).returncode == 0


@pytest.mark.parametrize("tag", BASELINES)
def test_a_previous_release_builds_the_cases_this_checkout_builds(tag, tmp_path):
    if not _has_tag(tag):
        pytest.skip(f"{tag} is not in this clone (shallow checkout)")
    pair = _latency_pair()
    tree = tmp_path / "prev"
    try:
        # The pair's own staging, so this test breaks when the pair would.
        pair.worktree(ROOT, tag, tree)
        pair.prepare("python", ROOT, tree)
        there = _plan(tree / "python" / "src")
    finally:
        subprocess.run(["git", "worktree", "remove", "--force", str(tree)],
                       cwd=ROOT, capture_output=True, check=False)
    here = _plan(ROOT / "python" / "src")

    assert here["cases"] > 0
    assert there == here
