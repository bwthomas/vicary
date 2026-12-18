// A caller's candidate source joins native's candidates and faces every native filter.
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  type Candidate, type CandidateKind, candidatesToMask, joinCandidates,
} from "../src/candidates.js";
import { loadCandidateSource } from "../src/conformance.js";
import { redact } from "../src/redact.js";
import { SourceAllowlist } from "../src/sources.js";

const NOBODY = { firstName: "", lastName: "", schoolName: "" };
const TEXT = "My friend kowalski and Maria Lopez went to the park.";

/** A fixture source: every occurrence of `word`, as `kind`. */
function spans(word: string, kind: CandidateKind = "NAME") {
  return (text: string): Candidate[] => {
    const out: Candidate[] = [];
    for (let at = text.indexOf(word); at >= 0; at = text.indexOf(word, at + 1)) {
      out.push({ text: word, start: at, end: at + word.length, kind });
    }
    return out;
  };
}

test("no source and an empty source redact alike", () => {
  assert.equal(redact(TEXT, NOBODY), redact(TEXT, NOBODY, { candidateSource: () => [] }));
});

test("a contributed span native missed is masked", () => {
  assert.match(redact(TEXT, NOBODY), /kowalski/);
  assert.doesNotMatch(redact(TEXT, NOBODY, { candidateSource: spans("kowalski") }), /kowalski/);
});

test("native wins an overlap", () => {
  assert.equal(redact(TEXT, NOBODY), redact(TEXT, NOBODY, { candidateSource: spans("Lopez went") }));
});

test("a contribution still faces the notability filter", () => {
  const text = "We read about lincoln in class.";
  const candidateSource = spans("lincoln");
  assert.equal(candidatesToMask(text, { candidateSource }).length, 1);
  assert.equal(candidatesToMask(text, {
    candidateSource, notable: (n) => n.toLowerCase() === "lincoln",
  }).length, 0);
});

