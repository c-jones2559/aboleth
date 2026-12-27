// Run with: node --test tests/*.js
const assert = require("node:assert/strict");
const test = require("node:test");
const { isCovered, periodOf, runUpTo, settle, shift } = require("../static/rules.js");

const item = (name, aliases = []) => ({ name, aliases });
const group = (key, items, aliases = []) => ({ key, items, aliases });

test("streaks add up across missed days, month ends and carried days", () => {
  const ticked = new Set(["2026-02-27", "2026-02-28", "2026-03-01"]);
  const run = (day, carried) => runUpTo(day, { from: "2026-02-20", start: 5, carried, done: (d) => ticked.has(d) });
  assert.equal(run("2026-02-20"), 5);
  assert.equal(run("2026-02-21"), 0);
  assert.equal(run("2026-03-02"), 3);
  assert.equal(run("2026-03-03"), 0);
  assert.equal(run("2026-03-02", "2 days to 2026-02-27"), 4); // the 26th, and the 27th only once
  assert.equal(shift("2026-03-01", -1), "2026-02-28");
  assert.equal(isCovered("2 days to 2026-02-27", "2026-02-25"), false);
  assert.equal(isCovered(null, "2026-02-25"), false);
});

test("old entries are filed under today's lists", () => {
  const groups = [
    group("people", [item("alex", ["Al"])]), group("fun", [item("walk")], ["hobbies"]),
    group("places", [item("home"), item("chess")]), group("goals", [item("read")]),
  ];
  assert.deepEqual(settle({ people: ["al", "alex", "stranger"], hobbies: ["walk", "chess"], goals: ["home"], other: ["x"] }, groups),
    { people: ["alex", "stranger"], fun: ["walk"], places: ["chess"], goals: ["home"], other: ["x"] });
  assert.deepEqual(settle({ people: [] }, groups), { people: [] });
});

test("weeks start on Monday and can cross into another year", () => {
  const range = (span, day) => { const { from, to } = periodOf(span, day); return [from, to]; };
  assert.deepEqual(range("week", "2027-01-01"), ["2026-12-28", "2027-01-03"]);
  assert.deepEqual(range("week", "2027-01-03"), ["2026-12-28", "2027-01-03"]);
  assert.deepEqual(range("month", "2028-02-10"), ["2028-02-01", "2028-02-29"]);
  assert.deepEqual(range("month", "2026-12-31"), ["2026-12-01", "2026-12-31"]);
  assert.deepEqual(range("year", "2026-05-05"), ["2026-01-01", "2026-12-31"]);
});
