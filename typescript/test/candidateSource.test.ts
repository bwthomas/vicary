// A caller's candidate source joins native's candidates and faces every native filter.
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  type Candidate, type CandidateKind, candidatesToMask, joinCandidates,
} from "../src/candidates.js";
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
