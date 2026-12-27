"use strict";

// The rules for lists and streaks. store.py has the same ones, for when it works from the files.

const asDate = (day) => new Date(`${day}T12:00:00Z`);
const shift = (day, by) => new Date(asDate(day).getTime() + by * 86400000).toISOString().slice(0, 10);

// The first and last day of the week, month or year a day is in. period() in stats.py is the same.
function periodOf(span, day) {
  if (span === "year") return { span, from: `${day.slice(0, 4)}-01-01`, to: `${day.slice(0, 4)}-12-31` };
  if (span === "month") {
    const from = `${day.slice(0, 7)}-01`;
    return { span, from, to: shift(`${shift(from, 31).slice(0, 7)}-01`, -1) };
  }
  const from = shift(day, -((asDate(day).getUTCDay() + 6) % 7));
  return { span: "week", from, to: shift(from, 6) };
}

// Whether a streak brought from another app, like "12 days to 2026-01-14", covers a day.
function isCovered(carried, day) {
  const [, length, until] = carried?.match(/^(\d+) days? to (\d{4}-\d\d-\d\d)$/) || [];
  return Boolean(until) && day <= until && asDate(until) - asDate(day) < length * 86400000;
}

// Days in a row up to the day before `day`. `start` is the streak up to the day before `from`,
// and `done` says whether a day counts.
function runUpTo(day, { from, start, carried, done }) {
  let count = start;
  for (let d = from; d < day; d = shift(d, 1)) count = isCovered(carried, d) || done(d) ? count + 1 : 0;
  return count;
}

function resolve(group, name) {
  const wanted = name.toLowerCase();
  return group.items.find((item) => item.name === name)
    || group.items.find((item) => item.name.toLowerCase() === wanted)
    || group.items.find((item) => item.aliases.some((alias) => alias.toLowerCase() === wanted));
}

// Files what an entry ticked under today's lists. Renamed things and groups have their old
// names as aliases, and something no longer in its group is looked for in the others.
function settle(activities, groups) {
  const settled = {};
  for (const [key, names] of Object.entries(activities)) {
    const group = groups.find((g) => g.key === key) || groups.find((g) => g.aliases?.includes(key));
    for (const name of names) {
      let home = group?.key ?? key;
      let item = group && resolve(group, name);
      if (group && !item && key !== "goals") {
        const others = groups.filter((g) => g !== group && g.key !== "goals" && resolve(g, name));
        if (others.length === 1) {
          home = others[0].key;
          item = resolve(others[0], name);
        }
      }
      settled[home] = [...new Set([...(settled[home] || []), item ? item.name : name])];
    }
    if (!names.length) settled[group?.key ?? key] ||= []; // unticked, which has to be sent
  }
  return settled;
}

if (typeof module !== "undefined") module.exports = { isCovered, periodOf, runUpTo, settle, shift };
