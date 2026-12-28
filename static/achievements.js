"use strict";
// Achievements: milestones like 1,000 days in a row. The server works them out from the files
// (achievements.py), and this shows them and says when there's a new one. Loaded before app.js,
// whose helpers these functions use.

let achieved = null; // the server's answer: [{id, icon, name, unit, value, now, streak, section,
// reached: [[1000, day]], next, ahead: [1500, 2000]}]
let noticed = null; // milestones already seen on this device, as ["streak 1000"], or null before the first time
let checkedFor = ""; // what the page said when they were last counted
let checkedAt = 0;
const RECHECK = 10 * 60000; // what's collected can earn things too, but not so often

const milestones = (tracks) => tracks.flatMap((track) => track.reached.map(([n, day]) => ({ track, n, day, id: `${track.id} ${n}` })));
const inFigures = (n) => n.toLocaleString("en-GB");
const onMedal = (n) => (n >= 1000000 ? `${n / 1000000}M` : n >= 10000 ? `${n / 1000}K` : inFigures(n));
const UNITS = { "days in a row": "day in a row", people: "person", hours: "hour", km: "km" };
const withUnit = (n, unit) => `${inFigures(n)} ${n === 1 ? UNITS[unit] || unit.slice(0, -1) : unit}`;
const newOnes = () => (achieved && noticed ? milestones(achieved).filter(({ id }) => !noticed.includes(id)) : []);

function recallAchievements() {
  achieved = recall("achievements", null);
  noticed = recall("noticed", null);
  renderTrophies();
}

// The line under the streak when there is a new one, which opens them.
function renderTrophies() {
  const fresh = newOnes();
  let text = "";
  if (fresh.length === 1) text = `🏆 ${fresh[0].track.name}: ${withUnit(fresh[0].n, fresh[0].track.unit)}`;
  else if (fresh.length) text = `🏆 ${fresh.length} new achievements`;
  $("trophies").textContent = text;
  $("trophies").hidden = !text;
}

async function fetchAchievements() {
  const found = await api(`/api/achievements?tz=${encodeURIComponent(TZ)}`);
  achieved = found;
  remember("achievements", found);
  // The first time, years of them would all be new, so none are.
  if (!noticed) markNoticed();
  renderTrophies();
}

function markNoticed() {
  noticed = milestones(achieved).map(({ id }) => id);
  remember("noticed", noticed);
}

// After a save: counting goes through the whole diary, so only when a streak has moved, or it's been a while.
async function checkAchievements() {
  if (offline || !entry || !server?.from || drafts.size) return;
  const goals = onDevice(now.day)?.activities[GOALS] || [];
  const state = JSON.stringify([now.day, $("streak-days").textContent, [...goals].sort()]);
  if (state === checkedFor && Date.now() - checkedAt < RECHECK) return;
  [checkedFor, checkedAt] = [state, Date.now()];
  try {
    await fetchAchievements();
  } catch {
    checkedFor = ""; // next time, then
  }
}

// ---------- drawing ----------

const RANKS = ["bronze", "silver", "gold", "amethyst"];
const NEAREST = 3;

// How grand a milestone is, by how far up its own list it comes.
const rankOf = (i, total) => RANKS[Math.min(RANKS.length - 1, Math.floor((RANKS.length * i) / total))];
const doneShare = ({ now: current, next }) => Math.min(1, current / next);

function medal({ track, n, day, id, rank }, fresh) {
  const button = make("button", `medal ${rank}${fresh.has(id) ? " fresh" : ""}`);
  const date = format(day, { day: "numeric", month: "short", year: "numeric" });
  button.append(make("span", "badge", onMedal(n)), make("span", "", date));
  if (fresh.has(id)) button.append(make("span", "new", "New"));
  button.setAttribute("aria-label", `${track.name}, ${withUnit(n, track.unit)}, reached ${date}${fresh.has(id) ? ", new" : ""}. Open that day.`);
  button.onclick = () => {
    open(day);
    showTab("day");
  };
  return button;
}

// One that's still to come, greyed out.
function lockedMedal(track, n) {
  const box = make("div", `medal locked${n === track.next ? " next" : ""}`);
  box.append(make("span", "badge", onMedal(n)), make("span", "", n === track.next ? "Next" : "Locked"));
  box.setAttribute("role", "img");
  box.setAttribute("aria-label", `${withUnit(n, track.unit)}, not reached yet`);
  return box;
}

