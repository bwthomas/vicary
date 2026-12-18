"""One table per battery from a harness run directory (BT-1761)."""

from __future__ import annotations

import glob
import json
import os
import statistics
import sys
from collections import defaultdict

ORDER = ["guard-native-gazetteer-lowercase", "ml-gliner-pii-edge", "ml-gliner-pii-edge+native",
         "ml-deid-roberta-int8", "ml-deid-roberta-int8+native",
         "ml-gliner-pii-edge-cand", "ml-deid-roberta-int8-cand",
         "ml-distilbert-ner-fp32", "ml-distilbert-ner-fp32-cand", "ml-distilbert-ner-int8-cand"]
SHORT = dict(zip(ORDER, ["A native", "G gliner", "G+A", "R roberta", "R+A", "G>A", "R>A",
                         "D distilbert", "D>A", "Dq>A"]))


def rows(path):
    if not os.path.exists(path):
        return []
    return [json.loads(line) for line in open(path, encoding="utf-8") if line.strip()]


def pct(k, n):
    return f"{100 * k / n:5.1f} ({k}/{n})" if n else "   –"


def arm_of(rec):
    return rec["mode"].split(":")[0]


def spans_table(recs, title, with_latency):
    by = defaultdict(list)
    for r in recs:
        by[arm_of(r)].append(r)
    print(f"\n## {title}")
    hdr = "| arm | recall visible | recall held-out | keeps visible | keeps held-out | base over-fire spans |"
    if with_latency:
        hdr += " p50 / p95 ms |"
    print(hdr)
    print("|" + "---|" * (hdr.count("|") - 1))
    for arm in ORDER:
        rs = by.get(arm)
        if not rs:
            continue
        c = defaultdict(lambda: [0, 0])
        for r in rs:
            for s in r["spans"]:
                key = (s["verdict"], s["held_out"])
                c[key][0] += s["passed"]
                c[key][1] += 1
        fp = sum(r.get("base_fp_spans", 0) for r in rs)
        line = (f"| {SHORT[arm]} | {pct(*c[('redact', False)])} | {pct(*c[('redact', True)])} | "
                f"{pct(*c[('keep', False)])} | {pct(*c[('keep', True)])} | "
                f"{fp if 'base_fp_spans' in rs[0] else '–'} |")
        if with_latency:
            lat = sorted(r["latency_ms"] for r in rs if "latency_ms" in r)
            if lat:
                p95 = lat[min(len(lat) - 1, int(round(0.95 * (len(lat) - 1))))]
                line += f" {statistics.median(lat):.0f} / {p95:.0f} |"
            else:
                line += " – |"
        print(line)


def figures_table(recs):
    by = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    for r in recs:
        for s in r["spans"]:
            form = "full" if s["frame_id"].startswith("fig-full") else "surname"
            by[arm_of(r)][form][0] += s["passed"]
            by[arm_of(r)][form][1] += 1
    print("\n## figures (held-out public figures, KEEP)")
    print("| arm | full name kept | bare surname kept |")
    print("|---|---|---|")
    for arm in ORDER:
        if arm in by:
            print(f"| {SHORT[arm]} | {pct(*by[arm]['full'])} | {pct(*by[arm]['surname'])} |")


def strata_table(run_dir):
    print("\n## strata (bare-surname leak by Census stratum; recall = surname masked)")
    out = {}
    for path in sorted(glob.glob(os.path.join(run_dir, "strata-*.draws.jsonl"))):
        name = os.path.basename(path)[len("strata-"):-len(".draws.jsonl")].replace("_native", "+native")
        c = defaultdict(lambda: [0, 0])
        for d in rows(path):
            c[d["stratum"]][0] += bool(d["redacted"])
            c[d["stratum"]][1] += 1
            c["ALL"][0] += bool(d["redacted"])
            c["ALL"][1] += 1
        out[name] = c
    strata = sorted({s for c in out.values() for s in c if s != "ALL"})
    print("| arm | all | " + " | ".join(strata) + " |")
    print("|---|---|" + "---|" * len(strata))
    for arm in ORDER:
        if arm in out:
            c = out[arm]
            print(f"| {SHORT[arm]} | {pct(*c['ALL'])} | " + " | ".join(pct(*c[s]) for s in strata) + " |")


def main(run_dir):
    recs = rows(os.path.join(run_dir, "records.jsonl"))
    spans_table([r for r in recs if r.get("battery") == "frames"], "frames (fixture, in isolation)", False)
    spans_table([r for r in recs if r.get("battery") != "frames"], "asap (ASAP set 8, injected)", True)
    figures_table(rows(os.path.join(run_dir, "figures.jsonl")))
    strata_table(run_dir)


if __name__ == "__main__":
    main(sys.argv[1])
