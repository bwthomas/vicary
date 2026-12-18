/** The White_Space class is the same in every port (conformance/whitespace.json). */

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { redact } from "../src/redact.js";
import { WS_CLASS, blank, pinSource, rx, split, strip } from "../src/whitespace.js";
import { conformanceDir } from "../src/conformance.js";

const data = JSON.parse(readFileSync(join(conformanceDir(), "whitespace.json"), "utf8")) as {
  white_space: string[];
  not_white_space: string[];
  nbsp_frames: { input: string; expect: string }[];
};
const chr = (u: string): string => String.fromCodePoint(parseInt(u.slice(2), 16));
const members = data.white_space.map(chr);
const others = data.not_white_space.map(chr);

test("every White_Space character is whitespace", () => {
  for (const ch of members) {
    assert.ok(rx("^\\s$").test(ch) && !rx("^\\S$").test(ch), ch.codePointAt(0)!.toString(16));
    assert.equal(strip(`${ch}a${ch}`), "a");
    assert.deepEqual(split(`a${ch}b`), ["a", "b"]);
    assert.ok(blank(ch));
  }
});

test("other characters are not", () => {
  for (const ch of others) {
    assert.ok(!rx("\\s").test(ch) && rx("\\S").test(ch), ch.codePointAt(0)!.toString(16));
    assert.equal(strip(`${ch}a`), `${ch}a`);
    assert.deepEqual(split(`a${ch}b`), [`a${ch}b`]);
    assert.ok(!blank(ch));
  }
});

test("the class is exactly the listed set", () => {
  const re = new RegExp(`^${WS_CLASS}$`);
  const found: string[] = [];
  for (let c = 0; c < 0x10000; c++) if (re.test(String.fromCodePoint(c))) found.push(String.fromCodePoint(c));
  assert.deepEqual(found, members);
});

test("pinSource reads escapes in and out of a class", () => {
  assert.ok(rx("^[\\s,]+$").test(" ,\u0085") && !rx("[\\s]").test("\u001c"));
  assert.ok(rx("^\\\\s$").test("\\s"));
  assert.equal(pinSource("\\d"), "\\d");
});

test("NBSP frames match the other ports", () => {
  const who = { firstName: "", lastName: "", schoolName: "" };
  for (const frame of data.nbsp_frames) {
    assert.equal(redact(frame.input, who, { names: "gazetteer-lowercase" }), frame.expect);
  }
});
