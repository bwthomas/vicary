/**
 * The structured pass and the numbering it mints through.
 *
 * Every probe here is checked against the Python implementation's output rather
 * than against a hand-written expectation where one was available — the port's
 * claim is byte-identity, and a test that agrees with itself proves nothing about
 * that. What is written out longhand below are the *properties* numbering has to
 * hold, which no single frame demonstrates.
 */

import assert from "node:assert/strict";
import { test } from "node:test";

import { PlaceholderMinter, restore } from "../src/minter.js";
import { NAMES_IDENTITY, maskLocal, redact, redactWithReport } from "../src/redact.js";
import { SourceAllowlist } from "../src/sources.js";
import {
  escapeLiteral,
  identityPatterns,
  luhnOk,
  schoolAcronym,
  wordPattern,
} from "../src/structured.js";

const IDENTITY = {
  firstName: "Marguerite",
  lastName: "Delacroix-Whitfield",
  schoolName: "Westfield High School",
};

// ---------------------------------------------------------------------------
// Numbering — the property the golden layer exists to pin
// ---------------------------------------------------------------------------

test("the same original always mints the same placeholder", () => {
  // A name written five times masks to one placeholder, not five. Beyond
  // restorability: a scoring model reading "{NAME_1} argued … {NAME_1}
  // concluded" sees one person doing two things.
  const minter = new PlaceholderMinter();
  assert.equal(minter.mint("NAME", "Terrence"), "{NAME_1}");
  assert.equal(minter.mint("NAME", "Terrence"), "{NAME_1}");
  assert.equal(minter.mint("NAME", "Marisol"), "{NAME_2}");
  assert.equal(minter.mint("NAME", "Terrence"), "{NAME_1}");
});

test("distinct originals never share a placeholder", () => {
  // Injectivity is what makes restore well-defined. Without it one token means
  // "Marisol" in one paragraph and "Terrence" in the next, and no map keyed on
  // the token can put either back.
  const minter = new PlaceholderMinter();
  const seen = new Set<string>();
  for (const name of ["A", "B", "C", "D"]) {
    const token = minter.mint("NAME", name);
    assert.equal(seen.has(token), false, token);
    seen.add(token);
  }
});

test("each kind counts independently", () => {
  const minter = new PlaceholderMinter();
  assert.equal(minter.mint("NAME", "x"), "{NAME_1}");
  assert.equal(minter.mint("PHONE", "y"), "{PHONE_1}");
  assert.equal(minter.mint("NAME", "z"), "{NAME_2}");
});

test("indices follow mint order, not position in the text", () => {
  // The property a port is most likely to get wrong, because left-to-right
  // numbering passes every leak check, every keep check and every semantic
  // expectation while emitting a restoration mapping that is wrong. Here the
  // later-positioned span is minted first and therefore numbered first.
  const minter = new PlaceholderMinter();
  assert.equal(minter.mint("NAME", "second-in-text"), "{NAME_1}");
  assert.equal(minter.mint("NAME", "first-in-text"), "{NAME_2}");
});

test("numbering off reproduces the unnumbered output", () => {
  const minter = new PlaceholderMinter({ number: false });
  assert.equal(minter.mint("NAME", "Terrence"), "{NAME}");
  assert.equal(minter.mint("NAME", "Marisol"), "{NAME}");
  assert.equal(minter.assigned.size, 0);
});

test("the restore map puts the exact bytes back", () => {
  const result = redactWithReport(
    "Call Marguerite at 555-123-4567 or a@b.com.",
    IDENTITY,
  );
  assert.notEqual(result.text, "Call Marguerite at 555-123-4567 or a@b.com.");
  assert.equal(
    restore(result.text, result.restoreMap),
    "Call Marguerite at 555-123-4567 or a@b.com.",
  );
});

test("restore is not confused by a placeholder that prefixes another", () => {
  // {NAME_1} must not be partially consumed while {NAME_11} is pending, which is
  // why restore works longest-first.
  const map = new Map([
    ["{NAME_1}", "Ann"],
    ["{NAME_11}", "Bea"],
  ]);
  assert.equal(restore("{NAME_11} and {NAME_1}", map), "Bea and Ann");
});

// ---------------------------------------------------------------------------
// Structured entities
// ---------------------------------------------------------------------------

test("a card is masked only when it passes Luhn", () => {
  // An un-checked pattern this loose eats any long number a student writes.
  assert.equal(luhnOk("4111111111111111"), true);
  assert.equal(luhnOk("4111111111111112"), false);
  assert.match(redact("She read out 4111 1111 1111 1111.", IDENTITY), /\{CREDIT_DEBIT_CARD_NUMBER_1\}/);
  assert.equal(
    redact("She read out 4111 1111 1111 1112.", IDENTITY),
    "She read out 4111 1111 1111 1112.",
  );
});

