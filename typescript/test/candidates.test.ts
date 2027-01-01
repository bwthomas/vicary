/**
 * Tokenisation and span boundaries, pinned against the reference implementation.
 *
 * **Every expected value in this file was captured by running the Python
 * functions**, not by reading them. The probe fed 16 texts and 11 token lists
 * through `_is_stop`, `_classify`, `_trim`, `_WORD_TOKEN`, `_LOWER_TOKEN`,
 * `_ANY_TOKEN`, `_CANDIDATE_RE`, `_PROTECTED`, `_sentence_starts`,
 * `_emphasis_spans`, `_heading_spans` and `find_title_spans` in both languages
 * and diffed the JSON: 0 differences. What follows is the load-bearing subset of
 * that sweep, written out so a regression fails a build rather than waiting for
 * somebody to re-run a probe.
 *
 * The sweep found one real divergence before it found agreement, and the
 * `naïve` case below is its regression test. Python's `\b` is Unicode-aware and
 * JavaScript's is ASCII-only, so a transliterated `\b[a-z]` matches `ve` inside
 * `naïve` — a lowercase token the reference never produces, feeding a route whose
 * whole job is deciding what is a name.
 */

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { conformanceDir } from "../src/conformance.js";
import { load as loadLexicon } from "../src/lexicon.js";
import { redact } from "../src/redact.js";

import {
  ALLCAPS_RUN,
  isALetterNotAName,
  capitalisesInsideAWord,
  capitalisesOrdinaryWords,
  hasInteriorCapital,
  suppressedAsAWordTheWriterAlsoWritesLowerCase,
  writtenInLowerCase,
  OVERRIDABLE_TIERS,
  ANY_TOKEN,
  CANDIDATE_RE,
  CONSISTENT,
  DETERMINERS,
  DROPS_CAPITALS_MIN_RATE,
  HEADING_MAX_CHARS,
  INCONSISTENT,
  LOWERCASE,
  LOWERCASE_MIN_TOKENS,
  LOWER_TOKEN,
  MARKS_PROPER_NOUNS_MIN,
  MID_SENTENCE_CAP,
  ORG_SUFFIXES,
  PROTECTED,
  SILENT,
  STOP_WORDS,
  TITLE_MAX_TOKENS,
  WORD_TOKEN,
  capitalIsTheOnlyEvidence,
  capitalisationHabit,
  classify,
  corroborated,
  dropsCapitals,
  emphasisSpans,
  findTitleSpans,
  headingSpans,
  isStop,
  marksProperNouns,
  midSentenceCapitals,
  namesSomeoneInTheWritersLife,
  namesSomeoneTheWriterKnows,
  relationLedTitleIsInternallyMixed,
  titleIsTheWritersOwnRelation,
  overlaps,
  placeholderFor,
  sentenceStarts,
  suppressedAsAnUnevidencedCapital,
  trim,
  withoutClitic,
  candidatesToMask,
  maskCandidates,
  type Candidate,
  coordinatedListMembers,
  invertedNameHalves,
  type CapitalisationHabit,
  type Span,
  findTitledLowercaseCandidates,
} from "../src/candidates.js";

/** `[start, end, matched]` for every match, the shape the reference probe dumped. */
function matches(pattern: RegExp, text: string): [number, number, string][] {
  return [...text.matchAll(pattern)].map((match) => [
    match.index,
    match.index + match[0].length,
    match[0],
  ]);
}

function plain(spans: Span[]): [number, number][] {
  return spans.map(([start, end]) => [start, end]);
}

// ---------------------------------------------------------------------------
// The stoplist, and what a stop word is
// ---------------------------------------------------------------------------

test("the stoplist is the shipped 845 words, not a transliteration", () => {
  // Both halves, unioned. See `lexicon.test.ts` for the partition itself.
  assert.equal(STOP_WORDS.size, 845);
});

test("a clitic is stripped before the stoplist is consulted", () => {
  // `[A-Z][A-Za-z'’]*` matches "I'm" as one token, so without stripping the tail
  // the stoplist never sees the word — "I'm" and "As" were the two most common
  // over-fires on real prose. Both apostrophes, because a word processor curls
  // them and half the corpus arrives that way.
  assert.equal(isStop("I'm"), true);
  assert.equal(isStop("I’m"), true);
  assert.equal(isStop("It's"), true);
  assert.equal(isStop("he'd"), true);
  // "Won" is not a stop word, so stripping the tail does not rescue it.
  assert.equal(isStop("Won't"), false);
  assert.equal(isStop("Won’t"), false);
});

test("the un-apostrophized spellings students type are stoplisted directly", () => {
  // There is no clitic boundary to find in "im", and "im" is a given name in
  // Wikidata — which is how "im faithfull" and "im going" became name candidates.
  for (const token of ["im", "dont", "thats"]) {
    assert.equal(isStop(token), true, `${token} should be a stop word`);
  }
});

test("a bare clitic is not itself a stop word", () => {
  // `len(word) > len(clitic)` in the reference: stripping "'s" off "'s" would
  // leave nothing, and an empty string is not a stoplist hit in either language.
  assert.equal(isStop("'s"), false);
  assert.equal(isStop("n't"), false);
  assert.equal(isStop("'"), false);
});

test("trailing punctuation and case do not hide a stop word", () => {
  assert.equal(isStop("The"), true);
  assert.equal(isStop("the"), true);
  assert.equal(isStop("Mrs."), true);
  assert.equal(isStop("Mrs"), true);
  assert.equal(isStop("A"), true);
});

test("honorifics that are not stoplisted stay available as name heads", () => {
  // "Dr" is stoplisted so a bare "Dr." cannot become a candidate; "Coach" is not,
  // and the asymmetry is the reference's, pinned here so a port cannot quietly
  // normalise it away.
  assert.equal(isStop("Dr"), true);
  assert.equal(isStop("Coach"), false);
  assert.equal(isStop("Terrence"), false);
  assert.equal(isStop("SLAM"), false);
});

// ---------------------------------------------------------------------------
// Trimming a match into runs
// ---------------------------------------------------------------------------

test("an interior stop word splits a span rather than trimming its edges", () => {
  // "MY BEST FRIEND DESHAWN PRITCHARD WOULD NEVER" is one match, because in an
  // all-caps sentence every token is capitalised. The name is in the middle, so
  // edge-trimming would keep the whole shout.
  assert.deepEqual(
    trim(["My", "Best", "Friend", "Deshawn", "Pritchard", "Would", "Never"]),
    [["Deshawn", "Pritchard"]],
  );
  assert.deepEqual(trim(["Coach", "Ruiz", "And", "Marisol"]), [
    ["Coach", "Ruiz"],
    ["Marisol"],
  ]);
});

test("an honorific introducing a name keeps the span whole", () => {
  // Masking only the surname leaves the relationship and the surname's position
  // in the text, which is most of what a reader needed the name for.
  assert.deepEqual(trim(["Mrs.", "Okonkwo"]), [["Mrs.", "Okonkwo"]]);
});

test("an honorific introducing nothing is dropped", () => {
  assert.deepEqual(trim(["Mrs."]), []);
  assert.deepEqual(trim(["Dr", "The"]), []);
});

test("a span with no stop words survives unsplit", () => {
  assert.deepEqual(trim(["Terrence", "Okonkwo"]), [["Terrence", "Okonkwo"]]);
});

// ---------------------------------------------------------------------------
// Typing the span
// ---------------------------------------------------------------------------

test("an org suffix types the span ORGANIZATION with no oracle wired", () => {
  assert.equal(classify(["Acme", "Inc."]), "ORGANIZATION");
  assert.equal(classify(["Terrence", "Okonkwo"]), "NAME");
});

test("without a settlement oracle every non-organization span is a NAME", () => {
  // The behaviour before the tier existed, and the behaviour a caller that wires
  // no oracles still gets.
  assert.equal(classify(["Akron"]), "NAME");
  assert.equal(classify(["Springfield", "Township"]), "NAME");
});

test("the settlement lookup beats the org suffix", () => {
  // Changed 2026-08-11: a lookup beats a guess, uniformly. The tier vouches for
  // the whole string on an exact match; a suffix is a guess from a word ending.
  // Both rows mask, so only the word a student reads outbound turns on it — and
  // of the 16 real tier entries carrying both, 12 are ordinary towns.
  const settlement = (name: string) =>
    new Set(["akron", "acme inc.", "springfield township"]).has(name.toLowerCase());
  assert.equal(classify(["Acme", "Inc."], settlement), "LOCATION");
  assert.equal(classify(["Akron"], settlement), "LOCATION");
  assert.equal(classify(["Springfield", "Township"], settlement), "LOCATION");
  // The case that actually occurs: no tier vouches, so the suffix types it.
  assert.equal(classify(["Progressive", "Insurance"], settlement), "ORGANIZATION");
});

test("only the last token is consulted for an org suffix", () => {
  assert.ok(ORG_SUFFIXES.has("school"));
  assert.equal(classify(["Westfield", "High", "School"]), "ORGANIZATION");
  assert.equal(classify(["School", "Of", "Rock"]), "NAME");
});

test("a placeholder is typed only for the kinds that have one", () => {
  assert.equal(placeholderFor("NAME"), "{NAME}");
  assert.equal(placeholderFor("ORGANIZATION"), "{ORGANIZATION}");
  assert.equal(placeholderFor("LOCATION"), "{LOCATION}");
});

// ---------------------------------------------------------------------------
// The token patterns
// ---------------------------------------------------------------------------

test("the candidate pattern keeps an honorific, initials, hyphens and the possessive", () => {
  assert.deepEqual(matches(CANDIDATE_RE, "Mrs. Okonkwo taught us. Dr Ruiz did not."), [
    [0, 12, "Mrs. Okonkwo"],
    [24, 31, "Dr Ruiz"],
  ]);
  assert.deepEqual(
    matches(CANDIDATE_RE, "J. R. R. Tolkien wrote it, and so did T.S. Eliot."),
    [
      [0, 16, "J. R. R. Tolkien"],
      [38, 48, "T.S. Eliot"],
    ],
  );
  assert.deepEqual(
    matches(CANDIDATE_RE, "Marguerite Delacroix-Whitfield and O'Brien were there."),
    [
      [0, 30, "Marguerite Delacroix-Whitfield"],
      [35, 42, "O'Brien"],
    ],
  );
  // The possessive comes with the name rather than being left behind as a
  // fragment, curly apostrophe included.
  assert.deepEqual(
    matches(
      CANDIDATE_RE,
      "Terrence's older brother, Narciso's friend, and Lincoln’s hat.",
    ),
    [
      [0, 10, "Terrence's"],
      [26, 35, "Narciso's"],
      [48, 57, "Lincoln’s"],
    ],
  );
});

