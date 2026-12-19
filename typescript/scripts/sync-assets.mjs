// Vendor the shared asset payload into this package.
//
// The asset is the product; the language is the wrapper. `notability.txt.gz` is
// ~2.1 MB of folded Wikidata, Census and SSA evidence with a format number and a
// sha256 manifest, `fame.txt.gz` is the sitelink bands the `fullNameMinSitelinks` dial
// reads, `stop_words_never_capitalised.txt`
// and `stop_words_sometimes_capitalised.txt` are the two halves of the stoplist
// that decide what becomes a name candidate at all, and every front door must load THE SAME BYTES —
// a port with its own gazetteer or its own stoplist is a second detector wearing
// the first one's name.
//
// So this copies rather than rebuilds, from the repository's `asset/`, which is not
// inside any of the three packages. That directory is the build mechanism's output
// and no front door's property; see `asset/README.md`. Vendoring rather than
// fetching at install time is deliberate: "no network, no per-request cost" is the
// product claim, and a build-time fetch puts a fetch back in the story.
//
// The copy is .gitignore'd. It is a build input reproduced from a tracked file,
// and a second tracked copy is a second thing to bump per asset cut — which is
// exactly how two front doors end up shipping different gazetteers.

import { createHash } from "node:crypto";
import {
  copyFileSync,
  existsSync,
  mkdirSync,
  readFileSync,
  readdirSync,
  unlinkSync,
} from "node:fs";
import { basename, dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const packageRoot = resolve(here, "..");
const repoRoot = resolve(packageRoot, "..");
const builtDir = join(repoRoot, "asset", "data");
const lexiconDir = join(repoRoot, "asset", "lexicon");
// Adlib's stand-in pools, vendored from the Python package and checked against
// the sha256 `conformance/adlib.json` records.
const poolDir = join(repoRoot, "python", "src", "vicary", "pools");
const POOLS = "pools";
const target = join(packageRoot, "assets");

const MANIFEST = "MANIFEST.json";

for (const dir of [builtDir, lexiconDir, poolDir]) {
  if (!existsSync(dir)) {
    console.error(
      `no asset source at ${dir}\n` +
        `This script vendors from the monorepo. Outside a checkout there is nothing ` +
        `to vendor from, and a published package should already carry assets/.`,
    );
    process.exit(2);
  }
}

// `[sourceDir, filename]`, mirroring `asset/vicary_build/vendor.py`. Built
// artifacts come from `asset/data/`; authored word lists from `asset/lexicon/`,
// where they are checksummed, rather than from a staged duplicate.
const payload = [
  [builtDir, "notability.txt.gz"],
  [builtDir, "fame.txt.gz"],
  [builtDir, MANIFEST],
  ...readdirSync(lexiconDir)
    .filter((name) => name.endsWith(".txt"))
    .sort()
    .map((name) => [lexiconDir, basename(name)]),
];

mkdirSync(target, { recursive: true });
for (const [dir, name] of payload) {
  copyFileSync(join(dir, name), join(target, name));
}

// Copying is not enough when an asset is RENAMED: the old file stays, and a reader
// that asks for it by name keeps succeeding on bytes nothing rebuilds. Splitting
// `stop_words.txt` in two left every vendored directory carrying all three. The
// manifest check below cannot see it — it compares the manifest against the
// payload, and a file in neither is invisible to both.
mkdirSync(join(target, POOLS), { recursive: true });
const poolNames = readdirSync(poolDir).filter((name) => name.endsWith(".txt")).sort();
for (const name of poolNames) copyFileSync(join(poolDir, name), join(target, POOLS, name));
for (const stale of readdirSync(join(target, POOLS)).sort()) {
  if (!poolNames.includes(stale)) {
    unlinkSync(join(target, POOLS, stale));
    console.error(`pruned stale ${POOLS}/${stale}`);
  }
}
const adlibSpec = JSON.parse(readFileSync(join(repoRoot, "conformance", "adlib.json"), "utf8"));
for (const [pool, entry] of Object.entries(adlibSpec.pools)) {
  const bytes = readFileSync(join(target, POOLS, `${pool}.txt`));
  const digest = createHash("sha256").update(bytes).digest("hex");
  if (digest !== entry.sha256) {
    console.error(`vendored ${POOLS}/${pool}.txt sha256 ${digest} does not match adlib.json ${entry.sha256}`);
    process.exit(1);
  }
  console.error(`vendored ${POOLS}/${pool}.txt (${bytes.length} bytes) — sha256 verified`);
}

const carried = new Set([...payload.map(([, name]) => name), POOLS]);
for (const stale of readdirSync(target).sort()) {
  if (!carried.has(stale)) {
    unlinkSync(join(target, stale));
    console.error(`pruned stale ${stale}`);
  }
}

const described = JSON.parse(readFileSync(join(target, MANIFEST), "utf8")).assets;

// Every manifest entry must have been vendored, and nothing else. Adding an asset
// without updating this list would otherwise ship a package whose manifest
// describes a file it does not carry — which fails at load time for a user, not at
// build time for us.
const vendored = payload.map(([, name]) => name).filter((name) => name !== MANIFEST);
const describedNames = Object.keys(described);
const missing = describedNames.filter((name) => !vendored.includes(name)).sort();
const extra = vendored.filter((name) => !describedNames.includes(name)).sort();
if (missing.length || extra.length) {
  console.error(
    `vendored payload does not match the manifest:\n` +
      `  described but not vendored: ${missing.length ? missing.join(", ") : "none"}\n` +
      `  vendored but not described: ${extra.length ? extra.join(", ") : "none"}`,
  );
  process.exit(1);
}

// Verify what landed, not what was copied. `copyFileSync` returning without
// throwing says the call succeeded; it does not say the bytes on disk are the bytes
// the manifest describes, and a truncated or half-written asset loads as a SMALLER
// gazetteer — which redacts more, looks privacy-safe, and is invisible to every
// test that only checks output was masked. The same argument runs the other way for
// the stoplist: a short read there makes the redactor MORE aggressive.
for (const name of describedNames.sort()) {
  const entry = described[name];
  const bytes = readFileSync(join(target, name));
  const digest = createHash("sha256").update(bytes).digest("hex");

  if (bytes.length !== entry.bytes) {
    console.error(`vendored ${name} is ${bytes.length} bytes, manifest says ${entry.bytes}`);
    process.exit(1);
  }
  if (digest !== entry.sha256) {
    console.error(
      `vendored ${name} sha256 ${digest} does not match manifest ${entry.sha256}`,
    );
    process.exit(1);
  }

  // stderr, not stdout. This runs as `prepack`, and `npm pack --json` writes its
  // manifest to stdout — a confirmation line printed there corrupts the JSON that
  // the release workflow parses to check the tarball carries the asset.
  console.error(`vendored ${name} (${bytes.length} bytes) — sha256 verified`);
}
