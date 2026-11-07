# vicary (Ruby)

The RubyGems front door. **Published** — [`vicary` on RubyGems](https://rubygems.org/gems/vicary),
via trusted publishing, so no API key lives in this repository.

The detector, the data asset and the measured numbers are described in the
[project README](https://github.com/bwthomas/vicary#readme). What lives here is a
port, and the bar it has to clear before it is published is the shared
conformance suite in [`conformance/`](../conformance): for every fixture frame it
must produce **byte-identical output to the Python implementation, placeholder
numbering included**.

It clears that bar — 38 of 38 masking-required frames, 54 of 54 overall.

```ruby
require "vicary"

Identity = Struct.new(:first_name, :last_name, :school_name)
identity = Identity.new("Marguerite", "Delacroix-Whitfield", "Westfield High School")

Vicary.redact("My cousin Terrence Okonkwo came over that summer.", identity)
# => "My cousin {NAME_1} came over that summer."

masked, n, restore_map = Vicary.redact_with_report(essay, identity)
Vicary.restore(masked, restore_map) == essay   # => true

# Where each replacement came from, for a host that draws on the essay: a
# placeholder is not the width of the name it replaced, so an offset measured
# against `masked` is displaced against the composition the student holds.
spans = Vicary::Spans.derive(masked, restore_map)
Vicary::Spans.to_original(offset, spans)   # masked coordinates -> the student's
Vicary::Spans.to_redacted(offset, spans)   # and back
Vicary::Spans.original(masked, restore_map) == essay   # => true

# Several fields, one pass, and one restore map per field. Numbering is the
# JOINED document's, so one person keeps one placeholder across every field —
# masking field by field renumbers and hands `{NAME_1}` to two people.
masked, n, maps, batched = Vicary.redact_batch_with_report(fields, identity)
# `batched == false` means the join did not round-trip and each field was
# passed separately, so cross-field placeholder identity does NOT hold.
```

Pass `render: "adlib"` (and `adlib_seed:`, or set `VICARY_RENDER` / `VICARY_ADLIB_SEED`)
to write each redacted span as an invented value of its kind instead of a `{KIND_n}`
placeholder, so the result reads as prose; `Vicary.restore_adlib(text, restore_map,
token_map)` puts originals back into a model reply. It renders byte for byte what the
Python implementation does, checked by `conformance/adlib.json`.

An offset landing inside a placeholder resolves to the start of the span it
replaced. A map that is absent, or that covers only some of the placeholders in
the text, yields **no** spans and translates as the identity — a caller can
handle "no spans" and cannot detect a wrong offset.

Before a reader sees it, check that no placeholder the host did not restore
survived — echoed by a model, or paraphrased as `[NAME_1]`, `{Name_1}` or a bare
`NAME_1`:

```ruby
show(Vicary.assert_no_placeholders(feedback))    # raises PlaceholderLeakError
show(Vicary.scrub_placeholders(feedback).text)   # or drop each sentence carrying one
```

The error names the kinds and the count, never the text.
`Vicary.find_placeholders` and `Vicary.has_placeholders?` answer without raising;
`scrub_placeholders(text, quote: true)` elides instead, for a verbatim quote.

## Checking it

Three layers, because each catches what the one above it cannot.

| command | what it says |
|---|---|
| `rake conformance` | the scoreboard against the 54 frames — the final bar, and a coarse first one |
| `rake gates` | the nine gates, all nine measured from what the repository ships |
| `rake test` | the unit suites, including `primitives_test.rb` (forty-odd primitives over the shared corpus, which says *which brick* is crooked) and `spans_test.rb` (the offset arithmetic over the shared `spans.json`) |
| `rake parity` | gazetteer verdicts, name by name, against the Python reference |
| `rake redaction_parity` | masked bytes against the Python reference, on prose no fixture contains |

A sixth gate — bare-surname exposure — this gem measures from the surname table
shipped in `conformance/census/`, reporting 1.20% of US surname bearers, the same
figure Python and TypeScript report from the same table. `VICARY_EVAL_CENSUS_CSV`
overrides it with your own Census copy, and must be the **extracted**
`Names_2010Census.csv` from the census.gov 2010 surnames release: a `.zip` is
refused by name rather than read as text, because Ruby's standard library has no
zip reader and a binary read parsed as CSV yields zero rows — a *lower* exposure
than the truth, and the wrong direction to fail in silently. The shipped table is
gzip, which `zlib` reads, so that hazard does not arise on the default path.

Two of the last three read the corpus the repository now ships in
`conformance/corpora/`, so they measure on a bare checkout with no environment
set: 100% carrier recall and 7.400 over-fired spans per essay against a ≤ 7.40
bar, identical to Python and TypeScript. `VICARY_EVAL_CORPUS_TSV` is an override
for a different corpus, not a requirement.

The ninth is latency, and **this port's absolute figure no longer constrains it**.
The gate was a ≤ 10 ms bar, which this port ran nearest of the three; it is now a
ratio against the last release timed on the same machine, held to ≤ +8%. That
change matters most here: across three CPU models this port's absolute median
spreads **31.8%**, the same axis that made the old bar a coin flip, while its
ratio spreads 0.36 pp. Measured, the ratio holds σ 0.46% — the *widest* margin of
the three ports, where the absolute figure gave it the narrowest.

The carrier essays are built from offsets recorded in `conformance/carrier.json`
rather than from a reimplementation of Python's RNG, and the suite asserts their
sha256.

The last two need the reference interpreter — run `just py-setup` from the
repository root first.

**Why there are four and not one**, measured on the day the port landed: of
eleven deliberate mutations to `candidates.rb`, the conformance frames caught
**one**. The primitives spec caught seven. Three were inert. The last was a real
divergence that both corpora were blind to, because both are single-line and the
rule only differs across a newline — which is what `redaction_parity` and
`test/dialect_test.rb` exist for.

## Porting notes

`lib/vicary/candidates.rb` opens with the regex-dialect differences between Ruby
and Python that run through the detector. The short version: `^` and `$` mean
*line* in Ruby and *string* in Python, so every one of them is written `\A`, `\z`
or `\Z`; `\w`, `\d` and `\s` are ASCII-only in Ruby and Unicode-aware in Python;
and `\b` — unlike JavaScript's — already agrees with Python, so the explicit
lookarounds here are belt-and-braces rather than load-bearing.
`test/dialect_test.rb` pins all of it in both directions.
