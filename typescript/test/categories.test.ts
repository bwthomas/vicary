/**
 * Detector categories (0.4.0 D2): every type on by default; skip, keep and the
 * refusals, then the shared `primitives.json` `detector_categories` cases.
 */

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import {
  CATEGORIES,
  CATEGORIES_ENV_VAR,
  CATEGORY_OF,
  DEFAULT_CATEGORY_MODES,
  MODES,
  allOn,
  parse,
  resolve,
} from "../src/categories.js";
import type { Candidate } from "../src/candidates.js";
import { conformanceDir } from "../src/conformance.js";
import { PLACEHOLDER_KINDS } from "../src/placeholders.js";
import { restore } from "../src/minter.js";
import { maskLocal, redactWithReport } from "../src/redact.js";

const JANE = { firstName: "Jane", lastName: "Smith", schoolName: "Lincoln High" };

function mask(text: string, settings: Record<string, string>, names = false) {
  return maskLocal(text, JANE, { candidates: names, detectorModes: resolve(settings) });
}

function withEnv<T>(value: string | undefined, body: () => T): T {
  const saved = process.env[CATEGORIES_ENV_VAR];
  try {
    if (value === undefined) delete process.env[CATEGORIES_ENV_VAR];
    else process.env[CATEGORIES_ENV_VAR] = value;
    return body();
  } finally {
    if (saved === undefined) delete process.env[CATEGORIES_ENV_VAR];
    else process.env[CATEGORIES_ENV_VAR] = saved;
  }
}

test("every placeholder kind is in exactly one category", () => {
  const listed = Object.values(CATEGORIES).flat();
  assert.equal(listed.length, new Set(listed).size);
  assert.deepEqual([...listed].sort(), [...PLACEHOLDER_KINDS].sort());
});

test("the default is every type on and matches no setting", () => {
  assert.ok(allOn(resolve({})));
  const text = "Jane at jane@example.com, 555-123-4567, Lincoln High, age 14 years old.";
  const bare = maskLocal(text, JANE, { candidates: false });
  assert.deepEqual(bare, mask(text, {}));
  // Pinned, not just equal: both sides share one path, so equality alone proves little.
  assert.equal(bare.text, "{NAME_1} at {EMAIL_1}, {PHONE_1}, {SCHOOL_1}, age {AGE_1} years old.");
});

test("a type overrides its category", () => {
  const modes = resolve({ contact: "skip", EMAIL: "keep" });
  assert.equal(modes.EMAIL, "keep");
  assert.equal(modes.PHONE, "skip");
  assert.equal(modes.URL, "on");
});

test("skip lets another pass mask the text", () => {
  // The email detector never ran, so the identity patterns reach its local part
  // (surname before given name: the claim order the patterns run in).
  assert.equal(
    mask("Write to jane.smith@example.com today.", { contact: "skip" }).text,
    "Write to {NAME_2}.{NAME_1}@example.com today.",
  );
});

test("keep leaves the span whole and unminted", () => {
  const result = mask("Write to jane.smith@example.com, Jane.", { contact: "keep" });
  assert.equal(result.text, "Write to jane.smith@example.com, {NAME_1}.");
  assert.equal(result.nMasked, 1);
  assert.ok(![...result.restoreMap.values()].includes("jane.smith@example.com"));
});

test("keep exempts the span from the name pass", () => {
  // Without the exemption the name pass reads "Google" inside a kept URL.
  const out = mask("See www.Google.com for it. Maria Lopez helped.", { online: "keep" }, true).text;
  assert.ok(out.includes("www.Google.com"));
  assert.ok(!out.includes("Maria Lopez"));
});

test("names after a kept span land at the right offset", () => {
  const out = mask(
    "Mail jane.smith@example.com now; Maria Lopez and Carlos Ruiz came.",
    { contact: "keep" },
    true,
  ).text;
  assert.ok(out.includes("jane.smith@example.com now; {NAME_"));
  assert.ok(out.endsWith(" came."));
  assert.ok(!out.includes("Maria") && !out.includes("Carlos"));
});

