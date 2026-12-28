"use strict";
// Achievements: milestones like 1,000 days in a row. The server works them out from the files
// (achievements.py), and this shows them and says when there's a new one. Loaded before app.js,
// whose helpers these functions use.

let achieved = null; // the server's answer: [{id, icon, name, unit, value, now, streak, reached: [[1000, day]], next}]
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

function medal({ track, n, day, id }, fresh) {
  const button = make("button", `medal${fresh.has(id) ? " fresh" : ""}`);
  const date = format(day, { day: "numeric", month: "short", year: "numeric" });
  button.append(make("span", "disc", onMedal(n)), make("span", "", date));
  button.setAttribute("aria-label", `${track.name}, ${withUnit(n, track.unit)}, reached ${date}. Open that day.`);
  button.onclick = () => {
    open(day);
    showTab("day");
  };
  return button;
}

function trackCard(track, fresh) {
  const { icon, name, unit, value, now: current, streak, reached, next } = track;
  const card = make("section", "track-card");
  card.append(make("h3", "", `${icon} ${name}`));
  const longest = streak && value > current ? `, longest ${inFigures(value)}` : "";
  card.append(make("p", "hint", `${withUnit(current, unit)}${longest}`));
  if (next) {
    const bar = make("div", "track");
    const fill = make("span");
    fill.style.width = `${(100 * current) / next}%`;
    bar.append(fill);
    card.append(bar, make("p", "hint", `${inFigures(next - current)} to go until ${inFigures(next)}`));
  }
  if (reached.length) {
    const medals = make("div", "medals");
    medals.append(...reached.map(([n, day]) => medal({ track, n, day, id: `${track.id} ${n}` }, fresh)).reverse());
    card.append(medals);
  }
  return card;
}

function renderAchievements(fresh, trouble = "") {
  const box = $("achieved");
  const cards = [];
  if (trouble) cards.push(make("p", "hint", trouble));
  if (achieved) {
    const all = milestones(achieved);
    cards.push(make("p", "hint", all.length
      ? `${inFigures(all.length)} earned. Tap one to open the day you reached it.`
      : "Nothing earned yet. The first is three days in a row."));
    cards.push(...achieved.map((track) => trackCard(track, fresh)));
  }
  box.replaceChildren(...cards);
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
