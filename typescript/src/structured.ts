/**
 * Structured entities and interpolated identity — the two legs regex does well.
 *
 * Structured entities (EMAIL, PHONE, SSN, CARD, IP, ZIP, street ADDRESS) are
 * *syntax*, and regex scored **100%** on them in the harness that measured the
 * Bedrock Guardrail at 97.3%. No model beats 100%, and a regex is free and
 * sub-millisecond.
 *
 * The student's own name and school are the NAME/SCHOOL spans that matter most,
 * and they are not being guessed at: the caller knows who submitted the essay.
 * Interpolating those into patterns turns the hardest category for a detector
 * into an exact match.
 *
 * **Order is the contract, not an optimisation.** The first pattern to claim a
 * span wins, and placeholder indices follow mint order, so reordering these
 * tables changes the output bytes even when it changes no verdict. EMAIL and URL
 * run first, because a school-issued address and a profile URL *contain* the
 * writer's name and both are anchored too tightly to take one out of prose;
 * identity next (an address line can otherwise swallow a surname); SSN and CARD
 * before the generic digit runs; ZIP and AGE last, because both are bare digits
 * and would claim characters belonging to a phone, card or address.
 *
 * ## Regex dialect
 *
 * These are ported from Python `re`, which differs from JavaScript `RegExp` in
 * two ways that touch this file. Both are documented at their sites and pinned by
 * a differential test rather than reasoned about:
 *
 * * `\w` and `\b` are Unicode-aware in Python and ASCII-only in JavaScript. Every
 *   `\w` here is written out as an explicit class so the two agree. `\b` is left
 *   as-is in the structured patterns, which is exact for the ASCII
 *   neighbourhoods they match; `wordPattern` cannot make that assumption, since
 *   the literal it wraps is a caller's name, so it spells its boundaries out.
 * * The `u` flag is set only where a pattern needs it — the three patterns built
 *   from `W`, and `wordPattern`. It is deliberately absent elsewhere, because it
 *   bans the identity escapes (`\#`, `\-`) that a direct port of the Python
 *   source produces and buys nothing on a pattern that is ASCII by construction.
 */

import { pin, rx, split as stripSplit, strip as stripWs } from "./whitespace.js";
import { ALL_ON, KEEP, ON, SKIP } from "./categories.js";
import { ibanSpans, vinSpans } from "./identifiers.js";
import { dateKey, fullDates, isRecent } from "./dates.js";
import { isACommonLowerCaseWord, STOP_WORDS } from "./candidates.js";
import { active as activeLists } from "./listScope.js";
import type { SourceAllowlist } from "./sources.js";
import { literaryReading } from "./candidates.js";
import { global, PlaceholderMinter } from "./minter.js";

// ---------------------------------------------------------------------------
// Structured entities
// ---------------------------------------------------------------------------

/**
 * Python's `\w`, written out.
 *
 * JavaScript's `\w` is `[A-Za-z0-9_]` with or without the `u` flag, where
 * Python's is Unicode-aware. A phone number preceded by an accented letter would
 * match here and not there if this were left as `\w`.
 */
const W = "\\p{L}\\p{N}_";

/**
 * Practical email shape. Deliberately not RFC 5322 — the full grammar matches
 * strings no student writes and is a known source of catastrophic backtracking.
 */
const EMAIL = /\b[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}\b/g;

/**
 * US SSN. Excludes the never-issued ranges (000/666/9xx area, 00 group, 0000
 * serial) so dates and score ranges don't trip it.
 */
const SSN = rx(
  `\\b(?!000|666|9\\d{2})\\d{3}[-\\s](?!00)\\d{2}[-\\s](?!0000)\\d{4}\\b` +
    // Bare nine digits too: 0 of 15,593 Persuade 2.0 essays hold one, so it costs no prose.
    `|(?<![${W}$.,/-])(?!000|666|9\\d{2})\\d{3}(?!00)\\d{2}(?!0000)\\d{4}(?![${W}-]|[.,/]\\d)`,
  "gu",
);

/**
 * Candidate payment-card runs, 13–19 digits with optional space/hyphen grouping.
 * Luhn-checked below, because an un-checked pattern this loose eats any long
 * number a student writes.
 */
const CARD_CANDIDATE = /\b(?:\d[ -]?){12,18}\d\b/g;

/**
 * NANP phone, plus common international prefix. Requires separators or parens
 * somewhere so a bare 10-digit number isn't assumed to be a phone.
 */
const PHONE = rx(
  `(?<![${W}-])` +
    `(?:\\+?\\d{1,3}[-.\\s]?)?` + // optional country code
    `(?:` +
    `\\(\\d{3}\\)[-.\\s]*\\d{3}[-.\\s]?\\d{4}` + // (555) 555-5555
    `|\\d{3}[-.\\s]\\d{3}[-.\\s]\\d{4}` + // 555-555-5555 / 555.555.5555
    `|(?<![$.,/])[2-9]\\d{2}[2-9]\\d{6}(?![.,/]\\d)` + // bare NANP; 0 in 15,593 Persuade essays
    `)` +
    `(?:\\s*(?:x|ext\\.?|extension)\\s*\\d{1,6})?` +
    `(?![${W}-])`,
  "gu",
);

const IP =
  /\b(?:(?:25[0-5]|2[0-4]\d|1\d{2}|[1-9]?\d)\.){3}(?:25[0-5]|2[0-4]\d|1\d{2}|[1-9]?\d)\b/g;

/**
 * US street address: number + street words + a suffix. The suffix list is what
 * keeps this from matching "I ran 3 miles down the road" — a bare
 * number-plus-words pattern has an unacceptable false-positive rate in prose.
 */
/** USPS state, district, territory and military codes. */
const USPS_STATES =
  "AL|AK|AZ|AR|CA|CO|CT|DE|DC|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|MN|MS|MO|MT|NE|NV" +
  "|NH|NJ|NM|NY|NC|ND|OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VT|VA|WA|WV|WI|WY|PR|GU|VI|AS|MP" +
  "|FM|MH|PW|AA|AE|AP";

// Python's list plus the USPS Publication 28 primary suffixes, full names only.
const STREET_SUFFIX =
  "(?:Street|St|Avenue|Ave|Boulevard|Blvd|Road|Rd|Drive|Dr|Lane|Ln|Court|Ct|Circle|Cir|" +
  "Place|Pl|Terrace|Ter|Way|Parkway|Pkwy|Highway|Hwy|Trail|Trl|Square|Sq|Loop|Alley|Com" +
  "mons|Annex|Arcade|Bayou|Beach|Bend|Bluffs?|Bottom|Branch|Bridge|Brooks?|Burgs?|Bypas" +
  "s|Camp|Canyon|Cape|Causeway|Centers?|Cliffs?|Club|Common|Corners?|Course|Courts|Cove" +
  "s?|Creek|Crescent|Crest|Crossing|Crossroad|Curve|Dale|Dam|Divide|Drives|Estates?|Exp" +
  "ressway|Extensions?|Falls?|Ferry|Fields?|Flats?|Forest|Forge|Forks?|Fort|Freeway|Gar" +
  "dens?|Gateway|Glens?|Greens?|Groves?|Harbors?|Haven|Heights|Hills?|Hollow|Inlet|Isla" +
  "nd|Islands|Isle|Junctions?|Knolls?|Lakes?|Landing|Light|Lights|Lodge|Manors?|Meadows" +
  "?|Mews|Mills?|Motorway|Mount|Mountains?|Neck|Orchard|Oval|Overpass|Parks|Pass|Passag" +
  "e|Path|Pike|Pines?|Plains?|Plaza|Points?|Ports?|Prairie|Radial|Ramp|Ranch|Rapids?|Re" +
  "st|Ridges?|River|Roads|Route|Row|Rue|Run|Shoals?|Shores?|Skyway|Springs?|Spurs?|Squa" +
  "res|Station|Stravenue|Stream|Streets|Summit|Throughway|Trace|Track|Trafficway|Tunnel" +
  "|Turnpike|Underpass|Unions?|Valleys?|Viaduct|Views?|Villages?|Ville|Vista|Walks?|Wal" +
  "l|Ways|Wells?|Park|Circles|Fords?|Forges|Keys?|Land|Loaf|Locks?|Mall|Mission|Parkways|Via)";

