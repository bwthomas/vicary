/**
 * The redaction entry point — the whole detector, wired end to end.
 *
 * Two passes over one document, in this order and for this reason:
 *
 * 1. **The identity and structured pass** (`structured.ts`) — the student's own
 *    name, school and school acronym, then every syntactic entity: email, URL,
 *    SSN, IP, phone, street address, date of birth, `@handle`, payment card
 *    behind a Luhn gate, ZIP and age. These are exact patterns, and they run
 *    first so that no looser match can consume part of one.
 * 2. **Candidate generation** (`candidates.ts`) — the third-party names nothing
 *    hands over: the classmate, the teacher, the relative, the neighbour. High
 *    recall by construction, filtered by the offline notability oracle so the
 *    public figures a student writes *about* survive.
 *
 * Generation runs LAST, for the same reason it does in the reference: a broad
 * capitalised-word match run early would swallow the first token of an address
 * or the local part of an email, and a name half-eaten by another pattern leaks
 * the remainder.
 *
 * **One minter for the whole document.** Placeholder indices follow mint order
 * across both passes, so `{NAME_1}` means one person from the first line to the
 * last. Two minters would restart each counter and hand the same token to two
 * different people, which is the defect numbering exists to remove.
 *
 * The arm this reproduces is `local-gazetteer-lowercase` — generation, plus the
 * gazetteer notability oracle, plus the lowercase route. That is the arm the
 * conformance golden was produced by, and a port comparing against those bytes
 * while implementing a different arm is measuring two changes at once.
 */

import { KEEP, SKIP, ON, resolve as resolveCategories } from "./categories.js";
import { resolve as resolveLists, use as useLists, type ListSet, type ListsOption } from "./lists.js";
import {
  DEFAULT_LITERARY_CUE_WINDOW,
  candidatesToMask,
  type CandidateSource,
  type MaskOptions,
  type GivenNameOracle,
  type NotabilityOracle,
  type NotabilityTierOracle,
  type SettlementOracle,
  type TitleOracle,
  checkLiteraryCueWindow,
  checkPlaceOfBirthKeep,
  DEFAULT_PLACE_OF_BIRTH_KEEP,
} from "./candidates.js";
import { checkFullNameMinSitelinks, DEFAULT_FULL_NAME_MIN_SITELINKS } from "./fame.js";
import type { Identity } from "./conformance.js";
import {
  isCommonGivenName,
  vouchesForAGivenNameInCorroboration,
  isNotable,
  isSettlement,
  isTitle,
  isTitlePrefix,
  notability,
} from "./gazetteer.js";
import { PlaceholderMinter, restore } from "./minter.js";
import { maskStructured, type StudentIdentity } from "./structured.js";
import { renderAdlib, type Seed } from "./adlib.js";
import {
  DEFAULT_SOURCE_ASSOCIATIONS, DEFAULT_SOURCE_RULE, SourceAllowlist, type AssociationType,
  type SourceAssociationSettings, type SourceRule,
} from "./sources.js";
import type { RedactionSpan } from "./spans.js";

/**
 * Whether this build detects third-party names.
 *
 * Exported so a host can assert on it rather than infer it from a version
 * number. True since candidate generation landed; it is still meaningful,
 * because {@link NAMES_IDENTITY} turns the whole route back off at runtime.
 */
export const DETECTS_NAMES = true;

/**
 * Thrown by nothing today, and kept because the reason it existed still holds:
 * the alternative to an error is a silent no-op redactor, which type-checks,
 * satisfies every caller, and redacts nothing. Retained so the completeness
 * checks can raise it rather than inventing a new type when they need to.
 */
export class NotPortedError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "NotPortedError";
  }
}

// ---------------------------------------------------------------------------
// How hard to look for names
// ---------------------------------------------------------------------------

/** Only the identity the caller handed over, plus the structured entities. No
 * gazetteer is loaded and no candidate is generated — 0% recall on third-party
 * names, which is a defensible choice only when it is a chosen one. */
