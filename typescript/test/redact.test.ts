/**
 * The detection-level dial, and what each level actually wires in.
 *
 * The conformance suite scores exactly one arm — `local-gazetteer-lowercase` —
 * so nothing there distinguishes the other two levels from it, or from each
 * other. A level that silently resolved to the wrong bundle would leave every
 * frame matching and every log line reporting spans while the deployment found a
 * different set of names than it was configured to.
 */

import assert from "node:assert/strict";
import { test } from "node:test";

import {
  DEFAULT_NAME_DETECTION,
  NAMES_GAZETTEER,
  NAMES_IDENTITY,
  NAMES_LOWERCASE,
  gazetteerOracles,
  nameDetection,
  BATCH_SEPARATOR,
  redact,
  redactBatchWithReport,
  redactWithReport,
  restore,
  splitJoinedRestoreMap,
} from "../src/redact.js";
import { SourceAllowlist } from "../src/sources.js";

const NO_IDENTITY = { firstName: "", lastName: "", schoolName: "" };

const IDENTITY = {
  firstName: "Marguerite",
  lastName: "Delacroix-Whitfield",
  schoolName: "Westfield High School",
};

// ---------------------------------------------------------------------------
// Resolving the level
// ---------------------------------------------------------------------------

test("each level's own name resolves to it", () => {
  assert.equal(nameDetection(NAMES_IDENTITY), NAMES_IDENTITY);
  assert.equal(nameDetection(NAMES_GAZETTEER), NAMES_GAZETTEER);
  assert.equal(nameDetection(NAMES_LOWERCASE), NAMES_LOWERCASE);
});

test("the aliases a host is likely to write resolve", () => {
  // A host configuring this from an env file writes "true", not
  // "gazetteer-lowercase". Matching the reference's alias sets rather than
  // demanding the canonical spelling.
  for (const alias of ["off", "none", "0", "false", "no"]) {
    assert.equal(nameDetection(alias), NAMES_IDENTITY, alias);
  }
  for (const alias of ["on", "1", "true", "yes", "names"]) {
    assert.equal(nameDetection(alias), NAMES_GAZETTEER, alias);
  }
  for (const alias of ["lowercase", "full", "max", "gazetteer_lowercase"]) {
    assert.equal(nameDetection(alias), NAMES_LOWERCASE, alias);
  }
  assert.equal(nameDetection("  GaZeTTeer  "), NAMES_GAZETTEER);
});

test("an unrecognized value falls to the default, not to identity", () => {
  // The opposite of the redaction-mode dial's fail-safe, and deliberately so.
  // There, a typo makes the host behave as it did before redaction existed — a
  // recoverable non-event. Here, dropping silently to `identity` would leave
  // redaction ON and reporting spans while finding none of the names a reader
  // would call PII: a failure that looks exactly like success from every log
  // line and every metric.
  assert.equal(nameDetection("gazeteer"), DEFAULT_NAME_DETECTION); // one 't'
  assert.equal(nameDetection("yes please"), DEFAULT_NAME_DETECTION);
  assert.equal(DEFAULT_NAME_DETECTION, NAMES_LOWERCASE);
});

test("an empty value is not a request for identity-only", () => {
  // "" is unset, not "off" — it has to reach the default. The alias set contains
  // several falsy-looking strings, so this is one guard away from inverting.
  assert.equal(nameDetection(""), DEFAULT_NAME_DETECTION);
  assert.equal(nameDetection("   "), DEFAULT_NAME_DETECTION);
});

// ---------------------------------------------------------------------------
// What a level wires in
// ---------------------------------------------------------------------------

test("the identity level loads no gazetteer and generates nothing", () => {
  const oracles = gazetteerOracles(NAMES_IDENTITY);
  assert.equal(oracles.candidates, false);
  assert.deepEqual(Object.keys(oracles), ["candidates"]);
});

