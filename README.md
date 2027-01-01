# vicary

[![ci](https://github.com/bwthomas/vicary/actions/workflows/ci.yml/badge.svg)](https://github.com/bwthomas/vicary/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/vicary.svg)](https://pypi.org/project/vicary/)
[![Gem](https://img.shields.io/gem/v/vicary.svg)](https://rubygems.org/gems/vicary)
[![License](https://img.shields.io/pypi/l/vicary.svg)](LICENSE)

Offline redaction of personal names in student compositions — one detector, three
front doors.

vicary finds the names a student writes about (classmates, teachers, relatives,
neighbours), replaces them with numbered placeholders a later pass can restore
(or, with `render="adlib"`, with invented stand-ins so the text reads as prose),
and leaves the public figures they are writing *about* alone. No model, no
network, no per-request cost: it is a folded gazetteer plus a candidate generator,
and it answers in single-digit milliseconds.

| front door | package | status |
|---|---|---|
| Python | [`vicary`](https://pypi.org/project/vicary/) on PyPI | **published**, 9 of 9 gates PASS — see [`python/`](python/) |
| Ruby | [`vicary`](https://rubygems.org/gems/vicary) on RubyGems | **published**, **38 of 38**, 9 of 9 gates PASS — see [`ruby/`](ruby/) |
| TypeScript | [`@bwthomas/vicary`](https://www.npmjs.com/package/@bwthomas/vicary) on npm | **published**, **38 of 38**, 9 of 9 gates PASS — scoped because npm refuses the bare `vicary` as too similar to `vary`; the appeal for it is open — see [`typescript/`](typescript/) |

All three ports measure the same nine gates now, and 9 of 9 is the CI figure — the
one gate that needs more than a checkout is latency, which needs a pair record
from the same machine. Without one, every port still prints `NOT MEASURED` with
the reason for the ninth, and the suite now **fails** rather than exiting 0 while
saying so: a gate set that reports it was not cleared and returns a green light
is not a gate. `just ci` takes the pair for all three ports before it gates, so
the local loop measures what CI measures.

That fraction is the number of masking-required fixture frames the port reproduces
byte-for-byte, printed by every `npm test` / `rake test` run and ratcheted by it.
Both ports reach all 38 (and 54 of 54 overall) against the
`local-gazetteer-lowercase` arm, numbering included — the detector is ported in
each, not just the structured pass. All three load the identical gazetteer bytes:
same sha256, same seven tier counts, checked against the manifest rather than
against a copied constant.

Both ports also measure **five of the nine gates** in `conformance/gates.json`
from the fixture alone — held-out recall, KEEP precision, round-trip, unaccounted
violations and asset entries — and all five hold in each, at the same values
Python reports: 16/16 held-out REDACT spans, 21/21 KEEP spans intact, 54/54
frames restoring exactly, one violation and it the accounted-for one, 360,793
asset entries. The counts are stated alongside the percentages because 100% of a
wrong denominator is also 100%.

**All three ports measure all nine on a bare checkout, with no setup at all.**
The other four gates declare a data requirement, and the repository carries both
kinds: `conformance/corpora/` ships an essay corpus, `conformance/census/` ships
the US surname table. Each port reports nine of nine — agreeing exactly on the
eight that are properties of the detector, and each reporting its own on the one
that is a property of the language. Neither file is in any published package;
`conformance/` never has been.

The `NOT MEASURED` machinery stays and is still tested, by withholding the inputs
on purpose. A gate whose data is absent is never given a value — not even 0,
which in a `<=` gate would read as the most comfortable pass on the board — and a
requirement satisfied buys only its own gate: supplied values are carried in a map
separate from the fixture-derived ones, so nothing measured from the fixture can
ever be printed under a gate that asked for a corpus.

Each port measures rather than reads: the spec carries `aligns` and `mapping` per
frame, and a port that quoted those would only be restating Python's answer back.
The span-to-placeholder mapping is recovered from the port's own output by chunk
matching, so the masker is never the witness for its own redaction.

**38 of 38 is the bar to publish, not the bar to trust.** Measured on the Ruby
port the day it landed: of eleven deliberate mutations to its candidate
generator, the frames caught one. So each port is checked at three depths — the
frames, the shared `primitives.json` corpus underneath them, and a differential
probe that runs both implementations over prose no fixture contains and diffs the
bytes. The third exists because the first two are single-line corpora, and
several rules only diverge across a newline. Both release workflows refuse to
publish until the number reaches 38 of 38 regardless.

## Why names need more than a regex

Structured identifiers — email, phone, SSN, card numbers — are a solved regex
exercise. Names are not, because in English prose a classmate and a public figure
are the same object: two capitalised words.

```
My cousin Terrence Okonkwo came over            -> redact
My inspiration, Vincent van Gogh, painted ...   -> keep
```

No syntactic feature separates those, so the separation has to be a lookup.
vicary ships one: a 2.1 MB gazetteer of public figures, places, published works
and fictional characters, built from Wikidata and the US Census surname list,
consulted by candidate *shape*, and combined with evidence about how the writer
uses each name elsewhere in the same document.

### Why "vicary"

Latin *vicarius*: one who stands in the place of another. It is the root of
*vicarious*, and of *vicar* — and a placeholder is exactly that, a substitute
holding a name's position in the text so the position survives when the name does
not. `{NAME_1}` is not the name deleted; it is a stand-in that keeps the sentence
a sentence, keeps two mentions of one person the same person, and keeps the way
back.

The other half of the word is the point. *Vicarious* experience is experience had
through a substitute, and that is precisely the relationship a scoring model is
put into here: it reads the essay through stand-ins, never through the student's
actual classmates and neighbours. It grades the writing and never meets the
people. That is the whole design in one word — which is why the placeholders are
numbered and the redaction is reversible. A substitute that cannot be traced back
is not standing in for anything.

## Install

```sh
pip install vicary                    # Python 3.11+, stdlib only
gem install vicary                    # Ruby 3.1+
npm install @bwthomas/vicary          # scoped: npm refuses the bare name
```

The Python package has **no runtime dependencies** by default;
`pip install 'vicary[bedrock]'` adds the AWS Bedrock Guardrail arm and
`'vicary[dev]'` the tests, lint and type-check.

## Use

Every front door takes the composition and the student's own identity, and
returns the masked bytes. Pass the identity: every reference arm interpolates
those three strings, so omitting them measures a different system and misses the
easiest spans in any composition.

```python
from vicary import StudentIdentity, build_redactor_if_enabled

redactor = build_redactor_if_enabled(
    identity=StudentIdentity(first_name="Marisol", last_name="Okonkwo"),
)
if redactor:                                  # None when configured off
    result = redactor.redact_inbound(essay_text)
    scored = my_pipeline.score(result.text)   # the model never sees a name
    feedback = redactor.redact_outbound(scored.feedback)
```

`build_redactor_if_enabled` returns `None` unless redaction is turned on, so
wiring it in changes nothing until you configure it. Redaction is reversible:
`result.restore_map` maps each placeholder back to the span it replaced, for a
host that needs to show a student their own words.

Reversing the *text* is not enough for a host that draws on the essay, because a
placeholder is not the width of the name it replaced — so every offset measured
against the masked copy is displaced, against the student's real composition, by
the cumulative delta of every prior replacement. `result.spans()` gives each
replacement in both coordinate systems, and `result.to_original(offset)` /
`result.to_redacted(offset)` translate between them:

```python
result = redactor.redact_inbound(essay_text)
quote = my_pipeline.locate(result.text)                # masked coordinates
start = result.to_original(quote.start)                # the student's essay
end = result.to_original(quote.end)
highlight(essay_text[start:end])                       # their own words
```

An offset landing inside a placeholder resolves to the start of the span it
replaced. A mode that produces no map — `guard-bedrock` returns masked bytes and
nothing else — yields no spans and translates as the identity, which is the
honest answer rather than a plausible wrong one; a partial map is refused for the
same reason, since a caller can handle "no spans" and cannot detect a wrong
offset.

The ports expose the same detector behind each language's ordinary shape —
[`ruby/README.md`](ruby/README.md) and
[`typescript/README.md`](typescript/README.md) show theirs. The output bytes are
identical across all three, placeholder numbering included, and that is gated
rather than asserted.

**Several fields, one pass, and the way back for each.** `redact_batch_with_report`
(Ruby), `redactBatchWithReport` (TypeScript) and `Redactor.redact_outbound_batch`
(Python) mask a list of fields as one joined document and return **one restore map
per field**, positionally aligned. Numbering is the joined document's, so one
entity carries one placeholder across every field it appears in — which is what
lets a reader match a name in one field to the same name in another, and why a
caller must not assume a field's map starts at `{NAME_1}`. Masking field by field
instead renumbers, and returns strings a host cannot undo. The join relies on
`BATCH_SEPARATOR` surviving the pass; when it does not, every port falls back to
per-field passes and **says so** rather than returning a mis-aligned list, because
one field's text pasted into another's is worse than a slower call. Cross-field
identity does not survive that fallback, which the flag exists to tell you.
`conformance/probes.json` carries six `batch_probes` and both ports diff the masked
bytes, the per-field maps and the flag against the Python reference — a port can
reproduce every byte while mis-assigning the maps, and the maps are what a restore
reads.

### Before a reader sees it

A host restores the placeholders a reader may see and leaves the rest masked —
so the last thing it must check is that none of the rest survived into what it is
about to display. Two paths ship one anyway, and the masker cannot see either: a
model echoes a placeholder it read that the host's restore map does not cover, or
paraphrases one into a shape a host matching vicary's exact grammar misses —
`[NAME_1]`, `{Name_1}`, `{ NAME_1 }`, a bare `NAME_1`. A student was shown "How
exactly does microplastic affect a specific {NAME_1}".

Every front door owns that grammar, so a host does not copy it:

| | Python | TypeScript | Ruby |
|---|---|---|---|
| matches | `find_placeholders(text)` | `findPlaceholders(text)` | `Vicary.find_placeholders(text)` |
| any? | `has_placeholders(text)` | `hasPlaceholders(text)` | `Vicary.has_placeholders?(text)` |
| raise | `assert_no_placeholders(text)` | `assertNoPlaceholders(text)` | `Vicary.assert_no_placeholders(text)` |
| remove | `scrub_placeholders(text, quote=False)` | `scrubPlaceholders(text, { quote })` | `Vicary.scrub_placeholders(text, quote: false)` |
| error | `PlaceholderLeakError` (a `ValueError`) | `PlaceholderLeakError` (an `Error`) | `Vicary::PlaceholderLeakError` (an `ArgumentError`) |
| pattern | `PLACEHOLDER_LIKE` | `PLACEHOLDER_LIKE` | `Vicary::Placeholders::PLACEHOLDER_LIKE` |

```python
from vicary import assert_no_placeholders, scrub_placeholders

feedback = restore(model_reply)               # what the host may put back
show(assert_no_placeholders(feedback))        # raises rather than display one
# or, where a degraded reply beats none:
show(scrub_placeholders(feedback).text)
```

The error carries the kinds and the count, **never the text**: its message goes
to a log, and the text is what was not supposed to leave. A `{UPPER_CASE}` token
naming no known kind reports `OTHER`, since its letters are the document's own.
The scrub never puts a word back — there is no map and nothing is guessed. A
prose sentence carrying a placeholder is dropped whole (an honorific or initial
does not end a sentence, so "Unlike Ms. {NAME_1}, …" goes together); when every
sentence carries one it reads "someone", "a place" and so on instead. With
`quote` set, for a verbatim quote of the writer's own words, each is elided as
`…`.

Plain words are not placeholders: `NAME`, `Ms. Name`, `{x}` and `(NAME)` pass.
`{name}` does not — in text bound for a reader it is a template nobody filled.
The pattern is one source text, written in the regex dialect all three engines
agree on, and `conformance/placeholders.json` records it beside 40 positive and
negative cases each port reproduces, offsets in code points included.

### Modes

| mode | what it does | cost |
|---|---|---|
| `off` | nothing. The default. | — |
| `guard-native` | offline regex + name candidates + the gazetteer. **Recommended.** | free |
| `stub` | regex-only, structured identifiers, cannot mask names | free |
| `guard-bedrock` | AWS Bedrock `ApplyGuardrail`, managed entity detection | billed per call |

`stub` exists to exercise a host's whole redaction code path without spend; it is
a wiring test, never a privacy control. `guard-bedrock` is mostly here as the external
baseline the eval scores `guard-native` against — a library whose only benchmark is
itself has no benchmark. `guard-bedrock` is Python-only; the ports implement the
guard-native detector and `stub`, which are the two that need no network.

The names say who does the redaction: `guard-native` is vicary in-process,
`guard-bedrock` is AWS, and a future provider would be another `guard-<provider>`.
The earlier names still resolve to the same modes — `local`, `classifier` and
`1/true/yes/on` mean `guard-native`; `guardrail`, `bedrock` and `aws` mean
`guard-bedrock` — so an environment set before the rename redacts identically.

### Adlib: invented values instead of placeholders

`render="adlib"` (or `VICARY_RENDER=adlib`) writes every redacted span as an
invented value of its kind instead of `{KIND_n}`, so the result reads as prose — for
a human grader, or for an arm that compares scoring with and without placeholders.

```python
redactor = build_redactor_if_enabled("guard-native", render="adlib", adlib_seed=7)
result = redactor.redact_inbound(
    "Maria Lopez helped me. Later Ms. Lopez said Maria's notes were the best.")
result.text          # "Aven Xiao helped me. Later Ms. Xiao said Aven's notes were the best."
result.adlib_map     # {"Maria Lopez": "Aven Xiao", "Lopez": "Xiao", "Maria's": "Aven's"}
result.adlib_tokens  # {"Aven": "Maria", "Xiao": "Lopez"}
# placeholder:         "{NAME_3} helped me. Later Ms. {NAME_2} said {NAME_1} notes were the best."
restore_adlib("Aven wrote it.", result.restore_map, result.adlib_tokens)  # "Maria wrote it."
```

- **Same spans as placeholders.** It renders over the placeholder pass's output, so
  what is redacted is identical; only what stands in the span changes.
- **One person, one stand-in.** Tokens map, not spans: `maria` to one invented given
  name, `lopez` to one surname, so "Maria Lopez", "Maria", "Ms. Lopez", "lopez" and
  "Maria's" stay one person, and an email, handle or link built from the name reuses
  the same stand-ins. Titles, possessives and each token's case are kept.
- **No collisions, nothing real-looking.** A stand-in is never a word already in the
  document, a word of the writer's own identity, a stop word, or a public figure.
  Given names come from a unisex pool, surnames from a separate one, and every given
  name is in the asset's given-name tier, so running vicary again over adlib output
  redacts the stand-ins. Structured identifiers become standard plugs that are
  valid in form and obviously fake (test card numbers, 555-01xx phones), and also
  redetect on a second pass.
- **Peer stand-ins are opt-in, and the one carve-out.** With `adlib_peers=True`
  (`adlibPeers` in TypeScript, `adlib_peers:` in Ruby; default off) a masked god, hero
  or literary character draws a stand-in of its own kind and sex (Thor becomes Odin),
  so a passage about myths still reads. Those stand-ins are known names, an exception
  to "no public-figure stand-in" above, because they name nobody private. Off, every
  name draws from the given-name and surname pools as before.
- **Seeded and portable.** Same document and seed, same output in every port; the
  draw keys on the document too, so one name in two essays gets different stand-ins.
- **Reversible, never logged.** `result.adlib_map` is original → stand-in,
  `result.restore_map` the inverse, `result.adlib_tokens` invented token → original
  token; `result.original()` is exact. `restore_adlib(text, restore_map, token_map)`
  puts originals back into a model reply, a lone token included.

Adlib needs `guard-native` mode and applies to the inbound pass only. `render_adlib(result,
original, seed=…, identity=…, lists=…)` renders any numbered `guard-native` result after the
fact. Its `lists` is read as the redactor's is (unset, `None` or TypeScript's `null`: the set in scope, else
`VICARY_LISTS`, else the bundled lists), so pass the redactor's own `lists` to render with
the same stop words and names.

#### The algorithm, byte for byte

This is the spec the TypeScript and Ruby ports reproduce. Python
(`python/src/vicary/adlib.py`) is the reference; `python/tests/test_adlib.py` pins
the values.

**Definitions.** `fold(s)` = NFC-normalise, Unicode casefold, then map `’` and `ʼ` to
`'`. A *word* is a maximal run of Unicode letters (`[^\W\d_]+`). `cased(v, like)`:
if `like`'s letters are all lower case, `lower(v)`; if all upper case and more than
one letter, `upper(v)`; else `v` as written. Pools are `pools/<name>.txt` (given,
surname, school, org, place, street, peers): one entry per non-blank line, stripped, file
order, never re-sorted. `peers.txt` lines are `token TAB group TAB 1|0`: the group is
the pantheon and sex, and the flag says whether the token may be handed out as a
stand-in (a token flagged 0 still maps to its group when it is the name being replaced).

**The draw** is the only randomness:

```
draw(seed, doc, purpose, key, bump, index, n) =
    uint64_be(sha256(utf8(seed ␀ doc ␀ purpose ␀ key ␀ "<bump>.<index>"))[0:8]) mod n
```

`␀` is U+0000, `seed` is the seed as a string (default `"0"`), `doc` is the lower-case
hex sha256 of the original document's UTF-8. Test vector: seed `"0"`, doc
`sha256("Maria Lopez")` =
`ec7dafcd351fe5964d3cc607a9e5b12d036ea6cac582fa22dc70a48330d8dd2f`, purpose
`"given"`, key `"maria"`, bump 0, index 0, n 1000 → **885** (surname/`lopez` → 882).
A *pool walk* from a draw `s` tries `pool[(s + step) mod len]` for `step = 0, 1, …`
and takes the first acceptable entry; an exhausted walk raises
`AdlibPoolExhausted`.

**Taken words.** `fold` of every word of the document, every stop word, and every
word of the writer's identity strings (first, last, school, extra names). No
invented name or stem may be one.

**Walk order.**

1. *Kinds.* `PERSON` reads `NAME`. A `NAME` span whose folded words (trailing `.`
   stripped) include `elementary`, `school`, `academy`, `college` or `university`,
   or end in `high` or `middle`, reads `SCHOOL`; else one including `inc`, `llc`,
   `ltd`, `corp`, `corporation`, `company`, `club`, `church`, `foundation`,
   `library`, `museum`, `society`, `association`, `league`, `council`, `center` or
   `centre` reads `ORGANIZATION`.
2. *Possessive pull-in* (`render_adlib`). A bare `'` or `’` right after a NAME,
   PERSON, SCHOOL, ORGANIZATION or LOCATION placeholder, not followed by a letter,
   and present in the original at the span's end, joins the span ("James'").
3. *Names*, all at once, before anything else (below).
4. *DOB offset*: `offset = 1 + draw(seed, doc, "dob-offset", "", bump, 0, 364)` for
   bump 0, 1, … (at most 256) until no shifted DATE_OF_BIRTH date equals an original
   one.
5. *Every other span* in document order. A repeated `(kind, original)` reuses its
   stand-in. For each new one, bump runs from 0 (from the kind's variant counter for
   plugs) and the first candidate is taken unless its fold equals the fold of
   another span's original, or of a different original of the same kind's stand-in,
   or of its own original; then the bump goes up (at most 256). Run kinds, AGE and
   DATE_OF_BIRTH take the first candidate. A URL whose candidate equals its original
   is kept as is. A plug kind's variant counter becomes `bump + 1`.
6. *School acronyms* last: a SCHOOL span of 3–6 capitals takes the acronym (first
   letter of each word, upper case) of the first SCHOOL stand-in whose original's
   acronym it is, when that differs from the original; else it is scrambled.

**Names.** Each span splits on whitespace and commas (separators kept). Per chunk,
leading/trailing non-word characters are kept verbatim, as is a possessive tail
(`'s`, or `'` after an s, any of `'’ʼ`). A chunk that folds to a title (`mr`, `ms`,
`dr`, `coach`, … and kinship words like `aunt`) before any name token is kept. A
hyphenated chunk maps part by part. A one-letter token is an initial.

- *Plurals.* A token ending in `s` with a bare apostrophe tail ("Smiths'") maps
  through its singular key when that key occurs elsewhere ("Smith", or "Jones" for
  "Joneses'" via `-es`), and renders the stand-in's plural (`+es` after s, x, z, ch,
  sh, else `+s`) plus `'`. With no singular present it maps as its own token
  (known gap: "Smiths'" alone reads as one name, like "Jones'").
- *Roles.* Per span, a formal title votes the last chunk surname (+2) and earlier
  chunks given (+1); otherwise a multi-chunk span votes its last chunk surname (its
  first, if the span has a comma) and the others given. More votes wins; a tie goes
  surname if the gazetteer says the token is not a common given name, else given.
- *Peers (only with `peers` on; default off).* A token listed in `peers.txt` first
  walks from `draw(seed, doc, "peer", key, bump, 0, len(group pool))` over its
  group's usable stand-ins (capitalised, file order), with the same rejections. If
  that walk finds nothing (an essay naming the whole group), it falls back to the
  role walk below.
- *Assignment.* Tokens in first-appearance order, each walked from
  `draw(seed, doc, role, key, bump, 0, len(pool))` over its role's pool, rejecting
  taken words and stand-ins already used. If any multi-token span's stand-in is a
  notable name, its last token's bump goes up by one and the assignment reruns
  (at most `len(surname pool)` times).
- *Initials.* Walk `a`–`z` from `draw(seed, doc, "initial", letter, 0, 0, 26)`,
  skipping every initial letter in the document and letters already used (none
  left: keep the letter), cased like the original letter, in place.
- *Rendering.* `lead + cased(stand-in, token) + tail`; a possessive `'` after a
  token whose stand-in does not end in s becomes `'s` (`'S` in caps).

A token first seen in an email, handle or URL takes a given name the same way
(`draw(…, "given", key, 0, 0, len)`), avoiding taken words and used names.

**Per kind.**

| kind | rule |
|---|---|
| `SCHOOL`, `ORGANIZATION`, `LOCATION` | each maximal run of non-descriptive words becomes one stem from the `school` / `org` / `place` pool, walked from `draw(seed, doc, pool, folded run joined by spaces, 0, 0, len)`, rejecting a stem already used in that pool or containing a taken word, and memoised per (pool, run); descriptive words (`elementary`, `high`, `school`, `club`, `lake`, `north`, `the`, `of`, …) are kept; punctuation after a word ends its run |
| `US_SOCIAL_SECURITY_NUMBER` | digits `79999` + `(9999 − k) mod 10000`, four digits, into the original's digit positions: `799-99-9999`, `799-99-9998`, … |
| `ZIP_CODE` | `(99999 − k) mod 100000`, five digits, then `9999` for a +4: `99999`, `99998-9999`, … |
| `PHONE` | an extension (`x`, `ext`, `ext.`, `extension` + digits) is kept; the last 7 digits become `55501` + `k mod 100`, two digits; with 10 or more digits the 3 before them become **`201`**; any country code and all formatting kept: `(201) 555-0100`, `+1 201-555-0101 ext. 12` |
| `IP_ADDRESS` | `["192.0.2.", "198.51.100.", "203.0.113."][k div 254 mod 3]` + `(k mod 254 + 1)` |
| `CREDIT_DEBIT_CARD_NUMBER` | by prefix and length: Amex 34/37 ×15 `378282246310005`; Visa 4 ×16 `4111111111111111`, ×13 `4222222222222`; Mastercard 51–55, 22–27 ×16 `5555555555554444`; Discover 6011/64/65 ×16 `6011111111111117`; Diners 30/36/38 ×14 `30569309025904`; JCB 35 ×16 `3530111333300000`; otherwise `4` + `1`s + Luhn digit. Variant k > 0 subtracts k from the last four payload digits (mod 10000) and recomputes the Luhn digit; formatting kept |
| `EMAIL` | the local part goes through *labels*; then `bump + 1` is appended when bump > 0; a domain on the provider list (gmail.com, yahoo.com, outlook.com, …) is kept, otherwise `example.` + its TLD if com/net/org, else `example.org` |
| `USERNAME` | `@` + *labels* of the rest, `bump + 1` appended when bump > 0 |
| `URL` | split into scheme (`letters://`, may be empty), host, path, `?query`, `#fragment`; one leading `www.`, `m.` or `mobile.` is set aside, kept as written. The bare host (folded) and the path are tried against each *URL shape* in order; the first match changes only its handle and id segments. Failing that, a host of the form `label.suffix` with `suffix` in the *user subdomain* list and `label` neither `www` nor reserved takes *labels*(label). Anything else (Blake, 2026-11-04): the bare host splits at its last `.` into stem and TLD (no `.`: kept whole), and the stem, path, `?query` and `#fragment` each take *mapped words*; the set-aside lead, the scheme, the TLD with any `:port`, and every non-letter character are kept. `bump + 1` appended when bump > 0 |
| `ADDRESS` | a trailing unit (`Apt`, `Apartment`, `Suite`, `Ste`, `Unit`, `#` + id) is split off and its id scrambled; a leading house number becomes `1 + draw(…, "address-number", digits, bump, 0, 9)` then `draw(…, i, 10)` per further digit; street words become one stem from the `street` pool (as for run kinds), directions (`N`, `NE`, `north`, …) and suffixes (`St`, `Ave`, `Blvd`, …) kept |
| `AGE` (all digits) | its band from `(0,4) (5,7) (8,10) (11,13) (14,18) (19,24) (25,34) (35,44) (45,54) (55,64) (65,74) (75,84) (85,99)`; *pool* = the band minus the age; *free* = pool minus every original age (or pool, if empty); walk free from `draw(…, "age", age, 0, 0, len(free))`, then the rest of the pool ascending, taking the first value no earlier age received (none: `free[start]`); zero-padded to the original's width |
| `DATE_OF_BIRTH` | the first `m/d/y` or `m-d-y` date (day first when the first field > 12) moves forward `offset` days within its own year, wrapping at year end; a 2-digit year is 20yy for the leap rule; an impossible day is clamped first; field order, separator, padding and the year are kept |
| anything else | *scramble* |

**Helpers.** *Scramble*(s, bump): per character at index i, a digit becomes
`draw(…, "scramble", s, bump, i, 10)`, an ASCII lower-case letter
`a + draw(…, 26)`, an upper-case one `A + draw(…, 26)`; everything else is kept.
*Labels*(s): split on ASCII letter runs and digit runs; a digit run of 3+ is
scrambled (bump 0), shorter kept; a letter run that folds to a mapped name takes
`cased(stand-in)`, one that splits into two mapped names (first cut ≥ 2 letters,
second ≥ 2) takes both stand-ins joined, one of ≤ 2 letters is kept, and anything
else takes a name token.
*Mapped words*(text), for a URL off the shape list: split text on runs of ASCII
letters (`[A-Za-z]+`). A run whose fold has ≥ 3 letters and is a key of the
*prose name map* takes that stand-in, cased like the run; otherwise the first cut
c from 3 to len − 3 (both halves ≥ 3 letters) where both halves are keys takes the
two stand-ins joined, each cased like its half; otherwise the run is kept. The
prose name map is the name map exactly as the NAME spans leave it, before any
email, handle or URL adds a token, so a URL's output never depends on document
order. `lincolnhs.org/staff/lopez` becomes `lincolnhs.org/staff/<Lopez's stand-in>`;
`lopezia.org` is kept.

*URL shapes* (`URL_SHAPES`): only these URLs are per-user, so only these change
(Blake, 2026-11-04). Split the path on `/` and match the pattern's segments
against its leading ones; later segments are kept. `{h}` is a handle and becomes
*labels*(segment); `@{h}` needs a leading `@`, kept, and the rest is the handle;
`{i}` is an id and becomes *scramble*(segment, 0); a `{h}`, `@{h}` or `{i}`
segment that is empty or folds to a reserved word does not match; any other
segment is a literal compared folded. `?key={i}` requires the path to have exactly
the pattern's segments and a non-empty `key=` value in the query (pairs split on
`&`/`;`, keys folded); each such value is scrambled, the rest of the query kept.

| host | pattern |
|---|---|
| `youtube.com` | `/@{h}` |
| `youtube.com` | `/c/{h}` |
| `youtube.com` | `/channel/{i}` |
| `youtube.com` | `/user/{h}` |
| `instagram.com` | `/stories/{h}` |
| `instagram.com` | `/{h}` |
| `twitter.com` | `/{h}/status/{i}` |
| `twitter.com` | `/{h}` |
| `x.com` | `/{h}/status/{i}` |
| `x.com` | `/{h}` |
| `tiktok.com` | `/@{h}/video/{i}` |
| `tiktok.com` | `/@{h}` |
| `threads.net` | `/@{h}` |
| `threads.com` | `/@{h}` |
| `facebook.com` | `/profile.php?id={i}` |
| `facebook.com` | `/people/{h}/{i}` |
| `facebook.com` | `/{h}` |
| `linkedin.com` | `/in/{h}` |
| `linkedin.com` | `/pub/{h}` |
| `github.com` | `/orgs/{h}` |
| `github.com` | `/sponsors/{h}` |
| `github.com` | `/{h}` |
| `reddit.com` | `/user/{h}` |
| `reddit.com` | `/u/{h}` |
| `old.reddit.com` | `/user/{h}` |
| `old.reddit.com` | `/u/{h}` |
| `medium.com` | `/@{h}` |
| `mastodon.social` | `/@{h}` |
| `bsky.app` | `/profile/{h}` |
| `snapchat.com` | `/add/{h}` |
| `pinterest.com` | `/{h}` |
| `twitch.tv` | `/{h}` |
| `soundcloud.com` | `/{h}` |
| `linktr.ee` | `/{h}` |
| `vsco.co` | `/{h}` |
| `patreon.com` | `/{h}` |
| `tumblr.com` | `/{h}` |
| `deviantart.com` | `/{h}` |
| `codepen.io` | `/{h}` |
| `replit.com` | `/@{h}` |
| `scratch.mit.edu` | `/users/{h}` |
| `roblox.com` | `/users/{i}` |
| `khanacademy.org` | `/profile/{h}` |
| `open.spotify.com` | `/user/{h}` |
| `steamcommunity.com` | `/id/{h}` |
| `steamcommunity.com` | `/profiles/{i}` |
| `flickr.com` | `/people/{h}` |
| `flickr.com` | `/photos/{h}` |
| `wattpad.com` | `/user/{h}` |
| `archiveofourown.org` | `/users/{h}` |
| `quizlet.com` | `/user/{h}` |
| `goodreads.com` | `/user/show/{h}` |

**Reserved** (`URL_RESERVED`, whole segment, folded): about, accounts, add, apps, c, channel, collections, compose, dashboard, developer, direct, directory, discover, enterprise, events, explore, features, gaming, groups, hashtag, help, home, i, ideas, intent, issues, join, legal, login, marketplace, messages, new, notifications, orgs, p, pages, people, permalink.php, photo.php, pin, policies, pricing, privacy, profile.php, pulls, reel, reels, register, search, settings, share, sharer.php, signup, sponsors, stories, stream, tagged, today, topics, tos, trending, tv, upload, user, videos, watch, you.

**User subdomains** (`URL_USER_SUBDOMAINS`): blogspot.com, carrd.co, github.io, neocities.org, substack.com, tumblr.com, weebly.com, wixsite.com, wordpress.com.

**Restoring.** `restore_adlib` builds one table from `fold(key) → original`, whole
spans first so they win over a token of the same text, and replaces every key
longest first, case-insensitive, not inside a word; the original comes back ALL
CAPS if the match's letters are (more than one), lower case if they are lower,
else as written. `adlib_tokens` holds each name token and each school, org, place
and street stem.

### Detector categories

Every entity type belongs to one category, and a host can set each category, or
any type inside it, to one of three modes (`categories=` in every port, or
`VICARY_CATEGORIES`):

| mode | what happens |
|---|---|
| `on` | detect and mask. Every category's default, which is today's behaviour |
| `skip` | the detector does not run, as if absent, so another pass may still mask that text: with `contact=skip`, the student's name inside their email is masked as a name |
| `keep` | detect, leave the text as written, and exempt it from every later pass: with `contact=keep`, the email comes through whole |

| category | entity types |
|---|---|
| `people` | NAME, PERSON |
| `contact` | EMAIL, PHONE |
| `online` | URL, USERNAME, IP_ADDRESS, MAC_ADDRESS |
| `location` | ADDRESS, ZIP_CODE, LOCATION |
| `identity` | AGE, DATE_OF_BIRTH, US_SOCIAL_SECURITY_NUMBER, US_PASSPORT_NUMBER, DRIVER_ID, LICENSE_PLATE, STUDENT_ID |
| `finance` | CREDIT_DEBIT_CARD_NUMBER, CREDIT_DEBIT_CARD_CVV, CREDIT_DEBIT_CARD_EXPIRY, US_BANK_ACCOUNT_NUMBER, US_BANK_ROUTING_NUMBER, PIN, INTERNATIONAL_BANK_ACCOUNT_NUMBER |
| `credentials` | PASSWORD, AWS_ACCESS_KEY, AWS_SECRET_KEY |
| `affiliation` | ORGANIZATION, SCHOOL |
| `vehicle` | VEHICLE_IDENTIFICATION_NUMBER |

INTERNATIONAL_BANK_ACCOUNT_NUMBER and VEHICLE_IDENTIFICATION_NUMBER are
checksum detectors: an IBAN is an ISO 13616 country's length with a valid mod-97
check (plain or in groups of four, upper case), and a VIN is 17 characters from
`[A-HJ-NPR-Z0-9]` with a letter, a digit and a valid check digit at position 9.
A code that fails its checksum is not masked. On the 12,976 ASAP-AES training
essays (723 in set 8) neither detector fires.

A type's mode beats its category's, so `contact=skip,EMAIL=keep` keeps emails
whole and lets phone numbers through to the other passes. Categories are
lower case and types upper case; a name that is neither, or a mode that is not
one of the three, is refused at construction rather than ignored. Some types
are only ever minted by the Guardrail arm; setting them is accepted and changes
nothing locally.

Categories apply to `guard-native` only. The Guardrail anonymises every entity
it is configured for on AWS's side and returns only the masked text, so a
`stub` or `guard-bedrock` redactor with any mode other than `on` refuses at
construction.

### Word lists

Each of the twelve word lists the name detector reads can be extended or replaced,
per redactor (`lists=` in Python and Ruby, the `lists` option in TypeScript, or
`VICARY_LISTS`, the path to a JSON file holding the same mapping). Unset, every
list is the bundled one.

| list | what an entry does |
|---|---|
| `given_names` | a common given name: found even in lower case or all caps, and masked |
| `honorifics` | a title that joins the name after it (`Coach`, `Dr.`), masked with it |
| `works` | a book, film or character of two words or more: kept |
| `notable_people` | a public figure: kept. One word or a particle-led pair (`van Gogh`) matches on its own |
| `literary` | a one-word name from literature or myth: kept where the essay marks it as literary |
| `places` | a public place: kept |
| `demonyms` | a nationality or people (`Cuban`): kept |
| `settlements` | a town or city: masked as a location rather than a name |
| `stop_words_never_capitalised` | a word that is never a name, and whose capital mid-sentence is a mistake |
| `stop_words_sometimes_capitalised` | a word that is never a name but may be capitalised (months, nationalities) |
| `words_beside_a_name` | a greeting, subject, date or suffix that is no half of the name beside it (`Cheers, Kevin`) |
| `words_before_a_landmark` | the word right before a landmark word in a place's name, so it stays a place (`Memorial Park`) |

A list of entries, or a path to a file of them (one per line, `#` lines
skipped), **extends** the bundled list: `{"works": ["Crimson Zorblax"]}`. To
replace it, say so: `{"works": {"replace": [...]}}`. Entries are folded the way
the bundled list is, so case and accents do not matter; an honorific drops any
trailing stop and, when written in one case, keys capitalised (`dr.` is `Dr`,
`PhD` stays `PhD`), and a file saved with
a byte-order mark reads as one without. An unknown list name, or
an entry its list can never match (two words in a one-word list, one word in
`works`, a stop word with an apostrophe-s), is refused at construction. In a
`VICARY_LISTS` file a relative path resolves beside the file. The call site beats
the variable, and identical settings share one compiled copy of the lists (the 16
most recently used are kept). The TypeScript and Ruby ports resolve per call, so a
host calling often passes `resolveLists(setting)` / `Vicary::Lists.resolve(setting)`
once as `lists`; the `VICARY_LISTS` file is re-read only when it, or a list file it
names, changes.

Lists apply to `guard-native` only; a `stub` or `guard-bedrock` redactor with
lists set refuses at construction. That includes `VICARY_LISTS` set process-wide
(Python only: the other ports have neither mode): the variable counts as lists set,
so those two modes fail at construction until it is unset, even when the call
passes no `lists` of its own. Passing `lists={}` opts one redactor out: an empty
mapping beats the variable in every port. A list file that is not
UTF-8 is refused in every port with the same message, naming the variable (when it
came from one), the list, the file and the byte offset of the first bad sequence:
`VICARY_LISTS=/etc/lists.json: list works: cannot read word list /etc/works.txt: invalid UTF-8 at byte 19`.

## Configuration

Every variable vicary reads, resolved in `vicary/config.py` and by each port's
equivalent:

| variable | meaning |
|---|---|
| `VICARY_REDACTION` | mode: `off` / `guard-native` / `stub` / `guard-bedrock` (the old `local` and `guardrail` still work) |
| `VICARY_NAME_DETECTION` | how hard `guard-native` looks for names it was not handed: `identity` / `gazetteer` / `gazetteer-lowercase` |
| `VICARY_NAME_DETECTION_OUTBOUND` | the same dial for the outbound pass. Unset, it inherits the inbound one |
| `VICARY_RENDER` | how the inbound pass writes a redacted span: `placeholder` (default) / `adlib` |
| `VICARY_ADLIB_SEED` | seed for `adlib` stand-ins; default `0` |
| `VICARY_CATEGORIES` | per-category or per-type detector modes, `contact=skip,EMAIL=keep`; unset, every type is `on` |
| `VICARY_LISTS` | path to a JSON file that extends or replaces bundled word lists, `{"works": ["Crimson Zorblax"]}`; unset, the bundled lists |
| `VICARY_DEPLOY_ENV` | environment name; a production one defaults the mode to `guard-native` |
| `VICARY_ASSET_PATH` | load a different gazetteer asset (file or directory) |
| `VICARY_BEDROCK_GUARDRAIL_ID` | Guardrail identifier, `guard-bedrock` mode only |
| `VICARY_BEDROCK_GUARDRAIL_VERSION` | Guardrail version, default `DRAFT` |
| `VICARY_BEDROCK_GUARDRAIL_REGION` | Guardrail region; no default, on purpose |
| `VICARY_EVAL_CORPUS_TSV` | eval corpus path (see *Measurement*) |
| `VICARY_EVAL_CORPUS_DIR` | directory holding the corpus TSV (see *Measurement*) |
| `VICARY_EVAL_CENSUS_CSV` | local copy of the US Census surname file, for the false-positive control |

`ENVIRONMENT` is honoured as a host convention where `VICARY_DEPLOY_ENV` is
unset. The earlier `GRADER_*` spellings of these are still read, at lower
precedence, with a one-time deprecation warning.

A host whose production environment has a local name registers it rather than
patching a literal:

```python
from vicary import config
config.add_production_alias("acme-prod")
```

## The asset is the product; the language is the wrapper

`notability.txt.gz` is ~2.1 MB of folded Wikidata, US Census and SSA evidence
carrying a format version and a sha256 manifest. It is language-neutral, and
every front door loads the *same bytes* rather than rebuilding its own — a port
with its own gazetteer is a second detector wearing the first one's name.

It is vendored into each published package, deliberately, rather than fetched at
build time: "no network, no per-request cost" is the claim, and a build-time
fetch puts a fetch back in the story.

The 794-word stoplist that decides what becomes a name candidate at all — two
files, whose union is the veto — is shared on the same terms, for a sharper reason: a word list transliterated by hand into a
second language diverges silently, and the divergence shows up as prose corruption
in one language and not the others — which no parity check on *masked output* would
catch, because a missing stop word changes what gets masked in essays nobody put in
a fixture.

### The seven tiers

One file, `vicary/data/notability.txt.gz`, holding seven independent tiers:

| tier | entries | answers |
|---|---|---|
| `full` | 295,049 | full name of a public figure |
| `short` | 1,229 | bare surname iconic enough to stand alone |
| `place` | 25,444 | public place or landmark (settlements excluded — a town name is where a student lives) |
| `given` | 8,138 | common given name — a **redact** signal, not a keep |
| `title` | 38,024 | published work or fictional character |
| `demonym` | 1,044 | nationality or regional adjective — `Cuban`, `Nigerian` |
| `settlement` | 23,277 | town or city — a **typing** signal, neither keep nor redact |

Five of the seven grant a keep. `given` and `settlement` do not, and they are the
two the asset's `entry_count` leaves out for that reason.

`given` is built from **SSA US birth counts**, all years and both sexes, at
1,800 births or more — not from the first tokens of notable people's names, which
is what it was until 2026-08-07. That was an equity defect rather than a tuning
miss: it answered "was a famous person called this", and the misses skewed toward
Black and South Asian given names — `Deshawn`, `Ayaan` and `Meisha` absent while
`Marguerite`, `Terrence`, `Priya` and `Marisol` were present. Births are a
*dense* signal where a bearer count is sparse, so the tier got better on both
legs at once: it closed `Deshawn` (visible recall 96.2% → 100%) **and** over-firing
fell 0.72 → 0.60 spans/essay. No US child is registered as `Like` or `Pride` at
any threshold, which is why the ordinary-word collision that capped the old
approach does not exist here.

`settlement` answers a question the others never ask: not *should this be
masked*, but *which placeholder should it get*. A student's hometown must
redact — which is exactly why `place` excludes settlements in its SPARQL — and
before this tier existed it redacted as `{NAME}`, so a host echoing the
placeholder wrote "great job describing your trip to {NAME}". The tier is built
from the names that exclusion throws away, and it can only relabel a span that
was already going to be masked: it cannot keep anything and cannot suppress a
mask.

Half of American town names are somebody's surname, because the towns were named
after the people, so a settlement that is also a common given name or a surname
borne by 10,000+ Americans is dropped and falls back to `{NAME}` — the
conservative type, since "your friend {LOCATION}" is a worse thing for a student
to read than "your trip to {NAME}". That drops `Jackson`, `Austin`, `Houston`,
`Cleveland`, `Madison`, `Brooklyn` and `Aurora`; `Akron`, `Westfield`,
`Springfield` and `Phoenix` survive.

`demonym` is the only tier with no notability evidence behind it: it is a keep
granted to a bare token for being a *word*. So it is subtracted harder than any
other — anything already in `given` is dropped (a common first name is evidence
of a person), as is any surname borne by 10,000+ Americans. That bar is 2.5×
stricter than the short tier's and `Horner` is why: a demonym of Horn and 23,881
Americans' surname, which would otherwise stop a coach named Horner redacting.
13 of 1,057 demonyms are dropped; `English`, `Welsh`, `Thai`, `French`, `German`
and `Roman` still over-fire, which is the direction this tier may fail in.

### A lookup answers about a string, not about a person

A tier is a lookup, and a lookup answers about a *string*, not about the person
in front of you. **578 keys in `title` and 33,682 in `full`** are a common given
name beside an ordinary US surname — "Alice Adams" is a 1921 novel, "Alan Ford" a
footballer, and both are also somebody's neighbour. No threshold separates them
from the people students write about (Atticus Finch sits at 17 sitelinks, the
hole "Alice Adams" at 24), so a keep is overridable by the sentence: a
**first-person relation attached to the name** — immediately before it, or in the
appositive immediately after — beats a `title`, `full` or `iconic_short` keep. A
comma may close the relation noun ("My dad, Kevin Hill, is a nurse"), and the
writer coordinated with the name ("me and X", "X and I") is the tie itself.
A surname the sentence declares — after "maiden name was/is", "last name used
to be", "my … last name is", or "last name was X before" — is masked whatever
the oracles say about it. So is a place after a first-person birth or origin
cue ("I was born in", "I grew up in", "I'm originally from", "my hometown is"),
as `LOCATION`, unless the gazetteer files it as a country or state or it is a
month; "Lincoln was born in Kentucky" is not the writer and is not a cue.

```
My neighbor Alice Adams walked me to the bus stop  -> redact
Me and Jennifer Brady stayed after school          -> redact
My mom's maiden name was Bora                      -> redact
Atticus Finch is the kind of father who ...        -> keep  (relation, not the writer's)
I read Harry Potter with my little brother         -> keep  (first person, not attached)
```

Both halves are required, and the guards say why: characters are *described by*
their relations, so a bare relation cue in the window refuses six of seven
curriculum characters, and first person alone redacts a book whenever a student
says who they read it with. On 27 un-scrubbed student documents the override
fires 0 times; it recovers 508 of the 578 name-shaped title keys and 33,182 of
the 33,269 full-name ones.

What is *not* a relation, and this is the load-bearing half: **admiration
invocations**. "My hero Abraham Lincoln", "my muse Joan Jett", "my inspiration
Vincent van Gogh", "my role model Rosa Parks" all keep, because *hero*, *muse*,
*inspiration* and *role model* attach to a public figure as readily as to a
relative and are therefore evidence of nothing. That is why the cue list is
closed and hand-written rather than "any noun between *my* and the name", and it
is pinned by a held-out frame.

### A literary name needs the essay to vouch for it

Figures of myth and fiction sit in an eighth tier, `literary`. Krishna, Thor and
Gatsby are also classmates' names, so a single word from that tier is kept only on
evidence in the essay itself: it stands inside a title or full name the essay
writes ("The Great Gatsby", "Jay Gatsby"), or a genre word (*myth*, *gods*,
*novel*, *character*, ...) is within four words of one of its mentions. A genre
word's possessive counts ("the poet's Thor"); a name's own possessive never does,
so "Thor's mom and Krishna" vouches for neither. The four words are the writer's: an identity, email or
phone masked beside the name still counts as the words it was, so "The myth of
Marguerite Delacroix-Whitfield and Thor" masks Thor and "The myth said call
555 867 5309 or Thor" keeps it.

```
The god Thor carried a hammer that nobody else could lift.  -> keep
Yesterday Thor and I walked home from school together.      -> {NAME_1}
```

The distance is the caller's choice, because the right one depends on who is
writing: a wider window keeps more characters and leaks more classmates.

| | option | default | whole document | genre words off |
|---|---|---|---|---|
| Python | `literary_cue_window` | `4` | `None` | `0` |
| TypeScript | `literaryCueWindow` | `4` | `null` | `0` |
| Ruby | `literary_cue_window` | `4` | `nil` | `0` |

The window takes any finite number and rounds it half away from zero (2.5 is 3), with a logged warning when it was not whole; NaN, Infinity, booleans and strings are refused.

### Names from the assignment's sources

An essay about a source names the people and places in it, and an essay alone
cannot tell its Thor from a classmate. Pass the texts the assignment gave the
student, and every name they use is kept:

```
sources: "The Story of Thor tells how Thor lost his hammer."
Thor carried a hammer.                 -> keep
Yesterday Thor and I walked home.      -> {NAME_1}   (strict)
```

The list is explicit: `SourceAllowlist(sources).terms` (Python, TypeScript) or
`Vicary::Sources::Allowlist.new(sources).terms` (Ruby) holds every name, lower-cased,
and nothing a student wrote. Under the default rule, `strict`, a listed name is
still masked when the essay ties it to the writer ("my friend Thor", "Thor and I",
"I live in Akron"), or when the sources only use it as the front of a longer name
("Daniel" where they write "Daniel Boone" and then "Boone"). Such a front is kept only
when the essay also prints the longer name and no sentence naming it alone has a
classmate's word in it ("me", "we", "class", "friend", "told", "sat", ...). One such
mention masks the name everywhere in that essay. `every` keeps every listed name. The rule is the
caller's choice: a class whose students share names with the reading needs `strict`.

| | sources | rule | rules |
|---|---|---|---|
| Python | `sources=[...]` | `source_rule=` | `"strict"` (default), `"every"` |
| TypeScript | `sources: [...]` or a built `SourceAllowlist` | `sourceRule:` | same |
| Ruby | `sources: [...]` or a built `Vicary::Sources::Allowlist` | `source_rule:` | same |

`strict` can also mask a listed name by how the essay associates it with the writer.
There are six association types, all **off by default**. Each masks more classmates
who share a source's name, and some mask names that were the source's. Turn them on
with `source_associations` (Python, Ruby) or `sourceAssociations` (TypeScript), a list
of type names:

| type | cue | masks a listed name when | example masked |
|---|---|---|---|
| `familial` | role | its sentence has *my*/*our* before a family term (*cousin*, *grandma*, *abuela*, ...) | `My uncle and Thor went fishing.` |
| `social` | role | its sentence has *my*/*our* before a friendship term (*best friend*, *neighbor*, *roommate*, ...) | `My best friend thinks Thor is funny.` |
| `academic` | role | its sentence has *my*/*our* before a school role (*lab partner*, *tutor*, *teacher*, ...) | `My lab partner Thor was late.` |
| `professional` | role | its sentence has *my*/*our* before a work role or place (*boss*, *babysitter*, *job*, ...) | `I told my manager about Thor.` |
| `organizational` | context | a team, club, faith or scouting term stands near the name (*coach*, *club*, *practice*, *troop*, ...) | `Thor joined the chess club.` |
| `setting` | context | an everyday place, thing or event from school or home (*lunch*, *homework*, *locker*, *sleepover*, *backyard*, ...) stands near the name | `Thor sat with me at lunch.` |

`strict` alone already masks a name the writer introduces as someone they know ("my
cousin Thor", "Thor and I"); a `role` type reaches the rest of the sentence, and the
multi-word roles its list adds ("my lab partner Thor"). It also fires on the shared
writer-action cues: the writer does something to the name ("I lent my calculator to
Thor") or the name does something to the writer ("Thor helped me"). A `context` type
fires on one of its terms anywhere near the name. No type fires on a term the sources
themselves use. A cue right beside the name ties it in any case ("my friend thor"); a
term elsewhere in its sentence counts only toward a capitalised mention. A name that is a
word English writes lower case (`common_lower_case_words`: "may", "will", "hope") ties
only when capitalised mid-sentence, so "I may visit my cousin" never ties a source's May.
A sentence ends at ". ! ?" or a newline, but not at the period of
Mr, Mrs, Ms, Mx, Dr, Prof, St, Jr, Sr, vs, etc, e.g or i.e, nor at a decimal point
("3.5"). The filler words between a relation and the name may be joined by a hyphen or an
apostrophe ("my teacher's best friend"), and a newline stops them.

Measured on 700 ASAP 2.0 essays with a classmate given a source person's name, cue
window 4, with 89 classmate sentences the word lists were not drawn from (the sentence
rule was picked among six variants on this same set, so read the gain as measured on
the tuning set); "source names masked" counts real source names newly masked in 828
real (essay, name) pairs, and "literary masked" counts how many of 45 character and
author names in literary-analysis essays, read with the work's Wikipedia article as the
source (`names="gazetteer-lowercase"`), were masked:

| `source_associations` | classmate leaked | source names masked | literary masked | masks per essay | p95 |
|---|---|---|---|---|---|
| none (default) | 220 / 700 | 0 | 15 / 45 | 1.61 | 4.31 ms |
| `familial` | 171 / 700 | 0 | 15 / 45 | 1.62 | 3.83 ms |
| `social` | 182 / 700 | 0 | 15 / 45 | 1.62 | 3.01 ms |
| `academic` | 182 / 700 | 0 | 15 / 45 | 1.62 | 2.90 ms |
| `professional` | 181 / 700 | 0 | 16 / 45 | 1.62 | 2.97 ms |
| `organizational` | 202 / 700 | 0 | 15 / 45 | 1.61 | 2.96 ms |
| `setting` | 183 / 700 | 0 | 15 / 45 | 1.61 | 2.99 ms |
| the four role types | 170 / 700 | 0 | 16 / 45 | 1.62 | 3.16 ms |
| all six | 142 / 700 | 0 | 17 / 45 | 1.62 | 3.44 ms |

p95 is over the 700 essays, each timed as the median of three runs on one machine.

A type's term in the name's sentence is graded evidence rather than a verdict. It weighs
2 when the sentence has a first-person word, read in any case ("Thor was my team's
hero"), and 1 when it does not ("Thor was the team's hero"); each sentence counts once,
and a name masks once its essay's clues sum to 2. A term also matches with -s, -es, -ed,
-d or -ing. Eleven terms that masked more source names than classmates they saved (job,
test, crew, birthday, friends, teachers, friend, games, shift, wife, teacher) sit in
each type's default `ignore`, so they no longer count as clues; a role cue beside the
name ("my friend Thor") still reads them. With all six types on, this leaks the name in
142 of the 700 essays given a held-out classmate sentence where the earlier yes/no
reading leaked 121, and in exchange "Venus" in essays on Venus is masked 5 times rather
than 107 (4 with no type on). ASAP 2.0's 24,728 essays mention a source first name
60,276 times; in a stratified sample of 1,711 of those mentions (739 with a first-person
word in the sentence), none was a classmate sharing the name, which bounds it at about
0.7% of the 9,727 essays that name one (rule of three). So the types are there for a
class where that happens, not by default. `tools/source_metrics.py` produces every figure
in this section; its header names each input and the unit each figure counts. The types
need rule `strict`; with `every`, an unknown type name, or a single string, the call
raises.

All the source and window options in one place:

| what | Python / Ruby | TypeScript | default |
|---|---|---|---|
| the source texts | `sources` | `sources` | none |
| which listed names to keep | `source_rule` | `sourceRule` | `"strict"` |
| association types under `strict` | `source_associations` | `sourceAssociations` | none |
| each type's settings | `source_association_settings` | `sourceAssociationSettings` | the built-in settings |
| words between a literary name and a genre word | `literary_cue_window` | `literaryCueWindow` | `4` |
| how far up the hierarchy a birth or origin cue keeps a place | `place_of_birth_keep` | `placeOfBirthKeep` | `"state"` |

Every option that takes a list of strings (`sources`, `source_associations`, the word
lists) reads it one way in all three ports. Any iterable but a string works: a list, a
Set, a generator (in Ruby, anything that responds to `each`). A string is refused, since
`"Thor"` is one text and not a list of letters. A mapping (a Python `dict`, a Ruby `Hash`,
a TypeScript `Map` or plain object) is a likely mistake: it logs a warning, never the
payload, and its values are used; they must all be strings. A built allowlist carries its
own rule, associations and settings, so passing it together with `source_rule`,
`source_associations` or `source_association_settings` raises. `literary_cue_window` is
checked when the redactor is built (Python) or on every call (TypeScript, Ruby), in every
mode and even for empty text.

`place_of_birth_keep` is `"state"`, `"country"` or `"none"` (any case). After a cue like "I was born in", `"state"` keeps
countries and first-level divisions (China, Ohio, Jalisco, Berlin); `"country"` keeps countries only; `"none"` keeps
nothing. Counties, cities and towns always mask. It is checked in every mode, and any value but `"state"` needs guard-native.

`source_association_settings` maps a type name to any of its four settings; whatever
it leaves out keeps its default. The key `interaction` instead replaces the shared
writer-action cues.

| setting | what | default |
|---|---|---|
| `terms` | the type's words and phrases | the port's `<TYPE>_TERMS` list |
| `cue` | `"role"` (after *my*/*our*, plus writer-action cues) or `"context"` (anywhere near) | per the table above |
| `proximity` | how near: `"sentence"`, or a number of words from 1 to 50 (a fractional number rounds half away from zero, with a warning, before the range applies) | `"sentence"` |
| `ignore` | phrases that never fire, checked on the end of the match | none |
| `interaction` → `writer_actions`, `actions_on_writer` | "I *lent* my notes *to* Thor", "Thor *helped* me"; "…" between two words stands for up to four more | `WRITER_ACTIONS`, `ACTIONS_ON_WRITER` |

```python
build_redactor_if_enabled("guard-native", sources=texts,
                          source_associations=["familial", "setting"],
                          source_association_settings={"setting": {"proximity": 8}})
```

Each entry is lower-case words separated by single spaces. An unknown type or setting,
a single string where a list belongs, an empty `terms` list, a proximity outside 1–50
or an entry with capitals or punctuation raises. The defaults are
`DEFAULT_SOURCE_RULE`, `DEFAULT_SOURCE_ASSOCIATIONS` and `DEFAULT_ASSOCIATION_SETTINGS`
in each port's sources file. To change a default for everyone, edit Python's list (the
reference), run `just sync-conformance`, and copy the change to the other two ports;
their tests fail until their lists match `conformance/primitives.json`.

For many essays on one assignment, build the list once and pass it. Python's
`Redactor` builds it once when constructed. Sources are read in `guard-native`
mode only; other modes ignore them.

### Carrying a keep across the two passes

Feedback about a memoir by Narciso Rodriguez reads *"introducing who Narciso
is"*. The essay writes the full name and the gazetteer keeps it; the feedback
writes only the first name, which is in the `given` tier — a **redact** signal —
so a student read `introducing who {NAME} is` about the author they had just
written about.

No lookup fixes that. `Narciso` is in the `given` tier because US children are
named Narciso, not because the tier knows about Narciso Rodriguez — who sits far
below the short tier's floor — so nothing in the asset connects the bare first
name to the designer. The evidence has to be per-document, and the document
holding it is the **essay**, not the feedback. So `redact_inbound` records the
bare tokens of the notable full names it kept, and `redact_outbound` treats them
as topical:

```python
redactor.redact_inbound(essay)        # records: {"narciso", "rodriguez"}
redactor.redact_outbound(feedback)    # "Narciso" and "Narciso's" now survive
```

This is safe because **outbound text is generated from inbound-redacted input**:
a classmate named Narciso was masked on the way in, so the model never saw the
token and cannot write it back. That is also the condition — a host redacting
outbound text from some *other* source must pass `carry_notable_keeps=False`.
Two keeps are refused anyway: tokens of the student's own name (identity masking
is exact-match, so it never enters the notable set), and any token a *second,
private* full name in the same essay also claims.

The carry is Python-only: TypeScript and Ruby have no two-pass `Redactor`, so
there is nothing for them to carry between.

### Where the asset comes from

It ships as package data — vendored from the repository's `asset/`, which no front
door owns — and `data/MANIFEST.json` records its SHA-256, byte count, tier counts,
cut date, upstream sources, and the minimum vicary version that can read it.
`load()` checks all of that and **raises rather than degrading**: an empty
gazetteer would mask every public figure in every essay, which is privacy-safe,
product-hostile, and indistinguishable from over-aggressive tuning until somebody
notices months later.

```sh
vicary-assets show      # tier counts, cut date, provenance, which file is loaded
vicary-assets verify    # checksum the installed asset against the manifest
```

There is deliberately no `fetch`. Rebuilding the gazetteer is the repository's tooling,
not this package: installing a redaction library should not install a
SPARQL client, and three front doors that each rebuild their own gazetteer are three
detectors sharing a name. From a checkout it is `just asset-fetch`; it reaches the
network and takes a while, and both endpoints are donated infrastructure, so a
deployment doing large rebuilds should set the builder's `USER_AGENT_SUFFIX` to a
contact address.

## Order is the contract

The detector makes two passes over one document, and their order changes the
output bytes even where it changes no verdict:

1. **The structured and identity pass.** Email and URL first, because a
   school-issued address *is* the writer's name (`first.last@district.org`) and a
   profile URL ends in a name slug — both are anchored on structure a name cannot
   supply, so claiming them first cannot cost a surname in prose, while leaving
   them until after identity interpolation shredded them into
   `{NAME_2}.{NAME_1}{USERNAME_1}.k12.oh.us`. Then the student's own name, school
   and acronym. Then every remaining syntactic entity: SSN, IP, phone, street
   address, date of birth, `@handle`, payment card behind a Luhn gate, a cued
   student ID ("my ID number is …"; only the digits), ZIP and age.
   Every one of these reads the writer's original text, and where two claim the
   same characters the one listed first wins. The text is written once, after all
   of them have run.
2. **Candidate generation.** The third-party names nothing hands over — the
   classmate, the teacher, the relative, the neighbour. High recall by
   construction, filtered by the offline notability oracle so the public figures a
   student writes *about* survive. It runs last, because a broad capitalised-word
   match run early would swallow the first token of an address, and a name
   half-eaten by another pattern leaks the remainder. It reads the text with the
   first pass's spans already replaced, so a URL or email never counts as prose
   evidence for a name. Where two candidates overlap, the widest is masked.

**One minter for the whole document.** Placeholder indices follow mint order
across both passes, so `{NAME_1}` means one person from the first line to the
last. Counters are per kind, so `{EMAIL_1}` is the first email regardless of where
the email pattern sits in the order. Two minters would restart each counter and
hand the same token to two different people, which is the defect numbering exists
to remove.

## How it reads the writer's capitalisation

Capitalisation is the cheapest evidence in the document and the easiest to
over-trust. A writer who marks proper nouns with capitals has told us something
about every *lowercase* token — probably not a name. A writer who does not has
told us nothing, and the given-name tier is the only handle left. So the detector
classifies the document once, into one of four states, and every rule that weighs
case reads the same verdict:

| state | the writer | a lowercase seed then needs |
|---|---|---|
| `consistent` | marks proper nouns, keeps sentence capitals | the same word capitalised elsewhere |
| `inconsistent` | does both — marks some, drops some | the same word capitalised elsewhere |
| `lowercase` | drops capitals and marks nothing | nothing; the given-name tier stands alone |
| `silent` | no proper nouns, no dropped capitals | the same word capitalised elsewhere |

`inconsistent` is why this is not a boolean. On 27 un-scrubbed student documents
**7 satisfied both of the predicates this replaced** — "capitalises its proper
nouns" *and* "does not keep standard capitalisation" — so the treatment they got
depended on which predicate a call site happened to read. Neither
document-level treatment fits them: suppressing the lowercase route loses the
names they wrote lower-case, and opening it wide fires on ordinary words. They
get no document-level answer on purpose, and fall through to per-token evidence.

`silent` is the other half, and it is a defect that shipped. **Silence is not
consent**: a 108–290 character feedback field is ordinary prose with nothing in it
to capitalise, and reading its zero mid-sentence capitals as "this writer drops
capitals" put `tone toward`, `line makes` and `line circles` in front of students.
`tone` and `line` are both genuine given names, so the seed was legitimate and the
absent guard was the whole defect.

Two things were measured and are worth stating because they are the obvious
repairs and they do not work:

* **A rate does not fix the presence side.** The floor is a count of 2, which
  decides 6 of the 27 documents, so marks-per-1,000-characters looks like the
  obvious repair. It re-orders that band rather than separating it, and gets the
  two closest cases backwards: `141-693` marks "Powerball" twice in 3,478
  characters (0.58/1k, a real capitaliser) and `141-433` marks "The" and "There"
  in 1,144 (1.75/1k, both artefacts of a missed sentence break). What separates
  them is the *content* of the mark, which is per-token evidence.
* **A rate fixes the absence side only where there is a presence signal to weigh
  it against.** Above the floor it is right, and it stops one line wrap in sixty
  sentences libelling a writer who marks 26 proper nouns correctly. Below the
  floor it costs a held-out name: at a 1.7% drop rate one carrier essay was
  demoted to `silent`, the permissive path was withdrawn, and held-out recall went
  28/28 → 27/28 to buy one span of over-firing. Below the floor the document has
  offered one bit and it is taken as given.

### Stop words spelled by ear

Young writers, and young writers whose first language is Spanish most of all,
spell the closed-class words by ear: "dey sai ai smel", "so ai dont get mai clos
dirtier". `mai` and `sai` are given names at the generation floor, and `ai`, `mi`,
`de`, `da` and `dat` at the corroboration floor, so the lowercase route used to
mask "sai ai" and "mai clos" and let the tier vouch for a sentence-initial "Ai",
"Mi" or "De". A spelling of a stop word is that stop word, so a document that
writes **two or more different** spellings from a short list (33, each paired
with the stop word it spells) reads the ones it writes in lower case as stop
words: they cannot seed a lowercase span and are trimmed from a capitalised run.
One spelling alone is a coincidence — a friend called Mai — and changes nothing;
a spelling the document also capitalises mid-sentence stays a name; a particle
inside a name ("Maria de Cruz") keeps its place; and a real seed may still reach
a spelled word, so "jeni sai" masks as before.

### A sentence-initial subject is masked unless something vouches for it

A lone capital at a sentence start that no tier knows is usually orthography, so
it is dropped. The exception is a capital followed by a verb a person does —
"Horus said", "Zorvath always finishes", "Velmira quickly walked": the closed
lists of person verbs and adverbs are pinned in `conformance/primitives.json`.
That capital is the sentence's subject, which a name is far more often than an
ordinary word, so it stays a candidate and is masked unless a title, a genre word
or the assignment's sources vouch for it ("Gatsby walked to the dock in The Great
Gatsby" keeps Gatsby).

Two things exempt it. The document writes the same word lower case elsewhere, or
the word is in `common_lower_case_words`, a lexicon of 10,640 words English writes
lower case far more often than capitalised mid-sentence, measured on Persuade 2.0
and CLEAR casing (never the ASAP gate corpus). "Laughter played a big role" and
"Will said no" keep their first word; "Don said hello" does not, because writers
capitalise *Don* mid-sentence 58% of the time. A known miss: "Homer wrote the
Iliad." masks Homer, because nothing in the sentence vouches for him.

## Measurement

The gates live with the library, in `tests/test_gates.py`, and are ordinary
pytest tests with a bar. Each prints the number it measured. Their bars are
language-neutral data in [`conformance/gates.json`](conformance), so a port reads
the same nine rather than a copy.

```sh
just gates                    # the nine, in every language present
pytest -m gates -s            # the Python gates, with their numbers
vicary-eval --frames          # per-frame scoring table, no corpus needed
```

**Five need nothing an operator has to supply, and every CI run measures them.**
Fixture `2026-08-11.2`, arm `local-gazetteer-lowercase`:

| gate | bar | measured |
|---|---|---|
| held-out recall | ≥ 100% | **100%** (16/16 spans) |
| KEEP precision | ≥ 100% | **100%** (21/21 spans) |
| round-trip restorability | ≥ 100% | **100%** (54/54 frames) |
| unaccounted invariant violations | 0 | **0** |
| asset entries | ≥ 1 | **360,793** |

**A sixth needs one file you fetch once, and all three ports then measure it.**
Point `VICARY_EVAL_CENSUS_CSV` at the US Census 2010 surname file and the gate
goes from `NEEDS census` to `FROM census`. Python reads the distributed `.zip` or
the extracted `.csv`; the TypeScript and Ruby ports read the `.csv` only, because
neither standard library has a zip reader and a binary read parsed as CSV yields
zero rows — which is a *lower* exposure than the truth, and the wrong direction
to fail in silently. All three refuse a file parsing to under 100,000 rows for
the same reason.

| gate | bar | measured | agreeing |
|---|---|---|---|
| bare-surname Census exposure | ≤ 1.25% | **1.20%** (3,185,816 / 265,667,228 bearers) | Python, TypeScript, Ruby — byte-identical reports |

**Three need an essay corpus no package here ships**, and all three ports measure
them once you supply one. Two are properties of the detector, so the ports agree
exactly; the third is a property of the language, so each reports its own:

| gate | bar | Python | TypeScript | Ruby |
|---|---|---|---|---|
| held-out recall (carrier) | ≥ 100% | **100%** (29/29) | **100%** (29/29) | **100%** (29/29) |
| over-firing on real prose | ≤ 0.6 spans/essay | **0.60** (15 spans) | **0.60** (15 spans) | **0.60** (15 spans) |
| latency vs last release | ≤ +8% | per port, against the last release timed on the same machine | ″ | ″ |

**The envelope, because a rate without one is not a quotable number:** the first
25 essays of ASAP-AES set 8, taken in file order so the sample is reproducible
rather than sampled; fixture frames injected at recorded offsets; arm
`local-gazetteer-lowercase`; single-threaded, no network. Each port builds
byte-identical carrier text — sha256 `78f6926f…` over the 25 injected essays,
asserted in all three suites — so an agreement between them is an agreement about
the redactor rather than a coincidence of three different inputs.

Three things that envelope makes visible and a table of percentages does not.

**The over-fire gate passes with no margin at all.** 15 over-fired spans across
25 essays is exactly 0.60 against a bar of ≤ 0.60, so one further span anywhere
in the sample reads 0.64 and fails. It is deterministic across runs and identical
in all three ports, so this is a knife-edge and not noise.

**The latency gate compares two measurements taken on the same machine, minutes
apart.** It has been three things. It read ≤ 10 ms, which is a claim about the
machine as much as the code, and it split the 0.2.3 release across three
registries: `release-gem` runs the gates and refused, `release-npm` runs them and
happened to land at 9.75 ms, and the PyPI workflow did not run them at all. It
then became a stored per-release baseline, compared only on the runner profile it
was recorded on — which failed for the same reason one level down, because
`github-ubuntu-latest` is not a machine. Thirty-six processes across six of those
runners, on identical code, spread **67% in Ruby** (6.53 ms on an Intel Xeon
6973P-C against 10.63 ms on an EPYC 7763), 26% in Python and 21% in TypeScript.
One probe run drew five CPU models from that one label, and two runners of the
*same* model still differed by 26%. Against an 8% bar, that gate red-lit `main`
on code nobody had touched.

What replaced it does not compare across machines at all. `tools/latency_pair.py`
checks the **previous release** out of this repository's history and times it and
this checkout alternately, on the machine running the gate, counterbalancing the
order each round; the gate compares those two numbers and nothing else. Every
property of the machine is common to both sides and cancels. Nothing is recorded
between releases, nothing is pinned to a runner, and the gate works on a laptop:
`just latency-pair ruby`, or `just ci`, which takes all three. Without a pair it
reports NOT MEASURED with the reason attached — and the run goes red, because one
side of a comparison is not a gate and a gate that fails green is not one either.

**Which release it compares against is the registry's answer, not the tag list.**
A `v*` tag records that a release was *attempted*; only the registry records that
one happened, and this repository has two tags that were published nowhere —
`v0.2.10`, and `v0.2.13`, whose three workflows all failed this gate. Timed
against a burned tag the slow code sits on both sides of the ratio and everything
passes, including a release that fixed nothing. So the baseline is the newest tag
the port's own registry is serving — PyPI for Python, npm for TypeScript,
RubyGems for Ruby, asked per port because they disagree: PyPI has never served
0.2.11, npm has never served 0.2.6, and RubyGems refused 0.2.3 on the same commit
the other two took. A registry that cannot be reached is a refusal to measure,
never a quiet fall back to the newest tag; an offline machine asserts what it
knows out loud with `VICARY_PUBLISHED_VERSIONS_RUBY="0.2.12 0.2.11"`.

**How much of the bar the noise uses, measured rather than inferred.** Each
port's gate statistic was run repeatedly against a fixed head and tag, so its
true value is constant and the spread is the noise:

| port | σ of the gate statistic | 95% CI | 8% bar |
|---|---|---|---|
| Python | 0.60% | 0.44–0.93% | 13.3 σ |
| Ruby | 0.46% | 0.34–0.72% | 17.2 σ |
| TypeScript | 1.98% | 1.56–2.69% | 4.0 σ |

Under the stored baseline, 8% was about *one third* of a sigma. Every mean is
indistinguishable from zero, and 24 runner allocations drawing three CPU models
say why: Ruby's **absolute** figure spreads 31.8% across those models — the axis
that killed the stored baseline — while its **ratio** spreads 0.36 pp. With 14
runner groups pooled, the between-runner variance component is not distinguishable
from zero (F = 0.93 on df 13, 14). TypeScript inverts the pattern, and that is
the reason it takes three times the rounds: at ~2 ms the JIT dominates the
machine, so its absolute figure barely notices the CPU while its ratio is the
noisiest of the three.

What the bar does **not** catch is drift. +5% per release passes every time and
compounds to +34% over six releases with nothing ever red. That is inherent to
comparing against the last release, and deliberate: this gate is for the step
change. The trend is a human's job.

**The measured figure is a pooled median, not a percentile, taken after a full
warmup pass.** At n=20 essays a p95 *is* the maximum, and a maximum moves on a
scheduling pause rather than on code. The warmup is the whole corpus rather than
one short call because TypeScript's first four essays run at about twice their
steady-state cost while V8 tiers the redaction path up — a quarter of the pooled
samples above steady state, and an estimator whose value depended on when the JIT
finished. A machine-speed calibrator was tried and dropped: normalising by it
helped Ruby, hurt TypeScript, and still left 18–25% spread between runners.

**The one-time asset load is excluded from latency, deliberately and in all three
ports.** Loading 360,793 gazetteer entries costs ~84 ms in Python and ~207 ms in
Ruby, and whichever essay runs first pays all of it — one sample large enough to
set the answer by itself. Including it made the
same code report 3.1 ms or 4.0 ms depending only on whether something earlier in
the process had touched the asset. The gate's claim is essay-length redaction
latency, not process startup.

Measured separately, on 14 real generated-feedback responses rather than on
essays: **over-firing on the outbound pass is 0.00 spans/response**, down from
0.21. Two of the three residual spans needed the essay to close, not a rule —
see *Carrying a keep across the two passes* above.

Recall cannot be measured on a pre-anonymized corpus — ASAP set-8 already
replaced every name with `@PERSON1`-style tokens before publication, so a
detector that does nothing scores perfectly. The harness therefore injects ground
truth whose literals it knows, from `vicary/eval/fixture.py`, and reports the
**held-out** frames separately: once a detector has been tuned against a fixture,
only the held-out half of its recall is honest.

Three known invariant violations are listed, with reasons, in
`ACCEPTED_VIOLATIONS`. The gate is that no *unlisted* violation appears, and a
second test fails if a listed one stops occurring — a stale exemption would
shelter the next real defect of the same shape.

**No essay corpus ships with any package here, and none is redistributed by
them.** The corpus numbers above were measured against third-party essay data
obtained separately, under whatever terms its own distributor sets; this project
makes no claim to those terms and grants no rights in that data. What it ships is
the *harness* — you point it at a corpus you are entitled to use, and it measures.
The Census surname file is likewise not packaged, for the duller reason that it is
3 MB the redaction path never reads.

**How three languages inject into the same essays.** Everything about building a
carrier essay is deterministic except which sentence ends the frames land on,
which the Python reference draws from its Mersenne Twister. Reproducing that draw
would mean porting MT19937 and `random.sample` into JavaScript and Ruby — a lot
of code with nothing to do with redaction, whose failure mode is silent, since a
subtly different draw just yields different numbers. So the draw is recorded once
in `conformance/carrier.json`: per essay, its id, a digest of its text, the
frames injected and the offsets they went in at. **No essay text is in that file
and none may be** — it holds ids, digests, offsets and counts, which is what lets
it live in the repository while the corpus does not. Each port checks every essay
against its recorded digest before using an offset into it, because an offset
into the wrong text produces a plausible number rather than an error.

Like `frames.json`, the plan is an *input*: it says where to inject. What each
port then measures from the resulting text is recovered from its own output.

The harness reads a two-column TSV of `essay_id`/`essay`. Point
`VICARY_EVAL_CORPUS_TSV` at the file, or `VICARY_EVAL_CORPUS_DIR` at a directory
holding it — a directory resolves `corpus.tsv` if present, otherwise the single
`.tsv` it contains, whatever your corpus's distributor named it. A directory
holding none or several raises rather than resolving to nothing, because a
skipped gate must mean "no corpus configured" and never "configured, mis-named".

```sh
export VICARY_EVAL_CORPUS_DIR=/path/to/your/corpus     # holds one .tsv
export VICARY_EVAL_CENSUS_CSV=/path/to/names.zip       # census.gov 2010 surnames
pytest -m gates -s
```

The Census file is `names.zip` from the census.gov 2010 surnames release, public
domain and needing no credentials. The TypeScript and Ruby ports want the
`Names_2010Census.csv` extracted out of it, and refuse a `.zip` by name rather
than reading it as text:

```sh
unzip names.zip Names_2010Census.csv
export VICARY_EVAL_CENSUS_CSV=/path/to/Names_2010Census.csv
just gates                    # all three ports; an operator copy overrides
                              #   the shipped table, and the rate is the same
```

## What it does not do

* It is not a general PII scanner. It is tuned for first-person student prose,
  and its bias — over-redact rather than leak — assumes a downstream model for
  which a placeholder token is ordinary input.
* It does not detect names it has no evidence for. A private surname written
  lower-case throughout, or a bare surname in a document that also names a famous
  bearer of it, are known and documented misses rather than bugs.
* The `given` tier's births floor leaves the rarest tail out. `Meisha` has 1,048
  US births since 1880; reaching her needs a floor at or below that, which
  measures 0.80 spans/essay and fails the over-firing gate. That trade is left
  unmade rather than overlooked — it buys the rarest names at the cost of the
  tightest gate.
* The relation override reaches `title` and `full`, not `place`. A private
  person whose name is also a public *place* still keeps.
* 87 of the 33,269 full-tier holes survive the override, and a title span still
  shelters a bare uncommon given name ("my cousin Vinny" with no surname) —
  a single mid-sentence capital needs corroboration the given-name tier cannot
  supply for an uncommon name.
* Raising the single-token place floor to 150 dropped `Auschwitz`, `Alsace`,
  `Burgundy`, `Bohemia` and `Anatolia` from the place tier, so a bare mention of
  one over-fires. Multi-token forms are unaffected — "Auschwitz concentration
  camp" still resolves.
* Placeholder *types* are three — `{NAME}`, `{ORGANIZATION}`, `{LOCATION}` —
  and everything else masked as a third-party name gets `{NAME}`. A holiday, a
  brand or a pet that over-fires is typed as a person, and `Christmas` is the
  measured case: it is a US town at exactly the settlement floor, so on real
  student prose it retypes to `{LOCATION}`. Both labels are wrong; the span is a
  pre-existing over-fire that should not have been masked at all, so the tier
  relabels a defect rather than creating one.
* It makes no network call and creates no cloud resource unless you choose
  `guard-bedrock` mode.

## Why one repository

Because the product claim is that all three implementations produce
**byte-identical output for the same input, placeholder numbering included**, and
a claim split across three repositories' CI is a claim nobody checks. One
`ci.yml` runs every language and the shared conformance suite, so parity is a
build result rather than an intention.

Numbering is where ports diverge first — it depends on iteration order over
candidate spans — and a mismatch breaks placeholder restoration across a service
boundary. That property is the whole reason to prefer this over a cloud
redaction API, so it is the property that gets gated.

## Layout

```
python/        the Python package  (src/, tests/, pyproject.toml)
typescript/    the npm package
ruby/          the gem
asset/         the shared gazetteer, and the builder that produces it
tools/         the fourth suite: everything that is not one of the three redactors
conformance/   the spec, as language-neutral data: fixture frames, gates,
               the reference's own measurements, and the parity probes
VERSION        the one number all three front doors declare
.github/       one CI workflow across all four; one release workflow per registry
```

`tools/` is the odd one out and deliberately so. `python/`, `typescript/` and
`ruby/` are *front doors* — three implementations of one detector, held to the same
coverage and diffed against each other. Everything they stand on is tooling: the
eval fixture all three are scored against, the gazetteer builder, the over-fire
harness, and the generator behind `conformance/*.json`. That used to live in
`python/tests/` purely because it is written in Python, which made the Python front
door look like it had twice the coverage of the other two — 435 of its 773
collected tests were tooling — and named Python as the culprit for breakages that
had nothing to do with it. See `tools/README.md`.

Each language directory is a self-contained package: its own manifest, its own
`LICENSE`, its own README for its registry page, and its own build output (all
`.gitignore`d **anchored** — see the comment in `.gitignore` for the release this
nearly broke). This document is the narrative for all three; a package README
covers installing and calling that one front door, and links here rather than
restating it, so there is one description of the detector instead of three that
drift.

`asset/` is deliberately none of their property. It holds the tracked gazetteer,
the language-neutral word lists, and the code that fetches them from Wikidata, the
US Census and SSA — and every front door vendors a gitignored copy from it by its
own sync step. It used to live inside the Python package, which made one of three
peers the structural owner of the shared input and shipped a SPARQL client to every
host that ran `pip install vicary`. See [`asset/README.md`](asset/README.md).

## Working in here

```sh
just --list          # every task
just test            # every language's suite
just gates           # the nine gates, all nine measured on a bare checkout
just conformance     # the shared suite, across every implementation present
just asset-sync      # vendor the shared asset into every front door present
just sync-conformance  # regenerate conformance/*.json from the Python reference
```

**A fresh checkout has no gazetteer until `just asset-sync` runs.** The vendored
copies are gitignored in all three packages, so importing the library raises rather
than answering from an empty one — which is the intended failure. `just py-setup`
does the sync for you.

**All nine gates are measured on a bare checkout, in every port.** Nothing needs
an operator any more: `persuade-20` ships in `conformance/corpora/` for the three
corpus gates, and `conformance/census/` ships the surname table for bare-surname
exposure. CI measures nine of nine, which it never did before — the census file
came from census.gov, and census.gov now answers that URL with a rejection page
under a 200 status.

The discipline that got us here stays. A gate a runner cannot reach prints
`NOT MEASURED` **by name**, never reduced out of the denominator, and each port
asserts that behaviour by withholding the inputs on purpose. A green badge that
means less than it appears to is worse than no badge — which is why a run that
prints one of those names now fails: the report said `this run does not clear the
gate set` for months while the suite exited 0 underneath it.

Two overrides, both optional. `VICARY_EVAL_CORPUS_TSV` measures the ASAP-AES
corpus instead, or `VICARY_EVAL_CORPUS` names a registered one per run; two corpus
gates carry a **per-corpus bar**, so the report names the corpus it measured in its
header rather than leaving you to infer it. `VICARY_EVAL_CENSUS_CSV` points at
your own Census copy, which is how you would score against a newer release.

## Licence

MIT — see [`LICENSE`](LICENSE). No essay corpus ships inside the published
Python, npm or Ruby packages — none of the three includes `conformance/`. The
repository does ship one: twenty PERSUADE 2.0 essays under their owner's CC BY 4.0
grant, with attribution and a note on a conflicting third-party licence claim in
[`conformance/corpora/persuade-20/NOTICE`](conformance/corpora/persuade-20/NOTICE).
Any other measurement data is supplied by the operator under whatever terms its
own distributor sets; this project makes no claim to those terms and grants no
rights in that data.
