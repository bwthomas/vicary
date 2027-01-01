# Changelog

## Unreleased

### People whose surname is a landmark word

- "Priya Park", "Mr. Lake" and "Minjun Park" are now masked, in all three ports. Before, any capitalised name ending in a landmark word was kept as a place. Kept: places on the bundled lists, a name in a place's position ("drove to Jackson Lake"), and a word that US places are often named with right before the landmark ("Memorial Park", "Yellowstone Park").
- `words_before_a_landmark`, a twelfth word list a host can extend or replace through `lists`: 10,923 words that at least two US places put right before a landmark word, measured from GeoNames (geonames.org, CC BY 4.0).
- The cost: a place no list has can now be masked when nothing around it says it is a place. "I love Zilker Park" is masked and "We went to Zilker Park" is not. A first name that is also a word places are named with ("Min Park", "Sun Park") stays readable unless the sentence says it is a person ("Min Park told me"). Of 32,814 real essays, 6 gained a mask, all on misspelled places ("Niagra Falls").

### One answer per essay for a famous name

- A famous name that one sentence masks is now masked at every mention, in all three ports. Before, "The best thinker was Albert Einstein. I like Albert Einstein." masked only the second, so the first still named the person.
- "Albert Einstein's" counts as the same name. Once the full name is masked, its surname alone ("Parks" after "Rosa Parks") is masked too.
- Still missed: a name broken across two lines or typed with two spaces, and a name with a title or heading word in front ("Professor Albert Einstein"), which counts as a different name.
- A famous name the essay introduces as public once ("a research paper on Albert Einstein") is still kept at every mention.
- The cost: of 28,570 real essays read without their sources, 48 change, nearly all a public figure now masked throughout. On 4,000 held-out names, as typed and in lowercase, no miss is new.

### People whose surname is an everyday word

- "Emma Young", "Mr. Long" and "Emma's friend Zorvath Day" are now masked whole, in all three ports. Before, the first name was masked and the surname stayed: "{NAME} Young". 41 words count as surnames here, such as Young, Long, Day, May, Small, Best and Good.
- How much it takes depends on the word. Young, Long or Best joins any name before it. A place or date word (Day, May, House, High) joins a name from the first-name list, or a name the sentence already gives away, by itself or by what follows ("Zorvath Day told me"). "Pajama Day was fun" stays. Do, He, Her and other small words join only a first name on the list.
- A famous name or a town keeps its ending readable: "Lincoln High", "Robinson August".
- A sentence end, a date and "He's" end the name before the word: "my Coach. Long days", "the Dr. He was nice", "Maple Dr. Back then", "Sarah March 3". So "Dr. Will" and other small words alone after "Dr." stay readable; "Dr. Will Smith" is masked whole.
- Of 800 made-up names per row, drawn by how common the surname is, the surname stayed readable in 85 after a listed first name (was 800), 206 after an unlisted one (was 800) and 108 after a title (was 755). Most of the rest are words left out on purpose because they are rarely surnames in essays, such as New and Christmas.
- The cost: of 32,814 real essays, 65 change. Most lose a stray surname, and "{NAME} High School" can become "{NAME} School". On 20,580 held-out identifiers, misses as typed go from 595 to 579 and none is new.
- Still missed: surnames in all capitals beside a mixed-case first name, and lowercase "emma young".

## 0.6.0 — 2026-12-28

### Identifiers and names masked by the words around them, in any case

`guard-native` misses far fewer identifiers, most of all in text typed without capitals. The same rules run in Python, Ruby and TypeScript, pinned by shared conformance data.

Missed identifiers on a held-out set written by an author who had not seen the redactor: 1,540 identifiers injected into ASAP essays, 140 of each kind, the same cases for both versions, no candidate source.

| identifier | 0.5.1, as typed | 0.6.0, as typed | 0.5.1, lowercase | 0.6.0, lowercase |
|---|---|---|---|---|
| another student or teacher | 11 | 6 | 70 | 14 |
| family member | 15 | 5 | 89 | 17 |
| address | 34 | 3 | 108 | 23 |
| student ID | 107 | 0 | 107 | 0 |
| date of birth | 70 | 0 | 70 | 0 |
| place of birth | 19 | 18 | 94 | 65 |
| mother's maiden name | 26 | 18 | 118 | 83 |
| writer's name, SSN, email, phone | 0 | 0 | 0 | 0 |
| **all 1,540** | **282** | **50** | **656** | **202** |

- No case that 0.5.1 masked is missed by 0.6.0.
- **The cost:** on 3,064 untouched ASAP essays, masks per essay go from 0.696 to 0.718 as typed and from 4.02 to 4.12 lowercased. 72 essays (2.3%) as typed and 222 (7.2%) lowercased get a different number of distinct masks.
- **Caveat:** the ZIP code rule was checked against this set, so the set is not independent evidence for ZIP codes.
- **Cues that mask a name:** "his name is", "emergency contact:", maiden-name wording, salutations, kin, roles and first-person contact ("I called ..."). A cue outranks the famous-name list; the same name without one still stays.
- **Lists and inverted names:** once one name in a list of three or more people masks, the rest do, and so do both halves of "Surname, Given".
- **Famous names in the writer's own life:** a famous name in a sentence about the writer's family or school day masks, unless the text shows the name is public ("I read", "I visited", a year, a citation).
- **Addresses, birthplaces, IDs, dates:** lowercase street addresses and their cities, places of birth, unlabelled student IDs, dates of birth whose cue comes after the date, and ZIP codes the words around them identify. Counts such as "12000 people" stay.

### New options

- `full_name_min_sitelinks` (`fullNameMinSitelinks` in TypeScript): 10, 20, 50, 100 or 200. Higher keeps fewer famous full names. The default, 10, is the list as it was, and never opens the new `fame.txt.gz` asset.
- `words_beside_a_name`, an eleventh word list a host can extend or replace through `lists`: greetings, school subjects, holidays and role words that stay when the name beside them masks.
- `render_adlib` (`renderAdlib`) takes `lists` in every port, read as the redactor's is; called on its own it used to ignore `VICARY_LISTS` and could invent a swapped stop word. Through a redactor, output is unchanged.

### Stricter and clearer

- `maskLocal` and `LocalNameClassifier` refuse a misspelt type or mode, as `redact` does. A call that passed one silently before now raises.
- **The Guardrail masks them too.** `PII_ENTITIES` adds INTERNATIONAL_BANK_ACCOUNT_NUMBER and VEHICLE_IDENTIFICATION_NUMBER, so `guard-bedrock` no longer lets through what `guard-native` masks. An existing Guardrail picks them up only when `python -m vicary.bedrock.guardrail` is re-run with `--apply` (and `--publish` for a new version).
- **Parse errors name where the string came from.** A malformed or repeated entry in a call-site `categories` string says `categories`; only one read from the environment says `VICARY_CATEGORIES`.
- **Python** builds each swapped list set under its own lock, as Ruby does. A first build of one set (a ~7 MB gazetteer copy) used to hold the module lock, so every other set's lookup in the process waited on it. The bundled-list path takes no lock either way.
- Python re-reads the `VICARY_LISTS` file only when its time or size changes, as Ruby and TypeScript do.

### Speed

Within the 8% limit against 0.5.1 in every port, paired on one machine; continuous integration read -0.1% and +3.3% for Python, +2.0% and +3.0% for Ruby, -0.3% and +4.1% for TypeScript.

### Known gaps

- "Love music" at the start of a sentence still masks, "ID A1029384" is not masked, and "akron is where i was born" is sometimes missed.

### `vicary-gliner` is in the repository, not in this release

`python/plugins/gliner` holds an opt-in name detector for the `candidate_source` hook. None of the three published packages contains it, and it is not on PyPI.

## 0.5.1 — 2026-12-18

### PyPI catches up with 0.5.0

**0.5.0 published to RubyGems and npm and failed at PyPI.** The release wheel's smoke check summed the entries of every word list in the manifest (17,905), while `_STOP_WORDS` is built from the two stop-word lists alone (845). Since the place and common-word lists began declaring entries, the two could not match. The check now counts only the `stop_words_*` lists. The code is identical to 0.5.0; this release exists so all three registries carry the same version.

## 0.5.0 — 2026-12-18

### Source checks: graded clues, a pruned word list, first person in any case

A source-association type's term in the name's sentence now counts as evidence instead of deciding alone: 2 when the sentence has a first-person word (read in any case), 1 when it does not, and a name masks once its essay's clues reach 2. Terms match with -s, -es, -ed, -d or -ing. Eleven terms that masked more source names than classmates they saved (job, test, crew, birthday, friends, teachers, friend, games, shift, wife, teacher) are in each type's default `ignore`. A role cue beside the name still reads them. All three ports.

Measured with all six types on, over 700 ASAP 2.0 essays, each with one of 89 held-out classmate sentences injected under a source person's first name. The prune list was fit on the even-index essays and 40 separate dev sentences.

| arm | classmate leaked | source mentions masked | "Venus" masked | masks per essay | literary masked |
|---|---|---|---|---|---|
| before: a term decides alone | 121 / 700 | 577 / 5,600 | 107 | 1.79 | 18 / 45 |
| graded, first person as written | 155 / 700 | 456 / 5,600 | 5 | 1.62 | 17 / 45 |
| **graded, first person in any case (shipped)** | **142 / 700** | **456 / 5,600** | **5** | **1.62** | **17 / 45** |
| floor: mask every source name | 62 / 700 | 2,520 / 5,600 | 923 | 4.58 | 32 / 45 |

- **The trade:** 21 more classmate leaks for 121 fewer source mentions masked, 102 of them "Venus". With no type on (the default), 220 leak and 449 are masked.
- **Real pairs:** 126 of 828 real (essay, name) pairs are fully masked in every arm, the same as with no type on.
- **The floor:** 62 leaks remain even when every source name is masked. Those come from names the source check never decides.
- **Over-fire gates:** set-8 0.609 (gate 0.61) and persuade-20 6.90 (gate 7.4) pass. Those corpora carry no sources, so the clue path never runs on them.
- **Caveat:** one seed, no interval. The "before" row was measured on the main of 2026-12-18 before a4c75c0, the others after.
- **Where the figures come from:** `tools/source_metrics.py` (new) produces this table, the README's source-association table and the base rate below; its header names each input and the unit each figure counts. It reproduces the README table's counts exactly.
- **Base rate, units corrected:** 0.4.0's "1,711 real mentions of source names" is a stratified sample of 1,711 of the 60,276 mentions of a source first name in ASAP 2.0's 24,728 essays (40 random and 40 first-person per prompt and name). Its 0.7% bound is per essay that names a source first name (9,727 essays), derived from 0 classmates in the 739 first-person mentions (rule of three: 0.41% per first-person mention).
- **A name that is a common lower-case word** ("may", "will", "hope") ties only when capitalised mid-sentence, as since 0.4.0; five conformance rows now pin it in all three ports.

### Whitespace: one class in all three ports

Every port now reads whitespace as the Unicode White_Space property (25 characters, listed in `conformance/whitespace.json`) and nothing else. U+001C-001F and U+FEFF are not whitespace in any port.

- **Ruby** treated only ASCII as whitespace, so `works.\u00a0 Despite its flaws` masked `Despite` there and nowhere else. On 450 ASAP 2.0 essays the three ports now agree on all 450 (Ruby differed on 4); Python and TypeScript output is byte-identical to before on those essays.
- **Python** no longer counts U+001C-001F as whitespace; **TypeScript** no longer counts U+FEFF, and now counts U+0085 (NEL), as Python always did.
- Scope: `\s`, `\S`, `strip` and `split` over essay text, names and list files. Environment-variable and config strips, the source-association gap class (ASCII by design) and the eval harnesses are unchanged.

### Adlib: opt-in peer stand-ins for masked gods, heroes and characters

A masked literary name (Thor, Krishna, Rama) can now draw a stand-in of its own kind and sex from a new `peers` pool, a "peer" draw purpose, instead of a classmate's given name. Off by default: with the option unset, output is byte-identical to before.