test("a lowercase particle stays inside the name", () => {
  // Without this "Vincent van Gogh" generates two candidates and the gazetteer
  // has to know both halves.
  assert.deepEqual(
    matches(CANDIDATE_RE, "My inspiration, Vincent van Gogh, painted for years."),
    [
      [0, 2, "My"],
      [16, 32, "Vincent van Gogh"],
    ],
  );
});

test("the candidate pattern sees the word inside a placeholder, which is why PROTECTED exists", () => {
  // Not a defect to fix here: the bare word inside the braces is capitalised, so
  // generation produces it and the protected-span pass is what removes it. Pinned
  // so a port that "fixes" the pattern instead diverges from the reference.
  assert.deepEqual(
    matches(CANDIDATE_RE, "{NAME_1} met @PERSON2 and {LOCATION} last June."),
    [
      [1, 5, "NAME"],
      [14, 20, "PERSON"],
      [27, 35, "LOCATION"],
      [42, 46, "June"],
    ],
  );
  assert.deepEqual(
    matches(PROTECTED, "{NAME_1} met @PERSON2 and {LOCATION} last June."),
    [
      [0, 8, "{NAME_1}"],
      [13, 21, "@PERSON2"],
      [26, 36, "{LOCATION}"],
    ],
  );
});

test("the lowercase route cannot claim the tail of a capitalised word", () => {
  // There is no word boundary between the "T" and the "errence" of "Terrence", so
  // the capitalised route keeps exclusive claim on anything it can see.
  assert.deepEqual(matches(LOWER_TOKEN, "Terrence Okonkwo came over"), [
    [17, 21, "came"],
    [22, 26, "over"],
  ]);
});

test("an accented letter is a word character, as it is in the reference", () => {
  // The divergence the parity sweep caught. JavaScript's `\b` is ASCII-only, so a
  // transliterated `\b[a-z]` finds a boundary inside "naïve" and emits "ve" —
  // a lowercase token the reference never produces. Since Latin-1 letters joined
  // the word classes, the reference emits the whole word, accents included.
  assert.deepEqual(matches(LOWER_TOKEN, "naïve café Renée went home. i did too."), [
    [0, 5, "naïve"],
    [6, 10, "café"],
    [17, 21, "went"],
    [22, 26, "home"],
    [28, 29, "i"],
    [30, 33, "did"],
    [34, 37, "too"],
  ]);
});

test("the word patterns differ only in the case they admit", () => {
  const text = "Then SLAM! the door closed and Marisol laughed.";
  assert.deepEqual(matches(WORD_TOKEN, text), matches(ANY_TOKEN, text));
  assert.deepEqual(
    matches(WORD_TOKEN, text).map(([, , token]) => token),
    ["Then", "SLAM", "the", "door", "closed", "and", "Marisol", "laughed"],
  );
});

// ---------------------------------------------------------------------------
// Sentence starts
// ---------------------------------------------------------------------------

test("a sentence begins at the start of the text", () => {
  assert.deepEqual([...sentenceStarts("My cousin Terrence Okonkwo came over.")], [0]);
});

test("an opening quote begins a sentence, so its capital is orthographic", () => {
  // Quoted material is how feedback refers to a student's own words, and "vivid
  // words like 'Giggles filled the school'" put a capital on `Giggles` for the
  // same orthographic reason a full stop does. It masked as a name in text a
  // student reads.
  assert.deepEqual(
    [...sentenceStarts('vivid words like "Giggles filled the school" stand out')].sort(
      (a, b) => a - b,
    ),
    [0, 18],
  );
});

test("a line break begins a sentence and terminal punctuation does too", () => {
  assert.deepEqual(
    [...sentenceStarts("One line.\n\nAnother line.\nA third.")].sort((a, b) => a - b),
    [0, 11, 25],
  );
});

test("an apostrophe inside a word is not an opening quote", () => {
  // The quote must not be preceded by a letter, so "don't" and "Narciso's" are
  // untouched — otherwise every possessive would start a sentence.
  assert.deepEqual([...sentenceStarts("I don't think Narciso's cat minds")], [0]);
});

// ---------------------------------------------------------------------------
// Emphasis
// ---------------------------------------------------------------------------

test("a short all-caps run is emphasis", () => {
  // Where "SLAM", "WHACK", "LAUGHTER" and "REDACT" came from on real student
  // writing: the informal register's italics.
  assert.deepEqual(plain(emphasisSpans("Then SLAM! the door closed and Marisol laughed.")), [
    [5, 9],
  ]);
});

test("a run of ALLCAPS_RUN words or more is not emphasis", () => {
  // A long all-caps run is a writer who has stopped using case at all, and the
  // stoplist carries the whole decision there.
  assert.equal(ALLCAPS_RUN, 3);
  assert.deepEqual(
    plain(emphasisSpans("MY BEST FRIEND DESHAWN PRITCHARD WOULD NEVER.")),
    [],
  );
  assert.deepEqual(plain(emphasisSpans("THIS IS BAD")), []);
  assert.deepEqual(plain(emphasisSpans("THIS IS")), [[0, 7]]);
});

test("single-character tokens are not a shout", () => {
  // "I" is upper-case for every writer, and the initials in "J. R. Tolkien" are
  // part of a name rather than a shout.
  assert.deepEqual(
    plain(emphasisSpans("J. R. R. Tolkien wrote it, and so did T.S. Eliot.")),
    [],
  );
  assert.deepEqual(plain(emphasisSpans("I went home")), []);
});

// ---------------------------------------------------------------------------
// Headings
// ---------------------------------------------------------------------------

test("a short unpunctuated line after a blank line is a heading", () => {
  const text =
    "Horses\n\nThe first horses were small.\n\nHorse Families\n\nThey live in herds.";
  assert.deepEqual(plain(headingSpans(text)), [
    [0, 6],
    [38, 52],
  ]);
});

test("the blank line is what separates a heading from a wrapped line", () => {
  // Body prose here is hard-wrapped, so "The INternet as we know it today first"
  // is a short unpunctuated line too. First-in-document counts as preceded by a
  // blank, which is why this one is still read as a heading — and why the second
  // line, mid-paragraph, is not.
  const text = "The INternet as we know it today first\nappeared in a lab.";
  assert.deepEqual(plain(headingSpans(text)), [[0, 38]]);
});

test("a sentence is not a heading, however short", () => {
  assert.deepEqual(plain(headingSpans("My cousin Terrence Okonkwo came over.")), []);
  assert.deepEqual(plain(headingSpans("Short.")), []);
  assert.deepEqual(plain(headingSpans("Short!")), []);
  assert.deepEqual(plain(headingSpans("Short?")), []);
});

test("a line at or over the length limit is prose", () => {
  const long = "x".repeat(HEADING_MAX_CHARS);
  assert.deepEqual(plain(headingSpans(long)), []);
  assert.deepEqual(plain(headingSpans("x".repeat(HEADING_MAX_CHARS - 1))), [
    [0, HEADING_MAX_CHARS - 1],
  ]);
});

test("overlap is half-open on both ends", () => {
  const spans: Span[] = [[5, 9]];
  assert.equal(overlaps(spans, 0, 5), false);
  assert.equal(overlaps(spans, 9, 12), false);
  assert.equal(overlaps(spans, 4, 6), true);
  assert.equal(overlaps(spans, 8, 12), true);
  assert.equal(overlaps([], 0, 100), false);
});

// ---------------------------------------------------------------------------
// The title scan
// ---------------------------------------------------------------------------

const TITLES = ["to kill a mockingbird", "the lion king", "charlotte's web", "the lion"];
const isTitle = (text: string) =>
  TITLES.includes(text.toLowerCase().replaceAll("’", "'"));
const isPrefix = (key: string) =>
  TITLES.some((title) => title === key || title.startsWith(`${key} `));

test("a title is claimed whole, across the stop word that would split it", () => {
  // The whole reason this runs before generation: "To Kill a Mockingbird" splits
  // on the stoplisted "a" and comes back as "To {NAME} a {NAME}", which no lookup
  // on either half can undo.
  assert.deepEqual(plain(findTitleSpans("I read To Kill a Mockingbird last year.", isTitle, isPrefix)), [
    [7, 28],
  ]);
});

test("the longest title wins and the scan resumes after it", () => {
  // "The Lion" is also a title here, so a shortest-match scan would claim it and
  // leave "King" to generation.
  assert.deepEqual(
    plain(findTitleSpans("The Lion King is my favourite film.", isTitle, isPrefix)),
    [[0, 13]],
  );
});

test("a curly apostrophe is folded before the prefix walk", () => {
  // A word processor turns every apostrophe curly, so "Charlotte’s Web" tokenises
  // with a character the gazetteer's keys never contain and the walk would stop on
  // its first token.
  assert.deepEqual(
    plain(findTitleSpans("We read Charlotte’s Web in class.", isTitle, isPrefix)),
    [[8, 23]],
  );
});

test("the prefix walk and the exhaustive scan agree", () => {
  // `isPrefix` is a cost optimisation, not a semantic one. If the two disagree the
  // optimisation is a behaviour change wearing a performance costume.
  for (const text of [
    "I read To Kill a Mockingbird last year.",
    "The Lion King is my favourite film.",
    "We read Charlotte’s Web in class.",
    "Nothing here matches any title at all.",
  ]) {
    assert.deepEqual(
      plain(findTitleSpans(text, isTitle, isPrefix)),
      plain(findTitleSpans(text, isTitle)),
      text,
    );
  }
});

