"""ML detectors (GLiNER-PII, de-id RoBERTa) vs native vicary, on held-out text (BT-1761, 2026-12-17).

Arms (all local CPU, $0; the Bedrock Guardrail rows come from E5 and are not re-run here)
  A        native: guard-native-gazetteer-lowercase, today's default.
  G        GLiNER-PII edge (knowledgator/gliner-pii-edge-v1.0, its own UINT8 ONNX) alone.
  G+A      native, then GLiNER sweeps native's redacted output (seam shape: it never sees
           what native already hid) and masks what it still finds.
  R        obi/deid_roberta_i2b2 exported to ONNX and dynamically quantised to INT8, alone.
  R+A      native, then the RoBERTa sweep over native's output.

Batteries
  frames   the 63 fixture frames in isolation, split visible / held-out (recall.run_frames).
  asap     ASAP set 8, 25 essays x 3 injected frames, as `recall --n 25` builds them:
           recall, keeps, over-fire on the un-injected essay, latency (recall.run).
  figures  held_out_figures' 58 public figures as KEEP spans, full name and bare surname,
           injected into the same ASAP essays. Native goes through the same construction.
  strata   strata.measure_recall's bare-surname leak by Census stratum (--sample per stratum).

Every arm is reached through `recall.build_redactor`, patched below, so all arms are scored
by the same vicary code. Records append per unit; frames/asap/figures resume on
(arm, unit id); strata resumes at arm granularity. Each detector call has a watchdog.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import signal
import sys
import time
from datetime import datetime, timezone
from types import SimpleNamespace

from vicary import name_candidates as nc
from vicary.eval import recall, strata
from vicary.eval.fixture import FIXTURE_VERSION, Frame, Span
from vicary.eval.held_out_figures import HELD_OUT_FIGURES

HERE = os.path.dirname(os.path.abspath(__file__))
NATIVE = "guard-native-gazetteer-lowercase"
GLINER_ID = "knowledgator/gliner-pii-edge-v1.0"
GLINER_ONNX = "onnx/model_quint8.onnx"
GLINER_THRESHOLD = 0.3  # the model card's default
ROBERTA_DIR = os.environ.get("VICARY_ML_ROBERTA_DIR", "/tmp/vicary-ml-models/deid-roberta-int8")
MAX_WORDS = 180  # window size; keeps RoBERTa under 512 tokens and GLiNER under its max_len
CALL_TIMEOUT_S = 120
_PLACEHOLDER = re.compile(r"\{[A-Z_]+(?:_\d+)?\}")

# GLiNER labels -> vicary placeholder kinds. Zero-shot, so the label list is a knob: the
# card's PII labels, minus state/country (public places native keeps), plus "school".
GLINER_LABELS = {
    "name": "NAME", "first name": "NAME", "last name": "NAME",
    "age": "AGE", "dob": "DATE_OF_BIRTH",
    "email address": "EMAIL", "phone number": "PHONE", "ip address": "IP_ADDRESS",
    "url": "URL", "username": "USERNAME", "password": "PASSWORD",
    "location address": "ADDRESS", "location street": "ADDRESS",
    "location city": "LOCATION", "location zip": "ZIP_CODE",
    "credit card": "CREDIT_DEBIT_CARD_NUMBER", "ssn": "US_SOCIAL_SECURITY_NUMBER",
    "school": "SCHOOL",
}
# i2b2 PHI types -> vicary kinds. DATE and OTHERPHI are dropped: FERPA asks for birth
# dates, not every date, and native masks neither.
ROBERTA_LABELS = {
    "PATIENT": "NAME", "STAFF": "NAME", "AGE": "AGE", "EMAIL": "EMAIL", "PHONE": "PHONE",
    "ID": "US_SOCIAL_SECURITY_NUMBER", "LOC": "LOCATION", "HOSP": "ORGANIZATION",
    "PATORG": "ORGANIZATION",
}
# CoNLL PER only: ORG/LOC would mask every public place and organisation native keeps.
CONLL_LABELS = {"PER": "NAME"}
DISTILBERT_DIRS = {"D": "/tmp/vicary-ml-models/distilbert-ner-fp32",
                   "Dq": "/tmp/vicary-ml-models/distilbert-ner-int8"}


class CallTimeout(Exception):
    pass


def _alarm(_sig, _frm):
    raise CallTimeout()


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Events:
    def __init__(self, path: str):
        self.path = path

    def __call__(self, kind: str, **kw):
        with open(self.path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"ts": now(), "event": kind, **kw}) + "\n")


EVENTS: Events | None = None


# ---------------------------------------------------------------------------
# Detectors: text -> [(start, end, kind)]
# ---------------------------------------------------------------------------

def windows(text: str):
    """(offset, window) pairs of <= MAX_WORDS words, cut at sentence ends where possible."""
    sents = [m for m in re.finditer(r"[^.!?\n]+(?:[.!?]+|\n+|$)", text)]
    start, words = None, 0
    for m in sents:
        n = len(m.group().split())
        if start is not None and words + n > MAX_WORDS:
            yield start, text[start:prev_end]
            start, words = None, 0
        if start is None:
            start = m.start()
        words += n
        prev_end = m.end()
    if start is not None:
        yield start, text[start:prev_end]


class Gliner:
    def __init__(self):
        from gliner import GLiNER
        self.model = GLiNER.from_pretrained(GLINER_ID, load_onnx_model=True, load_tokenizer=True,
                                            onnx_model_file=GLINER_ONNX)
        self.labels = list(GLINER_LABELS)

    def __call__(self, text: str):
        out = []
        for off, win in windows(text):
            if not win.strip():
                continue
            for e in self.model.predict_entities(win, self.labels, threshold=GLINER_THRESHOLD):
                out.append((off + e["start"], off + e["end"], GLINER_LABELS[e["label"]]))
        return out


class TokenClassifier:
    """ONNX BIO/BILOU token classifier: tokenizer offsets + argmax + span decode."""

    def __init__(self, model_dir: str, labels: dict[str, str] = ROBERTA_LABELS):
        self.labels = labels
        import onnxruntime as ort
        from tokenizers import Tokenizer
        cfg = json.load(open(os.path.join(model_dir, "config.json")))
        self.id2label = {int(k): v for k, v in cfg["id2label"].items()}
        self.tok = Tokenizer.from_file(os.path.join(model_dir, "tokenizer.json"))
        self.tok.enable_truncation(512)
        self.sess = ort.InferenceSession(os.path.join(model_dir, "model.onnx"),
                                         providers=["CPUExecutionProvider"])
        self.inputs = {i.name for i in self.sess.get_inputs()}

    def __call__(self, text: str):
        import numpy as np
        out = []
        for off, win in windows(text):
            if not win.strip():
                continue
            enc = self.tok.encode(win)
            feed = {"input_ids": np.array([enc.ids], dtype=np.int64),
                    "attention_mask": np.array([enc.attention_mask], dtype=np.int64)}
            if "token_type_ids" in self.inputs:
                feed["token_type_ids"] = np.zeros_like(feed["input_ids"])
            logits = self.sess.run(None, feed)[0][0]
            tags = [self.id2label[int(i)] for i in logits.argmax(-1)]  # argmax: lowest index wins ties
            cur = None
            for (s, e), tag, special in zip(enc.offsets, tags, enc.special_tokens_mask):
                if special or s == e:
                    continue
                if tag == "O":
                    cur = self._close(cur, out, off, win)
                    continue
                pre, typ = tag.split("-", 1)
                # I/L continue; so does a same-type tag on a subword with no gap before it.
                if cur and cur[2] == typ and (pre in ("I", "L") or s == cur[1]):
                    cur[1] = e
                else:
                    cur = self._close(cur, out, off, win)
                    cur = [s, e, typ]
                if pre in ("L", "U"):
                    cur = self._close(cur, out, off, win)
            self._close(cur, out, off, win)
        return out

    def _close(self, cur, out, off, win):
        if cur and cur[2] in self.labels:
            s, e = cur[0], cur[1]
            while s < e and win[s].isspace():
                s += 1
            if s < e:
                out.append((off + s, off + e, self.labels[cur[2]]))
        return None


def mask(text: str, spans) -> str:
    """Replace spans with {KIND}; never cut into an existing placeholder."""
    protected = [(m.start(), m.end()) for m in _PLACEHOLDER.finditer(text)]
    keep = []
    for s, e, k in sorted(spans):
        if any(s < pe and ps < e for ps, pe in protected):
            continue
        if keep and s < keep[-1][1]:
            ps, pe, pk = keep[-1]
            keep[-1] = (ps, max(pe, e), pk)
            continue
        keep.append((s, e, k))
    parts, last = [], 0
    for s, e, k in keep:
        parts.append(text[last:s])
        parts.append("{" + k + "}")
        last = e
    parts.append(text[last:])
    return "".join(parts)


class MLArm:
    """Redactor-shaped: `_apply(text, source=) -> .text`, optionally sweeping native's output."""

    def __init__(self, detector, native=None):
        self.detector, self.native = detector, native

    def _apply(self, text: str, *, source: str = "INPUT"):
        if self.native is not None:
            text = self.native._apply(text, source=source).text
        signal.alarm(CALL_TIMEOUT_S)
        try:
            spans = self.detector(text)
        except CallTimeout:
            if EVENTS:
                EVENTS("call_timeout", chars=len(text))
            raise
        finally:
            signal.alarm(0)
        masked = mask(text, spans)
        # char_units/intervened: the fields recall's records carry; no billing here.
        return SimpleNamespace(text=masked, char_units=0, intervened=bool(spans))