test("generation and the oracle are one decision, not two", () => {
  // Generation alone masks every public figure a student writes about; the
  // oracle alone has nothing to judge. Neither level may supply half.
  for (const level of [NAMES_GAZETTEER, NAMES_LOWERCASE]) {
    const oracles = gazetteerOracles(level);
    assert.equal(oracles.candidates, true, level);
    assert.ok(oracles.notable !== undefined, level);
    assert.ok(oracles.notabilityTier !== undefined, level);
    assert.ok(oracles.title !== undefined, level);
    assert.ok(oracles.titlePrefix !== undefined, level);
  }
});

test("the lowercase route is the only difference between the two levels", () => {
  const gazetteer = gazetteerOracles(NAMES_GAZETTEER);
  const lowercase = gazetteerOracles(NAMES_LOWERCASE);
  assert.equal(gazetteer.givenName, undefined);
  assert.ok(lowercase.givenName !== undefined);
  // The corroboration floor travels WITH the route rather than separately: it
  // is read only by a rule that is itself gated on `givenName`, so wiring it at
  // the bare level would be a dial that looks set and does nothing.
  assert.equal(gazetteer.givenNameCorroboration, undefined);
  assert.ok(lowercase.givenNameCorroboration !== undefined);
  // The settlement oracle is wired at BOTH, unlike `givenName`: it decides a
  // placeholder's TYPE, not a verdict, so it has nothing to do with which
  // candidate routes are on.
  assert.equal(gazetteer.settlement, lowercase.settlement);
  assert.deepEqual(
    Object.keys(lowercase).filter((k) => !(k in gazetteer)),
    ["givenName", "givenNameCorroboration"],
  );
});

// ---------------------------------------------------------------------------
// The levels, end to end
// ---------------------------------------------------------------------------

test("only the lowercase level reaches a student who writes without capitals", () => {
  // The arm's whole reason to exist. Capitalisation is the primary signal, so a
  // composition typed in lowercase is invisible to the level below.
  const text = "then terrence okonkwo showed up and everything changed for me.";
  assert.equal(redact(text, IDENTITY, { names: NAMES_IDENTITY }), text);
  assert.equal(redact(text, IDENTITY, { names: NAMES_GAZETTEER }), text);
  assert.equal(
    redact(text, IDENTITY, { names: NAMES_LOWERCASE }),
    "then {NAME_1} showed up and everything changed for me.",
  );
});

test("the identity level still masks every structured entity", () => {
  // Turning name detection off is not turning redaction off. A caller who picks
  // `identity` for its precision still gets the syntax, which is the half regex
  // scored 100% on.
  assert.equal(
    redact("Call me at 555-123-4567 or rosa@example.org.", IDENTITY, {
      names: NAMES_IDENTITY,
    }),
    "Call me at {PHONE_1} or {EMAIL_1}.",
  );
});

test("a keep from the assignment prompt survives the detector", () => {
  // The prompt_context leg: exact, free, zero false positives. Left EMPTY when
  // the golden was generated, so no frame exercises it — this is the only thing
  // that does.
  const text = "I wrote about Ngozi Adeyemi for class last spring.";
  assert.match(redact(text, IDENTITY), /\{NAME_1\}/);
  assert.equal(redact(text, IDENTITY, { keep: new Set(["Ngozi Adeyemi"]) }), text);
});

// ---------------------------------------------------------------------------
// Numbering, across both passes
// ---------------------------------------------------------------------------

test("one minter serves both passes, so indices never collide", () => {
  // The defect numbering exists to remove: two minters would restart each
  // counter and hand {NAME_1} to the student and to a classmate both.
  const report = redactWithReport(
    "Marguerite Delacroix-Whitfield and Terrence Okonkwo both stayed after class.",
    IDENTITY,
  );
  assert.equal(report.text, "{NAME_1} and {NAME_2} both stayed after class.");
  assert.equal(report.nMasked, 2);
  assert.deepEqual([...report.restoreMap.entries()], [
    ["{NAME_1}", "Marguerite Delacroix-Whitfield"],
    ["{NAME_2}", "Terrence Okonkwo"],
  ]);
});