/** Prepositions that make a four-digit year a date rather than a house number. */
const YEAR_NOT_AFTER = ['in', 'In', 'IN', 'by', 'By', 'of', 'Of', 'since', 'Since', 'until', 'Until', 'from', 'From', 'after', 'After', 'before', 'Before', 'during', 'During', 'around', 'Around', 'circa', 'Circa', 'year', 'Year', 'the', 'The', 'a', 'A', 'new', 'New']
  .map((w) => `(?<!\\b${w}\\s)`)
  .join("");
/** A number a document cites is not a house number: "paragraph 24 Carlos Arturo Plaza". */
const NUM_NOT_AFTER = ['paragraph', 'Paragraph', 'page', 'Page', 'chapter', 'Chapter', 'section', 'Section', 'line', 'Line', 'figure', 'Figure', 'verse', 'Verse']
  .map((w) => `(?<!\\b${w}\\s)`)
  .join("");

const ADDRESS = rx(
  `\\b(?=\\d)${NUM_NOT_AFTER}(?:(?!(?:1[5-9]|20)\\d\\d\\b)\\d{1,6}|${YEAR_NOT_AFTER}(?:1[5-9]|20)\\d\\d)\\s+` +
    `(?:[NSEW]\\.?|North|South|East|West|Northeast|Northwest|Southeast|Southwest)?\\s*` +
    `(?:[A-Z][A-Za-z.'-]*\\s+){0,4}` +
    `${STREET_SUFFIX}\\b\\.?` +
    // `#` unescaped: `\#` is a SyntaxError under the `u` flag and an identity
    // escape without it. The Python source writes `\#`; they mean the same char.
    `(?:\\s*,?\\s*(?:Apt|Apartment|Suite|Ste|Unit|#)\\.?\\s*[${W}-]+)?` +
    // The city of a full address, only when a USPS state code follows (which stays).
    `(?:,\\s*(?:[A-Z][A-Za-z.'-]*\\s+){0,2}[A-Z][A-Za-z.'-]*(?=,?\\s+(?:${USPS_STATES})\\b))?`,
  "gu",
);

/** Suffixes common enough in prose that a lowercase address needs a name-like street word before them. */
const CORE_STREET_SUFFIXES: ReadonlySet<string> = new Set([
  "street", "st", "avenue", "ave", "road", "rd", "drive", "dr", "lane", "ln", "court",
  "ct", "boulevard", "blvd", "way", "place", "pl", "circle", "cir", "terrace", "ter",
  "trail", "trl", "parkway", "pkwy", "highway", "hwy",
]);

/** The street address written in lowercase ("1234 smith lane apt. 5, boise, id"); the words are read in code. */
const ADDRESS_LC = rx(
  `\\b(?=\\d)${NUM_NOT_AFTER}(?:(?!(?:1[5-9]|20)\\d\\d\\b)\\d{1,6}|${YEAR_NOT_AFTER}(?:1[5-9]|20)\\d\\d)\\s+` +
    `(?:(?:[nsew]\\.?|north|south|east|west|northeast|northwest|southeast|southwest)\\s+)?` +
    `((?:[a-z][a-z.'-]*\\s+){1,3}?)` +
    `(${STREET_SUFFIX.toLowerCase()})\\b\\.?` +
    `(?:\\s*,?\\s*(?:apt|apartment|suite|ste|unit|#)\\.?\\s*[${W}-]+)?` +
    `(?:(?:,|\\s+in)\\s+(?:[a-z][a-z.'-]*\\s+){0,2}[a-z][a-z.'-]*` +
    `(?=,?\\s+(?:${USPS_STATES.toLowerCase()})\\b|,?\\s+\\d{5}\\b))?`,
  "gud",
);

/** What says a lowercase number-and-street run is an address: a cue right before it
 * ("we live at", "ship it to", "return to:", "come over it is"), or a unit, a state code or a ZIP right after it. */
const ADDRESS_CUE_BEFORE_LC = rx(
  "(?:(?<![a-z])(?:live|lives|lived|living|stay|stays|staying|house|home|address|apartment" +
    "|party|located|moved|move)(?:[ \\t]+(?:is|was|at|to|on))?" +
    "|(?<![a-z])(?:ship|send|mail|deliver|bring|return)[ \\t]+" +
    "(?:it|them|this|that|everything)?[ \\t]*to:?" +
    "|(?<![a-z])return[ \\t]+to[ \\t]*:" +
    "|(?<![a-z])come[ \\t]+over[ \\t]+(?:it|it's|its)(?:[ \\t]+is)?" +
    ")[ \\t]+(?![\\s\\S])",
  "u",
);
const ADDRESS_CONFIRMED_AFTER_LC = rx(
  "\\s*,?\\s*(?:apt|apartment|suite|ste|unit|#)\\b" +
    "|(?:,|\\s+in)?\\s+(?:[a-z][a-z.'-]*\\s+){0,2}[a-z][a-z.'-]*,?" +
    `\\s+(?:${USPS_STATES.toLowerCase()}),?\\s+\\d{5}\\b`,
  "uy",
);

/** A plural right after a number means it is a count ("12000 ants"); these words do not. */
const PLURAL_NEXT =
  "[ \\t]+(?:people|children|men|women|feet|rpm|mph|percent" +
  "|(?!(?:is|was|has|as|this|its|us|does|says|means|always|sometimes|besides" +
  "|afterwards|nowadays|plus|unless" +
  "|across|perhaps|works|stays|covers|starts)\\b)[a-z]+s)\\b";
/** A lowercase word that opens no new clause or phrase means the same ("12000 angry people"). */
const NOUN_NEXT =
  "[ \\t]+(?!(?:and|is|was|has|had|as|in|on|at|near|by|but|so|because|with|where" +
  "|which|when|while|since|for|that" +
  "|if|until|till|before|after|though|although|next|across|we|i|he|she|they|it" +
  "|you|my|our|his|her|their|your|this" +
  "|the|a|now|please|right|not|just|from|also|still|there|here|too|usa|us|always" +
  "|sometimes|perhaps|unless|plus" +
  "|does|says|means|besides|who|close|down|up|around|between|inside|outside" +
  "|behind|during|last|every|then|forever" +
  "|to(?![ \\t]+[0-9]))\\b)[a-z]";
/** A ZIP within a few words after an address the lowercase pass found: ", id 83702". */
const ZIP_AFTER_ADDRESS = rx(
  "[\\s,]*(?:(?:[a-z.'-]+[\\s,]+){1,3}?(?!\\d+" + PLURAL_NEXT + ")|(?!\\d+" + NOUN_NEXT + "))(\\d{5}(?:-\\d{4})?)\\b",
  "y",
);
/** The city, state and ZIP later in an address's sentence: "... and it's in boise id
 * 83702". Only the city word (with a leading "new", "san", ...) and the ZIP are claimed. */
