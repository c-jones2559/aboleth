"use strict";

// Joins two versions of one day so that nothing written in either is lost.
// `base` is the version both started from, or null if this device never saw it.
// Everything typed here stays where it is, and the other version's words go after it.
function mergeEntries(base, mine, theirs) {
  const merged = { ...mine, activities: {} };
  const clashes = [];
  for (const key of ["written", "rating", "song"]) {
    const [b, m, t] = [base?.[key] ?? "", mine[key], theirs[key]];
    if (m === t || t === b) merged[key] = m;
    else if (m === b) merged[key] = t;
    else if (key !== "written") clashes.push(t ? `${key} ${t}` : `no ${key}`);
  }

  for (const key of new Set([...Object.keys(mine.activities), ...Object.keys(theirs.activities)])) {
    const [b, m, t] = [base?.activities, mine.activities, theirs.activities].map((a) => a?.[key] ?? []);
    // Something both started with is gone if either side unticked it.
    merged.activities[key] = [...new Set([...m, ...t])]
      .filter((name) => !b.includes(name) || (m.includes(name) && t.includes(name)));
  }

  const [b, m, t] = [base?.text ?? "", mine.text, theirs.text].map((text) => text.trim());
  if (t === b || m.includes(t)) merged.text = mine.text;
  else if (m === b || t.includes(m)) merged.text = theirs.text;
  else if (m.startsWith(b) && t.startsWith(b)) {
    // Both only added to the end, so there's nothing to repeat.
    merged.text = `${mine.text.trimEnd()}\n\n${t.slice(b.length).trim()}`;
  } else merged.text = `${mine.text.trimEnd()}\n\n*The other version of this day:*\n\n${t}`;
  if (clashes.length) merged.text = `${merged.text.trimEnd()}\n\n(The other version had ${clashes.join(" and ")}.)`.trimStart();
  return merged;
}

if (typeof module !== "undefined") module.exports = { mergeEntries };
