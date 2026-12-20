// Full dates are read in ASCII only, so every port's regex engine agrees (python/tests/test_dates.py).
import assert from "node:assert/strict";
import { test } from "node:test";
import { fullDates } from "../src/dates.js";

test("a month in either ASCII case reads", () => {
  assert.deepEqual(
    fullDates("on MAY 3rd, 2011 and 3 of may 2011").map(([, , date]) => date),
    [[2011, 5, 3], [2011, 5, 3]],
  );
});

test("a non-ASCII month or digit is no date and does not raise", () => {
  // "auguſt" once matched under IGNORECASE in Python and then raised on the month lookup.
  assert.deepEqual(fullDates("auguſt 3, 2011, ſept 9, 2012, ٣/١٤/٢٠١١, ３/１４/２０１１"), []);
});

test("a word glued to the month is no date", () => {
  assert.deepEqual(fullDates("éMay 3, 2011"), []);
});
