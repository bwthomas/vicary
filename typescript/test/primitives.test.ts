/**
 * The port's tokenisation and capitalisation primitives, against the shared spec.
 *
 * `conformance/frames.json` scores finished output, which is the right final bar
 * and a poor first one: a port with nothing implemented scores 0 of 38 and learns
 * nothing about which of the forty-odd primitives underneath is wrong.
 * `primitives.json` is that missing layer — generated from the Python functions,
 * byte-compared against a fresh export by `python/tests/test_conformance.py`, and
 * read here rather than transcribed.
 *
 * **Not a score and not a gate.** A port can be green in this file and mask
 * nothing. The frames are still what says a port works; this only says which brick
 * is crooked, and says it in one run instead of a bisect.
 *
 * The narrative version of these cases is `candidates.test.ts`, which explains
 * *why* each answer is the answer. This file is the exhaustive half: every
 * primitive over every corpus entry, with no room for a case to be quietly
 * dropped. Both are wanted — a table cannot carry a reason, and a reason cannot
 * carry 27 inputs.
 */

import assert from "node:assert/strict";
import { test } from "node:test";

import { loadPrimitives } from "../src/conformance.js";
import {
  ASSOCIATION_CUES, ASSOCIATION_TYPES, DEFAULT_ASSOCIATION_SETTINGS, DEFAULT_INTERACTION,
  DEFAULT_SOURCE_ASSOCIATIONS, DEFAULT_SOURCE_RULE, DocumentSources, FUNCTION_WORDS,
  PROXIMITY_SENTENCE, SOURCE_RULES, SourceAllowlist,
} from "../src/sources.js";
import { PlaceholderMinter } from "../src/minter.js";
import {
  ALLCAPS_RUN,
  ANY_TOKEN,
  CANDIDATE_RE,
  CLITICS,
  CORROBORATING_TIER,
  DEFAULT_LITERARY_CUE_WINDOW,
  DROPS_CAPITALS_MIN_RATE,
  FIRST_PERSON,
  HEADING_MAX_CHARS,
  HONORIFICS,
  LANDMARK_SUFFIXES,
  LITERARY_CUES,
  LiteraryEvidence,
  LOWERCASE_MIN_TOKENS,
  LOWER_TOKEN,
  MARKS_PROPER_NOUNS_MIN,
  ORG_SUFFIXES,
  OVERRIDABLE_TIERS,
  PRECEDENCE,
  PARTICLES,
  PHONETIC_FUNCTION_WORDS,
  PHONETIC_REGISTER_MIN,
  NEVER_CAPITALISED,
  PROTECTED,
  PROXIMITY_CUES,
  RELATION_CUES,
  RELATION_WINDOW,
  SOMETIMES_CAPITALISED,
  STOP_WORDS,
  TITLE_MAX_TOKENS,
  WORD_TOKEN,
  bareSurnameKey,
  capitalisationHabit,
  classify,
  classifyTags,
  corroboratedSurnames,
  emphasisSpans,
  establishedNameTokens,
  findCandidates,
  findTitleSpans,
  maskCandidates,
  headingSpans,
  isNeverCapitalised,
  isStop,
  midSentenceCapitals,
  namesSomeoneInTheWritersLife,
  namesSomeoneTheWriterKnows,
  relationLedTitleIsInternallyMixed,
  resolve,
  sentenceStarts,
  surnameForms,
  surnameTokens,
  titleIsTheWritersOwnRelation,
  phoneticFunctionWords,
  trim,
  type Candidate,
  type Span,
} from "../src/candidates.js";

const spec = loadPrimitives();

/**
 * The stand-in oracles, built from the spec's own lists.
 *
 * Their semantics are stated in the generator and must be implemented exactly;
 * a port that folds differently here is measuring its fold, not its scan. Real
 * gazetteer tiers are deliberately not used — a primitive that disagreed would
 * then be indistinguishable from a tier lookup that disagreed.
 */
const settlements = new Set(spec.oracles.settlements);
const titles = spec.oracles.titles;
const isSettlement = (name: string) => settlements.has(name.toLowerCase());
const isTitle = (text: string) =>
  titles.includes(text.toLowerCase().replaceAll("’", "'"));
const isTitlePrefix = (key: string) =>
  titles.some((title) => title === key || title.startsWith(`${key} `));
const givenNames = new Set(spec.oracles.givenNames);
const fullNames = new Set(spec.oracles.fullNames);
const iconicSurnames = new Set(spec.oracles.iconicSurnames);
const isGiven = (token: string) => givenNames.has(token.toLowerCase());
/** The tier oracle's three answers, spelled exactly as the generator states them.
 * `place` is here rather than folded into "not full_name" because it is the tier
 * whose keeps must NOT license a surname, and a port that dropped it would be
 * indistinguishable from one that never had it. */