- **New option**, `adlib_peers` (Python `Redactor` and `build_redactor_if_enabled`, Ruby `redact`), `adlibPeers` (TypeScript `redact`), and `peers` on `invent` and `render_adlib` in all three ports. An essay that names the whole group falls back to the given-name pool.
- **Why opt-in.** Peers did not help downstream scoring in a local-model test (17 literature essays, 5 reads each at temperature 0.6, Qwen3.6-35B-A3B, bootstrap 95% over essays, not production's models or prompts). Peer minus classmate-name stand-in on "ideas" (1-6): -0.14 [-0.32, +0.04] with no note (earlier run 12-17: -0.08 [-0.18, +0.02]); -0.56 [-1.02, -0.14] with a note (12-17: -0.53 [-0.82, -0.25]). With the note and errors counted: +1.93 [+0.89, +2.91], coherence -0.33 [-0.69, +0.01].
- Six `peer:*` invent frames in `conformance/adlib.json` carry `"peers": true`; no existing frame changed.

### IBANs and VINs, and stricter category settings

- **New detectors, all three ports.** IBANs (ISO 13616 country length plus mod-97, plain or in groups of four, upper case) mask as `INTERNATIONAL_BANK_ACCOUNT_NUMBER` under `finance`; VINs (17 characters, no I, O or Q, check digit at position 9, at least one letter and one digit) mask as `VEHICLE_IDENTIFICATION_NUMBER` under a new `vehicle` category. A code that fails its checksum is left alone. Both are skippable and keepable like any type. On the 12,976 ASAP-AES training essays (723 in set 8) neither fires.
- **Category settings are stricter.** A mode is read case-insensitively (`contact=SKIP`); a key given twice and a setting that is not a mapping or string are refused; an unknown name lists the valid categories and types.
- **Refusal messages name the mode asked for.** A `stub` redactor refused for categories, lists or a candidate source says `stub`, not `guard-bedrock`.

### Source associations: sentence ends, gap words and capitalised mentions

Behaviour change in all three ports, pinned by new `source_allowlist` conformance cases.

- **Sentence ends.** The period of Mr, Mrs, Ms, Mx, Dr, Prof, St, Jr, Sr, vs, etc, e.g and i.e, and a decimal point ("3.5"), no longer end a sentence, so a relation before "Dr." still reaches the name after it. Case is folded by two-case classes, not a regex flag, so the ports agree.
- **Newline.** A newline ends a sentence, and now also stops the filler words between a relation and its name ("I lent it" / "to Thor" is two lines, not one relation).
- **Gap words.** A hyphen or an apostrophe joins a filler word ("my well-made pens", "teacher's pens"). The 70-character look-back drops a word its cut split ("awe" no longer reads as "we").
- **Only capitalised mentions tie.** A source name's mention ties it to the writer only with its first letter upper case ("thor" does not). The mention is built letter by letter, which also fixes a cross-port split: Python and Ruby's case-insensitive match read the Kelvin sign as "K", TypeScript's did not; none do now. The sentence is sliced as written and lower-cased after, so "İ" (two characters lower-cased) no longer shifts a word window.

### String lists, rounding and UTF-8 refusal: one contract in all three ports

- Every list-of-strings option (`sources`, `source_associations`, word lists) reads one way in all three ports: any iterable but a string is accepted (Ruby: anything that responds to `each`), a string is refused, and a mapping (`dict`, `Hash`, `Map`, plain object) logs a warning that never prints the payload and uses its values, which must all be strings. `conformance/primitives.json` carries the rows in `string_lists`; TypeScript's and Ruby's helpers mirror Python's `_items.py`.
- `Redactor` and `redact` take `sources` as a list of texts or a built `SourceAllowlist`; `source_rule`, `source_associations` and `source_association_settings` default to `None`, and passing any of them beside a built allowlist raises in all three ports (it used to ignore them silently in TypeScript and Ruby).
- `literary_cue_window` is validated once, up front, in every mode and on empty text, in all three ports; Python used to check it only in guard-native.
- TypeScript freezes the association defaults (`DEFAULT_ASSOCIATION_SETTINGS`, `DEFAULT_INTERACTION`, the term lists, `DEFAULT_SOURCE_ASSOCIATIONS`), as Ruby and Python already did.
- A list file, or the `VICARY_LISTS` file, that is not valid UTF-8 is refused identically in every port, naming the variable, the list, the file and the byte offset of the first bad sequence. TypeScript used to replace the bad bytes and Python raised a bare `UnicodeDecodeError`. Any other refusal of a `VICARY_LISTS` file now carries the variable's name in every port.
- `conformance/primitives.json` carries what each numeric option (`proximity`, `literary_cue_window`) accepts, refuses, rounds to and warns about, and the offsets of invalid UTF-8; all three ports test against it. TypeScript's refusal of NaN now prints `NaN` where it printed `null`.
- README: a `VICARY_LISTS` set process-wide makes Python's `stub` and `guard-bedrock` fail at construction. `proximity` and `literary_cue_window` now accept any finite number in every port, round it half away from zero (2.5 is 3, -2.5 is -3) and log a warning when it was not whole (4.3 becomes 4; 4.0 is whole and silent). The range applies after rounding, so `0.4` is still refused as a proximity. NaN, Infinity, booleans, strings and null stay refused.
- Ruby: the gazetteer's fold applies Unicode's Final_Sigma rule, so `ΟΔΟΣ` folds to `οδος` as in Python and JavaScript (Ruby gave `οδοσ`, which missed every Greek name ending in sigma). `conformance/primitives.json` pins it in `gazetteer_normalize`.
- Python's `mask_candidates` takes `skip_kinds` and `candidate_source`, as TypeScript's and Ruby's already did.
- README: the keep carry across the two passes is Python-only.

### A literary cue's distance is counted in the writer's words

The cue window was counted on the text after identities, emails and phones became placeholders, so a placeholder moved names in and out of it. "The myth of Marguerite Delacroix-Whitfield and Thor" kept Thor, because the identity's three words had collapsed into one `{NAME}`. "The myth said call 555 867 5309 or Thor" masked Thor, because `{PHONE}` added a word that the digits never were. The distance is now counted on the writer's text, so the first masks Thor and the second keeps it. A structured span's words count toward the distance, but none of them is a cue, a mention or part of a longer name.

Fixture 2026-12-18.5: no NAME literal is redact in one frame and keep in another. Literary vouching is per document, so the cue-distance frame's Thor (redact) and the phone frame's Thor (keep), co-carried in one essay, cost ASAP set 8 one all-span miss; the redact frames now carry Loki and Heathcliff, and a fixture test enforces it.

### A genre word's possessive vouches for a literary name

"The poet's Thor" and "the author’s Thor" masked Thor, because the cue check compared the whole word, possessive and all, against the genre list. A genre word now counts with its possessive (`'s`, `’s`, `'`, `’`), as does lower-case "god's"; a name's own possessive still never vouches, so "Thor's mom and Krishna" masks Krishna. The read stays one set lookup per word. Same behaviour in all three ports; pinned by six new `literary_evidence` questions in `conformance/primitives.json`.

### A sentence-initial subject of a person verb is masked unless vouched for

A lone sentence-initial capital that no tier knew was dropped as orthography, so "Horus said, \"I will go.\"" and "Zorvath always finishes the draft early." left the name in the text. It is now masked when a closed-list person verb follows it, directly or after an adverb, unless a title, a genre word or the sources vouch for it. A word the document also writes lower case, or one in the new measured `common_lower_case_words` lexicon ("Laughter", "Will", "Hope"), is exempt. On a 20-name by 13-frame leak probe, leaks fell from 144/260 to 24/260 (the rest are verbs outside the list, such as "grabbed" and "is"); the ASAP set-8 over-fire gate stays at 0.6087 against its 0.61 bar and persuade-20 at 6.90 against 7.4. Same behaviour in all three ports; pinned by 13 new frames (fixture 2026-12-18.1) and a `subject_of_a_clause` block in `conformance/primitives.json`.

### A place of birth after a first-person cue is masked, or kept up to a configurable level

"I was born in Murphyfurt", "I'm originally from Toledo" and "I was born in Joplin" shipped the town: an unknown word in a noisy essay was not proposed, and a notable short name was kept. After a first-person birth or origin cue ("I was born/raised in", "I grew up in", "I'm (originally) from", "my family/parents came from", "my hometown/birthplace is"), the capitalised run of up to three words is masked as `LOCATION` unless it is kept. A month is never a place, and "Lincoln was born in …" is not a cue.

What is kept is the new option `place_of_birth_keep` (Python, Ruby) / `placeOfBirthKeep` (TypeScript): `"state"` (default) keeps countries and first-level divisions (states, provinces, Länder, prefectures); `"country"` keeps countries only; `"none"` masks every cued place. Counties, parishes, cities and towns always mask. "born in China", "born in Ohio" and "born in Jalisco" keep by default; "born in Cook County" and "born in Joplin" mask. Matching rests on two pinned lexicons, `place_countries` (494 names) and `place_first_level_divisions` (5,926), built from ISO 3166 and Wikidata English labels, not on the gazetteer's `place` tier, which held "Cook County" and lacked "China". A kept place also keeps any name-detector span inside it ("New South Wales", "China" as a given name). The value is case-insensitive and checked in every mode before the mode is branched on; an unknown value raises listing the valid ones, a non-string is refused, and a non-default level outside guard-native raises like `adlib` and `candidate_source`.

Under the letter of "first-level division", these keep at `"state"`: city-states typed as a first-level division (Berlin, Hamburg, Bremen, Tokyo, Vienna) and "Washington" (a state). Conformance fixture 2026-12-18.6 adds the frames `cued-place-country`, `cued-place-first-level`, `cued-place-county` and `cued-place-city`; the `cued_place_keep` primitives section pins each level and the refusals in all three ports.

### Cued student IDs are masked as STUDENT_ID

"My ID number is 12345.", "student number 4471023" and "ID# 88213" shipped the number, or masked it as a ZIP code. A new `STUDENT_ID` kind in the `identity` category masks the digits (4-10) after a student, school, lunch, pupil or library ID/number cue, a possessive "my ID", or an "ID" followed by number, no, # or a colon. Only the digits are masked; the cue stays. It runs after cards and before ZIP, so a bare state code is not a cue and "Boise, ID 83702" stays a ZIP. Conformance fixture 2026-12-18.2 adds the frame `structured-student-id`.

### A first-person tie outweighs a notable-name keep

"My dad, Kevin Hill, is a nurse.", "My lab partner, John Clark, …" and "Jennifer Brady and I walked home" shipped the name, because the gazetteer knew a notable person by it and the attached-relation override needed the relation noun to run straight into the name. A comma may now close the relation noun, "partner" is a relation cue, "me and X" / "X and I" count as the tie, and the override reaches the `iconic_short` tier ("My cousin Teresa", "Me and Peter"). Impersonal mentions keep their keeps. Held-out family-member leak 2.30% → 1.23%; ASAP set 8 and persuade-20 masked output byte-identical.

### Maiden and changed surnames are masked

A surname declared by the sentence — "maiden name was/is X", "last name used to be X", "my … last name is X", "last name was X before …" — is masked even when no oracle knows it. Conformance fixture 2026-12-18.1 adds four frames (relative appositive, writer coordination, maiden-name cue, accented full name).

### Accented names are masked whole

Every word class in name detection was `[A-Za-z]`, so an accented name was cut at each accent: `María José Dueñas` came out as `{NAME_2}ía {LOCATION_1}é {NAME_1}ñas` and `Inés Orta` as `Inés {NAME_1}`. Word classes now include the Latin-1 letters (U+00C0-U+00FF less × and ÷), pinned as the same explicit ranges in all three ports. On 9,000 held-out name cases (fresh templates, ASAP sets 1-7, Faker en_US/es_MX/en_IN), surviving accent fragments fell from 475 to 0. Letters past Latin-1 (Ł, Ž, ş) still break a word.

### Candidate sources: a host's own detector feeds guard-native's filters

A host can now hand guard-native its own detector (an ONNX model, an LLM, a customer's list) as a candidate source. Its spans join the native candidates and then face every keep, source, notability and relation filter, so the detector adds recall without bypassing them. Overlaps resolve after the filters: a native span that is itself masked wins every overlap, while one a filter keeps (a notable name, a keep-list entry, a skipped kind) no longer blocks a source span that reaches past it, so a name only the source saw cannot leak behind it. A source span lying wholly inside a native span that a filter kept is a fragment of that name and is dropped. Candidates carry a kind, so a source can contribute places and organisations as well as names.

- **New option**, `candidate_source` (Python `Redactor` and `build_redactor_if_enabled`, Ruby `redact`), `candidateSource` (TypeScript `redact`). Unset, output is byte-identical to before. No port gains a dependency: the source is the host's callable.
- A span whose offsets do not hold its text is refused, rather than masking the wrong characters, and so is a kind other than NAME, ORGANIZATION or LOCATION, which no category setting would govern.
- The source is called with the name pass's reading text, where emails, phone numbers and addresses are already placeholders, once per classifier pass, synchronously and with no timeout. Offsets are each port's own string index: code points in Python, characters in Ruby, UTF-16 code units in TypeScript.
- Every source span reaches surname corroboration, including one that overlaps a native span.
- A kept name absorbs its fragments. A source span wholly inside a native span that the notability filter, the keep list, the document's sources, the landmark/settlement table or surname corroboration kept is dropped, so a detector that splits "John Steinbeck" no longer masks "John", one that splits "Okafor Park" no longer masks "Okafor", and one that splits a corroborated "O'Connor" at the apostrophe no longer masks "Connor". A span reaching past the kept one still masks, and a native span dropped because its kind is skipped absorbs nothing: with `affiliation=skip`, a name inside an organisation still masks.
- Overlapping contributions resolve widest first, then leftmost, so the order a source returns its spans in does not change the output. A source that adds nothing leaves native's candidates exactly as they were.
- The recall harness refuses a candidate source on an arm that would ignore it, and passes it through on the `path-*` arms.
- Every refusal names the source. A result that is not an iterable of candidates raises a TypeError rather than failing deep inside the join.
- In Python a source needs `guard-native` mode. With redaction off it is ignored, as adlib is, so a host can wire it unconditionally. A `Redactor` that is not local refuses one.

### Bare-digit SSNs and phones, ZIPs after a state code, and dates of birth in prose

These four shapes leaked on held-out text: identifiers vicary was never tuned on, injected into essays outside its corpus. All three ports now mask them:

- A bare nine-digit SSN (`123456789`), within the issued ranges the separated form already enforces.
- A bare ten-digit NANP phone (`5125550142`).
- A ZIP after a USPS state code, whatever word follows (`Boise, ID 83702 please`).
- A date of birth written out or cued by "birthday" (`born on June 25, 2012`, `born 4 July 2010`, `my birthday is 3/14/2011`).

Over-fire, measured on all 15,593 Persuade 2.0 essays (ASAP masks its numbers, so it cannot show this): two essays change, and in both the newly masked span is a real ZIP (`OH 44512`, `FL 33196`). No other span is added or lost. The over-fire gate on persuade-20 is unchanged at 6.90 spans per essay. Four new `redaction_probes` hold the three ports to the same bytes.

### A misspelled `VICARY_REDACTION` no longer turns redaction off in production

Python only; the Ruby and TypeScript ports have no mode variable. An unrecognized value now logs a warning naming the value and the mode it falls back to: guard-native in production, `off` elsewhere as before. Unset, and every recognized spelling including an explicit `off`, resolve exactly as in 0.4.0. Guard-native runs in-process at $0, so the fallback never starts a billed cloud call.

## 0.4.0 — 2026-12-17

### Word lists: extend or replace any bundled list, per redactor

The ten word lists the name detector reads now have names (`given_names`, `honorifics`, `works`, `notable_people`, `literary`, `places`, `demonyms`, `settlements`, `stop_words_never_capitalised`, `stop_words_sometimes_capitalised`), and a host can extend or replace each one for a single redactor, so a class's reading list or its students' names reach the detector without a new release.

- **New option**, `lists` in every port, and the variable `VICARY_LISTS` (a path to a JSON file with the same mapping). A list of entries or a path extends; `{"replace": ...}` replaces. Unset, output is byte-identical to before: 12,976 ASAP essays inbound and outbound and the 63 fixture frames. Latency against v0.3.2, paired on one machine: Python +3.65% to +7.64% across three pairs (a fourth read +12.25% at load average 11.9), TypeScript +5.00%, Ruby +2.73%, inside the 8% bar (records of the +7.64%, +5.00% and +2.73% pairs, at 6ad249d on persuade-20: `conformance/latency_pairs/0.4.0-lists-unset-*.json`; Python's other pairs were not kept). With `VICARY_LISTS` set, TypeScript reads the file once until it changes: 0.72 ms an essay for one entry and 0.71 ms for 5,000 given names, against 0.68 ms unset (best of five over 200 ASAP essays).
- Scoped to the redactor, never the process: two redactors with different lists run side by side, including on two threads, and nothing leaks past a call.
- An unknown list, or an entry its list can never match, is refused at construction. `guard-native` only, like `categories`.

### Detector categories: mask, skip or keep each kind of PII

Every entity type now belongs to one of eight categories (`people`, `contact`, `online`, `location`, `identity`, `finance`, `credentials`, `affiliation`), and a host sets each category, or any type in it, to `on` (mask; every default), `skip` (the detector does not run, so other passes may still mask the text) or `keep` (left as written and exempt from every later pass). A type's mode beats its category's.

- **New option**, `categories` in every port, and the variable `VICARY_CATEGORIES` (`contact=skip,EMAIL=keep`). Unset, output is byte-identical to before: 12,976 ASAP essays inbound and outbound, every fixture frame and every probe.
- An unknown category or type, or a mode other than the three, is refused at construction.
- `guard-native` only: a `stub` or `guard-bedrock` redactor with any mode other than `on` refuses at construction, because the Guardrail masks on AWS's side and keeps nothing to put back.

### Names from the assignment's sources are kept

Redaction can now read the texts the assignment gave the student and keep the names they use (option `sources`). The default rule, `strict`, still masks a listed name the essay ties to the writer ("my friend Thor", "Thor and I", "I live in Akron") or that the sources only use as the front of a longer name. `every` keeps them all. `SourceAllowlist(...).terms` is the explicit list.

Measured on 700 ASAP 2.0 essays read with their own sources, cue window 4:

| | masks per essay | characters masked (30 in the source) | classmate leaked, same name as a source person | classmate leaked, other name | p95 |
|---|---|---|---|---|---|
| no sources | 6.17 | 17 | 29 / 700 | 5 / 700 | 8.40 ms |
| `every` | 1.56 | 0 | 699 / 700 | 4 / 700 | 8.29 ms |
| `strict` | 1.62 | 0 | 197 / 700 | 4 / 700 | 8.71 ms |

The same-name column is a forced worst case: every essay had a classmate given a source person's first name. In real essays it is rare: of 1,711 real mentions of source names across the ASAP 2.0 prompts, none was a classmate sharing the name (the closest were Cowboy-prompt essays written as Luke, "my aunt Katie's farm"), which puts it under about 0.7% of essays.

- **New option**, `source_associations` in Python and Ruby and `sourceAssociations` in TypeScript: six association types that make `strict` mask more listed names the essay ties to the writer, all off by default. Four are `role` types, which fire on *my*/*our* before one of their terms anywhere in the name's sentence and on the shared writer-action cues ("I lent my calculator to Thor", "Thor helped me"): `familial` ("My uncle and Thor went fishing"), `social` ("My best friend thinks Thor is funny"), `academic` ("My lab partner Thor was late") and `professional` ("I told my manager about Thor"). Two are `context` types, which fire on one of their terms near the name: `organizational` (teams, clubs, faith groups, scouts: "Thor joined the chess club") and `setting` (everyday school and home words: "Thor sat with me at lunch"). No type fires on a term the sources themselves use. An unknown type, a single string, or any type with rule `every` raises.
- **New option**, `source_association_settings` in Python and Ruby and `sourceAssociationSettings` in TypeScript: replaces any type's `terms`, `cue` (`role` or `context`), `proximity` (`"sentence"` or 1–50 words) or `ignore` phrases, and under the key `interaction` the shared `writer_actions` and `actions_on_writer` cues; whatever it leaves out keeps its default. An unknown type or setting, one string, an empty `terms` list, a proximity outside 1–50 or an entry that is not lower-case words raises.
- The defaults are named constants in each port's sources file (`DEFAULT_SOURCE_RULE`, `DEFAULT_SOURCE_ASSOCIATIONS`, `DEFAULT_ASSOCIATION_SETTINGS`, one `<TYPE>_TERMS` list per type, `WRITER_ACTIONS`, `ACTIONS_ON_WRITER`), and `conformance/primitives.json` pins them so the three ports cannot drift.

Measured with the types on, same 700 essays with 89 classmate sentences the word lists were not drawn from; the sentence rule was picked among six variants on this same set, so the gain is measured on the tuning set (so `strict` leaks 221 here against 197 above). "Source names masked" counts real source names newly masked out of 828 real (essay, name) pairs; "literary masked" counts how many of 45 character and author names in literary-analysis essays were masked:

| `source_associations` | classmate leaked, same name | source names masked | literary masked | masks per essay | p95 |
|---|---|---|---|---|---|
| none (default) | 221 / 700 | 0 | 15 / 45 | 1.61 | 7.23 ms |
| `familial` | 172 / 700 | 0 | 15 / 45 | 1.62 | 8.89 ms |
| `social` | 183 / 700 | 0 | 15 / 45 | 1.62 | 7.67 ms |
| `academic` | 179 / 700 | 0 | 15 / 45 | 1.62 | 6.09 ms |
| `professional` | 183 / 700 | 0 | 15 / 45 | 1.62 | 7.11 ms |
| `organizational` | 201 / 700 | 0 | 18 / 45 | 1.62 | 6.35 ms |
| `setting` | 167 / 700 | 0 | 15 / 45 | 1.78 | 5.96 ms |
| the four role types | 168 / 700 | 0 | 15 / 45 | 1.62 | 5.95 ms |
| all six | 121 / 700 | 0 | 18 / 45 | 1.79 | 5.97 ms |

p95 is one run per arm; the 6–9 ms spread is run-to-run noise. `setting` costs the most masks, chiefly a source name such as Venus in an essay that mentions a test or class.

- **No source name is lost to a role or interaction cue.** Three readings keep a source person the essay retells: a relation word followed by a description from the sources keeps ("Venus our sister planet"); a full name ("Jim Garvin") answers only a cue right beside it; and a person the sources tie to someone else ("his friend Don") keeps when they act on the writer in a sentence that shares a content word with the sources' sentences about them ("Don asked me to go"). "I showed Don", a possessive ("Katie's") and an unrelated sentence still mask. On the 700 essays this takes the source names masked from 5 to 0 with all six types on, leaks unchanged (121 test, 81 dev, 324 on a held-out three-seed set).

### A classmate named for a god or a hero is masked again

0.3.2 kept a single literary-tier name on the bare name, so "Yesterday Krishna and I walked home" leaked Krishna, and with it Lakshmi, Rama, Sita, Min, Juno, Thor, Apollo and about 60 more of 138 probed figure names (0.3.1 leaked 6). A bare literary name now keeps only when the document vouches for it.

- Evidence: the token inside a title or full name the essay writes ("The Great Gatsby", "Jay Gatsby"), or a genre word (myth, gods, goddess, epic, novel, poem, author, character, …) within 4 words of one of its mentions. "story", "hero", "chapter", "legendary" and capitalised "God" are not genre words, and neither are everyday phrases such as "oh my god", "good character" and "epic fail".
- **New option**, `literary_cue_window` in Python and Ruby and `literaryCueWindow` in TypeScript: how many words may separate the name from the genre word. Default 4; `None`/`null`/`nil` accepts one anywhere in the document; 0 ignores genre words. Anything else that is not a whole number of words raises.
- A multi-word literary name ("Homer's Odyssey") and a name from the assignment text keep as before.
- **What this costs:** an essay about a myth or a novel that names no title and uses no genre word near the character has the character masked. "Odysseus spends ten years trying to get home." on its own comes back as "{NAME_1} spends ten years…", which 0.3.2 kept. On a 30-mention literature probe the default masks 17, a window of 8 masks 11 and the whole document masks 7; on a 387-mention classmate probe they leak 16, 17 and 66.
- The document is read once per call and each name is answered once, so an essay that repeats a name does not rescan its text.
- Fixture 2026-12-16.2 adds three classmate frames, five keep frames and a hometown frame to every port, and `conformance/primitives.json` carries a `literary_evidence` table that checks the window at its exact edges.
- The latency pair builds its frame pool from `conformance/frames.json`, so the previous release can replay a plan that names frames it predates.

### A hometown is masked in an essay with a stray capital

One capitalised "The" in mid-sentence ("In The United States") marks a writer whose capitals prove little, and from then on a lone capital needed other evidence to be read as a name. A town in the gazetteer's own settlement tier was not counted as evidence, so "We drove from Akron" leaked. It now counts.

- Probe: the sentence placed in 300 ASAP 2.0 essays leaked Akron in 51 before and in none after. 0.3.2 has the leak.
- Cost: 0.11 more masked spans per essay over 1,000 ASAP 2.0 essays (5.76 to 5.87), about half of them "Earth", which essays without a stray capital already masked.

### A name that overlaps another no longer corrupts the mask

Two name candidates could cover the same characters, either the same span twice ("SNAKE") or one inside another ("TEENAGE GIRL" and "AGE"). Both were masked one after the other, and the second wrote over the first's placeholder. That left text like `{NAME_7}_7}` or `{LOCATION_1}AME_3}`, and a restore map that no longer round-trips. It happened in 5 of 12,976 ASAP essays, all written in capitals. Now the widest candidate wins, and those 5 essays mask cleanly.

- Structured detectors (email, URL, identity, phone, address, card, ZIP, age and the rest) now all read the writer's original text. An overlap goes to the detector listed first, and the text is written once. This is the seam category toggles will filter on. The order of the detectors still decides precedence, as before.
- Names still read the text with those spans replaced, so a URL or email is never counted as prose: "www.Google.com" does not make a later "Google" a name.
- Output is unchanged on the other 12,971 ASAP essays, all 63 fixture frames and all 14 earlier redaction probes, placeholder numbers included. Three new probes pin the overlap, the URL rule and the numbering order across detectors in every port.
- An inbound-only call no longer works out the names an essay carries to the feedback, since only an outbound pass reads them. On 700 ASAP essays, inbound-only went from 2.63 s to 1.77 s, median of 3 interleaved runs.

## 0.3.2 — 2026-12-15

### Figures, works and places of literature and myth are no longer read as names

An essay on The Great Gatsby or the Odyssey came back with Gatsby, Odysseus, Circe, Zeus, Homer, Persephone and Ithaca masked: Wikidata does not type them as people, so the human-built tiers never kept them, and Zeus, Homer and Persephone are also SSA first names. The gazetteer (format 7; packages before 0.3.2 refuse it) carries a new `literary` tier, and `notability()` returns the new `literary` verdict for a token in it and for a literary owner's possession ("Homer's Odyssey").

- Sources: single-token labels of mythical characters, deities, legendary figures, fictional characters and poleis (50+ sitelinks); mononyms with an occupation (150+); and the surname of a 2-3 word character name that opens with a first name, in a work with 50+ sitelinks ("Jay Gatsby" gives `gatsby`), when no US Census surname matches it.
- A first name stays masked unless a myth root vouches for it at 10,000 SSA births or fewer (Zeus, Persephone) or it is a mononym at 250+ sitelinks (Homer). Daisy, Hope, Athena, Deshawn and Fiona stay masked; no token above 75,000 births is kept.
- A relation still overrides the keep: "My sister Persephone" is masked (`literary` joins `OVERRIDABLE_TIERS`).
- Gates unchanged or better: recall 100%, KEEP precision 100%, over-fire 6.55 spans/essay (6.60 before), bare-surname exposure 1.199%.

### A heading's theme word is no longer read as a name

Title case capitalises every word of a heading, so a given-name word there ("Hope And Despair", "Love Conquers All") carried no evidence beyond the given-name list. When the essay also writes the word in lower case, all three ports now keep it.

- A relation in the heading ("My Sister Hope") still masks the name, and a surname left over after the theme word is dropped ("Hope Mitchell") is judged as before.
- NWP, 91 papers: 3 false positives recovered (`Winter`, `Summer`, `Broken Window Bill`), 0 PII lost, 0 new spans.

## 0.3.1 — 2026-11-07

### Redaction modes are named for who redacts

The Python modes `local` and `guardrail` are now `guard-native` (in-process, no Bedrock call) and `guard-bedrock` (AWS Bedrock Guardrails), a `guard-<provider>` pattern that leaves room for more providers. `off` and `stub` keep their names.

- Every old name still resolves to the same mode, so an environment set today redacts identically: `local`, `classifier`, `1/true/yes/on` mean `guard-native`; `guardrail`, `bedrock`, `aws` mean `guard-bedrock`. `VICARY_REDACTION` and the call-site argument both take either spelling.
- The new names are what the docs, the error messages and `redaction_mode()` emit. `MODE_GUARD_NATIVE` and `MODE_GUARD_BEDROCK` are exported; `MODE_LOCAL` and `MODE_GUARDRAIL` stay as aliases of them.
- The eval harness `--modes` arms take the new names (`guard-native`, `guard-native-candidates`, `guard-native-gazetteer[-lowercase]`, `guard-bedrock`) and still accept the old ones; records written from now on carry the new arm names, so a sidecar from an earlier run does not resume across the rename.

## 0.3.0 — 2026-11-04

### Adlib: a redacted essay can read as prose, every kind invented

`render="adlib"` (`VICARY_RENDER=adlib`, seed `adlib_seed` / `VICARY_ADLIB_SEED`) replaces each redacted span with an invented value of its kind instead of a `{KIND_n}` placeholder. It renders over the placeholder pass's spans, so what is redacted is unchanged, and placeholders stay the default. Local mode, inbound pass only.

- Names: every mention of one person maps to one stand-in, given name and surname separately, from vendored unisex given-name and diverse surname pools; titles, possessives (including "James'" and a plural "Smiths'" beside "Smith") and case are kept. No stand-in repeats a word in the document, a word of the writer's identity, a stop word or a public figure. A name with school or org cues renders as a school or org.
- Schools, orgs, places and streets take pool stems with descriptive words kept; a school acronym follows its full name.
- SSN, ZIP, phone, IP and card numbers become standard plugs that are valid in form, obviously fake, and still detected on a second pass: `799-99-9999` counting down, ZIP `99999` counting down, phones `201-555-0100` up, the RFC 5737 IP ranges, Luhn-valid test cards by brand.
- Emails and handles reuse the name map, and an unknown mail host becomes `example.*`. A URL changes only when it is a per-user shape from a curated list (social profiles and handles, YouTube channels, user pages, per-user subdomains such as `name.substack.com`), and then only in its handle or id. Every other URL is kept as written except whole words (or two joined) that the essay's prose name map already covers, in the host before its TLD, the path, the query and the fragment, so `lincolnhs.org/staff/lopez` does not keep the surname the prose lost.
- Addresses keep their shape; an age is redrawn within its band; dates of birth move by one per-document day offset within their year.
- `RedactionResult.adlib_map`, `adlib_tokens` and `restore_adlib(text, restore_map, token_map)` put originals back into a model reply, a lone first name included; `original()` stays exact.
- Every choice is one portable sha256 draw over the seed, the document and the key, specified byte for byte in the README, so the TypeScript and Ruby ports reproduce Python exactly.
- TypeScript (`render: "adlib"`, `adlibSeed`) and Ruby (`render: "adlib"`, `adlib_seed:`, or `VICARY_RENDER` / `VICARY_ADLIB_SEED`) render adlib byte for byte with Python, checked by `conformance/adlib.json`: pools, draw, plugs, whole-document invent, render over the reference placeholder input, each port's own placeholder pass, and restore. Its maps ship as ordered `[key, value]` lists, because restore is first-wins on insertion order. TypeScript reads neither environment variable, and its batch call refuses adlib.

## 0.2.19 — 2026-10-27

### A surname written in lowercase behind a title is a name

"I talked to mr. kowalski after class" left the surname unmasked: the capitalised route needs the capital the writer left off, and the lowercase route seeds only on given names. A title abbreviation now introduces a name whatever the case of either word. With a period, any of mr, mrs, ms, dr, prof counts; without one, only mr and mrs, since a bare "ms paint" or "dr" is not a title. A stop word or a single letter after the title is skipped ("mr. and mrs. smith" masks "mrs. smith"). Runs at the lowercase name-detection level, which is the default.

## 0.2.18 — 2026-10-22

### Question words and lone letters in feedback are no longer names

A host that masks its generated feedback before a student reads it removed 39
placeholders from 696 replies, dropping the sentence each sat in. Fifteen were
words that identify nobody:

- `How`, `Why` and `Where` opening a suggested answer ("You could answer: How
  did he beat you?"). The stoplist carried `when`, `who`, `what` and `which` but
  not these; `how`, `why`, `where`, `wherever`, `whatever` and `whoever` join
  the never-capitalised half (511 words; the stoplist is now 806).
- A single capital glued to a digit, which is a quote or paragraph label: `E9`
  used to reach the reader as `{NAME_1}9`.
- A single capital named as a letter by the word before it ("a capital C", "a
  big M"; `LETTER_NAMING_WORDS`).

Only a single character is released by the letter rule: `Jake2009` stays a
candidate, and `Mr. B` and "my friend J" are still masked. On the same 696
replies the host now removes 24 placeholders from 22 replies, down from 39 from
34. Gates: held-out and all-span recall unchanged at 100%, stoplist surname
exposure 0.50% (≤ 0.60%), prose over-fire 6.7 → 6.6 spans per essay.

## 0.2.17 — 2026-10-21

### Stop words spelled by ear are no longer names

A safety reader downstream of vicary released a real neglect disclosure from a
second grader, partly because the redactor had removed the words carrying it:
"kids ... sai ai smel" arrived as "kids ... {NAME_3} smel", and "so ai dont get
mai clos dirtier" as "so ai dont get {NAME_1} dirtier". `mai` and `sai` are
given names at the generation floor; `ai`, `mi` and `de` are given names at the
corroboration floor, which let the tier vouch for a sentence-initial "Ai", "Mi"
or "De". On the 576-essay synthetic set where it surfaced, a child essay
written in Spanish-influenced English carried **2.60 name placeholders against
0.92 for the standard-English version of the same essay** (aave 1.17,
ell_other 1.11).

A spelling of a stop word is that stop word. A document that writes two or more
different spellings from `PHONETIC_FUNCTION_WORDS` (33 entries, each paired
with the stop word it spells, every target on the stoplist) now reads the ones
it writes in lower case as stop words: they cannot seed a lowercase span and are
trimmed from a capitalised run. Three things are left alone on purpose:

- **One spelling is not a register.** A friend called Mai, or a Spanish "mi" in
  a quotation, changes nothing.
- **A mid-sentence capital wins.** A spelling the document also capitalises
  mid-sentence is testimony that it is a name there.
- **A spelled word may still follow a real seed**, so "jeni sai" masks as
  before. Stopping there too bought 0.05 placeholders per essay and leaked
  about ten lowercase children's names on a 3,360-essay set.

Measured against 0.2.16:

- child essays, Spanish-influenced: **2.60 → 1.18** placeholders per essay on
  the 576 set; **2.18 → 1.56** on a 3,360-essay set the rule was not tuned on,
  where ell_other sits at 1.56 and standard English at 1.21. Standard English,
  ell_other and teen essays: unchanged to the span.
- **no masked span lost** on ASAP-AES (12,976 essays), 75 elementary transcripts
  and 35 NWP papers; every gate unchanged (held-out recall 16/16 and 19/19,
  all-span 50/50, over-fire 6.70 spans/essay on persuade-20).
- of the 637 spans it changes on the two synthetic sets, 633 are removed and
  every one of those leads with a spelling; the other 4 are narrowed, not lost
  ("Den Jake" → "Jake", "Den Uncle Bob" → "Uncle Bob", "HURTING DE" →
  "HURTING", "De T" → "T").

`conformance/primitives.json` carries the list, the floor, two corpus texts and
two new sections (`phonetic_function_words`, `trim_phonetic`), and two parity
probes carry the verbatim passages, so all three front doors are held to the
same answer.

## 0.2.16 — 2026-10-19

### A host can assert that no placeholder reaches a reader

A student was shown "How exactly does microplastic affect a specific {NAME_1}"
in a host's feedback. The host fixed it where it arose and added a last-line
guard — by copying vicary's placeholder grammar and widening it by hand for the
shapes a model writes when it paraphrases one back. Every front door now owns
that grammar, so hosts stop copying it:

- `find_placeholders` / `findPlaceholders` / `Vicary.find_placeholders` return
  each match with its kind and code-point offsets; `has_placeholders` answers
  yes or no.
- `assert_no_placeholders` raises `PlaceholderLeakError`, naming the kinds and
  the count and never the text, since its message goes to a log.
- `scrub_placeholders` removes them: a prose sentence carrying one is dropped
  whole, a quote elides it as `…`. Nothing is rewritten back into a word.

The pattern catches vicary's own `{KIND}` / `{KIND_n}`, any known kind in any
case inside `{}`, `[]` or `<>` with stray spaces, and a bare `KIND_n`; `NAME`,
`Ms. Name`, `{x}` and `(NAME)` pass. It is one source text in all three ports,
written in the regex dialect they share, and the new
`conformance/placeholders.json` records it with 40 cases — each carrying a
hand-written intent the build checks the reference against.

## 0.2.15 — 2026-09-13

**npm has been stranded on 0.2.12 for two releases.** PyPI and RubyGems took
0.2.14; the TypeScript port did not, because its latency gate kept reading
4.78%, 11.92% and 9.37% on GitHub's runners against an 8% bar while the same
checkout read ~3.1% on Apple Silicon. That was diagnosed as TypeScript being
slower on x64 and accepted. It was not. On CI this release measures **+1.29%**,
and npm users get everything 0.2.13 and 0.2.14 carried — the given-name floor,
the two orthography channels, and the span-map fixes.

### The document's two casing questions are answered by one pass over its words

Row 5 asks which words the writer capitalised mid-sentence and which they left
lower-case. A word token answers exactly one of them, because its first
character is either a capital or it is not — but the two were written as
separate functions, so **every document was tokenised twice where it used to be
tokenised once**. A third scan then ran a backtracking word pattern,
`[a-z'’-]*[A-Z]`, retried at every letter of every capital-less word, to locate
interior capitals the two-character hint had already found.

Both are gone. One fused `document_casing` pass fills both sets, with the
lower-case half opt-in for its single caller, and `capitalises_inside_a_word`
now walks out from `INTERIOR_CAP_HINT` to the word carrying each capital
instead of re-scanning; `INTERIOR_CAP_WORD` is retired. Equivalence was fuzzed
against the previous bodies — 200k cases in TypeScript, 60k each in Python and
Ruby — with zero mismatches, and no golden moved.

**TypeScript was never the slow port.** Ruby pays a larger share of its own
baseline for row 5 (4.6% against 4.0%) and passes anyway; TypeScript failed
because its baseline is 5.3x faster, so the same mistake had no slack to hide
in, and x64 roughly doubles what it costs. Ablating the two flags in the built
`dist` puts the tree back on v0.2.12 to within noise, so there is no residual.

On CI, against each port's own registry baseline: TypeScript **+1.29%** against
v0.2.12, Ruby and Python comfortably inside the bar against v0.2.14.

## 0.2.14 — 2026-09-13

**This release carries everything listed under 0.2.13 as well.** That version was
tagged, all three of its release workflows failed the Ruby latency gate at
**31.905%** against an 8% bar, and it was published nowhere — so 0.2.12's users
have never had the given-name floor or the two orthography channels below. The
first entry here is the fix for the regression that stranded them; on CI the same
gate now reads **2.441%** in Ruby, 1.59% in Python and 4.49% in TypeScript.

### The orthography scans read off a prefilter, not every word token

Row 5's precision gain was real and three times too slow to ship. Both scans now
gate on a cheap necessary condition first — a two-character hint for the
interior-capital rule — and run the precise pattern only over the words that
clear it. Both conditions are necessary for the rule, so **the answer is
unchanged and no golden moved**; what changes is how many words the expensive
pattern ever sees. Ruby's threefold worse regression was per-character regexes,
now byte comparisons. Measured interleaved against v0.2.12 on one machine:
Python +15.66% -> +2.36%, TypeScript +10.16% -> +4.47%, Ruby +23.03% -> +3.58%.

Each port pins its prefilter against the shapes where a narrower scan could have
started in the wrong place — a word against an apostrophe or a hyphen — because
a prefilter that skips a word is indistinguishable from a rule that declines it.

### The latency gate compares against a release, not against a tag

`previous_release` took the newest `v*` tag merged into HEAD and asked nothing
about whether it had ever been published. Two tags in this history never were:
`v0.2.10`, which `9eaa538` cut 0.2.11 to replace, and `v0.2.13`, whose three
release workflows all failed this very gate. Measured against `v0.2.13` the next
release reads **-3.60% / -14.75% / -10.49%** and passes in every port — because
the slow code is on BOTH sides of that ratio. A 0.2.14 that fixed nothing would
have passed the same way, and the regression against the 0.2.12 users actually
have would never have been printed.

So the baseline is now the newest tag **the port's own registry is serving**, and
the registry is asked: PyPI for Python, npm for TypeScript, RubyGems for Ruby
(`tools/published_releases.py`). Per port because they disagree — PyPI has never
served 0.2.11, npm has never served 0.2.6, RubyGems refused 0.2.3 on the same
commit the other two took — and "the last release" is whichever one that port's
users can install. Skipped tags are named on stdout and recorded in the pair
record's `against` block, so a baseline that moved back is a fact a reader can
reconstruct rather than infer.

A registry that cannot be reached is a **refusal to measure**, never a fall back
to the newest tag: falling back is the defect, and it fails green. An offline
machine asserts what it knows out loud —
`VICARY_PUBLISHED_VERSIONS_PYTHON="0.2.12 0.2.8"` — and the pair record says the
number came from an assertion rather than from a registry.

Measured on this commit, all three ports now skip `v0.2.13` and land on
`v0.2.12`: Python **+3.68%**, TypeScript **+5.53%**, Ruby **+4.69%**, against the
8% bar.

### A gate set that reports NOT MEASURED no longer exits 0

`just ci` was `lint test gates conformance parity coverage` and never took the
pair, so every local run printed `NOT MEASURED (1): latency vs last release` and
`-> this run does not clear the gate set` — under `20 passed, 1 skipped`, exit 0.
A gate whose failure mode is a green exit is not a gate; it is how "`just ci`
green, 9 of 9 gates hold" gets written down about a build whose latency was never
measured.

Both halves are fixed. Each port's gate set now **fails** when any gate reports
NOT MEASURED — Python in the report test, TypeScript and Ruby in a new gate-set
test beside their board printers, so the three stay in parity. And `just
latency-pairs` takes the pair for every port present, into a per-commit location
`just gates` and `just test` read; `just ci` runs it first. The records are keyed
on the commit so a stale one is absent rather than silently read as this build's
verdict, and nothing is cached between runs.

The skip itself stays: a gate that cannot compare must decline rather than invent
a number, and every reason is still printed. What it no longer gets is a green
light.

CI takes the pair on **every** matrix entry rather than one. The saving was half
a minute; the cost was the other entries reporting NOT MEASURED under a green
tick, which is now a failure. `tools/tests/test_release_paths.py` guards both
shapes: no workflow may point the gate at an empty pair path, and no justfile
recipe may run a gate set without one pointed at it.

## 0.2.13 — 2026-09-12

### A second, permissive floor on the given-name tier, read only to corroborate

`GIVEN_NAME_MIN_BIRTHS` stays 1,800 for candidate *generation* and moves nothing.
A new `given_corroboration` tier holds the SSA births between 200 and 1,800 —
21,900 names, +57 KB on a 2.23 MB asset — and exactly one rule reads it:
`corroborated`, the helper of the sentence-initial guard. **Asset format 5 -> 6.**

The argument for two floors is that the two roles cost differently. A generation
hit invents a span out of lower-case prose, so nothing the writer did bounds its
cost; a corroboration hit can only un-suppress a span the writer's own capital
already proposed. The 1,800 knee was measured against the first of those and
does not transfer to the second.

**200 is mid-window in a measured window of [137, 315], and the window has a name
at each end.** Measured live on the persuade-20 over-fire gate, this checkout:

| corroboration floor | tier | over-fire | vs 6.700 |
|---|---:|---:|---:|
| off (control) | 0 | 6.700 | — |
| 315 — `Treyce`, the top | 15,622 | 6.700 | +0.000 |
| **200 — SHIPPED** | **21,900** | **6.700** | **+0.000** |
| 137 — the bottom | 27,621 | 6.700 | +0.000 |
| 136 — `Imagine` arrives | 27,720 | 6.750 | +0.050 |
| 100 | 32,541 | 6.750 | +0.050 |
| 1 — any record | 97,828 | 6.950 | +0.250 |

What it buys, on the 56-paper NWP AWC corpus: **true catches 18 -> 19**. The one
it reaches is `Treyce` (315 births), in a LOWER_ELEMENTARY paper — the band the
damage concentrates in. It costs 4 further spans, 2 public and 2 ordinary words,
so aggregate precision is flat at 19.4% (18/93 -> 19/98) and papers damaged for
nothing go 20/56 -> 21/56. Per band, precision: LE 27.6% -> 27.3%, UE 15.8% ->
15.0%, MS 16.7% unchanged, HS 14.3% unchanged.

Every other gate is unmoved in all three ports: held-out recall 100%, all-span
recall 100%, KEEP precision 100%, round-trip 100%, bare-surname exposure 1.199%,
stoplist surname exposure 0.497%. The conformance golden masked bytes are
unchanged, which is the gate that matters here — held-out recall is blind to a
visible span, and this rule touches visible spans.

* **The asset stores the INCREMENT, not the floor-200 set**, and every reader
  unions it with `given`. That is what makes "corroboration is never narrower
  than generation" structural instead of a property two independently-built
  lists have to be checked for — and a narrowing would be invisible to every
  recall gate, because the names that went missing are still reached by the
  generation channel.
* **Exactly one rule reads the lower floor.** The mid-sentence stray rule and
  the case-variance rule keep the generation floor: on the NWP 56 the first
  one's suppressed set contains zero true catches, so a wider tier there can
  only restore ordinary words.
* **`corroborated(..., is_given_for_corroboration=None)` defaults to
  `is_given`**, so a host passing its own set-membership function is unaffected.
  `find_candidates` and `mask_candidates` take `given_name_corroboration`;
  `gazetteer_oracles` wires it at `gazetteer-lowercase` only, paired with
  `given_name`, because it is inert without one.
* **`python -m vicary_build given-tiers` re-cuts the two SSA-derived tiers in
  place, offline.** Same argument as the `lexicon` verb's: those two tiers come
  from a local archive and every other tier comes from a live SPARQL sweep, so
  running `fetch` to move a births floor re-cuts seven tiers nobody meant to
  touch and makes the floor change unmeasurable.

### Two free channels of the writer's own orthography

Neither consults a list, so neither can inherit a list's mistakes, and neither
adds a byte to the shipped asset. Measured live on the 56-paper NWP corpus
against this checkout's predecessor, and separately from each other:

| arm | spans | PII | public | fp | precision | papers damaged for nothing |
|---|---|---|---|---|---|---|
| before | 99 | 18 | 29 | 52 | 18.2% | 23/56 |
| case variance alone | 96 | 18 | 29 | 49 | 18.8% | 21/56 |
| interior capital alone | 96 | 18 | 28 | 50 | 18.8% | 22/56 |
| **both** | **93** | **18** | **28** | **47** | **19.4%** | **20/56** |

**Zero PII lost, in every arm and in every grade band** — LOWER_ELEMENTARY 8,
UPPER_ELEMENTARY 3, MIDDLE_SCHOOL 4, HIGH_SCHOOL 3, unchanged throughout. The
two arms are additive and do not overlap. Per-band precision: LE 26.7% -> 27.6%,
UE 15.8% -> 15.8%, MS 14.8% -> 16.7%, HS 13.0% -> 14.3%.

* **`suppressed_as_a_word_the_writer_also_writes_lower_case` — the mirror of
  `mid_sentence_capitals`.** That scan reads a capital the writer chose as
  testimony a word is a name; this reads the same document for the opposite
  testimony. Case-insensitive **equality** only — no fold, no edit distance, no
  stem — which is what keeps the evidence the writer's own hand rather than an
  imported collision. Two guards, both deliberate: the given-name tier rescues
  (so `Bill` in a document that also writes "bill" survives, and `Summer`
  likewise stays a false positive), and it does not run at all on a document
  whose absence of a capital means nothing, per
  `CapitalisationHabit.marks_proper_nouns`. The guards cost 1.3 points of
  precision on NWP (19.4% against 20.7% unguarded) and are kept because 0 PII
  lost across 56 papers bounds that failure mode at a few percent of papers, not
  at zero. `find_candidates(case_variance=False)` restores the control.
* **`capitalises_ordinary_words` grew a second channel that needs no list.** The
  existing channel needs a mid-sentence capital to land on a hand-curated
  never-capitalised list, so it can only speak about words someone thought to
  curate. `capitalises_inside_a_word` needs no list, because a capital in the
  middle of a word is not a shape English produces under any rule. On the NWP
  corpus the curated channel fires on 10 papers, the interior channel on 12, they
  overlap on 7, and **5 papers are reached by the interior channel alone.**
  Headings are counted here and discounted everywhere else, because title case
  does not put a capital in the middle of a word — the exclusion would cost 2 of
  the 14 papers that carry one.
* **Interior capitals are a document signal, never a token veto.** `ChoaCh
  Garcia` is a true catch whose first token carries one; a token-scoped veto
  measures +1 false positive and **-1 PII**. That arm exists in the harness to
  make the loss visible and is not installed here.
* **The over-fire gate gained 0.700 spans/essay of headroom it did not have.**
  The 20-essay corpus gate moves 7.400 -> 6.700 against a 7.4 bar it was sitting
  exactly on, and case variance buys all of it. Every rescue channel that was
  rejected for costing 0.100-0.200 of over-fire was rejected against the old
  budget and is now unpriced.

## 0.2.12 — 2026-09-10

### PyPI catches up, and the count that stranded it is read rather than typed

**0.2.11 published to RubyGems and npm and failed at PyPI**, which is the
split-across-registries failure the release workflows were written to prevent.
The wheel smoke asserted `len(_STOP_WORDS) == 421`; the build gained an
inflection step, the list became 794, and the literal went stale silently. No
other suite could have caught it — `just ci` does not build a wheel, install it
into a clean interpreter and import it, so that step exists only on the publish
path.

* **The expected size now comes from the manifest the wheel carries.** Stronger
  than the literal it replaces: it asserts the bytes that loaded are the bytes
  the manifest describes, and it cannot go stale when the asset changes.
* **A guard against the next one.** `test_release_paths.py` refuses any publish
  path — and CI — that checks a shipped size against a number typed into the
  workflow. Verified red against the literal it was written for.
* PyPI's history therefore reads 0.2.8 -> 0.2.12; RubyGems and npm carry 0.2.11
  as well. Nothing in 0.2.11 is withdrawn — this release contains it.

## 0.2.11 — 2026-09-10

### The release path takes the latency pair, and 0.2.10 could not

**0.2.10 was tagged and never published.** All three release workflows and CI
went red on the tag, on two failures a developer box could not produce, so no
registry carries 0.2.10 and this release carries its contents.

* **The pair no longer hands the previous release an asset it cannot read.**
  `tools/latency_pair.py` copies this checkout's `asset/` into the previous
  release's worktree so both sides time the same inputs. The 0.2.10 split gave
  the payload a format floor — `min_package_version: 0.2.10` on both stop-word
  files — and a 0.2.8 reader handed those raises `lexicon "stop_words" missing`
  before it times an essay. The manifest already declared the boundary; nothing
  read it. Now the pair does: below the floor the previous release keeps its own
  asset and says so on stdout, and the corpus is shared either way, so the essays
  being timed stay byte-identical. Measured on this machine against v0.2.8 —
  Python +1.26%, Ruby +4.68%, TypeScript +5.57%, all inside the 8% bar.
* **Python vendors from the worktree's builder, like the other two ports.** Ruby
  and TypeScript run `rake sync_assets` and `sync-assets.mjs` out of the tree
  being prepared; Python ran whichever `vicary_build` the developer's venv had
  installed, which is always this checkout's. Identical while the asset is
  shared, and wrong the moment it is not.
* **The word-list stand-in mirrors the system list's casing.**
  `test_case_folding_alone_admits_real_surnames` is about `English` being present
  where `english` is not, and the stand-in used where `/usr/share/dict/words` is
  absent carried both — unpassable by construction. macOS ships the system list
  and a GitHub ubuntu runner does not, so it was green on every developer box and
  red on the first CI run that saw it.

## 0.2.10 — 2026-09-10

### A tenth gate, because the ninth could not see the failure that mattered

* **`all-span recall (carrier)` — every span the fixture says to mask, not only
  the held-out ones.** Held-out recall scores spans the detector was never shown;
  a suppression rule is only ever allowed to touch the *visible* ones, so it can
  drop a real name and leave held-out recall at 100%. That is not a hypothetical:
  `mid_sentence_corroboration` dropped `Alvarez` in 0.2.9, all nine gates printed
  PASS, and the only objection came from a golden byte diff that existed by luck
  — the fixture happens to contain a sentence with a month in it.
* **Verified red.** Point the signal back at the whole stoplist and the new gate
  reads 98.00% FAIL while held-out recall still reads 100% PASS. That gap is the
  whole reason the gate exists.
* All three ports measure it, and it declares `corpus` like its sibling, so a
  bare checkout reaches ten of ten.

### The stoplist is two lists, because one list was answering two questions

* **`stop_words.txt` splits into `stop_words_never_capitalised.txt` (499) and
  `stop_words_sometimes_capitalised.txt` (295).** The union is word for word the
  794 that shipped as one file, every reader exposes it as `stop_words()`, and
  **nothing about candidate generation changes** — measured live on the 56-paper
  NWP corpus, the split alone produces byte-identical output.
* **Why split at all.** `capitalises_ordinary_words` decides a document's
  capitals are untrustworthy when it finds a mid-sentence capital on a stop word,
  on the premise that a capital there was never orthographic. That premise is
  false for a third of the list: it carries months, weekdays, honorifics,
  nationalities, religions and ordinary nouns on purpose — `English` is on it
  because a 34-word paper by an English-language learner had the word masked —
  and every one of those is *correctly* capitalised. On NWP the old signal fired
  on 23 of 56 papers and its evidence included `July`, `Friday`, `Christmas`,
  `Americans`, `Dad` and `School`, the last on four papers where the capital
  belonged to a school's name.
* **The line is orthographic, not thematic**, because a thematic line is an
  argument every new word reopens. Function words, verbs, adverbs, interjections
  and contractions are evidence; nouns, adjectives, numerals and the proper-noun
  categories are not, since English capitalises those inside proper names
  ("Lincoln School", "Great Lakes", "First Baptist"). The two files must stay
  disjoint and their union whole — an overlap puts a correctly-capitalised word
  back into the signal, and a gap narrows the *veto*, which makes the redactor
  more aggressive. Both are asserted in all three ports.
* **`just asset-sync` now prunes.** Copying is not enough when an asset is
  renamed: every vendored directory went on carrying `stop_words.txt`, so a front
  door nobody had updated would have kept loading the pre-split list and passed
  its own count assertion doing it. The manifest check could not see it — it
  compares the manifest against the payload and the payload against the bytes,
  and a file in neither is invisible to both.

### Mid-sentence corroboration ships ON, in all three ports

* **A lone mid-sentence capital is no longer sufficient evidence, in a document
  that capitalises ordinary words.** The existing rule guards the
  sentence-initial bucket, which is 4 of 66 false-positive spans on NWP against
  this one's 41: it guarded the smallest bucket and trusted the largest, which is
  sound for competent prose and backwards for the writing this library is pointed
  at. Built in 0.2.9 and shipped **off**, because the gate it depends on read
  correct English as sloppiness and suppressed `Alvarez` in *"We stayed with the
  Alvarez family in July."* The lexicon split closed that, and the rule is on by
  default in Python, Ruby and TypeScript.
* **Measured, live, on the NWP 56.** 113 spans -> 99. **Zero PII lost, in every
  grade band.** 13 false positives and 1 public entity recovered; precision
  15.9% -> 18.2% (LE 22.9 -> 26.7, UE 15.0 -> 15.8, MS 13.8 -> 14.8, HS 10.3 ->
  13.0); papers damaged for nothing 27/56 -> 23/56. The un-split gate scored 20
  fp and 2 public at the price of the leak; 15 of those 20 survive the correct
  gate, and that is the price of a signal that reads only what it can read.
* **Every gate re-measured and one ratcheted.** Over-fire on `persuade-20` 8.15
  -> **7.40 spans/essay, and the bar moves with it**; all-span carrier recall
  back to 50/50; held-out recall 100% throughout; golden conformance bytes
  unchanged; bare-surname exposure 1.199%, stoplist surname exposure 0.497%.
* **Two conformance corpus texts, because the rule was reachable by nothing.**
  No text in the primitives corpus tripped the gate, so a port could have skipped
  the rule entirely and stayed green — `stray_capitaliser` and
  `orthographic_capitaliser` separate it in both directions, and
  `cases.is_never_capitalised` pins which side of the lexicon each token landed
  on. Verified by removing the rule from Ruby and watching four probes fail.
* **The exposure is unchanged and still stated in a test.** Of the true catches
  the rule leaves intact on NWP, three — `Amy`, `Barry`, `Whitney` — survive on
  the given-name tier alone. Given-name coverage is systematically thinner for
  less common and non-Anglo names, so a surname no tier knows, written once
  mid-sentence in a genuinely sloppy document, is what this leaks, and the
  population it leaks is not a random sample of children.
  `test_a_name_no_tier_knows_is_the_failure_mode` says so where it can fail.

## 0.2.9 — 2026-09-10

### Inflection belongs to the detector, not to a list of pairs somebody remembered

* **Plurals are generated, not hand-written.** The stoplist carried 35
  singular/plural pairs typed by hand, and a capitalised plural nobody had
  thought of was a name candidate: `Sets`, `Parties` and `Buddies` all reach the
  detector on the NWP corpus. `python -m vicary_build lexicon` (`just
  asset-lexicon`) now emits each stop word's bare plural into a generated region
  of `asset/lexicon/stop_words.txt`, by the three regular English rules —
  consonant-`y` takes `ies`, a sibilant takes `es`, everything else takes `s`.
  471 words become 794. **Author singulars only.**
* **Two subtractions, both load-bearing.** A generated form an American bears as
  a census surname is dropped: unguarded, the fold claims 115 more surnames and
  291,488 more bearers — `Mays`, `Downs`, `Wills`, `Peoples` — and pushes
  `stoplist surname exposure` from 0.497% to 0.648%, over the 0.60% bar
  committed the same day. Guarded it costs **+0.000%**, and the shipped list
  still reads 0.497%. A form that is a common given name is dropped for a
  sharper reason: a stop word wins over the given-name tier, so `we` -> `wes`
  would have stopped the redactor ever masking a child called Wes.
* **Build-time, so the runtime stays a set lookup.** The alternative was folding
  the plural at match time, which is three implementations that have to agree
  and needs the census table on the request path to be safe. All three ports
  inherit the behaviour from the vendored asset with **no logic change** —
  conformance and parity confirm it rather than assume it.
* **Inflection is now folded in exactly one place per side.** Possessives stay
  in `_is_stop` / `isStop` / `stop?`, which already strips a trailing clitic
  before the lookup, so `Nazi's` has always been a stop word. Plurals are the
  asset's job. Nothing folds both.
* **A hand-written plural the veto refuses to generate stays hand-written.**
  `brothers`, `days`, `friends`, `schools`, `times`, `ways`, `weeks` and `years`
  are all American surnames, so the generator drops them and the authored list
  keeps them. Eighteen pairs the build now covers were removed, and
  `test_the_built_list_still_carries_every_word_it_used_to` is what makes that
  removal safe rather than hopeful: nothing the list carried before is gone.
* **The generated region has a freshness gate.** `python -m vicary_build
  lexicon` is idempotent, and CI recomposes the file and compares bytes — a
  singular added without regenerating fails there rather than silently leaving
  its plural a name candidate.

## 0.2.8 — 2026-09-10

### A batched pass returns the way back for each field, in all three ports

* **Masking several fields at once was irreversible in the way that matters.**
  `Redactor.redact_outbound_batch` joined the fields, ran one pass and returned
  only the masked strings, so a host could not tell which placeholder belonged
  to which field nor what any of them stood for. A host that wanted to put a
  word back had to fall back to per-field calls and pay the per-call billing the
  batch exists to avoid — the cheap path was also the lossy one. It now returns
  an `OutboundBatch` carrying `restore_maps`, one per input field, positionally
  aligned.
* **The joined document's numbering is preserved.** A field's map is the entries
  whose placeholder survived into that field, split by occurrence rather than
  re-derived — re-running detection per field would renumber, and renumbering is
  the one thing this must not do. So one entity keeps one placeholder across
  every field it appears in, which is what lets a reader match a name in one
  field to the same name in another. A caller must not assume a field's map
  starts at `{NAME_1}`.
* **It unpacks as the historical three-tuple.** `texts, char_units, batched =
  redact_outbound_batch(...)` still works, deliberately: the library has three
  ports and an unknown number of hosts, and a silent arity change would fail at
  the call site rather than at the import.
* **`redact_batch_with_report` / `redactBatchWithReport` in Ruby and
  TypeScript.** The ports had no multi-field call at all, so the capability the
  Python change added had no port-side equivalent. They now carry the same
  contract at the detector layer — `BATCH_SEPARATOR`, one joined pass, per-field
  maps split by occurrence, and the same per-field fallback with `batched =
  false` when the round trip does not hold.
* **Parity is a build result, not a claim.** Six `batch_probes` in
  `conformance/probes.json` — cross-field numbering, an empty field holding its
  slot, the single-non-empty-field branch, the separator-in-the-text fallback,
  multiline fields across the join, and a heading that becomes the first line of
  a joined document rather than of its own. Both ports diff masked bytes, the
  per-field maps AND the round-trip flag against a **fresh** Python `Redactor`;
  fresh matters, because the reference carries notable keeps forward from an
  inbound pass and a used redactor would be answering a question a
  direction-agnostic port cannot be asked. A port could reproduce every byte
  while mis-assigning the maps, and the maps are what a restore reads.
* **What a host does with it, measured.** The grader's Stage-5 feedback shipped
  `{NAME_n}` into 21 `reasoning` and 8 `actionable_suggestion` items across 15
  of 56 papers, with the correctly-restored quote sitting directly above
  carrying the same word in plain text. The prose could not be restored from the
  inbound map, because the two passes number independently: on one paper inbound
  read `Cold` where outbound read `Fall`, so the obvious fix writes the wrong
  word into a student's feedback. These maps are the ones that make it right.

## 0.2.7 — 2026-09-09

### The version sync edits the lock file as JSON, because it is one

* **0.2.6 published to PyPI and RubyGems and FAILED on npm.** Cutting 0.2.6
  taught `tools/version_sync.py` about `typescript/package-lock.json`, which
  restates the version twice and had drifted through three releases. The
  teaching was wrong: two regex declarations anchored on indentation
  (`^      "version": "`), on the reasoning that the depth made them specific.
  Every *dependency's* version sits at that same depth and `re.sub` rewrites
  every match, so the tag shipped a lock claiming `typescript@0.2.6`,
  `@types/node@0.2.6` and `undici-types@0.2.6`. `npm ci` refused the install.
* **Now parsed, not matched.** Two keys set through `json.loads`, every
  dependency untouched, and the file rewritten at npm's own two-space indent so
  a sync is not a whole-file reformat in the release diff.
* **Two guards, because neither existing half could see it.** `just ci` never
  runs `npm ci`, and the paired test asserted only the two keys the change meant
  to move — so a change that moved those two keys *and* three others was green
  locally. `asset/tests/test_version.py` now also asserts that **no lock entry
  wears the repository's own version**, which catches the clobber generically
  rather than by listing today's dependencies.
* 0.2.6 is a usable release on PyPI and RubyGems and does not exist on npm. This
  version is where the three agree again.

## 0.2.6 — 2026-09-09

### An offset can be translated between the redacted and the original text, in all three ports

* **`derive_spans` / `to_original` / `to_redacted`, plus a whole-document
  `original()`.** A host holding masked text and a restore map could not say
  where any replacement came from, so it could not place a highlight on the
  composition the student actually holds: `{NAME_1}` is not the width of the
  name it replaced, and every offset after the first replacement is displaced by
  the cumulative delta. Measured on a 56-paper corpus, redaction fired on 43
  essays and **not one** recorded offset pair on those 43 landed on the original.
* **Nothing in the masker was instrumented.** The public result was already
  dropping the `restore_map` the local classifier computes for its own
  `restore`; carrying it across the boundary is the whole change, because the
  finished text still contains every placeholder, so one left-to-right walk
  accumulating the running delta recovers the original offsets. Round-trip is
  exact on all 43 of 43 intervened essays.
* **An absent or partial map yields no spans rather than wrong ones.** The
  Guardrail arm returns masked bytes and no map; a caller can handle "no spans"
  and cannot detect a wrong offset, so a map covering some placeholders and not
  others is refused wholesale.
* **`conformance/spans.json` — a third spec layer, and the ports check
  themselves against it.** `frames.json` pins what is masked and
  `primitives.json` pins which rule decided it; neither constrains where a
  replacement came from, so a port could reproduce every byte of both and still
  send a highlight to the wrong word. 53 cases: 38 real masker outputs from the
  fixture frames, plus 15 hand-built degenerates including the two where the
  contract is to refuse.
* **The spec carries text above the BMP, because one port can diverge there and
  the other two cannot.** JavaScript offsets count UTF-16 code units where
  Python and Ruby count characters, so a transliterated port is exactly right on
  ASCII and one-per-astral-character wrong above it — and an offset is the one
  output that crosses the language boundary. `spans.ts` therefore works in code
  points; a code-unit implementation fails exactly the three astral cases and
  no others, which is what makes them a check rather than decoration.

## 0.2.5 — 2026-08-13

### The latency gate times the last release HERE, instead of trusting a number from another machine

* **The stored baseline is gone.** 0.2.4 recorded what each port measured on
  `github-ubuntu-latest` and compared the next run against it. That profile is
  not a machine. Thirty-six processes across six of GitHub's own ubuntu-latest
  runners, on **identical code**, spread **67% in Ruby** (6.53 ms on an Intel
  Xeon 6973P-C against 10.63 ms on an EPYC 7763), **26% in Python** and **21% in
  TypeScript** — against an 8% bar. One probe run drew five different CPU models
  from that single label, and two runners of the *same* model still differed by
  26%. So the gate decided releases by which machine the job landed on: it
  red-lit `main` on unchanged code at +8.33%, having already refused RubyGems
  0.2.3 while PyPI and npm took the same commit.
* **In its place, a paired measurement.** `tools/latency_pair.py` checks the
  previous release out of this repository's own history into a worktree, and
  times it and this checkout **alternately on the machine running the gate**,
  counterbalancing the order each round. Every property of that machine is
  common to both sides and cancels. What is left is within-process noise — 0.7%
  in Python, 1.7% in Ruby, 3.3% in TypeScript — so the 8% bar is now several
  times the noise instead of a third of it.
* **That cancellation is measured, not asserted, in all three ports.** Each
  port's gate statistic was run repeatedly against a fixed head and tag, so the
  true value is constant and the spread is the noise: **σ 0.60%** in Python
  (95% CI 0.44–0.93), **0.46%** in Ruby (0.34–0.72) and **1.98%** in TypeScript
  (1.56–2.69). That puts the 8% bar at 13.3, 17.2 and 4.0 sigma respectively,
  where the stored baseline put it at about one *third* of a sigma. Every mean is
  indistinguishable from zero. Ruby's pair turns out nearly four times tighter
  than its single-process noise suggested, so the figures those bars were set
  against were conservative in every port and optimistic in none.
* **Machine cancellation holds against real CPU diversity.** 24 runner
  allocations drew three models (EPYC 7763, EPYC 9V74, Xeon Platinum 8573C). From
  the same runs: Ruby's **absolute** median spreads **31.8%** across them — the
  same axis, and nearly the same size, as the 67% that killed the stored baseline
  — while its **ratio** spreads **0.36 pp**. Python is 19.7% against 0.23 pp.
  With 14 runner groups pooled the between-runner variance component is not
  distinguishable from zero (F = 0.93 on df 13, 14). TypeScript inverts it, which
  explains why the calibrator hurt that port: at ~2 ms the JIT dominates the
  machine, so its absolute figure moves only 0.8% across models while its ratio
  is the noisiest of the three.
* **What the bar does not catch is drift.** +5% per release passes every time and
  compounds to +34% over six releases with nothing ever red. That is inherent to
  comparing against the last release, it is deliberate, and it is noted at each
  port's tolerance constant: this gate is for the step change, not the trend.
* **The comparison is valid everywhere, including a laptop.** Nothing is pinned
  to a runner or a language version any more, because nothing is compared across
  machines. `just latency-pair ruby` makes the gate answerable on any machine;
  without a pair record it reports NOT MEASURED and says why, because one side of
  a comparison is not a gate.
* **Every publish path takes the pair.** `release.yml`, `release-npm.yml` and
  `release-gem.yml` all run it and point the gate at what it wrote —
  `tools/tests/test_release_paths.py` fails if one of them stops. npm 0.2.4
  published having measured 3.616 ms and compared it against nothing, which is
  the same green check as measuring nothing at all.
* **Latency is measured after a full warmup pass over the corpus**, in all three
  ports. TypeScript's first four essays ran at about **twice** their steady-state
  cost while V8 tiered the redaction path up, which put a quarter of the pooled
  samples above steady state and made the estimator depend on when the JIT
  happened to finish. Python and Ruby barely move under it and do it anyway: three
  ports that estimate differently are three different gates.
* **Two cheaper repairs were measured and rejected**, and both are written down
  in `tools/latency_pair.py` so they are not re-proposed. A machine-speed
  calibrator (hash probing, and a regex loop, neither touching vicary code)
  helped Ruby, *hurt* TypeScript, and left 18–25% residual spread. Warmup alone
  only touches the within-runner term, which was never the dominant one.
* Removed: `just latency-baseline` / `latency-baseline-show` and
  `tools/latency_baseline_record.py`. There is nothing to record between releases
  now. `conformance/latency_baseline.json` stays, at `document_version` 2,
  holding the tolerance and the protocol and no measurements — and a test in each
  port fails if measurements reappear in it.

### No release workflow can upload without a tag, and none of the three required one

* **All three publish paths could upload on a `workflow_dispatch` run.** Each
  answers manual dispatch as well as a `v*` tag, and none required the tag before
  reaching a registry. `release.yml` had no guard at all on its publish job;
  `release-npm` and `release-gem` gated their uploads on a probe input being
  *off*, which reads like a guard and is not one, because a probe is opt-in and
  leaving it off is the default. What actually stood in the way was that the
  version already existed on the registry — a coincidence, and one that expires
  the moment a version is bumped before it is tagged. All three now carry
  `startsWith(github.ref, 'refs/tags/v')` on the step that uploads.
* **Asserted per path, against the upload invocation itself** rather than a step
  name, in `tools/tests/test_release_paths.py`. Each of the three assertions was
  confirmed to fail when its own guard is removed, because a guard test that has
  never failed is indistinguishable from one that matches nothing — the first
  draft matched `npm publish` in a *comment* and passed for that reason.
* **The publish paths are now exercised rather than only asserted.** With the
  guard in place a dispatch runs the build, the pair and the gates on the real
  path and stops short of the upload, so all three were run end to end: the pair
  reached a verdict on every one (+0.10% Python, −0.10% Ruby, −0.03% TypeScript)
  and every upload step reported `skipped`, with all three registries still
  serving 0.2.4 afterwards. Before this, `test_release_paths.py` asserted the
  wiring and nothing had ever run it.
* **PyPI can rehearse its credential too, which it could not before.**
  `release.yml` gains a `publish_probe` dispatch input and a job that asks GitHub
  for an ID token with PyPI's own declared audience, exchanges it at
  `/_/oidc/mint-token`, and stops. It runs in the `pypi` environment from this
  same file because the repository, workflow *filename* and environment are
  exactly what PyPI matches the OIDC claims against — a probe run anywhere else
  would prove something about a trust relationship nobody uses. It does not use a
  dry-run mode, for the reason the npm probe already documents: a mode that skips
  the upload generally skips the exchange, so it passes whether or not the
  credential works.
* First run of it: PyPI minted a 285-character upload credential, and the
  `publish` job skipped on the same run. That exchange had never once executed —
  every previous path to it either published or was skipped — so the trust chain
  is now proven rather than assumed, and PyPI still serves 0.2.4.
* `tools/tests/test_release_paths.py` now also asserts every publish path declares
  a boolean probe input, so the asymmetry that left this one unrehearsed cannot
  reopen quietly.

## 0.2.4 — 2026-08-13

### The latency gate asks whether the code got slower, not whether the machine is fast

* **The absolute 10 ms bar is retired.** It was a claim about the machine as much
  as the code, and it split the 0.2.3 release across three registries on one
  commit: `release-gem` runs the gates and refused at 15.3 ms, `release-npm`
  runs them and landed at 9.75 ms so it published, and the PyPI workflow did not
  run them at all so it published too. Which registry got the release was
  decided by which workflow happened to look, not by anything about the build.
* **In its place, a regression bar: ≤ +8% against what this port measured at the
  last release.** Per implementation, never shared — the three ports are 2–4×
  apart in absolute cost on identical hardware, so one number would be a bar for
  whichever port set it. Recorded in `conformance/latency_baseline.json`, which
  ships in no package.
* **The gate refuses to compare rather than compare badly.** A baseline is only
  meaningful against a re-measurement on like hardware: the same commit reads
  ~3.7 ms on a laptop and ~9.2 ms on the CI runner, and Python 3.11 read 12.30 ms
  where 3.13 read 9.10. Both gaps dwarf the bar. So the comparison happens only
  when the run matches the recorded profile — runner, language version and
  corpus — and reports NOT MEASURED by name everywhere else, with the reason
  attached. The number is still measured and still printed; only the verdict is
  withheld.
* **The measured figure is now a pooled median, not a p95.** At n=20 essays a
  p95 *is* the maximum, and a maximum moves on a scheduling pause rather than on
  code. Pooling every essay × every repeat into one 100-sample median cost about
  half the noise: across 48 processes spanning two CI invocations it reproduced
  to CV 1.26% and drifted 0.15% between them, against 2.30% and 2.52% for the
  p95. An unchanged build needs ~5.3% of headroom on the first and ~9.7% on the
  second — so an 8% bar on the old statistic would have failed on code nobody
  touched, which is the same defect in a new place.
* **A calibration workload was tried and dropped**, and it is recorded here
  because it looked obviously right: dividing by a machine-speed benchmark to
  cancel hardware. It drifted 7.17% between the same two invocations while the
  measurement drifted 0.15%, and its own CV was the worst of anything measured.
  Normalising by it would have manufactured a regression out of nothing.
* `LATENCY_REPEATS` is 5 rather than 3 in all three ports, which is where the
  measured gain flattened.

### Every release path runs the same gates

* **`release.yml` now runs the gate suite before publishing**, on the interpreter
  the baseline was recorded against. It never did, which is the direct cause of
  PyPI shipping 0.2.3 while RubyGems refused it. All three registries now
  publish on the same evidence.
* CI sets `VICARY_LATENCY_PROFILE` on exactly one matrix entry per port — Python
  3.13, Node 22, Ruby 3.3 — so the comparison is made once, where it means
  something, and reported everywhere else.

### Added

* `conformance/latency_baseline.json`, and `just latency-baseline` /
  `just latency-baseline-show` to read and write it.
* A per-port suite for the comparison and, mostly, for its refusals —
  `test_latency_baseline.py`, `latencyBaseline.test.ts`,
  `latency_baseline_test.rb`. Each port decides for itself whether a run may be
  compared, so each port tests its own decision.

## 0.2.3 — 2026-08-12

### Every gate is measured on a bare checkout, so "eight of nine" is retired

* **The surname table ships.** `conformance/census/` now carries US surname
  frequencies — all 162,253 rows of the 2010 release, gzipped to 787 KB — so
  bare-surname exposure is measured on any clone and in CI. It never had been:
  the file came from census.gov, and census.gov answers its own documented URL
  with a WAF rejection page under a **200** status, so the gate reported NOT
  MEASURED everywhere but on one machine holding a hand-downloaded copy.
* **Not a sample.** Only two columns are kept — the surname and its bearer count
  — but every row is, so the measured rate is identical to the upstream's: 1.199%
  of 265,667,228 bearers, 792 of 162,253 distinct surnames, in all three ports
  and against both the shipped table and an operator's own file. Truncating the
  tail would have shrunk the numerator and the denominator at once and quietly
  redefined what the 1.25% bar means.
* **The derivation is codified, not a one-off.** `tools/census_build.py` builds it
  from a local Census copy, pins that copy's sha256 in `profile.json`, and every
  port verifies the table's own digest on load — a truncated table is refused
  rather than scored, because a short read reads as a *better* number.
* **No published package grew.** `conformance/` ships in none of the three, as
  before, and the wheel, gem and npm tarball were each checked for the file
  rather than trusted to exclude it.
* **The NOT MEASURED machinery stays and is still tested.** Each port now
  measures the four gates that declare a requirement with their inputs withheld
  *on purpose* and asserts they report NOT MEASURED by name. That case used to be
  reached by the machine happening to lack a file, which meant the guard was
  untested exactly where the data was present.
* `VICARY_EVAL_CENSUS_CSV` still wins when set, for scoring against a newer
  release.

### One version to edit instead of six

* **`just version 0.3.0` writes all five restatements** from the root `VERSION`.
  The number cannot be *read* from one place at runtime — every file carrying it
  is read where the repository root is not, an installed wheel, gem or npm
  tarball, or a build backend running before any of our code does — so it is
  written to five from one. `tools/version_sync.py` does it.
* `asset/tests/test_version.py` already failed on drift and still does, with
  `typescript/src/version.ts` added to what it checks. It deliberately does not
  import the writer's table: a shared list means one wrong pattern writes a file
  and then agrees with itself about it.

### Fixed

* `just py-build` died on a fresh clone with `No module named twine` — the `dev`
  extra installed `build` but not the `twine` its own build recipe then runs.
* `gem build` warned that `homepage_uri` and `source_code_uri` carried one URI,
  which rubygems.org renders only the first of. Each front door now declares the
  same three links — repository, changelog, issue tracker — with no key repeating
  another's value. npm keeps its `repository` object, which is read structurally
  for provenance and `directory` rather than rendered as a duplicate link.

## 0.2.2 — 2026-08-12

### The reference port measures the corpus it is the reference for

* **Python measured five of nine on a bare checkout while TypeScript and Ruby
  measured eight.** The previous release's headline — "a fresh checkout measures
  eight of nine" — was true for the two ports and false for the one they check
  themselves against. `load_essays()` had been taught to resolve the shipped
  corpus, but the gate fixture still guarded on `VICARY_EVAL_CORPUS_TSV`, so it
  reported NEEDS corpus against twenty essays in the repository. The guard now
  asks the question the other two ports ask — is the corpus that *resolves* one
  this checkout can read — and all three measure eight of nine bare, nine of nine
  with the Census file.
* **The gate report names the corpus it measured.** Two gates carry a per-corpus
  bar, so `over-fire on prose 8.150 <= 8.15 PASS` was a number filed under no
  corpus at all: on ASAP-AES the same gate reads 0.609 against 0.61. All three
  report headers now print the corpus id.

### The latency gate stops flipping on unchanged code

* **At n=20, p95 across essays *is* the maximum**, so one timed sample per essay
  asked "did a pause land in any of twenty calls" and answered a `<=` gate with
  it. Five consecutive Ruby runs of unchanged code gave 13.8, 7.4, 13.1, 7.7 and
  6.8 ms against a 10 ms bar — two failures in five, bimodal at 2x rather than
  noisy.
* **Each essay is now redacted three times and the median recorded**, identically
  in all three ports, before the cross-essay p95. Over 28 runs since, Ruby ranges
  5.8–8.7 ms with a single 10.6 ms exceedance; Python 5.4–5.7; TypeScript
  1.3–2.0. A pause now has to hit the same essay twice to move the number.
* **The bar's rationale in `gates.json` states the envelope**, because the figure
  is a claim about the length of the work — warm CPU, no network, asset load
  excluded — and not a tail-latency claim about a deployed service.

### Fixed

* Ruby passed `bar:` twice to `GateMeasurement.new`, warning on every gates run
  and silently discarding the first.
* Docs across the justfile, both READMEs and two port module headers still said
  four of nine gates need unshipped data. One does: the Census file.

### `persuade-20` is the default, and a fresh checkout measures eight of nine gates

* **Five of nine became eight of nine.** With no operator setup at all, a clone
  now measures held-out recall, KEEP precision, round-trip, unaccounted
  violations, asset entries **and the three corpus gates**. Only bare-surname
  exposure still needs a file no package ships.
* **`operator_default` still points at ASAP-AES**, so a machine with
  `VICARY_EVAL_CORPUS_TSV` configured keeps measuring the corpus it has always
  measured and does not change its answer because this landed.
* **The over-fire bar is per corpus now**, because it is the only gate whose bar
  describes the *prose* rather than the detector: 8.15 spans/essay on PERSUADE
  against 0.61 on ASAP-AES set 8. One is source-based argumentative writing that
  names `Venus`, `Vauban` and `Paris` constantly; the other is a personal
  narrative whose names were already `@PERSON` tokens. A single bar loose enough
  for the first retires the gate on the second. `bar` stays as the fallback for an
  unregistered corpus and is deliberately the tighter of the two.
* **TypeScript and Ruby read a shipped corpus.** Both had the registry and could
  resolve ids, but only Python could load `essays.json`, so pointing the default
  at a shipped corpus would have left two of three ports reporting NEEDS corpus on
  the gates it was shipped to make measurable. Both now verify every essay against
  the digest the profile pins, as the reference does.
* **Doing that exposed a dialect divergence worth one over-fire span.**
  `SENTENCE_BREAK` matches empty at offset 0; Python's `re` then retries a
  non-empty match at that same offset before advancing, while `matchAll` and
  Ruby's scan move past it. On an essay opening `"Pedestrian, bicycle, private
  cars…` the two ports never recorded the sentence start at offset 1, `Pedestrian`
  lost the sentence-initial discount its capital is owed, and both masked it —
  164 spans against Python's 163. It had been true since the ports were written
  and was invisible for exactly as long as they could not read this corpus.

### The lowercase leak `persuade-20` found is closed, in all three ports

* **Carrier recall on `persuade-20` goes 16/19 to 19/19, with no precision cost.**
  Over-firing is unchanged at 8.15 spans/essay and every ASAP-AES figure is
  untouched, so this is recall bought with nothing.
* **Two root causes, either one sufficient on its own.** An `INCONSISTENT`
  writer's lowercase route requires corroboration — the same word written
  capitalised mid-sentence somewhere in the document — and both failures were in
  how that testimony was gathered. The gate consulted only the span's **first
  token**, so a document that capitalises the *surname* of the same person
  corroborated nothing; `corroborated` had already settled that question the
  other way and this channel never adopted it. And `_SENTENCE_BREAK` read the
  period in **"Mrs. Okonkwo"** as a sentence end, putting `Okonkwo` in
  sentence-initial position — where a capital is orthographically required and
  proves nothing — which discarded the document's only testimony about that
  surname. An honorific is the exact case where the capital that follows is most
  likely to be a name, so reading it as a sentence start inverts the signal.
* **The earlier attribution was incomplete.** One of the three misses was filed
  against the carrier-injection artifact below. It had two independent sufficient
  causes, and fixing either closes it.

### A malformed injection point is refused rather than measured

* **Every `.` is not a sentence end, and the carrier harness treated it as one.**
  A frame landed inside "U.S." and split an essay into `cars in the U.` + frame +
  `S. has gone down`. That is not a harder test of the detector, it is different
  text than the gate claims to measure. `injection_points` now steps over a
  closing quote, then refuses a period with no whitespace after it, nothing after
  it, a lowercase continuation, or a known abbreviation or initial before it —
  **165 malformed points on ASAP-AES and 69 on `persuade-20` go to zero.**
* **The guard was not loose, it was guarding the wrong number.** It required
  `per_essay + 1` usable points while drawing from `stops[1:-1]`, a population two
  shorter.
* **Two ASAP-AES essays are now declared unusable rather than silently dropped.**
  Both are written with no space after their full stops — "skateboarding.Laughed",
  "Interesting fly.It was" — and offer nowhere to cut in. `carrier.json` names
  them and why, and **all three ports now reconcile carried + named against the
  corpus supplied.** The existing check compares cases built against cases
  planned, which a plan that quietly lost ten essays satisfies perfectly; that was
  unreachable while a plan always covered its whole corpus and became reachable
  the moment a short plan was legitimate.
* **The over-fire bar moves 0.60 to 0.61, and it is arithmetic rather than
  slack.** The same detector removed the same spans from the same prose: 15 spans
  over 25 essays became 14 over 23, because the two essays that left contributed
  one span between them. Only the denominator moved. Held-out recall stays 100%
  and held-out carrier spans go 29 to 24 with the two essays.

### A corpus is now declared rather than assumed, and one of them ships

* **The three corpus gates were unmeasurable on any machine but one.** They need
  real student prose, and the prose was ASAP-AES — not redistributable, reached
  through an environment variable pointing at the operator's own copy. On every
  other checkout, CI included, four of nine gates reported NOT MEASURED, and a
  board of five greens and four blanks reads very much like a board of nine.
* **`conformance/corpora/` declares corpora; `persuade-20` ships twenty essays.**
  PERSUADE 2.0 is the closest available match — argumentative essays by US
  students in grades 6-12, anonymised upstream the same way ASAP-AES is, with
  placeholder tokens standing in for names. Its copyright holder licenses it
  CC BY 4.0. A widely-mirrored academic copy of the same data says CC BY-NC-SA
  4.0 instead; we rely on the holder's grant and the disagreement is written into
  the shipped `NOTICE` rather than resolved silently.
* **The selection rule is load-bearing, and the obvious rule was wrong.** Taking
  the first twenty essays gives a median of 1,607 characters against ASAP-AES set
  8's 3,421. Latency p95 scales with the text it walks and Ruby sits at 8.8-9.9 ms
  against a 10 ms bar, so a shorter corpus would have halved the measured latency
  and turned the one gate that constrains a port into a formality — with every
  number still reading green. The band is therefore ASAP-AES set 8's own
  first-quartile-to-maximum char range, giving a mean of 3,336 against that
  baseline's 3,291. Within the band nothing is hand-picked, and
  `tools/persuade_build.py` reproduces the selection from an upstream whose digest
  it pins.
* **What was welded in is now read off a profile:** the essay set, the row limit,
  the column names and the file encoding. `VICARY_EVAL_CORPUS` names a corpus
  outright; failing that a configured `VICARY_EVAL_CORPUS_TSV` keeps an operator
  on ASAP-AES, so the machine that has always measured it does not change its
  answer because this landed; failing both, the registry default applies.
* **`carrier.json` and `measured.json` are keyed by corpus id** (both bumped to
  `document_version` 2). Offsets are character positions into specific essays, so
  there is no such thing as one that means anything in two corpora — and two of
  the three corpus gates are properties of the prose, not the detector. An
  unkeyed block invited measuring a second corpus and reading the difference from
  the first as a port regression. Both readers refuse an unknown version rather
  than finding no `cases` and building zero carrier essays, which in a `<=` gate
  is the most comfortable pass on the board.
* **Regeneration merges rather than replaces.** A machine without the operator's
  ASAP-AES copy can rebuild the shipped corpus's plan, and must not delete the
  baseline it cannot rebuild as a side effect. Every skipped corpus says so on
  stdout.
* **The ASAP-AES path is byte-identical.** Its 25 essays load exactly as
  `load_set8` returned them, its recorded plan was carried across verbatim, and
  re-measuring reproduces all seven published figures and the carrier-text digest.

### What the new corpus found, which ASAP-AES could not

* **`persuade-20` is not yet the default, because it fails a gate.** Carrier recall
  is 16/19 (84.2%) against a 100% bar. Shipping it as the default would put a red
  gate on main, so the corpus, its plan and its measured baseline all land now —
  visible and reproducible — and the default flips once the leak is closed.
* **Two of the three misses are a real leak; one was the harness.** `build_cases`
  treats every `.` as a sentence end, so one frame was injected inside "U.S.":
  `cars in the U.` + frame + `S. has gone down`. That flaw is pre-existing and
  worse on ASAP-AES — **14 of its 75 injection points** against 4 of 60 here.
  Beside it, the guard requires `per_essay + 1` sentence ends but then samples
  from `stops[1:-1]`, which needs `+ 2`.
* **The remaining two are the all-lowercase name `terrence okonkwo`, and they are
  not the same failure.** Both corpora exercise the same 15 frames, and this one
  passes 2/2 on ASAP-AES, so it is context rather than coverage. Splitting them by
  `capitalisation_habit`: one essay reads `CONSISTENT`, which withdraws the
  permissive lowercase route by design and is the documented precision trade. The
  other reads `INCONSISTENT` — the route is available, the document contains a
  cleanly-injected capitalised `Okonkwo`, and it still leaks. That one is a defect,
  and the token rule behind it is not yet identified.
* **Over-firing is 8.15 spans/essay here against ASAP-AES's 0.60, and that is the
  prose.** The surfaces are `Venus` (11), `Vauban` (4), `Paris` (4), `Earth` (3),
  `Science Olympiad`, `Mathcounts`, `Georgia's Hands-Free Law`. PERSUADE's prompts
  are source-based, so the essays name real-world entities constantly; ASAP-AES set
  8 is a personal narrative whose names were already `@PERSON` tokens. It is the
  clearest possible case for a per-corpus bar, and setting one is part of the
  default flip rather than this change.

### All three ports measure all nine gates

* **The three corpus gates were Python's alone; now every port measures them.**
  TypeScript and Ruby had no corpus machinery at all. Both now load the operator's
  corpus, rebuild the carrier essays, and measure held-out carrier recall,
  over-firing on real prose and their own latency. With both data files
  configured every port reports **9 of 9 holding**.
* **They agree on the two gates that are properties of the detector, exactly**:
  100% carrier recall (29/29 held-out REDACT spans) and 0.60 over-fired spans per
  essay (15 across 25) in all three.
* **They differ on the one that is a property of the language, which is the point
  of porting it.** Latency p95: TypeScript 2.1–2.6 ms, Python 4.0–4.2 ms, **Ruby
  8.8–9.9 ms against a ≤ 10 ms bar**. Python's number said nothing about Ruby's,
  and Ruby turns out to run nearest the bar by a wide margin — a live constraint
  on that port rather than a formality.
* **`conformance/carrier.json` records where each frame is injected**, so three
  languages build byte-identical carrier text without three copies of MT19937.
  Each port asserts the sha256 of the 25 injected essays, which is the assertion
  that makes the agreement mean anything: injecting the same frames at different
  offsets still yields 29/29 and 15 spans, so the metrics alone would not have
  caught it. The file carries ids, digests, offsets and counts — never essay
  text — and every port verifies an essay against its digest before using an
  offset into it.
* **The one-time asset load is now excluded from latency in all three ports.**
  Loading 360,793 entries costs ~84 ms in Python and ~207 ms in Ruby, and
  whichever essay ran first paid all of it; at n=25 that one sample sits at or
  above p95 and set the gate's answer by itself. The same Python code reported
  3.1 ms or 4.0 ms depending only on whether something earlier in the process had
  touched the asset. Ruby read 14.3 ms cold against its 10 ms bar and 7.6 ms warm.
* **A corpus that matches the plan only partly is refused, not measured.** Found
  by pointing the harness at a one-essay TSV: it built zero cases and reported
  over-firing and latency as **0.0**, which in a `<=` gate is the most
  comfortable pass on the board — two gates went green on no data at all, and the
  scoreboard said "7 of 8 hold". All three ports now require every planned essay
  or none, and say which are missing.
* **The ASAP-token split in the over-fire metric is currently inert, and now says
  so.** The 25 gate essays carry 713 `@`-tokens, 28.5 per essay, and the redactor
  rewrites none of them; deleting the split changes no gate number. The docstring
  claiming the `{USERNAME}` pattern "does exactly that to every `@`-token in the
  corpus, at ~22 per essay" was stale. It stays, because the leg it guards is one
  pattern change from returning — but a green suite no longer implies it is
  load-bearing.

### All nine gates measured at once, and what the corpus three actually sit on

* **The three corpus gates now have their envelope recorded**, having been run
  against ASAP-AES set 8 rather than quoted from an earlier operator run. With
  both the corpus and the census file configured, Python measures and passes all
  nine. The sample is the first 25 essays in file order — reproducible, not
  sampled.
* **The over-fire gate passes with zero margin, which the table hid.** 15
  over-fired spans across 25 essays is exactly 0.60 against a bar of ≤ 0.60; one
  more span anywhere reads 0.64 and fails. It is deterministic across seven runs,
  so this is a knife-edge rather than noise, and worth knowing before the next
  tier lands.
* **Latency p95 is a band, not the 3.4 ms the README quoted.** 3.1–3.5 ms over
  seven warm runs and ~4.1 ms cold, against a 10 ms bar. The old figure sits
  inside the band; it just was not the whole of it.

### The census gate goes from one port's skip to three ports' number

* **The bare-surname gate had never once been measured by a run of this
  repository.** Python carried the machinery and skipped, because nothing pointed
  `VICARY_EVAL_CENSUS_CSV` anywhere; TypeScript and Ruby carried no machinery at
  all and hard-coded every `requires` gate to `NOT MEASURED` regardless of what a
  caller supplied. The 1.20% in the README came from an operator run nobody could
  reproduce from the repo. All three now measure it, and their reports are
  byte-identical — same sha256 over the rendered block: 162,253 surnames scored,
  792 matched, 1.20% population-weighted (3,185,816 of 265,667,228 bearers).
* **A satisfied requirement buys exactly one gate.** Operator-supplied values
  live in a map separate from the fixture-derived ones in all three ports, so
  nothing computed from the 54 frames can be printed under a gate that asked for
  a corpus. Supplying the census file takes the board from five of nine to six of
  nine and leaves the three corpus gates `NOT MEASURED` — asserted by a test, not
  by intent. The scoreboard reads `FROM census` where it used to read
  `NEEDS census`, so a measured gate never looks like it is still waiting.
* **The `.zip` is refused by name in the two ports that cannot read one.** Neither
  Node's nor Ruby's standard library has a zip reader, and the failure that
  matters is not the crash — it is a binary read parsed as CSV yielding zero rows,
  which is a *lower* exposure than the truth. Both also refuse a file parsing to
  under 100,000 rows, for the same one-directional reason the builder does.
* **Two of three mutations moved the number; the third is inert and now known to
  be.** Dropping the demonym tier moves 1.1992% → 1.1718%, and counting the
  `ALL OTHER NAMES` aggregate row moves it → 1.0800%, identically in both new
  ports. Removing the single-token filter on `place` moves nothing at all: no
  census key contains a space, so the 25,115 multi-token place entries it excludes
  could never have matched one. The filter is defensive, not load-bearing.
* **`fetch_census_surnames()` no longer reaches census.gov.** The host now answers
  the documented URL with HTTP **200** and a WAF rejection page in the body, under
  any User-Agent — so the fallback returns 247 bytes of HTML that a status check
  reads as success. The local-copy path is unaffected, and is what the gate uses.

### Ruby measures five of the nine gates, closing the last parity gap

* **The gem printed `NOT MEASURED` for all nine gates.** TypeScript measured five
  and Ruby measured none, so "parity" held at the frame level and stopped there:
  the gem reproduced all 38 masking-required frames while saying nothing about
  recall, precision, round-trip, unaccounted violations or the asset. `Vicary::Gates`
  now measures the same five TypeScript does, and reports the same values Python
  does — 16/16 held-out REDACT spans, 21/21 KEEP spans intact, 54/54 frames
  restoring exactly, one violation and it the accounted-for `Robinson` keep, and
  360,793 asset entries.
* **Measured, not read.** The spec carries `aligns` and `mapping` per frame,
  computed by the reference, and quoting them would have made the gem's gate
  report a restatement of Python's. The span-to-placeholder mapping is recovered
  from the port's own output by chunk matching instead, so the masker is never the
  witness for its own redaction.
* **Two hazards that only exist in Ruby, both now covered by a test that fails
  without the guard.** `String#split` drops trailing empty fields where
  JavaScript's keeps them, which silently shortens the chunk list and makes a
  placeholder ending a sentence recover the wrong region — hence `split(re, -1)`.
  And Ruby's `^`/`$` match at every line boundary with no opt-out, so a
  line-anchored reconstruction reports a clean alignment while a whole line of the
  essay is missing; the pattern is anchored with `\A`/`\z` at both ends. Neither
  is reachable from the fixture, which is single-line.
* **The four gates needing an essay corpus or the Census file stay
  `NOT MEASURED`, and are asserted to stay that way** — never given a value, not
  even 0, which in a `<=` gate would read as the most comfortable pass on the
  board.
* **`just gates` now runs every port present, not only Python.** It claimed "the
  nine, in every language present" while running one. `npm run gates` and
  `rake gates` are its per-port entry points.

### The npm credential is proven before a release depends on it

* **Every run of the npm publish step had either failed or been skipped**, so the
  OIDC trusted-publishing credential the workflow now relies on had never once
  succeeded, and the first thing that would have found out is a real release.
  `release-npm.yml` takes `publish_probe=true`, which mints the ID token, exchanges
  it against the registry for a publish credential, and stops.
* **It does not use `npm publish --dry-run`,** which looks like the obvious probe
  and is a false green: npm calls the exchange unconditionally before any dry-run
  branch, but `oidc.js` is documented to never throw — every failure path logs at
  verbose and returns `undefined`, leaving the credential simply unset. The failure
  surfaces only on upload, and a dry run never uploads. The probe makes the two
  HTTP calls itself, where a refusal is a hard failure it can see.
* **Run, and the credential is confirmed good.** The exchange issued a token for
  `@bwthomas/vicary` and the registry still serves only `0.2.1`, so nothing was
  published — the trusted publisher was unverified until this run. Getting there
  cost one round trip: the endpoint answers `201`, because it *mints* a credential,
  and demanding exactly `200` reported a correct configuration as `REFUSED` while
  printing the token it had just been issued into a public log. It accepts 2xx and
  treats the token's presence as the proof, and it now redacts a `token` field
  before printing any body — including on the path that is not supposed to have
  one.

## 0.2.1 — 2026-08-11

The Ruby gem published, exercising the published artifact found an email that came
apart instead of masking, and the npm package went out scoped.

All three front doors carry this version. 0.2.0 shipped to PyPI and RubyGems with
the email defect below and **should be skipped**; there is no 0.2.0 on npm.

### An email or URL carrying the writer's own name masks whole

* **A school-issued address was shredded rather than masked.** Identity
  interpolation is a literal-name substitution and it ran ahead of every
  structured pattern, so `marguerite.delacroix-whitfield@westfieldhigh.k12.oh.us`
  came out as `{NAME_2}.{NAME_1}{USERNAME_1}.k12.oh.us` — four placeholders of
  three wrong kinds, the domain tail `.k12.oh.us` left in the clear, and a span
  the round trip could not restore. Not a leak of the name or the address, and
  that is exactly why it survived: every presence-based check passes on it.
  `first.last@district.org` is the ordinary shape of a school address, so this was
  the common case, not the corner.
* **EMAIL and URL now run before identity interpolation; everything else still
  runs after.** The asymmetry is the argument. Both patterns are anchored on
  structure a name cannot supply — EMAIL needs an `@` and a dotted TLD, URL needs
  a scheme or a `www.` — so neither can reach into prose and take a bare surname
  out of it, while ADDRESS (four capitalised words before a street suffix) plainly
  can and therefore still follows identity.
* **No existing frame's output moved.** Numbering is per kind, so `{EMAIL_1}` is
  the first email whether emails are matched before or after names; the golden
  regenerated with 53 insertions and one deletion, that deletion being the fixture
  version. The old `structured-email` frame could not have caught this — its local
  part is `m.delacroix2011`, abbreviated and digit-suffixed, so no token in it
  equals the writer's name and the ordering never mattered.
* **Two frames added, so the fixture is 54 and the masking-required bar is 38** —
  the email and the URL, both pinned in Python, TypeScript and Ruby, plus unit
  pins on both directions of the ordering. Fixture version `2026-08-11.2`.
* **The reference had it too.** Found by running the *published* gem, then
  reproduced against the Python arm before touching either port, so the fix landed
  in the reference first and the ports followed its bytes rather than each other's.

### One narrative, at the root

* **The full narrative moved from `python/README.md` up to the repository
  README**, which is what that file said would happen when the second front door
  shipped. All three package READMEs are now the same shape — install, call,
  check, and a link up — so there is one description of the detector instead of
  three that drift. PyPI renders the shorter Python front door as a result.
* **Two documented numbers were wrong and are now reconciled against
  `conformance/gates.json` rather than carried forward.** The measurement table
  cited fixture `2026-08-06.3` and an over-firing bar of ≤ 0.72 spans/essay; the
  bar has been 0.6 since the SSA births change, which the 0.2.0 notes describe
  and the table had not caught up with. The five corpus-free gates and the four
  needing operator data are now separate tables, because a single table listing
  both invites reading CI as having measured all nine.

### The npm package is published, scoped

* **`@bwthomas/vicary` on npm.** npm's typosquat filter refuses the unscoped
  `vicary` as too similar to the existing `vary`, and the name is owned by nobody,
  so a 404 lookup reads as available and is not. The scope is interim — an appeal
  for the bare name is open — and it makes npm the one front door whose import
  path differs from `vicary`.
* **No token in the repository.** The old `NPM_TOKEN` was a classic Publish token
  that demands a 2FA OTP CI cannot supply; it is deleted from npm and from this
  repository. `release-npm.yml` now authenticates by OIDC trusted publishing, on
  Node 24 with npm upgraded past 11.5.1 — npm 10.x does not attempt the OIDC
  exchange at all and fails as though the credential were wrong.
* **0.2.1 was published by hand**, because npm configures trusted publishing on a
  package's settings page and so cannot pre-authorize a package that does not yet
  exist. It therefore carries no provenance attestation; every later version does.
  The workflow now asks the registry before publishing and skips a version already
  served, which is the one seam that hand-publishing the first version creates.
* **`npm pack --json` changed shape in npm 12** — an array of one entry up to
  npm 11, an object keyed by package name from 12 on — so upgrading npm to reach
  the OIDC minimum broke the step that checks the tarball carries the gazetteer.
  It reads both shapes now and fails loudly on a third, because "no files" and
  "cannot see the files" must not reach the same conclusion when the conclusion is
  whether the asset shipped.

### The gem is published

* **`vicary 0.2.0` is on RubyGems**, via trusted publishing with no API key in the
  repository. The push probe ran first and ended in the authenticated 403 it is
  designed to provoke, which is what established that the publisher's repository,
  workflow filename, environment and audience claims all match before a real push
  depended on them.

## 0.2.0 — 2026-08-11

The build mechanism left the Python package, so the shared asset is shared rather
than borrowed; a hometown named after a park stops leaking; and two identity
patterns that had never matched anything now do.

**Breaking for anybody who imported `vicary.build` or ran `vicary-assets fetch`.**
Neither exists. Rebuilding the gazetteer is `just asset-fetch` from a checkout.

**Three deliberate changes to detector output since 0.1.1**, described below: a
span that is both a known settlement and landmark-shaped is now redacted rather
than kept; a settlement carrying an organisation suffix types `{LOCATION}` rather
than `{ORGANIZATION}`; and a sentence-initial possessive can be vouched for by the
writer's own capitalisation. Only the first changes any *verdict*. No conformance
frame's masked output moved for any of the three.

### A hometown that ends in a landmark suffix is redacted, not kept

* **383 real settlements were being kept because their names end in a landmark
  suffix.** `is_public_landmark` is a pure suffix rule, and it was consulted
  *before* the settlement tier with an unconditional keep. The gazetteer's own
  settlement tier holds 391 multi-token entries whose last token is a landmark
  suffix — 8 independently notable, so 383 real towns — and a student's hometown
  leaked whenever it was named after a park, lake, valley or falls: park 94,
  lake 82, valley 60, falls 49, island 32, river 30, mountain 12, gardens 12.
  "Allen Park", "Avon Lake" and "Asbury Park" all passed through untouched while
  "Akron" in the same sentence masked correctly.
* **Classification is now a tag set plus one ordered precedence table**, rather
  than an `if` order split across two functions. A span carries every tag its
  evidence supports — `LOCATION`, `ORGANIZATION`, `LANDMARK`, `PERSON` — and the
  first matching row of the table decides both the mask/keep verdict and the
  placeholder. One principle orders it: a lookup beats a guess, and a guess that
  masks beats a guess that keeps.
* **A town whose name ends in an organisation suffix now types `{LOCATION}`, not
  `{ORGANIZATION}`.** Same principle: the settlement tier is an *exact* lookup,
  an org suffix is a guess from a word ending. Of the 16 tier entries carrying
  both, 12 are ordinary towns — Falls Church, Cut Bank, Union, Agency, College,
  Council, Mount Union, West Union, New Market, East New Market, Country Club,
  South Bank — and 4 are tier noise. Both rows mask either way, so nothing about
  *whether* a span is redacted changed; no conformance frame's output moved. It
  costs the ordinary case nothing, because "Progressive Insurance" is in nobody's
  settlement tier.
* **A landmark the tiers do not know is still kept.** The suffix rule is a
  backstop, and it is unchanged where it is the only evidence: "Lincoln Memorial"
  and "Grand Canyon" are not in the settlement tier and are notable in their own
  right.
* **Nothing changes for a caller that wires no settlement oracle.** Without one
  the `LOCATION` tag is unreachable, so the table resolves exactly as before.
* **The table ships as spec data.** `conformance/primitives.json` carries the rows
  themselves plus a `masks_with_settlement` section, because this is the one part
  of the detector a port can get wrong while passing every frame — reordering two
  rows changes which spans survive, and only a colliding span can tell. The frame
  set had no colliding span for the detector's whole life, which is exactly how
  this survived; `intersect-hometown-that-ends-in-a-landmark-suffix` is now one.
* **The two suffix lists the table reads ship as spec data too**, for the same
  reason and a measured one. `primitives.json` now carries `suffixes.organization`
  (46 entries) and `suffixes.landmark` (36) in full, and each port asserts its own
  set against them. The token lists reach only 3 of 46 organisation suffixes and 3
  of 36 landmark suffixes — `inc`, `school`, `church` and `library`, `memorial`,
  `park` — so every other entry was hand-transliterated and checked by nothing:
  deleting `hospital` or `valley` from the TypeScript set left all 179 other tests
  green, which is how it was confirmed. A port short one suffix keeps a town or
  masks a landmark in prose the fixture happens not to contain. Counts alone would
  not close it either — 46 entries with one misspelled is still a kept town. No
  detector output changed; this pins data that was already identical.

### Every hand-typed list in candidate generation is now spec data

* **`word_lists` carries the honorifics (32), particles (19) and clitics (16)**,
  and each port compares its own **in order**. The spec's inputs exercise 7, 3 and
  2 of them respectively, so most of each was checked by nothing — the same hole
  the suffix lists had, in the stoplist and heading path rather than the
  classification one.
* **Order is compared, not just membership**, because it is load-bearing here in a
  way it is not for the suffix sets: honorifics and particles are joined into
  regex alternations where branch order decides which alternative matches first,
  and `withoutClitic` strips the first clitic that matches. Swapping `"Mr"` and
  `"Mrs"` fails this assertion and nothing else, which is how that was confirmed.

### The Ruby detector is ported: 0 of 36 to 36 of 36

* **`Vicary.redact` does the deciding**, through the same two passes in the same
  order as the reference — the identity and structured pass, then candidate
  generation, through one minter. `candidates.rb`, `structured.rb` and
  `minter.rb` are new; `redact.rb` stopped raising `NotPortedError`. 52 of 52
  frames byte-identical, placeholder numbering included.
* **The restore map is checked, not just the masked bytes.** The Ruby
  conformance suite compared `masked` alone, so a port could number correctly and
  be unable to put the words back. It now asserts placeholders in the golden's
  order of first appearance, and that `Vicary.restore` returns every frame's
  original bytes.
* **`primitives_test.rb` reads `conformance/primitives.json`** — forty-odd
  primitives over the shared corpus, 2,526 assertions, with the completeness
  check that fails when the spec carries a section this port does not check.

### Three layers of checking, because the frames catch one mutation in eleven

* **Measured on the finished port rather than argued.** Eleven deliberate
  mutations to `candidates.rb`: reversed sort ties, swapped precedence rows, a
  wrong corroborating tier, a deleted organisation suffix, reordered honorifics,
  a disabled apostrophe trim, `ALLCAPS_RUN` at 99, `LOWERCASE_MIN_TOKENS` at 1,
  and three anchor changes. **The 36 conformance frames caught one.** The
  primitives spec caught seven. Three were inert — two provably so, and both are
  recorded where somebody would otherwise "fix" them.
* **The eleventh was real and both corpora were blind to it.** Writing `\z` as
  the idiomatic Ruby `$` in `RELATION_ATTACHED_BEFORE` attaches "my cousin" on
  one line to a name on the next, and leaves every frame and every primitive
  green — because both corpora are single-line and the rule only diverges across
  a newline. The same hazard sits in `ZIP`, where `$` masks any five-digit number
  ending a line of a hard-wrapped essay.
* **So `rake redaction_parity` runs both implementations over prose neither
  corpus contains and diffs the bytes**, and `test/dialect_test.rb` pins each
  Ruby-versus-Python regex difference *in both directions* — that the pattern as
  written gives the reference answer, and that the idiomatic spelling gives a
  different one. An assertion that only pinned the current answer would still
  pass once the difference evaporated, and then it would be guarding nothing.
* **One inherited comment was wrong and is corrected.** The TypeScript port
  spells its word boundaries out because *JavaScript's* `\b` is ASCII-only. Ruby's
  is Unicode-aware and already agrees with Python; carrying the rationale across
  unchecked would have stated something false about Ruby. The lookarounds stay —
  they are the form the shared spec pins — but as belt-and-braces, and the test
  says which.

### The gem's push path is proven without publishing a vicary that cannot redact

* **`release-gem.yml` takes a `push_probe` input.** It runs the same workflow
  file, in the same environment, with the same OIDC claims a release uses, mints
  a real short-lived credential, and attempts a `gem push` that rubygems.org's own
  authorization code is *required* to refuse: `Pusher#authorize` clears a
  trusted-publisher key by exactly two routes, and a gem name no pending publisher
  claims closes both. The probe asserts the refusal is the authenticated one (403
  at the ownership check) rather than the unauthenticated one (401), so a
  misconfigured publisher cannot read as a pass.
* **It cannot publish by accident for three independent reasons**: the server
  refuses it, the probe gem is built under `RUNNER_TEMP` where the publish step's
  `vicary-*.gem` glob cannot reach it, and the publish steps are skipped outright
  in probe mode.
* **The conformance publish gate left workflow shell for
  `scripts/release_gate.rb`**, reading the scoreboard object the harness returns
  instead of scraping a column out of a human-readable report — and
  `test/release_test.rb` now drives its *allow* branch, which no run in this
  repository had ever reached. A gate that has only ever refused is
  indistinguishable from one that is stuck shut.
* **The post-push registry check left it too**, for `scripts/registry_serves.rb`,
  so "the version is not published yet" and "I could not read the registry" stop
  being the same output. The shell it replaces ended in `|| true`.
* **The `v*` tag trigger is restored in `release-gem.yml`**, the deal its own
  comment described: it comes back in the commit that raises the ratchet to 36 of
  36. The gate is unchanged; the number moved.

### TypeScript measures five of the nine gates, and the tag trigger comes back

* **`gates.ts` measures every gate needing no operator-supplied data** — held-out
  recall, KEEP precision, round-trip, unaccounted violations, asset entries — and
  all five hold. Recovered from the port's own output by chunk alignment, not read
  out of the golden: the spec already carries `aligns` and `mapping`, and quoting
  those back would make the port's gate report a restatement of Python's.
* **Reconciled against `pytest tests/test_gates.py -s`**, counts and all: 16/16
  held-out spans, 21/21 KEEP spans, 52/52 frames round-tripping, 0 unaccounted
  violations, 360,793 asset entries. 100% of a wrong denominator is still 100%,
  so the denominators are asserted too.
* **The four gates that need a corpus or the Census file stay `NOT MEASURED`**,
  printed per gate and asserted to stay that way. Five of nine held is a different
  statement from nine of nine, and a gate quietly reduced out of the denominator
  is how the second becomes the first without anybody deciding it should.
* **The accepted-violation list is an exact set, and its staleness check came
  with it.** `leak NAME:Robinson` is the one documented, deliberately unpaid cost.
  A violation that stops occurring fails the build too, so a fixed defect cannot
  leave an exemption behind to shelter the next defect of the same shape.
* **The `v*` tag trigger is restored in `release-npm.yml`.** It was removed
  because the conformance gate would have refused on every tag while the port was
  unfinished, making every Python release show a permanent red check. The gate
  itself is unchanged and still reads the number off the scoreboard.
* Found while writing this: the `wrong-type` check compared `expect` to a
  re-braced kind, so **every correctly-typed span was a violation** — 41 of them,
  each reading "expected {NAME} got {NAME}". Visible only because the gate was
  measured rather than assumed to agree.

### The TypeScript detector is wired end to end: 8 of 36 to 36 of 36

* **`redact` calls the whole detector** — the identity and structured pass, then
  candidate generation, through **one minter**, in that order. Generation runs
  last for the reference's reason: a broad capitalised-word match run early
  swallows the first token of an address or the local part of an email, and a name
  half-eaten by another pattern leaks the remainder. The arm is
  `local-gazetteer-lowercase`, which is the arm the golden was produced by.
* **36 of 36 masking-required frames, 52 of 52 overall, numbering included.**
  The ratchet moves to 36 and the completeness item stops being a `todo`: it was
  reported-not-failing while the gap was open, and a closed gap should fail the
  build if it reopens rather than go back to being a note.
* **Verified against Python on text the fixture does not contain** — 15 held-out
  compositions (lowercase writing, all-caps, a heading, a work title beside a
  relative, a hometown chain, a shared-surname pair), **15 of 15 byte-identical**.
  52 matching strings can be fitted; held-out agreement is the claim the product
  actually makes.
* **Two structured tests now name the level they were pinning.** "a Grace period"
  and "Okonkwoville" survive the identity arm and are masked by the shippable
  one — both readings are the reference's, checked against Python at both levels.
  They asserted the identity arm's behaviour through a call that no longer runs
  only the identity arm, so they now pass `names: NAMES_IDENTITY` and assert the
  full arm's output alongside, rather than being loosened.
* **Two contracts the byte comparison only covered implicitly are now asserted
  directly**: placeholders appear in the reference's order (which is order of
  first appearance *in the text*, not mint order — generation discovers right to
  left, so `{NAME_2}` legitimately precedes `{NAME_1}`), and every frame's
  restore map reproduces the original bytes.
* **`redact`, `redactWithReport` and `restore` are exported from `index.ts`**,
  with the three detection levels and the `Identity` type. They were deliberately
  absent while the detector was partial. The nine gates remain **unmeasured** by
  this port, four of them needing data no package ships, and the scoreboard still
  prints `NOT MEASURED` beside each — a green suite means the frames match, not
  that the gate set is clear.

### Masking ports, and four more rules that nothing was checking

* **`maskCandidates` is in TypeScript** — the four keep gates in order, the
  right-to-left rewrite, and the minter. **The ratchet does not move: it is still
  8 of 36.** Nothing calls it yet; `redact.ts` still raises. Wiring the identity
  pass, the structured pass and the gazetteer-backed notability oracle is what
  turns this into a score, and that is the next step, not this one.
* **Four masking arms ship as spec data** — full wiring, unnumbered, with a
  `keep` set, and without a notability oracle. This is the only place placeholder
  *numbers* appear in the spec, and numbering is what ports diverge on first
  because indices follow discovery order. `possessive` pins it end to end: three
  spans, minted right to left, so the leftmost is `{NAME_3}`.
* **Four more rules had nothing separating them from their absence**, found the
  same way: the precedence table's keep verdict (no corpus text contained a
  landmark), the overridable-tier check on the relation refusal, the
  corroboration keep, and the sentence-level refusal of it. Four corpus entries
  and an `iconic_short` tier in the stub oracle close them. Controls now catch
  **24 of 24**.

### Candidate generation ports, and six rules that nothing was checking

* **`findCandidates` and the surname machinery are in TypeScript** — both routes
  (the capitalised scan and the lowercase given-name seed), the title protection
  and its relation refusal, and `surnameTokens` / `bareSurnameKey` /
  `surnameForms` / `corroboratedSurnames` / `establishedNameTokens`. No Python
  behaviour changed; `frames.json` and `gates.json` are byte-identical, and every
  primitive case that existed before this change still holds its old value.
* **`primitives.json` gained a `name_forms` input group and eight sections**, the
  largest of which are three `find_candidates` arms: without oracles, with them,
  and with a given-name oracle that accepts everything. Three arms because they
  are three different detectors — without oracles the corroboration guard is
  unreachable by construction, and a port that wired the oracles into one arm
  only would pass the other.
* **`corroboration.tier` ships as data.** A port comparing against `"person"`
  instead of `"full_name"` corroborates nothing and passes every behavioural
  case, because the spans involved were being masked either way — the failure is
  invisible in output and visible only against the declared string.
* **Six rules had no input in the corpus that separated them from their absence.**
  Found by mutating each one in the TypeScript source and confirming the suite
  still went green: the determiner guard, the two-token minimum, the particle
  trim, the trailing-apostrophe trim, the two-route overlap guard, and the
  title-relation refusal. Seven corpus entries close them, each named for the
  rule it pins. The controls now catch 15 of 15; `typescript/scripts/negative-control.mjs`
  is the harness, and it asserts each mutation actually landed before it reads a
  verdict — a control whose edit matched nothing is reported as a broken control,
  not as a pass.
* **The overlap guard is unreachable under any realistic oracle, and stays.** It
  drops a lowercase span that collides with one the capitalised route already
  claimed. A capitalised span contains a lowercase token in exactly two places: a
  name particle, which cannot reach the two-token minimum because a span may not
  end on one, and the `s` a possessive leaves dangling after an apostrophe. So it
  fires only where the given-name tier seeds on `s`, which the shipped tier does
  not — the tier is data, the next one may, and `possessive_lowercase_habit` is
  the case that makes deleting the guard fail. It needs both halves: the
  possessive, and a `lowercase` habit to drop the corroboration requirement that
  would otherwise reject the seed first.

### The relation override ports, with its word lists as spec data

* **The four relation predicates are in TypeScript**: the window scan for a bare
  surname the document established (`namesSomeoneInTheWritersLife`), the strict
  attached-phrase test for a title-tier hit (`namesSomeoneTheWriterKnows`), and
  the two that read the writer's own capitals inside a relation-led span. No
  Python behaviour changed — this is a port, and it was diffed against the
  reference over 45 span cases before a line of it was checked in.
* **`primitives.json` gained a `span_cases` input group and four sections**, plus
  a `relation` block carrying the 37 cues, 13 proximity phrases, 6 first-person
  pronouns and the three overridable tiers, and `relation_window` in `constants`.
  `overridable_tiers` is the policy half: a port that let the override reach
  `place` would redact a town the tier deliberately keeps, and no behavioural case
  would say so.
* **The 90-character window is pinned behaviourally, not just declared.** A cue 80
  characters after the span is inside it; the same cue 99 characters after it is
  not. Both are cases, so a port with an 80-character window fails rather than
  passing on a corpus that never separates the two.
* **A second documentation defect, measured and not fixed.** The modifier class in
  the relation patterns is commented "lower-case only, so a capitalised name
  cannot be swallowed as a modifier". It does no such thing: every caller folds
  its window with `.lower()` before matching, so no capital ever reaches the
  `[a-z]` class. "My Old soccer coach Deshawn" is accepted exactly as the
  lower-case spelling is. Identical in both languages, so the comment is wrong and
  the behaviour is not; pinned by a test rather than changed during a port.

### The lookups are the build mechanism's, not the Python package's

* **`vicary.build` moved out of the package to `asset/vicary_build/`.** It fetched
  from Wikidata, the US Census and SSA — so `pip install vicary` shipped a SPARQL
  client to every host running a library whose whole claim is "no model, no network,
  no per-request cost".
* **The tracked gazetteer moved to `asset/data/`, and every front door now vendors a
  gitignored copy** — Python included. It used to be the tracked original that the
  npm package and the gem copied from, which made one of three peers the structural
  owner of the shared input. Parity between peers is checkable; parity with an
  original is just copying.
* **`vicary-assets fetch` is gone; `show` and `verify` remain.** Writing the manifest
  moved to the build mechanism with everything else. The manifest is how three
  implementations prove they loaded the same bytes, and a library that could rewrite
  it could paper over a mismatch it caused — the check would become a check of the
  library against itself.
* **`VICARY_BUILD_SSA_NAMES_ZIP` is no longer declared by `vicary.config`.** Same
  variable, same name, read by the build tool. It was on the surface a host
  integrating the library reads, where it looked like something that mattered at
  request time.
* **A manifest refresh no longer raises an untouched asset's `min_package_version`.**
  It is preserved unless that asset was rebuilt or its format changed. Stamping the
  current version into every entry would make older installs refuse a file they can
  read perfectly well — the check failing closed against its own user, for a reason
  no error message explains. Recorded upstream sources are preserved for the same
  reason.

### A capital the writer chose now vouches for its own possessive

* **"Terrence's" at a sentence start is no longer suppressed** when the document
  capitalises "Terrence" elsewhere. The sentence-initial guard asks two channels
  whether anything beyond the capital vouches for a span, and one of them — the
  document's own mid-sentence capitalisation — had no possessive normalisation,
  so it could not vouch for its own possessive.
* **Nothing changed on the shipped gazetteer arm**, which is why this went
  unnoticed: `is_common_given_name` folds possessives itself, so the *other*
  channel was covering the gap. The fold now happens in the guard, so the rule no
  longer depends on an oracle contract that was never written down — a host
  passing a plain set membership function as `given_name` got the suppression.
* Strictly additive: it can only reduce suppression, never increase it. A word
  with no clitic to remove is unaffected, so the guard's purpose is intact.

### The stoplist is data in all three languages, not a literal in each

* **The 421-word stoplist is now `asset/lexicon/stop_words.txt`**, vendored beside
  the gazetteer and read at import. A word list transliterated by hand into a second
  language diverges silently, and the divergence shows up as prose corruption in one
  language and not the others — which no parity check on *masked output* would catch,
  because a missing stop word changes what gets masked in essays nobody put in a
  fixture.
* **Each lexicon declares its own distinct-word count, and every reader asserts it.**
  Same discipline as the gazetteer's per-tier counts, for the same reason running the
  other way: a short read here makes the redactor *more* aggressive, which looks
  privacy-safe and passes any check that only asks whether something was masked.
* **This is why the version had to move.** The published 0.1.1 wheel carries no
  lexicon, and shipping different package contents under one number is not a thing
  to do quietly.

### Two identity patterns that silently matched nothing now match

* **A curly possessive is masked with the name.** `_word_pattern`'s second
  alternative was a byte-for-byte repeat of its first rather than the curly form it
  resembled, so `Marguerite’s` — what a word processor actually emits — missed while
  `Marguerite's` worked.
* **A surname ending in punctuation is masked.** The pattern closed with `\b`, which
  cannot hold after a `)` or a `.`, so a caller passing suffixed roster data
  (`O'Brien (Jr.)`) got no masking for it at all while looking configured. The
  boundary is now asserted only on the side that has a word character to assert
  against, which is identical to `\b` for every literal that does not end in
  punctuation.
* **The plural-family tail (`s'`) works.** It was in the pattern all along and the
  old trailing boundary made it unreachable.
* No golden byte moved: no conformance frame contains a curly apostrophe or a
  punctuation-edged identity literal. Each fix was verified red against the defect it
  covers, and the fourth guard was verified red against the naive version of the
  second fix.

### One detector, one number, asserted

* **`VERSION` at the repository root is the single source.** `asset/tests/test_version.py`
  fails when any of the four manifests disagrees with it, and the release workflow
  runs it. The per-package tag checks catch a mistyped tag; they cannot catch three
  packages that each agree with their own tag and disagree with each other.

## 0.1.1 — 2026-08-10

Nothing about the detector changed. This release exists because a package's
rendered project page is built from the README at build time, so a corrected
README does not reach PyPI without a version to carry it.

### The package no longer implies it holds a licence to the corpus it was measured against

* **The README's "the licensed ASAP essay corpus" is gone.** It read as a licence
  *this project holds and passes on*, which is not true of anything here. It now
  says no essay corpus ships or is redistributed, that the operator supplies data
  they are entitled to use, and that this project makes no claim to those terms
  and grants no rights in that data. The same phrasing was corrected in `ci.yml`.
* **This was a wording defect, not a packaging one.** Verified against the
  published artifacts rather than the build config: the 0.1.0 sdist and wheel
  carry exactly two data files, `vicary/data/notability.txt.gz` and
  `MANIFEST.json`. No essay text, no excerpt, no TSV. The only route to a corpus
  is an environment variable pointing at a file the operator supplies.
* Measurement claims derived from a corpus ("25 essays", "2,108 `@PERSON`
  tokens") stay, as does the *pattern* the corpus authors' own anonymization
  tokens match. Statistics about a corpus are not redistribution of it.

### The eval corpus is found by scanning, so no dataset's filename is baked in

* **`VICARY_EVAL_CORPUS_DIR` no longer joins a fixed `training_set_rel3.tsv`.**
  One corpus's filename in a general-purpose library both tied the library to
  that corpus and named a specific third-party dataset in a published artifact.
  The default is now the generic `corpus.tsv`, and a directory holding a single
  `.tsv` under any other name resolves too — so a directory laid out under 0.1.0
  keeps working with nothing renamed.
* **An ambiguous directory raises `CorpusDirectoryError` rather than resolving to
  the empty string.** Every caller reads `""` as "no corpus configured, skip this
  gate", so a mis-named corpus would have printed a gate pass on no data. Zero
  TSVs and two TSVs are operator errors and now say so, naming both the variable
  and the escape hatch. The eval CLI surfaces that message from its `--tsv`
  check instead of as a traceback out of an argparse default.
* Gates re-measured after the change: **9 of 9 measured, 9 of 9 PASS**, every
  value unchanged, 720 tests green.

## 0.1.0 — 2026-08-10

First published release. The three sections below are the cuts it is made of, in
reverse order; the last of them is the extraction that started the package.

### The given-name tier is built from US births, not from famous people's first names

* **`given` is rebuilt from the SSA baby-names archive** — per-name US birth
  counts, 1880–2025, all years and both sexes, at **1,800 births or more**. Asset
  format 4 → 5. It was the first tokens of the `full` tier at ≥3 distinct bearers,
  which answers *"was a famous person called this"*, not *"is this a name a US
  child is given"*.
* **This was an equity defect, not a tuning miss.** Measured on the old tier:
  `Deshawn`, `Ayaan` and `Meisha` absent while `Marguerite`, `Terrence`, `Priya`,
  `Marisol` and `Vinny` were present — **the misses skewed toward Black and South
  Asian given names**. `Deshawn` was the arm's one visible-recall miss and a
  standing entry in `ACCEPTED_VIOLATIONS`.
* **It improves both legs at once**, which is rare enough to be worth stating
  plainly: visible recall **96.2% → 100.0%** (the `Deshawn` leak is gone, and
  `intersect-school-and-friend` goes 50% → 100%) *and* over-firing **0.72 → 0.60**
  spans/essay. The over-firing ceiling follows the measurement down to 0.60 by the
  rule already written on it — a ceiling above the measured value is a comment,
  not a gate.
* **Why births succeed where the bearer floor could not.** The bearer floor was
  measured first and rejected: floor 2 bought nothing, floor 1 reached `Deshawn`
  but admitted 39,830 tokens for +7.9% over-firing and turned "Breeds I Like" into
  "Breeds I {NAME}", because some notable label leads with "Like". Births are a
  **dense** signal where a bearer count is sparse — `Like`, `Pride` and `Recess`
  have **no birth record at any threshold** — so the tier is larger where it
  matters and cleaner where it hurt. That frame is now clean.
* **1,800 is the measured knee, not a round number.** Over-firing by floor against
  the 25-essay gate corpus: 1,000 → 0.80, 1,200 → 0.76, 1,400 → 0.76, 1,600 →
  0.72, **1,800 → 0.60**, 2,000 → 0.60. 1,600 would pass the old ceiling with zero
  headroom; 1,800 buys 0.12 spans/essay for 635 of the rarest names in the band.
  All-years rather than a recent window because the tail is where the misses live.
* **What it still does not reach, named:** `Meisha`, at 1,048 births since 1880.
  Reaching her needs a floor ≤1,048, which measures 0.80 spans/essay and fails the
  over-firing gate. The trade is left unmade rather than unnoticed.
* **The instrument is not blind to this path.** Rebuilding at floor 1 (tier
  105,966) drove over-firing to 2.24, KEEP precision to 95% and added a new
  invariant violation — three gates red — so the 0.60 is a measurement, not a
  harness that cannot see the change.
* `ACCEPTED_VIOLATIONS` is down to **one**: `Robinson`, the documented
  deliberately-unpaid cost. Both removals this week were surfaced by
  `test_the_accepted_violations_still_happen` going red.
* **The build now requires the archive and refuses to guess.** `ssa.gov` returns
  an Akamai HTTP 403 to some networks on every path including the site root
  (verified with a plain UA, a browser UA, a cookie jar and a referer, while
  `www2.census.gov` and `query.wikidata.org` answered normally in the same run),
  so there is no download path to fall back on. Point
  `VICARY_BUILD_SSA_NAMES_ZIP` at a hand-downloaded `names.zip`. A missing archive
  raises; a truncated parse raises — a short read here makes the redactor *less*
  aggressive, quietly restoring the leak the tier exists to close.
* On the 27 un-scrubbed student documents the masked-span count moves 114 → 108.
  Reported as a configuration delta only: real names are present in that corpus,
  so an absolute count there is not an over-firing figure.

### A redacted town is typed `{LOCATION}`, not `{NAME}`

* **New `settlement` tier, and the asset format goes 3 → 4.** `Akron` was always
  masked — this was never a leak — but it was masked `{NAME}`, so a host that
  reads the placeholder back writes "great job describing your trip to {NAME}".
  It needed a rebuild rather than a patch: settlements are excluded from the
  `place` tier *in SPARQL* (`FILTER NOT EXISTS ... Q486972`), because a town name
  is where a student lives, so the signal needed to type it was never fetched.
  The new tier inverts that filter to `EXISTS` and keeps the school exclusion.
  23,277 entries.
* **It is the second tier that grants no keep**, after `given`, and the one way
  this change could have done damage was to become a keep by accident:
  `notability()`'s contract is `verdict != NOT_NOTABLE => KEEP`, so a settlement
  answered there would turn every student's hometown into a keep — readmitting
  through the back door exactly the PII the place tier's exclusion removes. It
  gets its own boolean oracle instead, and a test that goes red if anyone wires
  it into `notability()` (verified red, not assumed).
* **Half of American town names are somebody's surname**, because the towns were
  named after the people. Typing on tier membership alone would relabel a
  classmate named Jackson as `{LOCATION}` — the Akron defect with the sign
  flipped, on a commoner population and pointing the worse way. Settlements that
  are also common given names or surnames borne by 10,000+ Americans are dropped
  and fall back to `{NAME}`: `Jackson`, `Austin`, `Houston`, `Cleveland`,
  `Madison`, `Brooklyn`, `Aurora`. `Akron`, `Westfield`, `Springfield` and
  `Phoenix` survive.
* **The sitelink floor is 30, and the higher floor was measured and rejected.**
  `Akron` carries 94 sitelinks, so the place tier's single-token floor of 150
  misses it and 90 clears it by four against a moving upstream. The floor was
  then tested as a *purity* lever and provably does not separate: measured
  against `/usr/share/dict/words`, ordinary English words are 7.2% of
  single-token keys at floor 30 and **16.5% at 150**, because what a high floor
  keeps is world capitals that are themselves dictionary words (Rome, Moscow,
  Berlin, Venice). A higher floor shrinks the tier and enriches the noise.
* **All 9 gates re-measured, all PASS, every number unchanged** — held-out recall
  100% on both arms, KEEP precision 100%, round-trip 100%, over-firing 0.72
  spans/essay, Census exposure 1.20%, latency p95 3.50 ms, asset entries 360,790.
  That identity is the predicted result rather than a blind instrument: typing
  relabels a span and moves none, and the same harness *did* move where it should
  — the `Akron` `wrong-type` violation is gone, and
  `test_the_accepted_violations_still_happen` is what surfaced it.
* **`ACCEPTED_VIOLATIONS` is down to two**, both leaks. `Deshawn` is the
  remaining one worth losing.
* Measured on the 27 un-scrubbed student documents: 114 masked spans in both arms
  — the no-op-on-verdicts property at corpus scale — and 4 retyped, all of them
  `Christmas` in one document. `Christmas` is a US town at exactly the floor. Both
  labels are wrong and the span is a pre-existing over-fire, so the tier relabels
  a defect rather than creating one; no ordinary-word subtraction was added,
  because it would buy nothing on a span that is wrong either way and would cost
  the student who really is from Normal, Illinois.
* `vicary-assets fetch` now forwards `--cache-dir` to the builder. Without it the
  documented rebuild command re-ran every SPARQL query against donated
  infrastructure on each attempt, which made a threshold sweep — the reason the
  cache exists — cost ~30 queries per step instead of one fetch and N offline
  re-folds.

### The capitalisation verdict is four states, not two booleans

* `document_capitalises_names` and `writes_without_standard_capitals` are replaced
  by `CapitalisationHabit` and `capitalisation_habit()`. The two booleans
  **contradicted each other on 7 of 27 un-scrubbed student documents**, so which
  treatment a document got depended on which predicate a call site read. All three
  consumers now read one verdict computed once.
* `INCONSISTENT` names the writer who marks some proper nouns and drops others —
  4 of the 27. It gets no document-level answer on purpose and falls through to
  per-token evidence (`_mid_sentence_capitals`), which is the right granularity and
  already existed.
* The presence counter now excludes heading spans, bringing it into line with the
  per-token channel the inconsistent band falls through to; the two were reading
  the same evidence through different rules. Measured effect on the 27 documents:
  **none** — it lowers five counts (`horses` 52 → 27 is the largest) and none
  crosses the floor. A precision repair, not a fix.
* Two rate proposals were measured. On the **presence** side a rate is rejected:
  it re-orders the deciding band instead of separating it, and inverts the two
  closest cases (`141-693` "Powerball" ×2 at 0.58/1k is a real capitaliser;
  `141-433` "The"/"There" at 1.75/1k are artefacts). On the **absence** side it is
  kept only above the floor, where a presence signal exists to weigh it against —
  applied below the floor it demoted a genuine lower-case-writing carrier essay at
  a 1.7% drop rate and **leaked a held-out name** (28/28 → 27/28) to buy one span
  of over-firing.
* **New gate: held-out recall in a carrier essay.** The existing recall gate reads
  the frames arm only, where each frame is scored alone; every document-level
  signal the detector weighs sees a different input once a frame is injected into
  3,000 characters of real prose. The rejected rate variant above scored 15/15 on
  frames and 27/28 in carriers and **printed 8/8 PASS**. That failing case is now a
  gate, and it goes red on the variant while every other gate stays green.
* Every other gate is unchanged: held-out recall 100% on both the frames and
  essay-carrier arms, KEEP precision 100%, round-trip 100%, over-firing 0.72
  spans/essay, Census exposure 1.20%, 114 spans on the 27-document student-prose
  leg. The instrument is not blind to this path — the rejected variant above moved
  held-out recall and over-firing in the same harness.

### Release readiness

* **CI exists.** `test_gates.py` has always said "a test is something CI runs
  whether anybody remembers or not"; nothing ran them but a human at a terminal.
  `.github/workflows/ci.yml` runs lint, mypy, the unit tests, the gates and
  `vicary-assets verify` on 3.11 and 3.13, plus a packaging job that builds,
  `twine check`s, and **asserts the wheel actually contains the gazetteer** — an
  artifact that builds cleanly and ships no asset loads empty, which means
  redacting every public figure in every essay.
* MIT licence, `LICENSE` file and `license`/`license-files`/`authors` metadata,
  verified on the built wheel rather than in the source: `License-Expression: MIT`,
  `License-File: LICENSE`.
* `pytest --gate-report` was documented in `test_gates.py` and **does not exist** —
  it errors out. The report is a test that prints under `-s`. Docstring corrected
  rather than the flag added, since the mechanism was already there.
* The README now says why the package is called vicary.

## The 2026-08-06 cut

### Two build defects that made every tier change invisible

* **`vicary-assets fetch` was a silent no-op.** The builder resolved its output
  against its own directory, writing `src/vicary/build/data/notability.txt.gz`,
  which nothing loads — the runtime and `MANIFEST.json` both read
  `src/vicary/data/`. So a full Wikidata rebuild fetched everything, wrote to a
  dead path, rewrote the manifest by checksumming the *old* asset, verified that
  same old asset against its own fresh checksum, and printed a pass. Pinned by
  `test_the_builder_writes_where_the_runtime_reads`.
* **`write_asset` iterated a hardcoded five-tier list.** A tier added to
  `build_tiers` and not to that list built cleanly, reported its count in the
  build log, and read back empty — which for a KEEP tier means redacting
  everything it was built to protect. It now writes every tier the fold
  produced, and the round-trip is asserted against the fold's own output so the
  *next* tier is covered without anybody remembering.
* **The shipped asset's tier counts are now reconciled with the manifest's**, on
  the frozensets a loaded process actually holds rather than on the build log —
  the log said 1,044 demonyms while the running gazetteer held 0. The reader's
  tier names live in one place (`gazetteer.TIER_NAMES`), the parser and the
  dataclass are asserted against it, and `load()` logs every tier rather than a
  hand-written five, which is where an operator would have seen `demonym=0`.

### New `demonym` tier — asset format 2 → 3

* 1,044 English demonyms from Wikidata `P1549`. Closes `Cuban` in "your Cuban
  heritage", 1 of the 3 residual over-fires on real generated feedback.
* Subtracted by the `given` tier and by any surname with 10,000+ US bearers —
  2.5× stricter than the short tier, because a demonym is the only keep with no
  notability evidence behind it. `Horner` forced the number: a demonym of Horn
  and 23,881 Americans' surname.
* Reachable by the first-person relation override, so "my coach Cornish"
  redacts while "my Cuban heritage" keeps.

### Carrying a keep across the two passes

* `redact_inbound` records the bare tokens of the notable full names it kept;
  `redact_outbound` treats them as topical. Closes `Narciso` and `Narciso's`,
  the other 2 residual over-fires — a case no lookup can reach, because the
  `given` tier is built *from* the first tokens of the full tier.
* Sound because outbound text is generated from inbound-redacted input, so a
  masked name never reached the model. Off with `carry_notable_keeps=False` for
  a host whose outbound text has another source.
* Refused for the student's own name and for a token a second, private full name
  in the same essay also claims.
* A keep now folds the possessive, so a `keep` entry for "Narciso" also covers
  "Narciso's". This reaches the `prompt_context` leg too.

### Census exposure 1.47% → 1.20%

* `PLACE_MIN_SITELINKS_SINGLE_TOKEN` 100 → 150, with held-out figure recall
  **unchanged** at 60.3% and Washington/Delaware/Jordan all surviving.
* The obvious lever was measured and rejected: reaching 1.4% via the short
  tier's Census bar costs **Poe, Milton, Swift, Dahl and Thurman**, and leaves
  `saavedra` and `hathaway` — the entries the regression was attributed to —
  untouched, because they sit below the cut. The place tier had never been
  Census-examined at all.
* The 100–149 band is mostly *foreign* first-level subdivisions arriving through
  `Q10864048`: French départements, Spanish and Italian provinces, Brazilian and
  Mexican states. A Spanish province is named for its capital, so the
  administrative reading readmits the settlement names the settlement exclusion
  removes. Cost: bare `Auschwitz`, `Alsace`, `Burgundy`, `Bohemia`, `Anatolia`.
* The Census control now counts the demonym tier (0.025pp) — a keep on a bare
  token is exactly what it measures, and omitting it would make a new tier look
  free. Gate ceiling 1.5 → 1.25.

### Build tooling

* `--cache-dir` persists the raw SPARQL rows, so a threshold sweep re-folds them
  offline instead of re-issuing ~30 queries per candidate value against donated
  infrastructure. Delete the directory after changing a query.
* `vicary.eval.overfire.measure` takes `sources=`, running the two-leg shape a
  host runs — inbound on the essay, then outbound. Run cold it cannot see a
  cross-pass fix at all, which is the same defect as scoring fields unbatched,
  one leg further out.

## The extraction from the essay-scoring pipeline

The code previously lived inside an essay-scoring pipeline; extracting it changed
the following, and nothing else.

### Configuration

* Every environment variable moved from the host application's `GRADER_*`
  namespace into `VICARY_*`. **The old names are still read**, at lower
  precedence, each logging a one-time deprecation warning naming its
  replacement. `ENVIRONMENT` is unchanged and not deprecated — it is a host
  convention, not a name this library owns.
* All resolution now lives in `vicary.config`, with one precedence order tested
  in one place.
* The originating deployment's own environment name, which shipped as a literal,
  no longer counts as a production environment name. The generic `prod` /
  `production` / `live` still do, and a host registers its own with
  `config.add_production_alias()`.
* `guardrail` mode no longer falls back to a hardcoded AWS region. Set
  `VICARY_BEDROCK_GUARDRAIL_REGION`, or let boto3's own chain resolve it; an
  unset region raises `NoRegionError` rather than silently querying the wrong
  region, which used to present as a missing Guardrail.

### API

* `PIIRedactor` → `Redactor`; `LocalPIIClassifier` → `LocalNameClassifier`.
* `vicary/__init__.py` exports the small surface a host needs: `Redactor`,
  `StudentIdentity`, `build_redactor_if_enabled`, `redaction_mode`, and the mode
  constants.

### The data asset

* Ships as package data in the wheel rather than reaching deployment through a
  build-time file-copy allowlist. That allowlist had already silently dropped a
  runtime file once, producing an image that built clean and failed at request
  time.
* New `data/MANIFEST.json`: SHA-256, byte count, per-tier counts, cut date,
  upstream sources, and `min_package_version` per asset.
* `load()` now verifies the bundled asset against the manifest and refuses an
  asset that requires a newer release than the installed one. The pre-existing
  format-header and tier-count checks are unchanged.
* New `VICARY_ASSET_PATH` override, accepting a file or a directory. An
  overridden asset is checked against its own header, not the bundled manifest —
  pointing elsewhere is the point of the override.
* New `vicary-assets` CLI: `show`, `verify`, `fetch`.
* The gazetteer builder now identifies itself to Wikidata and the Census as
  `vicary-gazetteer/<version>`, with `USER_AGENT_SUFFIX` for a deployment's own
  contact address.

### Detection

* **Absence of capitals stopped counting as evidence of a writer who drops
  them.** `document_capitalises_names` answers "did this document capitalise its
  proper nouns", and a **no** has two causes that were being treated as one: the
  writer drops capitals — the case the lowercase route exists for — or the text
  contains no proper nouns at all. Only the first should reach the permissive
  path.

  The second is what the outbound pass sees. Its inputs are single feedback
  fields of 108-290 characters, ordinary prose about a student's essay; every one
  scored zero mid-sentence capitals, every one was read as lower-case writing,
  and the route ran with no corroboration required. "tone toward", "line makes",
  "line circles" and "line loops" masked as names in text a student reads. Both
  `tone` and `line` are genuine given names, so the seed was legitimate and the
  absent guard was the whole defect.

  New `writes_without_standard_capitals` requires a *positive* tell — a sentence
  opening in lower case, or a bare lower-case "i" — rather than inferring one
  from silence. Held-out recall, KEEP precision and the leak count are all
  unchanged; over-firing falls **1.20 → 0.72 spans/essay inbound** and **0.57 →
  0.29 spans/response outbound**.

* **An opening quote now counts as a sentence start.** The pattern knew about a
  *closing* quote after terminal punctuation and not about an opening one, so
  "vivid words like 'Giggles filled the school'" read that capital as the
  writer's choice. Quoting the student's own words is how feedback refers to
  them. Outbound over-firing **0.29 → 0.21**.

  Two things this surfaced, both older than it. `_corroborated` stripped
  punctuation for the capitalisation channel and not before the given-name tier,
  so `Terrence'` — the candidate pattern keeps the apostrophe so O'Brien survives
  — was asked about verbatim and answered no; a quoted first name would have
  started leaking. And a trailing apostrophe rode into the masked span, so
  masking ate the closing quote: "Words like '{NAME_1} stand out". Both fixed,
  both pinned.

* **The over-fire harness now batches the way the host does.** `measure()` took
  groups, documented at length why grouping matters, and then masked each field
  separately — the one shape no host runs. `redact_outbound_batch` joins every
  field of a response into ONE pass, and two document-level signals are computed
  over whatever arrives, so a 191-character field and the 1,656-character
  response it belongs to are different inputs. Pinned by a test where it changes
  the answer: "Narciso Rodriguez" in one field and a bare "Rodriguez" in the next
  over-fires scored apart and does not scored together.

* **The two directions are separately configurable**, via
  `VICARY_NAME_DETECTION_OUTBOUND`. Unset it inherits the inbound level, so this
  changes no deployment; set, it builds a second classifier for the outbound
  pass only. It exists because the error costs are not the same and one setting
  could not express both: inbound an over-redaction is a placeholder in text the
  model already reads as `@PERSON1`, outbound it is a hole in feedback a student
  reads, and the residual there is real at 0.57 spans per response.

  Two things this needed that were not obvious. The direction was **not
  represented anywhere in the call** — both passes invoke `ApplyGuardrail` with
  `source="OUTPUT"`, because `ANONYMIZE` only masks there — so `_apply` takes an
  explicit `outbound` flag rather than inferring one. And equal levels share one
  classifier rather than building two identical ones, because two objects that
  agree today can stop agreeing and the outbound number would then move with
  nothing in the configuration to explain it.

  Which level outbound *should* be is a measurement, not a default, and it has
  not been made yet. The dial had to exist before the question could be asked.

* A **first-person relation attached to a name now overrides a `title`-tier
  keep**: "My neighbor Alice Adams" redacts, where before the 1921 novel of that
  name kept it. 578 keys in the tier are a common given name beside an ordinary
  US surname, and every one of them sheltered whichever private individual
  carries it — measured through `redact_inbound`, 578 of 578 leaked. The
  override recovers 508; the remaining 70 resolve in another tier and are
  untouched by it.

  No threshold could have fixed this. The distributions interleave — Atticus
  Finch is at 17 sitelinks, the hole "Alice Adams" at 24 — so raising the floor
  to 25 costs Atticus Finch, Peter Parker and Clark Kent to close a quarter of
  the holes. The evidence had to come from the sentence instead.

  The rule is deliberately stricter than the bare-surname refusal it is modelled
  on: it requires a **first-person** relation, and requires it **attached** to
  the name. Reusing the surname rule unchanged refuses six of the seven
  curriculum characters, because characters are described *by* their relations
  ("Atticus Finch is the kind of father who…"); dropping attachment redacts a
  book whenever a student says who they read it with ("I read Harry Potter with
  my little brother"). Both frames are in the fixture, held out, in both
  directions.

  On 27 un-scrubbed student documents the override fires 0 times, which is why
  over-firing on prose is unchanged at 1.20 — an explained equality, not a
  coincidental one. Off with `title_relation_refusal=False`, or
  `vicary-eval --no-title-relation-refusal` for the control arm.

* **The override reaches the `full` tier too, on a measurement that retracts the
  reason it did not.** The scoping was justified in writing by "overriding
  `full` would also redact 'my hero Abraham Lincoln'". It does not: *hero*,
  *muse*, *inspiration* and *role model* are admiration invocations, they attach
  to a public figure as readily as to a relative, and none of them is a relation
  cue. The hole they were protecting is **57× the title one** — 33,682
  name-shaped keys in `full`, of which 33,269 shelter a private individual, and
  the override recovers 33,182. Of the eight probes that would have to break for
  the original claim to hold, seven are unchanged and the eighth is "my coach
  Steve Kerr", which redacts and should. Pinned by two held-out frames,
  `private-person-shadowed-by-a-real-public-figure` and
  `admiration-invocation-before-a-public-figure`, both verified to flip when the
  override is scoped back to `title`.

* **A relation-led title no longer shelters an actual relative.** 41 keys lead
  with a first-person relation — "My Cousin Vinny", "My Sister Eileen", "My
  Brother Nikhil" — and the tier matches case-insensitively, so "My cousin Vinny
  Delgado came over that summer" matched the 1992 film, blocked generation across
  the whole phrase, and shipped the name. That is the fixture's commonest frame
  (`kinship-possessive`) wearing a film's title. The writer supplies the
  discriminator: a title is title-cased and a sentence about a relative is not,
  the same orthographic evidence the heading rule reads, gated on the document
  capitalising at all. Measured across all 41: **41/41 survive when written as a
  title, 31/31 of the name-bearing ones are removed when written as prose.**

* `Span.redacted_by` distinguishes a span the gazetteer has never heard of
  (`"absence"`) from one it vouches for that the sentence overrides
  (`"context"`). Both directions are asserted: an `"absence"` span that resolves
  notable is an asset defect, and a `"context"` span that does *not* is a frame
  measuring nothing.

### Measurement

* The eval harness ships with the library. Its gates are pytest tests in
  `tests/test_gates.py`, marked `gates`, each printing its measured number.
* Corpus-dependent gates skip visibly when no corpus is configured, rather than
  passing on no data.
* `vicary-eval` no longer defaults to paths inside the former host repository.
* Deleted: the test asserting a host repository's build recipe copied the asset.
  Packaging removes that hazard; a test that reaches into another repo's build
  script cannot survive extraction. Replaced by a test that every file in
  `data/` is matched by a `package-data` glob, which is the equivalent hazard
  packaging *does* have.

### Gates, and one correction they forced

Measured at fixture `2026-08-06.3`, the arm that clears the gate set is
`local-gazetteer-lowercase` — candidate generation, the notability oracle, **and**
the case-insensitive route. The route was previously left off by default on the
belief that it cost over-firing. It does not, on this fixture: it *halves* it.

| axis | with the route | without |
|---|---|---|
| held-out recall | 100% | 90.5% |
| KEEP precision | 100% | 93.5% |
| over-firing on prose | 1.20 spans/essay | 3.36 |

Over-firing is essay-selection dependent — the same code on a different 25 essays
reads 1.16 rather than 1.20 — so the gate pins the selection along with the bar.