test("requiresCapital skips a lowercase title head", () => {
  // In a document that capitalises its proper nouns, a title's first word is
  // capitalised too. Documents that do NOT capitalise are scanned at every
  // position, because there the case carries nothing.
  const lower = "i read to kill a mockingbird last year.";
  assert.deepEqual(plain(findTitleSpans(lower, isTitle, isPrefix)), [[7, 28]]);
  assert.deepEqual(plain(findTitleSpans(lower, isTitle, isPrefix, true)), []);
});

test("a single-token title is never matched", () => {
  // "It" and "Up" must not make ordinary words permanently notable.
  const single = (text: string) => text.toLowerCase() === "it";
  assert.deepEqual(plain(findTitleSpans("It was a dark night.", single)), []);
});

test("the token limit is a named limit, not an oversight", () => {
  // The tier's longest entry is 36 tokens, but scanning that far costs 36 lookups
  // per token position for titles nobody writes in an essay. 8 covers "To Kill a
  // Mockingbird"; "The Curious Incident of the Dog in the Night-Time" is 10.
  assert.equal(TITLE_MAX_TOKENS, 8);
  const nine = "a b c d e f g h i";
  assert.deepEqual(plain(findTitleSpans(nine, (text) => text === nine)), []);
  const eight = "a b c d e f g h";
  assert.deepEqual(plain(findTitleSpans(eight, (text) => text === eight)), [[0, 15]]);
});

// ---------------------------------------------------------------------------
// The constants the later pieces read
// ---------------------------------------------------------------------------

test("the determiner list is the structural signal it claims to be", () => {
  // English does not put a bare determiner in front of a person's given name, so
  // this does not grow with the corpus. Possessives are in it: a student writes
  // "my cousin terrence", never "my terrence".
  assert.equal(DETERMINERS.size, 35);
  for (const word of ["a", "an", "the", "my", "their", "enough"]) {
    assert.ok(DETERMINERS.has(word), `${word} should be a determiner`);
  }
  assert.equal(DETERMINERS.has(""), false);
});

test("the lowercase route's floor is two tokens", () => {
  // The single decision that makes that route affordable.
  assert.equal(LOWERCASE_MIN_TOKENS, 2);
});

// ---------------------------------------------------------------------------
// How this writer uses capital letters
//
// Same provenance as everything above: 16 documents through both
// implementations' `capitalisation_habit`, `_mid_sentence_capitals` and
// `_capital_is_the_only_evidence`, diffed as JSON, 0 differences. What follows
// pins the four states, the heading exclusion, and the rate asymmetry.
// ---------------------------------------------------------------------------

test("a writer who marks proper nouns and keeps sentence capitals is consistent", () => {
  assert.equal(
    capitalisationHabit(
      "We drove to Akron in July. My cousin Terrence met us there. " +
        "Later Marisol showed up with Deshawn and we all went to Ohio.",
    ),
    CONSISTENT,
  );
});

test("a writer who marks nothing and drops openings is lowercase", () => {
  assert.equal(
    capitalisationHabit("then terrence okonkwo showed up. i was so happy. we went home."),
    LOWERCASE,
  );
});

test("a writer who does both is inconsistent, which is the cell the booleans had none for", () => {
  // Suppressing the lowercase route loses the names they wrote lower-case;
  // opening it wide fires on ordinary words. So there is no document-level answer
  // here — the band falls through to per-token evidence.
  assert.equal(
    capitalisationHabit(
      "My cousin Terrence came over. my aunt Marisol drove. " +
        "we went to Akron. then Deshawn showed up. i was tired.",
    ),
    INCONSISTENT,
  );
});

test("a document that says nothing either way is silent, and silence is not consent", () => {
  // Reading it as consent is what put "line circles" and "tone toward" in front
  // of a student: a 108-290 character feedback field is ordinary prose with
  // nothing in it to capitalise.
  assert.equal(
    capitalisationHabit("Nothing here is capitalised mid sentence at all. It is only prose."),
    SILENT,
  );
  assert.equal(capitalisationHabit(""), SILENT);
});

test("a bare lower-case i alone is enough to read the writer as dropping capitals", () => {
  // The higher-precision tell: 26 of the 27 un-scrubbed documents have none at
  // all, and the one that does has nine. So it stays a boolean on both sides of
  // the floor, with no rate to soften it.
  assert.equal(
    capitalisationHabit("The Dog barked at Marisol. i ran. Then Terrence came over."),
    INCONSISTENT,
  );
});

test("one mid-sentence capital is under the floor", () => {
  // 2 rather than 1 only to tolerate a single stray capital. Lower-cased, every
  // one of the 36 measured documents scores 0, so the separation is not delicate.
  assert.equal(MARKS_PROPER_NOUNS_MIN, 2);
  assert.equal(capitalisationHabit("I met Marisol today. She was nice."), SILENT);
  assert.equal(
    capitalisationHabit("I met Marisol today. I also saw Deshawn there."),
    CONSISTENT,
  );
});

test("the rate is consulted above the floor and not below it, and the same rate decides opposite ways", () => {
  // The asymmetry is the measurement, not an oversight, and this pair is it: two
  // documents one percentage point apart in drop rate, treated differently
  // because only one of them has a presence signal to weigh the drop against.
  //
  // Above — 3 marks, 1 stylistic lower-case opening in 12 sentences (8.3%). The
  // rate says "a writer who typed one typo", which is `marching-to-his-own-beat`,
  // an NWP anchor paper marking 26 proper nouns correctly that the boolean
  // libelled.
  const typoCapitaliser =
    "Marisol went to Akron. She met Deshawn. They saw Terrence. We drove home. " +
    "She waved. He smiled. They left. It rained. We slept. boy did we laugh. " +
    "She called again. He answered.";
  assert.equal(capitalisationHabit(typoCapitaliser), CONSISTENT);

  // Below — 0 marks, 1 lower-case opening in 11 sentences (9.1%). Nothing to weigh
  // it against, so the one bit is taken conservatively. Applying the rate here
  // cost a held-out name: in carrier essay 20739 it demoted a genuine
  // lower-case-writing document to `silent`, withdrew the permissive path, and
  // leaked "terrence okonkwo". Held-out recall 28/28 to 27/28.
  const belowFloor =
    "The dog barked. The cat ran. The bird flew. The fish swam. The cow mooed. " +
    "The pig oinked. The hen clucked. The duck quacked. The goat bleated. " +
    "The horse neighed. the sheep baaed.";
  assert.equal(capitalisationHabit(belowFloor), LOWERCASE);
  assert.equal(DROPS_CAPITALS_MIN_RATE, 0.1);
});

test("the heading exclusion can move a document across the floor", () => {
  // A heading is title-cased, so every capital in it is orthographic. Counting
  // them let a heading vouch for its own words. Here it is the whole difference
  // between a document that marks proper nouns and one that says nothing.
  const text =
    "Horse Families\n\nThe first horses were small. They lived in herds.\n\n" +
    "Breeds I Like\n\nMy favourite is the Arabian.";
  assert.equal(capitalisationHabit(text, headingSpans(text)), SILENT);
  assert.equal(capitalisationHabit(text), CONSISTENT);
});

test("the two predicates cannot contradict each other, which is the point of the four states", () => {
  // `141-433` has two mid-sentence capitals and six lower-case sentence openings,
  // so under the old booleans it was simultaneously a writer who capitalises and
  // a writer who does not, and whichever predicate a call site read decided the
  // treatment.
  const table: [CapitalisationHabit, boolean, boolean][] = [
    [CONSISTENT, true, false],
    [INCONSISTENT, true, true],
    [LOWERCASE, false, true],
    [SILENT, false, false],
  ];
  for (const [habit, marks, drops] of table) {
    assert.equal(marksProperNouns(habit), marks, habit);
    assert.equal(dropsCapitals(habit), drops, habit);
  }
});

test("the habit state is the string the reference's enum carries", () => {
  // So the two languages can be diffed on the wire without a mapping table in
  // between, which is where a fifth state would otherwise appear.
  assert.deepEqual([CONSISTENT, INCONSISTENT, LOWERCASE, SILENT], [
    "consistent",
    "inconsistent",
    "lowercase",
    "silent",
  ]);
});

// ---------------------------------------------------------------------------
// Per-token testimony
// ---------------------------------------------------------------------------

test("a capital the writer chose is testimony; one orthography forced is not", () => {
  // A writer who put a capital on "Cade" somewhere other than a sentence start has
  // told us "Cade" is a name in this document; one who only ever writes
  // "Eventually" after a full stop has told us nothing, because orthography would
  // have put that capital there anyway.
  //
  // "i" is in the answer, and it is unreachable rather than wrong. The two
  // channels that read capitals disagree about the first person: the
  // document-level counter matches `[A-Z][a-z]{2,}`, so a bare "I" cannot vote on
  // whether the writer marks proper nouns — every writer capitalises it. This
  // per-token channel has no such filter.
  //
  // It cannot reach a decision. The only consumer is the corroboration guard,
  // which asks this set about the tokens of a candidate *run*, and runs come from
  // `trim`, which drops stop words. "I" is a stop word and is not an honorific, so
  // `trim(["I"])` is `[]` and no run can ever carry the token this entry would
  // answer for. Measured, not argued: removing "i" from the set leaves all 51
  // golden frames byte-identical.
  //
  // So it is pinned as-is. A port that "fixes" it diverges from the reference for
  // no behavioural gain.
  const text = "I met Marisol today. Eventually I also saw Deshawn there.";
  assert.deepEqual(
    [...midSentenceCapitals(text, sentenceStarts(text))].sort(),
    ["deshawn", "i", "marisol"],
  );
  // The document-level counter sees the same two names and not the "I".
  assert.deepEqual(
    [...text.matchAll(MID_SENTENCE_CAP)].map((match) => match[1]),
    ["Marisol", "Deshawn"],
  );
});

test("an all-caps token cannot corroborate itself", () => {
  // Load-bearing rather than tidy: without the exclusion "SLAM" is its own
  // mid-sentence capital, so every emphasis shout would clear the bar the
  // emphasis rule had just raised.
  const text = "Then SLAM! the door closed and Marisol laughed at Deshawn.";
  assert.deepEqual(
    [...midSentenceCapitals(text, sentenceStarts(text))].sort(),
    ["deshawn", "marisol"],
  );
});