export const NAMES_IDENTITY = "identity";
/** Generation plus the offline notability oracle: the shippable arm. */
export const NAMES_GAZETTEER = "gazetteer";
/** …and the lowercase route, the only one that reaches a student who writes
 * without capitals. */
export const NAMES_LOWERCASE = "gazetteer-lowercase";

/** The default, matching the reference. Recall is what to buy inbound. */
export const DEFAULT_NAME_DETECTION = NAMES_LOWERCASE;

export const NAME_DETECTION_ENV_VAR = "VICARY_NAME_DETECTION";

/**
 * Separator for a batched pass, byte-identical to the Python reference's
 * `BATCH_SEPARATOR`. Chosen to be something a writing-coach model will not emit
 * and a PII policy will not touch: no words, no digits, no name-shaped or
 * address-shaped substrings for an entity detector to bite on, and distinctive
 * enough that a stray single character cannot fake it. A round-trip check runs
 * anyway — see {@link redactBatchWithReport} — because a separator that
 * "should" survive is exactly the kind of assumption that silently mis-aligns
 * fields.
 */
export const BATCH_SEPARATOR = "\n\u241E\u241E\u241E\n";

const IDENTITY_ALIASES = new Set([
  "identity",
  "off",
  "none",
  "0",
  "false",
  "no",
]);
const GAZETTEER_ALIASES = new Set([
  "gazetteer",
  "on",
  "1",
  "true",
  "yes",
  "names",
]);
const LOWERCASE_ALIASES = new Set([
  "gazetteer-lowercase",
  "gazetteer_lowercase",
  "lowercase",
  "full",
  "max",
]);

/**
 * Resolve how hard the detector looks for names it was not handed.
 *
 * Explicit argument, then `VICARY_NAME_DETECTION`, then the code default.
 *
 * An unrecognized non-empty value resolves to the **default**, not to
 * `identity`. Dropping silently to `identity` would leave redaction on and
 * reporting spans while finding none of the names a reader would call PII — a
 * failure that looks exactly like success from every log line and metric.
 */
export function nameDetection(value?: string): string {
  const raw = (value ?? process.env[NAME_DETECTION_ENV_VAR] ?? "")
    .trim()
    .toLowerCase();
  if (raw !== "" && IDENTITY_ALIASES.has(raw)) return NAMES_IDENTITY;
  if (GAZETTEER_ALIASES.has(raw)) return NAMES_GAZETTEER;
  if (LOWERCASE_ALIASES.has(raw)) return NAMES_LOWERCASE;
  return DEFAULT_NAME_DETECTION;
}

/** The oracle bundle a detection level wires in. Empty at `identity`. */
export interface Oracles {
  readonly candidates: boolean;
  readonly notable?: NotabilityOracle;
  readonly notabilityTier?: NotabilityTierOracle;
  readonly title?: TitleOracle;
  readonly titlePrefix?: TitleOracle;
  readonly settlement?: SettlementOracle;
  readonly givenName?: GivenNameOracle;
  readonly givenNameCorroboration?: GivenNameOracle;
}

/**
 * Wire the bundled gazetteer into a detection level.
 *
 * Generation and the oracle are ONE decision, not two: generation alone masks
 * every public figure a student writes about, and the oracle alone has nothing
 * to judge. There is deliberately no supported way to ask for half of it.
 *
 * At {@link NAMES_IDENTITY} this returns nothing and the 2.1 MB asset is never
 * touched. At the other two levels the first lookup pays the decompression;
 * call `load()` at process start to move that off the first request.
 */
