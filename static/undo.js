"use strict";

// Undo for the words in an entry. Every day has a history:
//   steps  [{at, text}], how the words were before each edit, oldest first
//   redo   [text], what was undone, latest last
//   burst  the typing going on now, which counts as one edit until there's a pause
const KEEP_EDITS = 24 * 60 * 60 * 1000;
const PAUSE = 2000;
const BIG_CUT = 20; // letters deleted in one go that make an edit of their own, without a pause
const MOST_LETTERS = 300_000; // in one day's history, since phones give a page little room

function addStep(history, text, now) {
  if (history.steps.at(-1)?.text !== text) history.steps.push({ at: now, text });
}

// How many letters of `before` an edit took away.
function lettersCut(before, after) {
  const most = Math.min(before.length, after.length);
  let start = 0;
  while (start < most && before[start] === after[start]) start += 1;
  let end = 0;
  while (end < most - start && before.at(-1 - end) === after.at(-1 - end)) end += 1;
  return before.length - start - end;
}

// Returns whether there's a new step to keep.
function recordEdit(history, before, after, now) {
  if (before === after) return false;
  const count = history.steps.length;
  if (history.redo.length) {
    // Typing after an undo. What was undone goes in the steps, so that it can still be reached.
    addStep(history, before, now);
    for (const text of history.redo.reverse()) addStep(history, text, now);
    history.redo = [];
    history.burst = null;
  }
  const cut = lettersCut(before, after);
  if (!history.burst || now - history.burst.at > PAUSE) {
    addStep(history, before, now);
    history.burst = { cutting: cut ? { kept: true } : null };
  } else if (!cut) history.burst.cutting = null;
  else {
    const cutting = history.burst.cutting ||= { from: before, cut: 0, kept: false };
    cutting.cut += cut;
    if (!cutting.kept && (cutting.cut >= BIG_CUT || !after.trim())) {
      addStep(history, cutting.from, now);
      cutting.kept = true;
    }
  }
  history.burst.at = now;
  return history.steps.length !== count;
}

function tidyHistory(history, now) {
  const steps = history.steps.filter(({ at }) => now - at < KEEP_EDITS);
  let letters = steps.reduce((sum, { text }) => sum + text.length, 0);
  while (letters > MOST_LETTERS && steps.length > 1) {
    // One that was only added to is still there in the next, so those go first.
    const spare = steps.findIndex(({ text }, i) => i < steps.length - 1 && steps[i + 1].text.includes(text));
    letters -= steps.splice(Math.max(spare, 0), 1)[0].text.length;
  }
  history.steps = steps;
}

const canUndo = (history, text) => history.steps.some((step) => step.text !== text);

// Both return the words to show, or null if there's nothing to go to.
function stepBack(history, text) {
  if (!canUndo(history, text)) return null;
  let step = history.steps.pop();
  while (step.text === text) step = history.steps.pop();
  history.redo.push(text);
  history.burst = null;
  return step.text;
}

function stepForward(history, text, now) {
  if (!history.redo.length) return null;
  addStep(history, text, now);
  history.burst = null;
  return history.redo.pop();
}

// Adds edits that the server heard of from other devices. Returns whether there were any.
function addSteps(history, found, text) {
  const known = new Set([text, ...history.redo, ...history.steps.map((step) => step.text)]);
  const fresh = found.filter((step) => !known.has(step.text));
  history.steps = [...history.steps, ...fresh].sort((a, b) => a.at - b.at);
  return fresh.length > 0;
}

if (typeof module !== "undefined") {
  module.exports = { KEEP_EDITS, MOST_LETTERS, recordEdit, tidyHistory, canUndo, stepBack, stepForward, addSteps };
}