test("a contribution carries its kind", () => {
  const masked = redact("We drove to springfield on Sunday.", NOBODY,
    { candidateSource: spans("springfield", "LOCATION") });
  assert.match(masked, /\{LOCATION/);
  assert.doesNotMatch(masked, /springfield/);
});

test("joined candidates order by start and drop overlapping contributions", () => {
  const c = (text: string, start: number, end: number): Candidate =>
    ({ text, start, end, kind: "NAME" });
  const joined = joinCandidates("ab cd ef", [c("cd", 3, 5)],
    [c("ef", 6, 8), c("d e", 4, 7), c("ab", 0, 2), c("b", 1, 2)]);
  assert.deepEqual(joined.map((j) => j.text), ["ab", "cd", "ef"]);
});

test("a span that does not hold its text throws", () => {
  const bad: Candidate[] = [
    { text: "zz", start: 0, end: 2, kind: "NAME" },
    { text: "ab", start: -1, end: 1, kind: "NAME" },
    { text: "", start: 2, end: 2, kind: "NAME" },
    { text: "ab", start: 7, end: 99, kind: "NAME" },
  ];
  for (const b of bad) assert.throws(() => joinCandidates("ab cd ef", [], [b]), RangeError);
});

const masked = (text: string, options: Parameters<typeof candidatesToMask>[1] = {}) =>
  candidatesToMask(text, options).map((c) => c.text);

test("a contribution faces the keep list", () => {
  assert.ok(masked(TEXT, { candidateSource: spans("kowalski") }).includes("kowalski"));
  assert.ok(!masked(TEXT, { candidateSource: spans("kowalski"), keep: new Set(["Kowalski"]) })
    .includes("kowalski"));
});

test("a contribution faces the assignment sources", () => {
  const text = "We read what kowalski wrote about the farm.";
  const sources = new SourceAllowlist(["Kowalski wrote about the farm in 1931."]);
  assert.deepEqual(masked(text, { candidateSource: spans("kowalski") }), ["kowalski"]);
  assert.deepEqual(masked(text, { candidateSource: spans("kowalski"), sources }), []);
});

test("a native span the keep list drops does not block an overlapping contribution", () => {
  // "Maria Lopez" is kept, so it no longer stands between "Lopez went" and the mask.
  const keep = new Set(["Maria Lopez"]);
  assert.deepEqual(masked(TEXT, { keep }), []);
  assert.deepEqual(masked(TEXT, { candidateSource: spans("Lopez went"), keep }), ["Lopez went"]);
});

test("a native span skip kinds drops does not block an overlapping contribution", () => {
  const out = candidatesToMask(TEXT, { candidateSource: spans("Lopez went", "LOCATION"), skipKinds: new Set(["NAME"]) });
  assert.deepEqual(out.map((c) => [c.text, c.kind]), [["Lopez went", "LOCATION"]]);
});

const mariaLopez = (name: string) => name === "Maria Lopez";

test("a native span notability keeps absorbs a contribution inside it", () => {
  // A source that splits a kept name must not mask the fragment.
  assert.deepEqual(masked(TEXT, { notable: mariaLopez }), []);
  assert.deepEqual(masked(TEXT, { notable: mariaLopez, candidateSource: spans("Maria") }), []);
  assert.deepEqual(masked(TEXT, { notable: mariaLopez, candidateSource: spans("Maria Lopez") }), []);
});

test("a native span the keep list keeps absorbs a contribution inside it", () => {
  assert.deepEqual(masked(TEXT, { keep: new Set(["Maria Lopez"]), candidateSource: spans("Lopez") }), []);
});

test("a native span the document sources keep absorbs a contribution inside it", () => {
  const sources = new SourceAllowlist(["Maria Lopez wrote about the park in 1931."]);
  assert.deepEqual(masked(TEXT, { sources, candidateSource: spans("Maria") }), []);
});

test("a contribution reaching past a kept native span still masks", () => {
  assert.deepEqual(masked(TEXT, { notable: mariaLopez, candidateSource: spans("Lopez went") }), ["Lopez went"]);
});

test("a native span skip kinds drops absorbs nothing", () => {
  // With organisations off, a name inside one still masks.
  const text = "My aunt runs Dana Okafor Industries in town.";
  assert.deepEqual(masked(text), ["Dana Okafor Industries"]);
  assert.deepEqual(masked(text, { candidateSource: spans("Dana Okafor"), skipKinds: new Set(["ORGANIZATION"]) }),
    ["Dana Okafor"]);
});

const LANDMARK = "We hiked through Okafor Park last summer.";
const OCONNOR = "We read Flannery O'Connor in class. O'Connor wrote about faith.";
const flanneryOConnor = (name: string) => name === "Flannery O'Connor";

test("a native span the landmark table keeps absorbs a contribution inside it", () => {
  assert.deepEqual(masked(LANDMARK), []);
  assert.deepEqual(masked(LANDMARK, { candidateSource: spans("Okafor") }), []);
});

test("a contribution reaching past a kept landmark still masks", () => {
  assert.deepEqual(masked(LANDMARK, { candidateSource: spans("Okafor Park last") }), ["Okafor Park last"]);
});

test("a native span surname corroboration keeps absorbs a contribution inside it", () => {
  // A tokenizer that splits "O'Connor" must not mask "Connor" where corroboration kept it.
  assert.deepEqual(masked(OCONNOR, { notable: flanneryOConnor, corroborate: false }), ["O'Connor"]);
  assert.deepEqual(masked(OCONNOR, { notable: flanneryOConnor }), []);
  assert.deepEqual(masked(OCONNOR, { notable: flanneryOConnor, candidateSource: spans("Connor") }), []);
});

test("a contribution reaching past a corroborated surname still masks", () => {
  assert.deepEqual(masked(OCONNOR, { notable: flanneryOConnor, candidateSource: spans("Connor wrote") }),
    ["Connor wrote"]);
});

test("a contribution equal to a masked native span loses to it", () => {
  // Equal by value, different kind: native's NAME must survive, not the contribution.
  assert.deepEqual(candidatesToMask(TEXT, { candidateSource: spans("Maria Lopez", "ORGANIZATION") }),
    candidatesToMask(TEXT));
});

test("a contribution faces skip kinds", () => {
  assert.deepEqual(masked(TEXT, { candidateSource: spans("kowalski"), skipKinds: new Set(["NAME"]) }), []);
});

/** A contributed notable full name, then each later bare surname. */
function robinsons(text: string): Candidate[] {
  const full = text.indexOf("jackie robinson");
  const out: Candidate[] = [{ text: "jackie robinson", start: full, end: full + 15, kind: "NAME" }];
  for (let at = text.indexOf("robinson", full + 15); at >= 0; at = text.indexOf("robinson", at + 1)) {
    out.push({ text: "robinson", start: at, end: at + 8, kind: "NAME" });
  }
  return out;
}
const notable = (n: string) => n.toLowerCase() === "jackie robinson";

test("a contributed notable name corroborates its bare surname", () => {
  const text = "We studied jackie robinson. Later robinson retired from baseball.";
  assert.ok(!masked(text, { candidateSource: robinsons, notable }).includes("robinson"));
});

test("a corroborated contribution still faces the relation refusal", () => {
  const text = "We studied jackie robinson. My neighbour robinson came over.";
  assert.deepEqual(masked(text, { candidateSource: robinsons, notable }), ["robinson"]);
  assert.deepEqual(masked(text, { candidateSource: robinsons, notable, relationRefusal: false }), []);
});

test("a kind no category governs throws", () => {
  for (const kind of ["PERSON", "ID", "name"]) {
    const bad = { text: "kowalski", start: 10, end: 18, kind } as unknown as Candidate;
    assert.throws(() => joinCandidates(TEXT, [], [bad]), RangeError);
  }
});

test("offsets are UTF-16 code units, so an astral character before a name counts twice", () => {
  const text = "🎉🎉 My friend kowalski came over.";
  assert.equal(text.indexOf("kowalski"), 15); // 13 code points in Python
  assert.doesNotMatch(redact(text, NOBODY, { candidateSource: spans("kowalski") }), /kowalski/);
});

test("a bad span names its source", () => {
  function kowalskiSource(): Candidate[] {
    return [{ text: "kowalski", start: 11, end: 19, kind: "NAME" }];
  }
  assert.throws(() => redact(TEXT, NOBODY, { candidateSource: kowalskiSource }),
    { name: "RangeError", message: /^candidate source kowalskiSource span .* does not match the text$/ });
});

test("a source of the wrong shape throws a TypeError naming it", () => {
  const shapes: unknown[] = [null, 42, [null], ["kowalski"], [{ text: "kowalski" }]];
  for (const shape of shapes) {
    const brokenSource = (() => shape) as unknown as (t: string) => Candidate[];
    assert.throws(() => redact(TEXT, NOBODY, { candidateSource: brokenSource }),
      { name: "TypeError", message: /^candidate source brokenSource (returned|yielded) / });
  }
});

test("the widest contribution wins whatever order the source returns", () => {
  const narrow: Candidate = { text: "b", start: 1, end: 2, kind: "NAME" };
  const wide: Candidate = { text: "ab", start: 0, end: 2, kind: "NAME" };
  for (const contributed of [[narrow, wide], [wide, narrow]]) {
    assert.deepEqual(joinCandidates("ab cd ef", [], contributed).map((j) => j.text), ["ab"]);
  }
});

test("nothing added returns found as given", () => {
  const found: Candidate[] = [
    { text: "cd", start: 3, end: 5, kind: "NAME" },
    { text: "ab", start: 0, end: 2, kind: "NAME" },
  ];
  assert.deepEqual(joinCandidates("ab cd ef", found, []), found);
  assert.deepEqual(joinCandidates("ab cd ef", found, [{ text: "c", start: 3, end: 4, kind: "NAME" }]), found);
});

test("the bounds check refuses a span whose slice still matches", () => {
  for (const b of [{ text: "f", start: -1, end: 8 }, { text: "ef", start: 6, end: 99 }]) {
    assert.equal("ab cd ef".slice(b.start, b.end), b.text);
    assert.throws(() => joinCandidates("ab cd ef", [], [{ ...b, kind: "NAME" }]),
      { name: "RangeError", message: /does not match the text/ });
  }
});

test("the shared candidate-source cases match the reference byte for byte", () => {
  const spec = loadCandidateSource();
  assert.ok(spec.cases.length >= 10, `candidate_source.json shrank to ${spec.cases.length}`);
  for (const c of spec.cases) {
    const parts = c.contribute.map((w) => spans(w.word, w.kind as CandidateKind));
    const source = (t: string) => parts.flatMap((part) => part(t));
    const options = {
      candidateSource: source,
      ...(c.options?.keep === undefined ? {} : { keep: new Set(c.options.keep) }),
      ...(c.options?.categories === undefined ? {} : { categories: c.options.categories }),
    };
    assert.equal(redact(c.text, spec.identity, options), c.masked, c.case_id);
  }
});
