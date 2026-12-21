/**
 * Full calendar dates (day, month and year), read wherever they appear.
 *
 * A port of `python/src/vicary/dates.py`. A full date whose year falls in the last
 * `RECENT_YEARS` years may be a student's or a relative's birth date even with no cue
 * beside it ("My mom wrote 3/14/2011 in my baby book"), so the classifier masks it as
 * one. A date the assignment's sources also print ("NHTSA, 8 May 2019") is the
 * source's, not the writer's, and stays.
 */

import { rx } from "./whitespace.js";

/** How far back a full date is still read as a possible birth date (Blake, 2026-12-19). */
export const RECENT_YEARS = 64;

/** A date as `[year, month, day]`. */
export type FullDate = readonly [number, number, number];

// ASCII digits and letters only, as in Python: a Unicode `\d` or case fold differs between engines.
const D = "[0-9]";
const NOT_WORD_BEFORE = "(?<![\\p{L}\\p{N}_])";
const NOT_WORD_AFTER = "(?![\\p{L}\\p{N}_])";

const MONTHS = [
  "january", "february", "march", "april", "may", "june", "july",
  "august", "september", "october", "november", "december",
];
const MONTH_NUMBER = new Map<string, number>();
MONTHS.forEach((name, i) => MONTH_NUMBER.set(name, i + 1));
MONTHS.forEach((name, i) => MONTH_NUMBER.set(name.slice(0, 3), i + 1));
MONTH_NUMBER.set("sept", 9);
/** `word` matching either ASCII case only, so "ſept" is no month in any port. */
const asciiCaseless = (word: string): string => [...word].map((c) => `[${c}${c.toUpperCase()}]`).join("");
const MONTH = `(${[...MONTH_NUMBER.keys()].sort((a, b) => b.length - a.length).map(asciiCaseless).join("|")})\\.?`;
const DAY = `(${D}{1,2})(?:${["st", "nd", "rd", "th"].map(asciiCaseless).join("|")})?`;
const NUMERIC_DATE = `(?<![0-9/-])(${D}{1,2})([/-])(${D}{1,2})\\2(${D}{4}|${D}{2})(?![0-9/-])`;
const FULL_DATE = rx(
  NUMERIC_DATE +
    `|${NOT_WORD_BEFORE}${MONTH}\\s+${DAY},?\\s+(${D}{4})${NOT_WORD_AFTER}` +
    `|${NOT_WORD_BEFORE}${DAY}\\s+(?:${asciiCaseless("of")}\\s+)?${MONTH},?\\s+(${D}{4})${NOT_WORD_AFTER}`,
  "gu",
);
// A year is two or four ASCII digits, and only the numeric form takes two: a text with
// no two-digit run holds no date, one with no four-digit run only numeric ones.
const NUMERIC_ONLY = rx(NUMERIC_DATE, "gu");
const TWO_DIGITS = /[0-9]{2}/;
const FOUR_DIGITS = /[0-9]{4}/;

/** Python's `datetime.date(year, month, day)` accepts it. */
function validDate(year: number, month: number, day: number): boolean {
  if (year < 1 || year > 9999 || month < 1 || month > 12 || day < 1) return false;
  const leap = year % 4 === 0 && (year % 100 !== 0 || year % 400 === 0);
  const days = [31, leap ? 29 : 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][month - 1]!;
  return day <= days;
}

/**
 * `[start, end, [year, month, day]]` for each valid full date in `text`. Numeric
 * dates read month first, as US schools write them.
 */
export function fullDates(text: string): Array<[number, number, FullDate]> {
  const out: Array<[number, number, FullDate]> = [];
  if (!TWO_DIGITS.test(text)) return out;
  const thisYear = new Date().getFullYear();
  for (const m of text.matchAll(FOUR_DIGITS.test(text) ? FULL_DATE : NUMERIC_ONLY)) {
    let month: number;
    let day: number;
    let year: number;
    if (m[1] !== undefined) {
      month = Number(m[1]);
      day = Number(m[3]!);
      year = Number(m[4]!);
      if ([...m[4]!].length === 2) year += 2000 + year <= thisYear ? 2000 : 1900;
    } else if (m[5] !== undefined) {
      month = MONTH_NUMBER.get(m[5].toLowerCase())!;
      day = Number(m[6]!);
      year = Number(m[7]!);
    } else {
      day = Number(m[8]!);
      month = MONTH_NUMBER.get(m[9]!.toLowerCase())!;
      year = Number(m[10]!);
    }
    if (!validDate(year, month, day)) continue;
    out.push([m.index, m.index + m[0].length, [year, month, day]]);
  }
  return out;
}

/** Whether `date`'s year is within the last `RECENT_YEARS` years. */
export function isRecent(date: FullDate): boolean {
  const thisYear = new Date().getFullYear();
  return thisYear - RECENT_YEARS <= date[0] && date[0] <= thisYear;
}

/** A date as the key {@link datesIn} holds it under. */
export function dateKey(date: FullDate): string {
  return date.join("-");
}

/** Every full date the given texts print, as {@link dateKey} keys. */
export function datesIn(texts: Iterable<string>): ReadonlySet<string> {
  const out = new Set<string>();
  for (const text of texts) for (const [, , date] of fullDates(text)) out.add(dateKey(date));
  return out;
}