_DETECTORS: dict[str, object] = {}
_ORIGINAL_BUILD = recall.build_redactor


def _detector(name: str):
    if name not in _DETECTORS:
        t0 = time.monotonic()
        if name == "G":
            _DETECTORS[name] = Gliner()
        elif name in DISTILBERT_DIRS:
            _DETECTORS[name] = TokenClassifier(DISTILBERT_DIRS[name], CONLL_LABELS)
        else:
            _DETECTORS[name] = TokenClassifier(ROBERTA_DIR)
        if EVENTS:
            EVENTS("model_loaded", detector=name, seconds=round(time.monotonic() - t0, 1))
    return _DETECTORS[name]


ARM_MODES = {"A": NATIVE, "G": "ml-gliner-pii-edge", "G+A": "ml-gliner-pii-edge+native",
             "R": "ml-deid-roberta-int8", "R+A": "ml-deid-roberta-int8+native",
             # ML NAME spans join native's candidates, so every keep filter still runs.
             "G>A": "ml-gliner-pii-edge-cand", "R>A": "ml-deid-roberta-int8-cand",
             "D": "ml-distilbert-ner-fp32", "D>A": "ml-distilbert-ner-fp32-cand",
             "Dq>A": "ml-distilbert-ner-int8-cand"}

_ML_CANDIDATES = {"detector": None}
_ORIGINAL_FIND = nc.find_candidates