test("never-issued SSN ranges are not masked", () => {
  // So dates and score ranges don't trip it.
  for (const bad of ["000-12-3456", "666-12-3456", "900-12-3456", "123-00-6789", "123-45-0000"]) {
    assert.equal(redact(`The form said ${bad}.`, IDENTITY), `The form said ${bad}.`, bad);
  }
  assert.match(redact("The form said 123-45-6789.", IDENTITY), /\{US_SOCIAL_SECURITY_NUMBER_1\}/);
});

test("an address needs a street suffix", () => {
  // A bare number-plus-words pattern has an unacceptable false-positive rate in
  // prose, which is what the suffix list is for.
  assert.equal(
    redact("I ran 3 miles down the road and nothing happened.", IDENTITY),
    "I ran 3 miles down the road and nothing happened.",
  );
  assert.match(redact("We moved to 1428 Elm Street that fall.", IDENTITY), /\{ADDRESS_1\}/);
});

test("upstream anonymization markers survive", () => {
  // Text arriving with these has already been redacted, so masking them again
  // destroys information while adding none — and rewriting @PERSON1 to
  // {USERNAME} moves every essay in the evaluation corpus off the distribution
  // the scoring model was trained on.
  const text = "Upstream markers @PERSON1 and @CAPS2 must survive.";
  assert.equal(redact(text, IDENTITY), text);
  assert.match(redact("My handle is @terrence_o now.", IDENTITY), /\{USERNAME_1\}/);
});

test("a bare ten-digit number is not assumed to be a phone", () => {
  const text = "Her number is 5551234567 with no separators.";
  assert.equal(redact(text, IDENTITY), text);
});

test("a first-person birth cue masks the place unless a country or state", () => {
  const out = redact("I am from Texas, but I was born in Joplin.", IDENTITY);
  assert.ok(out.includes("Texas") && !out.includes("Joplin"));
  assert.equal(redact("I was born in May 2009.", IDENTITY), "I was born in May 2009.");
  assert.equal(redact("Lincoln was born in Kentucky.", IDENTITY), "Lincoln was born in Kentucky.");
  assert.equal(redact("My hometown is St. Louis now.", IDENTITY), "My hometown is {LOCATION_1} now.");
});

test("a cued student ID masks only its digits", () => {
  // Five digits before a full stop are a ZIP's shape; the cue says ID.
  assert.equal(redact("My ID number is 48213.", IDENTITY), "My ID number is {STUDENT_ID_1}.");
  assert.equal(
    redact("student number 4471023 and ID# 88213 ok", IDENTITY),
    "student number {STUDENT_ID_1} and ID# {STUDENT_ID_2} ok",
  );
  // A bare state code is not a cue: Idaho's ZIPs stay ZIPs.
  assert.ok(redact("We moved to Boise, ID 83702 last year.", IDENTITY).includes("ID {ZIP_CODE_1}"));
  // "my idea" is not "my ID", and a newline ends the cue.
  assert.equal(redact("my idea 12345 here", IDENTITY), "my idea 12345 here");
  assert.equal(redact("my ID\n1234 here", IDENTITY), "my ID\n1234 here");
});

test("six digits or more need no cue, unless money or a count", () => {
  assert.equal(redact("I type 39397129 into the lunch machine.", IDENTITY), "I type {STUDENT_ID_1} into the lunch machine.");
  assert.equal(redact("Login: 30193507", IDENTITY), "Login: {STUDENT_ID_1}");
  assert.equal(redact("my ID\n123456 here", IDENTITY), "my ID\n{STUDENT_ID_1} here");
  for (const kept of ["The city has 1000000 people.", "He won $1000000 once.", "It weighs 250000 pounds."]) {
    assert.equal(redact(kept, IDENTITY), kept);
  }
});

test("the age pattern masks the digits and leaves the prose", () => {
  // "I am … years old" is the student's own writing and has to survive; only the
  // number is PII.
  assert.equal(
    redact("I am 14 years old and this is the first thing I finished.", IDENTITY),
    "I am {AGE_1} years old and this is the first thing I finished.",
  );
});

// ---------------------------------------------------------------------------
// Identity interpolation
// ---------------------------------------------------------------------------

test("the full name is masked as one span, not two", () => {
  // Ordered most-specific-first, so "Marguerite Delacroix-Whitfield" becomes one
  // {NAME} rather than two adjacent placeholders.
  assert.equal(
    redact("Marguerite Delacroix-Whitfield wrote this.", IDENTITY),
    "{NAME_1} wrote this.",
  );
});

test("the roster order is matched too", () => {
  assert.equal(
    redact("Delacroix-Whitfield, Marguerite is the roster order.", IDENTITY),
    "{NAME_1} is the roster order.",
  );
});

