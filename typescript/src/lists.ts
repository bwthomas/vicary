/**
 * Swappable word lists: extend or replace any of the twelve bundled lists, per call.
 *
 * Every bundled list the name detector reads has a name here. A host passes
 * `lists` to `redactWithReport`, or else sets `VICARY_LISTS` to a JSON file holding
 * the same mapping, or else gets the bundled lists unchanged:
 *
 * - an array of entries, or a path to a file of them, **extends** the bundled list;
 * - `{replace: <entries or path>}` **replaces** it (`{extend: ...}` is also
 *   accepted, and means the bare form).
 *
 * A file holds one entry per line; `#` lines and blank lines are skipped. Entries
 * are folded the way the bundled list is keyed. An entry its list can never match
 * (two words in a one-word list, one word in `works`, nothing left after folding)
 * is refused, as is an unknown list name: a typo there would otherwise leave the
 * bundled list in force without a word.
 *
 * Scope is the call, never the process (see `listScope.ts`); every lookup outside
 * one reads the bundled lists. Identical settings share one compiled `ListSet`.
 * Mirrors `python/src/vicary/lists.py`.
 */

import { split as splitWs, strip as stripWs } from "./whitespace.js";
import { readFileSync, statSync } from "node:fs";
import { dirname, resolve as resolvePath } from "node:path";
import { loadGazetteer } from "./asset.js";
import {
  HONORIFICS,
  NEVER_CAPITALISED,
  SOMETIMES_CAPITALISED,
  BUNDLED_WORDS_BEFORE_A_LANDMARK,
  BUNDLED_WORDS_BESIDE_A_NAME,
  compileCandidateRe,
  foldStopWord,
} from "./candidates.js";
import { stringItems } from "./items.js";
import { GazetteerIndex, PARTICLES, normalize } from "./gazetteer.js";
import { active, use } from "./listScope.js";

export { active, use };

/** Path to a JSON file of word-list settings. */
export const LISTS_ENV_VAR = "VICARY_LISTS";

export const GIVEN_NAMES = "given_names";
export const HONORIFIC_LIST = "honorifics";
export const WORKS = "works";
export const NOTABLE_PEOPLE = "notable_people";
export const LITERARY = "literary";
export const PLACES = "places";
export const DEMONYMS = "demonyms";
export const SETTLEMENTS = "settlements";
export const STOP_WORDS_NEVER_CAPITALISED = "stop_words_never_capitalised";
export const STOP_WORDS_SOMETIMES_CAPITALISED = "stop_words_sometimes_capitalised";
export const WORDS_BESIDE_A_NAME = "words_beside_a_name";
export const WORDS_BEFORE_A_LANDMARK = "words_before_a_landmark";
/** The twelve list names, one per bundled list. */
export const NAMES: readonly string[] = [
  GIVEN_NAMES, HONORIFIC_LIST, WORKS, NOTABLE_PEOPLE, LITERARY, PLACES, DEMONYMS,
  SETTLEMENTS, STOP_WORDS_NEVER_CAPITALISED, STOP_WORDS_SOMETIMES_CAPITALISED, WORDS_BESIDE_A_NAME, WORDS_BEFORE_A_LANDMARK,
];

export const EXTEND = "extend";
export const REPLACE = "replace";
export const OPERATIONS: readonly string[] = [EXTEND, REPLACE];

/** Lists whose every entry is one word; a longer entry could never match. */
const SINGLE_WORD: ReadonlySet<string> = new Set([
  GIVEN_NAMES, HONORIFIC_LIST, LITERARY, DEMONYMS,
  STOP_WORDS_NEVER_CAPITALISED, STOP_WORDS_SOMETIMES_CAPITALISED, WORDS_BESIDE_A_NAME, WORDS_BEFORE_A_LANDMARK,
]);

/** One list's setting: the operation and its folded, de-duplicated, sorted entries. */
export type Setting = readonly [name: string, operation: string, entries: readonly string[]];

/** What a host may hand over: a mapping of list name to entries, a path, or `{replace|extend}`. */
export type ListsOption = Readonly<Record<string, unknown>>;

/** Distinct settings kept compiled at once; each holds its own gazetteer copy (~7 MB). */
const CACHE_LIMIT = 16;
const cache = new Map<string, ListSet>();
/** The `VICARY_LISTS` set last read, with the stat of that file and every list file it names. */
let envMemo: { files: string[]; stamp: string; set: ListSet | null } | null = null;

// A plain object only: a Set of entries or a Map is not a `{replace|extend}` mapping.
const isMapping = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null &&
  [Object.prototype, null].includes(Object.getPrototypeOf(value));