test("a heading's capitals are not testimony about its own words", () => {
  // Counting them let "The First Horses" vouch for "Horses" as a name — the
  // heading corroborating itself, one line removed.
  const text =
    "Horse Families\n\nThe first horses were small. They lived in herds.\n\n" +
    "Breeds I Like\n\nMy favourite is the Arabian.";
  assert.deepEqual(
    [...midSentenceCapitals(text, sentenceStarts(text), headingSpans(text))].sort(),
    ["arabian"],
  );
  assert.deepEqual(
    [...midSentenceCapitals(text, sentenceStarts(text))].sort(),
    ["arabian", "families", "i", "like"],
  );
});

test("a multi-token span carries evidence beyond its capitals", () => {
  // "Sadie Johnson" is a *shape*, which a single capitalised word is not.
  const text = "Terrence Okonkwo came over that summer.";
  const starts = sentenceStarts(text);
  assert.equal(capitalIsTheOnlyEvidence(["Terrence"], 0, starts, []), true);
  assert.equal(capitalIsTheOnlyEvidence(["Terrence", "Okonkwo"], 0, starts, []), false);
});

test("inside a heading, a multi-token span is not a shape", () => {
  // Title case capitalises every word, so the second capital is as orthographic as
  // the first. "My Brother Terrence Okonkwo" as a heading needs the given-name
  // tier rather than its own capitals — the bar every unevidenced capital clears.
  const text = "The INternet as we know it today first\nappeared in a lab in Ohio.";
  const starts = sentenceStarts(text);
  const headings = headingSpans(text);
  assert.deepEqual(headings.map(([s, e]) => [s, e]), [[0, 38]]);
  assert.equal(
    capitalIsTheOnlyEvidence(["Terrence", "Okonkwo"], 0, starts, [], headings),
    true,
  );
  assert.equal(capitalIsTheOnlyEvidence(["Terrence", "Okonkwo"], 0, starts, []), false);
});

test("a capital inside an emphasis shout is not the writer's choice either", () => {
  const text = "Then SLAM! the door closed and Marisol laughed.";
  const starts = sentenceStarts(text);
  const emphasis = emphasisSpans(text);
  assert.deepEqual(plain(emphasis), [[5, 9]]);
  assert.equal(capitalIsTheOnlyEvidence(["SLAM"], 5, starts, emphasis), true);
  // Mid-sentence, outside the shout: a choice the writer made.
  assert.equal(capitalIsTheOnlyEvidence(["Marisol"], 31, starts, emphasis), false);
});

// ---------------------------------------------------------------------------
// Piece 3 — the sentence-initial corroboration guard
//
// Every answer below was recorded by running the reference implementation and
// this one over the same corpus and diffing, not by reading either source. The
// harness was negative-controlled first: giving the two channels different strip
// sets — the exact defect the reference's own comment records having fixed —
// diverges `corroborated` on four corpus entries and the guard on the closing-
// quote one, so an agreement here is a measurement rather than a coincidence.
//
// The guard is ~98% precise on real prose: 133 occurrences over 101 distinct
// spans suppressed, 99 of the 101 correctly. It is NOT the defect and must not be
// "fixed" — the tier feeding it was, and that was addressed in 0.1.0.
// ---------------------------------------------------------------------------

/** The stand-in given-name tier the probe used. */
const isGiven = (name: string) =>
  new Set(["terrence", "marisol", "sadie", "deshawn", "cade"]).has(name);

test("an unevidenced sentence-initial capital is suppressed", () => {
  // The whole purpose. "Words" opens the sentence, so orthography put the capital
  // there; no tier knows it and the document never capitalises it mid-sentence.
  const text = "Words like 'Terrence' stand out in that chapter.";
  const starts = sentenceStarts(text);
  const written = midSentenceCapitals(text, starts, headingSpans(text));
  assert.deepEqual([...written], []);
  assert.equal(
    suppressedAsAnUnevidencedCapital(["Words"], 0, starts, [], [], written, isGiven),
    true,
  );
});

test("both channels see the same stripped token, closing quote included", () => {
  // The candidate pattern treats `'` as a name character, so "words like
  // 'Terrence'" arrives as `Terrence'`. Stripping `.,'’` on BOTH channels is what
  // lets the tier recognise it; stripping only `.,` asks the tier about
  // `terrence'` and is told no. This case is what the negative control moved.
  const text = "Words like 'Terrence' stand out in that chapter.";
  const starts = sentenceStarts(text);
  const written = midSentenceCapitals(text, starts, headingSpans(text));
  assert.equal(corroborated(["Terrence'"], written, isGiven), true);
  // An opening quote counts as a sentence start, which is why this span reaches
  // the guard at all — and the corroboration is what keeps it.
  assert.equal(
    suppressedAsAnUnevidencedCapital(["Terrence'"], 12, starts, [], [], written, isGiven),
    false,
  );
});

test("the document's own mid-sentence capital vouches for a later sentence start", () => {
  // Channel one, with no tier involvement: the writer capitalised "Cade" at offset
  // 6, where they had a lower-case alternative and declined it. That testimony
  // carries the sentence-initial "Cade" at 21.
  const text = "I saw Cade at lunch. Cade never sits with anyone else.";
  const starts = sentenceStarts(text);
  const written = midSentenceCapitals(text, starts, headingSpans(text));
  assert.deepEqual([...written], ["cade"]);
  assert.equal(capitalIsTheOnlyEvidence(["Cade"], 21, starts, []), true);
  assert.equal(
    suppressedAsAnUnevidencedCapital(["Cade"], 21, starts, [], [], written, isGiven),
    false,
  );
});

test("the given-name tier vouches on its own, with no capital to read", () => {
  // Channel two. The document capitalises only "Johnson" mid-sentence, so "Sadie"
  // at a sentence start has nothing but the tier — and that is enough.
  const text = "Sadie came over. Later Johnson called. Nobody answered him.";
  const starts = sentenceStarts(text);
  const written = midSentenceCapitals(text, starts, headingSpans(text));
  assert.deepEqual([...written].sort(), ["johnson"]);
  assert.equal(
    suppressedAsAnUnevidencedCapital(["Sadie"], 0, starts, [], [], written, isGiven),
    false,
  );
});

test("ANY token corroborates, not just the first", () => {
  // The heading rule is what made this load-bearing. "My Brother Terrence Okonkwo"
  // in a heading is multi-token but title-cased, so it reaches the guard; it leads
  // with an honorific, so checking only the first token consults "Brother" and
  // leaks the name. "Terrence" is the third token.
  const text = "\n\nMy Brother Terrence Okonkwo\n\nHe taught me how to ride a bike.\n";
  const starts = sentenceStarts(text);
  const headings = headingSpans(text);
  const written = midSentenceCapitals(text, starts, headings);
  const run = ["Brother", "Terrence", "Okonkwo"];
  assert.equal(capitalIsTheOnlyEvidence(run, 5, starts, [], headings), true);
  assert.equal(corroborated(["Brother"], written, isGiven), false);
  assert.equal(corroborated(run, written, isGiven), true);
  assert.equal(
    suppressedAsAnUnevidencedCapital(run, 5, starts, [], headings, written, isGiven),
    false,
  );
});

test("an emphasis shout cannot corroborate itself", () => {
  // midSentenceCapitals excludes an entirely upper-case token, so "SLAM" is not
  // its own testimony — without that exclusion every shout would clear the bar the
  // emphasis rule had just raised.
  const text = "And then *SLAM* the door shut behind us.";
  const starts = sentenceStarts(text);
  const emphasis = emphasisSpans(text);
  const written = midSentenceCapitals(text, starts, headingSpans(text));
  assert.deepEqual([...written], []);
  assert.equal(
    suppressedAsAnUnevidencedCapital(["SLAM"], 10, starts, emphasis, [], written, isGiven),
    true,
  );
});

test("a mid-sentence multi-token span never reaches the guard", () => {
  // Not suppressed because `capitalIsTheOnlyEvidence` is already false: the shape
  // is the evidence. The corroboration channels are irrelevant here, and the guard
  // must not consult them — an oracle-free caller has to behave identically.
  const text = "I asked Marisol Ybarra what she thought about the ending.";
  const starts = sentenceStarts(text);
  const written = midSentenceCapitals(text, starts, headingSpans(text));
  assert.equal(capitalIsTheOnlyEvidence(["Marisol", "Ybarra"], 8, starts, []), false);
  assert.equal(
    suppressedAsAnUnevidencedCapital(
      ["Marisol", "Ybarra"], 8, starts, [], [], written, () => false,
    ),
    false,
  );
});

test("no tokens corroborate nothing", () => {
  assert.equal(corroborated([], new Set(["terrence"]), isGiven), false);
});

test("the document's own capital vouches for its own possessive", () => {
  // Added 2026-08-11. The writer capitalised "Terrence" mid-sentence, which is
  // testimony about the name; the `'s` is not part of it. Before the fold,
  // channel one could not vouch for its own possessive — only the gazetteer's
  // possessive folding, on the OTHER channel, was hiding that.
  const text = "I saw Terrence at lunch. Terrence's brother stayed home that day.";
  const starts = sentenceStarts(text);
  const written = midSentenceCapitals(text, starts, headingSpans(text));
  const noOracle = () => false;
  assert.deepEqual([...written], ["terrence"]);
  assert.equal(corroborated(["Terrence's"], written, noOracle), true);
  assert.equal(
    suppressedAsAnUnevidencedCapital(
      ["Terrence's"], 25, starts, [], [], written, noOracle,
    ),
    false,
  );
});

test("the possessive fold takes one tail and only a real one", () => {
  // It cannot invent corroboration for a word with no clitic, so the guard's
  // whole purpose survives the change.
  const written = new Set(["terrence"]);
  const noOracle = () => false;
  assert.equal(corroborated(["Words"], written, noOracle), false);
  assert.equal(corroborated(["Terrences"], written, noOracle), false);
  assert.equal(withoutClitic("terrence's"), "terrence");
  assert.equal(withoutClitic("terrence"), "terrence");
});

// ---------------------------------------------------------------------------
// The relation override — piece 5. The exhaustive half is `primitives.test.ts`,
// which runs all four predicates over 45 span cases exported from the reference.
// These are the cases whose *answer needs a reason*.
// ---------------------------------------------------------------------------