test("a possessive is masked with the name", () => {
  // "\\b" alone mis-handles a trailing apostrophe-s, which is exactly how a name
  // appears in student prose.
  assert.match(redact("Marguerite's essay was late.", IDENTITY), /^\{NAME_1\} essay/);
});

test("a curly possessive is masked with the name", () => {
  // A word processor turns every apostrophe curly, so this is the common form,
  // not the exotic one. It missed in both languages until the Python pattern's
  // duplicated `'s` branch became the curly form it always resembled.
  assert.equal(redact("Marguerite’s essay was late.", IDENTITY), "{NAME_1} essay was late.");
});

test("a plural family possessive is masked with the name", () => {
  // "the Delacroix-Whitfields' house" — the `s'` branch the pattern always
  // carried and could never reach, because the boundary after its apostrophe had
  // no word character to hold on to.
  for (const text of [
    "I went to the Delacroix-Whitfields' house.",
    "I went to the Delacroix-Whitfields’ house.",
  ]) {
    assert.equal(redact(text, IDENTITY), "I went to the {NAME_1} house.");
  }
});

test("the school acronym is matched case-sensitively", () => {
  // Lowercasing it would match ordinary words; three-letter acronyms shaped like
  // "was"/"his" are a real hazard.
  assert.equal(schoolAcronym("Westfield High School"), "WHS");
  assert.equal(schoolAcronym("Lincoln High School"), "LHS");
  assert.equal(schoolAcronym("Bay School"), null); // two letters is too short
  assert.match(redact("I go to WHS on the east side.", IDENTITY), /\{SCHOOL_1\}/);
  const lower = "I said whs and meant nothing by it.";
  assert.equal(redact(lower, IDENTITY), lower);
});

test("an ambiguous given name is left alone standing on its own", () => {
  // "Will you go", "a Grace period" — a bare first-name match on one of these
  // destroys prose. The full name and the surname still mask.
  const patterns = identityPatterns({ firstName: "Grace", lastName: "Okonkwo" });
  const kinds = patterns.map(([kind]) => kind);
  assert.equal(kinds.length, 3); // full, roster, surname — no bare "Grace"
  const text = "We had a Grace period before the deadline.";
  const identity = { ...IDENTITY, firstName: "Grace", lastName: "Okonkwo" };
  assert.equal(redact(text, identity, { names: NAMES_IDENTITY }), text);
  // Scoped to the identity level on purpose: this pins the identity ARM, and at
  // the shippable level candidate generation reaches "Grace" on its own and
  // masks it. Both readings are the reference's — checked against Python at both
  // levels — so the level has to be named rather than assumed.
  assert.equal(
    redact(text, identity),
    "We had a {NAME_1} period before the deadline.",
  );
});

test("an ambiguous surname is left alone too", () => {
  const patterns = identityPatterns({ firstName: "Terrence", lastName: "Young" });
  const kinds = patterns.map(([kind]) => kind);
  assert.equal(kinds.length, 3); // full, roster, given — no bare "Young"
});

test("an empty identity contributes no patterns", () => {
  // A caller that knows nothing still gets the structured entities.
  assert.deepEqual(identityPatterns({}), []);
  assert.equal(
    redact("Call me at 555-123-4567.", { firstName: "", lastName: "", schoolName: "" }),
    "Call me at {PHONE_1}.",
  );
});

test("a literal with regex metacharacters is escaped", () => {
  // A surname is user data. "O'Brien (Jr.)" must not compile as a group.
  assert.equal(escapeLiteral("O'Brien (Jr.)"), "O'Brien \\(Jr\\.\\)");
  assert.doesNotThrow(() => wordPattern("O'Brien (Jr.)"));
  assert.equal(
    redact("O'Brien was here.", {
      firstName: "",
      lastName: "O'Brien",
      schoolName: "",
    }),
    "{NAME_1} was here.",
  );
});

test("a literal ending in punctuation is masked", () => {
  // Roster data arrives suffixed, and a trailing `\b` can never hold after a
  // closing paren — so this literal used to mask nothing at all, in both
  // languages, while looking configured. The boundary is now asserted only on the
  // side that has a word character to assert against.
  assert.equal(
    redact("O'Brien (Jr.) was here.", {
      firstName: "",
      lastName: "O'Brien (Jr.)",
      schoolName: "",
    }),
    "{NAME_1} was here.",
  );
});

test("dropping that boundary does not widen an ordinary literal", () => {
  // The guard on the fix above: the assertion is dropped per-side, not
  // unconditionally, so a name that *can* be bounded still is.
  const unchanged = "I grew up near Okonkwoville.";
  const identity = { firstName: "", lastName: "Okonkwo", schoolName: "" };
  assert.equal(redact(unchanged, identity, { names: NAMES_IDENTITY }), unchanged);
  // "Okonkwoville" is a capitalised span no oracle keeps, so the shippable level
  // masks it as a name — which is over-firing on a coined place, not the boundary
  // widening this test guards. Naming the level keeps the two apart.
  assert.equal(redact(unchanged, identity), "I grew up near {NAME_1}.");
});