test("a skipped kind drops out before the widest wins", () => {
  // Generation can emit a span inside another (see the TEENAGE GIRL case). A
  // skipped organisation never ran, so the name inside it is the widest left; a
  // kept one still wins the overlap and is then left as written.
  const text = "Maria Lopez Industries hired me.";
  const generate = (): Candidate[] => [
    { text: "Maria Lopez Industries", start: 0, end: 22, kind: "ORGANIZATION" },
    { text: "Maria Lopez", start: 0, end: 11, kind: "NAME" },
  ];
  const run = (settings: Record<string, string>): string =>
    maskLocal(text, { firstName: "", lastName: "", schoolName: "" }, {
      candidates: true,
      detectorModes: resolve(settings),
      candidateOptions: { generate },
    }).text;
  assert.equal(run({}), "{ORGANIZATION_1} hired me.");
  assert.equal(run({ affiliation: "skip" }), "{NAME_1} Industries hired me.");
  assert.equal(run({ ORGANIZATION: "keep" }), text);
});

test("people, location and affiliation all skipped turns the name pass off", () => {
  const text = "Maria Lopez and Jane met.";
  assert.equal(
    mask(text, { people: "skip", location: "skip", affiliation: "skip" }, true).text,
    text,
  );
});

test("the environment is read, and the call site beats it", () => {
  withEnv("contact=keep", () => {
    assert.equal(redactWithReport("jane@example.com", JANE, { names: "identity" }).text, "jane@example.com");
    assert.equal(
      redactWithReport("jane@example.com", JANE, { names: "identity", categories: {} }).text,
      "{EMAIL_1}",
    );
  });
  withEnv(undefined, () => {
    assert.equal(redactWithReport("jane@example.com", JANE, { names: "identity" }).text, "{EMAIL_1}");
  });
});

test("a bad setting is refused", () => {
  for (const settings of [{ contct: "skip" }, { contact: "off" }, { email: "keep" }, "contact"]) {
    assert.throws(() => redactWithReport("x", JANE, { categories: settings }), Error, JSON.stringify(settings));
  }
});

test("parse lower-cases the mode and not the key, and ignores empty entries", () => {
  assert.deepEqual(parse(" contact = SKIP,, EMAIL=Keep ,"), { contact: "skip", EMAIL: "keep" });
  assert.deepEqual(resolve("contact=SKIP").PHONE, "skip");
});

test("a mapping with SKIP is accepted: values ignore case", () => {
  assert.equal(mask("bob@example.com", { contact: "SKIP" }).text, "bob@example.com");
});

test("a kept span round-trips", () => {
  // The kept email shifts no offset, so the restore must still reach past it.
  const text = "Write to jane.smith@example.com now; Maria Lopez came with Jane.";
  const result = redactWithReport(text, JANE, { names: "gazetteer", categories: "contact=keep" });
  assert.equal(result.text, "Write to jane.smith@example.com now; {NAME_2} came with {NAME_1}.");
  assert.equal(restore(result.text, result.restoreMap), text);
});

test("a repeated key is refused", () => {
  assert.throws(() => resolve("contact=skip,contact=keep"), /contact/);
});

test("a parse error names where the string came from", () => {
  for (const bad of ["contact=skip,contact=keep", "contact"]) {
    assert.throws(() => resolve(bad), /^Error: categories /);
    withEnv(bad, () => assert.throws(() => resolve(), new RegExp(`^Error: ${CATEGORIES_ENV_VAR} `)));
  }
});

test("maskLocal refuses a bad resolved mode", () => {
  for (const modes of [{ EMIAL: "skip" }, { EMAIL: "of" }]) {
    assert.throws(() => maskLocal("jane@example.com", JANE, { candidates: false, detectorModes: modes }), Error);
  }
});

test("a non-mapping is refused", () => {
  assert.throws(() => resolve(["contact=skip"] as never), Error);
  assert.throws(() => resolve(7 as never), Error);
});

