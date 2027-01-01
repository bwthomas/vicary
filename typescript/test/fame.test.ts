// The fame dial, `fullNameMinSitelinks` (SCRIBLE-678), against python/tests/test_fame.py
// and ruby/test/fame_test.rb; the shared-case sweep lives in primitives.test.ts.
import assert from "node:assert/strict";
import { test } from "node:test";
import { bandsLoaded, parseFame, resetFameCache } from "../src/fame.js";
import { redact as redactWith } from "../src/redact.js";

const NOBODY = { firstName: "", lastName: "", schoolName: "" };

function redact(text: string, options: { fullNameMinSitelinks?: number } = {}): string {
  return redactWith(text, NOBODY, options);
}

test("the default is the tier as shipped and never opens the asset", () => {
  resetFameCache();
  const text = "Malcolm Gladwell writes about outliers.";
  assert.equal(redact(text), text);
  assert.equal(bandsLoaded(), false);
});

test("a dialled-out full name does not corroborate its surname", () => {
  const text = "Jackie Robinson played well. Robinson stole home that year.";
  assert.equal(redact(text), text);
  assert.ok(!redact(text, { fullNameMinSitelinks: 100 }).includes("Robinson"));
});

test("a truncated or unversioned asset raises", () => {
  assert.throws(() => parseFame("#!fame 1\n#!band 20 2\nmalcolm gladwell\n"));
  assert.throws(() => parseFame("#!band 20 1\nmalcolm gladwell\n"));
  assert.throws(() => parseFame("#!fame 2\n"));
  assert.deepEqual(
    parseFame("#!fame 1\n#!meta {}\n#!band 20 1\nmalcolm gladwell\n#!band 50 0\n"),
    new Map([["malcolm gladwell", 20]]),
  );
});

test("a famous full name in the writer's life masks unless cued", () => {
  const cases: Array<[string, string | null]> = [
    ["Taylor Swift lives two doors down from me.", null],
    ["At the science fair, Taylor Swift beat everyone.", null],
    ["Grandma Rosa Parks turned ninety in May.", null],
    ["The funniest kid I know is Michael Jordan.", null],
    ["Some days Michael Jordan lets me borrow a pencil.", null],
    ["We learned about Rosa Parks in history class.", "Rosa Parks"],
    ["I did my report on Taylor Swift and her albums.", "Taylor Swift"],
    ["Jackie Robinson broke the color line in 1947.", "Jackie Robinson"],
    ["Rosa Parks did not plan to be the story, and that is the point.", "Rosa Parks"],
    ["As Malcolm Gladwell argues, the trend is older than it looks.", "Malcolm Gladwell"],
    ["I read Toni Morrison the way my cousin reads box scores.", "Toni Morrison"],
    ["Michael Jordan is my hero.", "Michael Jordan"],
    // ASAP essays the rule over-fired on: a comedian, a concert, a diary, a paper.
    ["My favorite comedian is Adam Sandler because he is funny.", "Adam Sandler"],
    ["my favorite comedian is adam sandler because he is funny.", "adam sandler"],
    ["Dad, Mom and I were going to see Buddy Guy and it was a long concert.", "Buddy Guy"],
    ["Think where we would be if Anne Frank did not write her diary.", "Anne Frank"],
    // A bare "paper on" is a desk, not an assignment.
    ["At the science fair, I left the paper on the desk and Walt Disney beat everyone.", null],
    // Cued once, kept everywhere in the document.
    ["We got a research paper on Walt Disney. I didn't know Walt Disney died first.",
      "know Walt Disney died"],
  ];
  for (const [text, kept] of cases) {
    const out = redact(text);
    assert.ok(out.includes(kept ?? "{NAME_"), `${text} -> ${out}`);
  }
});

test("a famous name masked once is masked at every mention", () => {
  const name = "Albert Einstein";
  const essay = `The best thinker was ${name}. I like ${name}. Many people admire ${name}.`;
  assert.ok(!redact(essay).includes(name), redact(essay));
  // The first sentence alone never mentions the writer, so it keeps the name.
  assert.ok(redact(`The best thinker was ${name}.`).includes(name));
  // A possessive is the same name, whichever form sits beside the writer.
  for (const split of [
    `My mom likes ${name}’s work. The best thinker was ${name}.`,
    `The best thinker was ${name}'s son. I like ${name}.`,
  ]) assert.ok(!redact(split).includes(name), redact(split));
  assert.ok(!redact(`The best thinker was ${name.toUpperCase()}. I like ${name}.`).includes("EINSTEIN"));
  // Once masked, the full name no longer vouches for its bare surname.
  const parks = "The speaker was Rosa Parks. I like Rosa Parks. The words of Parks matter.";
  assert.ok(!redact(parks).includes("Parks"), redact(parks));
  const cued = `I read a research paper on ${name}. I like ${name}'s hair.`;
  assert.equal(redact(cued), cued);
  // A one-word name matches as typed: "Lincoln's speech" doesn't make the friend public.
  const friend = "My mom drove Lincoln to practice. Lincoln's speech was long.";
  assert.ok(!redact(friend).includes("drove Lincoln"), redact(friend));
});
