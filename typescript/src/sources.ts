/**
 * Read an assignment's sources into an explicit list of names redaction should keep.
 *
 * A student asked to write about "The Story of Thor" will write "Thor", and nothing in
 * the essay alone separates him from a classmate. The source does. Mirrors
 * `python/src/vicary/sources.py`; `conformance/primitives.json` holds the shared cases.
 */

import { split as splitWs, strip as stripWs, WS_RANGES } from "./whitespace.js";
import { stringItems } from "./items.js";
import { datesIn } from "./dates.js";

/** `strict` masks a listed name the essay ties to the writer, or that the sources only
 * use as the front of a longer name. `every` keeps every listed name. */
export type SourceRule = "strict" | "every";
export const SOURCE_RULES: readonly SourceRule[] = ["strict", "every"];
export const DEFAULT_SOURCE_RULE: SourceRule = "strict";

// ---- Associations: more ways strict ties a source name to the writer ----------------
// Every type is off by default. Each names a kind of tie a student has to someone they
// write about, and fires when one of its terms stands near a source name, unless the
// sources themselves use that term. Turn types on where a leak costs more than a lost name.

/** `role`: a type fires on "my"/"our" before one of its terms ("my cousin Luke", "my
 * coach called Luke"), and on the shared writer-action cues ("I lent my notes to Luke",
 * "Luke told me"). `context`: it fires on one of its terms anywhere near the name
 * ("Luke sat with us at lunch"). */
export type AssociationCue = "role" | "context";
export const ASSOCIATION_CUES: readonly AssociationCue[] = ["role", "context"];
/** How near a term must stand: anywhere in the name's sentence, or a number of words. */
export const PROXIMITY_SENTENCE = "sentence";
export const MAX_PROXIMITY = 50;

export type AssociationType =
  "familial" | "social" | "academic" | "professional" | "organizational" | "setting";
export const ASSOCIATION_TYPES: readonly AssociationType[] = [
  "familial", "social", "academic", "professional", "organizational", "setting",
];
export const DEFAULT_SOURCE_ASSOCIATIONS: readonly AssociationType[] = [];

/** The settings key of the shared writer-action cues, read whenever a role type is on. */
export const INTERACTION = "interaction";

export const FAMILIAL_TERMS: readonly string[] = [
  "mom", "mother", "mommy", "dad", "father", "daddy", "parent", "parents", "stepmom",
  "stepmother", "stepdad", "stepfather", "stepbrother", "stepsister", "brother", "brothers",
  "sister", "sisters", "sibling", "siblings", "twin", "cousin", "cousins", "aunt", "auntie",
  "uncle", "niece", "nephew", "grandma", "grandmother", "granny", "nana", "grandpa",
  "grandfather", "grandparent", "grandparents", "godmother", "godfather", "abuela",
  "abuelo", "tia", "tio", "husband", "wife", "son", "daughter",
];
export const SOCIAL_TERMS: readonly string[] = [
  "friend", "friends", "best friend", "bestie", "bff", "buddy", "pal", "neighbor",
  "neighbour", "neighbors", "neighbours", "roommate", "bunkmate", "pen pal", "girlfriend",
  "boyfriend", "crush", "ex",
];
export const ACADEMIC_TERMS: readonly string[] = [
  "classmate", "classmates", "lab partner", "study partner", "partner", "deskmate",
  "seatmate", "tutor", "teacher", "teachers", "principal", "counselor", "counsellor",
  "librarian", "bus driver",
];
/** "work" is left out: "my work" in an essay is nearly always the essay itself. */
export const PROFESSIONAL_TERMS: readonly string[] = [
  "boss", "manager", "supervisor", "coworker", "coworkers", "colleague", "colleagues",
  "employer", "customer", "client", "doctor", "dentist", "nurse", "therapist", "babysitter",
  "nanny", "company", "job", "workplace", "office", "shift", "store", "business", "firm",
  "agency", "internship", "intern", "mentor",
];
export const ORGANIZATIONAL_TERMS: readonly string[] = [
  "teammate", "teammates", "coach", "captain", "team", "club", "band", "orchestra", "choir",
  "squad", "crew", "league", "tournament", "practice", "rehearsal", "rehearsals", "concert",
  "game", "games", "theater", "theatre", "drama", "church", "youth group", "pastor",
  "priest", "rabbi", "imam", "temple", "synagogue", "mosque", "congregation", "scouts",
  "troop", "scoutmaster", "camp", "gym", "ymca",
];
export const SETTING_TERMS: readonly string[] = [
  "homeroom", "lunch", "recess", "cafeteria", "hallway", "playground", "locker", "backpack",
  "bus", "library", "class", "period", "homework", "quiz", "quizzes", "test", "exam",
  "midterm", "project", "notes", "markers", "calculator", "charger", "phone", "hoodie",
  "hoodies", "sleepover", "birthday", "weekend", "summer", "mall", "movie", "movies",
  "party", "house", "yard", "backyard", "porch", "bedroom", "dinner", "pizza",
];
/** "I ___ Luke": what the writer does with someone they know. "…" stands for up to four
 * words ("I borrowed my old textbook from Luke"). */