function progressBar(share) {
  const bar = make("div", "track");
  const fill = make("span");
  fill.style.width = `${100 * share}%`;
  bar.append(fill);
  return bar;
}

function trackCard(track, fresh) {
  const { icon, name, unit, value, now: current, streak, reached, next, ahead = [] } = track;
  const card = make("section", "group track-card");
  const head = make("div", "track-head");
  const words = make("div");
  const longest = streak && value > current ? `, longest ${inFigures(value)}` : "";
  words.append(make("h3", "", name), make("p", "hint", `${withUnit(current, unit)}${longest}`));
  head.append(make("span", "track-icon", icon), words,
    make("span", "tally", `${reached.length} of ${reached.length + ahead.length}`));
  card.append(head);
  if (next) card.append(progressBar(doneShare(track)), make("p", "hint", `${inFigures(next - current)} to go until ${inFigures(next)}`));
  const row = make("div", "medals");
  const total = reached.length + ahead.length;
  row.append(...reached.map(([n, day], i) => medal({ track, n, day, id: `${track.id} ${n}`, rank: rankOf(i, total) }, fresh)),
    ...ahead.map((n) => lockedMedal(track, n)));
  card.append(row);
  return card;
}

// How many there are, and the ones that are closest.
function trophyCase() {
  const earned = milestones(achieved).length;
  const all = earned + achieved.reduce((sum, { ahead = [] }) => sum + ahead.length, 0);
  const card = make("section", "group trophy-case");
  const figure = make("p", "figure");
  figure.append(make("strong", "", inFigures(earned)), make("span", "", `of ${inFigures(all)} earned`));
  card.append(figure, progressBar(all ? earned / all : 0));
  const close = achieved.filter((track) => track.next && track.now).sort((a, b) => doneShare(b) - doneShare(a)).slice(0, NEAREST);
  if (close.length) {
    const list = make("ul", "nearest");
    for (const track of close) {
      const row = make("li");
      const words = make("span", "words", track.name);
      words.append(make("span", "small", `${inFigures(track.next - track.now)} to go until ${inFigures(track.next)}`));
      row.append(make("span", "track-icon", track.icon), words, make("span", "tally", `${Math.floor(100 * doneShare(track))}%`));
      list.append(row);
    }
    card.append(make("h3", "", "Closest"), list);
  }
  return card;
}

// Rows start at the last one earned, with what comes next beside it. They can only be scrolled while on show.
function lineUp() {
  for (const row of $("achieved").querySelectorAll(".medals")) {
    const next = row.querySelector(".next") || row.lastElementChild;
    row.scrollLeft = next.offsetLeft - row.offsetLeft - (row.clientWidth - next.offsetWidth) * 0.6;
  }
}
let linedUp = false;
let observer = null; // notices the page being shown
function watchForShowing() {
  observer = new ResizeObserver(() => {
    const showing = $("achieved").offsetWidth > 0;
    if (showing && !linedUp) lineUp();
    linedUp = showing;
  });
  observer.observe($("achieved"));
}

function renderAchievements(fresh, trouble = "") {
  const box = $("achieved");
  const cards = [];
  if (trouble) cards.push(make("p", "hint", trouble));
  if (achieved) {
    cards.push(trophyCase());
    // Ones kept on the phone from an older version have no sections.
    for (const section of new Set(achieved.map((track) => track.section))) {
      if (section) cards.push(make("h2", "part", section));
      cards.push(...achieved.filter((track) => track.section === section).map((track) => trackCard(track, fresh)));
    }
  }
  box.replaceChildren(...cards);
  if (!observer) watchForShowing();
  if (box.offsetWidth) lineUp();
}

const achieving = () => !$("achievements").hidden;

async function enterAchievements() {
  renderHead();
  const fresh = new Set(newOnes().map(({ id }) => id));
  const show = (trouble) => {
    if (!achieving()) return; // gone to another page meanwhile
    renderAchievements(fresh, trouble);
    if (achieved) markNoticed();
    renderTrophies();
  };
  show(achieved ? "" : "Counting…");
  try {
    await sync(); // so that what was just typed counts
    const before = JSON.stringify(achieved);
    await fetchAchievements();
    for (const { id } of newOnes()) fresh.add(id);
    if (JSON.stringify(achieved) !== before) show();
  } catch (error) {
    show(error.status ? error.message : achieved
      ? "Offline, so this is from the last time they were counted." : "Offline, and they haven't been counted on this device yet.");
  }
}
