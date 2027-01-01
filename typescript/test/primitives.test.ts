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
  ABBREVIATIONS, ASSOCIATION_CUES, ASSOCIATION_TYPES, DEFAULT_ASSOCIATION_SETTINGS, DEFAULT_INTERACTION,
  DEFAULT_SOURCE_ASSOCIATIONS, DEFAULT_SOURCE_RULE, DocumentSources, FUNCTION_WORDS,
  MAX_PROXIMITY, PROXIMITY_SENTENCE, SOURCE_RULES, SourceAllowlist, checkAssociationSettings,
} from "../src/sources.js";
import { normalize } from "../src/gazetteer.js";
import { stringItems } from "../src/items.js";
import { redactWithReport } from "../src/redact.js";
import { PlaceholderMinter } from "../src/minter.js";
import { redact } from "../src/redact.js";
import {
  ALLCAPS_RUN,
  ANY_TOKEN,
  CANDIDATE_RE,
  CLITICS,
  CORROBORATING_TIER,
  checkLiteraryCueWindow,
  DEFAULT_LITERARY_CUE_WINDOW,
  DEFAULT_PLACE_OF_BIRTH_KEEP,
  PLACE_KEEP_LEVELS,
  candidatesToMask,
  checkPlaceOfBirthKeep,
  DROPS_CAPITALS_MIN_RATE,
  FIRST_PERSON,
  HEADING_MAX_CHARS,
  HONORIFICS,
  LANDMARK_SUFFIXES,
  SURNAME_LANDMARKS,
  EVERYDAY_SURNAMES,
  EVERYDAY_PLACE_SURNAMES,
  SMALL_WORD_SURNAMES,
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
  CLAUSE_ADVERBS,
  CLAUSE_VERBS,
  isACommonLowerCaseWord,
  leadsAClause,
  type Candidate,
  type Span,
} from "../src/candidates.js";
import {
  FAME_LEVELS,
  DEFAULT_FULL_NAME_MIN_SITELINKS,
  bandsLoaded,
  checkFullNameMinSitelinks,
  parseFame,
  resetFameCache,
} from "../src/fame.js";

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
  assert.deepEqual([...SURNAME_LANDMARKS].sort(), spec.suffixes.surname_landmark);
  assert.deepEqual([...EVERYDAY_SURNAMES].sort(), spec.suffixes.surname_everyday);
  assert.deepEqual([...EVERYDAY_PLACE_SURNAMES].sort(), spec.suffixes.surname_everyday_place);
  assert.deepEqual([...SMALL_WORD_SURNAMES].sort(), spec.suffixes.surname_small_word);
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