const tierOf = (name: string) =>
  fullNames.has(name.toLowerCase())
    ? "full_name"
    : iconicSurnames.has(name.toLowerCase())
      ? "iconic_short"
      : settlements.has(name.toLowerCase())
        ? "place"
        : "not_notable";
const isNotable = (name: string) => tierOf(name) !== "not_notable";

/** The oracle set the spec's `find_candidates` section is generated with. */
const wired = {
  givenName: isGiven,
  title: isTitle,
  titlePrefix: isTitlePrefix,
  settlement: isSettlement,
};

/** `[start, end, text, kind]` per candidate — the shape the generator emits. */
const asRows = (candidates: readonly Candidate[]) =>
  candidates.map((c) => [c.start, c.end, c.text, c.kind]);

/** The full masking wiring the spec's `mask_candidates` arm is generated with. */
const masking = { ...wired, notable: isNotable, notabilityTier: tierOf };
const keeps = new Set(spec.keeps);
/** `[masked_text, spans_masked]`, with a FRESH minter per text — numbering is
 * per-document, and one minter across the corpus would make every case depend on
 * the case before it. */
const asMasked = (r: { text: string; count: number }) => [r.text, r.count];

/** `[start, end, matched]` per match — the shape the generator emits. */
function matches(pattern: RegExp, text: string): [number, number, string][] {
  return [...text.matchAll(pattern)].map((match) => [
    match.index,
    match.index + match[0].length,
    match[0],
  ]);
}

const plain = (spans: readonly Span[]) => spans.map(([start, end]) => [start, end]);

/**
 * Run one section over every case the spec lists for it.
 *
 * The section is read out of `spec.cases` rather than iterated from the corpus, so
 * a section the generator stopped emitting fails loudly here instead of passing
 * vacuously. That is the same reasoning as the asset's declared tier counts: a
 * silent shrinkage reads as a pass.
 */
function section(
  name: string,
  inputs: Record<string, unknown>,
  produce: (input: never, caseName: string) => unknown,
): void {
  test(`primitives: ${name}`, () => {
    const cases = spec.cases[name];
    assert.ok(cases, `the spec has no \`${name}\` section`);
    assert.ok(
      Object.keys(cases).length > 0,
      `the spec's \`${name}\` section is empty, so this test checks nothing`,
    );
    for (const [caseName, expected] of Object.entries(cases)) {
      const input = inputs[caseName];
      assert.ok(
        input !== undefined,
        `\`${name}\` names case ${caseName}, which the spec's inputs do not`,
      );
      assert.deepEqual(
        JSON.parse(JSON.stringify(produce(input as never, caseName))),
        expected,
        `${name}[${caseName}] — input ${JSON.stringify(input)}`,
      );
    }
  });
}

const corpus = spec.corpus as Record<string, unknown>;
const lists = spec.tokenLists as Record<string, unknown>;
const stopTokens = Object.fromEntries(spec.stopTokens.map((t) => [t, t]));
const spans = spec.spanCases as Record<string, unknown>;
/** The surname functions are keyed by the name itself, so the input *is* the key. */
const nameForms = Object.fromEntries(spec.nameForms.map((n) => [n, n]));

/** A span case as the predicates take it. */
type SpanCase = { text: string; start: number; end: number };

test("the spec's constants are this build's constants", () => {
  // Emitted as data because a port that reads the corpus off the spec and the
  // thresholds off a literal it typed can pass every case above and still be
  // tuned differently — the corpus simply may not contain the input that
  // separates 2 from 3.
  assert.deepEqual(spec.constants, {
    allcaps_run: ALLCAPS_RUN,
    drops_capitals_min_rate: DROPS_CAPITALS_MIN_RATE,
    heading_max_chars: HEADING_MAX_CHARS,
    lowercase_min_tokens: LOWERCASE_MIN_TOKENS,
    marks_proper_nouns_min: MARKS_PROPER_NOUNS_MIN,
    phonetic_register_min: PHONETIC_REGISTER_MIN,
    relation_window: RELATION_WINDOW,
    stop_words: STOP_WORDS.size,
    stop_words_never_capitalised: NEVER_CAPITALISED.size,
    stop_words_sometimes_capitalised: SOMETIMES_CAPITALISED.size,
    title_max_tokens: TITLE_MAX_TOKENS,
  });
});

section("is_stop", stopTokens, (token: string) => isStop(token));
section("is_never_capitalised", stopTokens, (token: string) =>
  isNeverCapitalised(token),
);