export function gazetteerOracles(level: string): Oracles {
  if (level === NAMES_IDENTITY) return { candidates: false };
  return {
    candidates: true,
    notable: isNotable,
    notabilityTier: notability,
    title: isTitle,
    titlePrefix: isTitlePrefix,
    // Wired at BOTH gazetteer levels, unlike `givenName` below. This one decides
    // a placeholder's type, not a verdict, so it has nothing to do with which
    // candidate routes are on.
    settlement: isSettlement,
    // The one difference between the two gazetteer levels. Absent rather than
    // undefined, so `gazetteer` and `gazetteer-lowercase` differ by the presence
    // of a key rather than by a value the spread would have to strip.
    // Paired deliberately: the corroboration floor is inert without `givenName`
    // — every rule that could read it is gated on an oracle being supplied — so
    // wiring it at the bare level too would be a dial that looks set and does
    // nothing, which is worse than an absent one.
    ...(level === NAMES_LOWERCASE
      ? {
          givenName: isCommonGivenName,
          givenNameCorroboration: vouchesForAGivenNameInCorroboration,
        }
      : {}),
  };
}

// ---------------------------------------------------------------------------
// The pass
// ---------------------------------------------------------------------------

export interface RedactionResult {
  /** The masked text. */
  text: string;
  /** How many spans were replaced. */
  nMasked: number;
  /** `{placeholder: original}` — what restore needs, in discovery order. Under
   * adlib, `{stand-in: original}` instead. */
  restoreMap: Map<string, string>;
  /** `"adlib"` when invented values stand in; absent for placeholders. */
  render?: "adlib";
  /** Under adlib, `{original: stand-in}`. The de-identification key: never log it. */
  adlibMap?: Map<string, string>;
  /** Under adlib, each span in both texts and the original it stands in for. */
  adlibSpans?: { readonly span: RedactionSpan; readonly original: string }[];
  /** Under adlib, `{invented token: original token}` for {@link restoreAdlib}. */
  adlibTokens?: Map<string, string>;
}