test("the unnumbered arm reproduces the older output, and is not restorable", () => {
  // Kept measurable rather than deleted, and this is the measurement: two people
  // collapse to one token, so no map keyed on it can put either back. Unnumbered
  // output round-tripped 36% of injected essays.
  const text = "Marguerite Delacroix-Whitfield and Terrence Okonkwo stayed.";
  const report = redactWithReport(text, IDENTITY, { numberPlaceholders: false });
  assert.equal(report.text, "{NAME} and {NAME} stayed.");
  assert.notEqual(restore(report.text, report.restoreMap), text);
});

test("empty text is returned unchanged with an empty report", () => {
  const report = redactWithReport("", IDENTITY);
  assert.equal(report.text, "");
  assert.equal(report.nMasked, 0);
  assert.equal(report.restoreMap.size, 0);
});

// ---------------------------------------------------------------------------
// The batched pass. Counterpart of `ruby/test/redact_test.rb`, case for case,
// and of the Python reference's `redact_outbound_batch`, whose contract
// `scripts/redaction-parity.mjs` diffs these bytes against.
// ---------------------------------------------------------------------------

test("the batch numbers across fields rather than within them", () => {
  // The property the joined pass exists for: one entity, one placeholder, in
  // every field it appears in. Per-field passes would restart the counter and
  // hand `{NAME_1}` to two different people.
  const texts = ["Terrence and Samantha both helped.", "Ask Terrence again."];
  const r = redactBatchWithReport(texts, IDENTITY);

  assert.equal(r.batched, true);
  assert.equal(r.nMasked, 3);
  assert.equal(r.texts[0], "{NAME_1} and {NAME_2} both helped.");
  assert.equal(r.texts[1], "Ask {NAME_1} again.");
  assert.equal(r.restoreMaps[0]!.get("{NAME_1}"), "Terrence");
  assert.equal(
    r.restoreMaps[1]!.get("{NAME_1}"),
    "Terrence",
    "the same person must carry the same placeholder in both fields",
  );
});

test("the batch returns one map per field, positionally", () => {
  const texts = ["Terrence helped.", "", "Nothing to mask here."];
  const r = redactBatchWithReport(texts, IDENTITY);

  assert.equal(r.restoreMaps.length, texts.length);
  assert.equal(r.texts[1], "");
  assert.equal(r.restoreMaps[1]!.size, 0, "an empty field gets an empty map, not a missing one");
  assert.equal(r.restoreMaps[2]!.size, 0, "a field nothing was masked in gets an empty map");
});

test("a batch of one non-empty field still reports its map", () => {
  const r = redactBatchWithReport(["", "Terrence helped."], IDENTITY);

  assert.equal(r.batched, true);
  assert.equal(r.nMasked, 1);
  assert.equal(r.texts[1], "{NAME_1} helped.");
  assert.equal(r.restoreMaps[1]!.get("{NAME_1}"), "Terrence");
  assert.equal(r.restoreMaps[0]!.size, 0);
});

test("a batch of nothing is not an error", () => {
  const empty = redactBatchWithReport([], IDENTITY);
  assert.deepEqual(empty.texts, []);
  assert.equal(empty.nMasked, 0);
  assert.deepEqual(empty.restoreMaps, []);
  assert.equal(empty.batched, true);

  const blanks = redactBatchWithReport(["", ""], IDENTITY);
  assert.deepEqual(blanks.texts, ["", ""]);
  assert.equal(blanks.nMasked, 0);
  assert.equal(blanks.restoreMaps.length, 2);
  assert.equal(blanks.batched, true);
});

test("the batch falls back per field when the separator is in the text", () => {
  // A field carrying the separator splits into more parts than went in. The
  // answer is per-field passes and `batched === false` — never a mis-aligned
  // list, because one field's suggestion pasted into another's is worse than a
  // slower call. Cross-field numbering does not survive it, which is the reason
  // the flag is returned rather than swallowed.
  const texts = [`Terrence helped${BATCH_SEPARATOR}and left.`, "Samantha too."];
  const r = redactBatchWithReport(texts, IDENTITY);

  assert.equal(r.batched, false, "the round trip did not hold, so the caller has to be told");
  assert.equal(r.nMasked, 2);
  assert.ok(r.texts[0]!.includes("{NAME_1}"));
  assert.equal(r.restoreMaps[0]!.get("{NAME_1}"), "Terrence");
  assert.equal(
    r.restoreMaps[1]!.get("{NAME_1}"),
    "Samantha",
    "per-field numbering on the fallback path, as documented",
  );
});

