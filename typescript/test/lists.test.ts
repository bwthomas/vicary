/**
 * Swappable word lists (0.4.0 D3): extend or replace each of the ten, scoped to the
 * call. Mirrors `python/tests/test_lists.py`, then the shared `primitives.json`
 * `swappable_lists` cases byte for byte.
 */

import assert from "node:assert/strict";
import fs, { mkdtempSync, readFileSync, utimesSync, writeFileSync } from "node:fs";
import { syncBuiltinESMExports } from "node:module";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, test } from "node:test";
import { renderAdlib, stopWords } from "../src/adlib.js";
import { CANDIDATE_RE, isNeverCapitalised, trim } from "../src/candidates.js";
import { conformanceDir } from "../src/conformance.js";
import {
  isCommonGivenName, isTitle, isTitlePrefix, vouchesForAGivenNameInCorroboration,
} from "../src/gazetteer.js";
import {
  LISTS_ENV_VAR, NAMES, OPERATIONS, active, invalidUtf8Offset, parse, resolve, use, type ListSet,
} from "../src/lists.js";
import { redactBatchWithReport, redactWithReport } from "../src/redact.js";

const JANE = { firstName: "Jane", lastName: "Smith", schoolName: "Lincoln High" };
const WORK = "I loved Crimson Zorblax so much.";
const POTTER = "Harry Potter taught me about friendship.";

const inbound = (text: string, lists?: Record<string, unknown>) =>
  redactWithReport(text, JANE, lists === undefined ? {} : { lists }).text;

afterEach(() => {
  delete process.env[LISTS_ENV_VAR];
});

interface Spec {
  names: string[];
  operations: string[];
  env_var: string;
  identity: { first_name: string; last_name: string; school_name: string };
  refusals: unknown[];
  cases: Array<{
    text: string; lists: Record<string, unknown>; masked: string; restore_map: Record<string, string>;
  }>;
}

const spec = JSON.parse(
  readFileSync(join(conformanceDir(), "primitives.json"), "utf8"),
).swappable_lists as Spec;

test("the twelve names are the approved ones", () => {
  // Literal on purpose: primitives.json is generated from the reference's list of names.
  assert.deepEqual([...NAMES].sort(), [
    "demonyms", "given_names", "honorifics", "literary", "notable_people", "places",
    "settlements", "stop_words_never_capitalised", "stop_words_sometimes_capitalised", "words_before_a_landmark", "words_beside_a_name", "works",
  ]);
  assert.deepEqual([...NAMES], spec.names);
  assert.deepEqual([...OPERATIONS], spec.operations);
  assert.equal(LISTS_ENV_VAR, spec.env_var);
});

test("no setting is the bundled lists", () => {
  assert.equal(resolve(undefined), null);
  assert.equal(resolve(null), null);
  assert.equal(resolve({}), null);
  assert.equal(active(), null);
});

const identity = {
  firstName: spec.identity.first_name,
  lastName: spec.identity.last_name,
  schoolName: spec.identity.school_name,
};

spec.cases.forEach((c, i) => {
  test(`conformance: swappable_lists case ${i} (${JSON.stringify(c.lists)})`, () => {
    const result = redactWithReport(c.text, identity, { lists: c.lists });
    assert.equal(result.text, c.masked);
    assert.deepEqual(Object.fromEntries(result.restoreMap), c.restore_map);
  });
});

test("every conformance case but the no-ops moves the output; every list is named", () => {
  const unmoved = spec.cases.flatMap((c, i) =>
    inbound(c.text, c.lists) === inbound(c.text) ? [i] : []);
  assert.deepEqual(unmoved, [0, 1, spec.cases.length - 1]);
  const named = new Set(spec.cases.flatMap((c) => Object.keys(c.lists)));
  assert.deepEqual([...named].sort(), [...NAMES].sort());
});

spec.refusals.forEach((setting, i) => {
  test(`conformance: swappable_lists refusal ${i} (${JSON.stringify(setting)})`, () => {
    assert.throws(() => resolve(setting as Record<string, unknown>), Error);
    assert.throws(() => redactWithReport(WORK, JANE, { lists: setting as Record<string, unknown> }), Error);
  });
});

