/**
 * The fame dial: keep a `full_name`-tier notable only at or above a sitelink count.
 *
 * The gazetteer's `full` tier is cut at 10 Wikidata sitelinks, and most of its
 * 295k names are people a student is far more likely to share a name with than to
 * write about. `fullNameMinSitelinks` raises that cut at runtime: a full name whose
 * human has fewer sitelinks stops counting as notable, so it masks and does not
 * corroborate a bare surname. 10, the default, is the tier as shipped and never
 * opens `fame.txt.gz`.
 *
 * The asset is written by `vicary_build.fame`; each name sits in the highest band
 * it reaches, so a name is kept at `level` when its band is `>= level`. Same
 * format discipline as the gazetteer: an unknown format or a truncated band throws.
 */

import { existsSync, readFileSync } from "node:fs";
import { gunzipSync } from "node:zlib";
import { join } from "node:path";
import { assetSearchPath, loadGazetteer } from "./asset.js";
import { normalize } from "./gazetteer.js";

export const FAME_ASSET = "fame.txt.gz";
export const SUPPORTED_FAME_FORMAT = 1;
/** The settings the dial takes. 10 is the `full` tier's own cut, so the default. */
export const FAME_LEVELS = [10, 20, 50, 100, 200] as const;
export type FameLevel = (typeof FAME_LEVELS)[number];
export const DEFAULT_FULL_NAME_MIN_SITELINKS: FameLevel = 10;

let bands: Map<string, number> | null = null;

/**
 * `level` as one of {@link FAME_LEVELS}, or a TypeError (not a number) or RangeError.
 *
 * Booleans, strings and null are refused, so is any number outside the set. A
 * JSON `20.0` reads as the number 20 in JavaScript and passes: the language has
 * one number type, so it cannot be told from `20`.
 */
export function checkFullNameMinSitelinks(level: unknown): FameLevel {
  const valid = FAME_LEVELS.join(", ");
  if (typeof level !== "number") {
    throw new TypeError(
      `fullNameMinSitelinks must be one of ${valid}; got ${level === null ? "null" : typeof level}`,
    );
  }
  if (!(FAME_LEVELS as readonly number[]).includes(level)) {
    throw new RangeError(`fullNameMinSitelinks must be one of ${valid}; got ${level}`);
  }
  return level as FameLevel;
}

/** Parse the decompressed fame asset. Exported so tests can feed it a malformed one. */
export function parseFame(text: string): Map<string, number> {
  const out = new Map<string, number>();
  const declared = new Map<number, number>();
  const counted = new Map<number, number>();
  let current: number | null = null;
  let sawHeader = false;
  for (const line of text.split("\n")) {
    if (line.startsWith("#!")) {
      const body = line.slice(2);
      const space = body.indexOf(" ");
      const head = space < 0 ? body : body.slice(0, space);
      const rest = space < 0 ? "" : body.slice(space + 1);
      if (head === "fame") {
        sawHeader = true;
        if (!/^\d+$/.test(rest.trim()) || Number(rest.trim()) !== SUPPORTED_FAME_FORMAT) {
          throw new Error(`fame asset format ${rest.trim()} is not ${SUPPORTED_FAME_FORMAT}`);
        }
      } else if (head === "band") {
        const [band, count] = rest.split(" ");
        current = Number(band);
        declared.set(current, Number(count));
        counted.set(current, 0);
      }
      continue;
    }
    if (line !== "" && current !== null) {
      out.set(line, current);
      counted.set(current, counted.get(current)! + 1);
    }
  }
  if (!sawHeader) throw new Error("fame asset has no format header");
  for (const [level, want] of declared) {
    if (counted.get(level) !== want) {
      throw new Error(
        `fame band ${level} declares ${want} entries, found ${counted.get(level)} — asset is truncated`,
      );
    }
  }
  return out;
}

/** Where `fame.txt.gz` is: beside the gazetteer in use, else wherever the search path finds it. */
function locateFame(): string {
  const tried: string[] = [];
  try {
    tried.push(join(loadGazetteer().path, ".."));
  } catch {
    // The gazetteer's own load reports its own failure; fall through to the search path.
  }
  tried.push(...assetSearchPath());
  for (const directory of tried) {
    const path = join(directory, FAME_ASSET);
    if (existsSync(path)) return path;
  }
  throw new Error(
    `no ${FAME_ASSET} found. Looked in: ${tried.join(", ")}. In a checkout, run \`npm run sync-assets\`.`,
  );
}

/** Gazetteer key to highest band reached. Loaded once, on first use. */
export function loadBands(): ReadonlyMap<string, number> {
  if (bands === null) {
    // Thrown, never "nothing is famous enough": that fallback masks every notable
    // and reads as a tuning change.
    bands = parseFame(gunzipSync(readFileSync(locateFame())).toString("utf8"));
  }
  return bands;
}

/** Whether the bands are in memory. For the test that pins the default never opens the asset. */
export function bandsLoaded(): boolean {
  return bands !== null;
}

/** Forget the loaded bands. For tests. */
export function resetFameCache(): void {
  bands = null;
}

/**
 * `notable`, except a `full_name` name below `level` sitelinks is not.
 *
 * `level` 10 returns `notable` itself, so the default costs nothing.
 */
export function dialled(
  notable: (name: string) => boolean,
  tier: (name: string) => string,
  level: unknown,
): (name: string) => boolean {
  const checked = checkFullNameMinSitelinks(level);
  if (checked === DEFAULT_FULL_NAME_MIN_SITELINKS) return notable;
  const table = loadBands();
  return (name) => {
    if (!notable(name)) return false;
    if (tier(name) !== "full_name") return true;
    return (table.get(normalize(name)) ?? 10) >= checked;
  };
}
