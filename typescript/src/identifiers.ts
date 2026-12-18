/**
 * Checksummed identifiers: IBAN (ISO 13616) and VIN (ISO 3779).
 *
 * Both are long runs of letters and digits that no regex alone separates from an
 * order number or a product code, so each span is claimed only when its checksum
 * holds: precision first, a malformed number is left as written. Upper case only,
 * as both standards print them.
 */

/** ISO 13616 registry: country code -> total IBAN length. */
export const IBAN_LENGTHS: Readonly<Record<string, number>> = Object.freeze({
  AD: 24, AE: 23, AL: 28, AT: 20, AZ: 28, BA: 20, BE: 16,
  BG: 22, BH: 22, BI: 27, BR: 29, BY: 28, CH: 21, CR: 22,
  CY: 28, CZ: 24, DE: 22, DJ: 27, DK: 18, DO: 28, EE: 20,
  EG: 29, ES: 24, FI: 18, FK: 18, FO: 18, FR: 27, GB: 22,
  GE: 22, GI: 23, GL: 18, GR: 27, GT: 28, HR: 21, HU: 28,
  IE: 22, IL: 23, IQ: 23, IS: 26, IT: 27, JO: 30, KW: 30,
  KZ: 20, LB: 28, LC: 32, LI: 21, LT: 20, LU: 20, LV: 21,
  LY: 25, MC: 27, MD: 24, ME: 22, MK: 19, MN: 20, MR: 27,
  MT: 31, MU: 30, NI: 28, NL: 18, NO: 15, OM: 23, PK: 24,
  PL: 28, PS: 29, PT: 25, QA: 29, RO: 24, RS: 22, RU: 33,
  SA: 24, SC: 31, SD: 18, SE: 24, SI: 19, SK: 24, SM: 27,
  SO: 23, ST: 25, SV: 28, TL: 23, TN: 24, TR: 26, UA: 29,
  VA: 22, VG: 24, XK: 20, YE: 30,
});

/** Where an IBAN may start: two capitals and two digits, not inside a word. */
const IBAN_START = /(?<![A-Za-z0-9])[A-Z]{2}[0-9]{2}/g;
const ALNUM_UPPER = /^[A-Z0-9]$/;
const ALNUM = /^[A-Za-z0-9]$/;

/** ISO 7064 mod 97-10 over the compact IBAN: rotate four, letters A=10..Z=35, remainder 1. */
export function ibanOk(compact: string): boolean {
  const rotated = compact.slice(4) + compact.slice(0, 4);
  let remainder = 0;
  for (const ch of rotated) {
    const digits = /[A-Z]/.test(ch) ? String(ch.charCodeAt(0) - 55) : ch;
    for (const d of digits) remainder = (remainder * 10 + d.charCodeAt(0) - 48) % 97;
  }
  return remainder === 1;
}

/** `[start, end]` of each checksum-valid IBAN, plain or in groups of four. */
export function ibanSpans(text: string): Array<[number, number]> {
  const spans: Array<[number, number]> = [];
  const n = text.length;
  for (const m of text.matchAll(IBAN_START)) {
    const length = Object.hasOwn(IBAN_LENGTHS, m[0].slice(0, 2)) ? IBAN_LENGTHS[m[0].slice(0, 2)]! : 0;
    if (length === 0) continue;
    let i = m.index + 4;
    let count = 4;
    while (count < length) {
      // One space is allowed at each group of four, never inside one.
      if (count % 4 === 0 && i < n && text[i] === " ") i += 1;
      if (i >= n || !ALNUM_UPPER.test(text[i]!)) break;
      i += 1;
      count += 1;
    }
    if (count < length || (i < n && ALNUM.test(text[i]!))) continue;
    if (ibanOk(text.slice(m.index, i).replaceAll(" ", ""))) spans.push([m.index, i]);
  }
  return spans;
}

// The class leads, the lookbehind second, so the regex engine can skip ahead to a candidate.
/** 17 characters, no I, O or Q, not inside a longer alphanumeric run. */
const VIN = /[A-HJ-NPR-Z0-9](?<![A-Za-z0-9].)[A-HJ-NPR-Z0-9]{16}(?![A-Za-z0-9])/g;
const VIN_VALUES: Readonly<Record<string, number>> = Object.freeze({
  ...Object.fromEntries([..."0123456789"].map((d) => [d, Number(d)])),
  ...Object.fromEntries([..."ABCDEFGH"].map((c, i) => [c, i + 1])),
  ...Object.fromEntries([..."JKLMN"].map((c, i) => [c, i + 1])),
  P: 7, R: 9,
  ...Object.fromEntries([..."STUVWXYZ"].map((c, i) => [c, i + 2])),
});
const VIN_WEIGHTS: readonly number[] = [8, 7, 6, 5, 4, 3, 2, 10, 0, 9, 8, 7, 6, 5, 4, 3, 2];

/** ISO 3779 check digit (position 9): weighted sum mod 11, `10` written `X`. */
export function vinOk(vin: string): boolean {
  let total = 0;
  for (let i = 0; i < 17; i += 1) total += VIN_VALUES[vin[i]!]! * VIN_WEIGHTS[i]!;
  return vin[8] === (total % 11 === 10 ? "X" : String(total % 11));
}

/** `[start, end]` of each checksum-valid VIN. A run with no letter or no digit is no VIN. */
export function vinSpans(text: string): Array<[number, number]> {
  const spans: Array<[number, number]> = [];
  for (const m of text.matchAll(VIN)) {
    if (/[0-9]/.test(m[0]) && /[A-Z]/.test(m[0]) && vinOk(m[0])) {
      spans.push([m.index, m.index + m[0].length]);
    }
  }
  return spans;
}