test("an unknown name is refused by own-property check, __proto__ included", () => {
  assert.throws(() => resolve(JSON.parse('{"__proto__": ["x"]}')), /unknown word list/);
  assert.throws(() => resolve({ toString: ["x"] }), /unknown word list/);
  assert.throws(() => resolve(["works"] as unknown as Record<string, unknown>), /mapping/);
});

test("extend keeps a work and replace drops the bundled one", () => {
  assert.equal(inbound(WORK), "I loved {NAME_1} so much.");
  assert.equal(inbound(WORK, { works: ["Crimson Zorblax"] }), WORK);
  assert.equal(inbound(POTTER), POTTER);
  assert.equal(inbound(POTTER, { works: { replace: [] } }), "{NAME_1} taught me about friendship.");
  assert.notEqual(inbound(POTTER, { works: { replace: ["Crimson Zorblax"] } }), POTTER);
});

test("title heads and prefixes rederive from the swapped works", () => {
  use(resolve({ works: ["Zorblax Quentaro"] }), () => {
    assert.ok(isTitle("Zorblax Quentaro"));
    assert.ok(isTitlePrefix("zorblax"));
  });
  assert.ok(!isTitle("Zorblax Quentaro"));
  assert.ok(!isTitlePrefix("zorblax"));
});

test("replacing given names drops the corroboration increment too", () => {
  // "aadam" is in the corroboration increment only, so only the swap can drop it.
  assert.ok(!isCommonGivenName("aadam"));
  assert.ok(vouchesForAGivenNameInCorroboration("aadam"));
  use(resolve({ given_names: ["zorblax"] }), () => {
    assert.ok(vouchesForAGivenNameInCorroboration("aadam"));
  });
  use(resolve({ given_names: { replace: ["zorblax"] } }), () => {
    assert.ok(isCommonGivenName("zorblax"));
    assert.ok(!isCommonGivenName("terrence"));
    assert.ok(!vouchesForAGivenNameInCorroboration("aadam"));
  });
});

test("identical settings share one compiled set", () => {
  const a = resolve({ works: ["Crimson Zorblax", "Blue Quentaro"] });
  const b = resolve({ works: ["blue quentaro", "Crimson Zorblax", "Crimson Zorblax"] });
  assert.ok(a !== null && a === b);
  assert.notEqual(a, resolve({ works: { replace: ["Crimson Zorblax", "Blue Quentaro"] } }));
  assert.equal(a.gazetteer, b!.gazetteer);
});

test("scope is the call, never the process", () => {
  assert.equal(inbound(WORK, { works: ["Crimson Zorblax"] }), WORK);
  assert.equal(active(), null);
  assert.ok(!isTitle("Crimson Zorblax"));
  assert.notEqual(inbound(WORK), WORK);
  // A throw inside the call still puts the bundled lists back.
  assert.throws(() => use(resolve({ works: ["Crimson Zorblax"] }), () => { throw new Error("x"); }));
  assert.equal(active(), null);
});

test("a batch reads the lists", () => {
  const report = redactBatchWithReport([WORK, "Hi."], JANE, { lists: { works: ["Crimson Zorblax"] } });
  assert.equal(report.texts[0], WORK);
});

test("adlib never invents a swapped stop word", () => {
  use(resolve({ stop_words_never_capitalised: ["zorblax"] }), () => {
    assert.ok(stopWords().has("zorblax"));
    assert.ok(isNeverCapitalised("Zorblax"));
  });
  assert.ok(!stopWords().has("zorblax"));
  assert.ok(!isNeverCapitalised("Zorblax"));
  const result = redactWithReport("My friend Okafor came over.", JANE, {
    render: "adlib", lists: { stop_words_never_capitalised: ["zorblax"] },
  });
  assert.equal(result.render, "adlib");
});

const render = (text: string, options: { lists?: Record<string, unknown> | ListSet } = {}) =>
  renderAdlib(redactWithReport(text, JANE), text, options).text;
const standIn = (rendered: string): string =>
  (rendered.match(/^My friend (.+) came over\.$/) as RegExpMatchArray)[1] as string;