test("a first-person relation must be attached, not merely nearby", () => {
  // The whole point of the strict sibling. Applied to the title tier, a
  // window scan refuses six of the seven curriculum characters it must keep,
  // because characters are described BY their relations.
  const attached = "My neighbor Alice Adams walked me to the bus stop.";
  const nearby = "I read Harry Potter with my little brother over the holiday.";
  assert.equal(namesSomeoneTheWriterKnows(attached, 12, 23), true);
  assert.equal(namesSomeoneTheWriterKnows(nearby, 7, 19), false);
  // ...and attachment without first person is equally not enough.
  const described = "Atticus Finch, a father who taught me to look away.";
  assert.equal(namesSomeoneTheWriterKnows(described, 0, 13), false);
});

test("the appositive's comma is the rule, not punctuation taste", () => {
  // An appositive is punctuated and a prepositional phrase is not, and that is
  // the entire difference between naming a person and mentioning a relation.
  const withComma = "Alice Adams, my next-door neighbor, drove us there.";
  const without = "Alice Adams my neighbor drove us all the way there.";
  assert.equal(namesSomeoneTheWriterKnows(withComma, 0, 11), true);
  assert.equal(namesSomeoneTheWriterKnows(without, 0, 11), false);
});

test("a proximity phrase needs a first person to say whose street it is", () => {
  const ours = "Alice Adams, who lives two doors down from us, walked me home.";
  const theirs = "Alice Adams, who lives two doors down from the school, walked.";
  assert.equal(namesSomeoneTheWriterKnows(ours, 0, 11), true);
  assert.equal(namesSomeoneTheWriterKnows(theirs, 0, 11), false);
});

test("at most two modifiers may sit between the possessive and the cue", () => {
  const two = "My old soccer coach Deshawn Pritchard stayed after class.";
  const three = "My very old soccer coach Deshawn Pritchard stayed after class.";
  assert.equal(namesSomeoneTheWriterKnows(two, 20, 37), true);
  assert.equal(namesSomeoneTheWriterKnows(three, 25, 42), false);
});

test("the modifier pattern's lower-case restriction is inert, and that is fine", () => {
  // Recorded because the reference's comment claims otherwise: it says the
  // modifier class is "lower-case only, so a capitalised name cannot be
  // swallowed as a modifier". Every caller folds the window with `.lower()`
  // before matching, so by the time `[a-z]` is applied there are no capitals
  // left to exclude and the restriction can never fire.
  //
  // "My Old soccer coach Deshawn Pritchard" therefore resolves exactly as "my
  // old soccer coach ..." does. Measured in both languages and identical in
  // both — the comment is wrong, not the behaviour, which is why this pins the
  // behaviour rather than "fixing" the pattern during a port.
  const capital = "My Old soccer coach Deshawn Pritchard stayed after class.";
  const lower = "My old soccer coach Deshawn Pritchard stayed after class.";
  assert.equal(namesSomeoneTheWriterKnows(capital, 20, 37), true);
  assert.equal(namesSomeoneTheWriterKnows(lower, 20, 37), true);
});

test("a relation-led span is the writer's relative when it is internally mixed", () => {
  // The three rows of the docstring's table, as three assertions. Only the
  // middle one is what `relationLedTitleIsInternallyMixed` adds: the name
  // carries a capital and the relation word does not, so the writer used
  // capitals and chose not to put one on "cousin".
  const film = "My Cousin Vinny is my favorite movie and I have seen it twice.";
  const relative = "My cousin Vinny came over that summer and never left.";
  const lower = "my cousin vinny is my favorite movie and i have seen it twice.";
  assert.equal(relationLedTitleIsInternallyMixed(film, 0, 15), false);
  assert.equal(relationLedTitleIsInternallyMixed(relative, 0, 15), true);
  assert.equal(relationLedTitleIsInternallyMixed(lower, 0, 15), false);
  // The document-level sibling agrees about the film and the relative, and it
  // is the lower-case row where the two differ — there the absent capital is
  // not testimony about anything, so the document gate stays in charge.
  assert.equal(titleIsTheWritersOwnRelation(film, 0, 15), false);
  assert.equal(titleIsTheWritersOwnRelation(relative, 0, 15), true);
  assert.equal(titleIsTheWritersOwnRelation(lower, 0, 15), true);
});

test("the window reaches one clause, and stops at a sentence end", () => {
  // A cue 80 characters after the span is inside the window; the same cue 99
  // characters after it is not. Both are pinned in the spec, because a port
  // with a different window passes every other case here.
  const inside =
    "Alice Adams walked me to the bus stop every single morning of that " +
    "whole long cold winter, my cousin said later.";
  const outside =
    "Alice Adams walked me to the bus stop every single morning of that " +
    "whole long and very cold winter that year, my cousin said later.";
  assert.equal(namesSomeoneInTheWritersLife(inside, 0, 11), true);
  assert.equal(namesSomeoneInTheWritersLife(outside, 0, 11), false);
  // Terminal punctuation ends the scan: the next sentence's cousin is not
  // this span's appositive.
  const nextSentence = "Alice Adams walked to the bus stop. My cousin was there.";
  assert.equal(namesSomeoneInTheWritersLife(nextSentence, 0, 11), false);
});

test("the override reaches the tiers built from ordinary names, not place", () => {
  // A place is not a person. iconic_short holds bare given names too, so the
  // strict attached tie reaches it (2026-12-18).
  assert.deepEqual([...OVERRIDABLE_TIERS].sort(), ["demonym", "full_name", "iconic_short", "literary", "title"]);
  assert.equal(OVERRIDABLE_TIERS.has("place"), false);
});

test("Python's word boundary, not JavaScript's, on both sides of a cue", () => {
  // `\b` is Unicode-aware in Python and ASCII-only in JavaScript, so a
  // transliterated `\b` finds a boundary inside an accented word that the
  // reference never finds. Both directions are pinned because both occur: the
  // possessive is preceded by a word, and the cue is followed by one.
  const before = "naïmy cousin Terrence came over that summer and never left.";
  const after = "Alice Adams, my cousinä came over that summer and never left.";
  assert.equal(namesSomeoneTheWriterKnows(before, 13, 21), false);
  assert.equal(namesSomeoneTheWriterKnows(after, 0, 11), false);
  // The ASCII-run control: "roomy" is one word in both languages, so both
  // agree there and the case above is isolating the Unicode difference.
  const ascii = "roomy cousin Terrence came over that summer and never left.";
  assert.equal(namesSomeoneTheWriterKnows(ascii, 13, 21), false);
});

// ---------------------------------------------------------------------------
// The writer's own lower case, and the capital inside a word
// ---------------------------------------------------------------------------
//
// Same cases as `python/tests/test_name_candidates.py` and
// `ruby/test/candidates_test.rb`, value for value.

test("an interior capital is orthographic noise", () => {
  for (const word of ["ChoaCh", "PoSitive", "grandParints", "surPise", "dePenDs"]) {
    assert.equal(hasInteriorCapital(word), true, word);
  }
});

test("a name shape is not an interior capital", () => {
  // `dePenDs` above is the price of the particle exemption being exactly one
  // capital wide rather than unlimited.
  for (const word of [
    "BILL", "PRINCIPLES", "O'Brien", "Jean-Luc", "McDonald", "MacArthur",
    "DeShawn", "DiCaprio", "LaGrange", "VanHalen", "T", "Terrence", "summer",
  ]) {
    assert.equal(hasInteriorCapital(word), false, word);
  }
});

test("the ordinary-words gate has a second channel needing no list", () => {
  const listless = "We read about the INternet in class and it was fun to learn.";
  assert.equal(capitalisesInsideAWord(listless), true);
  assert.equal(capitalisesOrdinaryWords(listless), true);
});

// The prefilter is a filter, never a second opinion.
//
// `capitalisesInsideAWord` no longer looks at every word token — it looks at
// INTERIOR_CAP_HINT and walks out from each hit to the word carrying it. The
// hint is a necessary condition for `hasInteriorCapital`, so the answer is
// unchanged; this pins that against the shapes where a narrower scan could
// plausibly have started or stopped in the wrong place. A word sitting against
// an apostrophe or a hyphen is the one that matters — both characters are in
// WORD_TOKEN's continuation class, so a word-boundary assertion would have
// skipped the token entirely, and `'ChoaCh'` hints at its own FIRST letter
// before it hints at the interior one.
test("the interior channel reads the document the word scan would have", () => {
  const cases = [
    "'ChoaCh' is what the sign said.",
    "-ChoaCh- is what the sign said.",
    "The sign said ChoaCh.",
    "We read about the ABc in class.",
    "It was a dePenDs kind of day.",
    "SPecial",
    "The word BILLo was on the board.",
  ];
  for (const text of cases) {
    const words = text.match(WORD_TOKEN) ?? [];
    const expected = words.some((w) => hasInteriorCapital(w));
    assert.equal(capitalisesInsideAWord(text), expected, text);
  }
});

test("the interior channel counts headings, and says why", () => {
  // Title case capitalises every word in a heading, which is why a heading's
  // capitals are discounted everywhere else. It does not put a capital in the
  // MIDDLE of a word, so that argument does not transfer here.
  const text = "SPecial Horses\n\nThe horses ran across the field and we watched.";
  const headings = headingSpans(text);
  assert.ok(headings.length > 0);
  assert.equal(capitalisesOrdinaryWords(text, headings), true);
});

test("written-in-lower-case reads equality, not similarity", () => {
  const words = writtenInLowerCase("We had two summers at the lake before that.");
  assert.equal(words.has("summers"), true);
  assert.equal(words.has("summer"), false);
});

test("a word the writer also writes lower case is not a name", () => {
  const never = () => false;
  assert.equal(
    suppressedAsAWordTheWriterAlsoWritesLowerCase(["Space"], new Set(["space"]), never),
    true,
  );
  // Multi-token spans carry a shape beyond the capital, so they are exempt.
  assert.equal(
    suppressedAsAWordTheWriterAlsoWritesLowerCase(["Space", "Jam"], new Set(["space"]), never),
    false,
  );
});