const stripBom = (text: string): string => (text.startsWith("\uFEFF") ? text.slice(1) : text);
// `<` compares UTF-16 code units, which puts astral letters before U+E000..U+FFFF; Python and Ruby sort by code point.
function byCodePoint(a: string, b: string): number {
  const [x, y] = [[...a], [...b]];
  for (let i = 0; i < Math.min(x.length, y.length); i++) {
    const delta = x[i]!.codePointAt(0)! - y[i]!.codePointAt(0)!;
    if (delta !== 0) return delta;
  }
  return x.length - y.length;
}

/** `entry` as list `name` keys it, or an Error naming why it never could match. */
function fold(name: string, entry: unknown): string {
  if (typeof entry !== "string") {
    throw new Error(`list ${JSON.stringify(name)}: entries are strings, got ${JSON.stringify(entry)}`);
  }
  if (name === HONORIFIC_LIST) {
    // "dr." and "Dr" both key as "Dr": the pattern takes the stop itself and matches the title capitalised.
    const word = stripWs(entry).replace(/\.$/, "");
    if (!/^\p{L}+$/u.test(word)) {
      throw new Error(`list ${JSON.stringify(name)}: ${JSON.stringify(entry)} is not one word of letters`);
    }
    // A one-case entry ("hon", "HON") reads as the title is written; a mixed one ("PhD") is kept.
    const oneCase = word === word.toLowerCase() || word === word.toUpperCase();
    return oneCase ? word.slice(0, 1).toUpperCase() + word.slice(1).toLowerCase() : word;
  }
  if (name === STOP_WORDS_NEVER_CAPITALISED || name === STOP_WORDS_SOMETIMES_CAPITALISED || name === WORDS_BESIDE_A_NAME ||
      name === WORDS_BEFORE_A_LANDMARK) {
    const key = stripWs(entry).toLowerCase();
    if (key === "" || splitWs(key).length !== 1 || foldStopWord(key) !== key) {
      throw new Error(
        `list ${JSON.stringify(name)}: ${JSON.stringify(entry)} can never match; a stop word is one word ` +
          "with no clitic or edge punctuation",
      );
    }
    return key;
  }
  const key = normalize(entry);
  if (key === "") {
    throw new Error(`list ${JSON.stringify(name)}: ${JSON.stringify(entry)} is empty once folded`);
  }
  const words = key.split(" ").length;
  if (SINGLE_WORD.has(name) && words !== 1) {
    throw new Error(
      `list ${JSON.stringify(name)}: ${JSON.stringify(entry)} is ${words} words; this list holds one-word entries`,
    );
  }
  if (name === WORKS && words < 2) {
    throw new Error(
      `list ${JSON.stringify(name)}: ${JSON.stringify(entry)} is one word; titles are two words or more`,
    );
  }
  return key;
}

/**
 * The offset of the first byte of `raw` that is not well-formed UTF-8, or -1. It is the
 * start of the bad sequence, which is what Python's decoder reports and what Ruby reports.
 */
export function invalidUtf8Offset(raw: Uint8Array): number {
  const n = raw.length;
  for (let i = 0; i < n;) {
    const b = raw[i]!;
    let need: number;
    let lo = 0x80;
    let hi = 0xbf;
    if (b < 0x80) { i += 1; continue; }
    else if (b >= 0xc2 && b <= 0xdf) need = 1;
    else if (b === 0xe0) { need = 2; lo = 0xa0; }
    else if (b === 0xed) { need = 2; hi = 0x9f; }
    else if (b >= 0xe1 && b <= 0xef) need = 2;
    else if (b === 0xf0) { need = 3; lo = 0x90; }
    else if (b === 0xf4) { need = 3; hi = 0x8f; }
    else if (b >= 0xf1 && b <= 0xf3) need = 3;
    else return i;
    for (let k = 1; k <= need; k++) {
      const c = raw[i + k];
      if (c === undefined || c < (k === 1 ? lo : 0x80) || c > (k === 1 ? hi : 0xbf)) return i;
    }
    i += need + 1;
  }
  return -1;
}

/** `raw` as UTF-8 without a BOM; throws naming the offset of the first bad byte. */
function decodeUtf8(raw: Buffer): string {
  const bom = raw.length >= 3 && raw[0] === 0xef && raw[1] === 0xbb && raw[2] === 0xbf ? 3 : 0;
  const bad = invalidUtf8Offset(raw.subarray(bom));
  if (bad >= 0) throw new Error(`invalid UTF-8 at byte ${bad + bom}`);
  return raw.toString("utf8", bom);
}