test("renderAdlib on its own reads its lists option, then the variable", () => {
  const text = "My friend Okafor came over.";
  const bundled = render(text);
  // Make the bundled stand-in a stop word: any reader of the swap must pick another.
  const swap = { stop_words_never_capitalised: [standIn(bundled).toLowerCase()] };
  assert.notEqual(render(text, { lists: swap }), bundled);
  assert.notEqual(render(text, { lists: resolve(swap) as ListSet }), bundled);
  const dir = mkdtempSync(join(tmpdir(), "vicary-lists-"));
  process.env[LISTS_ENV_VAR] = join(dir, "lists.json");
  writeFileSync(process.env[LISTS_ENV_VAR], JSON.stringify(swap), "utf8");
  assert.notEqual(render(text), bundled);
  // lists: {} beats the variable, called on its own or through redact.
  assert.equal(render(text, { lists: {} }), bundled);
  assert.equal(redactWithReport(text, JANE, { render: "adlib", lists: {} }).text, bundled);
});

test("swapped given names and notable people decide the stand-in", () => {
  // A lone name the given-name tier lacks is a surname; listed, it draws a given name.
  const lone = "My friend Okafor came over.";
  assert.notEqual(render(lone, { lists: { given_names: ["okafor"] } }), render(lone));
  // A stand-in pair the notable list names is re-drawn.
  const pair = "My friend Maria Okafor came over.";
  const bundled = render(pair);
  assert.notEqual(render(pair, { lists: { notable_people: [standIn(bundled)] } }), bundled);
});

test("renderAdlib with lists unset reads the caller's use scope", () => {
  const pair = "My friend Maria Okafor came over.";
  const bundled = render(pair);
  use(resolve({ notable_people: [standIn(bundled)] }), () => {
    assert.notEqual(render(pair), bundled);
    assert.equal(render(pair, { lists: {} }), bundled);
    // null reads as unset, as Python's None does.
    assert.equal(renderAdlib(redactWithReport(pair, JANE), pair, { lists: null }).text, render(pair));
  });
});

test("renderAdlib restores the list scope when invent raises", () => {
  // A set whose stop words throw fails inside renderAdlib's use(), where invent reads them.
  const failing = resolve({ given_names: ["okafor"] }) as ListSet;
  Object.defineProperty(failing, "stopWords", { get: () => { throw new Error("invent failed"); } });
  const outer = resolve({ notable_people: ["zorblax"] }) as ListSet;
  use(outer, () => {
    assert.throws(() => render("My friend Okafor came over.", { lists: failing }), /invent failed/);
    assert.equal(active(), outer);
  });
  assert.throws(() => render("My friend Okafor came over.", { lists: failing }), /invent failed/);
  assert.equal(active(), null);
});

test("a path extends and replace takes a path", () => {
  const dir = mkdtempSync(join(tmpdir(), "vicary-lists-"));
  const works = join(dir, "works.txt");
  writeFileSync(works, "# a class's reading list\n\nCrimson Zorblax\n", "utf8");
  assert.equal(inbound(WORK, { works }), WORK);
  assert.equal(inbound(POTTER, { works: { replace: works } }), "{NAME_1} taught me about friendship.");
  assert.throws(() => resolve({ works: join(dir, "missing.txt") }), /cannot read/);
});

test("the env names a JSON file and the call site wins", () => {
  const dir = mkdtempSync(join(tmpdir(), "vicary-lists-"));
  writeFileSync(join(dir, "works.txt"), "Crimson Zorblax\n", "utf8");
  const settings = join(dir, "lists.json");
  // A relative path inside the file resolves beside it, not against the cwd.
  writeFileSync(settings, JSON.stringify({ works: "works.txt" }), "utf8");
  process.env[LISTS_ENV_VAR] = settings;
  assert.equal(inbound(WORK), WORK);
  assert.notEqual(inbound(WORK, { literary: ["Zorblax"] }), WORK);
  // An empty mapping is a setting that changes nothing, so it does not read the file.
  assert.equal(inbound(WORK, {}), "I loved {NAME_1} so much.");
  process.env[LISTS_ENV_VAR] = join(dir, "absent.json");
  assert.throws(() => resolve(undefined), new RegExp(LISTS_ENV_VAR));
});

