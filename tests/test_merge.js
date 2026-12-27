// Run with: node --test tests/test_merge.js
const assert = require("node:assert/strict");
const test = require("node:test");
const { mergeEntries } = require("../static/merge.js");

const entry = (changes) => ({ written: "", rating: "", song: "", text: "", activities: {}, ...changes });

test("each side's own changes are kept", () => {
  const base = entry({ rating: "5", text: "one", activities: { people: ["alex", "sam"] } });
  const mine = { ...base, song: "Clair de Lune", activities: { people: ["alex"], games: ["chess"] } };
  const theirs = { ...base, rating: "7", text: "one, two", activities: { people: ["alex", "sam", "kim"] } };
  assert.deepEqual(mergeEntries(base, mine, theirs), entry({
    rating: "7", song: "Clair de Lune", text: "one, two",
    activities: { people: ["alex", "kim"], games: ["chess"] },
  }));
});

test("two additions to the same text both stay, without repeating the start", () => {
  const base = entry({ text: "Morning." });
  const merged = mergeEntries(base, entry({ text: "Morning. Lunch." }), entry({ text: "Morning.\n\nDinner." }));
  assert.equal(merged.text, "Morning. Lunch.\n\nDinner.");
});

test("rewritten text keeps both versions whole", () => {
  const merged = mergeEntries(entry({ text: "old" }), entry({ text: "mine" }), entry({ text: "theirs" }));
  assert.equal(merged.text, "mine\n\n*The other version of this day:*\n\ntheirs");
});

test("a clashing rating is written down rather than dropped", () => {
  const merged = mergeEntries(null, entry({ rating: "4" }), entry({ rating: "8", song: "x" }));
  assert.equal(merged.rating, "4");
  assert.equal(merged.song, "x");
  assert.equal(merged.text, "(The other version had rating 8.)");
});

test("without a shared starting point, ticks are joined", () => {
  const merged = mergeEntries(null, entry({ activities: { people: ["alex"] } }), entry({ activities: { people: ["sam"] } }));
  assert.deepEqual(merged.activities, { people: ["alex", "sam"] });
});
