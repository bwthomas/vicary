/**
 * Find the person-names a student wrote, so the notability filter can decide.
 *
 * A port of `python/src/vicary/name_candidates.py`, landing in pieces. **What is
 * here so far** is everything that reads the text rather than deciding about it:
 * the patterns that say what a word is, where a sentence begins, which runs of
 * capitals are a shout rather than a name, which lines are headings, which
 * stretches are already redacted; the title scan, which runs against the raw text
 * before any candidate exists; the capitalisation-habit inference, which is what
 * the routes below consult instead of obeying a capital; the classification tag
 * set and its precedence table; and the sentence-initial corroboration guard.
 *
 * What is NOT here yet: the lowercase route, the org/settlement arms' use of the
 * table inside generation, the relation override, and `findCandidates` itself.
 * Nothing in this module is wired into `redact` — the conformance scoreboard is
 * unchanged by it on purpose, because a piece of a detector that moves the number
 * is a piece that was scored before it was checked.
 *
 * Why generation runs before the notability lookup, rather than instead of it
 * -----------------------------------------------------------------------------
 * Finding capitalised name-shaped spans in English student prose is close to
 * free. The hard half is deciding which ones to *keep*, and the two cases look
 * identical syntactically:
 *
 *     My cousin Terrence Okonkwo came over that summer     → redact
 *     My inspiration, Vincent van Gogh, painted for years  → keep
 *
 * Both are first-person possessive, so a relational-trigger rule gets van Gogh
 * wrong. The discriminator has to be **notability**, which is a lookup rather
 * than a model. So: generate broadly here, then `notable → keep, everything else
 * → redact`.
 *
 * Capitalisation is a clue, never the answer
 * ------------------------------------------
 * Every rule in this file weighs case rather than obeying it, because a writer
 * who capitalises most of their proper nouns still misses some and informal
 * writers shout in ALL CAPS. Each threshold below was measured on 27 un-scrubbed
 * student documents rather than argued from the shape of English; the numbers
 * travel with the constants.
 */

import { blank as blankWs, pin, rx, split as splitWs, strip as stripWs } from "./whitespace.js";
import { DocumentSources, roundSetting, type SourceAllowlist, withoutPossessive } from "./sources.js";
import {
  load as loadLexicon,
  NEVER_CAPITALISED as NEVER_CAPITALISED_LIST,
  SOMETIMES_CAPITALISED as SOMETIMES_CAPITALISED_LIST,
  WORDS_BESIDE_A_NAME as WORDS_BESIDE_A_NAME_LIST,
  WORDS_BEFORE_A_LANDMARK as WORDS_BEFORE_A_LANDMARK_LIST,
  COMMON_LOWER_CASE as COMMON_LOWER_CASE_LIST,
  NAME_WORDS_LOWER_CASE as NAME_WORDS_LOWER_CASE_LIST,
  PLACE_COUNTRIES as PLACE_COUNTRIES_LIST,
  PLACE_FIRST_LEVEL as PLACE_FIRST_LEVEL_LIST,
  PLACE_US_CA as PLACE_US_CA_LIST,
} from "./lexicon.js";
import { PlaceholderMinter } from "./minter.js";
import { checkFullNameMinSitelinks, DEFAULT_FULL_NAME_MIN_SITELINKS, dialled } from "./fame.js";
import { active as activeLists } from "./listScope.js";

/**
 * Python's `\b` is Unicode-aware; JavaScript's is ASCII-only, so `\b` before a
 * letter is a *different assertion* in the two languages. In `naïve`, Python
 * reads `ï` as a word character and finds no boundary; JavaScript reads it as a
 * non-word character, finds one, and matches `ve` as a lowercase token that
 * Python never produced.
 *
 * So every `\b`-before-a-letter in the source patterns is spelled out as this
 * lookbehind under the `u` flag instead. `[\p{L}\p{N}_]` is the same set
 * `gazetteer.ts` uses for `str.isalnum()`, plus the underscore Python's `\w`
 * adds.
 */
export const NOT_WORD_BEFORE = "(?<![\\p{L}\\p{N}_])";

/**
 * The same correction on the trailing side: `\b` *after* a letter. Python finds
 * no boundary in `cousinä` because `ä` is a word character; JavaScript finds one
 * and matches `cousin`, which would let an accented word tail satisfy a relation
 * cue the reference never accepts.
 */
export const NOT_WORD_AFTER = "(?![\\p{L}\\p{N}_])";

/**
 * Role titles and honorifics that introduce a name. Part of the span: masking
 * "Okonkwo" out of "Mrs. Okonkwo" leaves the relationship and the surname's
 * position, and students name teachers and coaches constantly.
 */
export const HONORIFICS: readonly string[] = [
  "Mr", "Mrs", "Ms", "Miss", "Mx", "Dr", "Prof", "Professor", "Coach",
  "Officer", "Principal", "Rev", "Reverend", "Sgt", "Sergeant", "Capt",
  "Captain", "Sir", "Madam", "Fr", "Sister", "Brother", "Nurse", "Chief",
  "Aunt", "Uncle", "Grandma", "Grandpa", "Grandmother", "Grandfather",
  "Cousin", "Auntie",
];

/**
 * Lowercase particles that sit *inside* a name. Without these, "Vincent van
 * Gogh" generates two candidates and the gazetteer has to know both halves.
 */
export const PARTICLES: readonly string[] = [
  "van", "von", "de", "del", "della", "der", "den", "di", "da", "du", "la",
  "le", "los", "bin", "ibn", "al", "of", "the", "y",
];

/**
 * Suffixes that make a capitalised span an organisation rather than a person.
 * Typed separately because the placeholder is what a student reads outbound.
 */
export const ORG_SUFFIXES: ReadonlySet<string> = new Set([
  "inc", "inc.", "llc", "ltd", "corp", "corp.", "corporation", "company",
  "co", "co.", "insurance", "bank", "hospital", "clinic", "university",
  "college", "school", "academy", "institute", "foundation", "church",
  "temple", "mosque", "synagogue", "association", "society", "union",
  "department", "agency", "bureau", "committee", "council", "league",
  "team", "club", "store", "market", "restaurant", "airlines", "motors",
  "industries", "systems", "technologies", "group", "partners", "holdings",
]);

/**
 * Suffixes that make a capitalised span a public landmark — topical by
 * construction, so kept without consulting the gazetteer. "Lincoln Memorial" is
 * the essay's subject; "Akron" in the same sentence is the student's town.
 */
export const LANDMARK_SUFFIXES: ReadonlySet<string> = new Set([
  "memorial", "monument", "museum", "cathedral", "capitol", "bridge",
  "tower", "stadium", "arena", "park", "gardens", "canyon", "falls",
  "island", "mountain", "mountains", "river", "lake", "ocean", "sea",
  "desert", "valley", "peninsula", "statue", "palace", "castle", "temple",
  "pyramid", "wall", "trail", "highway", "zoo", "aquarium", "planetarium",
  "observatory", "library",
]);

/**
 * The half of the stoplist a mid-sentence capital is never orthographic on,
 * read from the vendored lexicon. See {@link STOP_WORDS} for the whole veto.
 *
 * Deliberately broad: this list is the only thing standing between candidate
 * generation and "mask every capitalised word", and a capitalised ordinary word
 * is overwhelmingly sentence-initial. Skewed toward over-inclusion on purpose — a
 * missed name is one span and shows up in the recall number, while a
 * wrongly-masked common word corrupts every essay that uses it and shows up
 * nowhere unless somebody reads the prose.
 *
 * It is *data*, not a literal, because all three front doors need the same 421
 * words and a hand-transliterated stoplist diverges silently. Loaded at module
 * initialisation, matching Python's load-at-import, so an incomplete install
 * fails when the module is first reached rather than on the first essay.
 */
export const NEVER_CAPITALISED: ReadonlySet<string> = loadLexicon(NEVER_CAPITALISED_LIST);

/**
 * The other half: stop words English does capitalise mid-sentence — months,
 * weekdays, honorifics, nationalities, and the nouns and adjectives that sit
 * inside proper names ("Lincoln School").
 */
export const SOMETIMES_CAPITALISED: ReadonlySet<string> = loadLexicon(SOMETIMES_CAPITALISED_LIST);
/** Words beside a name that are no half of it; {@link invertedNameHalves} reads it. */
export const BUNDLED_WORDS_BESIDE_A_NAME: ReadonlySet<string> = loadLexicon(WORDS_BESIDE_A_NAME_LIST);
/** Words right before a landmark in US places ("Memorial Park"); {@link landmarkShapedPerson} reads it. */
export const BUNDLED_WORDS_BEFORE_A_LANDMARK: ReadonlySet<string> = loadLexicon(WORDS_BEFORE_A_LANDMARK_LIST);

/**
 * Words whose capital at a sentence start is the sentence's, not a name's: the
 * measured lexicon {@link subjectOfAClause} exempts ("Laughter played").
 */
export const COMMON_LOWER_CASE: ReadonlySet<string> = loadLexicon(COMMON_LOWER_CASE_LIST);

/** Name words the corpora mostly write lower case: never a lone lower-case name. */
const NAME_WORDS_LOWER_CASE: ReadonlySet<string> = loadLexicon(NAME_WORDS_LOWER_CASE_LIST);

/** Every word of a country or first-level division ("jersey", "america"): never a lone lower-case name. */
const PLACE_LEXICON_WORDS: ReadonlySet<string> = new Set(
  [PLACE_COUNTRIES_LIST, PLACE_FIRST_LEVEL_LIST].flatMap((name) =>
    [...loadLexicon(name)].flatMap((entry) => entry.split("_"))),
);

/** What may follow a lone lower-case name: a space, the end, or clause punctuation ("don\x92t" splits at the stray apostrophe). */
const LONE_NAME_FOLLOWERS: ReadonlySet<string> = new Set(".,;:!?)\"\u201d");

/**
 * The stoplist candidate generation vetoes against: the union of both halves,
 * word for word the list that shipped as one file. The split exists for one
 * document-level *signal* that must not read "in July" as evidence its writer
 * capitalises sloppily; nothing about generation changes.
 */
export const STOP_WORDS: ReadonlySet<string> = new Set([
  ...NEVER_CAPITALISED,
  ...SOMETIMES_CAPITALISED,
]);

/**
 * Contraction and possessive tails. `[A-Z][A-Za-z'’]*` matches "I'm" as one
 * token, so without stripping these the stoplist never sees the word — "I'm" and
 * "As" were the two most common over-fires on real prose. The *un*-apostrophized
 * spellings students actually type ("im", "dont", "thats") cannot be stripped
 * this way because there is no clitic boundary to find, so they are listed in the
 * stoplist directly. "im" is a given name in Wikidata, which is how "im
 * faithfull" and "im going" became name candidates.
 */
export const CLITICS: readonly string[] = [
  "n't", "n’t", "'s", "’s", "'m", "’m", "'re", "’re", "'ve", "’ve",
  "'ll", "’ll", "'d", "’d", "'t", "’t",
];

/**
 * An all-caps run this long or longer means capitalisation is not a signal, so
 * the stoplist carries the whole decision and a capital neither helps nor hurts.
 * A run *shorter* than this in an otherwise mixed-case document is the opposite
 * case: informal writers put one or two words in caps to shout, and "SLAM",
 * "WHACK" and "Nooooooo" are not names. Measured on 27 un-scrubbed student
 * documents, short all-caps runs were emphasis in every instance.
 */
export const ALLCAPS_RUN = 3;

/**
 * The letters a word is made of, pinned as explicit ranges so all three ports
 * agree byte for byte: ASCII plus the Latin-1 letters (U+00C0-U+00FF less the
 * multiplication and division signs). With `[A-Za-z]` alone, "María José Dueñas"
 * was cut at each accent and the fragments "ía", "é" and "ñas" survived masking.
 */
export const UPPER = "A-Z\\u00C0-\\u00D6\\u00D8-\\u00DE";
export const LOWER = "a-z\\u00DF-\\u00F6\\u00F8-\\u00FF";
export const LETTER = UPPER + LOWER;
const UPPER_CHAR = new RegExp(`[${UPPER}]`);
const ALL_LETTERS = new RegExp(`^[${LETTER}]+$`);
const LITERARY_WORD = new RegExp(`[${LETTER}][${LETTER}'\u2019]*`, "g");

/** Any word token, used to find all-caps runs and mid-sentence capitals. */
export const WORD_TOKEN = new RegExp(`[${LETTER}][${LETTER}'’-]*`, "g");

/**
 * Word-initial particles that legitimately carry an interior capital, so an
 * interior capital on one of them is a name shape rather than orthographic
 * noise. Closed and small, which is the whole of this signal's safety
 * argument: `McDonald`, `MacArthur`, `DeShawn`, `DiCaprio`, `LaGrange`,
 * `VanHalen`.
 *
 * The exemption is paid for in misses and the price is named here rather than
 * discovered later — `LaTer` and `DeCide` are indistinguishable from
 * `LaGrange` and `DeShawn` by orthography alone. It allows the particle
 * exactly ONE capital, at the position right after it, so a second interior
 * capital still fires; `dePenDs` is caught that way.
 */
export const INTERIOR_CAPITAL_PREFIXES = [
  "mc", "mac", "de", "di", "la", "le", "van", "von", "du", "da", "del",
  "san", "st",
] as const;

/**
 * Splits a word into the pieces an apostrophe or hyphen makes. `O'Brien` and
 * `Jean-Luc` are two initial capitals rather than one interior capital, and
 * without this split both read as orthographic noise — which would veto two of
 * the commonest surname shapes there are.
 */