def _find_with_ml(text, *a, **k):
    """native's candidates plus the active detector's NAME spans that overlap none of them."""
    found = list(_ORIGINAL_FIND(text, *a, **k))
    det = _ML_CANDIDATES["detector"]
    if det is None:
        return found
    for s, e, kind in det(text):
        if kind != "NAME" or any(s < c.end and c.start < e for c in found):
            continue
        found.append(nc.Candidate(text[s:e], s, e))
    return sorted(found, key=lambda c: c.start)


nc.find_candidates = _find_with_ml


class CandidateArm:
    """native, with an ML detector feeding its candidate list for the duration of a call."""

    def __init__(self, detector, native):
        self.detector, self.native = detector, native

    def _apply(self, text: str, *, source: str = "INPUT"):
        _ML_CANDIDATES["detector"] = self.detector
        signal.alarm(CALL_TIMEOUT_S)
        try:
            return self.native._apply(text, source=source)
        except CallTimeout:
            if EVENTS:
                EVENTS("call_timeout", chars=len(text))
            raise
        finally:
            signal.alarm(0)
            _ML_CANDIDATES["detector"] = None


def patched_build_redactor(mode, guardrail_id, **kw):
    if not mode.startswith("ml-"):
        return _ORIGINAL_BUILD(mode, guardrail_id, **kw)
    det = _detector("G" if "gliner" in mode else "Dq" if "distilbert-ner-int8" in mode
                    else "D" if "distilbert" in mode else "R")
    if mode.endswith("-cand"):
        return CandidateArm(det, _ORIGINAL_BUILD(NATIVE, None, **kw))
    native = _ORIGINAL_BUILD(NATIVE, None, **kw) if mode.endswith("+native") else None
    return MLArm(det, native)


recall.build_redactor = patched_build_redactor


# ---------------------------------------------------------------------------
# Batteries
# ---------------------------------------------------------------------------

def load_done(path: str) -> set[tuple[str, str]]:
    done = set()
    if os.path.exists(path):
        for line in open(path, encoding="utf-8"):
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            done.add((r.get("mode", ""), r.get("essay_id", "")))
    return done


def run_frames(mode, frames, sidecar):
    recs = recall.run_frames(mode, None, "INPUT", tuple(frames))
    done = load_done(sidecar)
    with open(sidecar, "a", encoding="utf-8") as fh:
        for r in recs:
            r["battery"] = "frames"
            if (r["mode"], r["essay_id"]) not in done:
                fh.write(json.dumps(r) + "\n")