function readEntries(name: string, path: string, base: string | null): string[] {
  const target = base === null ? resolvePath(path) : resolvePath(base, path);
  let text: string;
  try {
    text = decodeUtf8(readFileSync(target));
  } catch (error) {
    throw new Error(`list ${name}: cannot read word list ${target}: ${(error as Error).message}`);
  }
  return text
    .split(/\r\n|[\n\r\v\f\x1c-\x1e\x85\u2028\u2029]/)
    .map((line) => stripWs(line))
    .filter((line) => line !== "" && !line.startsWith("#"));
}

function entriesOf(name: string, input: unknown, base: string | null): [string, string[]] {
  let operation = EXTEND;
  let value = input;
  if (isMapping(value)) {
    const keys = Object.keys(value);
    if (keys.length !== 1 || !OPERATIONS.includes(keys[0]!)) {
      throw new Error(
        `list ${JSON.stringify(name)}: a mapping holds exactly one of ${OPERATIONS.join(", ")}, got ${JSON.stringify(keys.sort())}`,
      );
    }
    operation = keys[0]!;
    value = value[operation];
  }
  let raw: unknown[];
  if (typeof value === "string") raw = readEntries(name, value, base);
  else if (value !== null && typeof value === "object") raw = stringItems(`list ${JSON.stringify(name)}`, value, false);
  else {
    throw new Error(
      `list ${JSON.stringify(name)}: expected entries, a path, or {replace: ...}, got ${
        value === null ? "null" : typeof value}`,
    );
  }
  return [operation, [...new Set(raw.map((entry) => fold(name, entry)))].sort(byCodePoint)];
}

/** Canonical, hashable form of `settings`: `[[name, operation, entries], ...]`, sorted by name. */
export function parse(settings: unknown, base: string | null = null): Setting[] {
  if (!isMapping(settings)) {
    throw new Error(
      `lists must be a mapping of list name to entries, got ${
        settings === null ? "null" : Array.isArray(settings) ? "array" : typeof settings}`,
    );
  }
  return Object.keys(settings).sort(byCodePoint).map((name): Setting => {
    if (!NAMES.includes(name)) {
      throw new Error(`unknown word list ${JSON.stringify(name)}; known: ${NAMES.join(", ")}`);
    }
    const [operation, entries] = entriesOf(name, settings[name], base);
    return [name, operation, entries];
  });
}

/** Whether a notable-people entry is short-tier: one token, or a particle-led pair or triple. */
function isShort(key: string): boolean {
  const tokens = key.split(" ");
  return tokens.length === 1 || (tokens.length <= 3 && PARTICLES.has(tokens[0]!));
}

/** The twelve lists after a host's settings, compiled once per distinct setting. */
export class ListSet {
  readonly key: readonly Setting[];
  #built = new Map<string, unknown>();

  constructor(key: readonly Setting[]) {
    this.key = key;
  }