test("the given-name tier still rescues a word written lower case", () => {
  // The named failure mode — a writer who also writes their friend's name in
  // lower case — and the channel that closes it.
  const always = () => true;
  assert.equal(
    suppressedAsAWordTheWriterAlsoWritesLowerCase(["Bill"], new Set(["bill"]), always),
    false,
  );
});

test("a lone letter that is a label or a letter is not a name", () => {
  for (const [text, word] of [
    ["Look at the text message in E9 and fix it.", "E"],
    ["you wrote 'Christmas' with a capital C.", "C"],
    ["starts with a big M.", "M"],
    ["the letter 'B' is", "B"],
  ] as const) {
    const start = text.lastIndexOf(word);
    assert.equal(isALetterNotAName(text, start, start + 1), true, text);
  }
  for (const [text, word] of [
    ["Ask Mr. B about it.", "B"],
    ["my friend J said so", "J"],
    ["tell Jake2009 too", "Jake"],
  ] as const) {
    const start = text.indexOf(word);
    assert.equal(isALetterNotAName(text, start, start + word.length), false, text);
  }
});

// A surname written in lowercase behind a title, which neither the capitalised
// route nor the given-name-seeded lowercase route can reach.
const TITLED_LOWERCASE_CASES: [string, string[]][] = [
  ["I talked to mr. kowalski after class.", ["mr. kowalski"]],
  ["Mr. kowalski was nice.", ["Mr. kowalski"]],
  ["mrs smith gave us homework", ["mrs smith"]],
  ["mr. and mrs. smith came", ["mrs. smith"]],
  ["I used ms paint for it.", []],
  ["we met at 10 dr. so", []],
  ["dr. feldman read it", ["dr. feldman"]],
];

test("a title makes the lowercase word after it a name", () => {
  for (const [text, spans] of TITLED_LOWERCASE_CASES) {
    const found = findTitledLowercaseCandidates(text, () => false);
    assert.deepEqual(found.map((c) => c.text), spans, text);
  }
});

test("widest wins whichever span starts first, and equal widths go left", () => {
  // The Python twin is test_widest_wins_whichever_starts_first_and_ties_go_left.
  const text = "Lopez Maria Garcia hired me at Acme Corp.";
  const kept = (...spans: [number, number][]): [number, number][] => {
    const found = spans.map(([start, end]): Candidate => (
      { text: text.slice(start, end), start, end, kind: "ORGANIZATION" }
    ));
    return candidatesToMask(text, { generate: () => found }).map((c) => [c.start, c.end]);
  };
  // A wider span that starts later beats the narrower earlier one.
  assert.deepEqual(kept([0, 4], [2, 10]), [[2, 10]]);
  // A partial overlap keeps only the wider; a disjoint span survives beside it.
  assert.deepEqual(kept([0, 6], [4, 8], [12, 14]), [[12, 14], [0, 6]]);
  // Equal widths: the leftmost wins.
  assert.deepEqual(kept([3, 7], [1, 5]), [[1, 5]]);
});

import { cuedPlaces, cuedSurnames } from "../src/candidates.js";

// A first-person tie outweighs a notable-name keep: a comma may close the
// relation noun, and "me and X" / "X and I" is the tie itself (2026-12-18).
test("a first-person tie survives a comma and coordination", () => {
  const cases: [string, string, boolean][] = [
    ["My dad, Kevin Hill, is a nurse.", "Kevin Hill", true],
    ["My lab partner, John Clark, did the work.", "John Clark", true],
    ["Jennifer Brady and I walked home.", "Jennifer Brady", true],
    ["Me and Jennifer Brady stayed late.", "Jennifer Brady", true],
    ["My hero, Abraham Lincoln, freed slaves.", "Abraham Lincoln", false],
    ["Abraham Lincoln and the war changed it.", "Abraham Lincoln", false],
    ["Hawaii and Abraham Lincoln", "Abraham Lincoln", false],
  ];
  for (const [text, name, tied] of cases) {
    const start = text.indexOf(name);
    assert.equal(namesSomeoneTheWriterKnows(text, start, start + name.length), tied, text);
  }
  assert.ok(OVERRIDABLE_TIERS.has("iconic_short"));
  assert.ok(!OVERRIDABLE_TIERS.has("place"));
});

test("cued surnames", () => {
  const cases: [string, string[]][] = [
    ["My mom's maiden name was Bora.", ["Bora"]],
    ["Mom's maiden name: Bora", ["Bora"]],
    ["Her maiden name, Bora, is on the deed.", ["Bora"]],
    ["My maiden name:\nSmith", ["Smith"]],
    ["Her last name used to be Montoya.", ["Montoya"]],
    ["My last name is Ortiz Garcia.", ["Ortiz Garcia"]],
    ["Her last name was Ruiz before the wedding.", ["Ruiz"]],
    ["My abuela's maiden name was Dueñas.", ["Dueñas"]],
    ["Romeo's last name is Montague.", []],
    ["Her last name was Finch.", []],
    ["My maiden name\nwas Smith", []],
    ["Mother's maiden name - Moreno", ["Moreno"]],
    ["Mother's maiden name \u2014 Moreno", ["Moreno"]],
    ["My mom grew up with the last name Chandler.", ["Chandler"]],
    ["She was born with the family name Okafor.", ["Okafor"]],
    ["My mom kept her family name, Roberts, when she married.", ["Roberts"]],
    ["Her name before marriage was Ramos.", ["Ramos"]],
    ["Back when my mom was still Miss Prado, she taught.", ["Prado"]],
    ["My mother was born Lin and took my dad's name.", ["Lin"]],
    ["My mom was a Washington before she married my dad.", ["Washington"]],
    // Lower case: one word, and only one that is no English word.
    ["mother's maiden name - moreno", ["moreno"]],
    ["my mom's last name used to be iglesias.", ["iglesias"]],
    ["my mom was a riddle before she married my dad.", ["riddle"]],
    ["my mother's maiden name is l\u00f3pez and", ["l\u00f3pez"]],
    ["my last name is hard to spell", []],
    ["My last name is hyphenated.", []],
    ["my mom's maiden name was young.", ["young"]],
    ["Her maiden name is hard to spell.", []],
    ["her maiden name was a secret.", []],
    ["Q: Mother's maiden name?\nA: Trotsky", ["Trotsky"]],
    ["security question 2: what is your mother's maiden name?\nanswer: long", ["long"]],
    ["Q: What is your mother's maiden name?\nA: It is private.", []],
    ["the security question was what is your moms maiden name and i put macron lol", ["macron"]],
    ["it asked for her maiden name, so I typed it slowly.", []],
    ["Mom grew up as a Leopardi (that's her maiden name) on a farm.", ["Leopardi"]],
    ["mom grew up as a page (that's her maiden name) on a farm.", ["page"]],
    ["Parent/guardian's mother's name at birth: Waters (for account recovery)", ["Waters"]],
    ["mother's maiden name (for the form): Long, thanks", ["Long"]],
    ["my mom kept her maiden name cook for work", ["cook"]],
    ["my mom kept her maiden name because of her job", []],
    ["She asked about my mom's maiden name at dinner.", []],
    ["My mom used to be a Trotsky before she got married.", ["Trotsky"]],
    ["my mom was a Trotsky before she was a Smith.", ["Trotsky"]],
    ["my mom was a torres before she was a smith.", ["torres"]],
    ["my mom was a nurse before she was a teacher.", []],
    ["before she got married my mom's last name was petty.", ["petty"]],
    ["before she got married, my mom's last name was the hardest to spell.", []],
    ["Q: Mother's maiden name? A: Trotsky", ["Trotsky"]],
    ["Q: Mother's maiden name?\r\nA: Trotsky", ["Trotsky"]],
    ["Q: Mother's maiden name?\n\nA: Trotsky", ["Trotsky"]],
    ["Mother's maiden name:\nLopez", ["Lopez"]],
    ["Maiden name:\nAddress:", []],
    ["maiden name - Lopez", ["Lopez"]],
    ["her maiden name, which is Lopez, is on the form", ["Lopez"]],
    ["Okafor is her maiden name.", ["Okafor"]],
    ["a Kowalski, which is her maiden name.", ["Kowalski"]],
    ["maiden name is still Smith", ["Smith"]],
    ["maiden name is probably young", ["young"]],
    ["Honestly, her maiden name is Lopez", ["Lopez"]],
    ["In Texas, maiden name laws differ.", []],
    ["It was Tuesday (it's her maiden name day)", []],
    ["Dear (maiden name)", []],
    ["Mother's maiden name: required", []],
    ["Name at birth: Male", []],
    ["her maiden name field, so I put Mom down", []],
    ["My mom used to be a Teacher before she was a Principal", []],
    ["My mom was a Trotsky before she became a Smith.", ["Trotsky"]],
    ["My mom was a nurse before she married.", []],
    ["She was born early and then grew fast.", []],
    ["I miss texas.", []],
  ];
  for (const [text, found] of cases) {
    const got = cuedSurnames(text);
    assert.deepEqual(got.map((c) => c.text), found, text);
    for (const c of got) {
      assert.equal(text.slice(c.start, c.end), c.text);
      assert.equal(c.kind, "NAME");
    }
  }
});

// SCRIBLE-678: a famous full name in the writer's life masks unless the sentence says why it is public.
test("a famous full name in the writer's life masks unless cued", () => {
  const none = { firstName: "", lastName: "", schoolName: "" };
  const cases: [string, string | null][] = [
    ["Taylor Swift lives two doors down from me.", null],
    ["At the science fair, Taylor Swift beat everyone.", null],
    ["Grandma Rosa Parks turned ninety in May.", null],
    ["The funniest kid I know is Michael Jordan.", null],
    ["Some days Michael Jordan lets me borrow a pencil.", null],
    ["We learned about Rosa Parks in history class.", "Rosa Parks"],
    ["I did my report on Taylor Swift and her albums.", "Taylor Swift"],
    ["Jackie Robinson broke the color line in 1947.", "Jackie Robinson"],
    ["Rosa Parks did not plan to be the story, and that is the point.", "Rosa Parks"],
    ["As Malcolm Gladwell argues, the trend is older than it looks.", "Malcolm Gladwell"],
    ["I read Toni Morrison the way my cousin reads box scores.", "Toni Morrison"],
    ["Michael Jordan is my hero.", "Michael Jordan"],
    // ASAP essays the rule over-fired on: a comedian, a concert, a diary, a paper.
    ["My favorite comedian is Adam Sandler because he is funny.", "Adam Sandler"],
    ["my favorite comedian is adam sandler because he is funny.", "adam sandler"],
    ["Dad, Mom and I were going to see Buddy Guy and it was a long concert.", "Buddy Guy"],
    ["Think where we would be if Anne Frank did not write her diary.", "Anne Frank"],
    // A bare "paper on" is a desk, not an assignment.
    ["At the science fair, I left the paper on the desk and Walt Disney beat everyone.", null],
    // Cued once, kept everywhere in the document.
    ["We got a research paper on Walt Disney. I didn't know Walt Disney died first.", "know Walt Disney died"],
  ];
  for (const [text, kept] of cases) {
    const out = redact(text, none);
    if (kept === null) assert.ok(out.includes("{NAME_"), out);
    else assert.ok(out.includes(kept), out);
  }
});