test("splitting a joined map reads occurrence and not order", () => {
  const map = new Map([
    ["{NAME_1}", "Terrence"],
    ["{NAME_2}", "Samantha"],
  ]);
  const split = splitJoinedRestoreMap(map, ["{NAME_2} first.", "{NAME_1} second.", "neither."]);

  assert.deepEqual([...split[0]!], [["{NAME_2}", "Samantha"]]);
  assert.deepEqual([...split[1]!], [["{NAME_1}", "Terrence"]]);
  assert.equal(split[2]!.size, 0);
});

test("the batch's masked bytes equal one pass over the joined document", () => {
  // The batch must be the joined pass and nothing else: any extra
  // normalisation here would be a second detector nobody is measuring.
  const texts = ["Terrence and Samantha both helped.", "Ask Terrence again."];
  const r = redactBatchWithReport(texts, IDENTITY);

  assert.equal(
    r.texts.join(BATCH_SEPARATOR),
    redact(texts.join(BATCH_SEPARATOR), IDENTITY),
  );
});

test("a front-only source name keeps beside its full name, unless a peer word sits with it", () => {
  const sources = ["Describe the mood the author creates in the memoir.",
    "Narciso Rodriguez, from Home: The Blueprints of Our Lives"];
  const kept = "Narciso Rodriguez wrote a memoir. Narciso shows his home was warm.";
  assert.equal(redact(kept, IDENTITY, { sources }), kept);
  assert.ok(!redact("Narciso shows his home was warm.", IDENTITY, { sources }).includes("Narciso"));
  for (const peer of ["Narciso told me we should be besties!", "Narciso is my best friend."]) {
    const essay = `Narciso Rodriguez wrote a memoir. ${peer}`;
    assert.ok(!redact(essay, IDENTITY, { sources }).endsWith(peer), peer);
  }
});

test("the assignment's sources keep their names, unless the essay ties one to the writer", () => {
  const sources = ["The Story of Thor tells how Thor lost his hammer."];
  const essay = "Thor carried a hammer. Yesterday Thor and I walked home.";
  assert.ok(!redact("Thor carried a hammer.", IDENTITY).includes("Thor"));
  assert.ok(redact("Thor carried a hammer.", IDENTITY, { sources }).includes("Thor"));
  assert.ok(!redact(essay, IDENTITY, { sources }).includes("Thor"));
  assert.ok(redact(essay, IDENTITY, { sources, sourceRule: "every" }).includes("Thor"));
  const built = new SourceAllowlist(sources, "every");
  assert.equal(redact(essay, IDENTITY, { sources: built }), redact(essay, IDENTITY, { sources, sourceRule: "every" }));
  assert.throws(() => redact(essay, IDENTITY, { sources, sourceRule: "loose" as never }), RangeError);
});