test("a hyphenated surname survives escaping", () => {
  // Python's re.escape writes `\-`, which is a SyntaxError under the u flag.
  // This port escapes narrower on purpose; the behaviour must be identical.
  assert.equal(
    redact("Delacroix-Whitfield lent me her notes.", IDENTITY),
    "{NAME_1} lent me her notes.",
  );
});

// ---------------------------------------------------------------------------
// Ordering — reordering the tables changes the bytes even when it changes no
// verdict, so the order is pinned here
// ---------------------------------------------------------------------------

test("identity runs before the loose structured patterns", () => {
  // An address line can otherwise swallow a surname, and a name half-eaten by
  // another pattern leaks the remainder.
  const result = redactWithReport(
    "Marguerite lives at 1428 Elm Street.",
    IDENTITY,
  );
  const tokens = [...result.restoreMap.keys()];
  assert.deepEqual(tokens, ["{NAME_1}", "{ADDRESS_1}"]);
});

test("email and URL are claimed before identity, not after", () => {
  // The other side of the ordering, and the direction that was wrong: a
  // school-issued address IS the writer's name, so identity interpolation
  // running first shredded it into
  // `{NAME_2}.{NAME_1}{USERNAME_1}.k12.oh.us` — the wrong number of
  // placeholders, of the wrong kinds, with the domain tail left in the clear and
  // the span unrestorable. Both patterns are anchored on structure a name cannot
  // supply, so claiming them first cannot cost a surname in prose.
  const email = redactWithReport(
    "I sent it to marguerite.delacroix-whitfield@westfieldhigh.k12.oh.us by mistake.",
    IDENTITY,
  );
  assert.equal(email.text, "I sent it to {EMAIL_1} by mistake.");
  assert.deepEqual([...email.restoreMap.keys()], ["{EMAIL_1}"]);

  const url = redactWithReport(
    "My page is https://westfieldhigh.k12.oh.us/students/marguerite-delacroix-whitfield now.",
    IDENTITY,
  );
  assert.equal(url.text, "My page is {URL_1} now.");
  assert.deepEqual([...url.restoreMap.keys()], ["{URL_1}"]);

  // And the round trip the shredded form could not survive.
  assert.equal(
    restore(email.text, email.restoreMap),
    "I sent it to marguerite.delacroix-whitfield@westfieldhigh.k12.oh.us by mistake.",
  );
});

test("a phone is claimed before the bare-digit patterns", () => {
  // ZIP and AGE run last precisely so they cannot claim characters belonging to
  // a phone, SSN, card or street address.
  assert.equal(
    redact("Reach me at 330-555-0142 today.", IDENTITY),
    "Reach me at {PHONE_1} today.",
  );
});

test("email is claimed before phone", () => {
  // An email can contain digits that look like a phone.
  assert.equal(
    redact("Write to a555.123.4567b@example.com now.", IDENTITY),
    "Write to {EMAIL_1} now.",
  );
});

// Any full date from the last 64 years may be a birth date; a date the sources print is not.
test("a recent full date masks unless the sources print it", () => {
  const sources = new SourceAllowlist(["Safewise, 7 May 2019."]);
  const bare = { firstName: "", lastName: "", schoolName: "" };
  const run = (text: string, withSources?: SourceAllowlist) =>
    maskLocal(text, bare, { candidates: false, ...(withSources === undefined ? {} : { candidateOptions: { sources: withSources } }) }).text;
  assert.equal(run("Mom wrote 3/14/2011 in my baby book.", sources), "Mom wrote {DATE_OF_BIRTH_1} in my baby book.");
  assert.equal(run("Safewise said so on 7 May 2019.", sources), "Safewise said so on 7 May 2019.");
  assert.equal(run("It was 2/30/2011 or so."), "It was 2/30/2011 or so.");
  assert.equal(run("On July 4, 1776, the nation was born."), "On July 4, 1776, the nation was born.");
  assert.equal(run("Ever since May 31, 2009, the day we moved, I liked it."), "Ever since {DATE_OF_BIRTH_1}, the day we moved, I liked it.");
});

// A street address written in lowercase masks with its ZIP; counting things on a road does not.
test("a lowercase street address masks and a counted road does not", () => {
  const bare = { firstName: "", lastName: "", schoolName: "" };
  const run = (text: string) => maskLocal(text, bare, { candidates: false }).text;
  assert.equal(run("i live at 1234 smith lane apt. 5, boise, id 83702 now."), "i live at {ADDRESS_1}, id {ZIP_CODE_1} now.");
  assert.equal(run("we walked 3 miles down the road."), "we walked 3 miles down the road.");
});
