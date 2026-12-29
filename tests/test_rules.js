// Run with: node --test tests/*.js
const assert = require("node:assert/strict");
const test = require("node:test");
const { isCovered, isList, isRegular, nameFit, periodOf, recentFirst, runUpTo, settle, shift } = require("../static/rules.js");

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

test("names are found by any of their names, misspelled or not, best first", () => {
  const people = [["Katherine", "Kit"], ["Kathy"], ["Cathryn"], ["Mark"], ["Mary Ann"], ["Marianne"], ["José"], ["Al"], ["Alan"], ["Li"]];
  const find = (typed) => people.map((names) => [nameFit(typed, names), names[0]])
    .filter(([fit]) => fit < Infinity).sort((a, b) => a[0] - b[0]).map(([, name]) => name);
  assert.deepEqual(find("kit"), ["Katherine"]);
  assert.deepEqual(find("jose"), ["José"]);
  assert.deepEqual(find("al"), ["Al", "Alan"]);
  assert.equal(find("kathryn")[0], "Cathryn");
  assert.ok(find("katehrine").includes("Katherine"));
  assert.equal(find("ann mary")[0], "Mary Ann");
  assert.equal(find("mari")[0], "Marianne");
  assert.deepEqual(find("l"), ["Li", "Al", "Alan"]);
  assert.deepEqual(find("zzz"), []);
});

test("people and games keep their sections when renamed", () => {
  assert.ok(isList(group("people", [])));
  assert.ok(isList(group("friends", [], ["people"])));
  assert.ok(!isList(group("sleep", [])));
});

test("the five latest games come first, then the most played", () => {
  const played = {
    a: { days: 900, last: "2024-01-01" }, b: { days: 1, last: "2026-03-01" }, c: { days: 50, last: "2023-01-01" },
    d: { days: 2, last: "2026-03-05" }, e: { days: 3, last: "2026-03-04" }, f: { days: 4, last: "2026-03-04" },
    g: { days: 5, last: "2026-02-01" }, h: { days: 70, last: "2025-12-01" },
  };
  const order = recentFirst([..."nabcdefgh"], (name) => played[name] || null);
  assert.equal(order.join(""), "dfebg" + "ahc" + "n");
  assert.deepEqual(recentFirst(["y", "x"], () => null), ["y", "x"]);
});

test("people are on the page after three days in a year, until six months without them", () => {
  const today = "2026-12-28";
  assert.equal(isRegular([], today), false);
  assert.equal(isRegular(["2026-12-26", "2026-12-28"], today), false);
  assert.equal(isRegular(["2026-12-28", "2026-12-28", "2026-12-26"], today), false); // the same day twice
  assert.equal(isRegular(["2026-12-28", "2025-12-28", "2026-03-01"], today), true);
  assert.equal(isRegular(["2026-12-28", "2025-12-27", "2026-03-01"], today), false); // one is over a year ago
  assert.equal(isRegular(["2026-01-05", "2026-02-01", "2026-06-28"], today), true);
  assert.equal(isRegular(["2026-01-05", "2026-02-01", "2026-06-27"], today), false);
});