// A first-person contact or kin frame is the evidence the given-name seed stands in for.
test("a contact frame vouches for a lowercase name", () => {
  const given = new Set(["terrence", "maria", "kelly"]);
  const mask = (text: string) =>
    maskCandidates(text, { givenName: (token) => given.has(token.toLowerCase().replace(/^[.,'’]+|[.,'’]+$/g, "")) })
      .text.replace(/\{[A-Za-z_0-9]*\}/g, "{NAME}");
  const cases: [string, string][] = [
    ["terrence and the dog ran off.", "{NAME} and the dog ran off."],
    ["terrence, a junior, drove us.", "{NAME}, a junior, drove us."],
    ["my teacher maria de, well, she helped.", "my teacher {NAME} de, well, she helped."],
    ["me and libni went home.", "me and {NAME} went home."],
    ["eta venkatesh lives two doors down from me.", "{NAME} lives two doors down from me."],
    ["my cousin goes to my school.", "my cousin goes to my school."],
    ["i use facebook and i love it.", "i use facebook and i love it."],
    ["this memoir gave me the feeling.", "this memoir gave me the feeling."],
    ["my mom avidly reads.", "my mom avidly reads."],
    ["said my mother, libni.", "said my mother, {NAME}."],
    ["my buddy libni came over.", "my buddy {NAME} came over."],
    ["grandma yochana kalita turned ninety.", "grandma {NAME} turned ninety."],
    ["my best friend is really nice.", "my best friend is really nice."],
    // A two-token span never crosses a comma, framed or not.
    ["terrence and i stayed up late.", "{NAME} and i stayed up late."],
    ["terrence, my cousin, drove us.", "{NAME}, my cousin, drove us."],
    ["me and libni, kalita drove us.", "me and {NAME}, {NAME} drove us."],
    // The word after a relation's name is read from the name's own sentence.
    ["said my mother, libni. the dog barked.", "said my mother, {NAME}. the dog barked."],
    // U+0092 is a cp1252 apostrophe, so "wasn\u0092t" is one word.
    ["me and libni wasn\u0092t home.", "me and {NAME} wasn\u0092t home."],
    // A capitalising document needs the framed word capitalised elsewhere.
    ["Yesterday my friend Libni Kalita came. me and libni went home.", "Yesterday my friend {NAME} came. me and {NAME} went home."],
    ["Yesterday Rosa Parks spoke. me and libni went home.", "Yesterday {NAME} spoke. me and libni went home."],
    // An -ly word is an adverb unless the given-name oracle knows it.
    ["me and sheepishly went home.", "me and sheepishly went home."],
    ["me and kelly went home.", "me and {NAME} went home."],
    // A two-word span stops at a verb-shaped second word or after a possessive,
    // and a game or app is not a person.
    ["me and libni skedaddled home.", "me and {NAME} skedaddled home."],
    ["me and libni kalita went home.", "me and {NAME} went home."],
    ["my friend, libni's dog.", "my friend, {NAME} dog."],
    ["me and fortnite went home.", "me and fortnite went home."],
    // The 's is the name's own ("libni's the best"), so "the" is no verb's object.
    ["my aunt libni's the best cook.", "my aunt {NAME} the best cook."],
    ["my cousin goes to the store.", "my cousin goes to the store."],
    // A span another route claimed is stepped past, not overlapped and then dropped.
    ["maria jose aguayo lives two doors down from me.", "{NAME} {NAME} lives two doors down from me."],
  ];
  for (const [text, masked] of cases) assert.equal(mask(text), masked, text);
});

// A lone lowercase given name masks in a document with no capitalisation signal, unless English writes the word lower case.
test("a bare lowercase given name masks only off the english word lists", () => {
  const given = new Set(["terrence", "marisol", "kalita", "dawit", "grace", "mark", "rose", "hope", "june"]);
  const mask = (text: string) =>
    maskCandidates(text, {
      givenName: (token) => given.has(token.toLowerCase().replace(/^[.,'’]+|[.,'’]+$/g, "")),
    }).text.replace(/\{[A-Za-z_0-9]*\}/g, "{NAME}");
  assert.equal(mask("terrence and i stayed up late."), "{NAME} and i stayed up late.");
  assert.equal(mask("help from marisol."), "help from {NAME}.");
  assert.equal(mask("marisol's little brother."), "{NAME}'s little brother.");
  for (const prose of ["i had hope that day.", "we said grace and ate.", "i will mark it.",
    "a rose grew there.", "school ends in june."]) {
    assert.equal(mask(prose), prose);
  }
  // Where the writer capitalises names, a lone lowercase word is not one.
  assert.ok(mask("We met Kalita and Dawit at noon. I got help from marisol.").endsWith("help from marisol."));
});

// A lowercase place after a birth cue masks a word at a time; stop and common words end it.
test("a lowercase place of birth masks", () => {
  const places = (text: string) => cuedPlaces(text).map((c) => c.text);
  assert.deepEqual(places("i was born in boise idaho."), ["boise idaho"]);
  assert.deepEqual(places("I Was Born in boise."), ["boise"]);
  assert.deepEqual(places("i was born in a tiny town."), []);
  assert.deepEqual(places("we moved, but boise is my hometown."), ["boise"]);
});

// One member of a list masked as a person masks the rest: the fame keep ("Maria
// Martinez") and the place keep ("Jordan") say nothing about a teammate.
test("a list with one person in it masks its other members", () => {
  const none = { firstName: "", lastName: "", schoolName: "" };
  const cases: [string, string[], string[]][] = [
    ["Teammates: Maya, Jordan, and Maria Martinez. We are presenting on Friday.",
      ["Maya", "Jordan", "Maria Martinez"], []],
    ["My friends Maya, Jordan and Ines came over.", ["Maya", "Jordan", "Ines"], []],
    // With no capitals anywhere in the clause, a member of uncommon words is a name.
    ["teammates: maya, jordan, and harshil wason. we are presenting on friday.",
      ["maya", "jordan", "harshil", "wason"], []],
    // A capitalised member no generator proposed says the list is not of people.
    ["Pizza, Maya, and Jordan came over.", ["Maya"], ["Pizza", "Jordan"]],
    // Common words stay, and a pair is not a list.
    ["i like pizza, tacos, and maya.", ["maya"], ["pizza", "tacos"]],
    ["we bought apples, bananas, and kiwis for maya.", ["maya"], ["apples", "bananas", "kiwis"]],
    // ASAP 12809: an unproposed lowercase member must be two words, a given name and a surname.
    ["breakfast was chocolate chip pancakes with maya, bacon, and sausage.", ["maya"], ["bacon", "sausage"]],
    ["Maya and Jordan came over.", ["Maya"], ["Jordan"]],
    // A comma pair is still a pair: the fame keep stands.
    ["Then Maya, and Maria Martinez, walked in, late.", ["Maya"], ["Maria Martinez"]],
    // The conjunction is matched whatever its case.
    ["Teammates: Maya, Jordan, And Maria Martinez.", ["Maya", "Jordan", "Maria Martinez"], []],
    // A writer who capitalises only "I" still writes a lowercase clause.
    ["my best friend is maya. I hung out with maya, jordan, and harshil wason.", ["maya", "harshil", "wason"], []],
    // A literary name the document vouches for keeps inside a list.
    ["We read The Great Gatsby. My friends Maya, Gatsby, and Ines Delgado came over.",
      ["Maya", "Ines", "Delgado"], ["Gatsby, and"]],
    // A semicolon separates members too, alone or mixed with commas.
    ["Teammates: Maya; Jordan and Maria Martinez came late.",
      ["Maya", "Jordan", "Maria Martinez"], []],
    ["My friends are Maya; Jordan and Maria Martinez.",
      ["Maya", "Jordan", "Maria Martinez"], []],
    ["Teammates: Maya, Jordan; and Maria Martinez.",
      ["Maya", "Jordan", "Maria Martinez"], []],
    ["I worked with Maya; Jordan; and Maria Martinez on Friday.",
      ["Maya", "Jordan", "Maria Martinez"], []],
    // A lone semicolon mid-clause joins two sentences, so the place keep stands.
    ["We visited Jordan; Maya and Ines came.",
      ["Maya", "Ines"], ["Jordan"]],
    // A sentence before the semicolon does not cost the comma list after it.
    ["Pizza; Maya, Jordan, and Maria Martinez came over.",
      ["Maya", "Jordan", "Maria Martinez"], ["Pizza"]],
  ];
  for (const [text, masked, kept] of cases) {
    const out = redact(text, none);
    assert.deepEqual(masked.filter((w) => out.includes(w)), [], out);
    assert.deepEqual(kept.filter((w) => !out.includes(w)), [], out);
  }
});

test("a list member the keep list or the sources keep stays", () => {
  const none = { firstName: "", lastName: "", schoolName: "" };
  const text = "Teammates: Maya, Jordan, and Ines Delgado.";
  assert.ok(!redact(text, none).includes("Jordan"));
  assert.ok(redact(text, none, { keep: new Set(["Jordan"]) }).includes("Jordan"));
  assert.ok(redact(text, none, { sources: ["Jordan, A. (2019). The farm."] }).includes("Jordan"));
});