export interface RedactOptions {
  /** How hard to look for names. See {@link nameDetection}. */
  readonly names?: string;
  /** Exact strings to keep regardless, case-insensitively — the assignment
   * prompt's own names. Topical by construction, so exact, free and
   * zero-false-positive: the first rung of the notability filter, ahead of any
   * gazetteer. Empty by default, and the conformance golden is produced with it
   * empty, so the gazetteer carries every frame unaided. */
  readonly keep?: ReadonlySet<string>;
  /** Emit `{NAME}` rather than `{NAME_1}`. Off, and it should stay off outside a
   * measurement: unnumbered output round-tripped 36% of injected essays. */
  readonly numberPlaceholders?: boolean;
  /** Read a section heading's capitals as required by title case rather than
   * chosen by the writer. On; overridable so the arm stays measurable. */
  readonly headingsAreOrthographic?: boolean;
  /** Keep a bare surname the document itself established. On; see
   * `corroboratedSurnames`. */
  readonly corroborate?: boolean;
  /** Refuse corroboration where the sentence marks the surname as someone in the
   * writer's life. On; no effect without `corroborate`. */
  readonly relationRefusal?: boolean;
  /** Refuse a title-tier keep where a first-person relation is attached to the
   * name. On; overridable so the arm stays measurable. */
  readonly titleRelationRefusal?: boolean;
  /** How near a genre word must be, in words, to keep a bare literary name
   * ("Thor"). Default 4; `null` accepts one anywhere in the document. */
  readonly literaryCueWindow?: number | null;
  /** The texts the assignment gave the student, whose names are kept. For many
   * essays on one assignment, build one {@link SourceAllowlist} and pass that. */
  readonly sources?: Iterable<string> | SourceAllowlist;
  /** `"strict"` (default) still masks a name the essay ties to the writer; `"every"`
   * keeps every name the sources use. A built allowlist carries its own rule. */
  readonly sourceRule?: SourceRule;
  /** More ways `"strict"` ties a source name to the writer, by type: `"familial"`,
   * `"social"`, `"academic"`, `"professional"`, `"organizational"`, `"setting"`. All are
   * off by default (see `sources.ts`). */
  readonly sourceAssociations?: Iterable<AssociationType>;
  /** Replaces any type's `terms`, `cue`, `proximity` or `ignore`, or the shared
   * `interaction` cues (`writer_actions`, `actions_on_writer`); whatever it leaves out
   * keeps its default (see `DEFAULT_ASSOCIATION_SETTINGS` in `sources.ts`). */
  readonly sourceAssociationSettings?: SourceAssociationSettings;
  /** `"placeholder"` (default) or `"adlib"`: invented values in place of every
   * placeholder (see `adlib.ts`). Adlib needs numbered placeholders. */
  readonly render?: "placeholder" | "adlib";
  /** Varies adlib's draw. Default 0. */
  readonly adlibSeed?: Seed;
  /** Opt in to peer stand-ins for literary-tier masked names. Default false. */
  readonly adlibPeers?: boolean;
  /** Each detector category or entity type `on`, `skip` or `keep`, as a mapping or
   * a `VICARY_CATEGORIES` string (see `categories.ts`). Absent, the environment is
   * read, then every type is on. The TypeScript redactor is always local, so the
   * guard-bedrock refusal has nothing to refuse. */
  readonly categories?: Readonly<Record<string, string>> | string;
  /** Extend or replace any of the twelve bundled word lists for this call (see `lists.ts`):
   * an array of entries or a path extends, `{replace: ...}` replaces. Absent, the
   * `VICARY_LISTS` file is read, then the bundled lists. An empty mapping changes nothing.
   * Never process-wide: nothing outlives the call. A host calling often with one
   * setting passes `resolveLists(setting)` once instead, so entries fold only once. */
  readonly lists?: ListsOption | ListSet;
  /** A host's own detector, whose name, place or organisation spans then face every
   * name filter (see `CandidateSource` in `candidates.ts`). Absent, nothing changes. */
  readonly candidateSource?: CandidateSource;
  /** How far up the place hierarchy a birth or origin cue keeps a place; see `MaskOptions`. */
  readonly placeOfBirthKeep?: string;
  /** The fame dial: a `full_name`-tier notable keeps only when its human has at least
   * this many Wikidata sitelinks (10, 20, 50, 100 or 200; default 10, the tier as
   * shipped). Validated in every call; the TypeScript redactor is always guard-native,
   * so there is no other mode to refuse it in. */
  readonly fullNameMinSitelinks?: number;
}

function toStudentIdentity(identity: Identity): StudentIdentity {
  return {
    firstName: identity.firstName,
    lastName: identity.lastName,
    schoolName: identity.schoolName,
  };
}

/**
 * Redact `text`, returning the masked bytes and everything needed to undo it.
 *
 * One minter for the whole document, because placeholder indices follow mint
 * order across every pass.
 */