  #setting(name: string): readonly [string, readonly string[]] | null {
    for (const [listed, operation, entries] of this.key) if (listed === name) return [operation, entries];
    return null;
  }

  #apply(name: string, bundled: ReadonlySet<string>): ReadonlySet<string> {
    const setting = this.#setting(name);
    if (setting === null) return bundled;
    const [operation, entries] = setting;
    return operation === REPLACE ? new Set(entries) : new Set([...bundled, ...entries]);
  }

  #memo<T>(slot: string, build: () => T): T {
    if (!this.#built.has(slot)) this.#built.set(slot, build());
    return this.#built.get(slot) as T;
  }

  /** The gazetteer with this set's tiers swapped; title heads and prefixes rederive from it. */
  get gazetteer(): GazetteerIndex {
    return this.#memo("gazetteer", () => {
      const base = loadGazetteer();
      const tier = (name: string): ReadonlySet<string> => base.tiers.get(name) ?? new Set<string>();
      const tiers = new Map(base.tiers);
      const replacedGiven = this.#setting(GIVEN_NAMES)?.[0] === REPLACE;
      const people = this.#setting(NOTABLE_PEOPLE);
      if (people !== null) {
        const [operation, entries] = people;
        const single = new Set(entries.filter(isShort));
        const multi = new Set(entries.filter((entry) => !single.has(entry)));
        tiers.set("full", operation === REPLACE ? multi : new Set([...tier("full"), ...multi]));
        tiers.set("short", operation === REPLACE ? single : new Set([...tier("short"), ...single]));
      }
      tiers.set("given", this.#apply(GIVEN_NAMES, tier("given")));
      // Replacing the given names replaces the corroboration increment too, so the
      // list a host wrote is the whole of what vouches for a name.
      tiers.set("given_corroboration", replacedGiven ? new Set<string>() : tier("given_corroboration"));
      tiers.set("title", this.#apply(WORKS, tier("title")));
      tiers.set("literary", this.#apply(LITERARY, tier("literary")));
      tiers.set("place", this.#apply(PLACES, tier("place")));
      tiers.set("demonym", this.#apply(DEMONYMS, tier("demonym")));
      tiers.set("settlement", this.#apply(SETTLEMENTS, tier("settlement")));
      return new GazetteerIndex({ ...base, tiers });
    });
  }

  get neverCapitalised(): ReadonlySet<string> {
    return this.#memo("never", () => this.#apply(STOP_WORDS_NEVER_CAPITALISED, NEVER_CAPITALISED));
  }

  /** Never-capitalised (as swapped) plus sometimes-capitalised (as swapped). */
  get stopWords(): ReadonlySet<string> {
    return this.#memo("stop", () =>
      new Set([...this.neverCapitalised, ...this.#apply(STOP_WORDS_SOMETIMES_CAPITALISED, SOMETIMES_CAPITALISED)]));
  }

  get wordsBesideAName(): ReadonlySet<string> {
    return this.#memo("beside", () => this.#apply(WORDS_BESIDE_A_NAME, BUNDLED_WORDS_BESIDE_A_NAME));
  }

  get wordsBeforeALandmark(): ReadonlySet<string> {
    return this.#memo("before_landmark", () => this.#apply(WORDS_BEFORE_A_LANDMARK, BUNDLED_WORDS_BEFORE_A_LANDMARK));
  }

  get honorifics(): readonly string[] {
    return this.#memo("honorifics", () => {
      const setting = this.#setting(HONORIFIC_LIST);
      if (setting === null) return HONORIFICS;
      const [operation, entries] = setting;
      if (operation === REPLACE) return entries;
      return [...HONORIFICS, ...entries.filter((entry) => !HONORIFICS.includes(entry))];
    });
  }

  get honorificSet(): ReadonlySet<string> {
    return this.#memo("honorificSet", () => new Set(this.honorifics.map((h) => h.toLowerCase())));
  }

  get candidateRe(): RegExp {
    return this.#memo("candidateRe", () => compileCandidateRe(this.honorifics));
  }
}

/**
 * The list set for `lists`, else `VICARY_LISTS`, else `null` (the bundled lists).
 *
 * An empty mapping is a setting that changes nothing: it is `null` too, so the
 * default path never sees an override object.
 */
export function resolve(lists?: ListsOption | ListSet | null): ListSet | null {
  if (lists instanceof ListSet) return lists;
  if (lists !== undefined && lists !== null) return compiled(parse(lists, null));
  const path = (process.env[LISTS_ENV_VAR] ?? "").trim();
  if (path === "") return null;
  const file = resolvePath(path);
  if (envMemo !== null && envMemo.files[0] === file && stampOf(envMemo.files) === envMemo.stamp) return envMemo.set;
  // Stamp each file before reading it, so an edit that lands mid-read forces a re-read next call.
  const fileStamp = stampOf([file]);
  let given: unknown;
  let named: string[];
  let stamp: string;
  let set: ListSet | null;
  try {
    given = JSON.parse(decodeUtf8(readFileSync(path)));
    const base = dirname(file);
    named = listFiles(given, base);
    stamp = [fileStamp, ...named.map((f) => stampOf([f]))].join("\0");
    set = compiled(parse(given, base));
  } catch (error) {
    throw new Error(`${LISTS_ENV_VAR}=${path}: ${(error as Error).message}`);
  }
  envMemo = { files: [file, ...named], stamp, set };
  return set;
}

/** The list files a parsed `VICARY_LISTS` mapping names, resolved beside it. */
function listFiles(given: unknown, base: string): string[] {
  return Object.values(given as Record<string, unknown>).flatMap((value) => {
    const inner = isMapping(value) ? Object.values(value)[0] : value;
    return typeof inner === "string" ? [resolvePath(base, inner)] : [];
  });
}

/** Each file's mtime and size; a file that went missing stamps as such, so the next call re-reads and refuses. */
function stampOf(files: readonly string[]): string {
  return files.map((file) => {
    try {
      const stat = statSync(file);
      return `${stat.mtimeMs}:${stat.size}`;
    } catch {
      return "missing";
    }
  }).join("\0");
}

/** The one compiled set for `key`, least recently used evicted past `CACHE_LIMIT`. */
function compiled(key: Setting[]): ListSet | null {
  if (key.length === 0) return null;
  const id = JSON.stringify(key);
  let found = cache.get(id);
  if (found === undefined) found = new ListSet(key);
  else cache.delete(id);
  cache.set(id, found);
  if (cache.size > CACHE_LIMIT) cache.delete(cache.keys().next().value!);
  return found;
}