test("the optional source associations are off by default, and refuse what they cannot read", () => {
  const sources = ["The Story of Thor tells how Thor lost his hammer."];
  const lent = "I lent my calculator to Thor before the test.";
  assert.ok(redact(lent, IDENTITY, { sources }).includes("Thor"));
  assert.ok(!redact(lent, IDENTITY, { sources, sourceAssociations: ["social"] }).includes("Thor"));
  assert.ok(!redact(lent, IDENTITY, { sources, sourceAssociations: ["setting"] }).includes("Thor"));
  assert.ok(redact("Thor lost his hammer again.", IDENTITY, { sources, sourceAssociations: ["setting"] }).includes("Thor"));
  assert.throws(() => redact(lent, IDENTITY, { sources, sourceAssociations: ["loose" as never] }), RangeError);
  assert.throws(() => redact(lent, IDENTITY, { sources, sourceAssociations: "social" as never }), TypeError);
  assert.throws(() => redact(lent, IDENTITY, { sources, sourceRule: "every", sourceAssociations: ["social"] }), RangeError);
  const pal = "My sidekick Thor came.";
  assert.ok(redact(pal, IDENTITY, { sources, sourceAssociations: ["social"] }).includes("Thor"));
  assert.ok(!redact(pal, IDENTITY, {
    sources, sourceAssociations: ["social"], sourceAssociationSettings: { social: { terms: ["sidekick"] } },
  }).includes("Thor"));
  for (const [settings, error] of [
    [["social"], TypeError], [{ socials: { terms: ["pal"] } }, RangeError],
    [{ social: { terms: "pal" } }, TypeError], [{ social: { terms: ["Pal"] } }, RangeError],
    [{ social: { terms: [] } }, RangeError], [{ social: { proximity: 0 } }, RangeError],
  ] as const) {
    assert.throws(() => redact(pal, IDENTITY, { sources, sourceAssociationSettings: settings as never }), error);
  }
});

test("the caller sets how near a genre word must be", () => {
  const text = "We read a novel in class last week and then Thor walked home with us.";
  assert.ok(!redact(text, IDENTITY).includes("Thor"));
  assert.ok(redact(text, IDENTITY, { literaryCueWindow: null }).includes("Thor"));
  // "Thor and I" is the writer's own first-person tie, which outweighs the
  // literary keep whatever the window is.
  const tied = "We read a novel in class last week and then Thor and I walked home.";
  assert.ok(!redact(tied, IDENTITY, { literaryCueWindow: null }).includes("Thor"));
  const near = "The god Thor carried a hammer.";
  assert.ok(redact(near, IDENTITY).includes("Thor"));
  assert.ok(!redact(near, IDENTITY, { literaryCueWindow: 0 }).includes("Thor"));
});

test("a corroborated surname keeps no uncued literary name", () => {
  // "Abraham Lincoln" corroborates bare "Lincoln"; that must not keep a bare "Thor" no cue vouches for.
  const text = "Abraham Lincoln gave a speech, and Lincoln won. Then Thor walked home.";
  const masked = redact(text, IDENTITY);
  assert.ok(masked.includes("and Lincoln won"), masked);
  assert.ok(!masked.includes("Thor"), masked);
  assert.ok(redact(text.replace("Then", "The myth says"), IDENTITY).includes("Thor"));
});

// ---------------------------------------------------------------------------
// D4 (0.4.0): collect structured spans, then names on the rendered text
// ---------------------------------------------------------------------------

test("a candidate inside another is masked whole, not spliced twice", () => {
  // Generation emits "TEENAGE GIRL" and "AGE" inside it. Sequential splicing
  // wrote the second over the first's placeholder.
  const text =
    "SOME BOOKS TALK ABOUT THE REAL DEAL. LIKE HOW TEENAGE GIRL BEING A " +
    "MOTHER AT A YOUNG AGE IS HARD.";
  const report = redactWithReport(text, NO_IDENTITY);
  assert.ok(!report.text.includes("TEEN"), report.text);
  assert.ok(!/\}[A-Z_0-9]*\}|\w\{|\}\w/.test(report.text), report.text);
  assert.equal(restore(report.text, report.restoreMap), text);
});

test("a URL is not evidence for a name in the prose", () => {
  // Read raw, the capitalised "Google" inside the URL corroborates the
  // sentence-initial one; names read the text with the URL already replaced.
  const text =
    "Do you ever have a question? www.Google.com has the answer! It finds " +
    "videos, pictures, translators, etc. Google is not the only search engine.";
  const out = redactWithReport(text, NO_IDENTITY).text;
  assert.ok(out.includes("{URL_1}"), out);
  assert.ok(out.includes("etc. Google is"), out);
});

