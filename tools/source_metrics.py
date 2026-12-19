"""Measure what the `sources` option does on ASAP 2.0 essays, and print it as JSON.

The figures in the README's source-association table and the CHANGELOG's real-world
base rate come from here. Run from `python/` so `src` is importable.

    python ../tools/source_metrics.py fetch-wiki
    python ../tools/source_metrics.py arms --asap <csv> <out.jsonl> [arm,...]
    python ../tools/source_metrics.py sample --asap <csv> <sample.jsonl>
    python ../tools/source_metrics.py label --url <url> <sample.jsonl> <labels.jsonl>
    python ../tools/source_metrics.py bound --asap <csv> <labels.jsonl> [--classmates K]

Inputs. `--asap` is ASAP 2.0's training CSV with source texts
(`ASAP2_train_sourcetexts.csv`: `prompt_name`, `essay_id`, `full_text`, `assignment`,
`source_text_1..4`), which is not redistributed here. `tools/source_metrics/` holds our own
inputs: the source people per prompt, the 40 dev and 89 held-out classmate sentences
(written by a local model that never saw the word lists), and 30 literary-analysis essays
with the names they discuss. `fetch-wiki` saves each literary essay's Wikipedia intro to
`VICARY_SOURCE_METRICS_WIKI` (default `/tmp/vicary-source-metrics-wiki.json`).

Units. `arms` samples 100 essays per prompt (seed 1723), 700 in all, and injects one
classmate sentence per essay that has a source first name, giving it that name: `dev` and
`test` count essays whose injected name was left unmasked. `real_all_masked` counts real
(essay, name) pairs, up to 80 essays per prompt (seed 5), with every mention of the name
masked. `src_mentions_masked` counts capitalised source-term mentions masked across the 700.
`lit_masked` counts the literary essays' labelled names masked. `p95_ms` is the 95th
percentile over the 700 of each essay's median of three runs, on the machine running this.

`sample` draws 40 random and 40 first-person mentions per (prompt, source first name),
seed 1723. `label` asks a model whether each sampled mention is the source's person or
someone else; a person reads every OTHER and counts the classmates. `bound` turns that
count into an upper bound on the first-person mentions, and then on the essays naming a
source first name.
"""
from __future__ import annotations

import argparse
import collections
import concurrent.futures
import csv
import json
import math
import os
import random
import re
import signal
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, os.environ.get("VICARY_MEASURE_SRC", "src"))

from vicary.redaction import build_redactor_if_enabled  # noqa: E402
from vicary.sources import ASSOCIATION_TYPES, SourceAllowlist  # noqa: E402

INPUTS = Path(__file__).resolve().parent / "source_metrics"
WIKI = Path(os.environ.get("VICARY_SOURCE_METRICS_WIKI", "/tmp/vicary-source-metrics-wiki.json"))
FIRST_PERSON = re.compile(r"\b(i|me|my|we|our|us|mine)\b", re.I)
# Function words never counted as a source-term mention.
STOP = frozenset("""a an the and or but if of to in on at by for with from as is are was were be
been being it its this that these those he she they them his her their we our us i me my you your
not no so do does did have has had will would can could should may might just also very more most
than then there here what which who whom when where why how all any some each other such into
about over after before up down out off again only own same too""".split())
ROLE4 = ("familial", "social", "academic", "professional")
ARMS = {"none": (), **{t: (t,) for t in ASSOCIATION_TYPES}, "role4": ROLE4,
        "all6": tuple(ASSOCIATION_TYPES)}


def load_asap(path: str) -> tuple[dict[str, list[tuple[str, str]]], dict[str, list[str]]]:
    """Essays per prompt as (essay_id, text) in file order, and each prompt's sources."""
    csv.field_size_limit(10**8)
    by: dict[str, list[tuple[str, str]]] = collections.defaultdict(list)
    sources: dict[str, list[str]] = {}
    with open(path, encoding="utf-8-sig", errors="replace") as f:
        for row in csv.DictReader(f):
            prompt = row["prompt_name"]
            by[prompt].append((row["essay_id"], row["full_text"]))
            sources.setdefault(prompt, [row[f"source_text_{i}"] for i in range(1, 5)
                                        if len(row[f"source_text_{i}"]) > 2] + [row["assignment"]])
    return by, sources


