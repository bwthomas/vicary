import { strip as stripWs } from "./whitespace.js";
/**
 * Detector categories: which kinds of PII a host masks, skips or keeps.
 *
 * Every entity type vicary can mint belongs to one category. Each category, and
 * each type inside it, is set to one of three modes:
 *
 * - `on` — detect and mask. Every category's default.
 * - `skip` — the detector does not run, as if it did not exist, so another pass
 *   may still mask that text (a name inside an email with `contact=skip`).
 * - `keep` — detect, leave the text as written, and exempt it from every later
 *   pass, so an email with `contact=keep` comes through whole.
 *
 * A type's setting overrides its category's. Settings come from the call site, or
 * else `VICARY_CATEGORIES` (`contact=skip,EMAIL=keep`), or else the defaults. A
 * name that is no category or type (names are exact: `contact`, `EMAIL`), a name
 * given twice, or a mode that is not one of the three (modes ignore case) is
 * refused rather than ignored: a typo there would otherwise mask what a host meant
 * to keep, or keep what it meant to mask, without a word.
 */

/** Per-category or per-entity-type detector settings, `contact=skip,EMAIL=keep`. */
export const CATEGORIES_ENV_VAR = "VICARY_CATEGORIES";

export const ON = "on";
export const SKIP = "skip";
export const KEEP = "keep";
export const MODES: readonly string[] = [ON, SKIP, KEEP];

/** Category -> the entity types it switches, as approved for 0.4.0 (D2). */
export const CATEGORIES: Readonly<Record<string, readonly string[]>> = {
  people: ["NAME", "PERSON"],
  contact: ["EMAIL", "PHONE"],
  online: ["URL", "USERNAME", "IP_ADDRESS", "MAC_ADDRESS"],
  location: ["ADDRESS", "ZIP_CODE", "LOCATION"],
  identity: [
    "AGE", "DATE_OF_BIRTH", "US_SOCIAL_SECURITY_NUMBER",
    "US_PASSPORT_NUMBER", "DRIVER_ID", "LICENSE_PLATE", "STUDENT_ID",
  ],
  finance: [
    "CREDIT_DEBIT_CARD_NUMBER", "CREDIT_DEBIT_CARD_CVV",
    "CREDIT_DEBIT_CARD_EXPIRY", "US_BANK_ACCOUNT_NUMBER",
    "US_BANK_ROUTING_NUMBER", "PIN", "INTERNATIONAL_BANK_ACCOUNT_NUMBER",
  ],
  credentials: ["PASSWORD", "AWS_ACCESS_KEY", "AWS_SECRET_KEY"],
  affiliation: ["ORGANIZATION", "SCHOOL"],
  vehicle: ["VEHICLE_IDENTIFICATION_NUMBER"],
};

/** Every category's mode when nothing is set. */
export const DEFAULT_CATEGORY_MODES: Readonly<Record<string, string>> = Object.fromEntries(
  Object.keys(CATEGORIES).map((category) => [category, ON]),
);

/** Entity type -> its category. */
export const CATEGORY_OF: Readonly<Record<string, string>> = Object.fromEntries(
  Object.entries(CATEGORIES).flatMap(([category, kinds]) =>
    kinds.map((kind) => [kind, category] as const)),
);

const has = (table: object, key: string): boolean => Object.prototype.hasOwnProperty.call(table, key);

/** `"contact=skip, EMAIL=keep"` -> `{contact: "skip", EMAIL: "keep"}`. */
export function parse(raw: string, source = "categories"): Record<string, string> {
  // No prototype, so "__proto__=keep" is a key that resolve() refuses rather than a silent no-op.
  const settings: Record<string, string> = Object.create(null);
  for (const part of raw.split(",")) {
    const item = stripWs(part);
    if (!item) continue;
    const at = item.indexOf("=");
    if (at < 0) {
      throw new Error(`${source} entry ${JSON.stringify(item)} is not name=mode`);
    }
    const key = stripWs(item.slice(0, at));
    if (key in settings) throw new Error(`${source} names ${JSON.stringify(key)} twice`);
    settings[key] = stripWs(item.slice(at + 1)).toLowerCase();
  }
  // Copied as own keys onto a plain object, "__proto__" included.
  return Object.fromEntries(Object.entries(settings));
}

/**
 * Every entity type's mode, from the call site, the environment or the defaults.
 *
 * `settings` maps a category (lower case) or an entity type (upper case) to a
 * mode; a string is parsed as `VICARY_CATEGORIES` is. `undefined` reads the
 * environment. An empty mapping is a setting: it does not.
 */
export function resolve(
  settings?: Readonly<Record<string, string>> | string | null,
): Record<string, string> {
  let given: Readonly<Record<string, string>> | string =
    settings ?? process.env[CATEGORIES_ENV_VAR] ?? "";
  if (typeof given === "string") given = parse(given, settings == null ? CATEGORIES_ENV_VAR : "categories");
  else if (typeof given !== "object" || Array.isArray(given)) {
    throw new Error(`categories must be an object or a ${CATEGORIES_ENV_VAR} string, not ${JSON.stringify(given)}`);
  }
  const categoryModes: Record<string, string> = { ...DEFAULT_CATEGORY_MODES };
  const typeModes: Record<string, string> = {};
  for (const [key, rawMode] of Object.entries(given)) {
    // Keys are exact; a mode is a word, so its case is not a difference.
    const mode = typeof rawMode === "string" ? rawMode.toLowerCase() : rawMode;
    if (!MODES.includes(mode)) {
      throw new Error(
        `detector mode for ${JSON.stringify(key)} must be one of ${MODES.join(", ")}, not ${JSON.stringify(mode)}`,
      );
    }
    if (has(CATEGORIES, key)) categoryModes[key] = mode;
    else if (has(CATEGORY_OF, key)) typeModes[key] = mode;
    else {
      throw new Error(
        `${JSON.stringify(key)} is no detector category (${Object.keys(CATEGORIES).join(", ")}) or entity type (${Object.keys(CATEGORY_OF).join(", ")})`,
      );
    }
  }
  return Object.fromEntries(
    Object.entries(CATEGORY_OF).map(([kind, category]) => [
      kind,
      typeModes[kind] ?? categoryModes[category]!,
    ]),
  );
}

/** Whether `modes` is today's behaviour: every type detected and masked. */
export function allOn(modes: Readonly<Record<string, string>>): boolean {
  return Object.values(modes).every((mode) => mode === ON);
}

/** Every type on, for a caller that never read the environment. Resolved once. */
export const ALL_ON: Readonly<Record<string, string>> = Object.freeze(resolve({}));