test("an empty honorific list drops the group and still finds names", () => {
  const swapped = resolve({ honorifics: { replace: [] } });
  assert.ok(swapped !== null);
  assert.notEqual(swapped.candidateRe.source, CANDIDATE_RE.source);
  assert.ok(!swapped.candidateRe.source.includes("Mr"));
  assert.equal(inbound("I asked Dr. Okafor for help.", { honorifics: { replace: [] } }),
    "I asked Dr. {NAME_1} for help.");
});

test("an extended honorific is escaped and appended after the bundled ones", () => {
  const swapped = resolve({ honorifics: ["Hon"] });
  assert.ok(swapped !== null);
  assert.equal(swapped.honorifics.at(-1), "Hon");
  assert.equal(swapped.honorifics[0], "Mr");
});

test("an honorific keys capitalised whatever its case or stop", () => {
  for (const entry of ["hon", "Hon.", "HON", " hon. "]) {
    assert.deepEqual(resolve({ honorifics: { replace: [entry] } })!.honorifics, ["Hon"]);
    const masked = inbound("I asked Hon. Okafor and then hon Okafor left.", { honorifics: [entry] });
    assert.match(masked, /^I asked \{NAME_\d\} and then hon \{NAME_\d\} left\.$/);
  }
});

test("a relative env path follows the cwd, and a symlinked JSON reads beside the link", () => {
  const dir = mkdtempSync(join(tmpdir(), "vicary-lists-"));
  for (const [name, work] of [["a", "Crimson Zorblax"], ["b", "Azure Quuxlebox"]] as const) {
    fs.mkdirSync(join(dir, name));
    writeFileSync(join(dir, name, "works.txt"), `${work}\n`, "utf8");
    writeFileSync(join(dir, name, "lists.json"), JSON.stringify({ works: "works.txt" }), "utf8");
    // Same sizes and mtimes in both dirs, so only the path can tell them apart.
    for (const file of ["works.txt", "lists.json"]) utimesSync(join(dir, name, file), 1_700_000_000, 1_700_000_000);
  }
  const crimson = resolve({ works: ["Crimson Zorblax"] })!.key;
  const azure = resolve({ works: ["Azure Quuxlebox"] })!.key;
  const cwd = process.cwd();
  try {
    // A relative variable is read against the cwd at each call, never a memo of the first one.
    process.env[LISTS_ENV_VAR] = "lists.json";
    process.chdir(join(dir, "a"));
    assert.deepEqual(resolve(undefined)!.key, crimson);
    process.chdir(join(dir, "b"));
    assert.deepEqual(resolve(undefined)!.key, azure);
  } finally {
    process.chdir(cwd);
  }
  // A symlinked JSON names its list files beside the link, as in Python and Ruby.
  fs.mkdirSync(join(dir, "link"));
  writeFileSync(join(dir, "link", "works.txt"), "Azure Quuxlebox\n", "utf8");
  fs.symlinkSync(join(dir, "a", "lists.json"), join(dir, "link", "lists.json"));
  process.env[LISTS_ENV_VAR] = join(dir, "link", "lists.json");
  assert.deepEqual(resolve(undefined)!.key, azure);
});

test("entries sort by code point, so an astral letter follows a fullwidth one as in Python and Ruby", () => {
  // UTF-16 order puts U+1D433 (surrogate D835) before U+FF5A; the canonical key must match the other ports'.
  assert.deepEqual(parse({ stop_words_never_capitalised: ["\u{1D433}", "\uFF5A"] }), [
    ["stop_words_never_capitalised", "extend", ["\uFF5A", "\u{1D433}"]],
  ]);
});

test("a bare Set of entries extends like an array", () => {
  assert.deepEqual(parse({ works: new Set(["Crimson Zorblax"]) }), parse({ works: ["Crimson Zorblax"] }));
  // A Map is the operation form's mistake, not an operation: its values are the entries, and must be strings.
  assert.throws(() => parse({ works: new Map([["replace", ["Crimson Zorblax"]]]) }), /values must all be strings/);
});

test("a swapped honorific list decides what trim keeps", () => {
  // "Mrs." is a stop word kept only as an honorific; "My" is a stop word that isn't one.
  assert.deepEqual(trim(["Mrs.", "Okonkwo"]), [["Mrs.", "Okonkwo"]]);
  assert.deepEqual(trim(["My", "Okonkwo"]), [["Okonkwo"]]);
  use(resolve({ honorifics: { replace: [] } }), () => {
    assert.deepEqual(trim(["Mrs.", "Okonkwo"]), [["Okonkwo"]]);
  });
  use(resolve({ honorifics: ["My"] }), () => {
    assert.deepEqual(trim(["My", "Okonkwo"]), [["My", "Okonkwo"]]);
  });
});

