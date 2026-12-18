/**
 * vicary — offline redaction of personal names in student compositions.
 *
 * The npm front door. `redact` is the one call most hosts want: hand it a
 * composition and the student's own identity, get the masked text back.
 * `redactWithReport` returns the same bytes plus the map `restore` needs to put
 * the originals back.
 *
 * **What the surface is claiming.** `redact` is exported because the port now
 * reproduces all 52 fixture frames byte-for-byte against the Python reference,
 * placeholder numbering included — the arm being `local-gazetteer-lowercase`.
 * It was deliberately absent before that, because a partially ported redactor is
 * a reasonable thing to measure and an unreasonable thing to hand a host: it
 * would mask a phone number, miss every name in the essay, and give the caller
 * no way to tell. `npm run conformance` prints the real count on every run so
 * that number is never somebody's recollection.
 */

export {
  ASSET_FILENAME,
  ASSET_PATH_ENV_VAR,
  MANIFEST_FILENAME,
  SUPPORTED_FORMAT,
  assetSearchPath,
  loadGazetteer,
  parseAsset,
  resetGazetteerCache,
} from "./asset.js";
export type { AssetMeta, Gazetteer } from "./asset.js";

export {
  DEMONYM,
  FULL_NAME,
  GazetteerAssetError,
  GazetteerIndex,
  ICONIC_SHORT,
  NOT_NOTABLE,
  PARTICLES,
  PLACE,
  ROLE_TITLES,
  TIER_NAMES,
  TITLE,
  isCommonGivenName,
  vouchesForAGivenNameInCorroboration,
  isNotable,
  isSettlement,
  isTitle,
  isTitleHead,
  isTitlePrefix,
  load,
  maxTitleTokens,
  normalize,
  notability,
  resetCache,
} from "./gazetteer.js";
export type { Notability, TierName } from "./gazetteer.js";

/** The student the detector is told about — `redact`'s second argument. Declared
 * in the conformance module because the spec is what defines it: every reference
 * arm interpolates these three strings, so a caller that omits them is measuring
 * a different system. */
export type { Identity } from "./conformance.js";

export { PlaceholderMinter } from "./minter.js";

/** The host boundary: no placeholder reaches a reader. See `placeholders.ts`. */
export {
  GENERIC_STAND_INS,
  OTHER_KIND,
  PLACEHOLDER_KINDS,
  PLACEHOLDER_LIKE,
  PlaceholderLeakError,
  assertNoPlaceholders,
  findPlaceholders,
  hasPlaceholders,
  placeholderKind,
  scrubPlaceholders,
} from "./placeholders.js";
export type { PlaceholderMatch, ScrubResult } from "./placeholders.js";

export {
  ALL_ON,
  CATEGORIES,
  CATEGORIES_ENV_VAR,
  CATEGORY_OF,
  DEFAULT_CATEGORY_MODES,
  MODES as CATEGORY_MODES,
  allOn,
  parse as parseCategories,
  resolve as resolveCategories,
} from "./categories.js";
export {
  BATCH_SEPARATOR,
  DEFAULT_NAME_DETECTION,
  DETECTS_NAMES,
  NAMES_GAZETTEER,
  NAMES_IDENTITY,
  NAMES_LOWERCASE,
  NAME_DETECTION_ENV_VAR,
  NotPortedError,
  gazetteerOracles,
  nameDetection,
  redact,
  redactBatchWithReport,
  redactWithReport,
  restore,
  splitJoinedRestoreMap,
} from "./redact.js";
export type {
  BatchReport,
  Oracles,
  RedactOptions,
  RedactionResult,
} from "./redact.js";
export { joinCandidates } from "./candidates.js";
export type { Candidate, CandidateKind, CandidateSource } from "./candidates.js";

export {
  PLACEHOLDER,
  deriveSpans,
  originalText,
  spanDelta,
  toOriginal,
  toRedacted,
} from "./spans.js";
export type { RedactionSpan } from "./spans.js";

export {
  AdlibPoolExhausted,
  acronym,
  cardPlug,
  draw,
  fold,
  invent,
  inventNames,
  loadPool,
  renderAdlib,
  restoreAdlib,
  shiftDate,
} from "./adlib.js";
export type {
  AdlibSpan,
  InventOptions,
  Invented,
  Oracle,
  RenderAdlibOptions,
  Seed,
} from "./adlib.js";

export {
  ACTIONS_ON_WRITER, ASSOCIATION_CUES, ASSOCIATION_TYPES, DEFAULT_ASSOCIATION_SETTINGS,
  DEFAULT_INTERACTION, DEFAULT_SOURCE_ASSOCIATIONS, DEFAULT_SOURCE_RULE, INTERACTION,
  PROXIMITY_SENTENCE, SOURCE_RULES, SourceAllowlist, WRITER_ACTIONS,
} from "./sources.js";
export type {
  AssociationCue, AssociationSettings, AssociationType, InteractionSettings,
  SourceAssociationSettings, SourceRule,
} from "./sources.js";

export {
  DEMONYMS, EXTEND, GIVEN_NAMES, HONORIFIC_LIST, LISTS_ENV_VAR, LITERARY, NAMES as LIST_NAMES,
  ListSet, NOTABLE_PEOPLE, OPERATIONS as LIST_OPERATIONS, PLACES, REPLACE, resolve as resolveLists, SETTLEMENTS,
  STOP_WORDS_NEVER_CAPITALISED, STOP_WORDS_SOMETIMES_CAPITALISED, WORKS,
} from "./lists.js";
export type { ListsOption } from "./lists.js";

export { VERSION } from "./version.js";