export function redactWithReport(
  text: string,
  identity: Identity,
  options: RedactOptions = {},
): RedactionResult {
  const {
    names,
    keep = new Set<string>(),
    numberPlaceholders = true,
    headingsAreOrthographic = true,
    corroborate = true,
    relationRefusal = true,
    titleRelationRefusal = true,
    literaryCueWindow = DEFAULT_LITERARY_CUE_WINDOW,
    sources = [],
    sourceRule,
    sourceAssociations,
    sourceAssociationSettings,
    render = "placeholder",
    adlibSeed = 0,
    adlibPeers = false,
    categories,
    lists,
    candidateSource,
    placeOfBirthKeep = DEFAULT_PLACE_OF_BIRTH_KEEP,
    fullNameMinSitelinks = DEFAULT_FULL_NAME_MIN_SITELINKS,
  } = options;
  if (render !== "placeholder" && render !== "adlib") {
    throw new Error(`render must be "placeholder" or "adlib", got ${JSON.stringify(render)}`);
  }
  // The TypeScript redactor is always local, so numbering is the one condition left.
  if (render === "adlib" && !numberPlaceholders) {
    throw new Error("adlib rendering needs local mode with numbered placeholders");
  }
  // Up front and in every call, so a bad window fails on empty text and a fractional one warns once.
  const cueWindow = checkLiteraryCueWindow(literaryCueWindow);
  const placeLevel = checkPlaceOfBirthKeep(placeOfBirthKeep);
  const fameLevel = checkFullNameMinSitelinks(fullNameMinSitelinks);
  if (sources instanceof SourceAllowlist) {
    if (sourceRule !== undefined || sourceAssociations !== undefined
      || sourceAssociationSettings !== undefined) {
      throw new Error(
        "a prebuilt SourceAllowlist already holds its rule, associations and settings; "
        + "pass them to SourceAllowlist, not to redact",
      );
    }
  }
  const detectorModes = resolveCategories(categories);
  const listSet = resolveLists(lists);
  // The lists are in force for the whole call, adlib's stop words included.
  return useLists(listSet, () => {
    const placeholders = redactPlaceholders(text, identity, {
      detectorModes, names, keep, numberPlaceholders, headingsAreOrthographic, corroborate,
      relationRefusal, titleRelationRefusal, literaryCueWindow: cueWindow, candidateSource, placeOfBirthKeep: placeLevel,
      fullNameMinSitelinks: fameLevel,
      sources: sources instanceof SourceAllowlist ? sources : new SourceAllowlist(
        sources, sourceRule ?? DEFAULT_SOURCE_RULE, sourceAssociations ?? DEFAULT_SOURCE_ASSOCIATIONS,
        sourceAssociationSettings,
      ),
    });
    if (render !== "adlib") return placeholders;
    return renderAdlib(placeholders, text, {
      seed: adlibSeed,
      peers: adlibPeers,
      identity: [identity.firstName, identity.lastName, identity.schoolName],
      lists: listSet ?? {},
    });
  });
}

function redactPlaceholders(
  text: string,
  identity: Identity,
  resolved: {
    detectorModes: Readonly<Record<string, string>>;
    names: string | undefined; keep: ReadonlySet<string>; numberPlaceholders: boolean;
    headingsAreOrthographic: boolean; corroborate: boolean; relationRefusal: boolean;
    titleRelationRefusal: boolean;
    literaryCueWindow: number | null;
    sources: SourceAllowlist;
    candidateSource: CandidateSource | undefined;
    placeOfBirthKeep: string;
    fullNameMinSitelinks: number;
  },
): RedactionResult {
  const {
    detectorModes, names, keep, numberPlaceholders, headingsAreOrthographic, corroborate,
    relationRefusal, titleRelationRefusal, literaryCueWindow, sources, candidateSource, placeOfBirthKeep,
    fullNameMinSitelinks,
  } = resolved;
  const { candidates, ...oracles } = gazetteerOracles(nameDetection(names));
  return maskLocal(text, identity, {
    candidates,
    detectorModes,
    numberPlaceholders,
    candidateOptions: {
      ...oracles,
      keep,
      corroborate,
      headingsAreOrthographic,
      relationRefusal,
      titleRelationRefusal,
      literaryCueWindow,
      placeOfBirthKeep,
      fullNameMinSitelinks,
      sources,
      ...(candidateSource === undefined ? {} : { candidateSource }),
    },
  });
}

/** The kinds the name pass emits. With all three skipped it does not run. */
const NAME_PASS_KINDS: readonly string[] = ["NAME", "LOCATION", "ORGANIZATION"];

export interface LocalMaskOptions {
  /** Whether the name pass runs at all. */
  readonly candidates: boolean;
  /** Entity type -> `on`/`skip`/`keep`; an unknown type or mode is refused. Absent,
   * every type is on: this never reads the environment, {@link redactWithReport} does. */
  readonly detectorModes?: Readonly<Record<string, string>>;
  readonly numberPlaceholders?: boolean;
  /** Oracles and arms for the name pass. `skipKinds` is this function's to set, and
   * it mints the names itself, so `minter` is not taken. */
  readonly candidateOptions?: Omit<MaskOptions, "minter" | "skipKinds">;
}