test("the spec's mask-unless-vouched word lists and questions are this build's", () => {
  // Both lists are typed by hand in each port; the questions pin the adverb
  // slot, the -ly reach, the plural-noun trim and the lexicon's possessive fold.
  const s = spec.subjectOfAClause;
  assert.deepEqual([...CLAUSE_VERBS].sort(), s.verbs);
  assert.deepEqual([...CLAUSE_ADVERBS].sort(), s.adverbs);
  for (const q of s.leadsAClause) {
    assert.equal(leadsAClause(q.text, q.end), q.leads, JSON.stringify(q.text));
  }
  for (const q of s.commonLowerCase) {
    assert.equal(isACommonLowerCaseWord(q.word), q.common, q.word);
  }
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
  assert.equal(MAX_PROXIMITY, table.maxProximity);
  assert.deepEqual([...ABBREVIATIONS], table.abbreviations);
  assert.deepEqual(JSON.parse(JSON.stringify(DEFAULT_ASSOCIATION_SETTINGS)), table.associationSettings);
  assert.deepEqual(JSON.parse(JSON.stringify(DEFAULT_INTERACTION)), table.interaction);
  assert.deepEqual([...FUNCTION_WORDS].sort(), functionWords);
  const allowlist = new SourceAllowlist(sources);
  assert.deepEqual([...allowlist.terms].sort(), terms);
  assert.deepEqual([...allowlist.frontOnly].sort(), frontOnly);
  for (const row of cases) {
    const document = new DocumentSources(
      new SourceAllowlist(sources, row.rule, row.associations, row.settings), row.text, namesSomeoneTheWriterKnows, isACommonLowerCaseWord,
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
    { social: { proximity: Number.NaN } },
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

test("a classmate named for a figure leaks exactly the reference's names", () => {
  const { frame, names, leaks } = spec.classmateProbe;
  const none = { firstName: "", lastName: "", schoolName: "" };
  const got = names.filter((name: string) =>
    redact(frame.replace("{name}", name), none, { names: "gazetteer-lowercase" }).includes(name));
  assert.deepEqual(got, leaks);
});

test("a birth cue keeps a place up to the level the shared list says", () => {
  const { levels, default: dflt, cases, refusals } = spec.cuedPlaceKeep;
  assert.deepEqual([...PLACE_KEEP_LEVELS], levels);
  assert.equal(DEFAULT_PLACE_OF_BIRTH_KEEP, dflt);
  for (const { text, level, masks } of cases) {
    const got = candidatesToMask(text, { placeOfBirthKeep: level }).reverse().map((c) => c.text);
    assert.deepEqual(got, masks, `${level} / ${text}`);
  }
  for (const bad of refusals) {
    assert.throws(() => checkPlaceOfBirthKeep(bad), JSON.stringify(bad));
    assert.throws(() => maskCandidates("I was born in Ohio.", { placeOfBirthKeep: bad as never }), JSON.stringify(bad));
  }
});

test("the fame dial keeps a full name only at the sitelink level the shared cases say", () => {
  const { levels, default: dflt, cases, refusals } = spec.fullNameFameDial;
  assert.deepEqual([...FAME_LEVELS], levels);
  assert.equal(DEFAULT_FULL_NAME_MIN_SITELINKS, dflt);
  const none = { firstName: "", lastName: "", schoolName: "" };
  for (const { text, level, output } of cases) {
    assert.equal(redact(text, none, { fullNameMinSitelinks: level }), output, `${level} / ${text}`);
  }
  for (const bad of refusals) {
    // JSON.parse reads the reference's 20.0 as 20, a member of the set: JavaScript
    // has one number type, so that one refusal cannot be expressed and is skipped.
    if (typeof bad === "number" && (FAME_LEVELS as readonly number[]).includes(bad)) continue;
    assert.throws(() => checkFullNameMinSitelinks(bad), JSON.stringify(bad));
    assert.throws(() => redact("Hi.", none, { fullNameMinSitelinks: bad as never }), JSON.stringify(bad));
  }
});

test("the default dial never opens the fame asset, and a raised one does", () => {
  resetFameCache();
  const none = { firstName: "", lastName: "", schoolName: "" };
  assert.equal(redact("Malcolm Gladwell writes about outliers.", none), "Malcolm Gladwell writes about outliers.");
  assert.equal(bandsLoaded(), false);
  redact("Malcolm Gladwell writes about outliers.", none, { fullNameMinSitelinks: 50 });
  assert.equal(bandsLoaded(), true);
});

test("a dialled-out full name does not corroborate its bare surname", () => {
  const none = { firstName: "", lastName: "", schoolName: "" };
  const text = "Jackie Robinson played well. Robinson stole home that year.";
  assert.equal(redact(text, none), text);
  assert.ok(!redact(text, none, { fullNameMinSitelinks: 100 }).includes("Robinson"));
});

test("a truncated or unversioned fame asset throws", () => {
  assert.throws(() => parseFame("#!fame 1\n#!band 20 2\nmalcolm gladwell\n"), /truncated/);
  assert.throws(() => parseFame("#!band 20 1\nmalcolm gladwell\n"), /no format header/);
  assert.throws(() => parseFame("#!fame 2\n"), /format 2/);
  assert.deepEqual(
    [...parseFame("#!fame 1\n#!meta {}\n#!band 20 1\nmalcolm gladwell\n#!band 50 0\n")],
    [["malcolm gladwell", 20]],
  );
});

test("a window that is not a count of words is refused", () => {
  for (const bad of [-1, -0.5, Number.NaN, "4", true]) {
    assert.throws(() => maskCandidates("Thor left.", { literaryCueWindow: bad as never }), RangeError);
  }
});

test("each numeric option accepts, rounds, warns and refuses what the shared list says", () => {
  const warnings: string[] = [];
  const original = console.warn;
  const run = <T>(act: () => T): { got: T; warned: boolean } => {
    warnings.length = 0;
    console.warn = (message: string) => { warnings.push(message); };
    try {
      return { got: act(), warned: warnings.length > 0 };
    } finally {
      console.warn = original;
    }
  };
  const proximity = (value: unknown) => () =>
    checkAssociationSettings({ social: { proximity: value } } as never).types.social.proximity;
  const window = (value: unknown) => () => {
    maskCandidates("Thor left.", { literaryCueWindow: value as never });
    return checkLiteraryCueWindow(value as never);
  };
  for (const [rows, make] of [
    [spec.numericSettings.proximity, proximity], [spec.numericSettings.literary_cue_window, window],
  ] as const) {
    for (const { value, accepted, rounded, warns } of rows) {
      if (accepted) {
        const { got, warned } = run(make(value));
        assert.equal(got, rounded, JSON.stringify(value));
        assert.equal(warned, warns, `warns for ${JSON.stringify(value)}`);
      } else {
        assert.throws(make(value), RangeError, JSON.stringify(value));
      }
    }
  }
  // Not JSON, so pinned here; and the message prints them, where JSON.stringify said "null".
  for (const bad of [Number.NaN, Infinity, -Infinity]) {
    assert.throws(proximity(bad), new RegExp(`got ${String(bad)}$`));
    assert.throws(() => maskCandidates("Thor left.", { literaryCueWindow: bad }), RangeError);
  }
});

const camel = (name: string): string => name.replace(/_(\w)/g, (_m, c: string) => c.toUpperCase());

/** Runs `act`, returning whether it threw and every warning it printed. */
function observe(act: () => unknown): { threw: boolean; warnings: string[] } {
  const warnings: string[] = [];
  const original = console.warn;
  console.warn = (message: string) => { warnings.push(message); };
  try {
    act();
    return { threw: false, warnings };
  } catch {
    return { threw: true, warnings };
  } finally {
    console.warn = original;
  }
}

test("a list-of-strings option reads what the shared list says", () => {
  for (const row of spec.stringLists.values) {
    let items: unknown[] = [];
    const { threw, warnings } = observe(() => { items = stringItems("x", row.value); });
    assert.equal(!threw, row.accepted, JSON.stringify(row.value));
    if (row.accepted) {
      assert.deepEqual(items, row.items, JSON.stringify(row.value));
      assert.equal(warnings.length > 0, row.warns, JSON.stringify(row.value));
    }
  }
});

test("a list-of-strings option also takes a Set, a generator and a Map, and warns only for a Map", () => {
  function* gen() { yield "a"; yield "b"; }
  assert.deepEqual(stringItems("x", new Set(["a", "b"])), ["a", "b"]);
  assert.deepEqual(stringItems("x", gen()), ["a", "b"]);
  const mapped = observe(() => stringItems("x", new Map([["k", "v"]])));
  assert.equal(mapped.threw, false);
  assert.equal(mapped.warnings.length, 1);
  assert.throws(() => stringItems("x", new Map([["k", 1]])), TypeError);
});

test("a bad option refuses on empty text, and a warning never prints the payload", () => {
  const identity = { firstName: "", lastName: "", schoolName: "" };
  for (const { options, accepted, warns } of spec.stringLists.redactorOptions) {
    const given = Object.fromEntries(Object.entries(options).map(([key, value]) => [camel(key), value]));
    const { threw, warnings } = observe(() => redactWithReport("", identity, given as never));
    assert.equal(!threw, accepted, JSON.stringify(options));
    if (accepted) assert.equal(warnings.length > 0, warns, JSON.stringify(options));
  }
  const secret = "Zorblax-Quentin";
  const { warnings } = observe(() => stringItems("sources", { k: secret }));
  assert.equal(warnings.length, 1);
  assert.ok(!warnings[0]!.includes(secret));
  assert.throws(() => stringItems("sources", { k: 1, j: secret }), (e: Error) => !e.message.includes(secret));
});

test("a prebuilt SourceAllowlist refuses any option beside it, and the defaults are frozen", () => {
  const identity = { firstName: "", lastName: "", schoolName: "" };
  const built = new SourceAllowlist(["Thor and the hammer"]);
  assert.doesNotThrow(() => redactWithReport("", identity, { sources: built }));
  for (const extra of [
    { sourceRule: "every" }, { sourceAssociations: [] }, { sourceAssociationSettings: {} },
  ]) {
    assert.throws(() => redactWithReport("", identity, { sources: built, ...extra } as never), /prebuilt/);
  }
  for (const frozen of [
    DEFAULT_ASSOCIATION_SETTINGS, DEFAULT_ASSOCIATION_SETTINGS.social, DEFAULT_ASSOCIATION_SETTINGS.social.terms,
    DEFAULT_ASSOCIATION_SETTINGS.social.ignore, DEFAULT_INTERACTION, DEFAULT_INTERACTION.writer_actions,
    DEFAULT_SOURCE_ASSOCIATIONS,
  ]) {
    assert.ok(Object.isFrozen(frozen));
  }
});

test("the gazetteer's fold matches the reference, Final_Sigma included", () => {
  for (const [name, key] of spec.gazetteerNormalize) assert.equal(normalize(name), key, name);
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
