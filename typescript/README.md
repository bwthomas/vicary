# vicary (TypeScript)

The npm front door, published as
[`@bwthomas/vicary`](https://www.npmjs.com/package/@bwthomas/vicary).

**The scope is interim.** npm refuses the unscoped `vicary` as too similar to the
existing `vary` — the name is owned by nobody, so it reads as available in any
404 check and is not. An appeal is open; PyPI and RubyGems both carry the
unscoped name, so this is the one front door whose import path differs.

The detector, the data asset and the measured numbers are described in the
[project README](https://github.com/bwthomas/vicary#readme). What lives here is a
port, and the bar it had to clear before it could be published is the shared
conformance suite in [`conformance/`](../conformance): for every fixture frame it
must produce **byte-identical output to the Python implementation, placeholder
numbering included**.

`npm run conformance` reports **38 of 38 masking-required frames** and 54 of 54
overall, against the `local-gazetteer-lowercase` arm. Run it rather than trusting
this paragraph — the scoreboard prints on every test run, and this line is a
copy of a number that moves.

```ts
import { redact } from "@bwthomas/vicary";

redact("My cousin Vinny came over that summer and never left.", {
  firstName: "Marguerite",
  lastName: "Delacroix-Whitfield",
  schoolName: "Westfield High School",
});
// "My cousin {NAME_1} came over that summer and never left."
```

Pass the student's own identity. Every reference arm interpolates those three
strings, so omitting them measures a different system and misses the easiest
spans in any composition. `redactWithReport` returns the same bytes plus the
`restoreMap` that `restore` reads to put the originals back.

Pass `render: "adlib"` (and `adlibSeed`) to write each redacted span as an invented
value of its kind instead of a `{KIND_n}` placeholder, so the result reads as prose;
`restoreAdlib(text, restoreMap, tokenMap)` puts originals back into a model reply.
It renders byte for byte what the Python implementation does, checked by
`conformance/adlib.json`. Adlib renders one inbound text, never a batch.

For a host that draws on the essay, reversing the text is not enough: a
placeholder is not the width of the name it replaced, so an offset measured
against the masked copy is displaced against the composition the student holds.
`deriveSpans` gives each replacement in both coordinate systems, and
`toOriginal` / `toRedacted` translate between them; `originalText` reconstructs
the whole composition.

```ts
const { text, restoreMap } = redactWithReport(essay, identity);
const spans = deriveSpans(text, restoreMap);
highlight(essay.slice(toOriginal(start, spans), toOriginal(end, spans)));

// Several fields, one pass, and one restore map per field. Numbering is the
// JOINED document's, so one person keeps one placeholder across every field —
// masking field by field renumbers and hands `{NAME_1}` to two people.
const { texts, restoreMaps, batched } = redactBatchWithReport(fields, identity);
// `batched === false` means the join did not round-trip and each field was
// passed separately, so cross-field placeholder identity does NOT hold.
```

Two things to know. An offset inside a placeholder resolves to the start of the
span it replaced, and an absent or partial map yields no spans and translates as
the identity — a caller can handle "no spans" and cannot detect a wrong offset.
**These offsets are code points, not UTF-16 code units**, so they agree with the
Python and Ruby ports character for character above the BMP as well as below it;
`conformance/spans.json` carries astral cases that fail a transliteration.

**Before a reader sees it.** A host must not show a placeholder it did not
restore — echoed by a model, or paraphrased as `[NAME_1]`, `{Name_1}` or a bare
`NAME_1`. Check the last string first:

```ts
import { assertNoPlaceholders, scrubPlaceholders } from "@bwthomas/vicary";

show(assertNoPlaceholders(feedback));   // throws PlaceholderLeakError
show(scrubPlaceholders(feedback).text); // or drop each sentence carrying one
```

The error names the kinds and the count, never the text. `findPlaceholders` and
`hasPlaceholders` answer without throwing (offsets in code points, as above);
`scrubPlaceholders(text, { quote: true })` elides instead, for a verbatim quote.
`PLACEHOLDER_LIKE` is the same source text as the Python and Ruby patterns,
checked against `conformance/placeholders.json`.

**The gates.** Of the nine in [`conformance/gates.json`](../conformance), this
port measures the five that need no operator-supplied data, and all five hold:

| gate | bar | measured |
|---|---|---|
| held-out recall | >= 100 % | **100 %** (16/16 spans) |
| KEEP precision | >= 100 % | **100 %** (21/21 spans) |
| round-trip | >= 100 % | **100 %** (54/54 frames) |
| unaccounted violations | == 0 | **0** |
| asset entries | >= 1 | **360,793** |

A sixth — bare-surname exposure — this port measures from the surname table
shipped in `conformance/census/`, reporting 1.20% of US surname bearers, the same
figure Python and Ruby report from the same table. `VICARY_EVAL_CENSUS_CSV`
overrides it with your own Census copy, and must be the **extracted**
`Names_2010Census.csv`: a `.zip` is refused by name rather than read as text,
because Node's standard library has no zip reader and a binary read parsed as CSV
yields zero rows — a *lower* exposure than the truth, and the wrong direction to
fail in silently. The shipped table is gzip, which `node:zlib` reads, so that
hazard does not arise on the default path.

Two of the remaining three — held-out recall (carrier) and over-fire on prose —
read the corpus the repository now ships in `conformance/corpora/`, so they
measure on a bare checkout with no environment set: 100% carrier recall and 7.400
over-fired spans per essay against a ≤ 7.40 bar, both identical to Python and
Ruby. `VICARY_EVAL_CORPUS_TSV` is an override for a different corpus, not a
requirement. (That over-fire figure sits on the bar in all three ports, which is
a knife-edge rather than noise — the root README says why.)

The ninth is latency, and it is no longer a p95 or a millisecond bar. It is a
ratio: this checkout against the **last release timed on the same machine**, held
to ≤ +8%. So it needs a pair record rather than a corpus, and prints `NOT
MEASURED` with the reason attached until it has one. This is the noisiest port on
that ratio — σ 1.98%, against 0.60% in Python and 0.46% in Ruby, which is why it
takes three times the rounds — and the least machine-sensitive on the absolute,
because at ~2 ms the JIT dominates the CPU.

Gates without their data print `NOT MEASURED` rather than dropping out of the
denominator: **eight of nine held is a different statement from nine of nine**,
and a badge cannot tell them apart.

The carrier essays are built from offsets recorded in `conformance/carrier.json`
rather than from a reimplementation of Python's RNG, and the suite asserts their
sha256 — so agreeing with the reference on a number means agreeing about the
redactor, not about three different inputs that happened to score alike.