/**
 * The local classifier: the identity and structured pass, then the name pass, one
 * minter for both.
 *
 * Detector modes: `skip` claims nothing, so another pass may take the text; `keep`
 * claims the span (it wins overlaps) but leaves it as written, unminted and
 * uncounted. The name pass reads a text where each kept span is its bare
 * `{KIND}`; the output keeps the original, and each name is spliced in at its
 * reading offset plus the kept spans' length difference before it.
 */
export function maskLocal(
  text: string,
  identity: Identity,
  options: LocalMaskOptions,
): RedactionResult {
  const { candidates, numberPlaceholders = true, candidateOptions = {} } = options;
  // Re-resolved so a misspelt type or mode refuses here as it would in redact.
  const detectorModes = options.detectorModes && resolveCategories(options.detectorModes);
  const modeOf = (kind: string): string => detectorModes?.[kind] ?? ON;
  const minter = new PlaceholderMinter({ number: numberPlaceholders });
  if (!text) return { text, nMasked: 0, restoreMap: minter.assigned };

  const structured = maskStructured(text, toStudentIdentity(identity), minter, detectorModes, candidateOptions.sources);
  let masked = structured.text;
  let n = structured.nMasked;
  const { reading, keptTokens, literaryText } = structured;

  // Names read the text with structured spans already replaced: a URL or email
  // is not prose, and "www.Google.com" must not corroborate "Google" as a name.
  // Running last also means a broad capitalised-word match can never claim part
  // of an address or an email's local part.
  const skipped = new Set(NAME_PASS_KINDS.filter((kind) => modeOf(kind) === SKIP));
  if (candidates && skipped.size !== NAME_PASS_KINDS.length) {
    // A kept kind won its overlaps and stays as written; a candidate inside a kept
    // structured span is part of text already exempted.
    const found = candidatesToMask(reading, { ...candidateOptions, skipKinds: skipped, literaryText }).filter(
      (c) =>
        modeOf(c.kind) !== KEEP &&
        !keptTokens.some(([ts, te]) => c.start < te && ts < c.end),
    );
    // Right to left, non-overlapping: the order names are numbered in, and
    // earlier offsets stay valid as the text changes length.
    for (const c of found) {
      let offset = 0;
      for (let i = keptTokens.length - 1; i >= 0; i--) {
        const [, te, sh] = keptTokens[i]!;
        if (te <= c.start) {
          offset = sh;
          break;
        }
      }
      masked =
        masked.slice(0, c.start + offset) + minter.mint(c.kind, c.text) + masked.slice(c.end + offset);
    }
    n += found.length;
  }

  return { text: masked, nMasked: n, restoreMap: minter.assigned };
}

/** One batched pass: the masked fields, the count, the way back, and whether
 * the join survived. */
export interface BatchReport {
  texts: string[];
  nMasked: number;
  /** Positionally aligned with the input `texts` — one map per field, empty for
   * a field that was empty or that nothing was masked in. */
  restoreMaps: Map<string, string>[];
  /** False when the round trip failed and each field was passed separately, in
   * which case cross-field placeholder identity does NOT hold. */
  batched: boolean;
}

/**
 * Split a joined document's restore map into one map per part.
 *
 * By OCCURRENCE, not by re-deriving: the placeholders are unique strings over
 * the joined document, so a part's map is exactly the entries whose placeholder
 * survived into that part. Re-running detection per part would renumber, and
 * renumbering is the one thing this must not do.
 */
export function splitJoinedRestoreMap(
  restoreMap: Map<string, string>,
  parts: string[],
): Map<string, string>[] {
  return parts.map(
    (part) =>
      new Map(
        [...restoreMap].filter(([placeholder]) => part.includes(placeholder)),
      ),
  );
}

