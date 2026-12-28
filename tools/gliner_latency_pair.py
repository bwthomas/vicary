#!/usr/bin/env python3
"""Is the GLiNER plugin slower than its benchmark? Exit 1 past ``tolerance_pct``.

The benchmark is the plugin's code at the newest release tag that has the lowercase setting,
or at ``--ref``. Both sides run here, in one process, in alternating order, on the same essays
in lowercase and as typed. With no such release yet the timing is printed and nothing is held
to it; a checkout without release tags is an error. Needs the plugin's dependencies and
``VICARY_GLINER_MODEL_DIR``.
"""
from __future__ import annotations

import argparse
import importlib.util
import io
import json
import re
import statistics
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = "python/plugins/gliner/src/vicary_gliner"
SETTING = "DEFAULT_LOWERCASE_THRESHOLD"


def git(*args: str) -> bytes:
    return subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True).stdout


def benchmark_ref() -> str | None:
    """The newest final release behind this code whose plugin has the lowercase setting."""
    # A tag on HEAD is this very code, unless the plugin has edits not yet committed.
    here = ([] if git("status", "--porcelain", "--", PACKAGE).strip()
            else git("tag", "--points-at", "HEAD").decode().split())
    tags = [t for t in git("tag", "--merged", "HEAD", "--sort=-v:refname").decode().split()
            if re.fullmatch(r"v\d+\.\d+\.\d+", t) and t not in here]
    if not tags:
        raise SystemExit("no earlier release tag is reachable from HEAD: fetch the full history "
                         "and its tags")
    for tag in tags:
        found = subprocess.run(["git", "grep", "-q", SETTING, tag, "--", PACKAGE], cwd=ROOT)
        if found.returncode == 0:
            return tag
        if found.returncode > 1:  # 1 is "not found"; anything else is git failing
            raise SystemExit(f"git grep failed on {tag}")
    return None


def load(name: str, package: Path):
    spec = importlib.util.spec_from_file_location(
        name, package / "__init__.py", submodule_search_locations=[str(package)])
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module.GlinerSource()


def compare(benchmark, current, texts: list[str], rounds: int) -> dict:
    """Median over rounds of each side's total ms per essay, and the percent between them."""
    sides, totals = {"benchmark": benchmark, "current": current}, {"benchmark": [], "current": []}
    for r in range(rounds + 1):
        spent = dict.fromkeys(sides, 0.0)
        for i, text in enumerate(texts):
            for name in (list(sides) if (r + i) % 2 else list(sides)[::-1]):
                start = time.perf_counter()
                sides[name](text)
                spent[name] += time.perf_counter() - start
        if r:  # the first round warms both up
            for name in sides:
                totals[name].append(spent[name] * 1000 / len(texts))
    ms = {name: statistics.median(v) for name, v in totals.items()}
    return {**{f"{k}_ms": round(v, 3) for k, v in ms.items()},
            "delta_pct": round(100 * (ms["current"] / ms["benchmark"] - 1), 2)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--ref", help="benchmark commit; default: the newest release with the setting")
    ap.add_argument("--rounds", type=int, default=8)
    args = ap.parse_args(argv)
    if args.rounds < 1:
        ap.error("--rounds must be at least 1")
    limit = json.loads((ROOT / "conformance/latency_baseline.json").read_text())["tolerance_pct"]
    ref = args.ref or benchmark_ref()
    corpus = json.loads((ROOT / "conformance/corpora/persuade-20/essays.json").read_text())
    texts = [essay["text"] for essay in corpus["essays"]]
    with tempfile.TemporaryDirectory() as tmp:
        current = load("gliner_current", ROOT / PACKAGE)
        benchmark = current
        if ref:
            with tarfile.open(fileobj=io.BytesIO(git("archive", ref, PACKAGE))) as tar:
                tar.extractall(tmp, filter="data")
            benchmark = load("gliner_benchmark", Path(tmp) / PACKAGE)
        rows = {"lowercase": compare(benchmark, current, [t.lower() for t in texts], args.rounds),
                "as typed": compare(benchmark, current, texts, args.rounds)}
    record = {"benchmark": ref, "tolerance_pct": limit, "essays": len(texts),
              "rounds": args.rounds, **rows}
    print(json.dumps(record, indent=2))
    if not ref:
        print("no release has the lowercase setting yet: this run compares the code with itself "
              "and is not held to a limit", file=sys.stderr)
        return 0
    return int(any(row["delta_pct"] > limit for row in rows.values()))


if __name__ == "__main__":
    raise SystemExit(main())