def figure_frames() -> tuple[Frame, ...]:
    """Each held-out figure twice: full name, then bare surname, as KEEP spans."""
    out = []
    for i, f in enumerate(HELD_OUT_FIGURES):
        out.append(Frame(frame_id=f"fig-full-{i:02d}",
                         sentence=f"In class we read about {f.full_name} and wrote a short response.",
                         spans=(Span("NAME", f.full_name, "keep"),), held_out=True))
        out.append(Frame(frame_id=f"fig-sur-{i:02d}",
                         sentence=f"Our teacher said that {f.surname} changed how people saw the world.",
                         spans=(Span("NAME", f.surname, "keep"),), held_out=True))
    return tuple(out)


def run_strata(mode, per_stratum, out_dir):
    tag = mode.replace("+", "_")
    draws = os.path.join(out_dir, f"strata-{tag}.draws.jsonl")
    result = os.path.join(out_dir, f"strata-{tag}.json")
    if os.path.exists(result):
        return "resumed (complete)"
    strata.main(["--arm", mode, "--sample", str(per_stratum), "--no-sensitivity",
                 "--draws-jsonl", draws + ".partial", "--json", result + ".partial", "--quiet"])
    os.replace(draws + ".partial", draws)
    os.replace(result + ".partial", result)
    return "done"


def main(argv=None):
    global EVENTS
    ap = argparse.ArgumentParser()
    ap.add_argument("--arms", default="A,G,G+A,R,R+A")
    ap.add_argument("--batteries", default="frames,asap,figures,strata")
    ap.add_argument("--n-essays", type=int, default=25)
    ap.add_argument("--limit-frames", type=int, default=0, help="smoke: first N frames")
    ap.add_argument("--limit-cases", type=int, default=0, help="smoke: first N cases")
    ap.add_argument("--strata-sample", type=int, default=50, help="surnames per stratum")
    ap.add_argument("--tsv", default=os.path.expanduser(
        "~/Documents/Claude/Data/asap-aes/training_set_rel3.tsv"))
    ap.add_argument("--out", default=os.path.join(HERE, "run"))
    args = ap.parse_args(argv)

    os.makedirs(args.out, exist_ok=True)
    EVENTS = Events(os.path.join(args.out, "events.jsonl"))
    signal.signal(signal.SIGALRM, _alarm)
    sidecar = os.path.join(args.out, "records.jsonl")

    pool = recall.select_frames()
    essays = recall.load_set8(args.tsv, None, args.n_essays)
    cases = recall.build_cases(essays, per_essay=recall.DEFAULT_PER_ESSAY, pool=pool)
    figs = figure_frames()
    fig_cases = recall.build_cases(essays, per_essay=-(-len(figs) // len(essays)), pool=figs)
    frames = list(pool)[:args.limit_frames] if args.limit_frames else list(pool)
    if args.limit_cases:
        cases, fig_cases = cases[:args.limit_cases], fig_cases[:args.limit_cases]
    EVENTS("run_start", arms=args.arms, batteries=args.batteries, frames=len(frames),
           cases=len(cases), fig_cases=len(fig_cases), fixture=FIXTURE_VERSION,
           strata_sample=args.strata_sample, gliner_threshold=GLINER_THRESHOLD,
           max_words=MAX_WORDS)
    try:
        for spec in [a.strip() for a in args.arms.split(",") if a.strip()]:
            mode = ARM_MODES[spec]
            for battery in [b.strip() for b in args.batteries.split(",") if b.strip()]:
                t0 = time.monotonic()
                EVENTS("battery_start", arm=spec, battery=battery)
                if battery == "frames":
                    run_frames(mode, frames, sidecar)
                elif battery == "asap":
                    recall.run(cases, mode, sidecar, guardrail_id=None)
                elif battery == "figures":
                    recall.run(fig_cases, mode, os.path.join(args.out, "figures.jsonl"),
                               guardrail_id=None)
                elif battery == "strata":
                    run_strata(mode, args.strata_sample, args.out)
                secs = round(time.monotonic() - t0, 1)
                EVENTS("battery_end", arm=spec, battery=battery, seconds=secs)
                print(f"done {spec} {battery} {secs}s", flush=True)
    except KeyboardInterrupt:
        EVENTS("sigint")
        print("interrupted; records so far are on disk", file=sys.stderr)
        return 130
    EVENTS("run_end")
    return 0


if __name__ == "__main__":
    sys.exit(main())
