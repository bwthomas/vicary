// The one whitespace class every port reads: the Unicode White_Space property. Its 25
// characters are listed in conformance/whitespace.json. U+001C-001F, which Python's `\s`
// also matches, and U+FEFF, which JavaScript's `\s` and `trim()` match, are not members.
// Text is never stripped, split or matched against `\s` except through this module.

/** The class body, for use inside `[...]`. */
export const WS_RANGES =
  "\\t-\\r\\x20\\x85\\xa0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000";
/** The class on its own. */
export const WS_CLASS = `[${WS_RANGES}]`;

const EDGES = new RegExp(`^${WS_CLASS}+|${WS_CLASS}+$`, "g");
const RUN = new RegExp(`${WS_CLASS}+`);
const NOT_SPACE = new RegExp(`[^${WS_RANGES}]`);

/** `source` with `\s` and `\S` read as the White_Space class. */
export function pinSource(source: string): string {
  let out = "";
  let inClass = false;
  for (let i = 0; i < source.length; i++) {
    const ch = source[i]!;
    if (ch === "\\" && i + 1 < source.length) {
      const next = source[i + 1]!;
      if (next === "s") out += inClass ? WS_RANGES : WS_CLASS;
      else if (next === "S" && !inClass) out += `[^${WS_RANGES}]`;
      else out += ch + next;
      i += 1;
    } else if (inClass) {
      if (ch === "]") inClass = false;
      out += ch;
    } else if (ch === "[") {
      inClass = true;
      out += ch;
      if (source[i + 1] === "^") out += source[++i];
      if (source[i + 1] === "]") out += `\\${source[++i]}`;
    } else out += ch;
  }
  return out;
}

/** A pattern from source text, `\s` and `\S` pinned. */
export const rx = (source: string, flags?: string): RegExp =>
  new RegExp(pinSource(source), flags);

/** `re` with `\s` and `\S` pinned, flags kept. */
export const pin = (re: RegExp): RegExp => rx(re.source, re.flags);

/** Python's bare `str.strip()` over White_Space. */
export const strip = (text: string): string => text.replace(EDGES, "");

/** Python's bare `str.split()` over White_Space: fields between runs, none empty. */
export const split = (text: string): string[] => text.split(RUN).filter((part) => part !== "");

/** Python's `not text.strip()` over White_Space. */
export const blank = (text: string): boolean => !NOT_SPACE.test(text);
