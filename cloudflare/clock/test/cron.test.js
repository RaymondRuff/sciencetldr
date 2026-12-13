import { test } from "node:test";
import assert from "node:assert/strict";
import { matches, parseCron, slotId, slotsWithin } from "../src/cron.js";

const at = (iso) => new Date(iso);
const ids = (slots) => slots.map(slotId);

test("lists, ranges, steps and stars expand", () => {
  const cron = parseCron("9,24,39,54 */6 1-3 * 1-5/2");
  assert.deepEqual([...cron.minutes], [9, 24, 39, 54]);
  assert.deepEqual([...cron.hours], [0, 6, 12, 18]);
  assert.deepEqual([...cron.days], [1, 2, 3]);
  assert.equal(cron.months.size, 12);
  assert.deepEqual([...cron.weekdays], [1, 3, 5]);
  assert.deepEqual([...parseCron("5/20 * * * *").minutes], [5, 25, 45]);
});

test("7 is Sunday as well as 0", () => {
  assert.ok(matches(parseCron("0 12 * * 7"), at("2026-12-13T12:00:00Z")));
});

test("malformed crons are refused, not ignored", () => {
  for (const bad of ["60 * * * *", "* 24 * * *", "a * * * *", "* * * *", "1-0 * * * *", "*/0 * * * *", "1,,2 * * * *"]) {
    assert.throws(() => parseCron(bad), /cron|5-field/, bad);
  }
});

test("both day fields restricted: either matches, as in standard cron", () => {
  const cron = parseCron("0 0 1 * 1"); // the 1st, and every Monday
  assert.ok(matches(cron, at("2026-12-01T00:00:00Z"))); // a Tuesday, the 1st
  assert.ok(matches(cron, at("2026-12-14T00:00:00Z"))); // a Monday
  assert.ok(!matches(cron, at("2026-12-15T00:00:00Z")));
});

test("a slot is due from its own minute until its window closes", () => {
  const cron = parseCron("9,24,39,54 * * * *");
  assert.deepEqual(ids(slotsWithin(cron, at("2026-12-14T14:24:37Z"), 10)), ["2026-12-14T14:24Z"]);
  assert.deepEqual(ids(slotsWithin(cron, at("2026-12-14T14:33:59Z"), 10)), ["2026-12-14T14:24Z"]);
  assert.deepEqual(ids(slotsWithin(cron, at("2026-12-14T14:34:00Z"), 10)), []);
  assert.deepEqual(ids(slotsWithin(cron, at("2026-12-14T14:23:00Z"), 10)), []);
  assert.deepEqual(ids(slotsWithin(cron, at("2026-12-14T14:24:00Z"), 16)), [
    "2026-12-14T14:09Z",
    "2026-12-14T14:24Z",
  ]);
});

test("weekly slots fall on their weekday only", () => {
  const cron = parseCron("38 8 * * 4");
  assert.deepEqual(ids(slotsWithin(cron, at("2026-12-10T08:38:05Z"), 60)), ["2026-12-10T08:38Z"]); // Thursday
  assert.deepEqual(ids(slotsWithin(cron, at("2026-12-09T08:38:05Z"), 60)), []); // Wednesday
});

test("a window can reach back over midnight", () => {
  const cron = parseCron("50 23 * * *");
  assert.deepEqual(ids(slotsWithin(cron, at("2026-12-15T00:20:00Z"), 60)), ["2026-12-14T23:50Z"]);
});