export const WRITER_ACTIONS: readonly string[] = [
  "met", "saw", "asked", "told", "helped", "thanked", "called", "texted", "visited",
  "invited", "hugged", "beat", "lent", "gave", "showed", "borrowed … from", "traded … with",
  "argued with", "sat next to", "sat with", "sat beside", "went … with", "played … with",
  "hung out with", "talked to", "talked with", "studied with", "worked with", "walked with",
  "grew up with", "shared … with", "waved … to", "owe", "miss", "love", "hate", "trust",
];
/** "Luke ___ me": what someone the writer knows does to them. */
export const ACTIONS_ON_WRITER: readonly string[] = [
  "told", "asked", "helped", "showed", "gave", "lent", "texted", "called", "invited",
  "taught", "reminded", "convinced", "bet", "owes", "owed", "let", "made", "sent", "bought",
  "handed", "dared", "teased", "beat", "joined", "met", "hugged", "thanked", "saved",
  "drove", "picked", "walked", "ignored", "bugs", "annoys", "understands", "understood",
];
/** Terms that are no clue by default: fit on 350 essays plus 40 tuning sentences, each
 * masked more source names than classmates it saved. A role cue beside the name ("my
 * friend Thor") still reads them. Each type's default `ignore` holds its own. */
export const PRUNED_TERMS: readonly string[] = [
  "job", "test", "crew", "birthday", "friends", "teachers", "friend", "games", "shift",
  "wife", "teacher",
];
/** A clue's weight: a term in the name's sentence, pointed when the sentence has a
 * first-person word ("Thor was my team's hero"), impersonal when not ("Thor was the
 * team's hero"). Each sentence counts once; a name masks once its essay's clues sum to
 * TIE_SCORE. */
export const POINTED_CLUE = 2;
export const IMPERSONAL_CLUE = 1;
export const TIE_SCORE = 2;
/** Endings a term's last word may take: -s, -es, -ed, -d, -ing, and -ing for a final e. */
export const INFLECTIONS: readonly string[] = ["s", "es", "ed", "d", "ing"];
/** Whether a clue's sentence is read in any case ("My cousin", "I'm", "Mom"), or as
 * written and lower case only, as the measured prototype read it (no capital "I",
 * sentence-initial "My" or "We", or capitalised term, and no "I'm"). Open, for Blake. */
export const CLUE_READS_ANY_CASE = true;

/** One type's settings. */
export interface AssociationSettings {
  readonly terms: readonly string[];
  readonly cue: AssociationCue;
  readonly proximity: typeof PROXIMITY_SENTENCE | number;
  readonly ignore: readonly string[];
}
/** The shared writer-action cues. */
export interface InteractionSettings {
  readonly writer_actions: readonly string[];
  readonly actions_on_writer: readonly string[];
}
/** What a caller may replace, by type name or `interaction`; what it leaves out keeps its
 * default. */
export type SourceAssociationSettings =
  & { readonly [type in AssociationType]?: Partial<AssociationSettings> }
  & { readonly interaction?: Partial<InteractionSettings> };

const withDefaults = (
  terms: readonly string[], cue: AssociationCue,
): AssociationSettings => ({
  terms, cue, proximity: PROXIMITY_SENTENCE, ignore: terms.filter((term) => PRUNED_TERMS.includes(term)),
});

/** Each type's settings: `terms`, `cue`, `proximity` and `ignore`. */
export const DEFAULT_ASSOCIATION_SETTINGS: Readonly<Record<AssociationType, AssociationSettings>> = {
  familial: withDefaults(FAMILIAL_TERMS, "role"),
  social: withDefaults(SOCIAL_TERMS, "role"),
  academic: withDefaults(ACADEMIC_TERMS, "role"),
  professional: withDefaults(PROFESSIONAL_TERMS, "role"),
  organizational: withDefaults(ORGANIZATIONAL_TERMS, "context"),
  setting: withDefaults(SETTING_TERMS, "context"),
};
export const DEFAULT_INTERACTION: InteractionSettings = {
  writer_actions: WRITER_ACTIONS,
  actions_on_writer: ACTIONS_ON_WRITER,
};
// Read-only, so a host that mutates what it reads cannot change every later call.
for (const list of [
  FAMILIAL_TERMS, SOCIAL_TERMS, ACADEMIC_TERMS, PROFESSIONAL_TERMS, ORGANIZATIONAL_TERMS,
  SETTING_TERMS, WRITER_ACTIONS, ACTIONS_ON_WRITER, DEFAULT_SOURCE_ASSOCIATIONS, PRUNED_TERMS,
  INFLECTIONS,
]) Object.freeze(list);
for (const settings of Object.values(DEFAULT_ASSOCIATION_SETTINGS)) {
  Object.freeze(settings.ignore);
  Object.freeze(settings);
}
Object.freeze(DEFAULT_ASSOCIATION_SETTINGS);
Object.freeze(DEFAULT_INTERACTION);