def first_names(people: dict, prompt: str, terms: frozenset[str]) -> list[str]:
    """A prompt's one-word source people that its sources' allowlist keeps."""
    return sorted(x for x in people.get(prompt, ()) if " " not in x and x.lower() in terms)


def inject(text: str, sentence: str) -> str:
    """``text`` with ``sentence`` after its middle sentence break."""
    breaks = [m.end() for m in re.finditer(r"[.!?]\s", text)]
    i = breaks[len(breaks) // 2] if breaks else len(text)
    return text[:i] + ("" if breaks else " ") + sentence + " " + text[i:]


def masked_at(result, offset: int) -> bool:
    return any(s.orig_start <= offset < s.orig_end for s in result.spans())


def arms(asap: str, out: str, pick: list[str]) -> None:
    """One JSONL row per arm; arms already in ``out`` are skipped."""
    by, sources = load_asap(asap)
    texts = {p: [t for _, t in es] for p, es in by.items()}
    people = json.loads((INPUTS / "source_people.json").read_text())
    dev = json.loads((INPUTS / "classmates_dev.json").read_text())
    test = json.loads((INPUTS / "classmates_test.json").read_text())
    lit = [json.loads(line) for line in (INPUTS / "literary_essays.jsonl").open()]
    wiki = json.loads(WIKI.read_text())
    rnd = random.Random(1723)
    docs = [(p, t) for p in sorted(texts) for t in rnd.sample(texts[p], min(100, len(texts[p])))]
    terms = {p: SourceAllowlist(s, "every").terms for p, s in sources.items()}
    real_rnd, real = random.Random(5), []
    for p in sorted(texts):
        first = first_names(people, p, terms[p])
        if not first:
            continue
        rx = re.compile(rf"\b({'|'.join(map(re.escape, first))})\b")
        pool = [t for t in texts[p] if rx.search(t)]
        for t in real_rnd.sample(pool, min(80, len(pool))):
            real.extend((p, t, nm) for nm in sorted({m.group(1) for m in rx.finditer(t)}))
    done = set()
    if os.path.exists(out):
        done = {json.loads(line)["arm"] for line in open(out)}
    for arm in pick:
        if arm in done:
            continue
        t0 = time.time()
        kw = dict(names="gazetteer-lowercase", source_rule="strict",
                  source_associations=ARMS[arm])
        redactor = {p: build_redactor_if_enabled("guard-native", sources=s, **kw)
                    for p, s in sources.items()}

        def leaks(sentences: list[str], seed: int, redactor=redactor) -> int:
            r, n = random.Random(seed), 0
            for p, t in docs:
                first = first_names(people, p, terms[p])
                if not first:
                    continue
                name = r.choice(first)
                s = r.choice(sentences).replace("{N}", name)
                injected = inject(t, s)
                n += not masked_at(redactor[p].redact_inbound(injected),
                                   injected.find(s) + s.find(name))
            return n

        real_masked = sum(
            all(masked_at(redactor[p].redact_inbound(t), m.start())
                for m in re.finditer(rf"\b{re.escape(nm)}\b", t))
            for p, t, nm in real)
        times = []
        for p, t in docs:
            runs = []
            for _ in range(3):
                start = time.perf_counter()
                redactor[p].redact_inbound(t)
                runs.append(time.perf_counter() - start)
            times.append(sorted(runs)[1])
        times.sort()
        spans = src_n = src_masked = 0
        for p, t in docs:
            result = redactor[p].redact_inbound(t)
            spans += len(result.spans())
            for m in re.finditer(r"\b[A-Z][a-z]+\b", t):
                if m.group().lower() in terms[p] and m.group().lower() not in STOP:
                    src_n += 1
                    src_masked += masked_at(result, m.start())
        lit_n = lit_masked = 0
        for d in lit:
            source = wiki[d["doc"].split(":")[1]]["text"]
            text = build_redactor_if_enabled("guard-native", sources=[source], **kw) \
                .redact_inbound(d["text"]).text
            for name in d["labels"]:
                lit_n += 1
                lit_masked += not re.search(rf"\b{re.escape(name)}\b", text)
        row = dict(arm=arm, dev=leaks(dev, 7), test=leaks(test, 11),
                   n_dev=sum(1 for p, _ in docs if first_names(people, p, terms[p])),
                   real_all_masked=real_masked, n_real=len(real),
                   src_mentions_masked=src_masked, src_mentions=src_n,
                   masks=round(spans / len(docs), 3), lit_masked=lit_masked, lit=lit_n,
                   p95_ms=round(times[int(0.95 * (len(times) - 1))] * 1000, 2),
                   secs=round(time.time() - t0, 1))
        with open(out, "a") as f:
            f.write(json.dumps(row) + "\n")
        print(json.dumps(row), flush=True)


def mentions(asap: str) -> tuple[list[dict], int]:
    """Every mention of a source first name, and how many essays have one."""
    by, sources = load_asap(asap)
    people = json.loads((INPUTS / "source_people.json").read_text())
    out = []
    for p, essays in by.items():
        first = first_names(people, p, SourceAllowlist(sources[p], "every").terms)
        if not first:
            continue
        rx = re.compile(rf"\b({'|'.join(map(re.escape, first))})\b")
        for eid, t in essays:
            for m in rx.finditer(t):
                s = max(t.rfind(".", 0, m.start()), t.rfind("\n", 0, m.start())) + 1
                e = t.find(".", m.end())
                e = len(t) if e < 0 else e + 1
                out.append(dict(prompt=p, eid=eid, name=m.group(1), start=m.start(),
                                sent=t[s:e].strip()[:400]))
    return out, len({m["eid"] for m in out})


def sample(asap: str, out: str) -> None:
    """40 random and 40 first-person mentions per (prompt, name), keyed for labelling."""
    found, _ = mentions(asap)
    rnd = random.Random(1723)
    cells: dict[tuple[str, str], list[dict]] = collections.defaultdict(list)
    for i, m in enumerate(found):
        cells[m["prompt"], m["name"]].append(dict(m, i=i))
    rows = []
    for ms in cells.values():
        fp = [m for m in ms if FIRST_PERSON.search(m["sent"])]
        rows += [dict(m, stratum="random") for m in rnd.sample(ms, min(40, len(ms)))]
        rows += [dict(m, stratum="firstperson") for m in rnd.sample(fp, min(40, len(fp)))]
    with open(out, "w") as f:
        for r in rows:
            f.write(json.dumps(dict(r, key=f"{r['i']}:{r['stratum']}")) + "\n")
    print(json.dumps(dict(sampled=len(rows), cells=len(cells))))


def label(url: str, model: str, sample_path: str, out: str) -> None:
    """Label each sampled mention SOURCE, OTHER or UNSURE; resumes from ``out``."""
    rows = [json.loads(line) for line in open(sample_path)]
    done = {json.loads(line)["key"] for line in open(out)} if os.path.exists(out) else set()
    todo = [r for r in rows if r["key"] not in done]
    topics = json.loads((INPUTS / "prompt_topics.json").read_text())

    def ask(r: dict) -> str:
        q = (f"A student wrote an essay about {topics.get(r['prompt'], r['prompt'])}.\n"
             f"Sentence from the essay: \"{r['sent']}\"\n"
             f"Does \"{r['name']}\" in this sentence refer to the {r['name']} from the "
             f"assigned reading (SOURCE), or to a different person or thing, such as someone "
             f"the student knows (OTHER)? Answer with exactly one word: SOURCE, OTHER or UNSURE.")
        body = json.dumps({"model": model, "messages": [{"role": "user", "content": q}],
                           "max_tokens": 5, "temperature": 0,
                           "chat_template_kwargs": {"enable_thinking": False}}).encode()
        req = urllib.request.Request(url, body, {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=120) as resp:
            answer = json.load(resp)["choices"][0]["message"]["content"].strip().upper()
        return next((x for x in ("SOURCE", "OTHER", "UNSURE") if x in answer), "BAD:" + answer[:20])

    signal.signal(signal.SIGINT, lambda *_: os._exit(130))
    with open(out, "a") as f, concurrent.futures.ThreadPoolExecutor(4) as pool:
        for r, a in zip(todo, pool.map(ask, todo), strict=True):
            f.write(json.dumps(dict(r, label=a)) + "\n")
            f.flush()
    print(json.dumps(dict(labelled=len(todo), skipped=len(done))))


def upper_95(k: int, n: int) -> float:
    """One-sided 95% upper bound on a rate seen k times in n (rule of three when k is 0)."""
    if k == 0:
        return 3 / n
    lo, hi = k / n, 1.0
    for _ in range(60):
        mid = (lo + hi) / 2
        cdf = sum(math.comb(n, i) * mid**i * (1 - mid) ** (n - i) for i in range(k + 1))
        lo, hi = (mid, hi) if cdf > 0.05 else (lo, mid)
    return hi


def bound(asap: str, labels: str, classmates: int) -> None:
    """The classmate rate's upper bound, per first-person mention and per essay."""
    found, essays = mentions(asap)
    fp_population = sum(1 for m in found if FIRST_PERSON.search(m["sent"]))
    rows = [json.loads(line) for line in open(labels)]
    fp = [r for r in rows if r["stratum"] == "firstperson"]
    per_mention = upper_95(classmates, len(fp))
    print(json.dumps(dict(
        mentions=len(found), essays_naming_a_source=essays,
        first_person_mentions=fp_population, labelled=len(rows), labelled_first_person=len(fp),
        other=sum(r["label"] == "OTHER" for r in rows), classmates=classmates,
        bound_per_first_person_mention=round(per_mention, 4),
        bound_per_essay=round(per_mention * fp_population / essays, 4))))


def fetch_wiki() -> None:
    """Each literary essay's Wikipedia intro, saved to WIKI."""
    out = {}
    for line in (INPUTS / "literary_essays.jsonl").open():
        title = json.loads(line)["doc"].split(":")[1]
        q = urllib.parse.urlencode(dict(action="query", prop="extracts", exintro=1,
                                        explaintext=1, redirects=1, format="json", titles=title))
        req = urllib.request.Request("https://en.wikipedia.org/w/api.php?" + q,
                                     headers={"User-Agent": "vicary-source-metrics/1.0"})
        with urllib.request.urlopen(req, timeout=20) as resp:
            page = next(iter(json.load(resp)["query"]["pages"].values()))
        out[title] = dict(title=page.get("title"), text=page.get("extract", ""))
        time.sleep(0.5)
    WIKI.write_text(json.dumps(out))
    print(json.dumps(dict(articles=len(out), path=str(WIKI))))


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("fetch-wiki")
    a = sub.add_parser("arms")
    a.add_argument("--asap", required=True)
    a.add_argument("out")
    a.add_argument("arms", nargs="?", default=",".join(ARMS))
    s = sub.add_parser("sample")
    s.add_argument("--asap", required=True)
    s.add_argument("out")
    lb = sub.add_parser("label")
    lb.add_argument("--url", required=True)
    lb.add_argument("--model", default="qwen3.6-35b-4bit")
    lb.add_argument("sample")
    lb.add_argument("out")
    b = sub.add_parser("bound")
    b.add_argument("--asap", required=True)
    b.add_argument("labels")
    b.add_argument("--classmates", type=int, default=0)
    args = ap.parse_args(argv)
    if args.cmd == "fetch-wiki":
        fetch_wiki()
    elif args.cmd == "arms":
        unknown = [x for x in args.arms.split(",") if x not in ARMS]
        if unknown:
            ap.error(f"unknown arm(s) {unknown}; choose from {list(ARMS)}")
        arms(args.asap, args.out, args.arms.split(","))
    elif args.cmd == "sample":
        sample(args.asap, args.out)
    elif args.cmd == "label":
        label(args.url, args.model, args.sample, args.out)
    else:
        bound(args.asap, args.labels, args.classmates)


if __name__ == "__main__":
    main()