section("trim", lists, (tokens: string[]) => trim(tokens));
const phoneticSet = new Set(spec.oracles.phonetic);
section("trim_phonetic", lists, (tokens: string[]) => trim(tokens, phoneticSet));
section("classify", lists, (tokens: string[]) => classify(tokens));
section("classify_with_settlement", lists, (tokens: string[]) =>
  classify(tokens, isSettlement),
);
section("classify_tags", lists, (tokens: string[]) =>
  [...classifyTags(tokens)].sort(),
);
section("classify_tags_with_settlement", lists, (tokens: string[]) =>
  [...classifyTags(tokens, isSettlement)].sort(),
);
section("masks_with_settlement", lists, (tokens: string[]) =>
  resolve(classifyTags(tokens, isSettlement)).mask,
);

test("the spec's precedence table is this build's precedence table", () => {
  // The rows are emitted as data for the same reason the constants are: a port
  // that reads the corpus off the spec and orders its own rows by hand can pass
  // every case above and still resolve a collision the other way. `classify`
  // cannot catch that on its own — a kept span and a span typed NAME are the
  // same string there — which is what `masks_with_settlement` is for.
  assert.deepEqual(spec.precedence, PRECEDENCE);
});

test("the spec's suffix lists are this build's suffix lists", () => {
  // The two arms above are only as ported as the words they read, and the token
  // lists reach 3 of 46 organisation suffixes and 3 of 36 landmark suffixes —
  // `inc`, `school`, `church` and `library`, `memorial`, `park`. Every other
  // entry was hand-transliterated and, until this assertion, checked by nothing:
  // a port missing `hospital` or `valley` stayed green here, in the frames, and
  // in the gates, and would quietly keep a town or mask a landmark in prose the
  // fixture happens not to contain.
  assert.deepEqual([...ORG_SUFFIXES].sort(), spec.suffixes.organization);
  assert.deepEqual([...LANDMARK_SUFFIXES].sort(), spec.suffixes.landmark);
});

test("the spec's hand-typed word lists are this build's, in order", () => {
  // The last data in candidate generation that no case pinned: the spec's
  // inputs exercise 7 of 32 honorifics, 3 of 19 particles and 2 of 16 clitics.
  // Compared IN ORDER, not sorted — honorifics and particles become regex
  // alternations and `withoutClitic` strips the first match, so a port that
  // reordered any of them builds a different pattern while holding the same set.
  assert.deepEqual([...HONORIFICS], spec.wordLists.honorifics);
  assert.deepEqual([...PARTICLES], spec.wordLists.particles);
  assert.deepEqual([...CLITICS], spec.wordLists.clitics);
  // Keys in insertion order, which the reference keeps sorted.
  assert.deepEqual(
    Object.keys(PHONETIC_FUNCTION_WORDS),
    spec.wordLists.phonetic_function_words,
  );
});

section("names_someone_in_the_writers_life", spans, (c: SpanCase) =>
  namesSomeoneInTheWritersLife(c.text, c.start, c.end),
);
section("names_someone_the_writer_knows", spans, (c: SpanCase) =>
  namesSomeoneTheWriterKnows(c.text, c.start, c.end),
);
section("title_is_the_writers_own_relation", spans, (c: SpanCase) =>
  titleIsTheWritersOwnRelation(c.text, c.start, c.end),
);
section("relation_led_title_is_internally_mixed", spans, (c: SpanCase) =>
  relationLedTitleIsInternallyMixed(c.text, c.start, c.end),
);

test("the spec's relation word lists are this build's", () => {
  // Same argument as the suffix lists: 37 cues, 13 proximity phrases and 6
  // pronouns, every one typed by hand in each port, and the span cases above
  // exercise only a fraction of them. `overridableTiers` is the policy half —
  // a port that let the override reach `place` would redact a town the tier
  // deliberately keeps, and no case above would say so.
  assert.deepEqual([...RELATION_CUES].sort(), spec.relation.cues);
  assert.deepEqual([...PROXIMITY_CUES], spec.relation.proximityCues);
  assert.deepEqual([...FIRST_PERSON].sort(), spec.relation.firstPerson);
  assert.deepEqual([...OVERRIDABLE_TIERS].sort(), spec.relation.overridableTiers);
});

section("word_token", corpus, (text: string) => matches(WORD_TOKEN, text));
section("lower_token", corpus, (text: string) => matches(LOWER_TOKEN, text));
section("any_token", corpus, (text: string) => matches(ANY_TOKEN, text));
section("candidate_re", corpus, (text: string) => matches(CANDIDATE_RE, text));
section("protected", corpus, (text: string) => matches(PROTECTED, text));