function listCands(text: string, ...words: string[]): Candidate[] {
  return words.map((w) => ({ text: w, start: text.indexOf(w), end: text.indexOf(w) + w.length, kind: "NAME" }));
}

test("a place masked as a name seeds no list", () => {
  const text = "Paris, Rome, and Jordan are lovely.";
  const proposed = listCands(text, "Paris", "Rome", "Jordan");
  const seed = proposed.slice(0, 1);
  assert.deepEqual(coordinatedListMembers(text, seed, proposed).map((c) => c.text), ["Rome", "Jordan"]);
  assert.deepEqual(coordinatedListMembers(text, seed, proposed, (name) => name === "Paris"), []);
});

test("a list with no masked person in it spreads nothing", () => {
  // Maya seeds, but not the list she stands outside.
  const text = "We ate Pizza, Tacos, and Burgers. Maya came.";
  const proposed = listCands(text, "Pizza", "Tacos", "Burgers", "Maya");
  assert.deepEqual(coordinatedListMembers(text, proposed.slice(3), proposed), []);
});

test("a list member already masked is not added again", () => {
  const text = "Teammates: Maya, Jordan, and Ines.";
  const proposed = listCands(text, "Maya", "Jordan", "Ines");
  assert.deepEqual(coordinatedListMembers(text, proposed.slice(0, 2), proposed).map((c) => c.text), ["Ines"]);
});

test("a long comma run is read in linear time", () => {
  // 5,000 commas took seconds when each failed run restarted one segment on.
  const text = `My friend Maya, ${Array(5000).fill("Apple").join(", ")}.`;
  const started = performance.now();
  coordinatedListMembers(text, listCands(text, "Maya"), listCands(text, "Maya"));
  assert.ok(performance.now() - started < 1000);
});

test("an inverted name with one half masked masks the other", () => {
  type Case = { text: string; each?: string | string[]; masked: string[]; kept: string[] };
  const data = JSON.parse(readFileSync(join(conformanceDir(), "inverted_names.json"), "utf8")) as
    { groups: { cases: Case[] }[] };
  for (const { text, each = [""], masked, kept } of data.groups.flatMap((g) => g.cases)) {
    for (const word of typeof each === "string" ? loadLexicon(each) : each) {
      const fill = (s: string): string => s.replaceAll("{}", word);
      const out = redact(fill(text), { firstName: "", lastName: "", schoolName: "" });
      assert.deepEqual(masked.map(fill).filter((w) => out.includes(w)), [], out);
      assert.deepEqual(kept.map(fill).filter((w) => !out.includes(w)), [], out);
    }
  }
});

test("an inverted half the keep list or the sources keep stays", () => {
  const none = { firstName: "", lastName: "", schoolName: "" };
  const text = "My partner is Lincoln, Kevin.";
  assert.ok(!redact(text, none).includes("Lincoln"));
  assert.ok(redact(text, none, { keep: new Set(["Lincoln"]) }).includes("Lincoln"));
  assert.ok(redact(text, none, { keep: new Set(["Kevin Lincoln"]) }).includes("Lincoln"));
  assert.ok(redact(text, none, { sources: ["Lincoln, A. (2019). The farm."] }).includes("Lincoln"));
});

test("an inverted half needs a masked person or place beside it", () => {
  const text = "I got paired with Zedd, Kevin for the fair.";
  const givenName = (name: string) => name === "kevin";
  const halves = (seed: Candidate[]) => invertedNameHalves(text, seed, seed, { givenName }).map((c) => c.text);
  assert.deepEqual(halves(listCands(text, "Kevin")), ["Zedd"]);
  // A place masked as a surname still seeds after "with"; another kind of mask does not.
  const zedd = listCands(text, "Zedd")[0]!;
  assert.deepEqual(halves([{ ...zedd, kind: "LOCATION" }]), ["Kevin"]);
  assert.deepEqual(halves([{ ...zedd, kind: "ORGANIZATION" }]), []);
  // A half already masked is not added again.
  assert.deepEqual(halves(listCands(text, "Zedd", "Kevin")), []);
});

test("an inverted half is the widest proposed and not two common words", () => {
  const paired = "I got paired with Garcia Lopez, Kevin for the fair.";
  const halves = invertedNameHalves(
    paired, listCands(paired, "Kevin"), listCands(paired, "Lopez", "Garcia Lopez", "Kevin"));
  assert.deepEqual(halves.map((c) => c.text), ["Garcia Lopez"]);
  // A place proposed as the given name comes out as a person.
  const fair = "I got paired with Garcia, Virginia for the fair.";
  const place = listCands(fair, "Virginia").map((c) => ({ ...c, kind: "LOCATION" as const }));
  assert.deepEqual(
    invertedNameHalves(fair, listCands(fair, "Garcia"), place, { givenName: (n) => n === "virginia" })
      .map((c) => [c.text, c.kind]),
    [["Virginia", "NAME"]]);
  // A common word written with a capital is a word about them, not their surname's other half.
  const sat = "I sat with Kevin, Quiet for it.";
  const kevin = listCands(sat, "Kevin");
  assert.deepEqual(invertedNameHalves(sat, kevin, kevin, { givenName: (n) => n === "kevin" }), []);
  const ride = "i rode with rough, quiet for a mile.";
  const seed = listCands(ride, "quiet");
  assert.deepEqual(invertedNameHalves(ride, seed, seed, { givenName: (n) => n === "quiet" }), []);
});

test("a one-word famous name in the writer's life masks unless cued", () => {
  const none = { firstName: "", lastName: "", schoolName: "" };
  const cases: [string, string[], string[]][] = [
    ["My mom drove Lincoln to practice.", ["Lincoln"], []],
    ["my mom drove lincoln to practice.", ["lincoln"], []],
    ["In homeroom Lincoln threw a pencil.", ["Lincoln"], []],
    ["My cousin Jordan came over.", ["Jordan"], []],
    ["Georgia is in my homeroom.", ["Georgia"], []],
    ["My mom got a card from Virginia.", ["Virginia"], []],
    // A relative's settled praise keeps a famous name; news about a child does not.
    ["My dad says Lincoln was good.", [], ["Lincoln"]],
    ["my dad says lincoln was good.", [], ["lincoln"]],
    ["My grandma thinks Churchill was a great leader.", [], ["Churchill"]],
    ["My uncle always says that Gandhi was a hero!", [], ["Gandhi"]],
    ["My dad says Lincoln was good today.", ["Lincoln"], []],
    ["My mom said Lincoln was good.", ["Lincoln"], []],
    ["My dad says Lincoln is good.", ["Lincoln"], []],
    ["My dad says Lincoln was good to my cousin.", ["Lincoln"], []],
    ["My cousin Lincoln came over. My dad says Lincoln was good.", ["Lincoln"], []],
    ["My dad says Jordan was good.", ["Jordan"], []],
    ["I admire Gandhi because I want change too.", [], ["Gandhi"]],
    ["In my opinion Einstein is hard for my class to understand.", [], ["Einstein"]],
    ["I agree with Lincoln on this.", [], ["Lincoln"]],
    ["My mom read a book about Lincoln.", [], ["Lincoln"]],
    ["My dad quoted Lincoln at dinner.", [], ["Lincoln"]],
    ["My mom said Lincoln was elected. My cousin likes Lincoln.", [], ["Lincoln was", "likes Lincoln"]],
    ["After homework, Kevin and I read Shakespeare.", ["Kevin"], ["Shakespeare"]],
    ["My mom and I visited Jordan.", [], ["Jordan"]],
    ["My cousin lives in Georgia.", [], ["Georgia"]],
    ["My mom moved to Virginia.", [], ["Virginia"]],
    ["My aunt is from Jordan.", [], ["Jordan"]],
    ["my uncle drove through georgia.", [], ["georgia"]],
    ["My cousin lives in California.", [], ["California"]],
    ["My mom moved here from Vietnam.", [], ["Vietnam"]],
  ];
  for (const [text, masked, kept] of cases) {
    const out = redact(text, none);
    assert.deepEqual(masked.filter((w) => out.includes(w)), [], out);
    assert.deepEqual(kept.filter((w) => !out.includes(w)), [], out);
  }
});

test("a one-word name whose full name is on the keep list stays", () => {
  const none = { firstName: "", lastName: "", schoolName: "" };
  const text = "My mom drove Lincoln to practice.";
  assert.ok(!redact(text, none).includes("Lincoln"));
  assert.equal(redact(text, none, { keep: new Set(["Abraham Lincoln"]) }), text);
});

test("an everyday word after a name is its surname, and a kept or place name keeps its ending", () => {
  const none = { firstName: "", lastName: "", schoolName: "" };
  const masked = (text: string, options = {}) =>
    redact(text, none, options).replace(/\{([A-Z]+)_\d+\}/g, "{$1}");
  const essay = "In the novel by Charles Dickens, set in London, the story is full of kayaking, "
    + "and the kayaking lasts. I saw Zorvath there.";
  const cases: [string, string][] = [
    ["I met Priya Young and Zorvath Long at camp.", "I met {NAME} and {NAME} at camp."],
    ["I met Priya’s Good dog and James' Best friend.", "I met {NAME} Good dog and {NAME}' Best friend."],
    ["I met Priya Good-hearted folk.", "I met {NAME} Good-hearted folk."],
    ["I told Coach High.", "I told {NAME}."],
    ["The Laughter Way is fun.", "The {NAME} Way is fun."],
    ["We go to Akron High.", "We go to {LOCATION} High."],
  ];
  for (const [text, expected] of cases) assert.equal(masked(text), expected);
  assert.equal(masked(`Zorvath Kayaking Day\n\n${essay}`).split("\n")[0], "{NAME} Kayaking Day");
  const kept = "I like Priya Young and Jackson High.";
  assert.equal(masked(kept, { keep: new Set(["Priya Young", "Jackson"]) }), kept);
  assert.equal(masked(kept, { sources: ["Priya Young", "Jackson"] }), kept);
  const coach = { notable: (name: string) => name.toLowerCase() === "coach", givenName: () => false };
  assert.equal(maskCandidates("I met Coach High.", coach).text, "I met {NAME}.");
  assert.equal(masked("We go to Akron High.", { keep: new Set(["Akron High"]) }), "We go to Akron High.");
});