const CITY_STATE_ZIP_LC = rx(
  "(?<city>(?:\\b(?:north|south|east|west|new|port|lake|fort|mount|saint|san|santa|los|las|el)\\s+)?"
    + `\\b[a-z][a-z.'-]*),?\\s+(?:${USPS_STATES.toLowerCase()}),?\\s+(?<zip>\\d{5}(?:-\\d{4})?)\\b`,
  "gd",
);
const SENTENCE_END = /[.!?\n]/;
/** Where an address's city stops being looked for: a mailing block runs onto the next
 * line ("7915 richardson tunnel\nfarmermouth, mn 25089"), so a single newline doesn't end it. */
const ADDRESS_BLOCK_END = rx(
  "(?<![a-z])(?:apt|ste|no|st|ave|rd|dr|ln|blvd|ct|hwy|pkwy|mt|ft|[nsew])\\.(?=[ \\t]+[a-z0-9#])"
    + "|([.!?]|\\n[ \\t]*\\n)",
  "gd",
);
/** The ZIP-less last line of a mailing block, right after the street line: "\ndouglasberg or". */
const CITY_STATE_LINE_LC = rx(
  "[ \\t,]*\\n[ \\t]*([a-z][a-z.'-]*(?:[ \\t]+[a-z][a-z.'-]*){0,2}?),?[ \\t]+"
    + `(?:${USPS_STATES.toLowerCase()})\\b`,
  "yd",
);
/** The city right after an address, with no state or ZIP behind it: "50191 gutierrez
 * squares, lubbock, and it took ...", "600 dunn junctions, kevinburgh and the zip is". */
const ADDRESS_CITY_TAIL_LC = rx(
  ",[ \\t]+([a-z][a-z.'-]*(?:[ \\t]+[a-z][a-z.'-]*){0,2})(?=[ \\t]*(?:[,.!?;:\\n]|$|[ \\t]and\\b))",
  "yd",
);
/** A town later in the address's sentence: "... at 233 johns river before we moved to a
 * bigger place in bakersfield." The run after "in" must close the clause, or stop at a stop
 * word that goes on with it ("in springfield before the 12th"): see `sentenceTowns`. */