test("an unknown name lists the valid categories and types", () => {
  assert.throws(() => resolve("contct=skip"), /vehicle[\s\S]*INTERNATIONAL_BANK_ACCOUNT_NUMBER/);
});

for (const mode of ["skip", "keep"]) {
  test(`location=${mode} alone leaves place names to the name pass`, () => {
    const text = "We toured Springfield.";
    assert.equal(mask(text, {}, true).text, "We toured {NAME_1}.");
    assert.equal(mask(text, { location: mode }, true).text, "We toured {NAME_1}.");
  });
}

test("IBAN and VIN follow their type and category", () => {
  const iban = "GB82WEST12345698765432";
  const vin = "1M8GDM9AXKP042788";
  const text = `Pay ${iban}, car ${vin}.`;
  assert.equal(mask(text, {}).text, "Pay {INTERNATIONAL_BANK_ACCOUNT_NUMBER_1}, car {VEHICLE_IDENTIFICATION_NUMBER_1}.");
  assert.equal(mask(text, { finance: "skip" }).text, `Pay ${iban}, car {VEHICLE_IDENTIFICATION_NUMBER_1}.`);
  assert.equal(mask(text, { vehicle: "keep" }).text, `Pay {INTERNATIONAL_BANK_ACCOUNT_NUMBER_1}, car ${vin}.`);
  assert.equal(mask(text, { vehicle: "skip", INTERNATIONAL_BANK_ACCOUNT_NUMBER: "keep" }).text, text);
});

test("a failed checksum is not masked", () => {
  const text = "Pay GB83WEST12345698765432, car 1M8GDM9A1KP042788.";
  assert.equal(mask(text, {}).text, text);
});

test("the table has vehicle and the IBAN kind", () => {
  assert.deepEqual(CATEGORIES["vehicle"], ["VEHICLE_IDENTIFICATION_NUMBER"]);
  assert.ok(CATEGORIES["finance"]!.includes("INTERNATIONAL_BANK_ACCOUNT_NUMBER"));
});

// ---------------------------------------------------------------------------
// The shared cases: conformance/primitives.json, generated from the reference.
// ---------------------------------------------------------------------------

interface Spec {
  categories: Record<string, string[]>;
  modes: string[];
  default_category_modes: Record<string, string>;
  env_var: string;
  identity: { first_name?: string; last_name?: string; school_name?: string };
  refusals: string[];
  cases: Array<{
    text: string; settings: string; candidates: boolean; modes: Record<string, string>;
    masked: string; n_masked: number; restore_map: Record<string, string>;
  }>;
}

const spec = JSON.parse(
  readFileSync(join(conformanceDir(), "primitives.json"), "utf8"),
).detector_categories as Spec;

test("conformance: the table, modes, defaults and variable match the reference", () => {
  assert.deepEqual(CATEGORIES, spec.categories);
  assert.deepEqual([...MODES], spec.modes);
  assert.deepEqual(DEFAULT_CATEGORY_MODES, spec.default_category_modes);
  assert.equal(CATEGORIES_ENV_VAR, spec.env_var);
  assert.equal(Object.keys(CATEGORY_OF).length, Object.values(spec.categories).flat().length);
});

const identity = {
  firstName: spec.identity.first_name ?? "",
  lastName: spec.identity.last_name ?? "",
  schoolName: spec.identity.school_name ?? "",
};

spec.cases.forEach((c, i) => {
  test(`conformance: detector_categories case ${i} (${c.settings || "defaults"})`, () => {
    const modes = resolve(c.settings);
    assert.deepEqual(modes, c.modes);
    const result = maskLocal(c.text, identity, { candidates: c.candidates, detectorModes: modes });
    assert.equal(result.text, c.masked);
    assert.equal(result.nMasked, c.n_masked);
    assert.deepEqual(Object.fromEntries(result.restoreMap), c.restore_map);
  });
});

test("conformance: every recorded refusal throws", () => {
  for (const raw of spec.refusals) assert.throws(() => resolve(raw), Error, raw);
});