test("overlapping structured spans go to the earlier pass", () => {
  // The email's local part is also a name; EMAIL is listed first and wins.
  const report = redactWithReport("Write to maya.lopez@example.com or Maya Lopez.", {
    schoolName: "",
    firstName: "Maya",
    lastName: "Lopez",
  });
  assert.equal(report.text, "Write to {EMAIL_1} or {NAME_1}.");
  assert.deepEqual([...report.restoreMap.entries()], [
    ["{EMAIL_1}", "maya.lopez@example.com"],
    ["{NAME_1}", "Maya Lopez"],
  ]);
});

// Every word class was `[A-Za-z]`, so "Dueñas" became "{NAME_1}ñas".
test("an accented name is masked whole, not cut at the accent", () => {
  for (const [text, masked] of [
    ["María José Dueñas came.", "{NAME_1} came."],
    ["Inés Orta came.", "{NAME_1} came."],
    ["My sister Úrsula Galván is in college.", "My sister {NAME_1} is in college."],
  ] as const) {
    assert.equal(redact(text, IDENTITY, { names: NAMES_GAZETTEER }), masked, text);
  }
});

test("mask unless vouched: an unvouched sentence-initial subject of a person verb is masked", () => {
  const run = (t: string) => redact(t, NO_IDENTITY, { names: "gazetteer-lowercase" });
  for (const [text, name] of [
    ['We went home. Horus said, "I will go."', "Horus"],
    ["Zorvath always finishes the draft early.", "Zorvath"],
    ["Don said hello.", "Don"],
  ] as const) {
    assert.ok(!run(text).includes(name), text);
  }
  // Vouched for, ordinary, or written lower case elsewhere: kept.
  for (const [text, kept] of [
    ["Laughter played a big role in the story.", "Laughter"],
    ["Will said no.", "Will"],
    ["Gatsby walked to the dock in The Great Gatsby.", "Gatsby"],
    ["Frodo said hi. He liked frodo a lot.", "Frodo"],
  ] as const) {
    assert.ok(run(text).includes(kept), text);
  }
});

test("a literary cue's distance is counted in the writer's words", () => {
  const o = { names: "gazetteer-lowercase" } as const;
  const own = { firstName: "Marguerite", lastName: "Delacroix-Whitfield", schoolName: "" };
  assert.equal(redact("The myth of Marguerite Delacroix-Whitfield and Loki.", own, o),
    "The myth of {NAME_1} and {NAME_2}.");
  assert.equal(redact("The myth said call 555 867 5309 or Thor.", NO_IDENTITY, o),
    "The myth said call {PHONE_1} or Thor.");
  // Inside the name pass the text was already the writer's.
  assert.ok(!redact("The myth said Terrence Okonkwo and Loki left.", NO_IDENTITY, o).includes("Loki"));
  assert.ok(redact("The myth of Terrence and Thor.", NO_IDENTITY, o).includes("Thor"));
});