/**
 * Redact several fields in ONE pass, and return the way back for each.
 *
 * Numbering is the JOINED document's, not each field's, so the same entity
 * carries the same placeholder across fields — which is the property that lets
 * a reader match a name in one field to the same name in another. A caller must
 * therefore not assume a field's map starts at `{NAME_1}`.
 *
 * **Why a host wants this.** Masking field by field is irreversible in the way
 * that matters: a caller holding only the masked strings cannot tell which
 * placeholder belongs to which field, nor what any of them stood for, so it
 * cannot put back the words its reader is already entitled to see. It also
 * renumbers, so one entity gets a different token per field.
 *
 * **Where it can go wrong, and what happens then.** The join/split round trip
 * is the risk: masking changes lengths, so offsets cannot be trusted, and the
 * split relies on {@link BATCH_SEPARATOR} surviving the pass intact. If the
 * masked document does not split back into exactly as many parts as went in,
 * this **falls back to per-field passes and says so** (`batched === false`)
 * rather than returning a mis-aligned list — one field's suggestion pasted into
 * another's is a worse outcome than a slower call. Cross-field placeholder
 * identity does not survive that fallback, which is stated rather than papered
 * over: a caller correlating names across fields would otherwise be silently
 * wrong on exactly those inputs.
 */
export function redactBatchWithReport(
  texts: string[],
  identity: Identity,
  options: RedactOptions = {},
): BatchReport {
  // Adlib is Python's inbound pass alone; a batch is placeholder-only.
  if (options.render === "adlib") throw new Error("adlib renders one inbound text, not a batch");
  if (texts.length === 0) return { texts: [], nMasked: 0, restoreMaps: [], batched: true };

  const emptyMaps = (): Map<string, string>[] =>
    texts.map(() => new Map<string, string>());
  const nonempty = texts.flatMap((t, i) => (t ? [i] : []));
  if (nonempty.length === 0) {
    return { texts: [...texts], nMasked: 0, restoreMaps: emptyMaps(), batched: true };
  }

  if (nonempty.length === 1) {
    const only = nonempty[0]!;
    const single = redactWithReport(texts[only]!, identity, options);
    const out = [...texts];
    out[only] = single.text;
    const maps = emptyMaps();
    maps[only] = single.restoreMap;
    return { texts: out, nMasked: single.nMasked, restoreMaps: maps, batched: true };
  }

  const joined = nonempty.map((i) => texts[i]!).join(BATCH_SEPARATOR);
  const pass = redactWithReport(joined, identity, options);
  const parts = pass.text.split(BATCH_SEPARATOR);

  if (parts.length !== nonempty.length) {
    const out = [...texts];
    const maps = emptyMaps();
    let total = 0;
    for (const i of nonempty) {
      const field = redactWithReport(texts[i]!, identity, options);
      out[i] = field.text;
      maps[i] = field.restoreMap;
      total += field.nMasked;
    }
    return { texts: out, nMasked: total, restoreMaps: maps, batched: false };
  }

  const out = [...texts];
  const maps = emptyMaps();
  const split = splitJoinedRestoreMap(pass.restoreMap, parts);
  nonempty.forEach((i, k) => {
    out[i] = parts[k]!;
    maps[i] = split[k]!;
  });
  return { texts: out, nMasked: pass.nMasked, restoreMaps: maps, batched: true };
}

/**
 * Redact personal names and structured PII from `text`.
 *
 * @param text - the composition to redact.
 * @param identity - the student the detector is told about. Every reference arm
 *   interpolates these strings, so a caller that omits them is measuring a
 *   different system and misses the easiest spans in the fixture.
 * @param options - see {@link RedactOptions}. The defaults are the reference
 *   arm; every flag exists so its arm stays separately measurable.
 */
export function redact(
  text: string,
  identity: Identity,
  options: RedactOptions = {},
): string {
  return redactWithReport(text, identity, options).text;
}

/** Put the originals back into masked text. */
export { restore };