test("comment lines are skipped, not read as entries", () => {
  // Read as an entry, "# Harry Potter" would fold to "harry potter".
  const works = join(mkdtempSync(join(tmpdir(), "vicary-lists-")), "works.txt");
  writeFileSync(works, "# Harry Potter\n#\n\nCrimson Zorblax\n");
  assert.deepEqual(parse({ works }), [["works", "extend", ["crimson zorblax"]]]);
});

test("a list file saved with a BOM reads as without", () => {
  const dir = mkdtempSync(join(tmpdir(), "vicary-lists-"));
  writeFileSync(join(dir, "plain.txt"), "# reading list\nCrimson Zorblax\n");
  writeFileSync(join(dir, "bom.txt"), "﻿# reading list\nCrimson Zorblax\n");
  assert.deepEqual(parse({ works: join(dir, "bom.txt") }), parse({ works: join(dir, "plain.txt") }));
  writeFileSync(join(dir, "titles.txt"), "﻿Hon\n");
  assert.deepEqual(resolve({ honorifics: { replace: join(dir, "titles.txt") } })!.honorifics, ["Hon"]);
  writeFileSync(join(dir, "lists.json"), `﻿${JSON.stringify({ works: ["Crimson Zorblax"] })}`);
  process.env[LISTS_ENV_VAR] = join(dir, "lists.json");
  assert.equal(inbound(WORK), WORK);
});

test("the VICARY_LISTS file is read once until it changes, and a resolved set passes straight through", () => {
  const dir = mkdtempSync(join(tmpdir(), "vicary-lists-"));
  const file = join(dir, "lists.json");
  writeFileSync(file, JSON.stringify({ works: ["Crimson Zorblax"] }));
  process.env[LISTS_ENV_VAR] = file;
  const first = resolve();
  assert.equal(resolve(), first);
  writeFileSync(file, JSON.stringify({ works: ["Zorblax Prime Two"] }));
  assert.notEqual(resolve(), first);
  const set = resolve({ works: ["Crimson Zorblax"] })!;
  assert.equal(resolve(set), set);
  assert.equal(redactWithReport(WORK, JANE, { lists: set }).text, WORK);
});

test("the cache keeps only the most recent settings", () => {
  const first = resolve({ works: ["Zorblax Prime 0"] });
  for (let n = 1; n <= 16; n += 1) resolve({ works: [`Zorblax Prime ${n}`] });
  assert.notEqual(resolve({ works: ["Zorblax Prime 0"] }), first);
});

test("a mixed-case honorific keeps its case", () => {
  assert.deepEqual(resolve({ honorifics: { replace: ["PhD"] } })!.honorifics, ["PhD"]);
  assert.equal(inbound("I asked PhD. Okafor today.", { honorifics: ["PhD"] }), "I asked {NAME_1} today.");
});

test("the VICARY_LISTS memo skips an unchanged stamp and sees an edited list file it names", () => {
  const dir = mkdtempSync(join(tmpdir(), "vicary-lists-"));
  const file = join(dir, "lists.json");
  writeFileSync(join(dir, "works.txt"), "Crimson Zorblax\n");
  writeFileSync(file, JSON.stringify({ works: "works.txt" }));
  // A whole-second mtime, because utimes cannot restore a sub-millisecond one.
  utimesSync(file, 1_700_000_000, 1_700_000_000);
  process.env[LISTS_ENV_VAR] = file;
  const first = resolve();
  // Same size and mtime: the memo answers without reading, so the missing file is never opened.
  writeFileSync(file, JSON.stringify({ works: "works.zzz" }));
  utimesSync(file, 1_700_000_000, 1_700_000_000);
  assert.equal(resolve(), first);
  writeFileSync(file, JSON.stringify({ works: "works.txt" }));
  utimesSync(file, 1_700_000_000, 1_700_000_000);
  writeFileSync(join(dir, "works.txt"), "Crimson Zorblax\nZorblax Prime Two\n");
  const edited = resolve();
  assert.notEqual(edited, first);
  assert.equal(inbound("I loved Zorblax Prime Two."), "I loved Zorblax Prime Two.");
});