// The sixth draw's place, maiden-name and peer frames, as the Python suite pins them (STUDENT_ID numbering aside).
test("the sixth draw's place, maiden and peer frames", () => {
  const run = (t: string) => redact(t, NO_IDENTITY, { names: "gazetteer-lowercase" });
  for (const [text, expected] of [
    ["Where was I born? Tulsa! It was hot.", "Where was I born? {LOCATION_1}! It was hot."],
    ["Where was I born? A hospital! It was hot.", "Where was I born? A hospital! It was hot."],
    ["My mom had me in Tulsa during a storm.", "My mom had me in {LOCATION_1} during a storm."],
    ["My mom had me in the car.", "My mom had me in the car."],
    ["I was a baby in Tulsa when we moved.", "I was a baby in {LOCATION_1} when we moved."],
    ["I was a baby in the photo.", "I was a baby in the photo."],
    ["Tulsa, Oklahoma is where my life started.", "{LOCATION_1}, Oklahoma is where my life started."],
    ["i really miss tulsa where i was born.", "i really miss {LOCATION_1} where i was born."],
    ["my mom's last name used to be fennimore.", "my mom's last name used to be {NAME_1}."],
    ["My mom grew up as Mary Fennimore in Ohio.", "My mom grew up as {NAME_1} in Ohio."],
    ["She grew up as a farmer.", "She grew up as a farmer."],
    ["I was a nerd first and an athlete second.", "I was a nerd first and an athlete second."],
    ["Minfong is my best friend. We walk to school.", "{NAME_1} is my best friend. We walk to school."],
    ["Minfong and I went to the park.", "{NAME_1} and I went to the park."],
    ["Today is the best day of my life.", "Today is the best day of my life."],
    ["the new kid (Minfong) sat next to me.", "the new kid ({NAME_1}) sat next to me."],
    ["i went to the park with minfong and i was happy.", "i went to the park with {NAME_1} and i was happy."],
    ["we ate. minfong and i left.", "we ate. {NAME_1} and i left."],
    ["i love summer and i love fall.", "i love summer and i love fall."],
    ["\"wait up!\" yelled minfong as we ran. it was fun.", "\"wait up!\" yelled {NAME_1} as we ran. it was fun."],
    ["minfong told me a secret. i kept it.", "{NAME_1} told me a secret. i kept it."],
    ["she told me the answer.", "she told me the answer."],
    ["do you know minfong? she is nice.", "do you know {NAME_1}? she is nice."],
    ["minfong is the nicest person in my class.", "{NAME_1} is the nicest person in my class."],
    ["mom and i went home.", "mom and i went home."],
    ["last week minfong and i built a fort.", "last week {NAME_1} and i built a fort."],
    ["Even at ten I still played with toys, and that was fun.", "Even at ten I still played with toys, and that was fun."],
    ["i looked at my friends face, she was shocked.", "i looked at my friends face, she was shocked."],
    ["Thirdly, my friend was watching a movie.", "Thirdly, my friend was watching a movie."],
    ["my ten year old cusin told me that she was happy.", "my ten year old cusin told me that she was happy."],
  ] as const) {
    assert.equal(run(text), expected, text);
  }
});

// The seventh draw's salutation, kin, role-pair and opponent frames, as the Python suite pins them.
test("lowercase frames name a person and not a role", () => {
  for (const [text, word, masked] of [
    ["dear okonkwo,\ni hope you are well.", "okonkwo", true],
    ["hi tavita! see you soon.", "tavita", true],
    ["dear newspaper, computers are great.", "newspaper", false],
    ["dear newspaper editor, i think this.", "editor", false],
    ["dear newstimes, i really think that.", "newstimes", false],
    ["dear state legislator, you should vote.", "legislator", false],
    ["my sister zheng is in college.", "zheng", true],
    ["my mom (aachal) works nights.", "aachal", true],
    ["the look on my mom face could never be replaced.", "face", false],
    ["my partner for the science fair was dravid.", "dravid", true],
    ["the team captains were okafor and lindqvist.", "okafor", true],
    ["all of my friends were mirthful and talkative.", "mirthful", false],
    ["his family and friends are immigrants and how hard they worked.", "immigrants", false],
    ["i beat tavita at chess.", "tavita", true],
    ["we played against ruangsri in the final.", "ruangsri", true],
    ["i am against censorship in libraries.", "censorship", false],
    ["there was a law against airships in the city.", "airships", false],
    ["my mom was the youngest of the okafor girls before she married.", "okafor", true],
    ["we don't want the littler kids to go home and tell their mom.", "littler", false],
  ] as const) {
    const out = redact(text, NO_IDENTITY, { names: "gazetteer-lowercase" });
    assert.equal(!out.includes(word), masked, `${text} -> ${out}`);
  }
});