export const PIECE = /[^'’\-‐-―]+/g;

/**
 * The only shape a word with an interior capital can carry: a capital with a
 * word character in front of it. Every capital {@link hasInteriorCapital} is
 * allowed to fire on sits at word-index 1 or later, so it is preceded either by
 * the word's own first character or by one of `[A-Za-z'’-]`, and both are
 * inside this class. A document that fails this has no interior capital and
 * needs no word scan at all; a document that passes has told the scan exactly
 * where to look. That makes this a filter and never a second opinion — the
 * answer stays {@link hasInteriorCapital}'s.
 *
 * Two characters, and it cannot backtrack. It replaced a precise word pattern
 * (`[A-Za-z][a-z'’-]*[A-Z][A-Za-z'’-]*`) that did: `[a-z'’-]*[A-Z]` is retried
 * at every letter of every word that has no capital after it, which is most
 * words in most documents, and running it over the whole text cost twelvefold
 * what running this one and walking out from its hits costs — 8.5 µs per
 * document against 1.7 on the twenty-essay gate corpus. The walk is in
 * {@link capitalisesInsideAWord}; the word it reaches is the same substring
 * {@link WORD_TOKEN} would have produced, because the walk uses that token's
 * own continuation class.
 *
 * Global, so the walk can resume past a word it has already judged, and reset
 * on entry to that function rather than trusted between calls.
 */
export const INTERIOR_CAP_HINT = new RegExp(`[${LETTER}'’-][${UPPER}]`, "g");

/** A character {@link WORD_TOKEN} continues a word through: a {@link LETTER} or `'’-`. */
function continuesAWord(code: number): boolean {
  return (
    beginsAWord(code) ||
    code === 39 ||
    code === 8217 ||
    code === 45
  );
}

/** A character {@link WORD_TOKEN} can *begin* a word on: a {@link LETTER}. */
function beginsAWord(code: number): boolean {
  return (
    (code >= 65 && code <= 90) ||
    (code >= 97 && code <= 122) ||
    (code >= 0xc0 && code <= 0xff && code !== 0xd7 && code !== 0xf7)
  );
}

/** Whether a {@link LETTER} code unit is lower-case: `[a-z]`, U+00DF-U+00F6, U+00F8-U+00FF. */
export function isLowerLetter(code: number): boolean {
  return (code >= 97 && code <= 122) || (code >= 0xdf && code <= 0xff && code !== 0xf7);
}

/**
 * Where a sentence begins: start of text, after terminal punctuation and any
 * closing quote, after a line break, or immediately inside an *opening* quote. A
 * capital in one of these positions is required by orthography, so it is evidence
 * of nothing — which is the whole of the objection to treating a capital as proof
 * that a word is a name.
 *
 * The opening-quote arm was missing, and quoted material is how feedback refers to
 * a student's own words: "vivid words like 'Giggles filled the school'" put a
 * capital on `Giggles` for the same orthographic reason a full stop does, and it
 * masked as a name in text a student reads. Only the *capital* is discounted — a
 * real name inside quotes still carries the given-name tier.
 *
 * An apostrophe inside a word cannot match: the quote must not be preceded by a
 * letter, so "don't" and "Narciso's" are untouched.
 *
 * `^` rather than `\A`, with no `m` flag, so it is start-of-text and not
 * start-of-line — the two differ here and the difference is every hard-wrapped
 * line in the corpus.
 */
export const SENTENCE_BREAK = rx(
  `(?:^|[.!?]["'’”)]*\\s+|\\n+|(?:(?<=\\s)|^)["'‘“](?=[${LETTER}]))\\s*`,
  "g",
);

/**
 * Words whose trailing period abbreviates rather than ends a sentence, and which
 * are followed by a name more often than not.
 *
 * Load-bearing for {@link sentenceStarts}, and the reason is a leak. The break
 * pattern reads `[.!?]\s+` as a sentence boundary, so "Mrs. Okonkwo" put
 * "Okonkwo" in sentence-initial position — where a capital is orthographically
 * required and therefore proves nothing — and the document's one piece of
 * testimony about that surname was discarded. In a persuade-20 carrier essay that
 * withdrew the corroboration the lowercase route needed and leaked
 * "terrence okonkwo". An honorific is the exact case where the capital that
 * follows is *most* likely to be a name, so reading it as a sentence start
 * inverts the signal.
 *
 * Deliberately only titles, not every abbreviation. "etc." or "vs." are also not
 * sentence ends, but nothing follows them that this set exists to protect, and a
 * wider list costs precision everywhere for no recall.
 */
export const TITLE_ABBREVIATIONS: ReadonlySet<string> = new Set([
  "mr", "mrs", "ms", "mx", "dr", "prof", "rev", "fr", "sr", "jr", "st",
  "sgt", "capt", "lt", "col", "gen", "gov", "sen", "rep", "hon",
]);

const WHITESPACE_CHAR = rx(`\\s`);
const LETTER_CHAR = new RegExp(`[${LETTER}]`);

/**
 * The abbreviation a break candidate sits directly behind: the letters before a
 * final "." that only whitespace follows, as `([LETTER]+)\.\s*$` would match on
 * `text.slice(0, end)`. Scanned backward from `end` so each break costs the
 * length of that word, not of the whole prefix.
 */
function trailingWord(text: string, end: number): string | null {
  let dot = end;
  while (dot > 0 && WHITESPACE_CHAR.test(text[dot - 1]!)) dot -= 1;
  if (dot === 0 || text[dot - 1] !== ".") return null;
  let start = dot - 1;
  while (start > 0 && LETTER_CHAR.test(text[start - 1]!)) start -= 1;
  return start === dot - 1 ? null : text.slice(start, dot - 1);
}

/**
 * Words that name the letter after them as a letter: "a capital C", "a big M".
 * Feedback on spelling and capitals says this all the time, and the letter then
 * stood alone mid-sentence with nothing to tell it from an initial. Measured on
 * 696 generated replies: 4 of the 39 placeholders a host's guard had to remove.
 */
export const LETTER_NAMING_WORDS: ReadonlySet<string> = new Set([
  "capital", "big", "small", "lowercase", "uppercase", "letter",
]);

/** The word directly before a span, read back over whitespace and an opening quote. */
const PRECEDING_WORD = rx(`([${LETTER}]+)[\\s'"‘“]*$`);
const SPACE_OR_QUOTE_CHAR = rx(`^[\\s'"‘“]$`);
const LETTER_ONE_CHAR = rx(`^[${LETTER}]$`);

/**
 * The letters {@link PRECEDING_WORD} finds at the end of `before`, read backwards: a search for
 * that pattern tries every letter in it, this walk costs the word's length.
 */
function precedingWord(before: string): string | undefined {
  let end = before.length;
  while (end > 0 && SPACE_OR_QUOTE_CHAR.test(before[end - 1]!)) end -= 1;
  let start = end;
  while (start > 0 && LETTER_ONE_CHAR.test(before[start - 1]!)) start -= 1;
  return start < end ? before.slice(start, end) : undefined;
}

/**
 * A lone capital that is a label or a letter, never an initial: glued to a digit
 * (`E9`, a quote label the word pattern used to cut at the digit) or named as a
 * letter by the word before it ({@link LETTER_NAMING_WORDS}). Only a single
 * character is ever released; `Jake2009` stays a candidate.
 */
export function isALetterNotAName(text: string, start: number, end: number): boolean {
  if (end - start !== 1) return false;
  if (/[0-9]/.test(text.charAt(end))) return true;
  const word = PRECEDING_WORD.exec(text.slice(0, start))?.[1];
  return word !== undefined && LETTER_NAMING_WORDS.has(word.toLowerCase());
}

/**
 * {@link SENTENCE_BREAK} with the `^` arm removed, so it cannot match empty.
 *
 * A dialect difference, and it moved a number. `SENTENCE_BREAK` matches the
 * empty string at offset 0 via its `^` arm. Python's `re` then retries a
 * **non-empty** match at that same offset before advancing; `matchAll` advances
 * past a zero-width match instead and never looks again. On an essay that opens
 * with a quotation — `"Pedestrian, bicycle, private cars…` — Python records
 * sentence starts at both 0 and 1, this port recorded only 0, and `Pedestrian`
 * lost the sentence-initial discount its capital is owed. It was then read as a
 * name and masked: one over-fire span on `persuade-20` that Python does not
 * produce, invisible for as long as this port could not read that corpus.
 *
 * Every arm here consumes at least one character, which is what makes the retry
 * terminate.
 */
const SENTENCE_BREAK_NONEMPTY = rx(
  `(?:[.!?]["'’”)]*\\s+|\\n+|(?:(?<=\\s)|^)["'‘“](?=[${LETTER}]))\\s*`,
  "y",
);

/**
 * One entirely-lowercase word. The leading boundary is what keeps this from
 * matching the tail of a capitalised word — there is no word boundary between the
 * "T" and the "errence" of "Terrence", so the capitalised route keeps exclusive
 * claim on anything it can see.
 */
export const LOWER_TOKEN = new RegExp(`${NOT_WORD_BEFORE}[${LOWER}][${LOWER}'’-]*`, "gu");

type LowerToken = readonly [string, number, number];
let lowerTokensMemo: { text: string; tokens: readonly LowerToken[] } | undefined;

/** Each LOWER_TOKEN in `text` with its offsets; both lowercase routes read the same essay, so the last one's are kept. */
function lowerTokens(text: string): readonly LowerToken[] {
  if (lowerTokensMemo?.text === text) return lowerTokensMemo.tokens;
  const tokens = [...text.matchAll(LOWER_TOKEN)].map(
    (match) => [match[0], match.index, match.index + match[0].length] as const,
  );
  lowerTokensMemo = { text, tokens };
  return tokens;
}

/**
 * Tokens a lowercase span must reach before it is emitted at all. Set to 2
 * deliberately, and it is the single decision that makes the lowercase route
 * affordable.
 */
export const LOWERCASE_MIN_TOKENS = 2;

/**
 * Determiners that make the word after them a common noun rather than a name.
 * "a little bit", "the guy thats", "our joy" — English does not put a bare
 * determiner in front of a person's given name, so this is a clean structural
 * signal rather than a word blacklist, and it does not grow with the corpus.
 * Measured on 25 ASAP essays it accounted for 22 of ~34 lowercase over-fire seeds,
 * `a` alone for 12. Possessives are included: a student writes "my cousin
 * terrence", never "my terrence".
 */
/** Subject pronouns: the lowercase word after one is a verb, never a name seed. */
const SUBJECT_PRONOUNS: ReadonlySet<string> = new Set(["i", "we", "you", "they", "he", "she"]);

export const DETERMINERS: ReadonlySet<string> = new Set(
  `
  a an the this that these those
  my your his her its our their
  some any no every each either neither both all
  another other such one two three
  most much many few several enough
  `
    .split(pin(/\s+/))
    .filter((word) => word !== ""),
);

/**
 * Phonetic spellings of English stop words, each with the stop word it spells
 *. Young writers, and young Spanish-L1 writers most of all, spell the
 * closed-class words by ear — "dey sai ai smel", "so ai dont get mai clos
 * dirtier" — and several of those spellings are given names the tier knows, so
 * the lowercase route masked "sai ai" and "mai clos" and the sentence-initial
 * rule let the tier vouch for "Ai", "Mi" and "De". A spelling of a stop word is
 * the same word, so in a document that writes this way it is a stop word too.
 * Only the spellings are read; the pairing is documentation, and the reference's
 * test holds every target on the stoplist. See {@link phoneticFunctionWords} for
 * when a document qualifies.
 */
export const PHONETIC_FUNCTION_WORDS: Readonly<Record<string, string>> = {
  ai: "i", becuz: "because", bicuz: "because", bot: "but",
  cud: "could", da: "the", dan: "than", dat: "that", de: "the",
  deir: "their", dem: "them", den: "then", dere: "there",
  dese: "these", dey: "they", dis: "this", dose: "those",
  frum: "from", hiz: "his", iz: "is", mai: "my", mi: "me",
  sai: "say", sed: "said", shud: "should", sum: "some", tu: "to",
  wat: "what", wen: "when", wud: "would", wuz: "was", yu: "you",
  yur: "your",
};

/**
 * Distinct phonetic spellings a document must write in lower case before any of
 * them is read as a word rather than a name. One is a coincidence — a friend
 * called Mai — two different ones is a writer spelling by ear.
 */
export const PHONETIC_REGISTER_MIN = 2;

const PHONETIC_TOKEN = new RegExp(
  `(?<![${LETTER}'’-])(?:` +
    Object.keys(PHONETIC_FUNCTION_WORDS)
      .sort((a, b) => b.length - a.length || (a < b ? -1 : a > b ? 1 : 0))
      .join("|") +
    `)(?![${LETTER}'’-])`,
  "g",
);

/**
 * The phonetic spellings this document uses as words, to be read as stops.
 *
 * Empty unless the document writes at least {@link PHONETIC_REGISTER_MIN}
 * distinct spellings in lower case. When it does, the answer is the spellings it
 * writes in lower case — the writer's own testimony that the token is a word to
 * them — less any it also capitalises mid-sentence, which is the opposite
 * testimony and wins.
 */
export function phoneticFunctionWords(
  text: string,
  writtenAsACapital: ReadonlySet<string> = new Set(),
): Set<string> {
  const seen = new Set<string>();
  for (const match of text.matchAll(PHONETIC_TOKEN)) seen.add(match[0]);
  if (seen.size < PHONETIC_REGISTER_MIN) return new Set();
  return new Set([...seen].filter((word) => !writtenAsACapital.has(word)));
}

/** What a candidate masks as. */
export type CandidateKind = "NAME" | "ORGANIZATION" | "LOCATION";

/**
 * A name-shaped span, with the placeholder it would be masked as.
 *
 * `LOCATION` was absent until 2026-08-07 on the argument that telling a place from
 * a person needs NER and the inbound path does not need the distinction — both are
 * placeholders in the training distribution. The first half of that is what
 * changed: a settlement gazetteer tier is not NER, and it types the case that
 * actually occurs. The second half was always the weaker claim, because the
 * inbound path is not the only reader — a host that echoes the placeholder back
 * writes "your trip to {NAME}".
 *
 * Still no `LOCATION` for a place that is *kept* (a landmark, a country): a kept
 * span is never masked, so it has no placeholder to type.
 */
export interface Candidate {
  readonly text: string;
  readonly start: number;
  readonly end: number;
  readonly kind: CandidateKind;
}

/** The placeholder a candidate of this kind masks as. */
export function placeholderFor(kind: CandidateKind): string {
  return kind === "ORGANIZATION" || kind === "LOCATION"
    ? `{${kind}}`
    : "{NAME}";
}

const HONORIFIC_SET: ReadonlySet<string> = new Set(
  HONORIFICS.map((honorific) => honorific.toLowerCase()),
);

/**
 * One capitalised word, hyphens and apostrophes included so "Raghunathan-Bell"
 * and "O'Brien" stay whole, and the possessive comes with the name rather than
 * being left behind as a fragment.
 */
const WORD = `[${UPPER}][${LETTER}'’]*(?:-[${UPPER}][${LETTER}'’]*)*`;

/**
 * A capitalised, name-shaped span: an optional honorific, optional initials, then
 * one or more capitalised words joined by optional lowercase particles.
 *
 * The honorific alternation is leftmost-first in both languages, which is what
 * makes "Mrs." work: `Mr` matches first, its trailing `\s+` fails against the
 * "s", and the engine backtracks into `Mrs`.
 */
export function compileCandidateRe(honorifics: readonly string[]): RegExp {
  // An empty list drops the honorific group entirely, rather than compiling `()`.
  const alternation = honorifics.map((h) => h.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|");
  const lead = honorifics.length === 0 ? "" : `(?:(?:${alternation})\\.?\\s+)?`;
  return rx(
    NOT_WORD_BEFORE +
      lead +
      `(?:[${UPPER}]\\.\\s*)*` +
      WORD +
      `(?:\\s+(?:(?:${PARTICLES.join("|")})\\s+)?${WORD})*`,
    "gu",
  );
}

export const CANDIDATE_RE = compileCandidateRe(HONORIFICS);

/**
 * Spans that are already redacted and must be left strictly alone. Two kinds, and
 * both were live defects rather than hypotheticals:
 *
 * * `{NAME}` — our own placeholders. The bare word inside the braces is
 *   capitalised, so without this a second pass generates "NAME" as a candidate and
 *   masking stops being idempotent. Both directions run this classifier and the
 *   outbound pass sees text the inbound pass already masked.
 * * `@PERSON1` — an upstream anonymization marker. The `@` is not part of a
 *   capitalised-word match, so `PERSON` matched on its own and every ASAP marker's
 *   kind-word became a candidate: 23.24 spans/essay of "over-firing" that was
 *   really this.
 */
export const PROTECTED = /\{[A-Za-z_0-9]*\}|@[A-Za-z]+\d*/g;

/**
 * Any word token, either case. Used only by the title scan, which cannot key on
 * capitalisation because a student may write a title however they like.
 */
export const ANY_TOKEN = new RegExp(`[${LETTER}][${LETTER}'’-]*`, "g");

/**
 * The one fold the title scan applies before consulting the prefix index. A word
 * processor turns every apostrophe curly, so "Charlotte’s Web" tokenises with a
 * character the gazetteer's keys never contain and the walk would stop on its
 * first token. Deliberately not the gazetteer's full `normalize`: that does an
 * NFKD decomposition and a per-character rebuild, and this runs once per word of
 * every essay. An accented title head still fails the walk, which loses a keep and
 * never a redaction.
 */
const CURLY_APOSTROPHE = /[’‘ʼ′]/g;

/** How many tokens a title match may span. See {@link findTitleSpans}. */
export const TITLE_MAX_TOKENS = 8;

/**
 * Longest line still readable as a heading. Body prose in these documents is
 * hard-wrapped at ~60–590 chars per line, so length alone does not separate a
 * heading from a wrapped line — the blank line above it is what does.
 */
export const HEADING_MAX_CHARS = 60;

/** A `[start, end)` character range, half-open, in the units the text is indexed in. */
export type Span = readonly [number, number];

/** Python's `str.strip(chars)`: drop any of `chars` from both ends. */
function strip(text: string, chars: string): string {
  let begin = 0;
  let end = text.length;
  while (begin < end && chars.includes(text[begin]!)) begin += 1;
  while (end > begin && chars.includes(text[end - 1]!)) end -= 1;
  return text.slice(begin, end);
}

/**
 * Python's `str.isupper()` for a token this module's patterns can produce.
 *
 * True when the token has at least one cased character and none of them is
 * lowercase. Every token here starts with an ASCII letter, so the cased set is
 * non-empty and the comparison is the whole test; the apostrophes and hyphens in
 * between are uncased and drop out of it in both languages.
 */
function isUpper(token: string): boolean {
  return token === token.toUpperCase() && token !== token.toLowerCase();
}

/**
 * `word` with one trailing contraction or possessive tail removed.
 *
 * Returns `word` unchanged when there is nothing to remove, so a caller can
 * compare the two and tell whether the fold did anything. Only one tail comes off
 * — "Terrence's" is a name plus a possessive, not a name plus two.
 */
export function withoutClitic(word: string): string {
  if (!word.includes("'") && !word.includes("’")) return word; // every clitic carries an apostrophe
  for (const clitic of CLITICS) {
    if (word.endsWith(clitic) && word.length > clitic.length) {
      return word.slice(0, -clitic.length);
    }
  }
  return word;
}

/**
 * Whether `token` is an ordinary word that must never become a candidate.
 *
 * The one place inflection is folded at runtime, and it folds exactly one
 * thing: a trailing clitic, so `Nazi's` is looked up as `nazi`. Plurals are NOT
 * folded here — they are written into the asset by
 * `python -m vicary_build lexicon`, which drops any form an American bears as a
 * surname before emitting it, so all three front doors inherit the behaviour
 * from the same bytes instead of implementing it three times.
 */
export function isStop(token: string): boolean {
  const swapped = activeLists();
  return (swapped === null ? STOP_WORDS : swapped.stopWords).has(fold(token));
}

/** `token` as the stoplists are keyed (lower-cased, clitic and edge punctuation off). */
export function foldStopWord(token: string): string {
  return fold(token);
}

/**
 * `token` as the stoplists are keyed: lower-cased, clitic and edge punctuation
 * off. Extracted so the two lookups cannot fold differently.
 */
function fold(token: string): string {
  return strip(withoutClitic(strip(token.toLowerCase(), ".,")), "'’");
}

/** Python's `str.isspace()` on one character: White_Space, and the separators U+001C-001F. */
function pyIsSpace(ch: string): boolean {
  return ch !== "" && (blankWs(ch) || /^[\x1c-\x1f]$/.test(ch));
}

/**
 * Whether a capital on `token` mid-sentence is a mistake rather than a
 * construction — the narrow half of the stoplist.
 *
 * The question {@link capitalisesOrdinaryWords} needs and {@link isStop} does
 * not answer: every word here is a stop word, but a stop word may be a month, a
 * nationality or the noun in "Lincoln School", and English capitalises all three
 * correctly.
 */
export function isNeverCapitalised(token: string): boolean {
  const swapped = activeLists();
  return (swapped === null ? NEVER_CAPITALISED : swapped.neverCapitalised).has(fold(token));
}

/** Answers "is this a town?" — see the Python `SettlementOracle`. */
export type SettlementOracle = (name: string) => boolean;

/** Answers "is this string a published work or a fictional character?" */
export type TitleOracle = (name: string) => boolean;

/**
 * What a span can be. A span carries *every* tag its evidence supports, because
 * the world does not hand out one nature per name: "Allen Park" is a real town of
 * 28,000 people AND ends in a landmark suffix; "Falls Church" is a real town AND
 * ends in an organisation suffix. Choosing between them is a decision, and the
 * decision lives in {@link PRECEDENCE} where it can be read.
 */
export type Tag = "ORGANIZATION" | "LOCATION" | "LANDMARK" | "PERSON";

/** One row of the precedence table: a tag, and what it decides. */
export interface PrecedenceRow {
  readonly tag: Tag;
  /** Mask or keep. The safety half of the verdict. */
  readonly mask: boolean;
  /** The placeholder kind when masking; `null` on a keeping row. */
  readonly kind: CandidateKind | null;
}

/**
 * The precedence table. The first row whose tag the span carries decides both
 * the mask/keep verdict and the placeholder, and that is the whole
 * classification policy.
 *
 * Pinned against `precedence` in `conformance/primitives.json`, because this is
 * the one part of the detector a port can get wrong while passing every frame:
 * reordering two rows changes which spans survive, and only a colliding span can
 * tell. The reference's frame set had no colliding span for the detector's whole
 * life, which is how 383 real settlements came to be kept.
 *
 * **One principle orders the whole table: a lookup beats a guess, and a guess
 * that masks beats a guess that keeps.** Tier membership is a lookup — the
 * gazetteer positively asserts this exact string is a town. A suffix match is a
 * guess from a word ending.
 *
 * 1. `LOCATION` first, the only row backed by a lookup. `isSettlement` is an
 *    **exact** match on a normalised key, not a prefix reading, so a span reaches
 *    this row only where the tier vouches for the whole string. Of the 16 real
 *    tier entries that also carry an org suffix, 12 are ordinary towns (Falls
 *    Church, Cut Bank, Union, Agency, College, Council, ...) and 4 are tier noise
 *    (Byumba Hospital, Zeyrek Mosque, ...), so this is the better label 12 times
 *    in 16 — and a place is the more identifying reading.
 * 2. `ORGANIZATION` second. The suffix is still direct evidence about *this*
 *    string, and it types the case that actually occurs: "Progressive Insurance"
 *    is in nobody's settlement tier, so the order above costs it nothing.
 * 3. `LANDMARK` third — a guess like an org suffix, but one that *keeps* rather
 *    than masks, so it ranks below both. Ranking it above `LOCATION` is what kept
 *    383 real hometowns whose names end in park, lake, valley or falls.
 * 4. `PERSON` last, and always matching, so the table is total. Below `LANDMARK`
 *    is not a redact-wins violation: `PERSON` is the absence of evidence, and
 *    keeping "Lincoln Memorial" is the landmark row's whole purpose.
 *
 * Nothing outside this table branches on the kind — it selects the placeholder
 * string and the minter's numbering namespace, while `mask` alone carries the
 * verdict. So rows 1 and 2 trade label accuracy only, with no recall or privacy
 * risk either way.
 */
export const PRECEDENCE: readonly PrecedenceRow[] = [
  { tag: "LOCATION", mask: true, kind: "LOCATION" },
  { tag: "ORGANIZATION", mask: true, kind: "ORGANIZATION" },
  { tag: "LANDMARK", mask: false, kind: null },
  { tag: "PERSON", mask: true, kind: "NAME" },
];

/**
 * Every tag the evidence supports for this span. Decides nothing.
 *
 * Separated from the decision on purpose: this reads evidence and
 * {@link PRECEDENCE} applies policy, so changing what we do about a collision is
 * an edit to a table rather than to a detector.
 *
 * `settlement` absent means the `LOCATION` tag is never reachable — the
 * behaviour before the tier existed, and the behaviour a caller that wires no
 * oracles still gets.
 */
export function classifyTags(
  tokens: readonly string[],
  settlement?: SettlementOracle,
): ReadonlySet<Tag> {
  // PERSON is unconditional: the span reached the table because it is
  // name-shaped, so the tag records that there is no evidence *beyond* the
  // shape. Making it unconditional is what makes the table total.
  const tags = new Set<Tag>(["PERSON"]);
  // No tokens is no evidence, which is what a bare PERSON tag already says.
  if (tokens.length === 0) return tags;
  const tail = strip(tokens[tokens.length - 1]!.toLowerCase(), ".,");
  if (ORG_SUFFIXES.has(tail)) tags.add("ORGANIZATION");
  if (settlement !== undefined && settlement(tokens.join(" "))) tags.add("LOCATION");
  // Multi-token only: a bare "Park" is a surname far more often than a place.
  if (tokens.length > 1 && LANDMARK_SUFFIXES.has(tail)) tags.add("LANDMARK");
  return tags;
}

/** The first row of {@link PRECEDENCE} this span carries the tag for. */
export function resolve(tags: ReadonlySet<Tag>): PrecedenceRow {
  for (const row of PRECEDENCE) {
    if (tags.has(row.tag)) return row;
  }
  // Unreachable: PERSON is unconditional, so the last row always matches.
  throw new Error(`no precedence row matched ${[...tags].sort().join(",")}`);
}

/**
 * Which placeholder kind this span would mask as.
 *
 * The kind half of the table's verdict. A span the table *keeps* has no
 * placeholder, and types `NAME` here as an inert default — nothing reads it,
 * because the masking pass asks the same table for the verdict first.
 *
 * Note on the reference's docstring, which is wrong in a way worth recording:
 * it states the org-over-settlement rule with "Springfield Township" and "Akron
 * Public Library", and neither demonstrates it — neither `township` nor
 * `library` is an org suffix (`library` is a landmark suffix), so both type
 * `LOCATION` under a settlement oracle. Measured in both languages and identical
 * in both; the example is wrong, not the behaviour.
 */
export function classify(
  tokens: readonly string[],
  settlement?: SettlementOracle,
): CandidateKind {
  return resolve(classifyTags(tokens, settlement)).kind ?? "NAME";
}

/**
 * Whether `name` carries the `LANDMARK` tag — a suffix guess, no lookup.
 *
 * A tag, not a verdict. It says the span *looks* like a landmark, which is all a
 * word ending can say; whether that keeps the span is {@link PRECEDENCE}'s call,
 * and a settlement lookup outranks it.
 */
export function isPublicLandmark(name: string): boolean {
  return classifyTags(splitWs(name)).has("LANDMARK");
}

/** Whether `token` is a capitalised everyday word many people bear as a surname. */
function isAnEverydaySurname(token: string, small = true): boolean {
  const word = fold(token);
  const first = token.slice(0, 1);
  return (
    isUpper(first) && !isUpper(token) &&
    (EVERYDAY_SURNAMES.has(word) || EVERYDAY_PLACE_SURNAMES.has(word) ||
      (small && SMALL_WORD_SURNAMES.has(word)))
  );
}

/** One space and the word after it: a line break or a full stop never joins a surname. */
const NEXT_WORD_RE = new RegExp(` (?!(?:March|May|June|August)(?: [0-9]|, [0-9]{4})|He['’]s)([${LETTER}]+(?:['’]s)?)(?!['’]?[${LETTER}-])`, "y");

/** The everyday-word surname right after `run`: "Young" in "Emma Young won". */
function everydaySurnameAfter(
  text: string,
  end: number,
  run: readonly string[],
  givenName: GivenNameOracle | undefined,
): string | undefined {
  NEXT_WORD_RE.lastIndex = end;
  const word = NEXT_WORD_RE.exec(text)?.[1];
  const last = run.at(-1)!;
  if (word === undefined || (isUpper(last) && last.length > 2) || /['’]s?$/.test(last)) return undefined;
  const head = fold(last);
  const listed = givenName?.(head) ?? false;
  if (!isAnEverydaySurname(word, listed)) return undefined;
  return listed || !isACommonLowerCaseWord(head) ? word : undefined;
}

/** Titles that are also nouns: after a determiner, "the Dr." is not the start of a name. */
const NOUN_TITLES: ReadonlySet<string> = new Set(["dr", "prof", "sgt", "capt"]);
const DETERMINER_BEFORE = new RegExp(
  `(?<![${LETTER}'’-])(?:[Tt]he|[Aa]n?|[Mm]y|[Yy]our|[Hh]is|[Hh]er|[Oo]ur|[Tt]heir)[ \\t\\r\\n]+$`,
);

/** The capitalised word before "Dr.", and a preposition before that: "on Maple Dr.". */
const STREET_BEFORE = new RegExp(
  `(?<![${LETTER}'’-])((?:on|at|off|down|along|near)[ \\t\\r\\n]+)?([${UPPER}][${LETTER}'’-]*)[ \\t\\r\\n]+$`,
);

/**
 * Whether `title` ends a phrase instead of opening a name: "the dr. may", or the street
 * in "Oak Hill Dr. Young people" and "on Maple Dr. Back then".
 */
function titlesANoun(title: string, before: string): boolean {
  const bare = strip(title.toLowerCase(), ".,");
  if (NOUN_TITLES.has(bare) && DETERMINER_BEFORE.test(before)) return true;
  const street = bare === "dr" ? STREET_BEFORE.exec(before) : null;
  return street !== null && (street[1] !== undefined || !isStop(street[2]!));
}

/**
 * Whether the title at `index` makes the word after it a surname: "Mr. Long", but not
 * across a sentence end ("my Coach. Long days", "saw the Dr. He was nice"). A full name
 * always counts: "Dr. Will Smith".
 */
function titlesAnEverydaySurname(tokens: readonly string[], index: number, before: string): boolean {
  const title = tokens[index]!;
  const word = tokens[index + 1]!;
  const bare = strip(title.toLowerCase(), ".,");
  if (title.endsWith(".") && !TITLE_ABBREVIATIONS.has(bare)) return false;
  if (index + 2 < tokens.length && !isStop(tokens[index + 2]!)) return isAnEverydaySurname(word, true);
  if (index === 0 && NOUN_TITLES.has(bare) && DETERMINER_BEFORE.test(before)) return false;
  return isAnEverydaySurname(word, !title.endsWith(".") || bare !== "dr");
}

/**
 * Drop stoplisted tokens, splitting the span where one sits inside it.
 *
 * "MY BEST FRIEND DESHAWN PRITCHARD WOULD NEVER" is one match, because in an
 * all-caps sentence every token is capitalised. Trimming the edges is not enough —
 * the name is in the middle — so an interior stopword ends the run and starts a
 * new one.
 *
 * The exception is an honorific introducing a name. "Mrs" and "Dr" are in the
 * stoplist so that a bare "Mrs." cannot become a candidate on its own, but "Mrs.
 * Okonkwo" has to stay whole: masking only the surname leaves the relationship and
 * the surname's position in the text. The word it introduces may be an everyday
 * one: "Mr. Long", "Coach Young".
 */
export function trim(
  tokens: readonly string[],
  phonetic: ReadonlySet<string> = new Set(),
  before = "",
): string[][] {
  const runs: string[][] = [];
  let current: string[] = [];
  const swapped = activeLists();
  const honorificSet = swapped === null ? HONORIFIC_SET : swapped.honorificSet;
  for (let index = 0; index < tokens.length; index += 1) {
    const token = tokens[index]!;
    const introducesAName =
      honorificSet.has(strip(token.toLowerCase(), ".,")) &&
      index + 1 < tokens.length &&
      (!isStop(tokens[index + 1]!) || titlesAnEverydaySurname(tokens, index, before));
    const introduced =
      index > 0 &&
      honorificSet.has(strip(tokens[index - 1]!.toLowerCase(), ".,")) &&
      titlesAnEverydaySurname(tokens, index - 1, before);
    // A spelled stop word, except a particle INSIDE a run: "Maria de Cruz" keeps
    // its `de` however the rest of the document spells "the".
    const spelledStop =
      phonetic.size > 0 &&
      phonetic.has(fold(token)) &&
      !(index > 0 && index < tokens.length - 1 && PARTICLES.includes(token));
    if ((isStop(token) || spelledStop) && !introducesAName && !introduced) {
      if (current.length > 0) {
        runs.push(current);
        current = [];
      }
      continue;
    }
    current.push(token);
  }
  if (current.length > 0) runs.push(current);
  return runs;
}

/**
 * Offsets at which a sentence begins.
 *
 * A break directly behind a title abbreviation is not one — see
 * {@link TITLE_ABBREVIATIONS} for the leak that rule exists to close.
 *
 * Iterated by hand rather than with `matchAll`, to reproduce the reference's
 * handling of a zero-width match — see {@link SENTENCE_BREAK_NONEMPTY}.
 */
export function sentenceStarts(text: string): Set<number> {
  const out = new Set<number>();
  const keep = (end: number): void => {
    const preceding = trailingWord(text, end);
    if (preceding !== null && TITLE_ABBREVIATIONS.has(preceding.toLowerCase())) return;
    out.add(end);
  };

  const scan = new RegExp(SENTENCE_BREAK.source, "g");
  let match: RegExpExecArray | null;
  while ((match = scan.exec(text)) !== null) {
    keep(match.index + match[0].length);
    if (match[0].length > 0) continue;
    // Empty match: Python retries a non-empty one here before moving on.
    SENTENCE_BREAK_NONEMPTY.lastIndex = match.index;
    const again = SENTENCE_BREAK_NONEMPTY.exec(text);
    if (again === null) {
      scan.lastIndex = match.index + 1;
      continue;
    }
    keep(again.index + again[0].length);
    scan.lastIndex = again.index + again[0].length;
  }
  return out;
}

/**
 * Character ranges of all-caps runs SHORTER than {@link ALLCAPS_RUN}.
 *
 * A long all-caps run is a writer who has stopped using case at all, and the
 * stoplist handles it. A one- or two-word run inside mixed-case prose is
 * emphasis — the informal register's italics — and it is where "SLAM", "WHACK",
 * "LAUGHTER" and "REDACT" came from on real student writing.
 *
 * Single-character tokens are excluded: "I" is upper-case for every writer, and
 * the initials in "J. R. Tolkien" are part of a name rather than a shout.
 */
export function emphasisSpans(text: string): Span[] {
  const runs: Span[][] = [];
  let current: Span[] = [];
  for (const match of text.matchAll(WORD_TOKEN)) {
    const token = match[0];
    if (token.length > 1 && isUpper(token)) {
      current.push([match.index, match.index + token.length]);
      continue;
    }
    if (current.length > 0) {
      runs.push(current);
      current = [];
    }
  }
  if (current.length > 0) runs.push(current);
  return runs
    .filter((run) => run.length < ALLCAPS_RUN)
    .map((run) => [run[0]![0], run[run.length - 1]![1]] as const);
}

/**
 * Character ranges of lines that are section headings, not prose.
 *
 * A heading is title-cased by convention, so **every capital in it is
 * orthographic** and none of it is testimony about any word. This replaces a rule
 * that read the same spans as emphasis, which the data does not support: across
 * the 27 un-scrubbed documents there was not one instance of a writer capitalising
 * an initial letter for emphasis. Emphasis in student prose is ALL CAPS ("this is
 * BULLSHIT") or mixed caps, and {@link emphasisSpans} already has it. What
 * actually generates these spans is layout — "Horses" on its own line, "Horse
 * Families", "Breeds I Like", "My Description of a Horse".
 *
 * Three conditions, all structural and none of them a word list:
 *
 * * short — under {@link HEADING_MAX_CHARS};
 * * no terminal punctuation — a heading is not a sentence;
 * * preceded by a blank line, or first in the document.
 *
 * The blank line is load-bearing rather than belt-and-braces. Body prose here is
 * hard-wrapped, so "The INternet as we know it today first" is a short unpunctuated
 * line too, and without the blank-line test it would read as a heading and take a
 * real name's evidence with it.
 */
export function headingSpans(text: string): Span[] {
  const out: Span[] = [];
  let offset = 0;
  let previousBlank = true; // start of document counts
  for (const line of text.split("\n")) {
    const stripped = stripWs(line);
    if (
      stripped !== "" &&
      // Code points, not UTF-16 units: the threshold was tuned against Python,
      // which counts characters. Everywhere else in this module a length is
      // offset arithmetic and must stay in the units the text is indexed in.
      Array.from(stripped).length < HEADING_MAX_CHARS &&
      !".!?".includes(stripped[stripped.length - 1]!) &&
      previousBlank
    ) {
      out.push([offset, offset + line.length]);
    }
    previousBlank = stripped === "";
    offset += line.length + 1;
  }
  return out;
}

/** Whether `[start, end)` overlaps any of `spans`. */
export function overlaps(spans: readonly Span[], start: number, end: number): boolean {
  return spans.some(([spanStart, spanEnd]) => start < spanEnd && end > spanStart);
}

/**
 * Character ranges covered by a work title or a fictional character name.
 *
 * Runs against the raw text *before* candidate generation, longest match first,
 * and the ranges it returns are protected exactly like an upstream anonymization
 * marker. That ordering is the whole point: the notability oracle cannot save a
 * title, because generation never hands it one. "To Kill a Mockingbird" is split by
 * the stoplisted "a" into two candidates, and no lookup on either half recovers the
 * book.
 *
 * Matches do not overlap — once a span is claimed the scan resumes after it — so
 * "The Lion King" cannot also match a shorter title inside itself.
 *
 * The 8-token limit is a named limit, not an oversight: the tier's longest entry is
 * 36 tokens, but scanning that far costs 36 lookups per token position for titles
 * nobody writes in an essay. 8 covers "To Kill a Mockingbird"; "The Curious
 * Incident of the Dog in the Night-Time" is 10 and is NOT matched.
 *
 * @param isPrefix - answers "does some title start with these folded tokens?" and
 *   is the automaton this scan walks. It doubles as the first-token prefilter,
 *   since a length-1 prefix *is* a title head. Supplied, the walk stops as soon as
 *   no title can still be reached — one or two tokens on ordinary prose, against
 *   the eight-lookup worst case the length-descending scan paid at every position
 *   whose first word happens to head some title ("the", "a", "my"). Absent, every
 *   length up to {@link TITLE_MAX_TOKENS} is tried and the result is identical;
 *   only the cost differs.
 * @param requiresCapital - in a document that capitalises its proper nouns, a
 *   title's first word is capitalised too. Requiring that skips almost every
 *   position in ordinary prose. Documents that do NOT capitalise are scanned at
 *   every position, because there the case carries nothing.
 */
export function findTitleSpans(
  text: string,
  isTitle: TitleOracle,
  isPrefix?: TitleOracle,
  requiresCapital = false,
): Span[] {
  const tokens = [...text.matchAll(ANY_TOKEN)].map(
    (match) =>
      [
        match.index,
        match.index + match[0].length,
        match[0].toLowerCase().replace(CURLY_APOSTROPHE, "'"),
      ] as const,
  );
  const spans: Span[] = [];
  let index = 0;
  while (index < tokens.length) {
    const [headStart, headEnd] = tokens[index]!;
    if (requiresCapital && !UPPER_CHAR.test(text[headStart]!)) {
      index += 1;
      continue;
    }
    let longest = 0;
    let longestEnd = headEnd;
    let key = "";
    const limit = Math.min(TITLE_MAX_TOKENS, tokens.length - index);
    for (let length = 1; length <= limit; length += 1) {
      const [, tokenEnd, tokenKey] = tokens[index + length - 1]!;
      key = length === 1 ? tokenKey : `${key} ${tokenKey}`;
      // Multi-token only: "It" and "Up" must not make ordinary words permanently
      // notable.
      if (length > 1 && isTitle(text.slice(headStart, tokenEnd))) {
        longest = length;
        longestEnd = tokenEnd;
      }
      if (isPrefix !== undefined && !isPrefix(key)) break;
    }
    if (longest > 0) spans.push([headStart, longestEnd]);
    index += longest > 0 ? longest : 1;
  }
  return spans;
}

// ---------------------------------------------------------------------------
// How this writer uses capital letters
// ---------------------------------------------------------------------------

/**
 * A capitalised word that is *not* sentence-initial. "I" is excluded because
 * every writer capitalises it whether or not they capitalise names, so it is the
 * one capital that says nothing about their habits.
 */
export const MID_SENTENCE_CAP = rx(`(?<=[${LOWER},;:]\\s)([${UPPER}][${LOWER}]{2,})`, "g");

/**
 * Mid-sentence capitals above which a document is taken to mark its proper nouns
 * with capitals — at which point a *lowercase* token is evidence against a name.
 *
 * Measured on 36 un-scrubbed essay documents (~3,300 chars each, Project
 * Gutenberg) against a lower-cased copy of the same text: as written the median is
 * 10.5 and 35/36 documents are non-zero; lower-cased every document is 0. Clean
 * separation, so the threshold is not delicate — 2 rather than 1 only to tolerate
 * a single stray capital.
 *
 * **A rate was measured against this floor and rejected.** A count is
 * length-blind, so the obvious repair is marks per 1,000 characters — and on the
 * 27 un-scrubbed student documents that does not separate the deciding band, it
 * only re-orders it. Both documents sitting at exactly 2 marks with the closest
 * rates are decided *the wrong way round* by a rate: `141-693` marks "Powerball"
 * twice in 3,478 characters (0.58 per 1k, a genuine capitaliser) and `141-433`
 * marks "The" and "There" in 1,144 (1.75 per 1k, both artefacts of a sentence
 * break the detector missed). A rate threshold demotes the real one and promotes
 * the false one. What actually separates them is the *content* of the mark, which
 * is per-token evidence — so the band falls through to
 * {@link midSentenceCapitals} rather than being decided at document level, and
 * that is what `INCONSISTENT` is for.
 */
export const MARKS_PROPER_NOUNS_MIN = 2;

/**
 * A sentence opening on a lower-case letter, which is the writer telling us
 * directly that they are not keeping standard capitalisation. Matched at the start
 * of the text as well as after a sentence break.
 */
export const LOWERCASE_SENTENCE_START = rx(`(?:^|(?<=[.!?]\\s))\\s*[${LOWER}]`, "g");

/**
 * A bare lower-case first-person "i" — the other unambiguous tell, and the one
 * that survives a writer who does capitalise sentence openings. Non-global,
 * because it is only ever searched: a global regex carries `lastIndex` between
 * calls and would answer differently on its second question about the same text.
 */
export const BARE_LOWERCASE_I = new RegExp(
  `${NOT_WORD_BEFORE}i(?![\\p{L}\\p{N}_])`,
  "u",
);

/**
 * One terminal-punctuation unit. The denominator for the drop rate, and it has to
 * be this rather than {@link sentenceStarts}: that counts `\n` as a break too, and
 * these documents are hard-wrapped, so it would report a wrapped line as a
 * sentence and halve the rate. This is the population
 * {@link LOWERCASE_SENTENCE_START} actually draws from.
 */
export const SENTENCE_UNIT = /[^.!?]+[.!?]*/g;

/**
 * Fraction of sentence openings that must be lower-case before a writer who *does*
 * mark proper nouns is read as also dropping capitals, rather than as having made
 * a typo. Read {@link capitalisationHabit} for the reason this is consulted on
 * only one side of the floor — it is the load-bearing half.
 *
 * On the 27 un-scrubbed student documents the boolean "any lower-case opening"
 * fires on 8, and the openings split in two with a gap between 12.5% and 7%:
 *
 * * habit — `my-fabit-book` 2 of 3 openings (67%), `141-433` 6 of 35 (17%),
 *   `121-816` 1 of 8 (12.5%);
 * * not — `my-first-tooth-gone` 1 of 14 (7%), `marching-to-his-own-beat` 3 of 60
 *   (5%), `141-140` 2 of 41 (5%), `121-502` 1 of 25 (4%).
 *
 * Every opening in the second group was read, and they are line wraps, citations
 * and one stylistic `Boy! did we cry`. `marching-to-his-own-beat` is an NWP anchor
 * paper that marks 26 proper nouns correctly; the boolean called it a writer who
 * does not keep standard capitalisation, on three artefacts.
 */
export const DROPS_CAPITALS_MIN_RATE = 0.1;

/**
 * What a document has told us about how its writer uses capital letters.
 *
 * This replaces two booleans — "does it capitalise its proper nouns" and "does it
 * drop standard capitals" — which were consulted separately and *contradict each
 * other on 7 of 27 un-scrubbed student documents*. `141-433` has two mid-sentence
 * capitals and six lower-case sentence openings, so it was simultaneously a writer
 * who capitalises and a writer who does not, and whichever predicate a call site
 * happened to read decided the treatment.
 *
 * Four states, because the two signals are independent and all four cells occur:
 *
 * `consistent`
 *     Marks its proper nouns, and does not drop sentence capitals. A lower-case
 *     token here is evidence *against* a name. 15 of the 27.
 * `inconsistent`
 *     Does both. This is the writer the booleans had no cell for, and **both
 *     document-level treatments are wrong for them** — suppressing the lowercase
 *     route loses the names they wrote lower-case, and opening it wide fires on
 *     ordinary words. So there is no document-level answer here on purpose: the
 *     band falls through to per-token evidence ({@link midSentenceCapitals}),
 *     which is the right granularity and already existed. 4 of the 27.
 * `lowercase`
 *     Drops capitals and marks nothing. The given-name tier is the only handle
 *     left, and the lowercase route runs without corroboration. 1 of the 27.
 * `silent`
 *     Says nothing either way: no proper nouns to capitalise, and no dropped
 *     openings. **Silence is not consent.** Reading it as consent is what put
 *     "line circles" and "tone toward" in front of a student, because a 108-290
 *     character feedback field is ordinary prose with nothing in it to capitalise.
 *     Treated like `inconsistent`: per-token evidence, never the permissive path.
 *     7 of the 27.
 *
 * **No metric moves.** Held-out recall, KEEP precision, round-trip, over-firing
 * and Census exposure are identical to the two booleans on every arm, and that is
 * the intended result rather than a disappointment: this replaces two predicates
 * that disagreed with one that cannot, and the states they *both* got right are
 * most of them. What changes is that `inconsistent` now has a name and a defined
 * treatment, so the next rule to weigh case has somewhere to attach.
 *
 * A string union with two predicate functions rather than a class with two
 * properties, matching how `gazetteer.ts` spells `Notability`. The reference's
 * `CapitalisationHabit.CONSISTENT.value` is this string, so the two languages can
 * be diffed on the wire without a mapping table in between.
 */
export const CONSISTENT = "consistent";
export const INCONSISTENT = "inconsistent";
export const LOWERCASE = "lowercase";
export const SILENT = "silent";

export type CapitalisationHabit =
  | typeof CONSISTENT
  | typeof INCONSISTENT
  | typeof LOWERCASE
  | typeof SILENT;

/**
 * Whether the writer puts capitals on proper nouns at all.
 *
 * True for both `consistent` and `inconsistent`: an inconsistent writer who
 * capitalised "Vinny" and left "cousin" lower-case made a choice, and that choice
 * is testimony. It is the *absence* of a capital that means nothing in a
 * `lowercase` or `silent` document.
 */
export function marksProperNouns(habit: CapitalisationHabit): boolean {
  return habit === CONSISTENT || habit === INCONSISTENT;
}

/** Whether the writer drops standard capitals as a habit. */
export function dropsCapitals(habit: CapitalisationHabit): boolean {
  return habit === INCONSISTENT || habit === LOWERCASE;
}

/**
 * Classify how this document's writer uses capitals. See {@link CapitalisationHabit}.
 *
 * Two independent readings, each taken from evidence the writer supplied rather
 * than inferred from what is missing.
 *
 * **Does it mark proper nouns?** Count mid-sentence capitals, excluding any that
 * fall inside a heading. Sentence-initial capitals are not counted at all: a
 * student who capitalises the start of each sentence but not the names inside them
 * is exactly the case the lowercase route exists for, and counting those would
 * suppress the route on them. The heading exclusion brings this counter into line
 * with {@link midSentenceCapitals}, which the inconsistent band falls through to —
 * the two channels were reading the same evidence through different rules, which is
 * a defect whatever the threshold is. Its measured effect on the 27 documents is
 * **none**: it lowers five counts (`horses` 52 to 27 is the largest) and none of
 * them crosses the floor. It is a precision repair, not a fix, and is recorded as
 * one.
 *
 * **Does it drop standard capitals?** A bare lower-case "i" anywhere, or a
 * lower-case sentence opening. Both are the writer's own doing rather than an
 * inference from what is missing.
 *
 * **The rate is consulted on only one side of the floor, and that asymmetry is the
 * measurement, not an oversight.** Above the floor there is a presence signal to
 * weigh the drop side against, so the rate can say "26 marks and 3 dropped openings
 * is a writer who typed three typos" — which is `marching-to-his-own-beat`, an NWP
 * anchor paper the boolean libelled. Below the floor there is nothing to weigh it
 * against, and applying it there **costs a held-out name**: the `lowercase-writing`
 * fixture frame rides in two carrier essays, and in 20739 (one mid-sentence
 * capital, one lower-case opening in 59 sentences, no bare "i") a 1.7% drop rate
 * demoted a genuine lower-case-writing document to `silent`, withdrew the
 * permissive path, and leaked "terrence okonkwo". Held-out recall 28/28 to 27/28
 * for one span of over-firing — the wrong direction for a tool whose whole bias is
 * over-redact rather than leak.
 *
 * So below the floor the document has given us one bit and it is taken
 * conservatively: any tell at all means `lowercase`. The cost of that is
 * `my-first-tooth-gone` staying on the permissive path when it is really a
 * capitaliser with nothing to capitalise — and that cost was measured at **zero**
 * spans, because its only candidate is "Boy" from the capitalised route under
 * either reading. A guard whose failing case costs nothing, against a rate whose
 * correction costs a name, is not a guard worth having.
 *
 * @param headings - spans whose capitals are orthographic because title case put
 *   them there. Passed in rather than computed so the arm that turns the heading
 *   rule off stays coherent — with it off, this reads headings as prose, exactly
 *   like every other consumer of that flag.
 */
export function capitalisationHabit(
  text: string,
  headings: readonly Span[] = [],
): CapitalisationHabit {
  let marks = 0;
  for (const match of text.matchAll(MID_SENTENCE_CAP)) {
    // The lookbehind consumes nothing, so group 1 starts where the match does —
    // which is what the reference's `m.start(1)` resolves to as well.
    if (!overlaps(headings, match.index, match.index + match[0].length)) {
      marks += 1;
    }
  }
  const openings = [...text.matchAll(LOWERCASE_SENTENCE_START)].length;
  // The bare "i" stays a boolean on both sides. It is the higher-precision tell —
  // 26 of the 27 un-scrubbed documents have none at all, and the one that does has
  // nine — so there is no noise for a rate to remove.
  const bareI = BARE_LOWERCASE_I.test(text);

  if (marks >= MARKS_PROPER_NOUNS_MIN) {
    let sentences = 0;
    for (const match of text.matchAll(SENTENCE_UNIT)) {
      if (!blankWs(match[0])) sentences += 1;
    }
    const habitual = openings / Math.max(1, sentences) >= DROPS_CAPITALS_MIN_RATE;
    return bareI || habitual ? INCONSISTENT : CONSISTENT;
  }
  return bareI || openings > 0 ? LOWERCASE : SILENT;
}

/**
 * Lower-cased forms of every word this document capitalises mid-sentence.
 *
 * The document's own testimony about a particular word, which is the graded
 * version of {@link capitalisationHabit}, and what its `inconsistent` state falls
 * through to. A writer who put a capital on "Cade" somewhere other than a sentence
 * start has told us "Cade" is a name in this document; one who only ever writes
 * "Eventually" after a full stop has told us nothing, because orthography would
 * have put that capital there anyway.
 *
 * An entirely upper-case token is excluded, and that exclusion is load-bearing
 * rather than tidy. Without it "SLAM" corroborates itself — the token is its own
 * mid-sentence capital — so every emphasis shout would clear the bar the emphasis
 * rule had just raised. A capital is testimony only where the writer had a
 * lower-case alternative and declined it.
 *
 * A heading is excluded for the same reason: it is title-cased, so its non-initial
 * capitals are orthographic too. Counting them let "The First Horses" vouch for
 * "Horses" as a name — the heading corroborating itself, one line removed.
 */
export function midSentenceCapitals(
  text: string,
  starts: ReadonlySet<number>,
  headings: readonly Span[] = [],
): Set<string> {
  return documentCasing(text, starts, headings, true, false).writtenAsACapital;
}

/** A caller with no sentence-start index, for the half that does not read one. */
const NO_SENTENCE_STARTS: ReadonlySet<number> = new Set<number>();

/** What one pass over a document's words says about how the writer cases them. */
export interface DocumentCasing {
  /** See {@link midSentenceCapitals}. Empty when the caller did not ask. */
  readonly writtenAsACapital: Set<string>;
  /** See {@link writtenInLowerCase}. Empty when the caller did not ask. */
  readonly writtenInLowerCase: Set<string>;
}

/**
 * Both halves of the document's casing testimony, from ONE pass over its words.
 *
 * {@link midSentenceCapitals} and {@link writtenInLowerCase} ask opposite
 * questions of the same tokens — one reads the words a writer capitalised where
 * orthography would not have, the other the words they left lower-case — and a
 * token answers exactly one of them, because a word's first character is either
 * a capital or it is not. Run separately they tokenised every document twice.
 *
 * That second tokenisation is what this exists to remove, and it is worth a
 * function rather than a comment: the pair cost 54.4 µs per document on the
 * twenty-essay gate corpus and this costs 34.9, which is most of what the two
 * orthography channels added to the release latency gate.
 *
 * Each half is opt-in because each has a caller that does not want it. The
 * lower-case set is evidence only where the writer marks proper nouns at all
 * (see the `lowerCased` binding in {@link findCandidates}), and asking for a set
 * that will be discarded is the cost this function was written to avoid.
 */
export function documentCasing(
  text: string,
  starts: ReadonlySet<number>,
  headings: readonly Span[] = [],
  capitals = true,
  lowerCase = true,
): DocumentCasing {
  const writtenAsACapital = new Set<string>();
  const writtenInLowerCase = new Set<string>();
  for (const match of text.matchAll(WORD_TOKEN)) {
    const token = match[0];
    // `charCodeAt` rather than `/[A-Z]/.test(token[0])`, which allocated a
    // one-character string and ran a regex for every word of every document.
    // Exact, not an approximation: WORD_TOKEN's first character is a {@link LETTER},
    // so it is ASCII, a single code unit, and lower-case exactly when it is not
    // upper-case — which is what splits the two halves.
    const first = token.charCodeAt(0);
    if (isLowerLetter(first)) {
      if (!lowerCase) continue;
      // `strip` walks and re-slices whether or not it takes anything off, and
      // almost no word ends in an apostrophe. Same value either way — a strip
      // that removes nothing returns an equal string, and the set holds values.
      //
      // Only the tail is worth testing. `strip` works in from both ends, and
      // the head was just established to be a lower-case ASCII letter, so the
      // leading pass stops on the first character every time.
      const lowered = token.toLowerCase();
      writtenInLowerCase.add(
        lowered.endsWith("'") || lowered.endsWith("’")
          ? strip(lowered, "'’")
          : lowered,
      );
      continue;
    }
    if (!capitals) continue;
    if (starts.has(match.index)) continue;
    if (token.length > 1 && isUpper(token)) continue;
    if (overlaps(headings, match.index, match.index + token.length)) continue;
    writtenAsACapital.add(strip(token.toLowerCase(), "'’"));
  }
  return { writtenAsACapital, writtenInLowerCase };
}

/**
 * Whether this span rests on a capital that had to be there anyway.
 *
 * Three shapes are excluded, because each carries evidence beyond the capital: a
 * multi-token span ("Sadie Johnson") is a *shape*; an honorific in front of the
 * name is a relationship; and a capital in the middle of a sentence is a choice
 * the writer made rather than one orthography made for them.
 *
 * A heading is the exception to the first of those. Title case capitalises every
 * word, so "Horse Families" is not a shape there — the second capital is as
 * orthographic as the first, and a multi-token span inside a heading has no more
 * evidence than a single-token one. So the multi-token exemption does not apply
 * inside a heading, and "My Brother Terrence Okonkwo" as a heading is still
 * caught: it needs the given-name tier rather than its own capitals, which is
 * exactly the bar every other unevidenced capital has to clear.
 */
export function capitalIsTheOnlyEvidence(
  tokens: readonly string[],
  start: number,
  starts: ReadonlySet<number>,
  emphasis: readonly Span[],
  headings: readonly Span[] = [],
): boolean {
  const end = start + tokens.join(" ").length;
  const inHeading = overlaps(headings, start, end);
  if (tokens.length > 1 && !inHeading) return false;
  if (inHeading) return true;
  if (overlaps(emphasis, start, end)) return true;
  return starts.has(start);
}

/** Answers "is this a common given name?" — see the Python `GivenNameOracle`. */
export type GivenNameOracle = (name: string) => boolean;

/**
 * A second signal, for a span whose capital proves nothing on its own.
 *
 * Two channels: the document's own mid-sentence capitalisation of the word
 * (`writtenAsACapital`, from {@link midSentenceCapitals}), and the given-name
 * tier. `isGiven` is passed in rather than defaulted so this is only reachable
 * on the path where an oracle exists.
 *
 * **The tier is read at a lower floor here than it is for generation**, when
 * the caller supplies `isGivenForCorroboration`. Absent, it defaults to
 * `isGiven` and this behaves exactly as it did before the dial existed. The two
 * roles cost differently: a generation hit invents a span out of lower-case
 * prose, a corroboration hit can only restore one the writer's own capital
 * already proposed, and the shipped 1,800-birth knee was measured against the
 * first. **This is the only rule that reads the lower floor** — the mid-sentence
 * stray rule and the case-variance rule both keep the generation floor, because
 * the corpus that priced this channel has zero true catches in the first one's
 * suppressed set.
 *
 * ANY token counts, not just the first, and the heading rule is what made that
 * distinction load-bearing. Before it, this was only ever reached for
 * single-token spans, so "first token" and "any token" were the same thing. A
 * heading is title-cased, so a multi-token span inside one also arrives here —
 * and "My Brother Terrence Okonkwo" leads with an honorific, so checking only
 * the first token consulted "Brother" and leaked the name.
 */
export function corroborated(
  tokens: readonly string[],
  writtenAsACapital: ReadonlySet<string>,
  isGiven: GivenNameOracle,
  isGivenForCorroboration?: GivenNameOracle,
): boolean {
  const vouches = isGivenForCorroboration ?? isGiven;
  // Both channels see the same stripped token, and the strip set is `.,'’`
  // rather than the `'’` {@link midSentenceCapitals} folds with. That asymmetry
  // is deliberate and was a defect once: the capital channel stripped `.,'’` and
  // the given-name channel got the raw token, so a name against a closing quote
  // — "words like 'Terrence'", which the candidate pattern hands over as
  // `Terrence'` because an apostrophe is a name character — asked the tier about
  // `Terrence'` and was told no.
  for (const token of tokens) {
    const stripped = strip(token.toLowerCase(), ".,'’");
    if (writtenAsACapital.has(stripped) || vouches(stripped)) return true;
    // ...and again with the possessive off. "Terrence's" at a sentence start is
    // the shape this is for: the writer capitalised "Terrence" elsewhere in the
    // document, which is testimony about the name, and the `'s` is not part of
    // it. Without this the document's own capital cannot vouch for its own
    // possessive, so the span is suppressed and the name ships.
    //
    // The gazetteer's given-name tier folds possessives itself, so the shipped
    // arm already behaved this way through channel two and nothing changes for
    // it. What the fold buys is the *first* channel, which had no such
    // normalisation, and independence from an oracle contract nobody wrote down.
    //
    // Strictly additive: it can turn a false into a true and never the reverse,
    // so it can only reduce suppression, never increase it.
    const folded = withoutClitic(stripped);
    if (folded !== stripped && (writtenAsACapital.has(folded) || vouches(folded))) {
      return true;
    }
  }
  return false;
}

/**
 * The sentence-initial guard: drop a span whose only evidence is a capital that
 * orthography required, unless a second channel vouches for it.
 *
 * The two halves are separate functions because they answer separate questions —
 * "is the capital all we have?" and "is there anything else?" — and this is the
 * conjunction `findCandidates` applies.
 *
 * **Requiring a second signal is only sound when there is a second signal to
 * require.** Without a given-name list the document's own capitalisation is the
 * sole channel, and a name mentioned once at a sentence start is then genuinely
 * indistinguishable from "Eventually" — so the no-oracle arm keeps its
 * recall-maximal, precision-minimal character rather than becoming quietly
 * stricter. That is why the caller reaches this only when an oracle was passed,
 * and why this takes `isGiven` rather than treating its absence as permissive.
 *
 * Measured on real prose: 133 occurrences over 101 distinct spans suppressed, 99
 * of the 101 correctly — about 98% precise. The two it gets wrong are names
 * written once, at a sentence start, that no tier knows. **Do not "fix" it**; the
 * tier feeding it was the defect, and that was addressed in 0.1.0 by adding SSA
 * births to the given-name tier.
 */
/**
 * How many ordinary words a document must capitalise mid-sentence before its
 * capitals stop counting as testimony. One is enough, and the reason it is not a
 * rate: a word on {@link NEVER_CAPITALISED} is not a name AND is not a word
 * English capitalises, so a capital on one is neither orthographic nor
 * ambiguous. A floor of one is only defensible while that list stays that clean,
 * which is what the sibling lexicon is for.
 */
export const STRAY_CAPITALS_MIN = 1;

/**
 * Whether this document capitalises words that cannot be names.
 *
 * Counts mid-sentence capitals landing on the **never-capitalised** half of the
 * stoplist, which is a narrower question than {@link isStop} answers and the
 * reason that list is a file of its own.
 *
 * It used to read the whole stoplist, and that was wrong in a way no threshold
 * fixes. The stoplist carries months, weekdays, honorifics, nationalities,
 * religions and ordinary nouns — `English` is on it because a 34-word paper by
 * an English-language learner had the word masked — and every one of those is
 * *correctly* capitalised. A document writing "in July" tripped this having told
 * us nothing, which suppressed `Alvarez` in "We stayed with the Alvarez family
 * in July."
 *
 * Unlike `MARKS_PROPER_NOUNS_MIN`'s counter, which counts every mid-sentence
 * capital and therefore counts the names too, this cannot be satisfied by a
 * document that simply names a lot of people. Headings are excluded because
 * title case capitalises every word in one.
 */
export function capitalisesOrdinaryWords(
  text: string,
  headings: readonly Span[] = [],
): boolean {
  let count = 0;
  for (const match of text.matchAll(MID_SENTENCE_CAP)) {
    if (!isNeverCapitalised(match[0])) continue;
    // The lookbehind consumes nothing, so group 1 starts where the match does —
    // which is what the reference's `m.start(1)` resolves to as well.
    if (overlaps(headings, match.index, match.index + match[0].length)) continue;
    count += 1;
  }
  if (count >= STRAY_CAPITALS_MIN) return true;
  return capitalisesInsideAWord(text);
}

/**
 * A capital in a non-initial position that no name form explains.
 *
 * Four exemptions, and each one is a real name shape rather than a hedge:
 * all-caps pieces (`BILL` is a writer who stopped using case, a different
 * defect with a different rule), apostrophes and hyphens split (`O'Brien` and
 * `Jean-Luc` are two initial capitals — see {@link PIECE}), particles (see
 * {@link INTERIOR_CAPITAL_PREFIXES}), and single characters (`T.V` splits to
 * `T` and `V`; an initial has no interior).
 *
 * What survives is `ChoaCh`, `PoSitive`, `grandParints`, `surPise` —
 * orthographic noise, and unlike a mid-sentence capital it cannot be confused
 * with correct English, because correct English has no such form.
 */
export function hasInteriorCapital(word: string): boolean {
  for (const match of word.matchAll(PIECE)) {
    const piece = match[0];
    if (piece.length < 2 || !ALL_LETTERS.test(piece) || isUpper(piece)) continue;
    const lowered = piece.toLowerCase();
    let start = 1;
    for (const prefix of INTERIOR_CAPITAL_PREFIXES) {
      if (
        lowered.startsWith(prefix) &&
        piece.length > prefix.length &&
        UPPER_CHAR.test(piece[prefix.length]!)
      ) {
        start = Math.max(start, prefix.length + 1);
      }
    }
    if (UPPER_CHAR.test(piece.slice(start))) return true;
  }
  return false;
}

/**
 * Whether this document puts a capital in the middle of a word.
 *
 * The second channel of {@link capitalisesOrdinaryWords}, and the one that
 * needs no list at all.
 *
 * **Headings are NOT excluded here, and that is a departure with a reason.**
 * Everywhere else a heading's capitals are discounted because title case put
 * them there. Title case does not put a capital in the *middle* of a word, so
 * the argument does not transfer — and excluding headings anyway costs signal
 * that is measured rather than hypothetical: on the 56-paper NWP corpus 14
 * papers carry an interior capital and 2 of them (`SPecial`, `AFter`) carry it
 * only inside a heading.
 */
export function capitalisesInsideAWord(text: string): boolean {
  // Driven off {@link INTERIOR_CAP_HINT} rather than a word pattern run over
  // the whole text, which is a filter and not a change of answer — see that
  // pattern. Each hit names a capital; the walk either reaches the word that
  // carries it or establishes that the capital is the word's own first
  // character, which no exemption in `hasInteriorCapital` can fire on.
  INTERIOR_CAP_HINT.lastIndex = 0;
  let hint: RegExpExecArray | null;
  while ((hint = INTERIOR_CAP_HINT.exec(text)) !== null) {
    const capital = hint.index + 1;
    let start = capital;
    while (start > 0 && continuesAWord(text.charCodeAt(start - 1))) start -= 1;
    // A word begins on a letter, so a run of leading apostrophes or hyphens the
    // walk crossed belongs to no word — `'Abc` tokenises to `Abc`.
    while (start < capital && !beginsAWord(text.charCodeAt(start))) start += 1;
    let end = capital + 1;
    while (end < text.length && continuesAWord(text.charCodeAt(end))) end += 1;
    // Past the whole word: `hasInteriorCapital` has just read all of it, so a
    // second capital inside it would ask the same question again. The hit that
    // brought us here need not be interior — `'ChoaCh'` hints at its own first
    // letter — which is why the WHOLE token is handed over rather than the
    // position being judged here.
    INTERIOR_CAP_HINT.lastIndex = end;
    if (hasInteriorCapital(text.slice(start, end))) return true;
  }
  return false;
}

/**
 * Lower-cased forms of every word this document writes with a lower-case
 * initial.
 *
 * The mirror of {@link midSentenceCapitals}: the same scan read for the
 * opposite testimony. That function records the words a document capitalises
 * where orthography would not have and reads them as evidence those words are
 * names; this records the words the writer themself also wrote as words.
 *
 * Case-insensitively *equal*, not merely similar — no plural fold, no edit
 * distance, no stem. The evidence is the writer's own hand on the same
 * letters, which is what keeps the rule free of any imported collision: it
 * consults no list, so it cannot inherit one's mistakes.
 */
export function writtenInLowerCase(text: string): Set<string> {
  return documentCasing(text, NO_SENTENCE_STARTS, [], false).writtenInLowerCase;
}

/**
 * The mid-sentence guard: drop a lone capital a sloppy capitaliser chose.
 *
 * The mirror of {@link suppressedAsAnUnevidencedCapital}, and it exists because
 * that rule guards the smaller hole. A sentence-initial capital is
 * orthographically required, so it proves nothing — that is the rule already
 * there, and on the NWP corpus it is **4 of 66** false-positive spans. A
 * *mid-sentence* capital was taken as sufficient evidence on its own, and that
 * is **41 of 66**.
 *
 * So a mid-sentence capital stops being self-sufficient, but **only in a
 * document that has shown its capitals are unreliable** — see
 * {@link capitalisesOrdinaryWords}. In every other document nothing changes.
 *
 * Two channels can still keep the span, and the document's own capitalisation is
 * deliberately not one of them: `writtenAsACapital` *is* the mid-sentence
 * capital, so consulting it here would be the span vouching for itself. What is
 * left is evidence from outside the document — the given-name tier, and a
 * first-person relation in the local context ("my friend Cade").
 *
 * **The measured weakness, which is an equity exposure and not just a coverage
 * one.** Of the true catches this leaves intact on the NWP corpus, three —
 * `Amy`, `Barry`, `Whitney` — survive on the given-name tier alone. Given-name
 * coverage is systematically thinner for less common and non-Anglo names, so the
 * population this rule is most likely to leak is not a random sample of children.
 */
export function suppressedAsAStrayMidSentenceCapital(
  tokens: readonly string[],
  start: number,
  end: number,
  text: string,
  starts: ReadonlySet<number>,
  isGiven: GivenNameOracle,
): boolean {
  if (tokens.length !== 1) return false;
  // A sentence-initial capital belongs to the other rule, which already consults
  // a channel this one must not.
  for (const s of starts) if (s <= start && start <= s + 2) return false;
  const stripped = strip((tokens[0] ?? "").toLowerCase(), ".,'’");
  if (isGiven(stripped)) return false;
  const folded = withoutClitic(stripped);
  if (folded !== stripped && isGiven(folded)) return false;
  return !namesSomeoneInTheWritersLife(text, start, end);
}

/**
 * Drop a lone capital on a word this same document also writes lower-case.
 *
 * The third of the capital-discounting rules, and the only one that needs
 * neither a position nor a list. {@link suppressedAsAnUnevidencedCapital} asks
 * whether orthography required the capital;
 * {@link suppressedAsAStrayMidSentenceCapital} asks whether the writer is a
 * sloppy capitaliser in general. This asks the narrowest question of the three
 * and the one with the best evidence behind it: did the writer, in this
 * document, write this exact word as a word? If they did, a capital elsewhere
 * on the same letters is not testimony about a name.
 *
 * The given-name tier still rescues, exactly as it does in
 * {@link corroborated}, and it is the reason this is safe to run outside the
 * stray-capital gate. `Bill` in a document that also writes "bill" survives on
 * the tier; `Summer`, `Space`, `Love` and `Fight` do not.
 *
 * Measured on the 56-paper NWP corpus as a post-hoc arm over the recorded
 * spans: +7 false positives recovered, 0 public entities, 0 PII lost, and it is
 * the only free arm that moves papers-damaged-for-nothing on its own (23 → 20).
 */
/** `run` less its leading and trailing words the document also writes lower-case. */
export function withoutLowerCasedEdges(
  run: readonly string[],
  lowerCased: ReadonlySet<string>,
): string[] {
  const lowered = (token: string): boolean =>
    lowerCased.has(strip(token.toLowerCase(), ".,'’"));
  let lo = 0;
  let hi = run.length;
  while (lo < hi && lowered(run[lo]!)) lo += 1;
  while (hi > lo && lowered(run[hi - 1]!)) hi -= 1;
  return run.slice(lo, hi);
}

/**
 * A span inside a heading that no relation ("my sister") ties to the writer's
 * life. Title case pulls the relation into the run ("Sister Hope"), so each
 * word's suffix of the span is asked, not just the span.
 */
export function inAHeadingUnrelated(
  text: string,
  start: number,
  end: number,
  headings: readonly Span[],
): boolean {
  if (!overlaps(headings, start, end)) return false;
  const wordStarts = [start];
  for (let i = start; i < end; i += 1) if (text[i] === " ") wordStarts.push(i + 1);
  return !wordStarts.some((s) => namesSomeoneInTheWritersLife(text, s, end));
}

export function suppressedAsAWordTheWriterAlsoWritesLowerCase(
  tokens: readonly string[],
  lowerCased: ReadonlySet<string>,
  isGiven: GivenNameOracle,
  inAHeading = false,
): boolean {
  if (tokens.length !== 1) return false;
  const stripped = strip(tokens[0]!.toLowerCase(), ".,'’");
  if (!lowerCased.has(stripped)) return false;
  // Title case put the capital there, so the writer's lower-case use outweighs the tier.
  if (inAHeading) return true;
  if (isGiven(stripped)) return false;
  const folded = withoutClitic(stripped);
  return !(folded !== stripped && isGiven(folded));
}

export function suppressedAsAnUnevidencedCapital(
  tokens: readonly string[],
  start: number,
  starts: ReadonlySet<number>,
  emphasis: readonly Span[],
  headings: readonly Span[],
  writtenAsACapital: ReadonlySet<string>,
  isGiven: GivenNameOracle,
  isGivenForCorroboration?: GivenNameOracle,
): boolean {
  return (
    capitalIsTheOnlyEvidence(tokens, start, starts, emphasis, headings) &&
    !corroborated(tokens, writtenAsACapital, isGiven, isGivenForCorroboration)
  );
}

/**
 * Verbs whose subject is almost always a person: reporting verbs and the common
 * things people do, in the past and third-person present forms a sentence-initial
 * subject takes. Closed on purpose: an open class ("any word ending -s") would read
 * "Technology changes" as a person, and a present form that is also a plural noun
 * ("laughs", "screams", "studies") is left out because "Boisterous laughs rang"
 * reads as a subject and verb. Pinned in `conformance/primitives.json`.
 */
export const CLAUSE_VERBS: ReadonlySet<string> = new Set([
  "said", "says", "asked", "asks", "told", "tells", "replied", "answered",
  "explained", "explains", "shouted", "yelled", "whispered", "wrote",
  "writes", "added", "laughed", "smiled", "cried", "nodded", "agreed",
  "agrees", "argued", "argues", "insisted", "insists", "admitted", "admits",
  "warned", "warns", "promised", "mentioned", "exclaimed", "muttered",
  "screamed", "sighed", "thinks", "believes", "knew", "wants", "wanted",
  "wondered", "wonders", "finishes", "finished", "walked", "ran", "went",
  "came", "played", "lived", "sat", "stood", "ate", "slept", "studied",
  "learned", "met", "visited", "loves", "loved", "liked", "hates", "hated",
  "decided", "decides", "tried", "texted", "drove", "called",
]);

/** Adverbs that may stand between the subject and the verb ("X always finishes"), beside any lower-case word ending in -ly. */
export const CLAUSE_ADVERBS: ReadonlySet<string> = new Set([
  "always", "never", "often", "also", "just", "then", "still", "even",
  "sometimes", "once", "soon", "already", "again", "almost", "seldom",
]);

const FOLLOWING_WORDS = new RegExp(
  `[ \\t]+([${LOWER}]+)(?:[ \\t]+([${LOWER}]+))?(?![${LETTER}'’-])`, "uy",
);

/**
 * A lone sentence-initial capital, outside emphasis, that {@link leadsAClause} or that a
 * first-person contact frame ties to the writer ("Minfong is my best friend", "Minfong
 * and I"), and that the document never writes lower-case. A heading does not exempt it:
 * the lower-case verb shows the line is not in title case, so its first capital
 * is a sentence start's.
 */
export function subjectOfAClause(
  run: readonly string[],
  start: number,
  end: number,
  text: string,
  starts: ReadonlySet<number>,
  emphasis: readonly Span[],
): boolean {
  return (
    run.length === 1 &&
    starts.has(start) &&
    !isACommonLowerCaseWord(run[0]!) &&
    !overlaps(emphasis, start, end) &&
    (leadsAClause(text, end) ||
      // "Thirdly, my friend": an adverb is no name.
      (run[0]!.length > 1 && !run[0]!.toLowerCase().endsWith("ly") && namesSomeoneTheWriterKnows(text, start, end))) &&
    !writtenLowerCaseElsewhere(text, run[0]!)
  );
}

/**
 * Whether English writes `word` lower case far more often than capitalised
 * mid-sentence, per the measured `common_lower_case_words` lexicon. "Laughter",
 * "Will" and "Hope" are; "Don" and "Bob" are not.
 */
export function isACommonLowerCaseWord(word: string): boolean {
  return COMMON_LOWER_CASE.has(withoutPossessive(word).toLowerCase());
}

/**
 * Whether `text` also writes `word` as a lower-case word: "Laughter played a big
 * role" in an essay about laughter. Read whatever the writer's habit, since it
 * only ever leaves a capital as dropped as it was before.
 */
function writtenLowerCaseElsewhere(text: string, word: string): boolean {
  const lowered = withoutPossessive(word.toLowerCase());
  return lowerTokens(text).some(([w]) => withoutPossessive(w) === lowered);
}

/**
 * Whether the span ending at `end` is followed by a verb a person does: "Horus
 * said", "Zorvath always finishes". Such a capital is the subject of its sentence,
 * which a name is far more often than an ordinary word, so a sentence-initial
 * capital here is masked unless something vouches for it (a title, a genre word,
 * the sources) rather than dropped as orthography.
 */
export function leadsAClause(text: string, end: number): boolean {
  FOLLOWING_WORDS.lastIndex = end;
  const match = FOLLOWING_WORDS.exec(text);
  if (match === null) return false;
  const first = match[1]!;
  const second = match[2];
  if (CLAUSE_VERBS.has(first)) return true;
  return (
    second !== undefined &&
    CLAUSE_VERBS.has(second) &&
    (CLAUSE_ADVERBS.has(first) || (first.endsWith("ly") && first.length > 3))
  );
}

/**
 * The tiers whose keeps a first-person relation may override.
 *
 * Both are built from strings that are *also* ordinary people's names: 578 title
 * keys and 33,682 full-name keys are a common given name beside an ordinary US
 * surname ("Alice Adams" is a 1921 novel; "Alan Ford" is a footballer), and each
 * keeps whichever private individual happens to carry it.
 *
 * `iconic_short` joined on 2026-12-18: the tier holds bare given names too
 * ("Teresa", "Peter", "Calvin"), and "My cousin Teresa" or "Me and Peter" kept
 * the writer's own relative or classmate. Only the strict attached tie of
 * {@link namesSomeoneTheWriterKnows} reaches it; a bare iconic surname discussed
 * impersonally still has its document-level rule
 * ({@link namesSomeoneInTheWritersLife}). `place` stays excluded: a place is not
 * a person.
 */
export const OVERRIDABLE_TIERS: ReadonlySet<string> = new Set([
  "title",
  "full_name",
  "demonym",
  "literary",
  "iconic_short",
]);

/**
 * Words that make a nearby bare surname somebody in the WRITER'S life rather
 * than the public figure the document established.
 *
 * Deliberately NOT "the appositive contains a first-person pronoun", which was
 * the first design and is wrong: literary prose writes "Wright, who taught me to
 * look away from nothing", and refusing corroboration there re-destroys the
 * author the essay is about. A first-person pronoun says the sentence is
 * personal; only these cues say the *person* is.
 *
 * Closed and hand-written on purpose rather than "any noun before the name":
 * *hero*, *muse*, *inspiration*, *role model* and *favourite* are admiration
 * invocations that pair with public figures as readily as with relatives, which
 * is exactly why they are not evidence.
 */
export const RELATION_CUES: ReadonlySet<string> = new Set([
  "neighbor", "neighbour", "neighbors", "neighbours",
  "cousin", "cousins", "brother", "brothers", "sister", "sisters",
  "uncle", "aunt", "grandma", "grandpa", "grandmother", "grandfather",
  "mom", "mother", "dad", "father", "stepdad", "stepmom",
  "coach", "teacher", "tutor", "principal", "babysitter",
  "friend", "friends", "bestfriend", "classmate", "classmates", "roommate",
  "teammate", "teammates", "boss", "coworker", "partner", "partners",
]);

/**
 * Multi-word proximity phrases, matched on the folded context string.
 *
 * Needed because the shape that actually occurs is "lives two doors down from
 * us" — a relation expressed as distance, with no relation noun in it anywhere.
 */
export const PROXIMITY_CUES: readonly string[] = [
  "doors down",
  "door down",
  "down the street",
  "next door",
  "across the street",
  "up the block",
  "down the block",
  "in my class",
  "in my grade",
  "on my team",
  "at my school",
  "in my neighborhood",
  "in my neighbourhood",
];

/**
 * First-person tokens, for the proximity leg. A proximity phrase says somebody
 * lives nearby; only a first-person pronoun says nearby *to the writer*.
 */
export const FIRST_PERSON: ReadonlySet<string> = new Set([
  "i", "me", "my", "we", "us", "our",
]);

/**
 * How far around a bare surname to look for the cues. One clause either side:
 * long enough for "Robinson, who lives two doors down from us," and short enough
 * that the next sentence's unrelated cousin does not reach back.
 */
export const RELATION_WINDOW = 90;

/**
 * The relation nouns as a regex alternation. Sorted so the pattern is stable
 * across runs and diffs — and so it is the *same* pattern the reference builds,
 * since `sorted()` over the Python frozenset and a sort here must agree.
 */
const RELATION_ALTERNATION = [...RELATION_CUES].sort().join("|");

/** The frame's own nouns, never the name it points at: "my aunt, uncle and cousin". */
const FRAME_WORDS: ReadonlySet<string> = new Set([
  ...RELATION_CUES,
  ..."grandma grandpa granny nana abuela abuelo auntie aunt girls boy guy lady doctor name girlfriend wife baby author".split(" "),
]);

/**
 * Up to two words may sit between the possessive and the relation noun — "my
 * next-door neighbor", "my best friend", "my old soccer coach".
 *
 * The reference comments this class as "lower-case only, so a capitalised name
 * cannot be swallowed as a modifier". That is **not** what it does: every caller
 * folds its window with `.lower()` before matching, so no capital ever reaches
 * `[a-z]` and the restriction cannot fire. "My Old soccer coach Deshawn" is
 * accepted exactly as "my old soccer coach Deshawn" is. Kept as-is because the
 * behaviour is identical in both languages and a port is the wrong place to
 * change a rule; pinned by `the modifier pattern's lower-case restriction is
 * inert` in `candidates.test.ts`.
 */
const MODIFIERS = `(?:[${LOWER}][${LOWER}'’-]*\\s+){0,2}`;

/**
 * "my cousin " immediately before the span. Anchored at the end: the relation
 * phrase has to run right up to the name, which is what makes it name *that*
 * person rather than merely appear in the same sentence. One comma may close the
 * relation noun, because the appositive "My dad, Kevin Hill, is a nurse" is the
 * commonest way a student introduces a relative, and without it every relative
 * who shares a notable person's name shipped unmasked.
 */
export const RELATION_ATTACHED_BEFORE = rx(
  `${NOT_WORD_BEFORE}(?:my|our)\\s+${MODIFIERS}(?:${RELATION_ALTERNATION}),?\\s+$`,
  "u",
);

/**
 * The writer coordinated with the name: "me and Jennifer Brady", "Jennifer
 * Brady and I". The writer is in the clause with this person, which is the
 * first-person tie itself rather than a clue about it. Same shape as the
 * sources module's with-writer patterns.
 */
const COORDINATED_BEFORE = /(?<![a-z])(?:me|i) and $/u;
const COORDINATED_AFTER = /^ and (?:i|me)(?![a-z])/u;

// The writer did something to the person, right before the name ("I asked Oviya").
// Contact verbs only, so "I read Lincoln" or "I loved Harry Potter" stay kept.
const CONTACT_VERBS =
  "asked|texted|told|called|messaged|emailed|hugged|invited|thanked" +
  "|sat with|talked to|talked with|walked with|hung out with";
const WRITER_CONTACTS_BEFORE = new RegExp(`\\b(?:i|we)\\s+(?:${CONTACT_VERBS})\\s+$`, "u");
// The person did something to the writer, right after the name ("Cathy texted me").
// Physical or messaging contact only: a book "taught" or "showed" a student things too.
const CONTACT_TO_WRITER = "texted|called|messaged|emailed|hugged|pushed|invited|tagged|dared";
const PERSON_CONTACTS_WRITER_AFTER = new RegExp(
  `^\\s+(?:[a-z]+\\s+){0,1}(?:(?:${CONTACT_TO_WRITER})\\s+(?:me|us)\\b` +
    `|sat\\s+(?:next\\s+to|beside|by|with)\\s+(?:me|us)\\b)`,
  "u",
);
// A peer the writer knows, introduced by role: "a kid in my class named Thomas Hill",
// "The new kid, James Henry,". A bare "a girl named Katniss Everdeen" retells a book.
// The sentence names the person outright: "(his name is Trotsky)". Needs the writer's
// life in the sentence too; "the boy's father, his name is Atticus" retells a book.
const NAMED_AS_BEFORE =
  /(?<![a-z])(?:his|her|their|my|our)\s+(?:first\s+|full\s+|real\s+)?name\s+(?:is|was)\s*[:,-]?\s*\(?\s*$/u;
// A form field that only ever holds a private person: "Emergency contact:", "mother's name at birth:".
const PERSON_FIELD_BEFORE =
  /(?<![a-z])(?:emergency\s+contact|name\s+at\s+birth|maiden\s+name)\s*\??\s*:\s*$/u;
// The same field with the value's first words already read: lowercase splits
// "emergency contact: julio césar castellanos" into two candidates.
const PERSON_FIELD_VALUE_BEFORE =
  /(?<![a-z])(?:emergency\s+contact|name\s+at\s+birth|maiden\s+name)\s*\??\s*:\s*(?:\p{L}[\p{L}'’-]*\s+){1,3}$/u;

const PEER = "kid|student|boy|girl|guy|classmate";
const PEER_INTRODUCED_BEFORE = new RegExp(
  `\\b(?:the|a|an|this|that|one)\\s+(?:new\\s+(?:${PEER})` +
    `|${MODIFIERS}(?:${PEER})\\s+(?:in|from|at|on)\\s+(?:my|our)\\s+[a-z]+)` +
    `(?:\\s+(?:named|called)\\s+|\\s*,\\s+|\\s*\\(\\s*)$`,
  "u",
);

/** Whether the lower-cased context puts the writer in contact with this person. */
export function writerMeets(before: string, after: string): boolean {
  return (
    WRITER_CONTACTS_BEFORE.test(before) ||
    PEER_INTRODUCED_BEFORE.test(before) ||
    PERSON_CONTACTS_WRITER_AFTER.test(after)
  );
}

/**
 * ", my next-door neighbor" immediately after it. The comma is required — an
 * appositive is punctuated and a prepositional phrase is not, and that is the
 * whole difference between "Alice Adams, my neighbor," and "Harry Potter … with
 * my little brother".
 */
export const RELATION_ATTACHED_AFTER = rx(
  `^\\s*,\\s*(?:who\\s+(?:is|was)\\s+)?(?:my|our)\\s+${MODIFIERS}` +
    `(?:${RELATION_ALTERNATION})${NOT_WORD_AFTER}`,
  "u",
);

/**
 * A title whose own first words are a first-person relation — "My Cousin Vinny",
 * "My Sister Eileen", "My Best Friend Anne Frank". 41 keys in the shipped tier,
 * and they are the most dangerous shape in it: the phrase they occupy is
 * `kinship-possessive`, the single commonest frame a student names somebody in.
 */
export const TITLE_LEADS_WITH_RELATION = rx(
  `^(?:my|our)\\s+${MODIFIERS}(?:${RELATION_ALTERNATION})${NOT_WORD_AFTER}`,
  "u",
);

/** The first clause of `text` — the scan stops at terminal punctuation. */
function firstClause(text: string): string {
  return text.split(/[.!?\n]/)[0]!;
}

/**
 * Python's `str.islower()` for a token this module produces.
 *
 * Every token here comes from {@link ANY_TOKEN}, which is `[A-Za-z][A-Za-z'’-]*`
 * — so a cased character is always present and the "at least one cased char"
 * half of Python's contract is satisfied by construction, leaving the comparison.
 */
function isLower(token: string): boolean {
  return token === token.toLowerCase();
}

/** Every {@link ANY_TOKEN} match in `text`, as Python's `findall` returns them. */
function anyTokens(text: string): string[] {
  return text.match(ANY_TOKEN) ?? [];
}

/**
 * Whether the local context marks this surname as personal, not public.
 *
 * Checked only for a bare surname the document has otherwise *established* as a
 * public figure's, and it is the one signal that can separate the two readings
 * of "Robinson" in a document containing "Jackie Robinson": the neighbour
 * carries an appositive about the writer's own life, and the ballplayer does not.
 *
 * Looks after the span for an appositive or relative clause, and before it for a
 * possessive introduction ("my neighbour Robinson"). Both sides matter — English
 * puts the relation either place — and neither reaches past one clause.
 */
export function namesSomeoneInTheWritersLife(
  text: string,
  start: number,
  end: number,
): boolean {
  const after = text.slice(end, end + RELATION_WINDOW).toLowerCase();
  const before = text.slice(Math.max(0, start - RELATION_WINDOW), start).toLowerCase();
  if (writerMeets(before, after)) return true;

  // After: only an appositive or relative clause counts. A new sentence does
  // not, so the scan stops at terminal punctuation. `before` is NOT clipped the
  // same way — the reference scans the whole leading window.
  for (const window of [firstClause(after), before]) {
    if (PROXIMITY_CUES.some((cue) => window.includes(cue))) return true;
    if (anyTokens(window).some((token) => RELATION_CUES.has(token))) return true;
  }
  return false;
}

/**
 * Whether a relation-led title span is really the writer naming somebody.
 *
 * "My Cousin Vinny is my favorite movie" and "My cousin Vinny Delgado came over
 * that summer" fold to the same lookup key, and the tier keeps both. The
 * difference is one the writer supplied: a title is title-cased, so its relation
 * word carries a capital, and a sentence about a relative does not.
 *
 * That is the same evidence the heading rule reads and the same evidence rule 1
 * of the capitalisation rules reads — the document's own orthography, not a
 * guess about intent. Callers gate this on `marksProperNouns`, because in a
 * document that capitalises nothing the absent capital is not testimony about
 * anything. An INCONSISTENT writer passes that gate: they put a capital on
 * "Vinny" and left "cousin" lower-case, and that is a choice rather than an
 * absence.
 *
 * The cost of being wrong is a student who writes "my cousin vinny is my
 * favorite movie" losing the film to a placeholder inbound. The cost of the
 * other error is a cousin's name reaching a third-party model.
 */
export function titleIsTheWritersOwnRelation(
  text: string,
  start: number,
  end: number,
): boolean {
  const span = text.slice(start, end);
  if (!TITLE_LEADS_WITH_RELATION.test(span.toLowerCase())) return false;
  // Everything after the leading possessive: "Cousin Vinny" in the title,
  // "cousin Vinny" in the sentence. The relation word is the one that differs.
  return anyTokens(span).slice(1, 3).some(isLower);
}

/**
 * Whether the span alone proves the writer used capitals and skipped one.
 *
 * The document-level gate on {@link titleIsTheWritersOwnRelation} costs a leak on
 * the shortest documents. `marksProperNouns` needs two capitalised names
 * *somewhere else* to be true, and "My cousin Vinny came over that summer and
 * never left." has none — the only other capital is sentence-initial. So the
 * refusal switched off, the 1992 film kept the span, and the cousin's name
 * shipped. Measured, not supposed: adding one unrelated name ("the Alvarez
 * family") to the same sentence flips the document tell and the same cousin
 * masks correctly. A leak that depends on how much *else* the student wrote is a
 * leak.
 *
 * What this reads instead is confined to the span, so it needs no document:
 *
 *     My Cousin Vinny   -- every token capitalised; the film. Already excluded
 *                          by titleIsTheWritersOwnRelation.
 *     My cousin Vinny   -- the name carries a capital and the relation word
 *                          does not. MIXED: the writer uses capitals, and chose
 *                          not to put one on "cousin". A relative.
 *     my cousin vinny   -- nothing carries a capital. Not mixed, and the
 *                          document gate above applies in full.
 *
 * The trailing token is the test rather than "any token", because the leading
 * possessive is sentence-initial in every frame this shape occurs in, and a
 * sentence-initial capital is orthography, not evidence.
 */
export function relationLedTitleIsInternallyMixed(
  text: string,
  start: number,
  end: number,
): boolean {
  const tokens = anyTokens(text.slice(start, end));
  if (tokens.length < 2) return false;
  const last = tokens[tokens.length - 1]!;
  const initial = last.slice(0, 1);
  // Python's `[:1].isupper()`; the character is an ASCII letter by construction.
  const startsUpper = initial !== "" && initial === initial.toUpperCase();
  return startsUpper && tokens.slice(1, 3).some(isLower);
}

/** Words that say an essay is about literature or myth; mirrors Python's _LITERARY_CUES. */
export const LITERARY_CUES: ReadonlySet<string> = new Set([
  "myth", "myths", "mythology", "mythological", "gods", "goddess", "goddesses",
  "deity", "deities", "legend", "legends", "epic", "novel", "novels", "novella",
  "poem", "poems", "poet", "playwright", "author", "authors", "protagonist",
  "antagonist", "character", "characters", "narrator",
]);
const POSSESSIVE_ENDINGS = ["", "'s", "’s", "'", "’"] as const;
/** Each cue with its possessive too ("the poet's Thor"); a name's own possessive is no cue. */
const LITERARY_CUE_SPELLINGS: ReadonlySet<string> = new Set(
  [...LITERARY_CUES].flatMap((cue) => POSSESSIVE_ENDINGS.map((ending) => cue + ending)),
);
/** "god" counts in lower case only, possessive included. */
const GOD_SPELLINGS: ReadonlySet<string> = new Set(POSSESSIVE_ENDINGS.map((ending) => "god" + ending));
/** Everyday phrases that spell a cue word without being about literature. */
const NOT_A_LITERARY_CUE = new RegExp(
  `(?<![${LETTER}])(?:` +
    "oh,? my god|oh,? god|my god|thank god|thank the gods|god knows" +
    "|swear to god|for god'?s sake|god forbid|god bless" +
    "|(?:great|good|strong|bad|real|nice|such a|what a|of|in|out of) characters?" +
    "|(?:a|the|total|living|absolute|local) legend|legend (?:in|on|at|of our)" +
    "|(?:so|was|is|pretty|really|totally|super|kind of|kinda) epic" +
    "|epic (?:fail|win|day|time|night|game|moment|party)|novel idea" +
    `)(?![${LETTER}])`,
  "gi",
);
/** How many words may separate a bare literary name from its cue. */
export const DEFAULT_LITERARY_CUE_WINDOW = 4;

/** `window` as a count of words (any finite number, rounded), or `null` for the whole text. */
export function checkLiteraryCueWindow(window: number | null): number | null {
  if (window === null) return null;
  return roundSetting(
    "literaryCueWindow", window, 0, null, "a finite number that rounds to 0 or more, or null",
  );
}

/**
 * Which bare literary-tier names one document vouches for: the token also stands
 * inside a title or full name ("The Great Gatsby", "Jay Gatsby"), or a word from
 * LITERARY_CUES is within `window` words of one of its mentions (anywhere, when
 * `window` is `null`). "Yesterday Thor and I walked home" has neither, so it masks.
 * The text is read once and each name answered once. Mirrors Python's LiteraryEvidence.
 */
const LETTER_ONE = new RegExp(`[${LETTER}]`, "g");

/**
 * The writer's `text` as {@link LiteraryEvidence} reads it beside placeholders.
 *
 * Each letter inside a span (an identity, email or phone the structured pass
 * claimed) is overwritten in place, so the span keeps the words the writer wrote:
 * a placeholder can't move a name into or out of the cue window ("The myth of
 * Marguerite Delacroix-Whitfield and Thor" stays six words from the cue, not four),
 * but no word of it is a cue, a mention or part of a longer name.
 */
export function literaryReading(
  text: string,
  spans: ReadonlyArray<readonly [number, number, ...unknown[]]>,
): string {
  let out = "";
  let cursor = 0;
  for (const [start, end] of [...spans].sort((x, y) => x[0] - y[0] || x[1] - y[1])) {
    out += text.slice(cursor, start) + text.slice(start, end).replace(LETTER_ONE, "x");
    cursor = end;
  }
  return out + text.slice(cursor);
}

export class LiteraryEvidence {
  private readonly window: number | null;
  private readonly answers = new Map<string, boolean>();
  private readonly mentions = new Map<string, number[]>();
  private readonly cues: number[] = [];
  private words: (readonly [number, number])[] | undefined;

  constructor(
    private readonly text: string,
    private readonly tier: NotabilityTierOracle,
    window: number | null = DEFAULT_LITERARY_CUE_WINDOW,
  ) {
    this.window = checkLiteraryCueWindow(window);
  }

  vouchesFor(name: string): boolean {
    const key = withoutPossessive(name.toLowerCase());
    let answer = this.answers.get(key);
    if (answer === undefined) {
      answer = this.decide(key);
      this.answers.set(key, answer);
    }
    return answer;
  }

  private read(): (readonly [number, number])[] {
    // Blanked, not cut, so every offset still points into the writer's text.
    const text = this.text.replace(NOT_A_LITERARY_CUE, (m) => " ".repeat(m.length));
    const words: (readonly [number, number])[] = [];
    for (const match of text.matchAll(LITERARY_WORD)) {
      const word = match[0];
      const key = withoutPossessive(word.toLowerCase());
      const at = this.mentions.get(key);
      if (at === undefined) this.mentions.set(key, [words.length]);
      else at.push(words.length);
      // "god" counts only in lower case, so "God" in a church narrative is no cue.
      if (GOD_SPELLINGS.has(word) || LITERARY_CUE_SPELLINGS.has(word.toLowerCase())) this.cues.push(words.length);
      words.push([match.index, match.index + word.length]);
    }
    return words;
  }

  private decide(key: string): boolean {
    const words = (this.words ??= this.read());
    if (this.window === null && this.cues.length > 0) return true;
    return (this.mentions.get(key) ?? []).some(
      (i) => this.cueNear(i) || this.insideALongerName(i, words),
    );
  }

  private cueNear(i: number): boolean {
    if (this.window === null) return false;
    let lo = 0;
    let hi = this.cues.length;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (this.cues[mid]! < i - this.window) lo = mid + 1;
      else hi = mid;
    }
    return lo < this.cues.length && this.cues[lo]! <= i + this.window;
  }

  private insideALongerName(i: number, words: (readonly [number, number])[]): boolean {
    for (let lo = Math.max(0, i - 4); lo <= i; lo++) {
      for (let hi = Math.max(i, lo + 1); hi < Math.min(words.length, lo + 5); hi++) {
        const tier = this.tier(this.text.slice(words[lo]![0], words[hi]![1]));
        if (tier === "title" || tier === "full_name") return true;
      }
    }
    return false;
  }
}

/**
 * Words that put a person in the public record: what they made, did or are known
 * for, or where a student meets them. A `full_name`-tier notable keeps only with
 * one of these in its sentence (see {@link putsTheWriterBesideAnUncuedName}). Plain
 * ASCII, matched on the lower-cased sentence, so every port reads it alike.
 */
const PUBLIC_CUE = new RegExp(
  "(?<![a-z])(?:" +
    "(?:learned|learning|read|reading|heard|wrote|writing|report|reports|article" +
    "|essay|(?:research|school|term|history) +paper|documentary|movie|film|book|video)" +
    " +(?:about|on)" +
    "|according +to|once +said|famously|quoted?|quotes|known +for|author|novel" +
    "|poem|poet|history|historical|historian|president|king|queen|emperor|famous" +
    "|celebrity|documentary|movie|film|actor|actress|singer|songs?|album|rapper" +
    "|comedian|concert|diary" +
    "|nba|nfl|mlb|olympics?|championships?|scientist|invented|inventor|discovered" +
    "|theory|textbook|chapter|biography|speech|war|century|painting|painted|artist" +
    "|composer|civil +rights|senator|governor|congress|elected|election|news" +
    "|youtube|nobel|award|museum|statue|hero|legend|studied|studying" +
    ")(?![a-z])" +
    // A year dates the sentence to history: "broke the color line in 1947".
    "|(?<![0-9])(?:1[0-9]|20)[0-9]{2}s?(?![0-9])",
  "u",
);

/** The name read or cited as a source: "I read Toni Morrison the way...". Python's `\Z` is `$` without `m`. */
const READ_BEFORE = /(?<![a-z])(?:i|we|you) +(?:read|reread|quote|cite) +$/u;
/** An author named after the work: "we read Of Mice and Men by John Steinbeck". */
const READ_BY = /(?<![a-z])(?:read|reading|reread)(?![a-z])[^\n]* by +$/u;
/** One encounter is the public figure's mark: "I met Barack Obama once". */
const MET_BEFORE = /(?<![a-z])(?:met|meet|see|saw|seen) +$/u;
const MET_ONCE = /^ +(?:once|one +time|in +person)(?![a-z])/u;
const CITED_AS = /(?:^|,) *as +$/u;
const CITED_VERB =
  /^(?:'s)? +(?:argues|argued|writes|wrote|says|said|puts +it|notes|noted|explains|explained|observes|observed|claims|claimed)(?![a-z])/u;

/**
 * A school day or the family's own words for itself, which put the writer's life
 * in a sentence as surely as "I" does. Informal kin words only; school words that
 * public stories use too (bus, lunch counter, camp, class, coach, practice, gym,
 * grade) are left out.
 */
const WRITERS_LIFE = new RegExp(
  "(?<![a-z])(?:science +fair|spelling +bee|classmates?" +
    "|homeroom|recess|cafeteria|tryouts|field +trip|sleepover" +
    "|playground|locker|homework" +
    "|mom|moms|mommy|dad|dads|daddy|grandma|grandpa|granny|nana|abuela|abuelo" +
    "|uncle|aunt|auntie|cousin|cousins|stepmom|stepdad|stepbrother|stepsister)(?![a-z])",
  "u",
);

/** The lower-cased text of the name's sentence either side of it. */
function sentenceAround(text: string, start: number, end: number): [string, string] {
  const leftParts = text.slice(Math.max(0, start - RELATION_WINDOW), start).split(/[.!?\n]/);
  const left = leftParts[leftParts.length - 1]!.toLowerCase();
  const right = text.slice(end, end + RELATION_WINDOW).split(/[.!?\n]/)[0]!.toLowerCase();
  return [left, right];
}

/** Whether the name's own sentence, the name excluded, says it is a public one. */
export function hasPublicCue(text: string, start: number, end: number): boolean {
  const [left, right] = sentenceAround(text, start, end);
  if (PUBLIC_CUE.test(left) || PUBLIC_CUE.test(right)) return true;
  if (READ_BEFORE.test(left) || READ_BY.test(left)) return true;
  if (MET_BEFORE.test(left) && MET_ONCE.test(right)) return true;
  return CITED_AS.test(left) && CITED_VERB.test(right);
}

/**
 * Whether the name's sentence has the writer's life in it and no sign the name is
 * public. This is when a `full_name`-tier notable is masked: such a sentence is
 * about someone in the writer's life who shares a famous name.
 */
export function putsTheWriterBesideAnUncuedName(text: string, start: number, end: number): boolean {
  const [left, right] = sentenceAround(text, start, end);
  const sentence = left + " " + right;
  return (
    (anyTokens(sentence).some((token) => FIRST_PERSON.has(token)) || WRITERS_LIFE.test(sentence)) &&
    !hasPublicCue(text, start, end)
  );
}

/** The writer read or toured it: "My cousin and I read Austen", "we visited Jordan". */
const READ_OR_VISITED = new RegExp(
  "(?<![a-z])(?:i|we) +(?:(?:also|once|then|just|have|had) +)?" +
    "(?:read|reread|visited|toured)(?![a-z])",
  "u",
);

/**
 * A relative's settled praise of a famous person: "My dad says Lincoln was good."
 * Present "says" and a past "was" that ends the sentence: "said he was good today" is
 * about a child.
 */
const RELATIVE_SAYS = new RegExp(
  "(?<![a-z])(?:my|our) +(?:mom|mommy|dad|daddy|grandma|grandpa|granny|nana|abuela|abuelo" +
    "|uncle|aunt|auntie|cousin|stepmom|stepdad|stepbrother|stepsister)" +
    "(?: +always)? +(?:says|thinks|believes)(?: +that)? +$",
  "u",
);
const WAS_PRAISED = new RegExp(
  "^ +was +(?:(?:a|an|the|one +of +the|so|very|really) +)*" +
    "(?:(?:good|great|brave|wise|honest|important|famous|best|greatest)" +
    "(?: +(?:man|woman|person|people|presidents?|leaders?|writers?|scientist))?" +
    "|hero|genius|legend) *$",
  "u",
);

/** The words before a place that make it a place, not a person who shares its name. */
const WHERE_BEFORE = new RegExp(
  "(?<![a-z])(?:in|through|across" +
    "|(?:(?:mov|driv|com)(?:e|es|ing)|moved|drove|came|go|goes|going|went|fly|flies|flying" +
    "|flew|trips?|travel(?:s|ed|ing)?|back) +(?:to|from)" +
    "|(?:is|are|was|were|family|relatives) +from) +$",
  "u",
);

/** Whether the name's sentence is only a relative's praise: "My dad says X was good". */
export function isARelativesPraise(text: string, start: number, end: number): boolean {
  const [left, right] = sentenceAround(text, start, end);
  return RELATIVE_SAYS.test(left) && WAS_PRAISED.test(right);
}

/**
 * Whether a one-word famous name sits in a sentence about the writer's home or
 * school. "I" alone is not enough: "I admire Gandhi" is an essay about Gandhi.
 * A `place` must also be used as a person: "my cousin lives in Georgia" keeps.
 */
export function putsAShortNameInTheWritersLife(
  text: string, start: number, end: number, place = false,
): boolean {
  const [left, right] = sentenceAround(text, start, end);
  return (
    WRITERS_LIFE.test(left + " " + right) &&
    !READ_OR_VISITED.test(left) &&
    !READ_OR_VISITED.test(right) &&
    !(place && WHERE_BEFORE.test(left)) &&
    !hasPublicCue(text, start, end)
  );
}

/**
 * More first-person contact shapes around a name: a superlative "the funniest kid
 * I know is", "my buddy", "in my class,", "me and", "partners with" before it; "is
 * my", "lives two doors down", "lets me" after it. "X is my favorite/hero/idol/role
 * model/inspiration" is admiration, not contact, and stays out.
 */
const PEOPLE = "(?:person|people|kid|kids|friend|girl|boy|guy|player|student|teacher|man|woman|lady)";
const MORE_BEFORE = new RegExp(
  "(?:(?<![a-z])the +(?:[a-z]+est|most +[a-z]+|best|worst) +" + PEOPLE +
    " +(?:i +(?:know|knew|have +ever +met|ever +met)|in +my +[a-z]+|at +my +[a-z]+)" +
    " +(?:is|was) +" +
    "|(?<![a-z])(?:my|our) +(?:buddy|pal|bff|bestie|partner|teammate|lab +partner) +" +
    "|(?<![a-z])(?:in|from) +my +(?:class|grade|school|neighborhood|street|team|church),? +" +
    "|(?<![a-z])me +and +|(?<![a-z])partners? +with +)$",
  "u",
);
const MORE_AFTER = new RegExp(
  "^(?:'s)? +(?:is|was) +(?:my|our) +" +
    "(?!(?:all[ -]+time +)?(?:favou?rite|hero|idol|role +model|inspiration)(?![a-z]))" +
    "|^ +(?:is|was) +the +(?:[a-z]+est|best|worst|most +[a-z]+) +" + PEOPLE +
    " +(?:in|at|i)(?![a-z])" +
    "|^ +(?:lives|lived) +(?:next +door|down +the +street|across +the +street" +
    "|near +(?:me|us)|by +(?:me|us)|on +my +street|[a-z]+ +doors? +down)" +
    "|^ +(?:always +|sometimes +|never +)?(?:lets|let|lent|lends|gave|gives|drove" +
    "|drives|picked|picks|beat|beats) +(?:me|us)(?![a-z])",
  "u",
);

/** Whether a superlative, buddy, classmate or neighbour frame ties the name to the writer. */
export function moreContactFrames(before: string, after: string): boolean {
  return MORE_BEFORE.test(before) || MORE_AFTER.test(after);
}

/**
 * Whether a first-person relation is syntactically attached to this name.
 *
 * The strict sibling of {@link namesSomeoneInTheWritersLife}, and strict for a
 * measured reason. That function scans a window for any relation cue, which is
 * right for a bare surname the document itself established — but applied to the
 * title tier it refuses six of the seven curriculum characters it must keep,
 * because characters are *described by* their relations: Atticus Finch is a
 * father, Peter Parker lives with his aunt, Tom Sawyer talks his friends into
 * whitewashing a fence. A relation noun in the window is therefore no evidence
 * at all about a work title.
 *
 * Two things separate "My neighbor Alice Adams" from those. The relation is
 * **first-person** — the writer's own — and it is **attached** to the name,
 * either immediately before it or inside the appositive immediately after it.
 * Both are required. First person alone keeps "I read Harry Potter with my
 * little brother"; attachment alone keeps "Atticus Finch, a father who…".
 *
 * The error costs are asymmetric and that is what makes the rule affordable at
 * all: a title hit overridden wrongly over-redacts a book the student wrote
 * about, which the inbound placeholder absorbs; a title hit honoured wrongly
 * ships a classmate's name to a third-party model.
 */
export function namesSomeoneTheWriterKnows(
  text: string,
  start: number,
  end: number,
): boolean {
  const before = text.slice(Math.max(0, start - RELATION_WINDOW), start).toLowerCase();
  const after = text.slice(end, end + RELATION_WINDOW).toLowerCase();
  if (RELATION_ATTACHED_BEFORE.test(before)) return true;
  // `match`, not `search`: the reference anchors this one at the start of the
  // window, and the pattern's own `^` carries that.
  if (RELATION_ATTACHED_AFTER.test(after)) return true;
  if (writerMeets(before, after)) return true;
  if (COORDINATED_BEFORE.test(before) || COORDINATED_AFTER.test(after)) return true;
  if (moreContactFrames(before, after)) return true;
  // An identity frame outranks fame: the sentence says who this person is to the writer.
  if (PERSON_FIELD_BEFORE.test(before)) return true;
  if (NAMED_AS_BEFORE.test(before) && putsTheWriterBesideAnUncuedName(text, start, end)) return true;
  // The relation expressed as distance — "Alice Adams, who lives two doors down
  // from us". Same attachment requirement (the clause is the appositive that
  // follows the name), plus a first-person pronoun, because "two doors down" on
  // its own says nothing about whose street it is.
  if (after.trimStart().startsWith(",")) {
    const clause = firstClause(after);
    if (
      PROXIMITY_CUES.some((cue) => clause.includes(cue)) &&
      anyTokens(clause).some((token) => FIRST_PERSON.has(token))
    ) {
      return true;
    }
  }
  return false;
}

/**
 * Answers "is this a public figure, or otherwise topical?" — `true` means keep.
 *
 * Injected rather than hardcoded so the inbound pass (recall-biased) and the
 * outbound pass (precision-biased) can supply different oracles, and so the
 * offline gazetteer stays a dependency rather than a hard import.
 */
export type NotabilityOracle = (name: string) => boolean;

/**
 * Answers "*which kind* of public thing is this?", returning the gazetteer's tier
 * name. Strictly richer than {@link NotabilityOracle}, and needed only where
 * "keep" is too coarse an answer: surname corroboration must fire on a human's
 * full name and on nothing else. The boolean oracle cannot express that, and the
 * consequence was measured rather than imagined — "Pintos are from America" let a
 * kept *place* establish "america" as a surname, and the same mechanism would
 * have let "Lake Powell" license a classmate's bare "Powell".
 */
export type NotabilityTierOracle = (name: string) => string;

/**
 * The tier a candidate must resolve to before it may establish a surname.
 *
 * A place, a landmark, a work title and an already-bare iconic surname are all
 * excluded: none of them is a person written first-name-then-surname, so none
 * carries evidence about what a bare surname in the same document means.
 *
 * Pinned against `corroboration.tier` in `conformance/primitives.json`, because a
 * port that compared against some other string would corroborate nothing and
 * still pass every other case — a corroboration that never fires is invisible in
 * output the span was going to be masked in anyway.
 */
export const CORROBORATING_TIER = "full_name";

/** `PARTICLES` as a set, for the membership tests the surname folding does. */
const PARTICLE_SET: ReadonlySet<string> = new Set(PARTICLES);

/** Landmark words over 900 people bear as a surname (2010 census); "Library" is not one. */
export const SURNAME_LANDMARKS: ReadonlySet<string> = new Set([
  "park", "wall", "lake", "temple", "castle", "falls", "arena", "bridge",
  "valley", "tower", "trail", "mountain", "island", "river", "sea",
]);
/**
 * Stop-listed words over 3,000 people bear as a surname (2010 census), read as the
 * surname right after a first name ("Emma Young") or a title ("Mr. Long").
 */
export const EVERYDAY_SURNAMES: ReadonlySet<string> = new Set([
  "young", "long", "short", "small", "best", "good", "low", "hard", "true", "back",
  "read", "call", "parent", "friend", "person", "weeks", "million", "look",
]);
/** The same, for words that as often end a place, a date or a nationality ("Lincoln High"). */
export const EVERYDAY_PLACE_SURNAMES: ReadonlySet<string> = new Set([
  "day", "may", "house", "high", "way", "place", "french", "english",
  "irish", "march", "june", "august",
]);
/** The same, for small words: a surname only after a listed first name or a title. */
export const SMALL_WORD_SURNAMES: ReadonlySet<string> = new Set([
  "do", "he", "her", "to", "see", "an", "so", "will", "still", "more", "just",
]);
/** Right before a place and hardly ever before a person: "talked to" and "yelled at" take a person, so "to" and "at" need a verb. */
const LANDMARK_PLACE_BEFORE = rx(
  `(?<![${LETTER}'’-])(?:the|an?|every|each|another|any|local|nearby|nearest|in|inside|across|explor(?:e|es|ed|ing)|(?:go|goes|going|went|gone|drive|drives|drove|driving|trips?|hik(?:e|es|ed|ing)|bik(?:e|es|ed|ing)|travel(?:s|ed|led|ing|ling)?)\\s+to|(?:camp(?:s|ed|ing)?|fish(?:ed|ing)?|swim(?:s|ming)?|swam|hik(?:e|es|ed|ing)|picnic(?:s|ked|king)?|vacation(?:s|ed|ing)?|part(?:y|ies)|day|weekend)\\s+(?:at|on|by|near)|walk(?:s|ed|ing)?\\s+(?:around|along)|(?:lives?|lived|living|house|home|school|town)(?:\\s+(?:is|was))?\\s+(?:near|around|by|along))\\s+$`,
  "i",
);
/** Right after a place: "was crowded", "is my favorite place", but not "is a park ranger". */
const LANDMARK_PLACE_AFTER = rx(
  `\\s+(?:is|was)\\s+(?:(?:so|very|really|too)\\s+)?(?:crowded|closed|(?:an?|the|my|our|one\\s+of\\s+(?:the|my|our))\\s+(?:(?!(?:from|at|by|near|in|on|with|of|who|that)\\s)[${LOWER}]+\\s+){0,3}(?:places?|parks?|lakes?|rivers?|bridges?|falls|waterfalls?|mountains?|islands?|valleys?|trails?|towers?|castles?|spots?))(?![${LETTER}'’-])(?!\\s+(?!(?:in|on|near|by|at|to|for|with|because|where|that|which|and|but|or|of|when|if|since|so|ever|around|from|I|we|you)(?![${LETTER}'’-]))[${LETTER}])`,
  "iy",
);
/** Words that only a person fits, for a first name no list knows ("Minjun Park"). */
const LANDMARK_PERSON_BEFORE = rx(
  `(?<![${LETTER}'’-])(?:asked|told|texted|invited|thanked|hugged|(?:talk(?:s|ed|ing)?|spoke|speak(?:s|ing)?)\\s+(?:to|with)|(?:believed?|believes|faith|trust|confidence)\\s+in|(?:ran|run|running|bump(?:s|ed|ing)?)\\s+into|(?:partner|teammate|classmate|roommate|friend|buddy|neighbou?r|cousin|brother|sister|teacher|coach)s?(?:\\s+(?:is|was|are|were|named|called))?)\\s+$`,
  "i",
);
/** The same, right after the name. */
const LANDMARK_PERSON_AFTER = rx(
  `\\s+(?:told|tells|asked|asks|replied|laughed|smiled|cried|yelled|shouted|whispered|texted|hugged)(?![${LETTER}'’-])`,
  "iy",
);
/** Before a name that is not who acts: "the sign at Memorial Park told us". */
const LANDMARK_OBJECT_BEFORE = rx(
  `(?<![${LETTER}'’-])(?:at|in|on|of|near|by|from|to|around|along|into|through|inside|across|the|visit(?:s|ed|ing)?)\\s+$`,
  "i",
);
/** After a place that only describes the next word: "Memorial Park rangers". */
const LANDMARK_STAFF_AFTER = rx(
  `\\s+(?:staff|rangers?|workers?|officials|employees|visitors|regulars|security|police)(?![${LETTER}'’-])`,
  "iy",
);
/** How far before a name the frames above read, in characters. */
const LANDMARK_BEFORE_REACH = 40;

/** Whether the words around this mention say it is a place, and it owns nothing. */
function inAPlaceFrame(text: string, c: Candidate): boolean {
  const next = text.slice(c.end, c.end + 2);
  if (/['’]s$/.test(c.text) || next === "'s" || next === "’s") return false;
  if (LANDMARK_PLACE_BEFORE.test(text.slice(Math.max(0, c.start - LANDMARK_BEFORE_REACH), c.start))) return true;
  LANDMARK_PLACE_AFTER.lastIndex = c.end;
  return LANDMARK_PLACE_AFTER.test(text);
}

/** Whether the words around this mention fit only a person. */
function inAPersonFrame(text: string, c: Candidate): boolean {
  LANDMARK_STAFF_AFTER.lastIndex = c.end;
  if (LANDMARK_STAFF_AFTER.test(text)) return false;
  const before = text.slice(Math.max(0, c.start - LANDMARK_BEFORE_REACH), c.start);
  LANDMARK_PERSON_AFTER.lastIndex = c.end;
  return LANDMARK_PERSON_BEFORE.test(before) ||
    (LANDMARK_PERSON_AFTER.test(text) && !LANDMARK_OBJECT_BEFORE.test(before));
}

/**
 * `c`, or only its head where its last word is no surname: "Lincoln High", "China
 * August". `keeps` says which names stay readable on their own.
 */
export function withoutAnEverydayEnding(
  text: string,
  c: Candidate,
  keeps: (name: string) => boolean,
  givenName?: GivenNameOracle,
  settlement?: SettlementOracle,
): Candidate {
  const cut = c.text.lastIndexOf(" ");
  const last = c.text.slice(cut + 1);
  if (cut <= 0 || !isAnEverydaySurname(last) || keeps(c.text)) return c;
  const head = c.text.slice(0, cut);
  const words = surnameTokens(head);
  if ((activeLists()?.honorificSet ?? HONORIFIC_SET).has(words[0]!)) return c;
  if (!keeps(head) && settlement?.(head) !== true) return c;
  if (
    inAPersonFrame(text, c) ||
    (EVERYDAY_SURNAMES.has(fold(last)) && givenName?.(words.at(-1)!) === true)
  ) {
    return c;
  }
  return { text: head, start: c.start, end: c.start + head.length, kind: classify(splitWs(head), settlement) };
}

/** Whether a landmark-shaped `name` ("Priya Park", "Mr. Lake") is a person here. */
export function landmarkShapedPerson(
  text: string,
  name: string,
  mentions: readonly Candidate[],
  givenName?: GivenNameOracle,
  known?: NotabilityOracle,
): boolean {
  const words = surnameTokens(name);
  if (words.length < 2 || !SURNAME_LANDMARKS.has(words.at(-1)!)) return false;
  const listed = activeLists()?.wordsBeforeALandmark ?? BUNDLED_WORDS_BEFORE_A_LANDMARK;
  const heads = words.slice(0, -1);
  if ((activeLists()?.honorificSet ?? HONORIFIC_SET).has(words[0]!)) {
    // "Chief Mountain", "Sister Falls": some titles name places too.
    return !listed.has(heads.at(-1)!) || !mentions.some((c) => inAPlaceFrame(text, c));
  }
  if (mentions.some((c) => inAPersonFrame(text, c))) return true;
  if (givenName === undefined || listed.has(heads.at(-1)!)) return false;
  // "Yosemite Park": a first word that is famous, a town or an ordinary word names the place.
  if (
    !heads.every((w) => [...w].length === 1 || givenName(w)) &&
    heads.some((w) => isACommonLowerCaseWord(w) || isStop(w) || known?.(w) === true)
  ) {
    return false;
  }
  return !mentions.some((c) => inAPlaceFrame(text, c));
}

/**
 * Lower-cased tokens of `name` with the possessive tail removed.
 *
 * "Wright’s" and "Wright" must fold together or corroboration reaches the citation
 * form of the name and not the one literary analysis actually writes — on the
 * un-scrubbed corpus the possessive was 10 of the 27 masked "Wright" spans, so
 * this is most of the effect rather than an edge case.
 */
export function surnameTokens(name: string): string[] {
  const folded = name.replace(CURLY_APOSTROPHE, "'").toLowerCase();
  const out: string[] = [];
  for (const raw of splitWs(folded)) {
    let token = strip(raw, ".,;:!?'\"");
    if (token.endsWith("'s") && token.length > 3) token = token.slice(0, -2);
    if (token) out.push(token);
  }
  return out;
}

/**
 * `name` as a corroboration key, or `null` if it is not a bare form.
 *
 * A bare surname is one token, or a particle-led run ("van Gogh", "de Beauvoir")
 * where every token but the last is a particle. Anything else — "Coach Wright",
 * "Priya Wright" — is a *different* candidate that happens to share a surname, and
 * must not be reached by another name's corroboration.
 */
export function bareSurnameKey(name: string): string | null {
  const tokens = surnameTokens(name);
  if (tokens.length === 0) return null;
  if (tokens.length === 1) return tokens[0]!;
  if (tokens.length <= 3 && tokens.slice(0, -1).every((t) => PARTICLE_SET.has(t))) {
    return tokens.join(" ");
  }
  return null;
}

/**
 * The bare surface forms a writer may substitute for `name` later on.
 *
 * `"Richard Wright"` yields `["wright"]`; `"Vincent van Gogh"` yields
 * `["gogh", "van gogh"]`. The bare *first* name is never a form, for the same
 * reason the builder refuses to emit one: a first name is the commonest private
 * surface form in student prose, and corroborating it would make one notable full
 * name keep every "Terrence" in the document.
 *
 * Returns `[]` for a single-token name — a mononym corroborates nothing, because
 * it is already the bare form.
 */
export function surnameForms(name: string): string[] {
  const tokens = surnameTokens(name);
  if (tokens.length < 2) return [];
  const forms = [tokens[tokens.length - 1]!];
  if (PARTICLE_SET.has(tokens[tokens.length - 2]!)) {
    forms.push(tokens.slice(-2).join(" "));
    if (tokens.length >= 3 && PARTICLE_SET.has(tokens[tokens.length - 3]!)) {
      forms.push(tokens.slice(-3).join(" "));
    }
  }
  return forms;
}

/**
 * Whether `name` may establish a surname, given the two oracle shapes a caller
 * might have. Factored out because {@link corroboratedSurnames} and
 * {@link establishedNameTokens} apply the identical three-way test and the two
 * drifting apart is a silent asymmetry between the inbound and outbound paths.
 */
function establishes(
  name: string,
  notable: NotabilityOracle,
  loweredKeep: ReadonlySet<string>,
  tier?: NotabilityTierOracle,
): boolean {
  // A name the assignment prompt supplied. Topical by construction, and the
  // prompt naming "Richard Wright" is the same evidence as the essay naming him —
  // arguably better, since it is not the student's writing.
  if (loweredKeep.has(name.toLowerCase())) return true;
  if (tier !== undefined) return tier(name) === CORROBORATING_TIER;
  return notable(name) && !isPublicLandmark(name);
}

/**
 * Surnames this document has already established belong to a public figure.
 *
 * The observation is narrow and it is free: if a document writes "Richard Wright"
 * somewhere, and the gazetteer keeps "Richard Wright", then a bare "Wright"
 * elsewhere in *that document* is that person. Literary-analysis convention makes
 * this the dominant shape of the problem — a student names the author once and
 * writes the surname for the rest of the essay. On the 27 un-scrubbed student
 * essays the shipped arm masked "Wright" or "Wright's" 27 times in a single
 * document that also contained "Richard Wright's".
 *
 * What it deliberately cannot do: corroborate from a name the gazetteer does
 * *not* keep. A student's own "Terrence Okonkwo" establishes nothing, so bare
 * "Okonkwo" still redacts.
 *
 * @param tier - Restricts corroboration to human full names, see
 *   {@link CORROBORATING_TIER}. Strongly recommended: without it a kept *place*
 *   can license a surname, which is a measured defect and not a hypothetical one.
 *   Absent, landmark-shaped names are excluded as a partial substitute and the
 *   rest of the place tier is not.
 */
export function corroboratedSurnames(
  candidates: readonly Candidate[],
  notable: NotabilityOracle,
  keep: ReadonlySet<string> = new Set(),
  tier?: NotabilityTierOracle,
  refuse?: (candidate: Candidate) => boolean,
): Set<string> {
  const loweredKeep = new Set([...keep].map((k) => k.toLowerCase()));
  const out = new Set<string>();
  for (const candidate of candidates) {
    const name = candidate.text;
    if (splitWs(name).length < 2) continue;
    if (!establishes(name, notable, loweredKeep, tier)) continue;
    // `notable` and `refuse` too: a full name the fame dial or a namesake sentence
    // masks must not vouch for its bare surname elsewhere. A kept name is exempt.
    if (
      tier !== undefined &&
      !loweredKeep.has(name.toLowerCase()) &&
      (!notable(name) || (refuse !== undefined && refuse(candidate)))
    ) continue;
    for (const form of surnameForms(name)) out.add(form);
  }
  return out;
}

/**
 * Every bare token of every notable full name `text` establishes.
 *
 * `"Narciso Rodriguez's memoir"` yields `{"narciso", "rodriguez"}`. The **first**
 * name is included, which is exactly what {@link surnameForms} refuses to do, so
 * the difference has to be justified rather than assumed.
 *
 * {@link surnameForms} is for the INBOUND pass, over prose a student wrote, where
 * a bare first name is the commonest private surface form there is. That argument
 * does not survive the trip to the outbound pass, and the reason is structural
 * rather than a judgement call: **outbound text was generated from
 * already-redacted input.** A classmate named Narciso was masked on the way in, so
 * the model never saw the token and cannot have written it back. The only
 * "Narciso" that can appear in feedback about this essay is the one the essay kept.
 *
 * That is conditional on the pipeline shape — inbound first, outbound over text
 * derived only from the inbound result. A host that redacts outbound text from
 * some *other* source must not feed it this set.
 *
 * Only multi-token names contribute. A mononym is already the bare form and
 * establishes nothing new.
 */
export function establishedNameTokens(
  text: string,
  notable: NotabilityOracle,
  keep: ReadonlySet<string> = new Set(),
  tier?: NotabilityTierOracle,
): Set<string> {
  const loweredKeep = new Set([...keep].map((k) => k.toLowerCase()));
  const out = new Set<string>();
  for (const candidate of findCandidates(text)) {
    const name = candidate.text;
    if (splitWs(name).length < 2) continue;
    if (!establishes(name, notable, loweredKeep, tier)) continue;
    for (const token of surnameTokens(name)) {
      if (token.length > 1 && !PARTICLE_SET.has(token)) out.add(token);
    }
  }
  return out;
}

/**
 * Names written in lowercase, seeded on the gazetteer's given-name tier.
 *
 * A given-name hit says "a person is being named", which inbound means redact. But
 * a hit on its own is not enough to fire on, and this is the whole design problem:
 * plenty of common given names are also ordinary English words — hope, grace,
 * mark, rose, art, may — so a single lowercase hit in prose is indistinguishable
 * from prose. Firing on one token would put the given-name tier's 10,469 entries
 * directly into the over-firing number.
 *
 * So a span has to reach a second adjacent token that is not stoplisted, which is
 * the given-name-plus-surname shape ("terrence okonkwo"), with one exception. In a
 * document with no capitalisation signal (`corroborate` is `undefined`) a lone token
 * stands when English does not write it lower case: it is in neither
 * `common_lower_case_words` nor the measured `name_words_written_lower_case`
 * ("grace", "mark", "rose"), and it is not a month. "help from elias" masks; "i had
 * hope that day" still emits nothing. A possessive seed ("sherry's") is always lone,
 * masked without its suffix.
 *
 * Adjacency is strict: only whitespace may sit between two tokens of one span.
 * "terrence, my cousin" therefore stops at the comma and drops to one token. The
 * span reaches exactly one token past the seed — a surname — and a third only
 * across a name particle ("maria de cruz"). Reaching two ordinary tokens masks
 * "terrence okonkwo showed" out of "then terrence okonkwo showed up", because the
 * stoplist is a few hundred words and English is not.
 *
 * A seed sitting directly after a determiner is dropped: see {@link DETERMINERS}.
 * That is where most of the remaining over-firing lives, and it is structural
 * rather than a word list.
 *
 * @param corroborate - How {@link capitalisationHabit} participates without being
 *   a kill switch. In a document that marks its proper nouns with capitals a
 *   lowercase token is weak evidence, so the seed must additionally appear
 *   *capitalised mid-sentence somewhere in the same document* — the writer's own
 *   testimony that this particular word is a name they sometimes slip on. Passing
 *   `undefined` means the document supplies no capitalisation signal, and the seed
 *   stands on the given-name tier alone.
 */
export function findLowercaseCandidates(
  text: string,
  isGiven: GivenNameOracle,
  protectedSpan: (start: number, end: number) => boolean,
  corroborate?: ReadonlySet<string>,
  settlement?: SettlementOracle,
  phonetic: ReadonlySet<string> = new Set(),
): Candidate[] {
  const tokens = lowerTokens(text);
  const out: Candidate[] = [];
  let index = 0;
  while (index < tokens.length) {
    const [word, start] = tokens[index]!;
    // A possessive seed ("sherry's little brother") is its own whole span.
    const base = withoutPossessive(word);
    const possessive = base !== word;
    // A phonetic spelling may not SEED a span ("sai ai smel"), but may still be
    // the token a real seed reaches ("jeni sai") — see the reference.
    if (isStop(word) || phonetic.has(word) || !isGiven(base)) {
      index += 1;
      continue;
    }
    if (index > 0 && DETERMINERS.has(tokens[index - 1]![0])) {
      // Only a directly-adjacent determiner counts. "the day terrence arrived"
      // must stay reachable, and punctuation between the two means they are not
      // one noun phrase.
      const preceding = text.slice(tokens[index - 1]![2], start);
      if (preceding !== "" && blankWs(preceding)) {
        index += 1;
        continue;
      }
    }
    // A contraction cut by an odd apostrophe ("don\x92t", "don'{username_1}") is no name.
    const tail = text.slice(tokens[index]![2], tokens[index]![2] + 2);
    if (("'\u2019".includes(word.slice(-1)) && tail !== "" && !pyIsSpace(tail[0]!)
        && !LONE_NAME_FOLLOWERS.has(tail[0]!))
      || ((tail[0] === "\x92" || tail[0] === "`") && /^\p{L}$/u.test(tail.slice(1, 2)))) {
      index += 1;
      continue;
    }
    // A word straight after a subject pronoun is its verb ("i love music"), not a name.
    if (index > 0 && SUBJECT_PRONOUNS.has(tokens[index - 1]![0])) {
      const between = text.slice(tokens[index - 1]![2], start);
      if (between !== "" && blankWs(between)) {
        index += 1;
        continue;
      }
    }
    let reach = index;
    while (!possessive && reach + 1 < tokens.length) {
      if (reach > index && !PARTICLE_SET.has(tokens[reach]![0])) break;
      const [nextWord, nextStart] = tokens[reach + 1]!;
      const gap = text.slice(tokens[reach]![2], nextStart);
      if (gap === "" || !blankWs(gap) || nextWord.length < 2 || isStop(nextWord)) {
        break;
      }
      reach += 1;
    }
    // A span may not end on a particle: "maria de," is the name plus a fragment of
    // the next clause, and masking the fragment is a visible defect on the
    // outbound path.
    while (reach > index && PARTICLE_SET.has(tokens[reach]![0])) reach -= 1;
    const spanEnd = possessive ? start + base.length : tokens[reach]![2];
    // A lone given name ("help from elias") stands only where the document gives
    // no capitalisation signal and English does not write the word lowercase.
    const folded = fold(base);
    const after = text.slice(spanEnd, spanEnd + 1);
    const lone = reach === index && corroborate === undefined && [...folded].length >= 3 &&
      !COMMON_LOWER_CASE.has(folded) && !NAME_WORDS_LOWER_CASE.has(folded) &&
      !MONTHS.has(folded) && !PLACE_LEXICON_WORDS.has(folded) &&
      (after === "" || pyIsSpace(after) || LONE_NAME_FOLLOWERS.has(after) || possessive) &&
      !(index > 0 && PLACE_PREFIXES_LC.has(fold(tokens[index - 1]![0])));
    if ((reach - index + 1 < LOWERCASE_MIN_TOKENS && !lone) || protectedSpan(start, spanEnd)) {
      index += 1;
      continue;
    }
    // Corroboration is asked of the WHOLE span, not of its first token, and it is
    // asked here rather than before `reach` is known because the span's extent is
    // what decides which tokens may vouch for it.
    //
    // Checking only the given name is what leaked "terrence okonkwo" out of a
    // persuade-20 carrier essay. That document is INCONSISTENT, so this route runs
    // with corroboration required; it capitalises "Okonkwo" mid-sentence and never
    // writes "Terrence" at all, so the one token consulted was the one the writer
    // happened not to capitalise — while the surname of the same person sat in the
    // same document as exactly the evidence being asked for. {@link corroborated}
    // already settled this question the other way ("ANY token counts, not just the
    // first"); this channel simply never adopted it.
    if (corroborate !== undefined) {
      let vouched = false;
      for (let i = index; i <= reach; i += 1) {
        if (corroborate.has(strip(tokens[i]![0], "'’"))) {
          vouched = true;
          break;
        }
      }
      if (!vouched) {
        index += 1;
        continue;
      }
    }
    const joined = text.slice(start, spanEnd);
    out.push({
      text: joined,
      start,
      end: spanEnd,
      kind: classify(splitWs(joined), settlement),
    });
    index = reach + 1;
  }
  return out;
}

/**
 * A title abbreviation and the word it introduces, the title in any case. With a
 * period every title in the set counts; without one only `mr` and `mrs`, because
 * a bare `ms` or `dr` is as often "ms paint" or "dr" for drive.
 */
const TITLED_WORD_RE = new RegExp(
  `\\b(?:(?:mrs|mr|ms|dr|prof)\\.[ \\t]+|(?:mrs|mr)[ \\t]+)` +
    `([${LETTER}][${LETTER}'’]*(?:-[${LETTER}][${LETTER}'’]*)*)`,
  "gi",
);

/**
 * A surname written in lowercase behind a title: "mr. kowalski". The lowercase
 * route seeds on the given-name tier, so a surname alone never reaches it, and
 * the capitalised route needs the capital the writer left off. A title is the one
 * place the word after it is a name whatever its case, so the span is the title
 * and that one word. A stop word or a single letter after the title is skipped,
 * unless many people bear it as a surname ("mr. long").
 */
export function findTitledLowercaseCandidates(
  text: string,
  isProtected: (start: number, end: number) => boolean,
  settlement?: SettlementOracle,
): Candidate[] {
  const out: Candidate[] = [];
  for (const match of text.matchAll(TITLED_WORD_RE)) {
    const word = match[1]!;
    const start = match.index!;
    const end = start + match[0].length;
    const lowered = word.toLowerCase();
    const everyday =
      (EVERYDAY_SURNAMES.has(fold(lowered)) || EVERYDAY_PLACE_SURNAMES.has(fold(lowered))) &&
      !titlesANoun(splitWs(match[0])[0]!, text.slice(Math.max(0, start - 40), start));
    if (word.length < 2 || (isStop(lowered) && !everyday) || isProtected(start, end)) {
      continue;
    }
    out.push({
      text: match[0],
      start,
      end,
      kind: classify(splitWs(match[0]), settlement),
    });
  }
  return out;
}

/** A kin word used as a title right before a lowercase name: "grandma yochana kalita". */
const KIN_TITLE_BEFORE = rx(
  "(?<![a-z'’])(?:grandma|grandpa|granny|nana|abuela|abuelo|aunt|auntie|uncle|cousin" +
    "|t[ií]o|t[ií]a|primo|prima)\\s+$",
  "u",
);

/** Words that follow a verb, not a name: "my cousin goes to", "my dad complains about". */
const AFTER_A_VERB: ReadonlySet<string> = new Set(
  `to the a an my his her their our your with on in at about it me him them us up out
  home that this for from into so too back over`.split(/\s+/),
);

/** Games, apps and devices a contact frame points at as if they were friends ("me and fortnite"). */
const NOT_A_PERSON: ReadonlySet<string> = new Set(
  `fortnite minecraft roblox youtube tiktok instagram snapchat facebook netflix xbox
  playstation nintendo google iphone ipad discord twitter spotify`.split(/\s+/),
);

/**
 * Lowercase-only frames around a peer's name, which a capital makes unnecessary on cased
 * text: the speaker of a line of dialogue before it; the writer coordinated with or told
 * by the name after it.
 */
const LOWERCASE_PEER_BEFORE = /["\u201d]\s*(?:yelled|said|asked|shouted|screamed|whispered|replied|called)\s+(?![\s\S])/u;
const LOWERCASE_PEER_AFTER = /^ +(?:and +(?:i|me)|(?:told|tells|texted|showed) +(?:me|us))(?![a-z])/u;
/** Those hold only where a clause's subject (or "with"'s object) goes: "summer and i" after "i love" is a season. */
const SUBJECT_OR_COMPANION_SLOT = new RegExp(
  "(?:^|[.!?\\n]\\s*|,\\s+|(?<![a-z])with\\s+" +
    "|(?<![a-z])(?:yesterday|today|tonight|then|last +(?:week|night|year|summer)|one +day" +
    "|after +school)\\s+)(?![\\s\\S])",
  "u",
);
/** "do you know x?": asked about by name, so a person. */
const ASKED_ABOUT_BEFORE = /(?<![a-z])(?:do|did) +you +(?:know|remember|like) +(?![\s\S])/u;

/** A letter or note's salutation: "dear luis,", "hi charan!". The word after is who it is to. */
const VOCATIVE_BEFORE = rx("(?:^|[\\n.!?:]\\s*)(?:dear|hi|hey|hello)\\s+(?![\\s\\S])", "u");
const NOT_ADDRESSED: ReadonlySet<string> = new Set([
  "sir", "madam", "diary", "reader", "readers", "everyone", "everybody", "all", "guys", "friend",
  "friends", "mom", "dad", "teacher", "principal", "team", "class", "world", "there", "future",
  "self", "parents", "editor", "editors", "journalist", "company", "legislator", "senator",
  "governor", "mayor", "superintendent", "board", "council", "committee", "community",
  "citizens", "people", "residents", "students", "staff", "family", "librarian", "librarians",
  "officials", "state", "local", "mr", "mrs", "ms",
]);
/** A letter's addressee that is a publication, not a person: "dear newspaper,", "dear newstimes,". */
const PUBLICATION = /news|papers?(?![\s\S])|times(?![\s\S])|journal/u;
/** A kin noun of the writer's right before a name, no comma: "my sister zheng is", "my mom (aachal) works". */
const KIN_BEFORE_LC = rx(
  "(?<![a-z])(?:my|our)\\s+(?:(?:little|big|older|younger|baby|twin|step|half|best)\\s+)?" +
    "(?:sister|brother|sis|bro|mom|mother|mum|mama|dad|father|papa|cousin|aunt|auntie|uncle" +
    "|grandma|grandpa|granny|stepmom|stepdad|stepsister|stepbrother|son|daughter|niece|nephew" +
    "|friend|bff|neighbor|neighbour)\\s+(\\(\\s*)?(?![\\s\\S])",
  "u",
);
/** What a kin's missing 's leaves before a verb: "my mom face could", "my dad car was". */
const POSSESSED_NOUN: ReadonlySet<string> = new Set([
  "face", "car", "truck", "house", "home", "room", "phone", "job", "work", "birthday", "hair",
  "voice", "eyes", "hand", "hands", "dog", "cat", "friend", "friends", "boss", "boyfriend",
  "girlfriend", "wife", "husband", "side", "family", "name", "cooking", "food", "office",
  "computer", "laptop", "garden", "yard", "bike", "favorite", "idea", "rule", "rules",
]);
/** What a name's own clause goes on with: an auxiliary or a past tense, never an object. */
const AFTER_A_NAME: ReadonlySet<string> = new Set([
  "is", "was", "has", "had", "will", "would", "can", "could", "does", "did", "isn't", "wasn't",
  "doesn't", "didn't", "can't", "won't", "always", "never", "just", "also", "still",
  "ate", "went", "came", "made", "took", "got", "gave", "saw", "ran", "said", "told", "left",
  "fell", "broke", "drove", "rode", "won", "lost", "sang", "threw", "wrote", "bought", "brought",
  "caught", "taught", "found", "kept", "slept", "sat", "stood", "built", "felt", "heard", "held",
  "knew", "met", "paid", "sent", "thought", "wore", "hid", "fought", "flew", "grew", "drew",
  "became", "began", "forgot", "works", "lives", "likes", "loves", "says", "wants", "gets",
  "goes",
]);
/** A relation or a peer's role, then the verb that names them: "my partner for the science fair was x". */
const PREDICATE_NAMES_BEFORE = rx(
  "(?:(?<![a-z])(?:my|our)\\s+(?:[a-z'’-]+\\s+){0,2}" +
    "(?:partner|friend|bff|buddy|teammate|classmate|neighbor|neighbour|crush|cousin|tutor|coach" +
    "|lab\\s+partner|seat\\s+partner|best\\s+friend)" +
    "(?:\\s+(?:for|in|on|at|from)\\s+(?:[a-z'’-]+\\s+){0,3}?[a-z'’-]+)?" +
    "|(?:person|kid|student|one|girl|boy|guy|player)\\s+(?:in|on|at)\\s+(?:my|our)\\s+" +
    "(?:class|grade|school|team|bus|street))" +
    "\\s+(?:is|was|will\\s+be)\\s+(?:probably\\s+|definitely\\s+|still\\s+|now\\s+)?(?![\\s\\S])",
  "u",
);
const AUXILIARIES: ReadonlySet<string> = new Set([
  "is", "was", "has", "had", "will", "would", "can", "could", "does", "did",
]);
/** Who the writer or a peer plays against: "nobody can beat nelson at four square". */
const OPPONENT_BEFORE = rx(
  "(?<![a-z])(?:beat|beats|versus|vs\\.?" +
    "|(?:play|plays|played|playing|race|raced|racing|wrestled|competed|went\\s+up)\\s+against)\\s+(?![\\s\\S])",
  "u",
);
const NOT_A_PREDICATE_NAME: ReadonlySet<string> = new Set(["hilarious", "bossy", "rich", "absent", "gone", "home"]);
/** Two people who are the same kind of thing: "team captains were x and jaylen". */
const ROLE_PAIR_BEFORE = rx(
  "(?<![a-z])(?:captains|partners|winners|leaders|teammates|twins|finalists)" +
    "\\s+(?:were|are)\\s+(?![\\s\\S])",
  "u",
);
/**
 * A form's or list's label right before a name, or an earlier entry of its list: "parent/guardian:
 * irena netto", "group members: rosa; dana; me".
 */
const LABEL_BEFORE_LC = rx(
  "(?:^|[\\n.!?][ \\t]*)(?:[a-z'’]+[ /]+){0,3}?" +
    "(?:name|guardian|parent|members?|partners?|contact|teammates?)[ \\t]*:(?:[^\\n:]*[;,])?[ \\t]*(?![\\s\\S])",
  "u",
);
/** Who the writer or peers call or choose by name: "the new kid is called x", "we elected x (". */
const CALLED_BEFORE = rx("(?<![a-z])(?:is|was|'s|’s|are|were)\\s+(?:called|named)\\s+(?![\\s\\S])", "u");
/**
 * Only a person is called by a name here: "the new kid is called x", "my cousin is named x", "she is
 * called x". A definition ("this is called sexting") or a pet stays.
 */
const CALLED_PERSON = rx(
  "(?<![a-z])(?:(?:he|she)|(?:the|a|my|our|this|that|his|her|their)\\s+(?:[a-z]+\\s+){0,2}" +
    "(?:kid|boy|girl|guy|man|woman|lady|baby|student|teacher|coach|friend|neighbou?r|" +
    "brother|sister|cousin|aunt|uncle|grandma|grandpa|grandmother|grandfather|son|daughter|" +
    "classmate|teammate|roommate|tutor|principal|nurse|doctor|person))\\s+(?![\\s\\S])",
  "u",
);
const CHOSEN_BEFORE = rx(
  "(?<![a-z])(?:we|they|i|everyone|everybody)\\s+(?:elected|voted\\s+for|picked|chose|nominated)\\s+(?![\\s\\S])",
  "u",
);
/** What everyone says of a person, before the name's own verb: "everyone says x y is the fastest". */
const HEARSAY_BEFORE = rx(
  "(?<![a-z])(?:everyone|everybody|people|kids)\\s+(?:says?|said)\\s+(?:that\\s+)?(?![\\s\\S])",
  "u",
);
const PREDICATE_AFTER = rx("^\\s*(?:[,.!?;]|$|\\s+and\\s)", "u");

/** Endings that make a second word a verb or an adverb ("me and libni skedaddled"). */
const VERB_SHAPED = ["ed", "ing", "ly"] as const;

/** The first lowercase word of a string, anchored at its start. */
const LOWER_TOKEN_AT_START = new RegExp(LOWER_TOKEN.source, "uy");

/**
 * The contact frames that hold up on lowercase text, without a capital to help. Besides
 * the shared frames: the writer after the name ("x and i", "x told me"), a line of
 * dialogue's speaker ('"wait up!" yelled x'), "do you know x?" and "playing with x". A
 * relation or kin frame also needs the next word not to be a verb's object, and a
 * relation a comma on either side of the name.
 */
function framesALowercaseName(text: string, start: number, end: number): boolean {
  const before = text.slice(Math.max(0, start - RELATION_WINDOW), start).toLowerCase();
  const after = text.slice(end, end + RELATION_WINDOW).toLowerCase();
  const word = fold(text.slice(start, end).split(" ")[0]!);
  if (
    VOCATIVE_BEFORE.test(before) && (after[0] === "," || after[0] === "!") &&
    !splitWs(text.slice(start, end).toLowerCase()).some((w) => {
      const f = fold(w);
      return NOT_ADDRESSED.has(f) || PUBLICATION.test(f);
    })
  ) {
    return true;
  }
  const kin = KIN_BEFORE_LC.exec(before);
  if (kin !== null && !POSSESSED_NOUN.has(word)) {
    const rest = after.trimStart();
    LOWER_TOKEN_AT_START.lastIndex = 0;
    const nxt = LOWER_TOKEN_AT_START.exec(rest);
    if (
      (kin[1] !== undefined && rest.startsWith(")")) ||
      (text.slice(start, end).trim().includes(" ") && /^(?: and |[,.;!?]|(?=\n?$))/u.test(after)) ||
      (after[0] === " " && nxt !== null && AFTER_A_NAME.has(nxt[0]) &&
        (AUXILIARIES.has(nxt[0]) || !(word.endsWith("s") || word.endsWith("ed") || word.endsWith("ing"))))
    ) {
      return true;
    }
  }
  if (PREDICATE_NAMES_BEFORE.test(before) && !NOT_A_PREDICATE_NAME.has(word) && PREDICATE_AFTER.test(after)) {
    return true;
  }
  if (ROLE_PAIR_BEFORE.test(before) && after.startsWith(" and ")) return true;
  if (LABEL_BEFORE_LC.test(before) && /^[ \t]*(?:[\n;,.]|(?=\n?$))/u.test(after)) return true;
  // The identity frames of namesSomeoneTheWriterKnows, closed by punctuation.
  if (
    /^\s*(?:[\n;,.!?()]|(?=\n?$))/u.test(after) &&
    (PERSON_FIELD_BEFORE.test(before) ||
      PERSON_FIELD_VALUE_BEFORE.test(before) ||
      (NAMED_AS_BEFORE.test(before) && putsTheWriterBesideAnUncuedName(text, start, end)))
  )
    return true;
  const called = CALLED_BEFORE.exec(before);
  if (
    (called !== null && CALLED_PERSON.test(before.slice(0, called.index))) ||
    (CHOSEN_BEFORE.test(before) && /^[ \t]*(?:[\n;,.!?(]|(?=\n?$)|as\s|and\s)/u.test(after))
  ) {
    return true;
  }
  if (HEARSAY_BEFORE.test(before) && after[0] === " ") {
    LOWER_TOKEN_AT_START.lastIndex = 0;
    const hear = LOWER_TOKEN_AT_START.exec(after.trimStart());
    if (hear !== null && AUXILIARIES.has(hear[0])) return true;
  }
  if (OPPONENT_BEFORE.test(before) && /^ (?:at|in) /u.test(after)) return true;
  if (
    writerMeets(before, after) ||
    COORDINATED_BEFORE.test(before) ||
    moreContactFrames(before, after) ||
    LOWERCASE_PEER_BEFORE.test(before) ||
    (LOWERCASE_PEER_AFTER.test(after) && SUBJECT_OR_COMPANION_SLOT.test(before)) ||
    (ASKED_ABOUT_BEFORE.test(before) && after.trimStart().startsWith("?"))
  ) {
    return true;
  }
  const relation = RELATION_ATTACHED_BEFORE.exec(before);
  // "my friend, x," but not "my friends face," (a plural relation is a possessive).
  if (relation !== null && after.startsWith(",") && !relation[0].trimEnd().endsWith("s")) return true;
  if (!(KIN_TITLE_BEFORE.test(before.slice(-16)) || (relation !== null && relation[0].includes(",")))) {
    return false;
  }
  LOWER_TOKEN_AT_START.lastIndex = 0;
  const following = LOWER_TOKEN_AT_START.exec(stripWs(after));
  // "my aunt libni's the best": the 's is the name's own, so "the" is no verb's object.
  const span = text.slice(start, end);
  if (following === null || span.endsWith("'s") || span.endsWith("\u2019s")) return true;
  return !AFTER_A_VERB.has(following[0]);
}

/**
 * A name written in lowercase where a first-person contact frame points at it: "my
 * buddy libni", "grandma yochana kalita". The span is one or two adjacent words,
 * neither a stop word nor a common lowercase word, the two-word reading first. A
 * span right after a determiner is a common noun, and a first word in "-ly" an adverb
 * unless `isGiven` knows it ("kelly"). `corroborate` is the lowercase route's.
 */
export function findFramedLowercaseCandidates(
  text: string,
  protectedSpan: (start: number, end: number) => boolean,
  settlement?: SettlementOracle,
  corroborate?: ReadonlySet<string>,
  isGiven?: GivenNameOracle,
): Candidate[] {
  // U+0092 is a cp1252 apostrophe decoded as Latin-1; swapped one-for-one, so offsets
  // still index `text`.
  const source = text.replaceAll("\x92", "'");
  // A span is kept only with a word of `corroborate` in it, so a text holding none has none.
  if (corroborate !== undefined && ![...corroborate].some((w) => source.includes(w))) return [];
  const tokens = lowerTokens(source);
  const seen = new Map<string, boolean>(); // an essay repeats most of its words
  const plain = (word: string): boolean => {
    const cached = seen.get(word);
    if (cached !== undefined) return cached;
    const folded = fold(word);
    const result =
      folded.length >= 2 &&
      !word.endsWith("n't") &&
      !word.endsWith("n\u2019t") &&
      !isStop(word) &&
      !COMMON_LOWER_CASE.has(folded) &&
      !PARTICLE_SET.has(folded) &&
      !FRAME_WORDS.has(folded) &&
      !NOT_A_PERSON.has(folded);
    seen.set(word, result);
    return result;
  };
  const known = (word: string): boolean => Boolean(isGiven && isGiven(fold(word)));
  // Only a word of `corroborate`, or the word before one, opens a span that can be kept.
  let openers: number[] | undefined;
  if (corroborate !== undefined) {
    const at = new Set<number>();
    tokens.forEach(([w], i) => {
      if (!corroborate.has(strip(w, "'\u2019"))) return;
      if (i > 0) at.add(i - 1);
      at.add(i);
    });
    openers = [...at].sort((a, b) => a - b);
  }
  const out: Candidate[] = [];
  let index = 0;
  while (index < tokens.length) {
    if (openers !== undefined) {
      const at = openers.findIndex((o) => o >= index);
      if (at === -1) break;
      index = openers[at]!;
    }
    const [word, start, end] = tokens[index]!;
    if (!plain(word)) {
      index += 1;
      continue;
    }
    // The word right before, capitalised or not: LOWER_TOKEN skips "The".
    const previous = (precedingWord(text.slice(Math.max(0, start - 40), start)) ?? "").toLowerCase();
    if (DETERMINERS.has(previous) || (word.endsWith("ly") && !known(word))) {
      index += 1;
      continue;
    }
    const spans: [number, number][] = [[end, 1]];
    // A possessive first word owns the next one ("libni's dog"), and a verb- or
    // adverb-shaped second word is what the name did ("libni skedaddled").
    if (index + 1 < tokens.length && !word.endsWith("'s") && !word.endsWith("\u2019s")) {
      const [following, followingStart, followingEnd] = tokens[index + 1]!;
      const gap = text.slice(end, followingStart);
      const verbShaped = VERB_SHAPED.some((ending) => following.endsWith(ending));
      if (gap !== "" && blankWs(gap) && plain(following) && (!verbShaped || known(following))) {
        spans.unshift([followingEnd, 2]);
      }
    }
    let framed = false;
    for (const [spanEnd, width] of spans) {
      if (protectedSpan(start, spanEnd)) continue;
      if (corroborate !== undefined) {
        let vouched = false;
        for (let i = index; i < index + width; i += 1) {
          if (corroborate.has(strip(tokens[i]![0], "'\u2019"))) vouched = true;
        }
        if (!vouched) continue;
      }
      if (framesALowercaseName(text, start, spanEnd)) {
        const joined = text.slice(start, spanEnd);
        out.push({ text: joined, start, end: spanEnd, kind: classify(splitWs(joined), settlement) });
        index += width;
        framed = true;
        break;
      }
    }
    if (!framed) index += 1;
  }
  return out;
}

/** The oracles and arms {@link findCandidates} takes, all of them optional. */
export interface CandidateOptions {
  /** Turns on the lowercase route. Absent, this keys on capitalisation alone and
   * misses lowercase writing by construction. */
  readonly givenName?: GivenNameOracle;
  /** The same tier at its permissive floor, read by the sentence-initial rule
   * ONLY — see {@link corroborated}. Absent, that rule reads `givenName` and
   * nothing changes, which is what a host passing its own set-membership
   * function gets. Inert without `givenName`: every rule that could consult it
   * is already gated on an oracle being supplied at all. */
  readonly givenNameCorroboration?: GivenNameOracle;
  /** Protects work titles and fictional-character names from generation entirely.
   * Absent, a student writing about a book has the book redacted. */
  readonly title?: TitleOracle;
  readonly titlePrefix?: TitleOracle;
  /** Types a masked span `{LOCATION}` instead of `{NAME}`. Changes no verdict —
   * it cannot make a span keep or stop a span masking, only relabel one that was
   * already going to be masked. Absent, every town types `{NAME}`. */
  readonly settlement?: SettlementOracle;
  /** Treat a section heading's capitals as required by title case rather than
   * chosen by the writer. On by default; the flag exists so the arm stays
   * measurable against its control. */
  readonly headingsAreOrthographic?: boolean;
  /** Withdraw title protection from a span with a first-person relation attached
   * to it — "My neighbor Alice Adams". The protection is applied *here*, before
   * generation, so the refusal has to be applied here too; the notability gate on
   * the masking side is the second half of the same rule and neither half works
   * alone. */
  readonly titleRelationRefusal?: boolean;
  /** Require evidence beyond the capital for a lone mid-sentence capital, in a
   * document that capitalises ordinary words. See
   * {@link suppressedAsAStrayMidSentenceCapital}. Needs `givenName` for the same
   * reason the sentence-initial rule does: requiring a second signal is only
   * sound where there is a second signal to require. */
  readonly midSentenceCorroboration?: boolean;
  /** Discount a capital on a word the same document also writes with a
   * lower-case initial. See
   * {@link suppressedAsAWordTheWriterAlsoWritesLowerCase}. On by default; the
   * flag exists so the arm stays measurable against its control, and because
   * the rule reads an *absence* of a capital as evidence — which is exactly the
   * reading that is unsound for a writer who drops capitals, so it is also
   * gated on the habit. */
  readonly caseVariance?: boolean;
}

/**
 * Every name-shaped span, before any notability decision.
 *
 * High recall and deliberately poor precision — precision is what the notability
 * filter buys. Offsets are into `text`.
 */
export function findCandidates(
  text: string,
  options: CandidateOptions = {},
): Candidate[] {
  const {
    givenName,
    givenNameCorroboration,
    title,
    titlePrefix,
    settlement,
    headingsAreOrthographic = true,
    titleRelationRefusal = true,
    midSentenceCorroboration = true,
    caseVariance = true,
  } = options;

  const blocked: Span[] = [...text.matchAll(PROTECTED)].map(
    (match) => [match.index, match.index + match[0].length] as const,
  );
  const starts = sentenceStarts(text);
  const emphasis = emphasisSpans(text);
  const headings = headingsAreOrthographic ? headingSpans(text) : [];
  // Read before the title pass, because the title pass needs it. The habit is a
  // property of the whole document, so it is computed once and every consumer
  // reads the same verdict — which two separate booleans could not guarantee.
  const habit = capitalisationHabit(text, headings);
  if (title !== undefined) {
    let titleSpans = findTitleSpans(
      text, title, titlePrefix, marksProperNouns(habit),
    );
    if (titleRelationRefusal) {
      titleSpans = titleSpans.filter(
        ([s, e]) =>
          !namesSomeoneTheWriterKnows(text, s, e) &&
          // ...and the title is not itself a relation phrase the writer is using
          // literally. The document's capitalisation signal answers this, EXCEPT
          // on a document too short to have one — where the span's own mixed case
          // answers it instead, and the missing answer used to ship a cousin's
          // name. See {@link relationLedTitleIsInternallyMixed}.
          !(
            (marksProperNouns(habit) ||
              relationLedTitleIsInternallyMixed(text, s, e)) &&
            titleIsTheWritersOwnRelation(text, s, e)
          ),
      );
    }
    blocked.push(...titleSpans);
  }

  const isProtected = (start: number, end: number): boolean =>
    blocked.some(([blockStart, blockEnd]) => start < blockEnd && end > blockStart);

  // Both casing questions, read once from one pass over the words, for the same
  // reason `habit` is read once: two call sites computing it separately could
  // disagree.
  //
  // The lower-case half is asked for only where the writer marks proper nouns at
  // all: that rule reads the ABSENCE of a capital as testimony, and the habit
  // states in as many words that an absence means nothing in a LOWERCASE or
  // SILENT document. Running it there would suppress every capital the writer
  // did manage.
  const { writtenAsACapital, writtenInLowerCase: lowerCased } = documentCasing(
    text,
    starts,
    headings,
    true,
    caseVariance && givenName !== undefined && marksProperNouns(habit),
  );
  // Read off the same casing pass, so a spelling the writer capitalises
  // mid-sentence is never one of them; and only where a given-name oracle exists,
  // because it only withdraws what the tier proposed or vouched for.
  const phonetic =
    givenName !== undefined
      ? phoneticFunctionWords(text, writtenAsACapital)
      : new Set<string>();
  const strayCapitals =
    midSentenceCorroboration &&
    givenName !== undefined &&
    capitalisesOrdinaryWords(text, headings);

  const out: Candidate[] = [];
  const swapped = activeLists();
  for (const match of text.matchAll(swapped === null ? CANDIDATE_RE : swapped.candidateRe)) {
    const span = match[0];
    if (isProtected(match.index, match.index + span.length)) continue;
    const tokens = splitWs(span);
    // A long all-caps run means the capitalisation told us nothing, so the
    // stoplist is carrying the whole decision. Recorded here rather than
    // silently: this is where the allcaps frame's misses come from.
    for (let run of trim(tokens, phonetic, text.slice(Math.max(0, match.index - 8), match.index))) {
      if (run.length === 0) continue;
      let joined = run.join(" ");
      // Locate the run inside the original span so offsets stay exact.
      const offset = span.indexOf(joined);
      if (offset < 0) continue;
      let start = match.index + offset;
      if (isProtected(start, start + joined.length)) continue;
      if (isALetterNotAName(text, start, start + joined.length)) continue;
      let surname = everydaySurnameAfter(text, start + joined.length, run, givenName);
      // "Milky Way", "Car-Free Day": a place or date word is no evidence of a name,
      // so an unlisted head is judged alone and takes the word after.
      if (
        surname !== undefined &&
        (EVERYDAY_SURNAMES.has(fold(surname)) || givenName?.(fold(run.at(-1)!)) === true)
      ) {
        run = [...run, surname];
        joined = `${joined} ${surname}`;
        surname = undefined;
      }
      const headEnd = start + joined.length;
      const inAHeading =
        lowerCased.size > 0 && inAHeadingUnrelated(text, start, start + joined.length, headings);
      // Title case capitalises every word of a heading, so "Love Conquers"
      // reaches here as one run. Edge words the writer also writes lower-case
      // are themes, not names: the remainder is judged alone.
      if (inAHeading && run.length > 1) {
        const kept = withoutLowerCasedEdges(run, lowerCased);
        if (kept.length === 0) continue;
        if (kept.length !== run.length) {
          start += joined.indexOf(kept.join(" "));
          run = kept;
          joined = kept.join(" ");
        }
      }
      // Cheapest of the three capital-discounting rules and the only one that
      // reads neither position nor list, so it goes first.
      if (
        lowerCased.size > 0 &&
        givenName !== undefined &&
        suppressedAsAWordTheWriterAlsoWritesLowerCase(run, lowerCased, givenName, inAHeading)
      ) {
        continue;
      }
      // Requiring a second signal is only sound when there is a second signal to
      // require, which is why this is reached only where an oracle exists — see
      // {@link suppressedAsAnUnevidencedCapital}.
      if (
        givenName !== undefined &&
        suppressedAsAnUnevidencedCapital(
          run, start, starts, emphasis, headings, writtenAsACapital, givenName,
          givenNameCorroboration,
        ) &&
        // ...except a sentence-initial subject of a verb a person does, which is
        // masked unless a title, a genre word or the sources vouch for it.
        !subjectOfAClause(
          run, start, start + joined.length + (surname === undefined ? 0 : surname.length + 1),
          text, starts, emphasis,
        )
      ) {
        continue;
      }
      // ...and the other half of the same question, for the capital the rule
      // above reads as evidence. Only in a document that has shown its capitals
      // are worth less than that.
      if (
        strayCapitals &&
        givenName !== undefined &&
        // A town the settlement tier knows is evidence from outside the document.
        !(settlement?.(joined) ?? false) &&
        suppressedAsAStrayMidSentenceCapital(
          run, start, start + joined.length, text, starts, givenName,
        )
      ) {
        continue;
      }
      if (surname !== undefined && start + joined.length === headEnd) {
        run = [...run, surname];
        joined = `${joined} ${surname}`;
      }
      // A *trailing* apostrophe is the closing quote, not part of the name. The
      // candidate pattern treats `'` as a name character so O'Brien survives,
      // which also means "words like 'Terrence'" arrives as `Terrence'` — and
      // masking that ate the quote. Possessives are untouched because they end in
      // `s`. The one case this trims wrongly is a plural possessive ("the
      // Smiths'"), which reads `the {NAME_1}'` — cosmetically odd, against a
      // defect that unbalances a quotation in text a student reads.
      let end = joined.length;
      while (end > 0 && (joined[end - 1] === "'" || joined[end - 1] === "’")) {
        end -= 1;
      }
      const maskedText = joined.slice(0, end);
      if (maskedText === "") continue;
      out.push({
        text: maskedText,
        start,
        end: start + maskedText.length,
        kind: classify(run, settlement),
      });
    }
  }

  if (givenName !== undefined) {
    // The capitalised route claimed first, so a lowercase span overlapping one it
    // already found is dropped rather than merged: two candidates over the same
    // characters would mask the outer one and leave the inner placeholder's
    // braces as debris.
    const claimed = out.map((candidate) => [candidate.start, candidate.end]);
    const lone: Candidate[] = [];
    // `undefined` here is the permissive path: "no capitalisation signal, so the
    // given-name tier stands alone". Exactly one of the four habits reaches it. It
    // is NOT reached on the mere absence of capitals — absence is what a text with
    // no names in it looks like, and reading its silence as consent is what put
    // "line circles" in front of a student — and it is not reached by the
    // INCONSISTENT writer either, who has per-token evidence to offer and is
    // better served by it. See {@link CapitalisationHabit}.
    for (const candidate of findLowercaseCandidates(
      text,
      givenName,
      isProtected,
      habit === LOWERCASE ? undefined : writtenAsACapital,
      settlement,
      phonetic,
    )) {
      if (
        claimed.some(([start, end]) => candidate.start < end! && candidate.end > start!)
      ) {
        continue;
      }
      // A lone token waits for the titled and framed routes, which may take it with
      // its surname: "some days megha dani lets me" is one person.
      (splitWs(candidate.text).length === 1 ? lone : out).push(candidate);
    }
    const claimedAll = out.map((candidate) => [candidate.start, candidate.end]);
    for (const candidate of findTitledLowercaseCandidates(text, isProtected, settlement)) {
      if (
        claimedAll.some(([start, end]) => candidate.start < end! && candidate.end > start!)
      ) {
        continue;
      }
      out.push(candidate);
    }
    const claimedTitled = out.map((candidate) => [candidate.start, candidate.end]);
    // A claimed span is protected rather than filtered afterwards, so the route steps
    // past it: "maría josé aguayo lives two doors down" still frames "aguayo".
    const protectedOrClaimed = (start: number, end: number): boolean =>
      isProtected(start, end) ||
      claimedTitled.some(([claimedStart, claimedEnd]) => start < claimedEnd! && end > claimedStart!);
    for (const candidate of findFramedLowercaseCandidates(
      text,
      protectedOrClaimed,
      settlement,
      habit === LOWERCASE ? undefined : writtenAsACapital,
      givenName,
    )) {
      out.push(candidate);
    }
    for (const candidate of lone) {
      if (!out.some((o) => candidate.start < o.end && candidate.end > o.start)) out.push(candidate);
    }
  }
  return out;
}

/** The oracles and arms {@link maskCandidates} takes, all of them optional. */
export interface MaskOptions extends CandidateOptions {
  /** Returns true for a public figure. Absent, nothing is kept, which is the
   * recall-maximal, precision-minimal posture — supply the gazetteer for
   * production. */
  readonly notable?: NotabilityOracle;
  /** Exact strings to keep regardless, case-insensitively. The `promptContext`
   * leg: a name in the assignment prompt or source passage is topical by
   * construction, exact, and free. */
  readonly keep?: ReadonlySet<string>;
  /** Keep a bare surname when the same document also writes a full name the
   * oracle keeps. No effect without `notable`, since there is nothing to
   * corroborate from. */
  readonly corroborate?: boolean;
  /** Which tier vouched for a name. Needed by `titleRelationRefusal`: the boolean
   * oracle cannot say, and overriding every tier would redact "my hero Abraham
   * Lincoln". */
  readonly notabilityTier?: NotabilityTierOracle;
  /** Numbers the placeholders so masking is reversible. Shared with the caller's
   * identity and structured passes so indices do not collide across them. Absent,
   * the unnumbered `{NAME}` is emitted and the output is not restorable. */
  readonly minter?: PlaceholderMinter;
  /** Refuse corroboration for a bare surname whose local context marks it as
   * someone in the writer's life. No effect without `corroborate`. */
  readonly relationRefusal?: boolean;
  /** How near a genre word must be, in words, to keep a bare literary name.
   * Default 4; `null` accepts one anywhere in the document. */
  readonly literaryCueWindow?: number | null;
  /** The text a bare literary name's cue distance is counted on, when the text
   * read has placeholders in it (see {@link literaryReading}). Default: that text. */
  readonly literaryText?: string;
  /** Names the assignment's sources supply. See `sources.ts`. */
  readonly sources?: SourceAllowlist;
  /** Kinds whose detector is switched off, dropped before overlaps resolve so a
   * name inside a skipped organisation still masks. */
  readonly skipKinds?: ReadonlySet<string>;
  /** Stands in for {@link findCandidates}. A seam for tests: an ES module cannot be
   * monkeypatched the way the reference's is, and no natural text yet makes
   * generation emit one span inside another of a different kind. */
  readonly generate?: (text: string, options: CandidateOptions) => Candidate[];
  /** A caller's own detector. Its spans face every filter here; overlaps resolve
   * after the filters, so a source span loses only to a native span that is
   * itself masked ({@link joinCandidates}). Unset, nothing changes. */
  readonly candidateSource?: CandidateSource;
  /** How far up the hierarchy a first-person birth or origin cue keeps a place:
   * `"state"` (default; first-level divisions and countries), `"country"` or
   * `"none"`. Counties, cities and towns always mask. Case-insensitive. */
  readonly placeOfBirthKeep?: string;
  /** The fame dial: a `full_name`-tier name whose human has fewer Wikidata sitelinks
   * than this is not notable (see `fame.ts`). One of 10, 20, 50, 100, 200; 10, the
   * default, is the tier as shipped and never opens `fame.txt.gz`. */
  readonly fullNameMinSitelinks?: number;
}

/** A caller's own detector (an ONNX model, an LLM, a customer's list): returns
 * candidates over the text it is given, each carrying its kind.
 *
 * - **Offsets are UTF-16 code units** (`String.prototype.indexOf`). Python's port
 *   uses code points and Ruby's characters, so an astral character (an emoji)
 *   before a name shifts these offsets by one per character relative to theirs.
 * - **The text is the name pass's reading text,** not the writer's raw text:
 *   structured spans (emails, phone numbers, addresses) are already placeholders.
 * - **It is called once per classifier pass,** synchronously, with no timeout and
 *   no size cap. A slow source slows every redaction by that much.
 * - **A bad span fails the whole redaction** (`RangeError`, naming the source):
 *   wrong kind, offsets outside the text, or offsets that do not hold `text`. So
 *   does returning something other than an iterable of candidates (`TypeError`).
 *   A host that would rather degrade catches it and retries without the source. */
export type CandidateSource = (text: string) => Iterable<Candidate>;

const SOURCE_KINDS: ReadonlySet<string> = new Set(["NAME", "ORGANIZATION", "LOCATION"]);

/**
 * `contributed` as an array, after checking every span against `text`.
 *
 * A span whose offsets do not hold its text is a provider bug and throws rather
 * than masking the wrong characters, and so does a kind no category setting
 * governs. Every error names `source`, the callable that returned `contributed`.
 */
export function checkContributions(
  text: string,
  contributed: Iterable<Candidate>,
  source?: CandidateSource,
): Candidate[] {
  const name = source ? `candidate source ${source.name || "anonymous"}` : "candidate source";
  const iterable = contributed as unknown;
  if (iterable == null || typeof (iterable as Iterable<unknown>)[Symbol.iterator] !== "function") {
    const shape = iterable === null ? "null" : typeof iterable;
    throw new TypeError(`${name} returned ${shape}; expected an iterable of Candidate`);
  }
  const valid: Candidate[] = [];
  for (const c of contributed) {
    if (c === null || typeof c !== "object" || typeof c.text !== "string" ||
        typeof c.start !== "number" || typeof c.end !== "number" || typeof c.kind !== "string") {
      throw new TypeError(`${name} yielded ${JSON.stringify(c)}; expected a Candidate`);
    }
    // A kind no category setting governs would mask as {KIND_n} past every skip.
    if (!SOURCE_KINDS.has(c.kind)) {
      throw new RangeError(`${name} span ${JSON.stringify(c)} has a kind other than NAME, ORGANIZATION or LOCATION`);
    }
    if (!(0 <= c.start && c.start < c.end && c.end <= text.length) ||
        text.slice(c.start, c.end) !== c.text) {
      throw new RangeError(`${name} span ${JSON.stringify(c)} does not match the text`);
    }
    valid.push(c);
  }
  return valid;
}

/**
 * `found` plus each contributed candidate that overlaps none kept so far, by start.
 *
 * `found` wins every overlap, and so does a wider (then leftmost) contribution.
 * Contributions are checked as {@link checkContributions} checks them.
 * {@link candidatesToMask} joins only after every filter has run, so `found` there
 * is the native spans that survived: a native span a keep filter drops blocks no
 * source span here, though {@link candidatesToMask} has already dropped any source
 * span lying wholly inside a kept one.
 */
export function joinCandidates(
  text: string,
  found: readonly Candidate[],
  contributed: Iterable<Candidate>,
  source?: CandidateSource,
): Candidate[] {
  const valid = checkContributions(text, contributed, source);
  // Widest first, then leftmost, so the order a source returns spans in never
  // decides which of two overlapping contributions survives.
  valid.sort((a, b) => (a.start - a.end) - (b.start - b.end) || a.start - b.start ||
    (a.kind < b.kind ? -1 : a.kind > b.kind ? 1 : 0));
  const joined = [...found];
  for (const c of valid) {
    if (!joined.some((j) => c.start < j.end && j.start < c.end)) joined.push(c);
  }
  if (joined.length === found.length) return [...found];
  return joined.sort((a, b) => a.start - b.start);
}

/**
 * The candidates {@link maskCandidates} would mask, right to left.
 *
 * Reads `text` and never rewrites it, so a caller can resolve these spans
 * against other detectors' before rendering once. Arguments are as for
 * {@link maskCandidates}. `candidateSource` spans face every filter native's do;
 * overlaps resolve after the filters, so a source span loses to a native span that
 * is itself masked ({@link joinCandidates}), and is dropped when it lies wholly
 * inside a native span the keep list, the document's sources, the
 * landmark/settlement table, the notability filter or surname corroboration
 * kept. A span reaching past that kept span still masks, and a span `skipKinds`
 * dropped absorbs nothing.
 */
export function candidatesToMask(
  text: string,
  options: MaskOptions = {},
): Candidate[] {
  const {
    notable: notableOracle,
    keep = new Set<string>(),
    givenName,
    settlement,
    corroborate = true,
    notabilityTier,
    relationRefusal = true,
    titleRelationRefusal = true,
    literaryCueWindow = DEFAULT_LITERARY_CUE_WINDOW,
    literaryText,
    sources,
    skipKinds = new Set<string>(),
    generate = findCandidates,
    candidateSource,
    placeOfBirthKeep = DEFAULT_PLACE_OF_BIRTH_KEEP,
    fullNameMinSitelinks = DEFAULT_FULL_NAME_MIN_SITELINKS,
  } = options;

  const cueWindow = checkLiteraryCueWindow(literaryCueWindow);
  const placeLevel = checkPlaceOfBirthKeep(placeOfBirthKeep);
  // The dial wraps the oracle only where a tier oracle says which names are full names.
  const notable =
    notableOracle !== undefined && notabilityTier !== undefined
      ? dialled(notableOracle, notabilityTier, fullNameMinSitelinks)
      : (checkFullNameMinSitelinks(fullNameMinSitelinks), notableOracle);
  // Built on the writer's text, before any of it is masked.
  const literary =
    notabilityTier === undefined
      ? undefined
      : new LiteraryEvidence(literaryText ?? text, notabilityTier, cueWindow);
  const loweredKeep = new Set([...keep].map((k) => k.toLowerCase()));
  const fromSources =
    sources && new DocumentSources(sources, text, namesSomeoneTheWriterKnows, isACommonLowerCaseWord);
  const staysReadable = (name: string): boolean =>
    loweredKeep.has(surnameTokens(name).join(" ")) ||
    fromSources?.keeps(name) === true ||
    notable?.(name) === true;
  const generated = generate(text, options).map((c) =>
    withoutAnEverydayEnding(text, c, staysReadable, givenName, settlement));
  const contributed =
    candidateSource === undefined
      ? []
      : checkContributions(text, candidateSource(text), candidateSource);
  const candidates = [...generated, ...contributed];
  // By identity: a source span can equal a native one and must still lose to it.
  const fromSource: ReadonlySet<Candidate> = new Set(contributed);
  // A full name the document cues as public once is the public one everywhere in it.
  const mentionKey = (name: string): string => surnameTokens(name).join(" ");
  const publiclyCued = new Set(
    candidates.filter((c) => hasPublicCue(text, c.start, c.end)).map((c) => mentionKey(c.text)),
  );
  const mentions = new Map<string, Candidate[]>();
  const mentionsOf = (key: string): readonly Candidate[] => {
    if (mentions.size === 0) {
      for (const c of candidates) {
        const own = mentionKey(c.text);
        const same = mentions.get(own);
        if (same === undefined) mentions.set(own, [c]);
        else same.push(c);
      }
    }
    return mentions.get(key) ?? [];
  };
  // A relative's praise keeps, unless the name is someone in the writer's life elsewhere.
  const onlyPraised = (candidate: Candidate): boolean =>
    isARelativesPraise(text, candidate.start, candidate.end) &&
    !candidates.some((c) =>
      c.text.toLowerCase() === candidate.text.toLowerCase() &&
      putsAShortNameInTheWritersLife(text, c.start, c.end) &&
      !isARelativesPraise(text, c.start, c.end));
  // One mention beside the writer masks them all: a name left readable once hides nobody.
  const namesakeMemo = new Map<string, boolean>();
  const uncuedNamesake = (c: Candidate): boolean => {
    const key = mentionKey(c.text);
    let uncued = namesakeMemo.get(key);
    if (uncued === undefined) {
      uncued = !publiclyCued.has(key) && mentionsOf(key).some((other) =>
        putsTheWriterBesideAnUncuedName(text, other.start, other.end));
      namesakeMemo.set(key, uncued);
    }
    return uncued;
  };
  const established =
    corroborate && notable !== undefined
      ? corroboratedSurnames(candidates, notable, keep, notabilityTier, uncuedNamesake)
      : new Set<string>();

  const masked: Candidate[] = [];
  // Right to left: the order maskCandidates mints in. The sort is stable in both
  // languages and ties are NOT reversed, which is what keeps the minter handing
  // out the same indices as the reference.
  const ordered = [...candidates].sort((a, b) => b.start - a.start);
  const landmarkMemo = new Map<string, boolean>();
  const landmarkPerson = (name: string): boolean => {
    const key = mentionKey(name);
    let person = landmarkMemo.get(key);
    if (person === undefined) {
      person = landmarkShapedPerson(text, name, mentionsOf(key), givenName, (w) =>
        notable?.(w) === true || settlement?.(w) === true);
      landmarkMemo.set(key, person);
    }
    return person;
  };
  // Native spans the keep list, the document's sources, the landmark/settlement
  // table, notability or surname corroboration kept; a source span wholly inside
  // one is a fragment of a kept name and is dropped.
  const absorbing: Candidate[] = [];
  for (const candidate of ordered) {
    const name = candidate.text;
    const nativeSpan = !fromSource.has(candidate);
    if (fromSources?.keeps(name)) {
      if (nativeSpan) absorbing.push(candidate);
      continue;
    }
    // The possessive folds into the keep, for the same reason it folds into
    // corroboration: literary analysis writes "Wright's" far more often than
    // "Wright", and a keep list that only matched the citation form would miss the
    // shape students actually use.
    if (
      loweredKeep.has(name.toLowerCase()) ||
      loweredKeep.has(surnameTokens(name).join(" "))
    ) {
      if (nativeSpan) absorbing.push(candidate);
      continue;
    }
    // The table decides keep-or-mask, and it is the only thing that does. A bare
    // landmark-suffix test here kept 383 real settlements — a student's hometown
    // leaked whenever it was named after a park, lake, valley or falls.
    const row = resolve(classifyTags(splitWs(name), settlement));
    if (!row.mask && !(row.tag === "LANDMARK" && landmarkPerson(name))) {
      if (nativeSpan) absorbing.push(candidate);
      continue;
    }
    if (notable !== undefined && notable(name)) {
      // A bare literary token keeps only where the document vouches for it.
      const uncuedLiterary =
        notabilityTier !== undefined &&
        !name.includes(" ") &&
        notabilityTier(name) === "literary" &&
        !literary!.vouchesFor(name);
      // ...unless a work title is standing in for a person the writer knows.
      // "Alice Adams" is a 1921 novel and also 589 real people's names in this
      // tier alone; no threshold separates them from the curriculum, so the
      // separation has to come from the sentence.
      // A full_name-tier notable in a sentence about the writer keeps only where
      // the sentence says it is a public one; otherwise it is masked as the
      // namesake it usually is.
      const uncuedFull =
        notabilityTier !== undefined &&
        notabilityTier(name) === "full_name" &&
        uncuedNamesake(candidate);
      // A one-word famous name or given-name place beside the writer's family or
      // school day is a namesake too, unless the keep list holds its full name.
      const tier = name.includes(" ") ? undefined : notabilityTier?.(name);
      const uncuedShort =
        (tier === "iconic_short" || (tier === "place" && givenName?.(name) === true)) &&
        putsAShortNameInTheWritersLife(text, candidate.start, candidate.end, tier === "place") &&
        // As typed only: "Lincoln's speech" says nothing about a friend called Lincoln.
        !mentionsOf(mentionKey(name)).some((c) =>
          c.text.toLowerCase() === name.toLowerCase() && hasPublicCue(text, c.start, c.end)) &&
        ![...loweredKeep].some((k) => splitWs(k).at(-1) === name.toLowerCase()) &&
        !(tier === "iconic_short" && onlyPraised(candidate));
      if (
        !uncuedLiterary &&
        !uncuedFull &&
        !uncuedShort &&
        !(
          titleRelationRefusal &&
          notabilityTier !== undefined &&
          OVERRIDABLE_TIERS.has(notabilityTier(name)) &&
          namesSomeoneTheWriterKnows(text, candidate.start, candidate.end)
        )
      ) {
        if (nativeSpan) absorbing.push(candidate);
        continue;
      }
    }
    // Only the bare form corroborates. "Coach Wright" and "Priya Wright" stay
    // masked even where "Wright" is established.
    const bare = bareSurnameKey(name);
    if (established.size > 0 && bare !== null && established.has(bare)) {
      // ...unless the local context says this one is someone in the writer's life
      // who happens to share the surname. Corroboration is a document-level
      // inference and this is the sentence-level exception to it; without it a
      // neighbour named Robinson is protected by Jackie Robinson's fame.
      if (
        !(
          relationRefusal &&
          namesSomeoneInTheWritersLife(text, candidate.start, candidate.end)
        )
      ) {
        if (nativeSpan) absorbing.push(candidate);
        continue;
      }
    }
    if (skipKinds.has(candidate.kind)) continue;
    masked.push(candidate);
  }
  if (!skipKinds.has("NAME")) {
    for (const candidate of cuedSurnames(text)) {
      if (!loweredKeep.has(candidate.text.toLowerCase())) masked.push(candidate);
    }
    masked.push(...labelledNames(text));
  }
  if (!skipKinds.has("LOCATION")) {
    const keptPlaces = placeKeepNames(placeLevel);
    const cued = cuedPlaces(text).filter((c) => !loweredKeep.has(c.text.toLowerCase()));
    // A place the level keeps stays as written, whatever else read it as a name
    // ("China" is also a given name): its inner candidates are dropped too.
    const keptSpans = cued.filter(
      (c) => keptPlaces.has(placeKeepKey(c.text)) && !placeReadsAsACity(text, c),
    );
    for (let i = masked.length - 1; i >= 0; i--) {
      const c = masked[i]!;
      if (keptSpans.some((k) => k.start <= c.start && c.end <= k.end)) masked.splice(i, 1);
    }
    absorbing.push(...keptSpans);
    masked.push(...cued.filter((c) => !keptSpans.includes(c)));
  }
  // Generation can emit a span twice, or one inside another ("TEENAGE GIRL" and
  // "AGE"). The widest wins, so no fragment of a masked span is left showing and
  // no placeholder is spliced into another.
  let kept: Candidate[] = [];
  const widest = masked.filter((c) => !fromSource.has(c)).sort(
    (a, b) => a.start - a.end - (b.start - b.end) || a.start - b.start,
  );
  for (const candidate of widest) {
    if (!kept.some((k) => candidate.start < k.end && k.start < candidate.end)) {
      kept.push(candidate);
    }
  }
  if (fromSource.size > 0) {
    // A kept name absorbs its fragments: a source that split "John Steinbeck"
    // must not mask "John" where native kept the whole name. A span reaching past
    // the kept one still masks, and a span skipKinds dropped absorbs nothing.
    const contributedMasked = masked.filter(
      (c) =>
        fromSource.has(c) &&
        !absorbing.some((k) => k.start <= c.start && c.end <= k.end),
    );
    kept = joinCandidates(text, kept, contributedMasked);
  }
  if (!skipKinds.has("NAME")) {
    const listKeeps = (name: string): boolean =>
      loweredKeep.has(name.toLowerCase()) ||
      (fromSources?.keeps(name) ?? false) ||
      (literary !== undefined && notabilityTier!(name) === "literary" && literary.vouchesFor(name));
    kept = kept.concat(coordinatedListMembers(text, kept, candidates, settlement, listKeeps));
    kept = kept.concat(
      invertedNameHalves(text, kept, candidates, { settlement, givenName, notable, keeps: listKeeps }),
    );
  }
  return kept.sort((a, b) => b.start - a.start);
}

/** What separates the members of a coordinated list: a comma or semicolon, either
 * with a conjunction, or a conjunction alone ("Maya, Jordan, and Ines"). */
const LIST_SEPARATOR = /[,;] *(?:(?:and|or|&) +)?| +(?:and|or|&) +/gi;
/** Where a list stops: a sentence end, a line, or a clause mark ("Teammates: Maya, ..."). */
const LIST_CLAUSE = /[^.!?\n:;()[\]"“”]+/g;
/** The same, read across semicolons, for a list a semicolon separates. */
const LIST_SEMICOLON_CLAUSE = /[^.!?\n:()[\]"“”]+/g;
const LIST_TOKEN = new RegExp(`[${LETTER}][${LETTER}'’-]*`, "g");
const LIST_CAPITAL = new RegExp(`[${UPPER}]`);
/** The pronoun "I" (and "I'm"): a writer who capitalises nothing else still writes it. */
const LIST_PRONOUN_I = new RegExp(`(?<![${LETTER}'’-])I(?![${LETTER}])`, "g");
/** The longest member a list rule reads as one name ("Maria de la Cruz" is four). */
const LIST_MEMBER_MAX_TOKENS = 4;

/** Whether `token` can be part of a person's name in a list: capitalised, or, where
 * the writer does not capitalise at all, a word that is neither a stop word nor common. */
function listNameShaped(token: string, lowerClause: boolean): boolean {
  if (isStop(token)) return false;
  if (LIST_CAPITAL.test(token[0]!)) return true;
  return lowerClause && !COMMON_LOWER_CASE.has(fold(token));
}

/**
 * The other members of a list one of whose members is masked as a person.
 *
 * "Teammates: Maya, Jordan, and Maria Martinez" names three people the writer
 * knows; once Maya is masked, the fame keep on "Maria Martinez" and the place keep
 * on "Jordan" say nothing about them. A list is three or more members joined by
 * commas and ending in "and", "or" or "&", inside one clause. A seed is a masked
 * `NAME` the settlement table does not read as a place, so "Paris, Rome, and
 * Jordan" does not spread from a city masked as a name. In text with capitals
 * every member must hold a name a generator proposed; in a clause with none a
 * member of name-shaped words is proposed outright ("harshil wason"). The keep
 * list, the document's sources and a vouched literary name still keep.
 *
 * Commas are read first, inside semicolons; a second pass reads across them, for
 * "Maya; Jordan and Ines". It only adds, so a semicolon that joins two sentences
 * never costs the comma list on either side of it.
 */
export function coordinatedListMembers(
  text: string,
  masked: readonly Candidate[],
  candidates: readonly Candidate[],
  settlement?: SettlementOracle,
  keeps: (name: string) => boolean = () => false,
): Candidate[] {
  if (masked.length === 0 || !/[,;]/.test(text)) return [];
  const seeds = masked.filter((c) => c.kind === "NAME" && !(settlement?.(c.text) ?? false));
  if (seeds.length === 0) return [];
  const added: Candidate[] = [];
  const taken: Candidate[] = [...masked];
  const within = (s: number, e: number, list: readonly Candidate[]): boolean =>
    list.some((c) => s <= c.start && c.end <= e);
  const clauses = [...text.matchAll(LIST_CLAUSE)].filter((c) => c[0].includes(","));
  if (text.includes(";")) {
    clauses.push(...[...text.matchAll(LIST_SEMICOLON_CLAUSE)].filter((c) => c[0].includes(";")));
  }
  for (const clause of clauses) {
    const body = clause[0];
    const base = clause.index!;
    // A clause no seed is in has nothing to spread from; skipping it only saves time.
    if (!within(base, base + body.length, seeds)) continue;
    const lowerClause = !LIST_CAPITAL.test(body.replace(LIST_PRONOUN_I, "i"));
    // Segments between separators, with the separator that ends each one.
    const segments: [number, number, string][] = [];
    let at = 0;
    for (const sep of body.matchAll(LIST_SEPARATOR)) {
      segments.push([at, sep.index!, sep[0]]);
      at = sep.index! + sep[0].length;
    }
    segments.push([at, body.length, ""]);

    type Token = [number, number];
    const shapedTokens = (s: number, e: number): [Token[], boolean[]] => {
      const tokens: Token[] = [];
      const shaped: boolean[] = [];
      for (const m of body.slice(s, e).matchAll(LIST_TOKEN)) {
        tokens.push([s + m.index!, s + m.index! + m[0].length]);
        shaped.push(listNameShaped(m[0], lowerClause));
      }
      return [tokens, shaped];
    };
    const span = (tokens: Token[]): [number, number] | null =>
      tokens.length === 0 || tokens.length > LIST_MEMBER_MAX_TOKENS
        ? null
        : [base + tokens[0]![0], base + tokens[tokens.length - 1]![1]];
    const spread = (spans: [number, number][]): void => {
      if (!spans.some(([s, e]) => within(s, e, seeds))) return;
      // With capitals, every member must hold a name a generator proposed: a
      // capitalised member none did ("Earth, Venus, and Mars") says the list is
      // not of people, so nothing spreads.
      if (!lowerClause && !spans.every(([s, e]) => within(s, e, candidates))) return;
      for (const [s, e] of spans) {
        if (taken.some((c) => s < c.end && c.start < e)) continue;
        const name = text.slice(s, e);
        // A lowercase member no generator proposed needs a given name and a
        // surname's shape: "chocolate chip, bacon, and sausage" names no one.
        if (!name.includes(" ") && !within(s, e, candidates)) continue;
        if (keeps(name)) continue;
        const member: Candidate = { text: name, start: s, end: e, kind: "NAME" };
        added.push(member);
        taken.push(member);
      }
    };

    let i = 0;
    while (i < segments.length - 2) {
      let [tokens, shaped] = shapedTokens(segments[i]![0], segments[i]![1]);
      let k = tokens.length;
      while (k > 0 && shaped[k - 1]) k -= 1;
      // The first member is the name-shaped tail of its segment ("with Maya").
      const run: ([number, number] | null)[] = [span(tokens.slice(k))];
      const opens = i === 0 && k === 0;
      let j = i + 1;
      while (run[run.length - 1] !== null && j < segments.length) {
        const sep = segments[j - 1]![2];
        [tokens, shaped] = shapedTokens(segments[j]![0], segments[j]![1]);
        if (["and", "or", "&"].includes(sep.replace(/[,; ]/g, "").toLowerCase())) {
          // The last member is the name-shaped head of its segment.
          k = 0;
          while (k < tokens.length && shaped[k]) k += 1;
          run.push(span(tokens.slice(0, k)));
          break;
        }
        // A middle member is a whole segment of name-shaped words.
        run.push(shaped.every(Boolean) ? span(tokens) : null);
        j += 1;
      }
      if (run.length >= 3 && !run.includes(null) && j < segments.length) {
        // A lone semicolon more often joins two sentences ("We visited Paris; Maya and
        // Jordan came"), so a run with exactly one opens or closes the clause.
        const closes = j === segments.length - 1 && k === tokens.length;
        const semicolons = segments.slice(i, j).filter((s) => s[2].includes(";")).length;
        if (opens || closes || semicolons !== 1) spread(run as [number, number][]);
        i = j + 1;
      } else {
        // Every start before the segment that failed reaches it the same way and
        // fails there too; resuming at it keeps a long clause linear.
        i = Math.max(i + 1, i + run.length - 1);
      }
    }
  }
  return added;
}

/** After the given half: no verb ("According to Smith, Hamlet is") and no citation year. */
const INVERTED_NAME_END = new RegExp(
  `(?: [${LETTER}](?![${LETTER}])\\.?)?(?: *(?:$|[.!?\\r\\n\\t:;)|"”]|\\((?!\\d{4})|[-–—] |, *\\d)` +
    "| +(?:for|in|at|on|from|to|with|about|who|because|during|after|before|as|when|while" +
    `|and +(?:i|we|he|she|they))(?![${LETTER}'’]))`,
  "iy",
);
/** What comes right before a person and not before a place or a plain noun. */
const INVERTED_PERSON_BEFORE = new RegExp(
  `(?<![${LETTER}])(?:with|named|asked|told|texted|invited|helped|thanked` +
    "|(?:talked|spoke|(?:sat|sits?|sitting) +next) +to|(?:partner|teammate|classmate|friend|buddy)s? +(?:is|was|are|were))(?: +| *\\r?\\n *)$",
  "i",
);
/** Where a "Surname, Given" entry opens: a sentence, a line, a label or a list item. */
const INVERTED_ENTRY_OPENS = /(?:^|[.!?\n:;(|•*–—-]|\d[.)])[ \t]*$/;
/** Where an entry that holds one name ends, a period, grade or status included. */
const INVERTED_ENTRY_ENDS = new RegExp(`(?: [${UPPER}])?\\.? *(?:[;\\r\\n\\t(|]|[-–—] |, *\\d|$)`, "y");
const INVERTED_WORD_AFTER = new RegExp(`[${LETTER}][${LETTER}'’-]*`, "y");
const INVERTED_WORD_BEFORE = new RegExp(`(?<![${LETTER}'’-])[${LETTER}][${LETTER}'’-]*$`);
/** How far either side of the comma a half and its context are read, in characters. */
const INVERTED_REACH = 60;

/** `pattern`, which must be sticky, matched at `at`. */
function matchAt(pattern: RegExp, text: string, at: number): RegExpExecArray | null {
  pattern.lastIndex = at;
  return pattern.exec(text);
}

/** The unmasked half of a "Surname, Given" name whose other half is masked. */
export function invertedNameHalves(
  text: string,
  masked: readonly Candidate[],
  candidates: readonly Candidate[],
  oracles: {
    settlement?: SettlementOracle | undefined;
    givenName?: GivenNameOracle | undefined;
    notable?: NotabilityOracle | undefined;
    keeps?: (name: string) => boolean;
  } = {},
): Candidate[] {
  if (masked.length === 0 || !text.includes(", ")) return [];
  const { settlement, givenName, notable, keeps = () => false } = oracles;
  const added: Candidate[] = [];
  const noHalf = activeLists()?.wordsBesideAName ?? BUNDLED_WORDS_BESIDE_A_NAME;
  const isGiven = (name: string): boolean => givenName?.(name.split(" ")[0]!.toLowerCase()) ?? false;
  const isPlace = (name: string): boolean =>
    (settlement?.(name) ?? false) || firstLevelDivisions().has(placeKeepKey(name)) ||
    placeKeepNames("country").has(placeKeepKey(name));
  const overlaps = (half: Candidate) => (c: Candidate): boolean => half.start < c.end && c.start < half.end;
  for (const seed of masked) {
    if (seed.kind !== "NAME" && seed.kind !== "LOCATION") continue;
    // `leads`: the masked half is the surname, before the comma.
    for (const leads of [true, false]) {
      const comma = leads ? text.slice(seed.end, seed.end + 2) : text.slice(Math.max(0, seed.start - 2), seed.start);
      if (comma !== ", ") continue;
      const half = invertedHalf(text, seed, candidates, leads);
      if (half === null || masked.some(overlaps(half)) || added.some(overlaps(half))) continue;
      if (noHalf.has(fold(half.text)) || FRAME_WORDS.has(fold(half.text)) || FRAME_WORDS.has(fold(seed.text))) continue;
      const [surname, given] = leads ? [seed, half] : [half, seed];
      const capital = LIST_CAPITAL.test(half.text[0]!);
      // "with rough, quiet kids": a common word is a surname only beside one given name.
      if (
        !capital && isACommonLowerCaseWord(half.text) &&
        (leads || given.text.includes(" ") || isACommonLowerCaseWord(given.text))
      ) continue;
      if (matchAt(INVERTED_NAME_END, text, given.end) === null) continue;
      const before = text.slice(Math.max(0, surname.start - INVERTED_REACH), surname.start);
      if (INVERTED_PERSON_BEFORE.test(before)) {
        if (
          isNeverCapitalised(half.text) ||
          (isPlace(given.text) && !isGiven(given.text))
        ) continue;
      } else if (
        !INVERTED_ENTRY_OPENS.test(before) || !isGiven(given.text) || isPlace(given.text)
      ) {
        continue;
      } else if (
        // "Luckily, Kevin for once": a half no generator proposed needs its own entry.
        !candidates.some((c) => half.start === c.start && half.end === c.end) &&
        (isACommonLowerCaseWord(half.text) || matchAt(INVERTED_ENTRY_ENDS, text, given.end) === null)
      ) {
        continue;
      }
      const whole = `${given.text} ${surname.text}`;
      const famous = notable?.(whole) ?? false;
      // "with Kevin, goalie" is a noun about them; "jack, badou" is a famous person.
      if (
        isGiven(surname.text) && !isGiven(given.text) && !famous &&
        (!LIST_CAPITAL.test(given.text[0]!) || isACommonLowerCaseWord(given.text))
      ) continue;
      if (keeps(half.text) || keeps(whole)) continue;
      if (famous && !putsTheWriterBesideAnUncuedName(text, surname.start, given.end)) continue;
      added.push(half);
    }
  }
  return added;
}

/** The widest name proposed across `seed`'s comma, else one word cased as the seed is. */
function invertedHalf(
  text: string,
  seed: Candidate,
  candidates: readonly Candidate[],
  leads: boolean,
): Candidate | null {
  const at = leads ? seed.end + 2 : seed.start - 2;
  let half: Candidate | null = null;
  for (const c of candidates) {
    if ((leads ? c.start : c.end) !== at) continue;
    if (half === null || c.end - c.start > half.end - half.start) half = c;
  }
  if (half !== null) return { text: half.text, start: half.start, end: half.end, kind: "NAME" };
  const word = leads
    ? matchAt(INVERTED_WORD_AFTER, text, at)
    : INVERTED_WORD_BEFORE.exec(text.slice(Math.max(0, at - INVERTED_REACH), at));
  if (word === null || LIST_CAPITAL.test(word[0][0]!) !== LIST_CAPITAL.test(seed.text[0]!)) return null;
  const start = leads ? at : at - word[0].length;
  return { text: word[0], start, end: start + word[0].length, kind: "NAME" };
}

/**
 * A surname the sentence itself declares to be one: "my mom's maiden name was
 * Bora", "her last name used to be Montoya", "my last name is Ortiz". The cue is
 * syntax, not a lookup, so it masks whatever capitalised word follows. Graded
 * like the relation tie: "maiden name" and "used to be" are personal by
 * themselves; a plain "last name is" needs the writer's own "my"/"our", unless
 * the sentence dates the name to "before" something. Words are joined by spaces
 * only, so a newline ends the cue.
 */
const SURNAME_WORD = `[${UPPER}][${LETTER}'’-]*`;
const SURNAME_ANY = `[${LETTER}][${LETTER}'’-]*`;
const SURNAME_CUE = new RegExp(
  `(?<![${LETTER}])(?:(?:` +
    `[Mm]aiden +[Nn]ame(?: +(?:was|is)| *[:,\\-–—])(?: *(?:which|that|and +it) +(?:is|was))?` +
    `|(?:(?:[Ll]ast|[Ff]amily|[Mm]aiden|[Oo]ld|[Hh]er|[Mm]y +[Mm]om(?:'s|’s)) +[Nn]ame|[Ss]urname)` +
    ` +used +to +be` +
    `|(?:[Mm]om|[Mm]other|[Mm]um) +grew +up +as` +
    `|(?:grew +up|was +born|were +born) +with +(?:the|a|her|his|their|my|our)` +
    ` +(?:last|family|maiden) +name(?: *[:,\\-–—])?` +
    `|(?:[Mm]y|[Oo]ur) +(?:[${LOWER}][${LOWER}'’]* +){0,2}` +
    `(?:[Ll]ast +[Nn]ame|[Ss]urname) +(?:was|is)` +
    `) +(${SURNAME_ANY}(?: ${SURNAME_WORD})?)` +
    `|(?:[Ll]ast +[Nn]ame|[Ss]urname) +was +(` +
    `${SURNAME_ANY}(?: ${SURNAME_WORD})?) +before(?![${LETTER}])` +
    `|(?:` +
    `(?:[Kk]ept|[Kk]eeps|[Kk]eep) +(?:her|his|their|my|our) +(?:(?:old|original) +)?` +
    `(?:family|maiden|last|old)` +
    ` +name *[:,\\-–—]?` +
    `|[Nn]ame +before +(?:marriage|(?:she|he|they) +(?:got +)?married|the +wedding)` +
    ` +(?:was|is) *[:,\\-–—]?` +
    `|(?:still|was|is|called|named) +(?:[Mm]iss|[Mm]s\\.?|[Mm]rs\\.?)` +
    `) +(${SURNAME_ANY}(?: ${SURNAME_WORD})?)` +
    `|(?:was|were) +born +(${SURNAME_ANY})` +
    `(?=,? +(?:and|but) +(?:took|changed|kept|became|then))` +
    `|(?:was|were|used +to +be) +an? +(${SURNAME_ANY})` +
    ` +before +(?:she|he|they) +(?:(?:got +)?married|(?:was|became) +an? +[${LETTER}])` +
    `|(?:was|were) +an? +(${SURNAME_ANY}) +first(?![${LETTER}])` +
    `(?=[^.!?\\n]{0,40}?(?<![${LETTER}])(?:[Mm]om|[Mm]other|[Mm]um)(?![${LETTER}]))` +
    `|married,? +(?:my +(?:mom|mother|mum)|she) +was +an? +(${SURNAME_ANY})` + `)`,
  "gdu",
);

/**
 * Surname cues that hold only in a sentence about a mother or a marriage: "before my mom
 * married my dad, her last name was king", "everybody knew her as the youngest khurana
 * girl". Without that sentence, "his last name is Capulet" is a book report.
 */
const SURNAME_CUE_IN_CONTEXT = new RegExp(
  `(?<![${LETTER}])(?:(?:[Hh]er|[Hh]is|[Tt]heir) +(?:(?:old|original|real) +)?` +
    `(?:last|family|maiden) +name +(?:was|is) *[:,\\-–—]? *(${SURNAME_ANY})` +
    `|(?:as|was|were|is|of) +(?:the +|one +of +the +)?` +
    `(?:(?:youngest|oldest|eldest|middle|only|little|baby|last|first) +)?(${SURNAME_ANY})` +
    ` +(?:girls?|sisters?|kids?|children|family|clan|household)(?![${LETTER}])` + `)`,
  "gdu",
);
/**
 * Frames that name the mother's surname outright, so a lowercase one is masked even when it is an
 * English word ("brown", "mall"): a maiden-name label with words before its colon ("maiden name of
 * mother: berry"), "on mom's side, the dorham family", and a word the sentence then calls her old
 * name ("the answer is mall, because that is my mom's old family name"), and a last name the
 * sentence dates to a marriage ("before she got married my mom's last name was petty").
 */
const SURNAME_STRONG = new RegExp(
  `(?<![${LETTER}])(?:[Mm]aiden +[Nn]ame[^:\\n.!?]{1,30}?: *(${SURNAME_ANY})(?![${LETTER}])` +
    `|(?:side|family),? +the +(${SURNAME_ANY}) +family(?![${LETTER}])` +
    `|(${SURNAME_ANY}),? +(?:because +|since +|as +)?(?:that|which|it)` +
    `(?:'s|’s| +is| +was) +(?:my +|her +)?(?:mom|mother|mum)(?:'s|’s) +(?:(?:old|original|first)` +
    ` +)?(?:family|maiden|last) +name(?![${LETTER}])` +
    `|[Bb]efore +(?:she|he|they) +(?:got +)?married[^.!?\\n]{0,40}?(?:last|family|maiden) +name` +
    ` +(?:was|is) *[:,\\-–—]? *(${SURNAME_ANY})(?![${LETTER}])` + `)`,
  "gdu",
);
/** "my mom was born a valdivia": a surname at birth, in a sentence about a mother or a marriage. */
const BORN_A_SURNAME = new RegExp(
  `(?<![${LETTER}])(?:was|were) +born +an? +(${SURNAME_ANY})(?![${LETTER}])`,
  "gdu",
);
/** Words, lowercased, one of which every SURNAME_CUE alternative holds. */
const SURNAME_CUE_WORDS = ["name", "grew", "born", "married", "mom", "mum", "mother", " miss", " ms", " mrs"];
const MOTHER_OR_MARRIAGE =
  /(?<![a-z])(?:mom|mother|mum|mama|grandma|grandmother|married|marriage|wedding|maiden)(?![a-z])/iu;

/** The only non-ASCII characters a caseless pattern matches to an ASCII letter. */
const FOLD_ONTO_ASCII = /[\u0130\u0131\u017f\u212a]/gu;
const FOLD_TARGET: Readonly<Record<string, string>> = { "\u0130": "i", "\u0131": "i", "\u017f": "s", "\u212a": "k" };
/** `text` lowered after those characters, so a word a caseless match spells is in the copy as written. */
function foldedForGates(text: string): string {
  return text.replace(FOLD_ONTO_ASCII, (c) => FOLD_TARGET[c]!).toLowerCase();
}
const hasAny = (text: string, words: readonly string[]): boolean => words.some((w) => text.includes(w));

/** What every SURNAME_CUE alternative spells, on the lowered text, beyond the words {@link surnameCuePossible} checks alone. */
const SURNAME_CUE_LITERALS = [
  /used +to +be/, /grew +up +as/, /name +(?:was|is|before)/,
  /with +(?:the|a|her|his|their|my|our) +(?:last|family|maiden) +name/,
  /ke(?:pt|eps?) +(?:her|his|their|my|our)/, /m(?:iss|rs|s)[. ]/,
  /before +(?:she|he|they) +(?:was|became) +an? /,
];
/** False only when no SURNAME_CUE alternative can match: each needs one of these. */
function surnameCuePossible(lowered: string): boolean {
  return hasAny(lowered, ["maiden", "born", "married"]) ||
    (lowered.includes("first") && hasAny(lowered, ["mom", "mother", "mum"])) ||
    SURNAME_CUE_LITERALS.some((r) => r.test(lowered));
}
/**
 * "was a X before she was a Smith" names a role as often as a surname, so X keeps the
 * English-word filter even when capitalised ("a Teacher before she was a Principal").
 */
const BEFORE_A_ROLE = /before +(?:she|he|they) +(?:was|became) +an? +\S+$/;

const SURNAME_STRONG_MOTHERS = /(?:mom|mother|mum)['’]s +(?:(?:old|original|first) +)?(?:family|maiden|last) +name/;
const NAME_LABEL_WORDS = ["Name", "Guardian", "Parent", "Mother", "Father", "Contact", "Member", "Partner"];

/** The sentence holding `text[start:end]`: from the last terminator before to the next. */
function sentenceText(text: string, start: number, end: number): string {
  const head = Math.max(...[".", "!", "?", "\n"].map((c) => (start === 0 ? -1 : text.lastIndexOf(c, start - 1)))) + 1;
  const tails = [".", "!", "?", "\n"].map((c) => text.indexOf(c, end)).filter((i) => i >= 0);
  return text.slice(head, tails.length > 0 ? Math.min(...tails) : text.length);
}

/** Lower-case words after a surname cue that describe the name rather than give it. */
const SURNAME_NOT_WORDS: ReadonlySet<string> = new Set(["hyphenated", "spelled", "spelt", "pronounced"]);

/**
 * The slot a maiden-name cue governs, wherever it sits: beside the cue ("maiden name is
 * young", "name at birth: Long"), the answer turn of a question ("Q: Mother's maiden
 * name?\nA: Trotsky"), a clause later ("what is your moms maiden name and i put macron"),
 * or before it ("grew up as a Leopardi (that's her maiden name)"). The cue asserts a
 * surname, so fame and the English-word lists do not apply in the slot: only a function
 * word or a word that describes a name (MAIDEN_SLOT_NOT_NAMES) is kept. Each shape is its
 * own scan, so one shape's miss cannot consume the text another needs; the cue-before-name
 * connectors (dash, "is", comma) start differently, so they share one.
 */
const MAIDEN_CUE = "(?:maiden +name|name +at +birth)";
const MAIDEN_MOTHERS = "(?:mom|mother|mum)(?:'s|’s|s)";
const MAIDEN_POSS = `(?:(?:her|his|their|my|our|your)(?: +${MAIDEN_MOTHERS})?|${MAIDEN_MOTHERS}|the)`;
const MAIDEN_HEDGE = "(?:actually|just|still|also|probably|originally|now|really|spelled|spelt)";
const MAIDEN_SAYS = "(?:that['’]s|that +(?:is|was)|which +(?:is|was)|it['’]s|it +(?:is|was))";
const MAIDEN_SLOT: readonly RegExp[] = [
  `(?<![a-z])${MAIDEN_CUE}[^:\\n.!?]{0,30}?:[ \\t]*(?:\\r?\\n[ \\t]*)?(${SURNAME_ANY})(?![${LETTER}]| *:)`,
  `(?<![a-z])${MAIDEN_CUE}(?: *[\\-–—] *| +(?:is|was)(?: +${MAIDEN_HEDGE})? *[,\\-–—]? *` +
    `| *, *(?:(?:which|that|and +it) +(?:is|was) +)?)(${SURNAME_ANY})`,
  `(?<![a-z])ke(?:pt|eps?) +(?:her|his|their|my|our) +(?:(?:old|original) +)?maiden +name +(${SURNAME_ANY})`,
  `(?<![a-z])${MAIDEN_CUE}[^\\n]{0,40}\\?[ \\t]*(?:\\r?\\n[ \\t]*){0,3}(?:a|answer|ans|my +answer)` +
    `[ \\t]*[:.)\\-–—][ \\t]*(${SURNAME_ANY})`,
  `(?<![a-z])${MAIDEN_CUE}[^.!?\\n]{0,40}?(?<![a-z])(?:i|we) +(?:typed|put|wrote|entered` +
    `|said|answered|chose|picked|used|gave)(?: +(?:in|down))? +(${SURNAME_ANY})`,
  `(?<![${LETTER}])(${SURNAME_ANY}) *(?:\\( *(?:${MAIDEN_SAYS} *(?:${MAIDEN_POSS} +)?|${MAIDEN_POSS} +)` +
    `|, *${MAIDEN_SAYS} *(?:${MAIDEN_POSS} +)?)maiden +name(?= *[).,;:!?\\r\\n]|$)`,
  `(?<![${LETTER}])(${SURNAME_ANY}) +(?:that['’]s|which +(?:is|was)|is|was) +${MAIDEN_POSS} +maiden +name`,
].map((p) => new RegExp(p, "gdiu"));

/** Words a maiden-name slot holds that describe the name rather than give it. */
const MAIDEN_SLOT_NOT_NAMES: ReadonlySet<string> = new Set([
  ...SURNAME_NOT_WORDS,
  "different", "same", "secret", "unknown", "unusual", "weird", "funny", "unique", "special",
  "cool", "complicated", "common", "rare", "private", "blank", "wrong", "correct", "fake",
  "real", "important", "easy", "hard", "confidential", "nothing", "none", "idk", "something",
  "whatever", "pretty", "beautiful", "interesting", "changed", "required", "optional",
  "available", "male", "female", "mom", "dad", "mother", "father", "mum", "of", "on", "at",
  "for", "to", "from", "with", "by", "as", "also", "probably", "originally", "now", "really",
  "spelled", "spelt",
]);
const MAIDEN_SLOT_DESCRIBES = / +(?:to|than)(?![a-z])/iy;

/** Every surname a maiden-name cue governs, beside it, after it or in its answer turn. */
export function maidenSlotSurnames(text: string): Candidate[] {
  const lowered = text.toLowerCase();
  if (!lowered.includes("maiden") && !lowered.includes("at birth")) return [];
  const found: Candidate[] = [];
  for (const rx of MAIDEN_SLOT) {
    for (const m of text.matchAll(rx)) {
      const [start, end] = m.indices![1]!;
      const word = text.slice(start, end);
      const folded = fold(word);
      MAIDEN_SLOT_DESCRIBES.lastIndex = end;
      if (folded.length < 2 || isNeverCapitalised(word) || MAIDEN_SLOT_NOT_NAMES.has(folded) ||
          folded === "maiden" || folded === "name" || MAIDEN_SLOT_DESCRIBES.test(text)) continue;
      if (!found.some((f) => f.start === start && f.end === end)) {
        found.push({ text: word, start, end, kind: "NAME" });
      }
    }
  }
  return found;
}

/** Whether a cue's lower-case `word` reads as a surname, not an English word. */
function isCuedSurname(word: string): boolean {
  const folded = fold(word);
  return !(isStop(word) || COMMON_LOWER_CASE.has(folded) || SURNAME_NOT_WORDS.has(folded));
}

/** Python's `str.isupper()` for the one Latin letter a cue's surname starts with. */
function startsUpper(ch: string): boolean {
  return ch === ch.toUpperCase() && ch !== ch.toLowerCase();
}

/**
 * A form field that holds a person's name, written with capitals: "Parent/Guardian: Juan Antonio
 * Iribarren". The value's capitals are forced after a label, so no corroboration is owed; a field
 * names someone in the writer's life, so a namesake is masked too.
 */
const NAME_LABEL = new RegExp(
  `(?:^|(?<=[\\n.!?])[ \\t]*)[ \\t]*(?:[A-Z][a-z]*[ /]+){0,3}?` +
    `(?:Name|Guardian|Parent|Mother|Father|Contact|Members?|Partners?)[ \\t]*:[ \\t]*` +
    `(${SURNAME_WORD}(?: (?!${SURNAME_WORD}[ \\t]*:)${SURNAME_WORD}){0,3})` +
    `(?![${LETTER}])`,
  "gdu",
);

/**
 * Every capitalised name a form's person label holds, as NAME candidates. A title is no name: a
 * run holding a stop word ("Name: The Giver") is skipped.
 */
export function labelledNames(text: string): Candidate[] {
  const found: Candidate[] = [];
  if (!text.includes(":") || !hasAny(text, NAME_LABEL_WORDS)) return found;
  for (const m of text.matchAll(NAME_LABEL)) {
    if (m[1]!.split(" ").some((w) => isStop(w))) continue;
    const [start, end] = m.indices![1]!;
    found.push({ text: m[1]!, start, end, kind: "NAME" });
  }
  return found;
}

/** Every surname a maiden-name or last-name cue declares, as NAME candidates. */
export function cuedSurnames(text: string): Candidate[] {
  const found: Candidate[] = [];
  const lowered = text.toLowerCase();
  const folded = foldedForGates(text);
  // Each scan's cue words must be somewhere in the text before the scan can match.
  const contextual = hasAny(folded, ["mom", "mother", "mum", "mama", "grandma", "marri", "wedding", "maiden"]) &&
      MOTHER_OR_MARRIAGE.test(text)
    ? [SURNAME_CUE_IN_CONTEXT, BORN_A_SURNAME].flatMap((r) => [...text.matchAll(r)]).filter((m) =>
      MOTHER_OR_MARRIAGE.test(sentenceText(text, m.index, m.index + m[0].length)))
    : [];
  // Each alternative's own words: "maiden" before a colon, "family", "married", or a mother's name.
  const strong = (text.includes("aiden") && text.includes(":")) || text.includes("family") ||
      lowered.includes("married") || SURNAME_STRONG_MOTHERS.test(lowered)
    ? [...text.matchAll(SURNAME_STRONG)]
    : [];
  const cued = SURNAME_CUE_WORDS.some((w) => lowered.includes(w)) && surnameCuePossible(lowered)
    ? [...text.matchAll(SURNAME_CUE)]
    : [];
  for (const m of [...strong, ...cued, ...contextual]) {
    // The first group that matched; `indices` carries where, whatever follows it.
    let group = 1;
    while (m[group] === undefined) group++;
    let [start, end] = m.indices![group]!;
    if (strong.includes(m)) {
      if (isStop(m[group]!) || SURNAME_NOT_WORDS.has(fold(m[group]!))) continue;
    } else if (!startsUpper(text[start]!)) {
      // Lower case: one word, and only one that is no English word.
      end = start + m[group]!.split(" ")[0]!.length;
      if (!isCuedSurname(text.slice(start, end))) continue;
    } else if (BEFORE_A_ROLE.test(m[0]) && !isCuedSurname(m[group]!)) {
      continue;
    }
    if (!found.some((f) => f.start === start && f.end === end)) {
      found.push({ text: text.slice(start, end), start, end, kind: "NAME" });
    }
  }
  for (const c of maidenSlotSurnames(text)) {
    if (!found.some((f) => f.start <= c.start && c.end <= f.end)) found.push(c);
  }
  return found;
}

/**
 * A place the writer says they were born in, grew up in or come from: "I was
 * born in Murphyfurt", "I'm originally from Toledo, Ohio", "my hometown is
 * Kearney". The cue is first-person syntax, so it masks the capitalised run
 * after it as a LOCATION whatever the oracles think of it. Only the gazetteer's
 * `place` tier (a country or state) is kept, and so is a month ("born in May").
 * "Lincoln was born in …" is a biography, so the cue needs "I", "we", "my" or
 * "our". Words are joined by single spaces and "." joins nothing but
 * St./Ft./Mt., so "Toledo. Then" stays "Toledo".
 */
const PLACE_WORD = `(?:(?:St|Ft|Mt)\\. +)?[${UPPER}][${LETTER}'’-]*`;
const PLACE_CUE_HEAD =
  `(?<![${LETTER}])(?:` +
    `(?:[Ii]|[Ww]e) +(?:was|were) +(?:born(?: +and +raised)?|raised) +in` +
    `|(?:[Ii]|[Ww]e) +grew +up +in` +
    `|(?:[Ii]|[Ww]e) +(?:live|lived|have +lived|am +living|are +living) +in` +
    `|(?:[Ii]'m|[Ii]’m|[Ii] +am|[Ii] +was|[Ww]e're|[Ww]e’re|[Ww]e +are|[Ww]e +were)` +
    ` +(?:originally +)?from` +
    `|(?:[Mm]y|[Oo]ur) +(?:family|parents|ancestors?) +(?:is|are|was|were|came|comes|come)` +
    ` +(?:originally +)?from` +
    `|(?:[Mm]y|[Oo]ur) +(?:hometown|home +town|birthplace|birth +place) +(?:is|was)(?: +in)?` +
    `|(?:[Mm]y|[Oo]ur) +(?:very +)?(?:first|old|original|childhood|baby|real)` +
    ` +(?:home|house|apartment|town) +(?:is|was)(?: +in)?` +
    `|(?:[Bb]irth ?[Pp]lace|[Pp]lace +of +[Bb]irth|[Hh]ome ?[Tt]own) *:` +
    `|(?:[Mm]y|[Oo]ur) +(?:mom|mother|mum|dad|father|parents) +had +(?:me|us) +in` +
    `|(?:[Ii]|[Ww]e) +(?:was|were) +(?:a +baby|babies|little|tiny) +in` +
    `|(?:[Ii]|[Ww]e) +(?:first +)?opened +(?:my|our) +eyes +in` +
    `|[Ww]here +(?:[Ii]|we) +(?:am|are|come|came) +from +[^.!?\\n]{0,30}?(?:[Ii]|[Ww]e)` +
    ` +(?:say|said|tell +(?:them|people)|answer|reply)` +
    `(?! +(?:[Hh]ello|[Hh]i|[Hh]ey|[Hh]ola|[Bb]ye|[Gg]oodbye|[Hh]owdy)(?![a-z]))` +
    `|[Ww]here +(?:was|were) +(?:[Ii]|we|you) +born *[?:!]` +
    `(?= +(?!(?:[Aa]n?|[Tt]he|[Ii]n|[Aa]t|[Oo]n|[Mm]y|[Oo]ur|[Tt]his|[Tt]hat)(?![a-z])))` +
    `)`;
const PLACE_CUE = new RegExp(`${PLACE_CUE_HEAD} +(${PLACE_WORD}(?: ${PLACE_WORD}){0,2})`, "gu");

// Python's `(?i:...)` spelled out: JavaScript has no scoped flag before Node 23. The
// extras are the characters Python's IGNORECASE also folds onto a letter (dotted/dotless
// i, long s, Kelvin and Angstrom signs, capital sharp s, Y with diaeresis).
const CASELESS_EXTRAS: Readonly<Record<string, string>> = { i: "\u0130\u0131", s: "\u017f", k: "\u212a" };
const CASELESS_LETTER_EXTRAS = "\u0130\u0131\u017f\u0178\u1e9e\u212a\u212b";

/** `source` with each letter matching either case, as Python's IGNORECASE reads it. */
function caseless(source: string): string {
  let out = "";
  for (let i = 0; i < source.length; i += 1) {
    const ch = source[i]!;
    if (ch === "\\") {
      out += ch + source[i + 1]!;
      i += 1;
    } else if (ch === "[") {
      const close = source.indexOf("]", i);
      const body = source.slice(i + 1, close);
      const extras = /^[A-Za-z]{2}$/.test(body)
        ? (CASELESS_EXTRAS[body[0]!.toLowerCase()] ?? "")
        : body.startsWith("A-Z") ? CASELESS_LETTER_EXTRAS : "";
      out += `[${body}${extras}]`;
      i = close;
    } else if (/[A-Za-z]/.test(ch)) {
      out += `[${ch.toLowerCase()}${ch.toUpperCase()}${CASELESS_EXTRAS[ch.toLowerCase()] ?? ""}]`;
    } else out += ch;
  }
  return out;
}

/** The same cues before a place written in lowercase ("i was born in boise"); see {@link lowercasePlaceSpan}. */
const PLACE_WORD_LC = `[${LOWER}][${LOWER}'’-]*`;
const PLACE_CUE_LC = new RegExp(
  `${caseless(PLACE_CUE_HEAD)} +(${PLACE_WORD_LC}(?: ${PLACE_WORD_LC}){0,2})`,
  "gu",
);
/** Any cue head in either case. Every cue match opens with one, so a text without one skips both cue scans. */
const PLACE_CUE_HEAD_ANY = new RegExp(caseless(PLACE_CUE_HEAD), "u");
/**
 * What every trailing frame below holds, in either case, so a text without it skips both trailing
 * scans: "is my home…", "where i was born", "where my life started", "where it all began".
 */
const PLACE_TRAIL_FRAME = new RegExp(
  caseless(
    "(?:is|was) +(?:my|our) +(?:home|birth)|(?:where|that) +(?:i|we) +(?:was|were) +born" +
      "|where +(?:my|our) +(?:life|lives) +(?:start|began|begin)|where +it +all +(?:started|began)",
  ),
  "u",
);
const PLACE_TRAIL_LC = new RegExp(
  `(?<![${LETTER}])(${PLACE_WORD_LC}(?: ${PLACE_WORD_LC}){0,2})` +
    `(?=(?:, +${PLACE_WORD_LC}(?: ${PLACE_WORD_LC})?)?,? +(?:` +
    `(?:is|was) +(?:my|our) +(?:hometown|home +town|home|birthplace|birth +place)(?![${LETTER}])` +
    `|(?:is|was) +(?:the|a) +[^.!?\\n]{0,30}?(?:where|that) +(?:i|we) +(?:was|were) +born` +
    `|(?:where|that) +(?:i|we) +(?:was|were) +born` +
    `|(?:is|was) +where +(?:(?:my|our) +(?:life|lives) +(?:started|began|begins|starts)` +
    `|(?:i|we) +(?:was|were) +born|it +all +(?:started|began))` +
    `))`,
  "gu",
);

/** A parallel participle after "Born in X," shares its subject: "born in boise, raised in texas". */
const BORN_LEAD_GOES_ON = "(?:and +)?(?:[Rr]aised|[Gg]rew +up|[Mm]oved|[Ll]ived)";
/** A sentence that opens "Born in X," and goes on as the writer ("Born in Boise, I ..."). */
const PLACE_BORN_LEAD = new RegExp(
  `(?<![${LETTER}] )(?<![${LETTER}])[Bb]orn(?: +and +raised)? +in +(` +
    `${PLACE_WORD}(?: ${PLACE_WORD}){0,2})(?=, +(?:I|[Ww]e|${BORN_LEAD_GOES_ON})(?![${LETTER}]))`,
  "gu",
);
const PLACE_BORN_LEAD_LC = new RegExp(
  `(?<![${LETTER}] )(?<![${LETTER}])[Bb]orn(?: +and +raised)? +in +(` +
    `${PLACE_WORD_LC}(?: ${PLACE_WORD_LC}){0,2})(?=, +(?:[Ii]|[Ww]e|${BORN_LEAD_GOES_ON})(?![${LETTER}]))`,
  "gu",
);
/** What opens a trailing cue but is no place: "This is my hometown", "Mom is my home". */
const NOT_A_TRAIL_PLACE: ReadonlySet<string> = new Set(
  ["this", "that", "it", "here", "there", "which", "what", "where"],
);
/** Whether a trailing cue's one-word run is a pronoun or a common word ("This", "Mom"). */
const isNoTrailPlace = (run: string): boolean =>
  !run.includes(" ") && (NOT_A_TRAIL_PLACE.has(run.toLowerCase()) || isACommonLowerCaseWord(run.toLowerCase()));

/** Words that lead a town's name but are ordinary words alone ("new lisa"): one may open a lowercase place. */
const PLACE_PREFIXES_LC: ReadonlySet<string> = new Set([
  "north", "south", "east", "west", "new", "port", "lake", "fort", "mount", "saint",
  "san", "santa", "los", "las", "el",
]);

/** The same place with its cue after it: "Toledo is the town where I was born". */
const PLACE_TRAIL = new RegExp(
  `(?<![${LETTER}])(${PLACE_WORD}(?: ${PLACE_WORD}){0,2})` +
    `(?=(?:, +${PLACE_WORD}(?: ${PLACE_WORD})?)?,? +(?:` +
    `(?:is|was) +(?:my|our) +(?:hometown|home +town|home|birthplace|birth +place)(?![${LETTER}])` +
    `|(?:is|was) +(?:the|a) +[^.!?\\n]{0,30}?(?:where|that) +(?:I|we) +(?:was|were) +born` +
    `|(?:where|that) +(?:I|i|[Ww]e) +(?:was|were) +born` +
    `|(?:is|was) +where +(?:(?:my|our) +(?:life|lives) +(?:started|began|begins|starts)` +
    `|(?:I|i|[Ww]e) +(?:was|were) +born|it +all +(?:started|began))` +
    `))`,
  "gu",
);

/** How far up the place hierarchy a first-person birth or origin cue keeps a place. */
export const PLACE_KEEP_LEVELS = ["state", "country", "none"] as const;
export type PlaceKeepLevel = (typeof PLACE_KEEP_LEVELS)[number];
export const DEFAULT_PLACE_OF_BIRTH_KEEP: PlaceKeepLevel = "state";

/** `level` folded to one of {@link PLACE_KEEP_LEVELS}, or a RangeError (TypeError for a non-string). */
export function checkPlaceOfBirthKeep(level: unknown): PlaceKeepLevel {
  const valid = PLACE_KEEP_LEVELS.join(", ");
  if (typeof level !== "string") {
    throw new TypeError(`placeOfBirthKeep must be a string, one of ${valid}; got ${level === null ? "null" : typeof level}`);
  }
  const folded = level.toLowerCase();
  if (!(PLACE_KEEP_LEVELS as readonly string[]).includes(folded)) {
    throw new RangeError(`placeOfBirthKeep ${JSON.stringify(level)} is not one of ${valid}`);
  }
  return folded as PlaceKeepLevel;
}

let placeKeepSets: Record<PlaceKeepLevel, ReadonlySet<string>> | undefined;

/** The lexicon keys (lower case, `_` between words) a cue keeps at `level`. */
export function placeKeepNames(level: PlaceKeepLevel): ReadonlySet<string> {
  if (placeKeepSets === undefined) {
    const countries = loadLexicon(PLACE_COUNTRIES_LIST);
    placeKeepSets = {
      none: new Set<string>(),
      country: countries,
      state: new Set([...countries, ...loadLexicon(PLACE_US_CA_LIST)]),
    };
  }
  return placeKeepSets[level];
}

/** How a place's text is looked up in {@link placeKeepNames}. */
export function placeKeepKey(text: string): string {
  return text.toLowerCase().replaceAll("\u2019", "'").replaceAll(" ", "_");
}

/** Months, which follow "born in" as often as places do. */
const MONTHS = new Set([
  "january", "february", "march", "april", "may", "june", "july", "august",
  "september", "october", "november", "december",
  "jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec",
]);

/** The words every PLACE_CUE alternative contains; a text with none skips the regex. */
const PLACE_CUE_WORDS = ["born", "eyes", "raised", "grew", "from", "home", "live", "living", "birth", "Birth", "Home", "lace of",
  "had me", "had us", "baby", "babies", "little", "tiny", "started", "began", "begins", "starts"];

/**
 * What follows a kept-level place and makes it a city of the same name instead:
 * ", <state or postal code>" ("New York, NY"), or a trailing cue that calls it a
 * town. Mirrors Python's `_place_reads_as_a_city`.
 */
const PLACE_THEN_DIVISION = new RegExp(
  `^,? +(${PLACE_WORD}(?: ${PLACE_WORD}){0,2})(?![${LETTER}])`,
  "u",
);
const PLACE_THEN_TOWN = new RegExp(
  `^,? +(?:is|was) +(?:the|a|my|our) +(?:[${LOWER}]+ +){0,3}?` +
    `(?:town|city|village|hometown)(?![${LETTER}])`,
  "u",
);
/** {@link PLACE_IS_A_TOWN}'s frame anywhere in a text, so a text without it skips that scan. */
const PLACE_TOWN_FRAME = new RegExp(
  ` +(?:is|was) +(?:the|a|my|our) +(?:[${LOWER}]+ +){0,3}?(?:town|city|village|hometown)(?![${LETTER}])`,
  "u",
);

let firstLevel: ReadonlySet<string> | undefined;

/** The first-level divisions (states, provinces), read once: a per-call read cost 4 ms an essay. */
function firstLevelDivisions(): ReadonlySet<string> {
  firstLevel ??= loadLexicon(PLACE_FIRST_LEVEL_LIST);
  return firstLevel;
}

/** True when what follows `place` says it is a city, not the division it is named like. */
function placeReadsAsACity(text: string, place: Candidate): boolean {
  const rest = text.slice(place.end, place.end + 80);
  if (PLACE_THEN_TOWN.test(rest)) return true;
  const m = PLACE_THEN_DIVISION.exec(rest);
  if (m === null || !rest.startsWith(",")) return false;
  const divisions = firstLevelDivisions();
  // The longest prefix that names a division ("Savannah, Georgia" counts though
  // Georgia is also a country); a country alone after it ("Ohio, USA") does not.
  const words = m[1]!.split(" ");
  for (let n = words.length; n > 0; n--) {
    if (divisions.has(placeKeepKey(words.slice(0, n).join(" ")))) return true;
  }
  return false;
}

/** A lowercase word no dictionary or stop list holds, so it reads as a name. */
function lowercasePlaceWord(word: string): boolean {
  const folded = fold(word);
  return folded.length >= 2 && !isStop(word) && !COMMON_LOWER_CASE.has(folded) && !MONTHS.has(folded);
}

/** Verbs that take a place as their object and are missing from the word lists ("i miss tulsa where i was born"). */
const PLACE_OBJECT_VERBS_LC: ReadonlySet<string> = new Set([
  "miss", "missed", "misses", "love", "loved", "visit", "visited", "left", "leave", "remember",
]);

/**
 * Which of a cue's lowercase words are the place, as a `[first, last + 1]` word range.
 * Before the cue the place ends the run, so the range is read from the right; after it
 * the place opens the run.
 */
function lowercasePlaceSpan(words: string[], trailing: boolean): readonly [number, number] | null {
  let good = words.map(lowercasePlaceWord);
  if (trailing) {
    good = good.map((g, i) => g && !PLACE_OBJECT_VERBS_LC.has(fold(words[i]!)));
    if (!good[good.length - 1]) return null;
    let first = words.length - 1;
    while (first > 0 && (good[first - 1]! || PLACE_PREFIXES_LC.has(fold(words[first - 1]!)))) first -= 1;
    // A prefix may lead a place, not stand alone at its edge.
    while (first < words.length - 1 && !good[first]) first += 1;
    return [first, words.length];
  }
  const first = !good[0] && words.length > 1 && PLACE_PREFIXES_LC.has(fold(words[0]!)) ? 1 : 0;
  let last = first;
  while (last < words.length && good[last]) last += 1;
  return last > first ? [0, last] : null;
}

/**
 * A lowercase town before ", <state or province by name>": "lubbock, texas", "sioux
 * falls, south dakota", in a sentence about the writer ("i", "my", "we", "our"): a
 * source's "fire in lakehurst, new jersey" stays. The town is read from the right like a
 * trailing cue's run; a postal code or a common word ("al", "me") is no division.
 */
const CITY_DIVISION_LC = new RegExp(
  `(?<![${LETTER}])(${PLACE_WORD_LC}(?: ${PLACE_WORD_LC}){0,2}), +` +
    `(${PLACE_WORD_LC}(?: ${PLACE_WORD_LC}){0,2})(?![${LETTER}])`,
  "gu",
);
/**
 * What follows each comma, read the way CITY_DIVISION_LC's second group reads it. Its literal
 * comma lets the engine jump between commas, so a text whose commas precede no division skips
 * the scan, which tries every word.
 */
const AFTER_COMMA_LC = new RegExp(`, +(${PLACE_WORD_LC}(?: ${PLACE_WORD_LC}){0,2})(?![${LETTER}])`, "gu");
const FIRST_PERSON_LC = /(?<![a-z'’])(?:i|my|me|we|our|us)(?![a-z'’])/u;

const firstWordsOf = new WeakMap<ReadonlySet<string>, ReadonlySet<string>>();
/** The key of each division's first word: a run whose first word is none of them names none. */
function divisionFirstWords(divisions: ReadonlySet<string>): ReadonlySet<string> {
  let firsts = firstWordsOf.get(divisions);
  if (firsts === undefined) {
    firsts = new Set([...divisions].map((d) => d.split("_")[0]!));
    firstWordsOf.set(divisions, firsts);
  }
  return firsts;
}

/** The longest leading words of `run` that name a first-level division, if any. */
function divisionOpening(run: string, divisions: ReadonlySet<string>): string | null {
  const after = run.split(" ");
  if (!divisionFirstWords(divisions).has(placeKeepKey(after[0]!))) return null;
  for (let n = after.length; n > 0; n -= 1) {
    const d = after.slice(0, n).join(" ");
    if (divisions.has(placeKeepKey(d))) return d;
  }
  return null;
}
/** Ordinary words that end a town's name ("sioux falls", "palm springs"). */
const TOWN_TAILS_LC: ReadonlySet<string> = new Set([
  "falls", "springs", "city", "beach", "heights", "park", "rapids", "creek", "rock",
  "bluffs", "harbor", "valley", "hills", "island", "point", "junction", "grove", "ridge", "bay",
]);

/** The division `run` opens with, unless a postal code or a common word ("al", "me"). */
function divisionNamed(run: string, divisions: ReadonlySet<string>): string | null {
  const named = divisionOpening(run, divisions);
  if (named === null || named.length < 3 || isStop(named) ||
    (!named.includes(" ") && isACommonLowerCaseWord(named))) return null;
  return named;
}

/** Every lowercase town written before its state or province, as LOCATION candidates. */
function lowercaseCityDivisions(text: string): Candidate[] {
  if (!text.includes(", ")) return [];
  const divisions = firstLevelDivisions();
  const found: Candidate[] = [];
  if (![...text.matchAll(AFTER_COMMA_LC)].some((m) => divisionNamed(m[1]!, divisions) !== null)) return found;
  for (const m of text.matchAll(CITY_DIVISION_LC)) {
    if (divisionNamed(m[2]!, divisions) === null ||
      !FIRST_PERSON_LC.test(sentenceText(text, m.index!, m.index! + m[0].length))) continue;
    const words = m[1]!.split(" ");
    const tail = words.length > 1 && TOWN_TAILS_LC.has(fold(words[words.length - 1]!));
    const span = lowercasePlaceSpan(tail ? words.slice(0, -1) : words, true);
    if (span === null) continue;
    const start = m.index! + words.slice(0, span[0]).reduce((n, w) => n + w.length + 1, 0);
    const end = tail ? m.index! + m[1]!.length : start + words.slice(span[0], span[1]).join(" ").length;
    found.push({ text: text.slice(start, end), start, end, kind: "LOCATION" });
  }
  return found;
}

/**
 * A place the sentence goes to or visits, when it later says that is where the writer was born:
 * "we drove back to biloxi last summer to see where i was born".
 */
const PLACE_GONE_TO = new RegExp(
  `(?<![${LETTER}])(?:back +to|return(?:ed)? +to|visit(?:ed)?|went +to|go +to|in)` +
    ` +(${PLACE_WORD}(?: ${PLACE_WORD}){0,2}|${PLACE_WORD_LC}(?: ${PLACE_WORD_LC}){0,2})`,
  "gu",
);
const WHERE_BORN_LATER = new RegExp(caseless("(?:where|that) +(?:i|we) +(?:was|were) +born"), "gu");
/**
 * A place the sentence calls a town, in a sentence about the writer or their family: "my grandfather
 * always says that lake adamfurt is the best town in the world".
 */
const PLACE_IS_A_TOWN = new RegExp(
  `(?<![${LETTER}])(${PLACE_WORD}(?: ${PLACE_WORD}){0,2}|${PLACE_WORD_LC}` +
    `(?: ${PLACE_WORD_LC}){0,2}) +(?:is|was) +(?:the|a|my|our) +(?:[${LOWER}]+ +){0,3}?` +
    `(?:town|city|village|hometown)(?![${LETTER}])`,
  "gu",
);

/** Places a sentence ties to the writer from further off than a cue's own frame. */
function sentenceScopedPlaces(text: string): Candidate[] {
  const found: Candidate[] = [];
  for (const [r, needsLater] of [[PLACE_GONE_TO, true], [PLACE_IS_A_TOWN, false]] as const) {
    // Each frame's own words must be somewhere in the text before its scan can match.
    const frame = needsLater ? WHERE_BORN_LATER : PLACE_TOWN_FRAME;
    frame.lastIndex = 0;
    const framed = needsLater ? text.toLowerCase().includes("born") : hasAny(text, ["town", "city", "village"]);
    if (!framed || !frame.test(text)) continue;
    for (const m of text.matchAll(r)) {
      const sentence = sentenceText(text, m.index!, m.index! + m[0].length);
      const groupEnd = r === PLACE_GONE_TO ? m.index! + m[0].length : m.index! + m[1]!.length;
      if (needsLater) {
        WHERE_BORN_LATER.lastIndex = 0;
        if (!WHERE_BORN_LATER.test(sentence)) continue;
        // Python's `search(text, pos, endpos)`: look only from the place on, within the sentence's length.
        WHERE_BORN_LATER.lastIndex = 0;
        if (!WHERE_BORN_LATER.test(text.slice(groupEnd, groupEnd + sentence.length))) continue;
      } else if (!FIRST_PERSON_LC.test(sentence.toLowerCase())) continue;
      const run = m[1]!;
      const groupStart = r === PLACE_GONE_TO ? m.index! + m[0].length - run.length : m.index!;
      if (startsUpper(run[0]!)) {
        if (MONTHS.has(run.toLowerCase()) || isNoTrailPlace(run)) continue;
        found.push({ text: run, start: groupStart, end: groupStart + run.length, kind: "LOCATION" });
        continue;
      }
      const words = run.split(" ");
      const span = lowercasePlaceSpan(words, r === PLACE_IS_A_TOWN);
      if (span === null) continue;
      const start = groupStart + words.slice(0, span[0]).reduce((n, w) => n + w.length + 1, 0);
      const end = start + words.slice(span[0], span[1]).join(" ").length;
      found.push({ text: text.slice(start, end), start, end, kind: "LOCATION" });
    }
  }
  return found;
}

const MY_HOME_OR_BIRTH = /(?:my|our) +(?:home|birth)/;
const IT_ALL_BEGAN = /all +(?:started|began)/;
/** False only when PLACE_TRAIL_FRAME cannot match: each alternative's words. */
function placeTrailPossible(folded: string): boolean {
  return folded.includes("born") || MY_HOME_OR_BIRTH.test(folded) ||
    (folded.includes("where") && (hasAny(folded, ["life", "lives"]) || IT_ALL_BEGAN.test(folded)));
}
/** What every PLACE_CUE_HEAD alternative spells, on the folded text, beyond the words {@link placeCuePossible} checks alone. */
const PLACE_CUE_LITERALS = [
  /raised +in/, /grew +up +in/, /liv(?:e|ed|ing) +in/, /(?:home|birth) *(?:town|place)/,
  /place +of +birth/, /(?:home|house|apartment|town) +(?:is|was)/, /had +(?:me|us) +in/,
  /(?:baby|babies|little|tiny) +in/,
];
/** The words a "from" alternative puts before "from" (and an optional "originally"). */
const BEFORE_FROM = ["'m", "’m", "am", "was", "'re", "’re", "are", "were", "is", "came", "comes", "come"];
/** False only when no PLACE_CUE_HEAD alternative can match. */
function placeCuePossible(folded: string): boolean {
  if (hasAny(folded, ["born", "eyes"]) || PLACE_CUE_LITERALS.some((r) => r.test(folded))) return true;
  const trimmed = (end: number): number => {
    while (end > 0 && folded[end - 1] === " ") end -= 1;
    return end;
  };
  const endsWith = (end: number, w: string): boolean => end >= w.length && folded.startsWith(w, end - w.length);
  for (let at = folded.indexOf("from"); at !== -1; at = folded.indexOf("from", at + 4)) {
    let end = trimmed(at);
    if (endsWith(end, "originally")) end = trimmed(end - "originally".length);
    if (BEFORE_FROM.some((w) => endsWith(end, w))) return true;
  }
  return false;
}

/**
 * Every place a first-person birth or origin cue names, as LOCATION candidates. A
 * place written in lowercase is read too, a word at a time (see
 * {@link lowercasePlaceWord}), so "i was born in a tiny town" masks nothing.
 * A lowercase town before its state needs no cue ({@link lowercaseCityDivisions}).
 */
export function cuedPlaces(text: string): Candidate[] {
  const lowered = text.toLowerCase();
  if (!PLACE_CUE_WORDS.some((word) => lowered.includes(word.toLowerCase()))) {
    return [...lowercaseCityDivisions(text), ...sentenceScopedPlaces(text)];
  }
  const found: Candidate[] = [...lowercaseCityDivisions(text), ...sentenceScopedPlaces(text)];
  const folded = foldedForGates(text);
  const trails = placeTrailPossible(folded) && PLACE_TRAIL_FRAME.test(text);
  const cues = placeCuePossible(folded) && PLACE_CUE_HEAD_ANY.test(text);
  const born = text.includes("orn");
  for (const m of cues ? text.matchAll(PLACE_CUE) : []) {
    const place = m[1]!;
    if (MONTHS.has(place.toLowerCase())) continue;
    // The place ends the match.
    const start = m.index! + m[0].length - place.length;
    found.push({ text: place, start, end: start + place.length, kind: "LOCATION" });
  }
  // The trailing cue's place starts the match.
  for (const m of trails ? text.matchAll(PLACE_TRAIL) : []) {
    const place = m[1]!;
    if (MONTHS.has(place.toLowerCase()) || isNoTrailPlace(place)) continue;
    found.push({ text: place, start: m.index!, end: m.index! + place.length, kind: "LOCATION" });
  }
  // "Born in Boise, I ...": the place ends the match, as a leading cue's does.
  for (const m of born ? text.matchAll(PLACE_BORN_LEAD) : []) {
    const place = m[1]!;
    if (MONTHS.has(place.toLowerCase())) continue;
    const start = m.index! + m[0].length - place.length;
    found.push({ text: place, start, end: start + place.length, kind: "LOCATION" });
  }
  for (const [rx, trailing] of [[PLACE_CUE_LC, false], [PLACE_TRAIL_LC, true], [PLACE_BORN_LEAD_LC, false]] as const) {
    if ((trailing && !trails) || (rx === PLACE_CUE_LC && !cues) || (rx === PLACE_BORN_LEAD_LC && !born)) continue;
    for (const m of text.matchAll(rx)) {
      const words = m[1]!.split(" ");
      const span = lowercasePlaceSpan(words, trailing);
      if (span === null) continue;
      const groupStart = trailing ? m.index! : m.index! + m[0].length - m[1]!.length;
      const start = groupStart + words.slice(0, span[0]).reduce((n, w) => n + w.length + 1, 0);
      const end = start + words.slice(span[0], span[1]).join(" ").length;
      found.push({ text: text.slice(start, end), start, end, kind: "LOCATION" });
    }
  }
  // A sentence-scoped rule may restate a cue's own find ("Toledo is the town where I was born").
  const seen = new Set<string>();
  return found.filter((c) => {
    const key = `${c.start}:${c.end}`;
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}

/**
 * Mask every candidate the notability filter does not keep.
 *
 * Returns the masked text and how many spans were replaced.
 *
 * The order of the four gates is the policy, and each one is the exception to the
 * one before it: the prompt's own keeps win outright, then the precedence table
 * decides mask-or-keep, then the notability oracle keeps a public figure *unless*
 * a first-person relation is attached to the name, then a document-established
 * surname keeps *unless* the sentence says this one is somebody the writer knows.
 */
export function maskCandidates(
  text: string,
  options: MaskOptions = {},
): { text: string; count: number } {
  const { minter } = options;
  const masked = candidatesToMask(text, options);
  let out = text;
  // Right to left so earlier offsets stay valid as the text shrinks.
  for (const candidate of masked) {
    const placeholder =
      minter === undefined
        ? placeholderFor(candidate.kind)
        : minter.mint(candidate.kind, candidate.text);
    out = out.slice(0, candidate.start) + placeholder + out.slice(candidate.end);
  }
  return { text: out, count: masked.length };
}