const ADDRESS_SENTENCE_TOWN_LC = rx(
  "(?<![a-z])in[ \\t]+([a-z][a-z.'-]*(?:[ \\t]+[a-z][a-z.'-]*){0,2})"
    + "(?:(?=[ \\t]*(?:[,.!?;:\\n]|$|\\d{5}\\b))|[ \\t]+([a-z][a-z'-]*))?",
  "gd",
);
const TOWN_WORD_LC = /[a-z][a-z.'-]*/g;
const CLAUSE_CLOSES = /[ \t]*(?:[,.!?;:\n]|$|\d{5}\b)/y;
/** Words that lead a town's name but are ordinary words alone ("south stephanie", "port lisa"). */
const TOWN_PREFIXES_LC: ReadonlySet<string> = new Set([
  "north", "south", "east", "west", "new", "port", "lake", "fort", "mount", "saint",
  "san", "santa", "los", "las", "el",
]);

/** A run of words that reads as a town's name: no stop word, and a word no dictionary holds.
 * A leading prefix ("south", "port") may stand before the name-like word. */
function lowercaseTown(run: string): boolean {
  let words = run.split(/[ \t]+/).map((w) => strip(w, ".'-"));
  if (words.length > 1 && TOWN_PREFIXES_LC.has(words[0]!)) words = words.slice(1);
  const swapped = activeLists();
  const stops = swapped === null ? STOP_WORDS : swapped.stopWords;
  if (words.length === 0 || words.some((w) => stops.has(w))) return false;
  return !isACommonLowerCaseWord(words[0]!);
}

/** Where an address's sentence or mailing block ends, an abbreviation's "." aside. */
function addressBlockLimit(text: string, start: number, cap: number): number {
  const head = text.slice(0, cap);
  ADDRESS_BLOCK_END.lastIndex = start;
  for (let m = ADDRESS_BLOCK_END.exec(head); m !== null; m = ADDRESS_BLOCK_END.exec(head)) {
    if (m[1] !== undefined) return m.index;
  }
  return Math.min(text.length, cap);
}

/**
 * Each [start, end] of a town after "in" in an address's sentence, up to `limit`. The town
 * closes its clause or stops at a stop word ("in springfield before the 12th"). Every "in"
 * is tried, so a rejected run ("in it in boise") does not hide the next one.
 */
function sentenceTowns(text: string, start: number, limit: number): Array<[number, number]> {
  const window = text.slice(0, limit);
  const swapped = activeLists();
  const stops = swapped === null ? STOP_WORDS : swapped.stopWords;
  const out: Array<[number, number]> = [];
  let pos = start;
  while (pos <= window.length) {
    ADDRESS_SENTENCE_TOWN_LC.lastIndex = pos;
    const m = ADDRESS_SENTENCE_TOWN_LC.exec(window);
    if (m === null) break;
    pos = m.index + 2;
    const at = m.indices![1]![0];
    const words = [...m[1]!.matchAll(TOWN_WORD_LC)].map((w): [number, number, string] =>
      [at + w.index, at + w.index + w[0].length, w[0]]);
    // A leading prefix ("new tracy") is no stop: lowercaseTown reads it.
    const lead = words.length > 1 && TOWN_PREFIXES_LC.has(words[0]![2]) ? 1 : 0;
    const found = words.findIndex((w, k) => k >= lead && stops.has(strip(w[2], ".'-")));
    const cut = found === -1 ? null : found;
    CLAUSE_CLOSES.lastIndex = m.indices![1]![1];
    if (cut === null && !CLAUSE_CLOSES.test(window) && (m[2] === undefined || !stops.has(m[2]))) continue;
    const run = cut === null ? words : words.slice(0, cut);
    if (run.length > 0 && lowercaseTown(text.slice(run[0]![0], run[run.length - 1]![1]))) {
      out.push([run[0]![0], run[run.length - 1]![1]]);
    }
  }
  return out;
}

/** Python's `str.strip(chars)`. */
function strip(text: string, chars: string): string {
  let a = 0;
  let b = text.length;
  while (a < b && chars.includes(text[a]!)) a += 1;
  while (b > a && chars.includes(text[b - 1]!)) b -= 1;
  return text.slice(a, b);
}

/** No stop word among the street words, and a name-like one before a rare suffix; `confirmed` (a cue before, or a unit, city, state or ZIP after) stands in for the name-like word. */
function lowercaseAddressOk(words: string, suffix: string, confirmed = false): boolean {
  const tokens = stripSplit(words);
  const swapped = activeLists();
  const stops = swapped === null ? STOP_WORDS : swapped.stopWords;
  if (tokens.some((t) => stops.has(strip(t, ".'-")))) return false;
  // A common plural after the number counts things: "2 kids per court".
  if (tokens[0]!.endsWith("s") && isACommonLowerCaseWord(tokens[0]!) && !confirmed) return false;
  return confirmed || CORE_STREET_SUFFIXES.has(strip(suffix, ".")) ||
    tokens.some((t) => !isACommonLowerCaseWord(strip(t, ".'-")));
}

/** A ZIP the word "zip" names, on either side: "zip code is 44301", "the 44301 zip code". */
const ZIP_AFTER_CUE = new RegExp(
  "(?<![0-9_A-Za-zÀ-ÖØ-öø-ɏ])zip(?:[ \\t-]?codes?(?![0-9_A-Za-zÀ-ÖØ-öø-ɏ])|" +
  "(?![0-9_A-Za-zÀ-ÖØ-öø-ɏ])(?![ \\t]+(?:to|there|here)\\b" +
  "|[^0-9]{0,40}[0-9]{5}[ \\t]+" +
  "(?:people|children|men|women|feet|percent|miles|times|years|days|dollars)\\b))" +
  "(?:['’]s\\b)?" +
  "(?:[ \\t\\r\\n]*(?:[:#=,(-]|(?:there|here|now|also|is|are|was|were|number|to" +
  "|of)\\b)){0,4}" +
  "[ \\t\\r\\n]*([0-9]{5}(?:-[0-9]{4})?)(?![0-9A-Za-z_-]|[.,/][0-9])",
  "gi",
);
const ZIP_BEFORE_CUE = new RegExp(
  "(?<![0-9A-Za-z_$£€.,/-])([0-9]{5}(?:-[0-9]{4})?)(?:,?[ \\t]+|[ \\t]*=[ \\t]*)" +
  "(?:(?:is|was)[ \\t]+)?(?:also[ \\t]+)?" +
  "(?:(?:my|our|the|his|her|their|your)[ \\t]+)?(?:(?:home|old|new)[ \\t]+)?zip" +
  "(?![0-9_A-Za-zÀ-ÖØ-öø-ɏ])" +
  "(?![ \\t-]*(?:codes|lines?|ties?|files?|bags?|locks?)\\b)",
  "gi",
);
/** A ZIP after a state, or after "in" or "from" and a place: "from Akron 44301 and". */
const ZIP_AFTER_PLACE = new RegExp(
  "(?<![0-9_A-Za-zÀ-ÖØ-öø-ɏ])(?:(?:" +
  "[Aa]labama|[Aa]laska|[Aa]rizona|[Aa]rkansas|[Cc]alifornia|[Cc]olorado" +
  "|[Cc]onnecticut" +
  "|[Dd]elaware|[Ff]lorida|[Gg]eorgia|[Hh]awaii|[Ii]daho|[Ii]llinois|[Ii]ndiana" +
  "|[Ii]owa" +
  "|[Kk]ansas|[Kk]entucky|[Ll]ouisiana|[Mm]aine|[Mm]aryland|[Mm]assachusetts" +
  "|[Mm]ichigan" +
  "|[Mm]innesota|[Mm]ississippi|[Mm]issouri|[Mm]ontana|[Nn]ebraska|[Nn]evada" +
  "|[Nn]ew[ \\t]+(?:[Hh]ampshire|[Jj]ersey|[Mm]exico|[Yy]ork)" +
  "|[Nn]orth[ \\t]+(?:[Cc]arolina|[Dd]akota)|[Oo]hio|[Oo]klahoma|[Oo]regon" +
  "|[Pp]ennsylvania|[Rr]hode[ \\t]+[Ii]sland|[Ss]outh[ \\t]+(?:[Cc]arolina" +
  "|[Dd]akota)" +
  "|[Tt]ennessee|[Tt]exas|[Uu]tah|[Vv]ermont|(?:[Ww]est[ \\t]+)?[Vv]irginia" +
  "|[Ww]ashington" +
  "|[Ww]isconsin|[Ww]yoming" +
  "),?|(?:[Ii]n|[Ff]rom|[Nn]ear|to)[ \\t]+(?!(?:Room|Page|Unit|Number|Route" +
  "|Highway|Building|Level)\\b)" +
  "[A-ZÀ-ÖØ-Þ][A-Za-zÀ-ÖØ-öø-ɏ'’-]*" +
  "(?:[ \\t]+[A-ZÀ-ÖØ-Þ][A-Za-zÀ-ÖØ-öø-ɏ'’-]*){0,2},?)[ \\t]+\\(?([0-9]{5}" +
  "(?:-[0-9]{4})?)(?![0-9A-Za-z_-]|[.,/][0-9])(?!" +
  NOUN_NEXT +
  ")",
  "g",
);
/** A ZIP in an address: right after the street, or after "in", a city or a state soon after. */
const ZIP_IN_ADDRESS = new RegExp(
  "(?:(?<!\\.)|(?=,))[ \\t\\r\\n,]*(?:(?:(?:(?:[A-Z]\\.)+|(?:[Ss]t|[Mm]t|[Ff]t|[Aa]pt" +
  "|[Ss]te|[Nn]o|[a-z])\\." +
  "|[A-Za-zÀ-ÖØ-öø-ɏ][A-Za-zÀ-ÖØ-öø-ɏ'’-]*|[0-9]{1,4}[A-Za-z]?)[ \\t\\r\\n,]+){0,4}?" +
  "(?:(?:(?:[A-Z]\\.)+|(?!(?:The|Then|About|Over|Nearly|Almost|When|With|And|But" +
  "|So)\\b)[A-ZÀ-ÖØ-Þ][A-Za-zÀ-ÖØ-öø-ɏ'’-]*)[ \\t\\r\\n,]+" +
  "(?=\\(?[0-9]{5}(?:-[0-9]{4})?(?!" +
  PLURAL_NEXT +
  "))|in[ \\t\\r\\n,]+(?=\\(?[0-9]{5}(?:-[0-9]{4})?(?!" +
  NOUN_NEXT +
  ")))" +
  "|(?=\\(?[0-9]{5}(?:-[0-9]{4})?(?!" +
  NOUN_NEXT +
  ")))\\(?([0-9]{5}(?:-[0-9]{4})?)(?![0-9A-Za-z_-]|[.,/][0-9])",
  "y",
);
/** A bracketed ZIP within three words after a street address: "42 birch lane, akron (44301)". */
const ZIP_NEAR_ADDRESS = new RegExp(
  "[ \\t,]*(?:[A-Za-zÀ-ÖØ-öø-ɏ][A-Za-zÀ-ÖØ-öø-ɏ'’-]*[ \\t,]+){1,3}?\\(([0-9]{5}" +
  "(?:-[0-9]{4})?)(?=\\)(?!" +
  NOUN_NEXT +
  "))",
  "y",
);

/** US ZIP, with the optional +4. Bounded so it can't eat a 5-digit year range. */
export const ZIP = rx(
  `\\b\\d{5}(?:-\\d{4})?\\b(?=\\s*$|\\s*[,.]|\\s+[A-Z]{2}\\b)` +
    // After a USPS state code the ZIP is a ZIP whatever follows ("ID 83702 please").
    `|(?<=\\s)(?=\\d)(?<=\\b(?:${USPS_STATES})\\s)\\d{5}(?:-\\d{4})?\\b`,
  "g",
);

/** Explicit age statements. Bare numbers are not ages; the phrasing is. */
const AGE =
  pin(/\b(?:(?:I\s+am|I'm|aged?|age(?:d)?\s+of)\s+)(\d{1,2})\b(?=\s*(?:years?\s+old)?)|\b(\d{1,2})\s+years?\s+old\b/gi);

/**
 * A student, school, lunch or library number the sentence names as one: "my ID
 * number is 12345", "student # 4471023", "ID# 88213", "my ID at school is 12345",
 * "my student number, 4471023,". Only the digits are the
 * identifier; the cue stays as the writer's prose. A bare "ID" is a cue only
 * before a marker (number, no, #, :) or after a possessive, so "Boise, ID 83702"
 * stays a ZIP. Spaces and tabs only, so a newline ends the cue.
 */
const STUDENT_ID = new RegExp(
  "\\b(?:(?:student|school|lunch|pupil|library)[ \\t]+" +
    "(?:id|i\\.d\\.|identification|number|num|no\\.?|#|code)" +
    "|(?:my|his|her|their|your|our)[ \\t]+(?:id|i\\.d\\.)" +
    "|(?:id|i\\.d\\.)(?=[ \\t]*(?:number|num\\b|no\\b|#|:)))" +
    "(?:[ \\t]*(?:number|num|no\\.?|#|code))?" +
    "(?:[ \\t]+(?:at|for|in)[ \\t]+(?:school|lunch|class|the[ \\t]+library))?" +
    "[ \\t]*(?:(?:is|was|:|-|,)[ \\t]*)*#?[ \\t]*" +
    "([0-9]{4,10})(?![0-9A-Za-z_-]|[.,/][0-9])",
  "gi",
);

/** The same number with its cue after it, in the same sentence: "Put 4471023 on the page, which is my student number." */
const STUDENT_ID_TRAIL = rx(
  "\\b([0-9]{4,10})(?![0-9A-Za-z_-]|[.,/][0-9])" +
    "(?=[^.!?\\n]{0,60}?\\b(?:is|was)\\s+(?:my|his|her|their|our)\\s+" +
    "(?:student|school|lunch|pupil|library)\\s+(?:id\\b|i\\.d\\.|identification\\b|number\\b|num\\b|no\\b|code\\b))",
  "gi",
);

/** A bare "ID" straight before its number ("Show me ID 4829173"). A state's "ID"
 * ("Boise, ID 83702") is told apart in code: see {@link isAStateId}. */
const STUDENT_ID_BARE = /\b(?:id|i\.d\.)[ \t]+([0-9]{4,10})(?![0-9A-Za-z_-]|[.,/][0-9])/gi;
/** A bare 6-9 digit run with no label ("Login: 30193507"); money and a counted noun ("1000000 people") stay. */
const UNLABELLED_ID = new RegExp(
  "(?<![0-9A-Za-z_$£€.,/-])([0-9]{6,9})(?![0-9A-Za-z_%-]|[.,/][0-9])" +
    "(?![ \\t]*(?:dollars?|bucks|cents|pounds?|euros?|people|persons|miles?|meters?|metres?" +
    "|kilometers?|km|feet|foot|inches|yards?|acres?|tons?|gallons?|liters?|years?|days?" +
    "|hours?|minutes?|seconds?|times|points?|views|followers|likes|subscribers|copies|votes" +
    "|users|kids|students|cells|degrees|percent|light)(?![a-z]))",
  "gi",
);
/** A city's last word and an optional comma, ending where the "ID" starts. */
const CITY_BEFORE = /[A-Za-z]{2,},?[ \t]+(?=\n?$)/;
const NOT_A_CITY: ReadonlySet<string> = new Set(
  "me my the an his her their our your is was use show see new this that with".split(" "),
);

/** Whether "ID <digits>" at `start` is Idaho before a ZIP, not a student ID. */
function isAStateId(text: string, start: number, digits: string): boolean {
  if (digits.length !== 5) return false;
  const head = text.slice(Math.max(0, start - 30), start);
  const city = CITY_BEFORE.exec(head);
  if (city === null) return false;
  return stripWs(head).endsWith(",") || !NOT_A_CITY.has(city[0].replace(/[ \t,]/g, "").toLowerCase());
}

/** The cheap test that lets most essays skip STUDENT_ID: no four digits, no ID. */
const FOUR_DIGITS = /[0-9]{4}/;

/** URLs. Student essays cite them, and a personal profile URL is PII. */
const URL_PATTERN =
  pin(/\bhttps?:\/\/[^\s<>"']+|\bwww\.[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+[^\s<>"']*/g);

/**
 * Anonymization markers somebody upstream already substituted for real PII.
 *
 * Text arriving with these in it has *already been redacted*, so masking them
 * again destroys information while adding none. The kinds are the closed set the
 * ASAP corpus authors used, measured over the full training set rather than taken
 * from their documentation: 14 distinct kinds across 64,166 occurrences.
 *
 * Why this is in the shipped classifier and not just the eval harness: real
 * student prose contains none of these, so production behaviour is unchanged.
 * What changes is every measurement taken over that corpus — a model trained on
 * it saw these tokens at ~22 per essay, and rewriting them to `{USERNAME}` hands
 * it a token it has never seen.
 */
const UPSTREAM_ANON_KINDS = [
  "CAPS", "NUM", "PERSON", "LOCATION", "ORGANIZATION", "MONTH", "DATE",
  "PERCENT", "TIME", "MONEY", "EMAIL", "STATE", "CITY", "DR",
] as const;

/**
 * @handles. Requires the `@` so it can't eat ordinary words, and a length floor
 * so it can't eat an email's local part (email runs first anyway). The lookahead
 * spares upstream anonymization markers; a genuine all-caps handle colliding with
 * one of those 14 words is the accepted cost, and it is the right way round — a
 * missed handle is one span, and eating `@PERSON1` corrupts every essay in the
 * evaluation corpus.
 */
const USERNAME = new RegExp(
  `(?<![${W}@.])@(?!(?:${UPSTREAM_ANON_KINDS.join("|")})\\d*\\b)[A-Za-z0-9_]{3,30}\\b`,
  "gu",
);

/** Date of birth, explicitly labelled. */
const MONTH = "(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\\.?";
/** The date after a DOB cue: numeric, "June 25, 2012" or "25 June 2012". */
const DOB_DATE =
  `(?:\\d{1,2}[/-]\\d{1,2}[/-]\\d{2,4}` +
  `|${MONTH}\\s+\\d{1,2}(?:st|nd|rd|th)?(?:,?\\s+\\d{4})?` +
  `|\\d{1,2}(?:st|nd|rd|th)?\\s+(?:of\\s+)?${MONTH}(?:,?\\s+\\d{4})?)`;
/** A leading DOB cue: "date of birth is", "birthdate:", "born on", "my birthday was on",
 * "came into the world on". The cue is masked with the date, as before. */
const DOB_LEAD =
  `(?:(?:date\\s+of\\s+birth|birth\\s*date|d\\.?o\\.?b\\.?|birthday)(?:\\s+(?:is|was))?(?:\\s+on)?` +
  `|born(?:\\s+on)?|came\\s+into\\s+(?:this|the)\\s+world(?:\\s+on)?)`;
/** A first-person birth cue later in the same clause: "June 3, 2011, the day I was born",
 * "6/3/2011 is my birthday". Only the date is masked; the cue stays as prose. */
const DOB_TRAIL =
  `(?=[^.!?\\n]{0,60}?\\b(?:(?:i\\s+was|we\\s+were)\\s+born` +
  `|(?:my\\s+(?:mom|mother|mum|parents?)\\s+had|gave\\s+birth\\s+to)\\s+me\\b(?!\\s+(?!(?:at|in)\\b)[a-z])` +
  `|(?:is|was)\\s+(?:my|our)\\s+(?:birthday|b-?day|birth\\s*date|date\\s+of\\s+birth))\\b)`;
/** A date the clause before it names as the writer's birth: "The day I was born was
 * June 3, 2011". Only the date (group 1, which ends the match) is claimed. */
const DOB_CLAUSE = rx(
  `\\b(?:day|date|night|morning)\\s+(?:that\\s+)?(?:i\\s+was|we\\s+were)\\s+born\\s+(?:was|is)` +
    `(?:\\s+on)?\\s+(${DOB_DATE})\\b`,
  "gi",
);
const DOB = rx(
  `\\b${DOB_LEAD}\\s*[:,]?\\s*${DOB_DATE}\\b|\\b(?=\\d|[jfmasond])${DOB_DATE}\\b${DOB_TRAIL}`,
  "gi",
);

/** Luhn checksum. Cuts the card pattern's false positives on long numbers. */
export function luhnOk(digits: string): boolean {
  let total = 0;
  for (let i = 0; i < digits.length; i += 1) {
    let d = digits.charCodeAt(digits.length - 1 - i) - 48;
    if (i % 2) {
      d *= 2;
      if (d > 9) d -= 9;
    }
    total += d;
  }
  return total % 10 === 0;
}

/**
 * The two structured patterns that run BEFORE identity interpolation, because
 * their match text can legitimately *contain* the writer's own name:
 * `first.last@district.org` and a profile URL ending in a name slug. Identity
 * interpolation is a literal-name substitution, so running it first left these
 * shredded rather than masked — `{NAME_2}.{NAME_1}{USERNAME_1}.k12.oh.us`
 * instead of `{EMAIL_1}`, with the domain tail surviving in the clear and the
 * span unrestorable on the round trip.
 *
 * Putting them first is safe in the direction that matters, and that asymmetry
 * is the whole argument. Both are anchored on structure a name cannot supply —
 * EMAIL needs an `@` and a dotted TLD, URL needs a scheme or a `www.` — so
 * neither can reach into prose and take a bare surname out of it. Patterns that
 * *could* still run after identity.
 */
const STRUCTURED_BEFORE_IDENTITY: ReadonlyArray<readonly [string, RegExp]> = [
  ["EMAIL", EMAIL],
  ["URL", URL_PATTERN],
];

/**
 * (placeholder kind, pattern) in application order, running AFTER identity
 * interpolation.
 *
 * CARD is handled separately because it needs the Luhn gate; ZIP and AGE run
 * after it for the reason in the module docstring.
 *
 * Numbering is unaffected by which of these two tuples a pattern sits in: the
 * minter counts per kind, so `{EMAIL_1}` is the first email whether emails are
 * matched before or after names.
 */
const STRUCTURED: ReadonlyArray<readonly [string, RegExp]> = [
  ["US_SOCIAL_SECURITY_NUMBER", SSN],
  ["IP_ADDRESS", IP],
  ["PHONE", PHONE],
  ["ADDRESS", ADDRESS],
  ["DATE_OF_BIRTH", DOB],
  ["USERNAME", USERNAME],
];

// ---------------------------------------------------------------------------
// Identity interpolation — the leg regex alone cannot do
// ---------------------------------------------------------------------------

/**
 * Given names that are also ordinary English words.
 *
 * A bare first-name match on one of these destroys prose ("Will you go", "the
 * Art of war", "a Grace period"), so a standalone occurrence is left alone; the
 * full name and the surname still mask. Skewed toward over-inclusion on purpose:
 * a missed first name is one span, a wrongly-masked common word corrupts every
 * essay that uses it.
 */
const AMBIGUOUS_GIVEN_NAMES: ReadonlySet<string> = new Set([
  "art", "bill", "brook", "chase", "dawn", "drew", "faith", "frank",
  "grace", "grant", "hope", "jack", "joy", "june", "mark", "may",
  "mercy", "miles", "nick", "pat", "patience", "penny", "rich",
  "robin", "rose", "sky", "summer", "sunny", "trinity", "will", "wills",
]);

/** Surnames common enough as words to need the same treatment. */
const AMBIGUOUS_SURNAMES: ReadonlySet<string> = new Set([
  "young", "white", "black", "green", "brown", "king", "moore", "price",
  "rich", "stone",
]);

/**
 * Who wrote the essay, so their own PII can be masked exactly.
 *
 * Every field is optional — an absent field contributes no patterns, so a caller
 * that knows only the surname still gets the surname masked.
 */
export interface StudentIdentity {
  firstName?: string | undefined;
  lastName?: string | undefined;
  schoolName?: string | undefined;
  /** Extra strings to mask verbatim (a preferred name, a district). */
  extraNames?: readonly string[] | undefined;
}

export function identityIsEmpty(identity: StudentIdentity): boolean {
  return (
    !identity.firstName &&
    !identity.lastName &&
    !identity.schoolName &&
    (identity.extraNames === undefined || identity.extraNames.length === 0)
  );
}

/**
 * Escape a literal for use inside a pattern.
 *
 * Narrower than Python's `re.escape`, which also escapes spaces and hyphens as
 * `\ ` and `\-`. Both are identity escapes there and neither is special in a
 * JavaScript pattern outside a character class, so escaping them would be a
 * no-op at best and a `u`-flag SyntaxError at worst.
 */
export function escapeLiteral(literal: string): string {
  return literal.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

/**
 * Possessive tails, straight and curly.
 *
 * A word processor turns every apostrophe curly, so the straight forms alone
 * miss the majority of real prose. `s'` is the plural-family form ("the
 * Delacroix-Whitfields' house").
 */
const POSSESSIVE_TAIL = "(?:['’]s|s['’])?";

/**
 * Leading and trailing boundary assertions appropriate to `literal`.
 *
 * `\b` is a boundary only when there is a word character beside it, so a literal
 * *ending* in punctuation — "O'Brien (Jr.)", which is exactly the shape roster
 * data arrives in — can never satisfy a trailing `\b` and silently matches
 * nothing at all. Asserting only on the side that has a word character to assert
 * against masks that literal, and is identical to `\b` for every literal that
 * does not.
 *
 * Written as lookarounds over {@link W} rather than `\b` because JavaScript's
 * `\b` is ASCII-only where Python's is Unicode-aware; these agree with Python
 * for an accented name.
 */
/**
 * Is this single character a word character?
 *
 * A module constant because it used to be built inside `literalBoundaries` — a
 * `new RegExp` per character tested, so two per literal and ten per redaction of
 * a pattern that never varies.
 *
 * **This port showed no measurable gain from it, and the cache below.** Ten runs
 * of the corpus gate per arm put median p95 at 2.16 ms before and 1.85 ms after,
 * with a third run of the same build reading 3.11 — the arms overlap, so the
 * honest statement is that the difference is below this machine's noise floor.
 * It is here because the *defect* is real and identical to Ruby's, where the
 * same two changes were worth 8.46 -> 4.43 ms median p95 against a 10 ms bar.
 * TypeScript runs at a fifth of the bar, so removing redundant work buys
 * headroom nobody needed rather than a fix. Kept for the parity of shape: three
 * ports that construct their patterns differently drift differently.
 */
const WORD_CHARACTER = new RegExp(`^[${W}]$`, "u");

/**
 * How many identities' compiled patterns to keep. Small on purpose: the shape
 * this serves is one student's essays in a row, not a working set.
 */
const IDENTITY_CACHE_MAX = 64;

const identityCache = new Map<string, Array<readonly [string, RegExp]>>();

function literalBoundaries(literal: string): [string, string] {
  const isWord = (ch: string) => ch.length > 0 && WORD_CHARACTER.test(ch);
  return [
    isWord(literal.slice(0, 1)) ? `(?<![${W}])` : "",
    isWord(literal.slice(-1)) ? `(?![${W}])` : "",
  ];
}

/**
 * Case-insensitive whole-token match for a literal, possessive-tolerant.
 *
 * A bare boundary mis-handles a trailing apostrophe-s, which is exactly how a
 * name appears in student prose ("Sarah's essay"), so the possessive is part of
 * the match and gets masked with the name.
 *
 * The `u` flag is set here, unlike the ASCII-by-construction patterns above,
 * because a caller's surname is arbitrary Unicode: it makes the boundary classes
 * mean what they say and makes `i` fold the way Python's `re.IGNORECASE` does.
 * `escapeLiteral` is already `u`-safe — that is why it is narrower than
 * `re.escape`.
 */
export function wordPattern(literal: string): RegExp {
  const [lead, trail] = literalBoundaries(literal);
  return new RegExp(
    `${lead}${escapeLiteral(literal)}${POSSESSIVE_TAIL}${trail}`,
    "giu",
  );
}

/**
 * `"Lincoln High School"` → `"LHS"`. Null when it would be too short.
 *
 * Students write the acronym far more often than the full name, and a two-letter
 * acronym collides with ordinary words and state codes.
 */
export function schoolAcronym(name: string): string | null {
  const words = name.match(/[A-Za-z][\p{L}\p{N}_'-]*/gu) ?? [];
  const acronym = words.map((word) => word[0]!).join("").toUpperCase();
  return acronym.length >= 3 ? acronym : null;
}

/**
 * Patterns masking this student's own identifying strings.
 *
 * Ordered most-specific-first: the full name is matched before either part of
 * it, so "Jane Quincy-Adams" becomes one `{NAME}` rather than two adjacent
 * placeholders.
 */
export function identityPatterns(
  identity: StudentIdentity,
): Array<readonly [string, RegExp]> {
  const first = stripWs(identity.firstName ?? "");
  const last = stripWs(identity.lastName ?? "");
  const school = stripWs(identity.schoolName ?? "");
  const extras = (identity.extraNames ?? []).map((raw) => stripWs(raw));

  // Keyed on the field VALUES, never on the identity object: a host that reuses
  // one mutable object per request would otherwise get the previous student's
  // patterns, which is a privacy failure rather than a stale cache. Two
  // identities with the same fields produce the same patterns by construction.
  //
  // Safe to hand the same RegExp objects back repeatedly even though they carry
  // `g`: the only consumer is `PlaceholderMinter.substitute`, which passes them
  // to `String.replace`, and that resets `lastIndex` rather than resuming from it.
  const key = JSON.stringify([first, last, school, extras]);
  const hit = identityCache.get(key);
  if (hit) return hit;

  const out: Array<readonly [string, RegExp]> = [];

  if (first && last) {
    out.push(["NAME", wordPattern(`${first} ${last}`)]);
    // "Adams, Jane" — the roster/header order.
    out.push(["NAME", wordPattern(`${last}, ${first}`)]);
  }
  if (last && !AMBIGUOUS_SURNAMES.has(last.toLowerCase())) {
    out.push(["NAME", wordPattern(last)]);
  }
  if (first && !AMBIGUOUS_GIVEN_NAMES.has(first.toLowerCase())) {
    out.push(["NAME", wordPattern(first)]);
  }
  for (const extra of extras) {
    if (extra) out.push(["NAME", wordPattern(extra)]);
  }
  if (school) {
    out.push(["SCHOOL", wordPattern(school)]);
    const acronym = schoolAcronym(school);
    if (acronym !== null) {
      // Case-SENSITIVE for the acronym: lowercasing it would match ordinary
      // words (three-letter acronyms shaped like "was"/"his" are a real hazard).
      out.push(["SCHOOL", new RegExp(`\\b${escapeLiteral(acronym)}\\b`, "g")]);
    }
  }

  // Bounded, and cleared wholesale rather than evicted one at a time. The win is
  // a batch redacting many essays for ONE student, where the cache holds a single
  // entry; a long-running host cycling through thousands gets the bound instead
  // of a leak, and refilling it costs what building the patterns cost before.
  if (identityCache.size >= IDENTITY_CACHE_MAX) identityCache.clear();
  identityCache.set(key, out);
  return out;
}

/** Drop the memoized identity patterns. For tests that measure the build. */
export function resetIdentityCache(): void {
  identityCache.clear();
}

// ---------------------------------------------------------------------------
// The pass
// ---------------------------------------------------------------------------

export interface StructuredResult {
  /** The output: a kept span left as written. */
  text: string;
  nMasked: number;
  /** What the name pass reads: each kept span stands as its bare, unminted
   * `{KIND}`. With nothing kept it is `text`. */
  reading: string;
  /** `[start, end, shift]` of each kept span in `reading`: the output's offset
   * minus the reading's just past it. */
  keptTokens: ReadonlyArray<readonly [number, number, number]>;
  /** The writer's text with each structured span's letters overwritten, so a
   * literary cue's distance is counted in the writer's words. */
  literaryText: string;
}

/**
 * Mask identity and structured spans, minting through the caller's minter.
 *
 * The minter is passed in rather than created here because it must serve the
 * whole document: candidate generation numbers into the same counters, and a
 * second minter would emit `{NAME_1}` for two different people.
 */
export function maskStructured(
  text: string,
  identity: StudentIdentity,
  minter: PlaceholderMinter,
  detectorModes: Readonly<Record<string, string>> = ALL_ON,
  sources?: SourceAllowlist,
): StructuredResult {
  if (!text) return { text, nMasked: 0, reading: text, keptTokens: [], literaryText: text };
  const modeOf = (kind: string): string => detectorModes[kind] ?? ON;

  // The detectors read the writer's text and report spans; an overlap goes to
  // whichever pass is listed first. Pass order is precedence, not sequencing: no
  // pattern reads another's placeholder.
  const spans: Array<[number, number, string]> = [];
  const claim = (start: number, end: number, kind: string): void => {
    // A skipped type never ran, so it claims nothing and a later pass may mask the
    // same text. A kept type claims its span like any other.
    if (modeOf(kind) === SKIP) return;
    if (!spans.some(([s, e]) => start < e && s < end)) spans.push([start, end, kind]);
  };

  // Identity patterns run early: a name is the span most likely to be partially
  // claimed by a looser pattern (an address line can swallow a surname). Email
  // and URL precede it — see STRUCTURED_BEFORE_IDENTITY.
  for (const [kind, pattern] of [
    ...STRUCTURED_BEFORE_IDENTITY,
    ...identityPatterns(identity),
    ...STRUCTURED,
  ]) {
    for (const m of text.matchAll(global(pattern))) {
      claim(m.index, m.index + m[0].length, kind);
    }
  }

  // IBAN and VIN claim only on a valid checksum. They run before cards so a
  // spaced IBAN's digit groups are not taken as a Luhn-passing card.
  for (const [s, e] of ibanSpans(text)) claim(s, e, "INTERNATIONAL_BANK_ACCOUNT_NUMBER");
  for (const [s, e] of vinSpans(text)) claim(s, e, "VEHICLE_IDENTIFICATION_NUMBER");

  // A street address written in lowercase, after the cased pattern had its turn.
  for (const m of text.matchAll(ADDRESS_LC)) {
    ADDRESS_CONFIRMED_AFTER_LC.lastIndex = m.indices![2]![1];
    const confirmed = ADDRESS_CUE_BEFORE_LC.test(text.slice(Math.max(0, m.index - 30), m.index)) ||
      ADDRESS_CONFIRMED_AFTER_LC.test(text);
    if (lowercaseAddressOk(m[1]!, m[2]!, confirmed)) {
      const end = m.index + m[0].length;
      claim(m.index, end, "ADDRESS");
      ZIP_AFTER_ADDRESS.lastIndex = end;
      const z = ZIP_AFTER_ADDRESS.exec(text.slice(0, end + 40));
      if (z !== null) claim(z.index + z[0].length - z[1]!.length, z.index + z[0].length, "ZIP_CODE");
      // The address may take its sentence's period ("crest."), or end in an abbreviation's
      // ("oak st."): look from its start, which holds no sentence end.
      const limit = addressBlockLimit(text, m.index, end + 80);
      const window = text.slice(0, limit);
      CITY_STATE_ZIP_LC.lastIndex = end;
      const c = CITY_STATE_ZIP_LC.exec(window);
      if (c !== null) {
        const { city, zip } = c.indices!.groups!;
        claim(city![0], city![1], "ADDRESS");
        claim(zip![0], zip![1], "ZIP_CODE");
      }
      ADDRESS_CITY_TAIL_LC.lastIndex = end;
      const t = ADDRESS_CITY_TAIL_LC.exec(text);
      if (t !== null && lowercaseTown(t[1]!)) claim(t.indices![1]![0], t.indices![1]![1], "ADDRESS");
      CITY_STATE_LINE_LC.lastIndex = end;
      const line = CITY_STATE_LINE_LC.exec(text);
      if (line !== null && lowercaseTown(line[1]!)) claim(line.indices![1]![0], line.indices![1]![1], "ADDRESS");
      for (const [s, e] of sentenceTowns(text, end, limit)) claim(s, e, "ADDRESS");
    }
  }

  // A cased address's town later in its sentence or block: "537 Stark Summit in
  // Dominicmouth before the 12th", "Suite 195\nDouglasberg OR". Read on a lowercased copy.
  const lowered = text.toLowerCase();
  if (lowered.length === text.length) {
    for (const m of text.matchAll(ADDRESS)) {
      const end = m.index + m[0].length;
      const limit = addressBlockLimit(lowered, m.index, end + 80);
      CITY_STATE_LINE_LC.lastIndex = end;
      const line = CITY_STATE_LINE_LC.exec(lowered);
      const towns: Array<[number, number]> =
        line !== null && lowercaseTown(line[1]!) ? [[line.indices![1]![0], line.indices![1]![1]]] : [];
      for (const [s, e] of [...towns, ...sentenceTowns(lowered, end, limit)]) {
        if (text[s]! !== text[s]!.toLowerCase()) claim(s, e, "ADDRESS");
      }
    }
  }

  for (const m of text.matchAll(DOB_CLAUSE)) {
    const end = m.index + m[0].length;
    claim(end - m[1]!.length, end, "DATE_OF_BIRTH");
  }

  // Any other full date from the last 64 years may be a birth date with no cue
  // ("My mom wrote 3/14/2011 in my baby book"), unless the sources print it.
  for (const [start, end, date] of fullDates(text)) {
    if (isRecent(date) && !(sources?.dates.has(dateKey(date)) ?? false)) claim(start, end, "DATE_OF_BIRTH");
  }

  // Cards need the Luhn gate.
  for (const m of text.matchAll(CARD_CANDIDATE)) {
    if (luhnOk(m[0].replace(/\D/g, ""))) {
      claim(m.index, m.index + m[0].length, "CREDIT_DEBIT_CARD_NUMBER");
    }
  }

  // A cued student ID before ZIP, which would take "My ID number is 12345." for
  // a ZIP. Only the digits are claimed; they end the match.
  if (FOUR_DIGITS.test(text)) {
    for (const m of text.matchAll(STUDENT_ID)) {
      const end = m.index + m[0].length;
      claim(end - m[1]!.length, end, "STUDENT_ID");
    }
    for (const m of text.matchAll(STUDENT_ID_TRAIL)) {
      claim(m.index, m.index + m[1]!.length, "STUDENT_ID");
    }
    for (const m of text.matchAll(STUDENT_ID_BARE)) {
      const end = m.index + m[0].length;
      if (!isAStateId(text, m.index, m[1]!)) claim(end - m[1]!.length, end, "STUDENT_ID");
    }
    for (const m of text.matchAll(UNLABELLED_ID)) claim(m.index + m[0].length - m[1]!.length, m.index + m[0].length, "STUDENT_ID");
  }

  // ZIP and AGE come last: both are bare digits and would otherwise claim
  // characters belonging to a phone, SSN, card or street address.
  for (const m of text.matchAll(ZIP)) claim(m.index, m.index + m[0].length, "ZIP_CODE");
  if (/[0-9]{5}/.test(text)) {
    const claimLast = (cue: RegExp): void => {
      for (const m of text.matchAll(cue)) {
        const end = m.index + m[0].length;
        claim(end - m[1]!.length, end, "ZIP_CODE");
      }
    };
    claimLast(ZIP_AFTER_CUE);
    for (const m of text.matchAll(ZIP_BEFORE_CUE)) claim(m.index, m.index + m[1]!.length, "ZIP_CODE");
    claimLast(ZIP_AFTER_PLACE);
    for (const [, end, kind] of [...spans]) {
      if (kind !== "ADDRESS") continue;
      ZIP_IN_ADDRESS.lastIndex = ZIP_NEAR_ADDRESS.lastIndex = end;
      const z = ZIP_IN_ADDRESS.exec(text) ?? ZIP_NEAR_ADDRESS.exec(text);
      if (z !== null) claim(end + z[0].length - z[1]!.length, end + z[0].length, "ZIP_CODE");
    }
  }

  // Only the digits are the age; "I am … years old" is the student's prose.
  for (const m of text.matchAll(AGE)) {
    const digits = /\d{1,2}/.exec(m[0]);
    if (digits !== null) {
      claim(m.index + digits.index, m.index + digits.index + digits[0].length, "AGE");
    }
  }

  // Minting in claim order (pass by pass, left to right within a pass) keeps
  // every index where it was; the text is then spliced once, in position order.
  // A kept span is not minted: the output leaves it as written, and `reading`
  // shows it to the name pass as its bare `{KIND}`.
  const maskedSpans = spans.filter(([, , kind]) => modeOf(kind) !== KEEP);
  const rendered = new Map<number, string>();
  for (const [s, e, kind] of maskedSpans) rendered.set(s, minter.mint(kind, text.slice(s, e)));
  let masked = "";
  let reading = "";
  const keptTokens: Array<readonly [number, number, number]> = [];
  let readingAt = 0;
  let shift = 0;
  let cursor = 0;
  for (const [s, e, kind] of [...spans].sort((x, y) => x[0] - y[0] || x[1] - y[1])) {
    const gap = text.slice(cursor, s);
    readingAt += gap.length;
    const mint = rendered.get(s);
    if (mint !== undefined) {
      masked += gap + mint;
      reading += gap + mint;
      readingAt += mint.length;
    } else {
      const token = `{${kind}}`;
      masked += gap + text.slice(s, e);
      reading += gap + token;
      shift += e - s - token.length;
      keptTokens.push([readingAt, readingAt + token.length, shift]);
      readingAt += token.length;
    }
    cursor = e;
  }
  masked += text.slice(cursor);
  reading += text.slice(cursor);

  return {
    text: masked,
    nMasked: maskedSpans.length,
    reading: keptTokens.length > 0 ? reading : masked,
    keptTokens,
    // A literary cue's distance is the writer's, not the placeholders'.
    literaryText: spans.length > 0 ? literaryReading(text, spans) : text,
  };
}