// The eighth draw's town after a lowercase address and before its state, as the Python suite pins them.
test("a lowercase city after an address or before its state", () => {
  for (const [text, word, masked] of [
    ["i sent a postcard to 50191 gutierrez squares, lubbock, and it took a month.", "lubbock", true],
    ["my address is 600 dunn junctions, new rebeccafurt and the zip is 16834.", "rebeccafurt", true],
    ["we live at 12 oak street, and it is nice.", "nice", false],
    ["mailing address:\n7915 richardson tunnel suite 994\nfarmermouth, mn 25089", "farmermouth", true],
    ["we lived at 233 johns river before we moved to a bigger place in bakersfield.", "bakersfield", true],
    ["we lived at 233 johns river before we moved to a place in south stephanie.", "stephanie", true],
    ["we live at 233 johns river in the summer.", "summer", false],
    ["the hospital where i was born is in lubbock, texas.", "lubbock", true],
    ["we drove to sioux falls, south dakota last summer.", "sioux", true],
    ["first, texas is a big state.", "first", false],
    ["the team won, ohio state lost.", "won", false],
    ["ask tavita, me and you can go.", "tavita", false],
    ["hindenburg was destroyed by fire in lakehurst, new jersey.", "lakehurst", false],
    ["in downtown new york, al smith ran for office.", "york", false],
  ] as const) {
    const out = redact(text, NO_IDENTITY, { names: "gazetteer-lowercase" });
    assert.equal(!out.includes(word), masked, `${text} -> ${out}`);
  }
});

// The ninth draw's address, birthplace, surname and name frames, as the Python suite pins them.
test("the ninth draw's address, place, surname and name frames", () => {
  for (const [text, word, masked] of [
    ["we live at 12 oak st. in springfield before school starts.", "springfield", true],
    ["We live at 12 Oak St. in Springfield before school starts.", "Springfield", true],
    ["we went to the park on main st. and played.", "main", false],
    ["i first opened my eyes in fresno and my mom cried.", "fresno", true],
    ["i first opened my eyes in the morning and it was cold.", "morning", false],
    ["people ask me where i am from and i say modesto", "modesto", true],
    ["where i am from we say hello to everyone.", "hello", false],
    ["Mother's maiden name (for the form): Mammen, thanks", "Mammen", true],
    ["on my mom's side, the okafor family came from lagos", "okafor", true],
    ["the smith family next door is nice.", "smith", false],
    ["Parent/Guardian: Juan Antonio Iribarren", "Iribarren", true],
    ["Name: The Giver", "Giver", false],
    ["my tio ramon and i went fishing.", "ramon", true],
    ["the new kid is called dario and he is tall.", "dario", true],
    ["my cat is called fluffy and she is soft.", "fluffy", false],
    ["the book is called holes.", "holes", false],
    ["this is called sexting. it is bad.", "sexting", false],
    ["they think censorship is a good idea.", "censorship", false],
    ["everyone says advay bath is the fastest", "advay", true],
    ["our old apartment was at 2857 ryan village before we moved to a bigger place in new tracy.", "tracy", true],
    ["our old apartment was at 2857 ryan village before we moved to a bigger place in new tracy.", "2857", true],
    ["name: the main idea of the story is courage.", "courage", false],
    ["we met at recess and the new kid is called advay", "advay", true],
  ] as const) {
    const out = redact(text, NO_IDENTITY, { names: "gazetteer-lowercase" });
    assert.equal(!out.includes(word), masked, `${text} -> ${out}`);
  }
});

// The eleventh draw's identity frames outrank fame, as the Python suite pins them.
test("the eleventh draw's identity frames outrank fame", () => {
  for (const [text, word, masked] of [
    ["The new kid in our class (his name is Trotsky) moved here from Ohio.", "Trotsky", true],
    ["the new kid in our class (his name is trotsky) moved here from ohio.", "trotsky", true],
    ["Parent/guardian's mother's name at birth: Lenin (for account recovery)", "Lenin", true],
    ["parent/guardian's mother's name at birth: kant (for account recovery)", "kant", true],
    ["Emergency contact: Thatcher (my aunt)", "Thatcher", true],
    ["In history we read about Trotsky and Lenin.", "Trotsky", false],
    ["The philosopher's name is Kant, and he wrote about duty.", "Kant", false],
  ] as const) {
    const out = redact(text, NO_IDENTITY, { names: "gazetteer-lowercase" });
    assert.equal(!out.includes(word), masked, `${text} -> ${out}`);
  }
});