const LETTER = "A-Za-zÀ-ÿ";
const WORD = `[A-Z][${LETTER}]*(?:['’\\-][${LETTER}]+)*`;
const RUN = new RegExp(`${WORD}(?: ${WORD}){0,4}`, "g");
const LOWER_WORD = new RegExp(`(?<![${LETTER}])[a-z][a-z'’\\-]*(?![${LETTER}])`, "g");
/** Text that ends this way leaves the next capital to grammar, not to a name. */
const SENTENCE_START = /(?:^|[.!?:\n])[ "“‘'([]*$/;
/** Words that never begin or end a name, however they are capitalised. */
export const FUNCTION_WORDS: ReadonlySet<string> = new Set(
  ("the a an and or but of in on at to for from by with as it he she they we i you " +
    "his her their this that these those when where what who why how if then so not " +
    "no is was are were be do does did after before while since because during " +
    "despite although however one two my our your its there here all some many most"
  ).split(" "),
);
const WITH_WRITER_BEFORE = /(?<![a-z])(?:me|i) and $/;
const WITH_WRITER_AFTER = /^ and (?:i|me)(?![a-z])/;
/** "I live in Akron", "my family moved to Akron", "we're from Akron". */
const WRITERS_HOME = new RegExp(
  "(?<![a-z])(?:i|we|my|our)(?![a-z])[^.!?\\n]{0,40}(?:(?<![a-z])(?:" +
    "(?:live|lives|lived|living|born|raised|grew up|moved|moving|stay|stayed)" +
    " (?:in|to|near|from|around)" +
    "|(?:am|are|is|was|were|come|comes|came) from" +
    "|hometown(?: of| is|,)?)|'(?:m|re) from) $",
);
const CONTEXT = 90;
/** "I", "my", "we", ...: a sentence with one makes its clue pointed. */
const FIRST_PERSON = /(?<![a-z])(?:i|me|my|mine|myself|we|us|our|ours|ourselves)(?![a-z])/;
/** The prototype's reading: as written, and "I'm" or "we're" is none. */
const FIRST_PERSON_AS_WRITTEN = /(?<![a-z])(?:i|me|my|mine|myself|we|us|our|ours|ourselves)(?![a-z'])/;
/** What may stand between a sentence's head and its first word. */
const OPENING = /^[ \t\r\n\f\v"“‘'(\[]*$/;
// Spelled out rather than \s / \w so the three ports read the same characters.
const S = "[ \\t\\r\\n\\f\\v]";
const W = "[a-z0-9_]";
// Gap whitespace is the same set without the newline, which ends a sentence and stops a relation.
const G = "[ \\t\\r\\f\\v]";
// One filler word of a relation: it may carry apostrophes ("teacher's") and hyphens ("step-").
const GW = "[a-z0-9_à-öø-ÿ]";
const GAP = `${GW}+(?:['’]${GW}+)*(?:${G}+|-)`;
const spaced = (words: string): string => words.trim().split(/ +/).join(`${G}+`);
/** One entry of WRITER_ACTIONS as a pattern; "…" allows up to four words. */
const phrase = (words: string): string =>
  words.split("…").map(spaced).join(`${G}+(?:${GAP}){0,4}`);

/**
 * One entry of a list, as its cue reads it: lower-case words separated by single
 * spaces; only `writer_actions` takes "…" between two of them.
 */
const PHRASE_ENTRY = /^[a-z0-9_]+(?: [a-z0-9_]+)*$/;
const ACTION_ENTRY = /^[a-z0-9_]+(?: (?:… )?[a-z0-9_]+)*$/;
/** A value for an error message: JSON.stringify prints NaN and Infinity as `null`. */
const show = (value: unknown): string => (typeof value === "number" ? String(value) : String(JSON.stringify(value)));

/**
 * `value` as a whole number in `minimum..maximum`: any finite number, rounded half
 * away from zero (2.5 is 3, -2.5 is -3), the same in every port. The range applies to
 * the rounded value, and a value that was not whole logs a warning. NaN, Infinity,
 * booleans, strings and null throw a RangeError saying `expected`.
 */
export function roundSetting(
  where: string, value: unknown, minimum: number, maximum: number | null, expected: string,
): number {
  const refusal = () => new RangeError(`${where} must be ${expected}, got ${show(value)}`);
  if (typeof value !== "number" || !Number.isFinite(value)) throw refusal();
  let magnitude = Math.floor(Math.abs(value));
  if (Math.abs(value) - magnitude >= 0.5) magnitude += 1;
  const rounded = value < 0 ? (magnitude === 0 ? 0 : -magnitude) : magnitude;
  if (rounded < minimum || (maximum !== null && rounded > maximum)) throw refusal();
  if (rounded !== value) {
    console.warn(`${where} is not a whole number (${show(value)}); using ${rounded}`);
  }
  return rounded;
}

const SETTING_KEYS = ["terms", "cue", "proximity", "ignore"] as const;
const INTERACTION_KEYS = Object.keys(DEFAULT_INTERACTION) as (keyof InteractionSettings)[];

function entriesOf(
  where: string, entries: unknown, shape: RegExp, empty: boolean,
): readonly string[] {
  const list = stringItems(where, entries, false);
  const bad = list.filter((entry) => typeof entry !== "string" || !shape.test(entry));
  if (bad.length > 0 || !(list.length > 0 || empty)) {
    throw new RangeError(
      `${where} must be a ${empty ? "" : "non-empty "}list matching ${shape.source}, got ${JSON.stringify(bad.length > 0 ? bad : list)}`,
    );
  }
  return list as string[];
}

const isMapping = (value: unknown): value is Record<string, unknown> =>
  value !== null && typeof value === "object" && !Array.isArray(value);

/** Each type's settings and the interaction cues, with `settings`' keys in place. */
export function checkAssociationSettings(
  settings: SourceAssociationSettings | undefined,
): { types: Record<AssociationType, AssociationSettings>; interaction: InteractionSettings } {
  const types = { ...DEFAULT_ASSOCIATION_SETTINGS } as Record<AssociationType, AssociationSettings>;
  let interaction: InteractionSettings = DEFAULT_INTERACTION;
  if (settings === undefined) return { types, interaction };
  if (!isMapping(settings)) {
    throw new TypeError("sourceAssociationSettings must map type names to settings");
  }
  const unknown = Object.keys(settings)
    .filter((key) => !ASSOCIATION_TYPES.includes(key as AssociationType) && key !== INTERACTION)
    .sort();
  if (unknown.length > 0) {
    throw new RangeError(
      `sourceAssociationSettings keys must be drawn from ${JSON.stringify([...ASSOCIATION_TYPES, INTERACTION])}, got ${JSON.stringify(unknown)}`,
    );
  }
  for (const [name, given] of Object.entries(settings)) {
    const where = `sourceAssociationSettings["${name}"]`;
    if (!isMapping(given)) throw new TypeError(`${where} must be a mapping`);
    const keys: readonly string[] = name === INTERACTION ? INTERACTION_KEYS : SETTING_KEYS;
    const extra = Object.keys(given).filter((key) => !keys.includes(key)).sort();
    if (extra.length > 0) {
      throw new RangeError(`${where} keys must be drawn from ${JSON.stringify(keys)}, got ${JSON.stringify(extra)}`);
    }
    if (name === INTERACTION) {
      const chosen: Record<string, readonly string[]> = { ...interaction };
      for (const [key, entries] of Object.entries(given)) {
        const shape = key === "writer_actions" ? ACTION_ENTRY : PHRASE_ENTRY;
        chosen[key] = entriesOf(`${where}["${key}"]`, entries, shape, false);
      }
      interaction = chosen as unknown as InteractionSettings;
      continue;
    }
    const chosen: Record<string, unknown> = { ...types[name as AssociationType] };
    for (const [key, value] of Object.entries(given)) {
      if (key === "terms" || key === "ignore") {
        chosen[key] = entriesOf(`${where}["${key}"]`, value, PHRASE_ENTRY, key === "ignore");
      } else if (key === "cue") {
        if (!ASSOCIATION_CUES.includes(value as AssociationCue)) {
          throw new RangeError(`${where}["cue"] must be one of ${JSON.stringify(ASSOCIATION_CUES)}, got ${JSON.stringify(value)}`);
        }
        chosen[key] = value;
      } else {
        chosen[key] = value === PROXIMITY_SENTENCE ? value : roundSetting(
          `${where}["proximity"]`, value, 1, MAX_PROXIMITY,
          `"${PROXIMITY_SENTENCE}" or a number of words that rounds to 1 to ${MAX_PROXIMITY}`,
        );
      }
    }
    types[name as AssociationType] = chosen as unknown as AssociationSettings;
  }
  return { types, interaction };
}

/** Longest first, so "best friend" is tried before "friend"; ties in code-point order. */
const alternation = (terms: Iterable<string>): string =>
  [...terms].sort((a, b) => b.length - a.length || (a < b ? -1 : a > b ? 1 : 0)).map(spaced).join("|");

/** `term` and, when its last word has three letters or more, that word's endings. */
const inflections = (term: string): string[] => {
  const words = term.split(" ");
  const last = words.pop()!;
  const forms = [last];
  if (last.length >= 3) {
    forms.push(...INFLECTIONS.map((ending) => last + ending));
    if (last.endsWith("e")) forms.push(`${last.slice(0, -1)}ing`);
  }
  return forms.map((form) => [...words, form].join(" "));
};
/** Python's `(?i:...)` for a literal: each ASCII letter as a two-letter class. */
const anyCase = (text: string): string => text.replace(/[a-z]/gi, (c) => `[${c.toLowerCase()}${c.toUpperCase()}]`);

/** One type's settings, compiled. */
class Association {
  readonly cue: AssociationCue;
  readonly proximity: typeof PROXIMITY_SENTENCE | number;
  readonly ignore: readonly (readonly string[])[];
  /** Each written form of a term -> the terms it may be ("games" is "games" or "game"). */
  readonly forms = new Map<string, string[]>();
  /** A clue: any form of a term, anywhere in the span read. */
  readonly clue: RegExp;
  /** "my cousin Luke", "Luke, my coach": a term right beside the name fires whatever the
   * sources say. Role cue only. */
  readonly before?: RegExp;
  readonly after?: RegExp;
  /** In a source, "his friend Don" or "Don, her coach": a companion the source names
   * (group 1 or 2), not an owner ("his aunt Katie's farm"). Role cue only. */
  readonly companion?: RegExp;

  constructor(settings: AssociationSettings) {
    this.cue = settings.cue;
    this.proximity = settings.proximity;
    this.ignore = settings.ignore.map((entry) => entry.split(" "));
    const terms = alternation(settings.terms);
    for (const term of settings.terms) {
      for (const form of inflections(term)) {
        const meanings = this.forms.get(form);
        if (meanings === undefined) this.forms.set(form, [term]);
        else meanings.push(term);
      }
    }
    this.clue = new RegExp(`(?<![a-z])(?:${alternation(this.forms.keys())})(?![a-z])`, "g");
    if (this.cue === "role") {
      this.before = new RegExp(
        `(?<![a-z])(?:my|our)${G}+(?:${GAP}){0,2}(?:${terms})` +
          `${G}*,?${G}*(?:named${G}+)?$`,
      );
      this.after = new RegExp(
        `^${G}*(?:,${G}*)?(?:who${G}+is${G}+|was${G}+)?(?:my|our)${G}+` +
          `(?:${GAP}){0,2}(?:${terms})(?![a-z])`,
      );
      const ciTerms = [...settings.terms].sort((a, b) => b.length - a.length)
        .map((term) => term.trim().split(/ +/).map(anyCase).join(`${S}+`)).join("|");
      const role = `(?:[a-zA-Z0-9_]+${S}+){0,2}(?:${ciTerms})`;
      const possessive = `${anyCase("his")}|${anyCase("her")}`;
      this.companion = new RegExp(
        `(?<![a-zA-Z])(?:${possessive}|${anyCase("their")}|${anyCase("my")}|${anyCase("our")})` +
          `${S}+${role}(?![a-zA-Z])${S}*,?${S}*([A-Z][a-z]+)(?![a-zA-Z'’])` +
          `|(?<![a-zA-Z])([A-Z][a-z]+),?${S}+(?:${possessive}|${anyCase("their")})${S}+${role}(?![a-zA-Z])`,
        "g",
      );
    }
  }
}

/** The shared writer-action cues, read whenever a role type is on. */
class InteractionPatterns {
  readonly writerActs: RegExp;
  readonly actsOnWriter: RegExp;

  constructor(words: InteractionSettings) {
    this.writerActs = new RegExp(
      `(?<![a-z])(?:i|we)${G}+(?:${GAP}){0,3}?` +
        `(?:${words.writer_actions.map(phrase).join("|")})${G}+(?:${GAP}){0,4}$`,
    );
    this.actsOnWriter = new RegExp(
      `^[^a-z0-9_\\n]*(?:${GAP}){0,2}?(?:${words.actions_on_writer.map(spaced).join("|")})` +
        `${G}+(?:me|us)(?![a-z])`,
    );
  }
}

const SENTENCE_END = /[.!?\n]/g;
// Abbreviations whose period never ends a sentence. Spelled with two-case classes, not a
// case-insensitive flag, because the ports fold case differently ("ſ" is "s").
export const ABBREVIATIONS = [
  "mr", "mrs", "ms", "mx", "dr", "prof", "st", "jr", "sr", "vs", "etc", "e.g", "i.e",
];

/** `char` as itself and its single-character upper case, when the two round-trip. */
const twoCase = (char: string): string => {
  const upper = char.toUpperCase();
  if ([...upper].length === 1 && upper !== char && upper.toLowerCase() === char) {
    return `(?:${char}|${upper})`;
  }
  return char.replace(/[.*+?^${}()|[\]\\/-]/g, "\\$&");
};

const NOT_AN_END = new RegExp(
  `(?<![A-Za-z])(?:${ABBREVIATIONS.map((abbr) => [...abbr].map(twoCase).join("")).join("|")})\\.`, "g",
);
const DIGIT_POINT = /(?<=[0-9])\.(?=[0-9])/g;

/** Where each sentence of `text` ends: a period, "!", "?" or newline, bar abbreviations and "3.5". */
const sentenceEnds = (text: string): number[] => {
  const skipped = new Set<number>();
  for (const match of text.matchAll(NOT_AN_END)) {
    for (let at = match.index; at < match.index + match[0].length; at += 1) {
      if (text[at] === ".") skipped.add(at);
    }
  }
  for (const match of text.matchAll(DIGIT_POINT)) skipped.add(match.index);
  return [...text.matchAll(SENTENCE_END)].map((m) => m.index).filter((at) => !skipped.has(at));
};

/** The first index of `ends` at or past `at` (`ends` is sorted). */
const lowerBound = (ends: readonly number[], at: number): number => {
  let low = 0;
  let high = ends.length;
  while (low < high) {
    const mid = (low + high) >> 1;
    if (ends[mid]! < at) low = mid + 1; else high = mid;
  }
  return low;
};

/** The last `size` characters of `before`, less a word the cut left half of. */
const wholeWords = (before: string, size: number): string => {
  const tail = before.slice(-size);
  if (before.length > size && !new RegExp(`^${S}`).test(before[before.length - size - 1]!)) {
    const cut = new RegExp(S).exec(tail);
    return cut ? tail.slice(cut.index + 1) : "";
  }
  return tail;
};
const SOURCE_SENTENCE = /(?<=[.!?])[ \t\r\n\f\v]+/;
const ESSAY_SENTENCE = new RegExp(`(?<=[.!?])[${WS_RANGES}\\x1c-\\x1f]+|\\n+`);
/** Words that make a bare front-only name a peer ("narciso told me"), not the source's. */
const PEER_WORDS = new RegExp(
  "(?<![a-z])(?:me|we|us|our|kids?|class|classmates?|grade|school|play|plays|played|sits|sat"
  + "|yelled|told|besties?|friends?|lunch|recess|fun)(?![a-z])",
);
const escapeTerm = (term: string): string => term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
/** Not evidence that an essay sentence retells a source one. */
const PRONOUNS: ReadonlySet<string> = new Set(
  "i me my mine you your he him his she her hers we us our they them their it its up s".split(" "),
);

/** The types as a set, if each is one of ASSOCIATION_TYPES and the rule uses them. */
export function checkSourceAssociations(
  given: Iterable<AssociationType>, rule: SourceRule = "strict",
): ReadonlySet<AssociationType> {
  const types = stringItems("sourceAssociations", given, false) as AssociationType[];
  const unknown = types.filter((type) => !ASSOCIATION_TYPES.includes(type));
  if (unknown.length > 0) {
    throw new RangeError(
      `sourceAssociations must be drawn from ${JSON.stringify(ASSOCIATION_TYPES)}, got ${JSON.stringify(unknown)}`,
    );
  }
  if (types.length > 0 && rule !== "strict") {
    throw new RangeError('sourceAssociations only apply to sourceRule "strict"');
  }
  return new Set(types);
}

/** `Homer's`, `Homer’s` or `Achilles'` without the possessive; case is the caller's. */
export function withoutPossessive(word: string): string {
  // `/['’]s?$/` without a regex: this runs on every word of the literary-evidence read.
  const end = word.endsWith("s") ? word.length - 1 : word.length;
  const quote = word[end - 1];
  return quote === "'" || quote === "’" ? word.slice(0, end - 1) : word;
}

/** The names one assignment's sources supply. Build it once and pass it as `sources`
 * for every essay on the assignment. */
export class SourceAllowlist {
  /** The explicit list, lower-cased. It holds nothing a student wrote. */
  readonly terms: ReadonlySet<string>;
  /** The terms the sources only use as the front of a longer name. */
  readonly frontOnly: ReadonlySet<string>;
  /** Each front-only word's longer source terms ("narciso" -> "narciso rodriguez"). */
  readonly fronts: ReadonlyMap<string, readonly string[]>;
  /** Which of ASSOCIATION_TYPES are on. */
  readonly associations: ReadonlySet<AssociationType>;
  /** Every type's settings, DEFAULT_ASSOCIATION_SETTINGS unless replaced. */
  readonly settings: Readonly<Record<AssociationType, AssociationSettings>>;
  /** The shared writer-action cues, DEFAULT_INTERACTION unless replaced. */
  readonly interaction: InteractionSettings;
  /** Every full date the sources print (see `dateKey`): the source's dates, never a birth date. */
  readonly dates: ReadonlySet<string>;
  /** Every word the sources use, lower-cased; a term whose last word is here never fires. */
  readonly vocabulary: ReadonlySet<string>;
  /** One-word interaction verbs: "our sister told" is a role, "our sister planet" is not. @internal */
  readonly verbs: ReadonlySet<string>;
  /** A companion's first name -> the words of the source sentences naming them. @internal */
  readonly companions: ReadonlyMap<string, ReadonlySet<string>>;
  /** @internal */
  readonly compiled: readonly Association[];
  /** @internal */
  readonly interactionPatterns: InteractionPatterns | undefined;

  constructor(
    sources: Iterable<string>,
    readonly rule: SourceRule = DEFAULT_SOURCE_RULE,
    associations: Iterable<AssociationType> = DEFAULT_SOURCE_ASSOCIATIONS,
    associationSettings?: SourceAssociationSettings,
  ) {
    if (!SOURCE_RULES.includes(rule)) {
      throw new RangeError(`sourceRule must be "strict" or "every", got ${JSON.stringify(rule)}`);
    }
    this.associations = checkSourceAssociations(associations, rule);
    const { types, interaction } = checkAssociationSettings(associationSettings);
    this.settings = types;
    this.interaction = interaction;
    this.compiled = [...this.associations].sort().map((name) => new Association(types[name]));
    this.interactionPatterns = this.compiled.some((type) => type.cue === "role")
      ? new InteractionPatterns(interaction) : undefined;
    const terms = new Set<string>();
    const front = new Set<string>();
    const alone = new Set<string>();
    const texts = (stringItems("sources", sources) as string[]).filter(Boolean);
    const lower = new Set(texts.flatMap((text) => text.match(LOWER_WORD) ?? []));
    for (const text of texts) {
      for (const match of text.matchAll(RUN)) {
        const raw = match[0].split(" ");
        const words = raw.map((word: string) => withoutPossessive(word.toLowerCase()));
        let first = 0;
        if (SENTENCE_START.test(text.slice(Math.max(0, match.index - 8), match.index))) {
          while (
            first < words.length &&
            (FUNCTION_WORDS.has(words[first]!) || lower.has(words[first]!))
          ) first += 1;
        }
        for (let i = first; i < words.length; i += 1) {
          const word = words[i]!;
          if (i + 1 < words.length && raw[i]!.toLowerCase() === word) front.add(word);
          else alone.add(word);
          for (let j = i + 1; j <= words.length; j += 1) {
            if (FUNCTION_WORDS.has(word) || FUNCTION_WORDS.has(words[j - 1]!)) continue;
            if (j === i + 1 && (word.length < 2 || lower.has(word))) continue;
            terms.add(words.slice(i, j).join(" "));
          }
        }
      }
    }
    this.terms = terms;
    this.frontOnly = new Set([...front].filter((word) => !alone.has(word) && terms.has(word)));
    this.fronts = new Map([...this.frontOnly].map((word) =>
      [word, [...terms].filter((term) => term.startsWith(`${word} `))]));
    this.dates = datesIn(texts);
    this.vocabulary = this.associations.size > 0
      ? new Set(texts.flatMap((text) => text.match(new RegExp(`[${LETTER}]+`, "g")) ?? [])
        .map((word) => word.toLowerCase()))
      : new Set();
    this.verbs = new Set(
      Object.values(interaction).flatMap((actions: readonly string[]) => actions)
        .filter((action) => !action.includes(" ")),
    );
    this.companions = this.findCompanions(texts);
  }

  private findCompanions(texts: readonly string[]): ReadonlyMap<string, ReadonlySet<string>> {
    // Every role type's terms, on or off: who the sources call a companion is a fact about them.
    if (this.interactionPatterns === undefined) return new Map();
    const roles = Object.values(this.settings)
      .filter((settings) => settings.cue === "role")
      .map((settings) => new Association(settings).companion!);
    const names = new Set(texts.flatMap((text) => roles.flatMap((role) =>
      [...text.matchAll(role)].map((match) => (match[1] ?? match[2]!).toLowerCase()))));
    const echoes = new Map<string, Set<string>>([...names].map((name) => [name, new Set<string>()]));
    for (const text of texts) {
      for (const sentence of text.split(SOURCE_SENTENCE)) {
        const words = new Set(
          (sentence.match(new RegExp(`[${LETTER}]+`, "g")) ?? []).map((word) => word.toLowerCase()),
        );
        for (const name of names) {
          if (!words.has(name)) continue;
          for (const word of words) {
            if (!FUNCTION_WORDS.has(word) && !PRONOUNS.has(word) && word !== name) echoes.get(name)!.add(word);
          }
        }
      }
    }
    return echoes;
  }
}

/** Which of an allowlist's names to keep in one essay, each answered once for the whole
 * essay: under `strict`, one "my friend Daniel" masks every "Daniel" in it. */
export class DocumentSources {
  private readonly answers = new Map<string, boolean>();
  private readonly sentenceNear = new Map<string, boolean>();
  private readonly lowered = new Map<number, string>();
  // Where each sentence ends, so a mention's sentence is two searches, not a scan;
  // found on first use, since most essays never ask for a sentence.
  private ends: number[] | undefined;

  constructor(
    private readonly allowlist: SourceAllowlist,
    private readonly text: string,
    private readonly knows: (text: string, start: number, end: number) => boolean,
    /** Whether English writes a word lower case far more often than capitalised. */
    private readonly common: (word: string) => boolean,
  ) {}

  keeps(name: string): boolean {
    const key = splitWs(name.toLowerCase()).map(withoutPossessive).join(" ");
    if (!this.allowlist.terms.has(key)) return false;
    if (this.allowlist.rule === "every") return true;
    let answer = this.answers.get(key);
    if (answer === undefined) {
      answer = (!this.allowlist.frontOnly.has(key) || this.frontIsTheSources(key))
        && !this.isTiedToTheWriter(key);
      this.answers.set(key, answer);
    }
    return answer;
  }

  /** Whether a front-only key ("narciso") is the source's own here: the essay also
   * prints a longer term it fronts and no sentence naming it bare has a peer word. */
  private frontIsTheSources(key: string): boolean {
    const fronts = this.allowlist.fronts.get(key) ?? [];
    const low = this.text.toLowerCase();
    const whole = (term: string): RegExp => new RegExp(`(?<![${LETTER}])${escapeTerm(term)}(?![${LETTER}])`);
    if (!fronts.some((front) => whole(front).test(low))) return false;
    const bare = whole(key);
    return !low.split(ESSAY_SENTENCE).some((sentence) => {
      for (const front of fronts) sentence = sentence.replaceAll(front, " ");
      return bare.test(sentence) && PEER_WORDS.test(sentence);
    });
  }

  private isTiedToTheWriter(key: string): boolean {
    // A strong tie reads a mention in any case ("my friend thor"); a clue only a
    // capitalised one. A word English writes lower case ("will", "hope") ties only
    // capitalised mid-sentence, whatever stands beside it.
    const common = !key.includes(" ") && this.common(key);
    const chars = [...key];
    const cased = twoCase(chars[0]!).startsWith("(?:");
    const mention = new RegExp(`(?<![${LETTER}])${chars.map(twoCase).join("")}(?![${LETTER}])`, "g");
    let score = 0;
    const weights = new Map<number, number>();
    for (const match of this.text.matchAll(mention)) {
      const start = match.index;
      const end = start + match[0].length;
      const capital = !cased || !this.text.startsWith(chars[0]!, start);
      if (common && !(capital && !this.opensASentence(start, end))) continue;
      const before = this.text
        .slice(Math.max(0, start - CONTEXT), start).toLowerCase().replaceAll("’", "'");
      const after = this.text.slice(end, end + CONTEXT).toLowerCase();
      if (
        WITH_WRITER_BEFORE.test(before) || WITH_WRITER_AFTER.test(after) ||
        WRITERS_HOME.test(before) || this.knows(this.text, start, end) ||
        this.isDecisive(start, end, before, after)
      ) return true;
      // A full name ("Jim Garvin") is the source's; only a cue beside it ties it.
      if (!capital || stripWs(this.text.slice(start, end)).includes(" ")) continue;
      const sentence = this.sentence(start, end);
      const weight = this.clue(sentence, start, end);
      const had = weights.get(sentence.head) ?? 0;
      if (weight > had) {
        score += weight - had;
        weights.set(sentence.head, weight);
        if (score >= TIE_SCORE) return true;
      }
    }
    return false;
  }

  /** Whether only spaces, quotes and brackets stand between the sentence head and `start`. */
  private opensASentence(start: number, end: number): boolean {
    return OPENING.test(this.text.slice(this.sentence(start, end).head, start));
  }

  /** Whether a role cue beside `start..end` or a writer-action cue ties it to the writer. */
  private isDecisive(start: number, end: number, before: string, after: string): boolean {
    const { interactionPatterns, compiled, companions } = this.allowlist;
    if (interactionPatterns !== undefined) {
      if (interactionPatterns.writerActs.test(wholeWords(before, 70))) return true;
      if (interactionPatterns.actsOnWriter.test(after)) {
        // "Don asked me" retells the source when Don is a companion it names and the
        // sentence shares a word with the source's sentences on him.
        const echo = companions.get(splitWs(this.text.slice(start, end))[0]!.toLowerCase());
        if (echo === undefined) return true;
        const sentence = this.sentence(start, end);
        if (![...(sentence.text.toLowerCase().match(new RegExp(`[${LETTER}]+`, "g")) ?? [])].some((w) => echo.has(w))) {
          return true;
        }
      }
    }
    for (const association of compiled) {
      if (association.cue === "role") {
        if (association.before!.test(before)) return true;
        const role = association.after!.exec(after);
        // "Venus, our sister planet": a source word after the term makes it a description.
        if (role && !this.describes(after.slice(role[0].length))) return true;
      }
    }
    return false;
  }

  /** The weight of the clue `start..end`'s sentence carries: pointed, impersonal or none. */
  private clue(sentence: { text: string; head: number }, start: number, end: number): number {
    const { compiled } = this.allowlist;
    const read = CLUE_READS_ANY_CASE ? this.lower(sentence) : sentence.text;
    const firstPerson = CLUE_READS_ANY_CASE ? FIRST_PERSON : FIRST_PERSON_AS_WRITTEN;
    for (const association of compiled) {
      let found: boolean;
      if (association.proximity === PROXIMITY_SENTENCE) {
        // Sentence proximity: the answer is the same for every mention in it.
        const key = `${compiled.indexOf(association)}:${sentence.head}:${sentence.text.length}`;
        let near = this.sentenceNear.get(key);
        if (near === undefined) {
          near = this.namesAClue(association, read);
          this.sentenceNear.set(key, near);
        }
        found = near;
      } else {
        found = this.namesAClue(association, this.window(sentence, start, end, association.proximity as number));
      }
      if (found) return firstPerson.test(read) ? POINTED_CLUE : IMPERSONAL_CLUE;
    }
    return 0;
  }

  /** Whether `span` holds a form of one of `association`'s terms that is a clue: neither
   * the word written nor the term may be the sources' word, and a term whose tail is an
   * `ignore` phrase is none ("my best friend" with "best friend"). */
  private namesAClue(association: (typeof this.allowlist.compiled)[number], span: string): boolean {
    const { vocabulary } = this.allowlist;
    for (const match of span.matchAll(association.clue)) {
      const written = splitWs(match[0]);
      if (vocabulary.has(written.at(-1)!)) continue;
      for (const term of association.forms.get(written.join(" "))!) {
        const words = [...splitWs(span.slice(0, match.index)), ...term.split(" ")];
        const ignored = association.ignore.some((entry) => {
          const tail = words.slice(-entry.length);
          return tail.length === entry.length && tail.every((word, i) => word === entry[i]);
        });
        if (!vocabulary.has(words.at(-1)!) && !ignored) return true;
      }
    }
    return false;
  }

  /** Whether `rest` opens with a source content word, not a function word or verb. */
  private describes(rest: string): boolean {
    const match = new RegExp(`^${S}+([a-z]+)`).exec(rest);
    if (match === null) return false;
    const word = match[1]!;
    const { vocabulary, verbs } = this.allowlist;
    return vocabulary.has(word) && !(FUNCTION_WORDS.has(word) || verbs.has(word));
  }

  /** The sentence holding `start..end` as written, and where it begins. */
  private sentence(start: number, end: number): { text: string; head: number } {
    const ends = (this.ends ??= sentenceEnds(this.text));
    const before = lowerBound(ends, start);
    const head = before > 0 ? ends[before - 1]! + 1 : 0;
    const after = lowerBound(ends, end);
    return { text: this.text.slice(head, after < ends.length ? ends[after]! + 1 : this.text.length), head };
  }

  /** The sentence lower-cased, once per sentence. */
  private lower(sentence: { text: string; head: number }): string {
    let text = this.lowered.get(sentence.head);
    if (text === undefined) {
      text = sentence.text.toLowerCase();
      this.lowered.set(sentence.head, text);
    }
    return text;
  }

  /** Up to `words` words either side of `start..end`, inside its sentence. */
  private window(
    sentence: { text: string; head: number }, start: number, end: number, words: number,
  ): string {
    const split = (text: string): string[] => splitWs(text);
    const left = split(sentence.text.slice(0, start - sentence.head).toLowerCase());
    const right = split(sentence.text.slice(end - sentence.head).toLowerCase());
    return (words < left.length ? left.slice(left.length - words) : left).join(" ") + " " +
      sentence.text.slice(start - sentence.head, end - sentence.head).toLowerCase() + " " +
      right.slice(0, words).join(" ");
  }
}
