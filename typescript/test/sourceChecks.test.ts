/** Pins on the source checks that a mutant could otherwise slip past: the relation word, sentence heads, list refusals and linearity. */

import assert from "node:assert/strict";
import { test } from "node:test";

import { isACommonLowerCaseWord, namesSomeoneTheWriterKnows } from "../src/candidates.js";
import { DocumentSources, SourceAllowlist } from "../src/sources.js";

const keeps = (sources: string[], text: string, terms: string[]): boolean => {
  const settings = { setting: { terms, cue: "context" as const } };
  return new DocumentSources(
    new SourceAllowlist(sources, "strict", ["setting"], settings), text, namesSomeoneTheWriterKnows, isACommonLowerCaseWord,
  ).keeps("Thor");
};

test("a multi-word term is judged by its last word", () => {
  assert.equal(keeps(["Thor rode the truck."], "Thor rode our fire truck.", ["fire truck"]), true);
  assert.equal(keeps(["Thor rode the bus."], "Thor rode our fire truck.", ["fire truck"]), false);
});

test("a sentence mark ends the sentence before the name", () => {
  for (const mark of [".", "!", "?", "\n"]) {
    assert.equal(keeps(["Thor won."], `We ate pizza${mark} Thor won.`, ["pizza"]), true, JSON.stringify(mark));
  }
  assert.equal(keeps(["Thor won."], "We ate pizza, Thor won.", ["pizza"]), false);
});

test("a writer action that is malformed is refused, and a gap between two words is accepted", () => {
  const build = (action: unknown) => () => new SourceAllowlist(
    ["Thor won."], "strict", ["setting"], { interaction: { writer_actions: [action as string] } },
  );
  for (const action of ["went  with", " went", "… went", "went …", "went … … with", 5]) {
    assert.throws(build(action), Error, JSON.stringify(action));
  }
  build("went … with")();
});

const seconds = (sentences: number): number => {
  const allowlist = new SourceAllowlist(["Thor won."], "strict", ["setting"]);
  const text = Array(sentences).fill("Thor won it.").join(" ");
  let best = Infinity;
  for (let run = 0; run < 2; run++) {
    const start = performance.now();
    new DocumentSources(allowlist, text, namesSomeoneTheWriterKnows, isACommonLowerCaseWord).keeps("Thor");
    best = Math.min(best, (performance.now() - start) / 1000);
  }
  return best;
};

test("finding each sentence stays linear in the essay", () => {
  // Four times the essay costs about four times as long; a scan back from every mention costs sixteen.
  assert.ok(seconds(32_000) < 10 * seconds(8_000) + 0.05);
});