section("sentence_starts", corpus, (text: string) =>
  [...sentenceStarts(text)].sort((a, b) => a - b),
);
section("emphasis_spans", corpus, (text: string) => plain(emphasisSpans(text)));
section("heading_spans", corpus, (text: string) => plain(headingSpans(text)));

section("title_spans", corpus, (text: string) =>
  plain(findTitleSpans(text, isTitle, isTitlePrefix)),
);
section("title_spans_requires_capital", corpus, (text: string) =>
  plain(findTitleSpans(text, isTitle, isTitlePrefix, true)),
);

section("capitalisation_habit", corpus, (text: string) => capitalisationHabit(text));
section("capitalisation_habit_with_headings", corpus, (text: string) =>
  capitalisationHabit(text, headingSpans(text)),
);

section("mid_sentence_capitals", corpus, (text: string) =>
  [...midSentenceCapitals(text, sentenceStarts(text))].sort(),
);
section("phonetic_function_words", corpus, (text: string) =>
  [...phoneticFunctionWords(text, midSentenceCapitals(text, sentenceStarts(text)))].sort(),
);
section("mid_sentence_capitals_with_headings", corpus, (text: string) =>
  [...midSentenceCapitals(text, sentenceStarts(text), headingSpans(text))].sort(),
);

section("surname_tokens", nameForms, (name: string) => surnameTokens(name));
section("bare_surname_key", nameForms, (name: string) => bareSurnameKey(name));
section("surname_forms", nameForms, (name: string) => surnameForms(name));

// Candidate generation, end to end. Both arms, because they are different
// detectors: without oracles the capitalised route runs alone and the
// corroboration guard is unreachable by construction, and a port that wired the
// oracles into only one of the two would pass the other.
section("find_candidates_without_oracles", corpus, (text: string) =>
  asRows(findCandidates(text)),
);
// The lowercase route at its limit. The only arm that reaches the overlap guard —
// see the generator for why no realistic oracle does.
section("find_candidates_permissive_given", corpus, (text: string) =>
  asRows(findCandidates(text, { givenName: () => true })),
);
section("find_candidates", corpus, (text: string) =>
  asRows(findCandidates(text, wired)),
);

section("corroborated_surnames", corpus, (text: string) =>
  [...corroboratedSurnames(
    findCandidates(text, wired), isNotable, new Set(), tierOf,
  )].sort(),
);
section("established_name_tokens", corpus, (text: string) =>
  [...establishedNameTokens(text, isNotable, new Set(), tierOf)].sort(),
);

section("mask_candidates", corpus, (text: string) =>
  asMasked(maskCandidates(text, { ...masking, minter: new PlaceholderMinter() })),
);
section("mask_candidates_unnumbered", corpus, (text: string) =>
  asMasked(maskCandidates(text, masking)),
);
section("mask_candidates_with_keeps", corpus, (text: string) =>
  asMasked(
    maskCandidates(text, {
      ...masking, keep: keeps, minter: new PlaceholderMinter(),
    }),
  ),
);
section("mask_candidates_without_notability", corpus, (text: string) =>
  asMasked(maskCandidates(text, { ...wired, minter: new PlaceholderMinter() })),
);

test("the spec's corroborating tier is this build's", () => {
  // The policy string, checked separately for the reason `constants` is: a port
  // that compared against "person" or "notable" corroborates nothing, and every
  // corpus entry still passes because the spans involved were being masked
  // either way. The failure is silent in output and visible only here.
  assert.equal(CORROBORATING_TIER, spec.corroboration.tier);
});