test("a redact call that resolved bundled lists keeps them for its adlib render", () => {
  const text = "My friend Okafor came over.";
  const adlib = () => redactWithReport(text, JANE, { render: "adlib" }).text;
  const bundled = adlib();
  const swap = JSON.stringify({ stop_words_never_capitalised: [standIn(bundled).toLowerCase()] });
  const file = join(mkdtempSync(join(tmpdir(), "vicary-lists-")), "lists.json");
  writeFileSync(file, "{}");
  process.env[LISTS_ENV_VAR] = file;
  // The variable swaps the stand-in out only after the call has resolved it as bundled.
  const read = fs.readFileSync;
  let pending = true;
  fs.readFileSync = ((path: fs.PathOrFileDescriptor, options?: unknown) => {
    const content = read(path, options as BufferEncoding);
    if (pending && path === file) {
      pending = false;
      writeFileSync(file, swap);
      utimesSync(file, 1_700_000_100, 1_700_000_100);
    }
    return content;
  }) as typeof fs.readFileSync;
  syncBuiltinESMExports();
  try {
    assert.equal(adlib(), bundled);
    assert.equal(pending, false);
  } finally {
    fs.readFileSync = read;
    syncBuiltinESMExports();
  }
  assert.notEqual(adlib(), bundled);
});

test("an edit that lands while VICARY_LISTS is being read is seen on the next call", () => {
  const dir = mkdtempSync(join(tmpdir(), "vicary-lists-"));
  const file = join(dir, "lists.json");
  writeFileSync(file, JSON.stringify({ works: ["Crimson Zorblax"] }));
  utimesSync(file, 1_700_000_000, 1_700_000_000);
  process.env[LISTS_ENV_VAR] = file;
  // The file is rewritten just after its old content is read, before resolve returns.
  const read = fs.readFileSync;
  let pending = true;
  fs.readFileSync = ((path: fs.PathOrFileDescriptor, options?: unknown) => {
    const content = read(path, options as BufferEncoding);
    if (pending && path === file) {
      pending = false;
      writeFileSync(file, JSON.stringify({ works: ["Zorblax Prime Two"] }));
      utimesSync(file, 1_700_000_100, 1_700_000_100);
    }
    return content;
  }) as typeof fs.readFileSync;
  syncBuiltinESMExports();
  try {
    const first = resolve();
    assert.equal(pending, false);
    assert.notEqual(resolve(), first);
  } finally {
    fs.readFileSync = read;
    syncBuiltinESMExports();
  }
  assert.equal(inbound("I loved Zorblax Prime Two."), "I loved Zorblax Prime Two.");
});

test("invalid UTF-8 names the variable, the file and the byte, as Python does", () => {
  const rows = (spec as unknown as { utf8_files: { hex: string; bad_byte: number | null }[] }).utf8_files;
  for (const { hex, bad_byte } of rows) {
    assert.equal(invalidUtf8Offset(Buffer.from(hex, "hex")), bad_byte ?? -1, hex);
  }
  const dir = mkdtempSync(join(tmpdir(), "vicary-lists-"));
  const works = join(dir, "works.txt");
  writeFileSync(works, Buffer.from("efbbbf4372696d736f6e205a6f72626c61780aff0a", "hex"));
  assert.throws(
    () => resolve({ works } as never),
    (error: Error) => error.message === `list works: cannot read word list ${works}: invalid UTF-8 at byte 19`,
  );
  const settings = join(dir, "lists.json");
  writeFileSync(settings, JSON.stringify({ works: "works.txt" }));
  process.env[LISTS_ENV_VAR] = settings;
  assert.throws(() => resolve(), (error: Error) => error.message.startsWith(`${LISTS_ENV_VAR}=${settings}: list works: `) && error.message.endsWith("byte 19"));
  writeFileSync(settings, Buffer.from('{"works": ["\xff"]}', "latin1"));
  assert.throws(
    () => resolve(),
    (error: Error) => error.message === `${LISTS_ENV_VAR}=${settings}: invalid UTF-8 at byte 12`,
  );
});
