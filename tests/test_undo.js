// Run with: node --test tests/*.js
const assert = require("node:assert/strict");
const test = require("node:test");
const { KEEP_EDITS, MOST_LETTERS, recordEdit, tidyHistory, canUndo, stepBack, stepForward, addSteps } = require("../static/undo.js");

const LONG = "Went to the beach and had chips.";
const start = () => ({ steps: [], redo: [] });

// Goes through each version, the given milliseconds apart.
function type(history, versions, gap = 100, from = 0) {
  versions.slice(1).forEach((text, i) => recordEdit(history, versions[i], text, from + i * gap));
}
const letters = (text) => Array.from({ length: text.length + 1 }, (_, i) => text.slice(0, i));

test("a deleted entry comes back in one go, even with no pause before deleting", () => {
  for (const words of [LONG, "short"]) {
    for (const deleting of [[words, ""], letters(words).reverse()]) {
      const history = start();
      type(history, [...letters(words), ...deleting.slice(1)]);
      assert.equal(stepBack(history, ""), words);
    }
  }
});

test("typing over everything can be undone", () => {
  const history = start();
  type(history, [...letters(LONG), "x", "xy"]);
  assert.equal(stepBack(history, "xy"), LONG);
});

test("pauses split edits, and small fixes don't", () => {
  const history = start();
  type(history, ["", "a", "ab", "a", "ac"]);
  type(history, ["ac", "acd"], 100, 9000);
  assert.deepEqual(history.steps.map((s) => s.text), ["", "ac"]);
});

test("redo goes forward again, and typing after an undo loses nothing", () => {
  const history = start();
  type(history, ["", "one", "one two", "one two three"], 5000);
  assert.equal(stepBack(history, "one two three"), "one two");
  assert.equal(stepBack(history, "one two"), "one");
  assert.equal(stepForward(history, "one", 20000), "one two");
  assert.equal(stepBack(history, "one two"), "one");
  recordEdit(history, "one", "one!", 30000);
  assert.equal(stepForward(history, "one!", 30000), null);
  const reached = [];
  for (let text = "one!"; (text = stepBack(history, text)) !== null;) reached.push(text);
  assert.deepEqual(reached, ["one", "one two three", "one two", "one", ""]);
});

test("steps last a day, and a full history drops what the next step still has", () => {
  const history = { steps: [{ at: 0, text: "old" }, { at: 5, text: "new" }], redo: [] };
  tidyHistory(history, KEEP_EDITS + 1);
  assert.deepEqual(history.steps.map((s) => s.text), ["new"]);
  const big = "x".repeat(MOST_LETTERS / 2);
  const full = { steps: ["gone", big, `${big}y`, "z"].map((text) => ({ at: 0, text })), redo: [] };
  tidyHistory(full, 1);
  assert.deepEqual(full.steps.map((s) => s.text), ["gone", `${big}y`, "z"]);
});

test("another device's edits are added once, in order", () => {
  const history = { steps: [{ at: 1, text: "a" }, { at: 9, text: "c" }], redo: ["r"] };
  const found = ["a", "b", "r", "now"].map((text) => ({ at: 5, text }));
  assert.equal(addSteps(history, found, "now"), true);
  assert.equal(addSteps(history, found, "now"), false);
  assert.deepEqual(history.steps.map((s) => s.text), ["a", "b", "c"]);
  assert.equal(canUndo({ steps: [{ at: 1, text: "now" }], redo: [] }, "now"), false);
});