test("an assignment's sources give the reference's list and answers", () => {
  const { rules, sources, terms, frontOnly, functionWords, cases } = spec.sourceAllowlist;
  const table = spec.sourceAllowlist;
  assert.deepEqual([...SOURCE_RULES], rules);
  assert.equal(DEFAULT_SOURCE_RULE, table.defaultRule);
  assert.deepEqual([...ASSOCIATION_TYPES], table.associationTypes);
  assert.deepEqual([...DEFAULT_SOURCE_ASSOCIATIONS].sort(), table.defaultAssociations);
  assert.deepEqual([...ASSOCIATION_CUES], table.cues);
  assert.equal(PROXIMITY_SENTENCE, table.proximitySentence);
  assert.deepEqual(JSON.parse(JSON.stringify(DEFAULT_ASSOCIATION_SETTINGS)), table.associationSettings);
  assert.deepEqual(JSON.parse(JSON.stringify(DEFAULT_INTERACTION)), table.interaction);
  assert.deepEqual([...FUNCTION_WORDS].sort(), functionWords);
  const allowlist = new SourceAllowlist(sources);
  assert.deepEqual([...allowlist.terms].sort(), terms);
  assert.deepEqual([...allowlist.frontOnly].sort(), frontOnly);
  for (const row of cases) {
    const document = new DocumentSources(
      new SourceAllowlist(sources, row.rule, row.associations, row.settings), row.text, namesSomeoneTheWriterKnows,
    );
    assert.equal(document.keeps(row.name), row.keeps, JSON.stringify(row));
  }
  assert.throws(() => new SourceAllowlist(sources, "loose" as never), RangeError);
  assert.throws(() => new SourceAllowlist("Thor" as never), TypeError);
  assert.throws(() => new SourceAllowlist(sources, "strict", ["kinship" as never]), RangeError);
  assert.throws(() => new SourceAllowlist(sources, "every", ["social"]), RangeError);
  assert.throws(() => new SourceAllowlist(sources, "strict", "social" as never), TypeError);
  // Each setting takes only what its cue can match.
  for (const settings of [
    { social: { terms: ["aa … bb"] } },
    { social: { terms: [] } },
    { social: { ignore: ["Aa"] } },
    { social: { cue: "near" } },
    { social: { proximity: 0 } },
    { social: { proximity: 51 } },
    { social: { proximity: 2.5 } },
    { social: { proximity: "paragraph" } },
    { social: { terms: ["pal"], extra: 1 } },
    { kinship: { terms: ["pal"] } },
    { interaction: { actions_on_writer: ["aa … bb"] } },
    { interaction: { writer_actions: [] } },
    { interaction: { terms: ["pal"] } },
  ]) {
    assert.throws(() => new SourceAllowlist(sources, "strict", [], settings as never), RangeError, JSON.stringify(settings));
  }
  for (const settings of [["social"], { social: ["pal"] }, { social: { terms: "pal" } }]) {
    assert.throws(() => new SourceAllowlist(sources, "strict", [], settings as never), TypeError, JSON.stringify(settings));
  }
  // An empty ignore list and a numeric proximity are valid.
  new SourceAllowlist(sources, "strict", ["setting"], { setting: { ignore: [], proximity: 50 } });
});

test("a bare literary name's evidence matches the reference, window by window", () => {
  const { defaultWindow, cues, tiers, cases } = spec.literaryEvidence;
  assert.equal(DEFAULT_LITERARY_CUE_WINDOW, defaultWindow);
  assert.deepEqual([...LITERARY_CUES].sort(), cues);
  const tier = (name: string) => tiers[name.toLowerCase()] ?? "not_notable";
  for (const { text, name, window, vouches } of cases) {
    const got = new LiteraryEvidence(text, tier, window).vouchesFor(name);
    assert.equal(got, vouches, `${name} / ${window} / ${text}`);
  }
});

test("a window that is not a count of words is refused", () => {
  for (const bad of [-1, 1.5, Number.NaN]) {
    assert.throws(() => maskCandidates("Thor left.", { literaryCueWindow: bad }), RangeError);
  }
});

test("every section the spec carries is checked by this file", () => {
  // The one assertion that cannot be written as a section, and the one that keeps
  // this file honest: a primitive added to the generator and not wired up here
  // would otherwise ship unchecked, which is the exact gap the file exists to
  // close.
  const checked = new Set([
    "is_stop", "is_never_capitalised", "trim", "trim_phonetic", "classify",
    "classify_with_settlement",
    "classify_tags", "classify_tags_with_settlement", "masks_with_settlement",
    "word_token", "lower_token", "any_token", "candidate_re", "protected",
    "sentence_starts", "emphasis_spans", "heading_spans",
    "names_someone_in_the_writers_life", "names_someone_the_writer_knows",
    "title_is_the_writers_own_relation",
    "relation_led_title_is_internally_mixed",
    "title_spans", "title_spans_requires_capital",
    "capitalisation_habit", "capitalisation_habit_with_headings",
    "mid_sentence_capitals", "mid_sentence_capitals_with_headings",
    "phonetic_function_words",
    "surname_tokens", "bare_surname_key", "surname_forms",
    "find_candidates", "find_candidates_without_oracles",
    "find_candidates_permissive_given",
    "corroborated_surnames", "established_name_tokens",
    "mask_candidates", "mask_candidates_unnumbered",
    "mask_candidates_with_keeps", "mask_candidates_without_notability",
  ]);
  assert.deepEqual(
    Object.keys(spec.cases).filter((name) => !checked.has(name)),
    [],
    "the spec carries a primitive this port does not check",
  );
});
