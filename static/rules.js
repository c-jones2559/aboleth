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

// People and games have sections and lists of their own. is_list() in store.py is the same.
const isKind = (group, kind) => group.key === kind || Boolean(group.aliases?.includes(kind));
const isList = (group) => isKind(group, "people") || isKind(group, "games");

const AWAY_AFTER = 183; // days without being picked before someone is put away
const REGULAR_DAYS = 3; // how many days someone has to be picked on, within REGULAR_WITHIN days, to be on the page
const REGULAR_WITHIN = 365;

// Whether someone is on the page to tap, from the days they were picked. Anyone else is put away.
function isRegular(picked, today) {
  const days = [...new Set(picked)].sort();
  return days.length > 0 && days.at(-1) >= shift(today, -AWAY_AFTER)
    && days.filter((day) => day >= shift(today, -REGULAR_WITHIN)).length >= REGULAR_DAYS;
}

const RECENT = 5; // how many games are first for being played lately: a row on a phone

// The few played most recently, newest first, then the rest by how many days they were played.
// `when` gives {days, last} for an item, or null if it was never played.
function recentFirst(items, when) {
  const played = new Map(items.map((item) => [item, when(item) || { days: 0, last: "" }]));
  const byDays = (a, b) => played.get(b).days - played.get(a).days;
  const byLast = (a, b) => played.get(b).last.localeCompare(played.get(a).last);
  const recent = items.filter((item) => played.get(item).last).sort((a, b) => byLast(a, b) || byDays(a, b)).slice(0, RECENT);
  return [...recent, ...items.filter((item) => !recent.includes(item)).sort((a, b) => byDays(a, b) || byLast(a, b))];
}

// ---------- finding a name without knowing how it's spelled ----------

const plain = (text) => text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
const wordsOf = (text) => plain(text).split(/[^\p{L}\p{N}]+/u).filter(Boolean);

// How many letters to change, add, drop or swap to get from `typed` to the start of `word`,
// or to all of it.
function slips(typed, word) {
  let [before, row] = [[], Array.from({ length: word.length + 1 }, (_, i) => i)];
  for (let i = 1; i <= typed.length; i += 1) {
    const next = [i];
    for (let j = 1; j <= word.length; j += 1) {
      const swapped = i > 1 && j > 1 && typed[i - 1] === word[j - 2] && typed[i - 2] === word[j - 1];
      next[j] = Math.min(row[j] + 1, next[j - 1] + 1, row[j - 1] + (typed[i - 1] !== word[j - 1]),
        swapped ? before[j - 2] + 1 : Infinity);
    }
    [before, row] = [row, next];
  }
  return { whole: row[word.length], start: Math.min(...row) };
}

// How well one typed word fits a word of a name: 0 is best, Infinity isn't a match.
function fit(typed, word) {
  if (word === typed) return 0;
  if (word.startsWith(typed)) return 1;
  if (word.includes(typed)) return 3;
  const allowed = typed.length < 3 ? 0 : typed.length < 6 ? 1 : 2;
  const { whole, start } = slips(typed, word);
  if (whole <= allowed) return 3 + whole;
  // The start of a longer word is a poorer guess, so it takes more letters, the first one right.
  return typed.length > 3 && start <= allowed && word[0] === typed[0] ? 5 + start : Infinity;
}

// How well what was typed fits any of the names something goes by, lower being better.
function nameFit(typed, names) {
  const wanted = wordsOf(typed);
  const whole = plain(typed.trim());
  return Math.min(...names.map((name) => {
    if (plain(name) === whole) return -1;
    if (!wanted.length) return plain(name).includes(whole) ? 1 : Infinity; // an emoji, say
    const words = wordsOf(name);
    const fits = wanted.map((word) => Math.min(...words.map((other) => fit(word, other))));
    // Names with more in them than was asked for come after ones without.
    return Math.max(...fits) + (words.length > wanted.length ? 0.5 : 0);
  }));
}

if (typeof module !== "undefined") module.exports = { isCovered, isList, isRegular, nameFit, periodOf, recentFirst, runUpTo, settle, shift };
