"use strict";

const $ = (id) => document.getElementById(id);
const TZ = Intl.DateTimeFormat().resolvedOptions().timeZone;
const GOALS = "goals"; // the group that is ticked daily and keeps streaks

// ---------- what this device remembers ----------

const PREFIX = "aboleth-";
let storageFull = false;

function recall(name, fallback) {
  try {
    return JSON.parse(localStorage.getItem(PREFIX + name)) ?? fallback;
  } catch {
    return fallback;
  }
}

function remember(name, value) {
  try {
    if (value === undefined) localStorage.removeItem(PREFIX + name);
    else localStorage.setItem(PREFIX + name, JSON.stringify(value));
    return true;
  } catch {
    return false; // full or blocked; it still works until the page is closed
  }
}

function recallDays(kind) {
  const days = new Map();
  try {
    for (const key of Object.keys(localStorage)) {
      if (!key.startsWith(PREFIX + kind)) continue;
      const day = key.slice((PREFIX + kind).length);
      const kept = recall(kind + day, null);
      if (kept) days.set(day, kept);
    }
  } catch { /* storage blocked */ }
  return days;
}

const drafts = recallDays("draft-"); // day -> entry with changes the server hasn't confirmed
const copies = recallDays("copy-"); // day -> entry as the server last had it
let server = recall("server", null); // {calendar, slept, dawn, from, to, streaks} from the last contact
let groups = recall("groups", []); // [{name, key, aliases: [old key], sections: [name], items: [{icon, name, aliases, hidden, section}]}]
let seen = recall("seen", {}); // {"people" or "games" group: {name: {days, last, latest: [day]}}}, names not on the list included
let memories = recall("memories", {}); // {day: [{day, rating, text}]}, the same date in earlier years, for the days ahead
let additions = recall("additions", []); // list additions made offline
let sleeps = recall("sleeps", {}); // {date: {slept, at}} not sent yet
let noteChanges = recall("annotations", []); // [{day, source, item, was, text}] not sent yet
let joined = recall("joined", []); // days where two versions were joined, until it's been seen
let edits = { day: "", steps: [], redo: [] }; // what can be undone on the day on screen, see undo.js
let device = recall("device", ""); // tells this device's edits from others' on the server
if (!device) remember("device", device = Math.random().toString(36).slice(2));
const folded = new Set(recall("folded", [])); // places folded away

let now = null; // which day it is, see today()
let streaks = {}; // {goal name: days in a row, up to the day before the one on screen}
let entry = null; // the day on screen; the same object as its draft, if it has one
let unknown = false; // the day on screen couldn't be fetched, so it may have more on the server
let offline = false; // the last request got no answer
let problem = ""; // why the server refused something
let editing = false; // changing the lists instead of tapping them
let adding = null; // place being added to (see placeOf), or "" for a new group
let loadCount = 0;
let retry = null;

const storeFolded = () => remember("folded", [...folded]);

function storeDraft(draft) {
  drafts.set(draft.day, draft);
  storageFull = !remember(`draft-${draft.day}`, draft);
  if (!storageFull) return;
  dropFacts();
  dropOverviews();
  dropTrends();
  storageFull = !remember(`draft-${draft.day}`, draft);
}

function dropDraft(day) {
  drafts.delete(day);
  remember(`draft-${day}`, undefined);
}

function storeCopy(copy) {
  copies.set(copy.day, copy);
  remember(`copy-${copy.day}`, copy);
}

function dropCopy(day) {
  copies.delete(day);
  remember(`copy-${day}`, undefined);
}

const blank = (day) => ({ day, version: "", rating: "", song: "", text: "", activities: {}, written: "" });

function content(e) {
  const activities = Object.entries(e.activities).filter(([, names]) => names.length).sort();
  return JSON.stringify([e.rating, e.song.trim(), e.text.replace(/^\n+|\n+$/g, ""), activities]);
}
const same = (a, b) => content(a) === content(b) && a.written === b.written;

// ---------- talking to the server ----------

// Thrown when the server answered. Anything else thrown by api() means it couldn't be reached.
class ServerError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

async function api(path, body, keepalive = false, patience = 15000) {
  const stop = new AbortController();
  const timer = setTimeout(() => stop.abort(), patience); // a weak signal can hang for minutes
  try {
    const response = await fetch(path, {
      signal: stop.signal,
      ...(body && {
        method: "POST",
        keepalive,
        headers: { "X-Aboleth": "1", "Content-Type": "application/json" },
        body: JSON.stringify({ ...body, tz: TZ }),
      }),
    });
    const data = await response.json();
    if (response.status === 401) location.replace("/login");
    if (!response.ok) throw new ServerError(response.status, data.error);
    offline = false;
    return data;
  } catch (error) {
    if (!error.status) offline = true;
    throw error;
  } finally {
    clearTimeout(timer);
  }
}

const getEntry = (day) => api(`/api/entry?day=${day}`);

// ---------- which day it is ----------

const pad = (n) => String(n).padStart(2, "0");
const clock = (d) => `${pad(d.getHours())}:${pad(d.getMinutes())}`;
const calendarDay = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const stamp = (d) => `${calendarDay(d)} ${clock(d)}`;

// The same rule as Diary.now in store.py, worked out here so that it holds with no signal.
function today() {
  const moment = new Date();
  const calendar = calendarDay(moment);
  const dawn = server?.dawn || "06:00";
  const slept = sleeps[calendar]?.slept ?? (server?.calendar === calendar && server.slept);
  const beforeDawn = clock(moment) < dawn;
  return { calendar, dawn, slept, before_dawn: beforeDawn, day: beforeDawn && !slept ? shift(calendar, -1) : calendar };
}

// ---------- saving and syncing ----------

let syncing = null; // the sync in progress, if any
let again = false; // something changed during it
let syncTimer = 0;
let retryDelay = 0;
let oldDaySent = false; // a day from before the month kept here was changed

function changed() {
  // Stamped here, since the server may not hear about it for days.
  entry.written ||= stamp(new Date());
  storeDraft(entry);
  problem = "";
  renderStreak();
  clearTimeout(syncTimer);
  syncTimer = setTimeout(sync, offline ? retryDelay || 800 : 800);
  showStatus();
}

// Sends everything the server hasn't got. Never throws.
function sync() {
  clearTimeout(syncTimer);
  if (syncing) again = true;
  else {
    syncing = sendAll().finally(() => {
      syncing = null;
      showStatus();
      checkAchievements();
      if (again) {
        again = false;
        syncTimer = setTimeout(sync, 800);
      }
    });
  }
  return syncing;
}

async function sendAll() {
  problem = "";
  try {
    for (const [date, sleep] of Object.entries(sleeps)) {
      const answer = await attempt(() => api("/api/slept", sleep));
      if (answer && date === answer.calendar) rememberServer(answer);
      if (sleeps[date] === sleep) delete sleeps[date];
      remember("sleeps", sleeps);
    }
    while (additions.length) {
      await attempt(() => api("/api/activities", additions[0]));
      additions = additions.slice(1);
      remember("additions", additions);
    }
    while (noteChanges.length) {
      const [change] = noteChanges;
      const notes = await attempt(() => api("/api/annotations", change));
      noteChanges = noteChanges.slice(1);
      remember("annotations", noteChanges);
      notesSent += 1;
      if (notes) storeNotes(change.day, notes);
      else renderDay(); // refused, so it isn't there any more
    }
    const days = [...drafts.keys()].sort((a, b) => (b === entry?.day) - (a === entry?.day) || (a < b ? -1 : 1));
    for (const day of days) if (drafts.has(day)) await attempt(() => sendDraft(drafts.get(day)));
    retryDelay = 0;
    if (oldDaySent) {
      // Streaks here are counted from a month ago, and what they started from has changed.
      oldDaySent = false;
      await attempt(fetchMonth);
      updateStreaks();
    }
  } catch {
    if (!offline) return; // signed out, on the way to the login page
    retryDelay = Math.min((retryDelay || 2000) * 2, 60000);
    syncTimer = setTimeout(sync, retryDelay);
  }
}

// Lets one thing the server refuses be reported without holding up the rest.
async function attempt(action) {
  try {
    return await action();
  } catch (error) {
    if (!error.status || error.status === 401) throw error;
    problem = error.message || "The server had a problem.";
    return null;
  }
}

async function sendDraft(draft) {
  for (let tries = 0; tries < 4; tries += 1) {
    const { tried = [], ...sent } = structuredClone(draft);
    // If the answer gets lost, this is how we'll know our own words when we next see them.
    draft.tried = [...tried.filter((t) => t !== content(sent)), content(sent)].slice(-5);
    storeDraft(draft);
    try {
      const saved = await api("/api/entry", { ...sent, by: device });
      if (server?.from && saved.day < server.from) oldDaySent = true;
      storeCopy(saved);
      draft.version = saved.version;
      draft.tried = [];
      if (same(draft, sent)) {
        if (saved.version) draft.written = saved.written;
        dropDraft(draft.day);
      } else {
        storeDraft(draft); // typed more while it was sending
        again = true;
      }
      return;
    } catch (error) {
      if (error.status !== 409) throw error;
    }
    const other = await getEntry(draft.day);
    if (!draft.tried.includes(content(other))) join(draft, other);
    draft.version = other.version;
    storeCopy(other);
    storeDraft(draft);
  }
  throw new ServerError(409, "This day keeps changing somewhere else.");
}

// The day was also changed somewhere else: put both versions in the draft.
function join(draft, other) {
  const base = draft.version ? copies.get(draft.day) : blank(draft.day);
  Object.assign(draft, mergeEntries(base?.version === draft.version ? base : null, draft, other));
  joined = [...new Set([...joined, draft.day])];
  remember("joined", joined);
  if (draft === entry) {
    const { selectionStart, selectionEnd } = $("text");
    render();
    if (document.activeElement === $("text")) $("text").setSelectionRange(selectionStart, selectionEnd);
  } else renderNotices();
}

function rememberServer(changes) {
  server = { ...server, ...changes };
  remember("server", server);
}

// Fetches the lists and the last month, so they're here when there's no signal.
async function fetchMonth() {
  const before = notesSent;
  const month = await api(`/api/offline?tz=${encodeURIComponent(TZ)}`);
  rememberServer({ ...month.now, from: month.from, to: month.to, streaks: month.streaks, sources: month.sources, settings: month.settings });
  const listsChanged = JSON.stringify(groups) !== JSON.stringify(month.groups);
  groups = month.groups;
  for (const change of additions) addHere(change);
  remember("groups", groups);
  const seenChanged = JSON.stringify(seen) !== JSON.stringify(month.seen);
  seen = month.seen;
  remember("seen", seen);
  memories = month.memories;
  remember("memories", memories);
  dropFacts((day) => day < month.from);
  if (before === notesSent) for (const [day, files] of Object.entries(month.facts)) storeFacts(day, files);
  const found = new Map(month.entries.map((e) => [e.day, e]));
  // A day with a draft keeps the copy the draft was based on, which joining needs.
  for (const day of [...copies.keys()]) if (!found.has(day) && !drafts.has(day) && day <= month.to) dropCopy(day);
  for (const [day, copy] of found) if (!drafts.has(day)) storeCopy(copy);
  if (listsChanged) settleAll();
  return listsChanged || seenChanged;
}

function showStatus() {
  const waiting = [...drafts.keys()].filter((day) => day !== entry?.day).length;
  const others = waiting ? `${waiting} other ${waiting === 1 ? "day" : "days"} waiting to sync` : "";
  let text = "";
  if (storageFull) text = "This device is out of space, so keep this page open until it says saved.";
  else if (problem) text = `Not saved: ${problem}`;
  else if (drafts.has(entry?.day) || noteChanges.some(({ day }) => day === entry?.day)) text = offline ? "Offline. Kept on this device until you're back online." : "Saving…";
  else if (settling()) text = settingsProblem;
  else if (entry?.version && !overviewing() && !dayless()) text = "Saved";
  setStatus([text, others].filter(Boolean).join(" · "));
}

// ---------- undo ----------

function dropOldEdits() {
  for (const [day, kept] of recallDays("edits-")) {
    tidyHistory(kept, Date.now());
    if (!kept.steps.length) remember(`edits-${day}`, undefined);
  }
}

function openEdits(day) {
  if (edits.day !== day) edits = { day, ...recall(`edits-${day}`, { steps: [], redo: [] }) };
  edits.burst = null;
  tidyHistory(edits, Date.now());
}

function storeEdits() {
  tidyHistory(edits, Date.now());
  // With no room here, the server's copy is all there is. A new name next time makes it send this device's edits too.
  if (!remember(`edits-${edits.day}`, { steps: edits.steps, redo: edits.redo })) remember("device", undefined);
}

// Edits made on another device in the last day.
async function fetchEdits(day) {
  const found = await api(`/api/edits?day=${day}&by=${device}`).catch(() => []);
  if (!found.length || day !== edits.day || !addSteps(edits, found, entry.text)) return;
  storeEdits();
  renderUndo();
}

function renderUndo() {
  $("text-undo").disabled = !canUndo(edits, entry.text);
  $("text-redo").disabled = !edits.redo.length;
}

function editText(text) {
  entry.text = text;
  if ($("text").value !== text) $("text").value = text;
  $("text").parentNode.dataset.text = text;
  renderUndo();
  changed();
}

function goTo(text) {
  if (text === null) return;
  storeEdits();
  editText(text);
}

// ---------- opening a day ----------

async function open(day) {
  const mine = ++loadCount;
  retry = () => open(day);
  if (placing) stopPlacing();
  sync();
  const here = drafts.get(day) || structuredClone(copies.get(day));
  if (here) show(here);
  else $("main").inert = $("day").inert = true;
  fetchFacts(day);
  fetchEdits(day);
  let loaded = null;
  try {
    loaded = await getEntry(day);
  } catch (error) {
    if (mine !== loadCount || here) return showStatus();
    if (error.status) return showProblem(error);
  }
  if (mine !== loadCount) return;
  // If it's being written here, syncing sorts out any difference.
  if (loaded && !drafts.has(day)) storeCopy(loaded);
  if (!here) show(loaded || blank(day), !loaded && (!server?.from || day < server.from));
  else if (loaded && !drafts.has(day) && loaded.version !== entry.version) show(structuredClone(loaded));
  if (server?.from && day >= server.from) return;
  const counts = await api(`/api/streaks?day=${day}`).catch(() => null);
  if (mine !== loadCount || !counts) return;
  streaks = counts;
  renderGroups();
}

function show(next, couldNotFetch = false) {
  entry = next;
  openEdits(next.day);
  entry.activities = settle(entry.activities, groups);
  unknown = couldNotFetch;
  render();
  showStatus();
  $("main").inert = $("day").inert = false;
  window.arrive?.(); // slides in, if a swipe opened it
}

function showProblem(error) {
  $("problem").hidden = false;
  $("problem").firstElementChild.textContent = error.status ? error.message : "Can't reach the server.";
}

async function start() {
  retry = start;
  $("problem").hidden = true;
  now = today();
  const place = keptPlace();
  if (!server) {
    try {
      await fetchMonth();
    } catch (error) {
      return showProblem(error);
    }
    now = today();
  }
  const opening = open(place?.day || now.day);
  if (place) returnTo(place);
  if (!entry) await opening;
  refresh();
}

// Coming back to the page or the internet: send what's waiting, then see what's new.
async function refresh() {
  if (!entry) return retry?.();
  worker?.update().catch(() => {});
  if (outdated && !drafts.size) return location.reload();
  const before = now.day;
  now = today();
  if (entry.day === before && now.day !== before) open(now.day);
  else renderNotices();
  await sync();
  let listsChanged;
  try {
    listsChanged = await fetchMonth();
  } catch {
    return showStatus();
  }
  if (unknown) return open(entry.day);
  const turned = today();
  if (turned.day !== now.day && entry.day === now.day) {
    now = turned; // another device said the day has changed
    return open(now.day);
  }
  now = turned;
  const fetched = entry.day >= server.from && entry.day <= server.to;
  const latest = copies.get(entry.day) || blank(entry.day);
  if (!drafts.has(entry.day) && fetched && latest.version !== entry.version) show(structuredClone(latest));
  else if (!$("day").hidden) render();
  else if (listsChanged && adding === null && !document.querySelector("dialog[open]")) render();
  updateStreaks();
  renderMemories();
  fetchEdits(entry.day);
  showStatus();
  if (overviewing()) fetchOverview();
  if (trending()) fetchTrends();
  if (asking()) checkAsk();
  if (settling()) fetchSettings();
  checkAchievements();
}

const onDevice = (day) => drafts.get(day) || copies.get(day);

// Streaks for any day in the month kept here, counting days that haven't been sent yet.
function countStreaks(day) {
  if (!server?.from || day < server.from) return {};
  const group = groups.find((g) => g.key === GOALS);
  return Object.fromEntries((group?.items || []).map((goal) => [goal.name, runUpTo(day, {
    from: server.from,
    start: server.streaks[goal.name] || 0,
    carried: goal.carried,
    done: (d) => (onDevice(d)?.activities[GOALS] || []).some((name) => resolve(group, name) === goal),
  })]));
}

// After something changed on days other than the one on screen.
function updateStreaks() {
  renderStreak();
  if (entry.day < server.from) return;
  const counted = countStreaks(entry.day);
  if (JSON.stringify(counted) === JSON.stringify(streaks)) return;
  streaks = counted;
  if (adding === null) renderGroups();
}

// Days in a row with anything written. Until something is written today, it's the run up to yesterday.
function renderStreak() {
  $("streak").hidden = !server?.from;
  if (!server?.from) return;
  const wrote = (d) => content(onDevice(d) || blank(d)) !== content(blank(d));
  const today = wrote(now.day);
  const days = runUpTo(now.day, { from: server.from, start: server.streaks[""] || 0, done: wrote }) + (today ? 1 : 0);
  $("streak-days").textContent = days;
  $("streak-words").textContent = days === 1 ? "day in a row" : "days in a row";
  $("streak-hint").textContent = today ? "" : `Write something today to ${days ? "keep it going" : "start"}`;
  $("streak").classList.toggle("waiting", !today);
  $("splash").textContent = factAbout(days);
  $("splash").hidden = !choices().fun_facts;
}

// What was written on this date in earlier years, while today is on screen. Tapping one opens that day.
function renderMemories() {
  const found = entry.day === now.day && choices().on_this_day ? memories[now.day] || [] : [];
  $("memories").hidden = !found.length;
  $("memories").replaceChildren(...found.map(({ day, rating, text }) => {
    const years = now.day.slice(0, 4) - day.slice(0, 4);
    const ago = years === 1 ? "1 year ago today" : `${years} years ago today`;
    const button = make("button", "memory");
    const words = make("span", "words");
    words.append(make("span", "small", ago), make("span", "line", text || "Only a rating"));
    if (rating) button.append(make("span", `score ${Number(rating) ? moodClass(Number(rating)) : ""}`, rating));
    button.append(words);
    button.onclick = () => {
      open(day);
      showTab("day");
    };
    return button;
  }));
}

// Lists can change under entries already on this device.
function settleAll() {
  for (const e of new Set([entry, ...drafts.values(), ...copies.values()])) {
    if (e) e.activities = settle(e.activities, groups);
  }
}

// ---------- drawing ----------

const format = (day, options) => asDate(day).toLocaleDateString("en-GB", { timeZone: "UTC", ...options });

function make(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function setStatus(text) {
  $("status").textContent = text;
}

const dayless = () => trending() || achieving() || contacting() || asking() || settling(); // the tabs that aren't about one day or period

// The title and arrows, which are for a day, or for a whole week, month or year on the Overview tab.
function renderHead() {
  const whole = overviewing();
  $("notices").hidden = (whole || dayless()) && Boolean(entry);
  for (const id of ["prev", "next"]) $(id).classList.toggle("unused", dayless());
  $("picker").hidden = dayless();
  $("prev").setAttribute("aria-label", `Previous ${whole ? period.span : "day"}`);
  $("next").setAttribute("aria-label", `Next ${whole ? period.span : "day"}`);
  $("next").disabled = whole && range().to >= now.day;
  if (whole) {
    $("title").textContent = periodTitle(range());
    $("picker").value = period.day;
    return;
  }
  if (dayless()) {
    $("title").textContent = trending() ? trendThing?.name || "Trends" : achieving() ? "Achievements" : contacting() ? contactTitle() : asking() ? "Ask" : "Settings";
    return;
  }
  if (!entry) return;
  const thisYear = entry.day.slice(0, 4) === now.calendar.slice(0, 4);
  $("title").textContent = format(entry.day, {
    weekday: "long", day: "numeric", month: "long", ...(thisYear ? {} : { year: "numeric" }),
  });
  $("picker").value = entry.day;
}

function render() {
  renderHead();
  $("text").value = entry.text;
  $("text").parentNode.dataset.text = entry.text;
  renderUndo();
  $("song").value = entry.song;
  renderRating();
  renderTime();
  if (!server?.from || entry.day >= server.from) streaks = countStreaks(entry.day);
  else streaks = {};
  renderGroups();
  renderNotices();
  renderStreak();
  renderMemories();
  renderDay();
}

function renderNotices() {
  $("problem").hidden = true;
  $("unknown").hidden = !unknown;
  const here = joined.includes(entry.day);
  const other = here ? entry.day : joined[0];
  $("joined").hidden = !other;
  if (other) {
    $("joined").firstElementChild.textContent = here
      ? "This day was also changed somewhere else, so both versions are here."
      : `${format(other, { weekday: "long", day: "numeric", month: "long" })} was changed in two places, so both versions were kept.`;
    $("joined").lastElementChild.textContent = here ? "OK" : "Open it";
  }
  $("away").hidden = entry.day === now.day;
  const night = $("night");
  night.hidden = !now.before_dawn || entry.day !== now.day;
  if (now.slept) {
    night.firstElementChild.textContent = "New day started because you slept.";
    night.lastElementChild.textContent = "Undo";
  } else {
    const names = { weekday: "long" };
    night.firstElementChild.textContent = `Still ${format(now.day, names)} until you sleep or dawn at ${now.dawn}.`;
    night.lastElementChild.textContent = `I've slept, start ${format(now.calendar, names)}`;
  }
}

function renderRating() {
  $("rating").classList.toggle("rated", [...$("rating").children].some((b) => b.textContent === entry.rating));
  for (const button of $("rating").children) {
    button.setAttribute("aria-pressed", String(button.textContent === entry.rating));
  }
}

function renderTime() {
  // A time typed into the file by hand might not be one the picker understands.
  const [, day, time] = (entry.written || stamp(new Date())).match(/^(\d{4}-\d\d-\d\d) (\d\d:\d\d)$/) || [];
  $("time").textContent = day ? `${format(day, { day: "numeric", month: "short" })} at ${time}` : entry.written;
  $("written").value = day ? `${day}T${time}` : "";
}

function drawing(viewBox, ...paths) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", viewBox);
  svg.setAttribute("aria-hidden", "true");
  for (const d of paths) {
    const path = document.createElementNS(svg.namespaceURI, "path");
    path.setAttribute("d", d);
    svg.append(path);
  }
  return svg;
}

// A group or a section inside one, as a single string.
const placeOf = (group, section = "") => (section ? `${group.key}/${section}` : group.key);

// A function that says when something in a group was picked, under any of its names:
// {days, last, latest}, or null if it never was.
function pickedIn(group) {
  const table = new Map(Object.entries(seen[group.key] || {}).map(([name, when]) => [name.toLowerCase(), when]));
  return (item) => {
    const names = new Set([item.name, ...item.aliases].map((name) => name.toLowerCase()));
    const found = [...names].map((name) => table.get(name)).filter(Boolean);
    if (!found.length) return null;
    return {
      days: found.reduce((sum, { days }) => sum + days, 0),
      last: found.map(({ last }) => last).sort().at(-1),
      latest: found.flatMap(({ latest }) => latest || []),
    };
  };
}

// Games in the order they're most likely to be wanted. Everything else stays as it was arranged.
function inOrder(group, items) {
  if (!isKind(group, "games")) return items;
  const when = pickedIn(group);
  const latest = {}; // on this device, which the server may not have counted yet
  for (const day of new Set([...copies.keys(), ...drafts.keys()])) {
    for (const name of onDevice(day).activities[group.key] || []) if (!(latest[name] > day)) latest[name] = day;
  }
  return recentFirst(items, (item) => {
    const { days, last } = when(item) || { days: 0, last: "" };
    const here = latest[item.name] || "";
    return here > last ? { days: days + 1, last: here } : { days, last };
  });
}

// People who aren't picked often enough lately to be on the page, see isRegular. They're worked
// out each time, so nothing has to be put away or brought back by hand.
function peopleAway(group) {
  if (!isKind(group, "people")) return new Set();
  const here = new Map(); // on this device, which the server may not have heard about
  for (const day of new Set([...copies.keys(), ...drafts.keys()])) here.set(day, onDevice(day).activities[group.key] || []);
  const when = pickedIn(group);
  return new Set(group.items.filter((item) => {
    const counted = (when(item)?.latest || []).filter((day) => !here.has(day));
    const picked = [...here.keys()].filter((day) => here.get(day).includes(item.name));
    return !isRegular([...counted, ...picked], now.day);
  }));
}

function renderGroups() {
  if (isDragging()) return; // drawn again when it's dropped
  const box = $("groups");
  box.replaceChildren();
  $("main").classList.toggle("editing", editing);
  $("edit").textContent = editing ? "Done" : "Edit activities and goals";
  $("lists").replaceChildren(...groups.filter(isList).map(groupCard));
  for (const group of groups) if (group.key !== GOALS && !isList(group)) box.append(groupCard(group));
  if (editing) {
    if (adding === "") box.append(adder("New group name", (name) => ({ op: "add_group", group: name })));
    else box.append(plainButton("Add a group", () => showAdder("")));
  }
  const goals = groups.find((g) => g.key === GOALS) || { name: "Goals", key: GOALS, aliases: [], sections: [], items: [] };
  $("goals").replaceChildren(groupCard(goals));
}

function plainButton(text, action) {
  const button = make("button", "plain", text);
  button.onclick = action;
  return button;
}

// What to show: hidden things and people put away only when editing or ticked, plus names on
// this entry that aren't on the list.
function shownItems(group, section, away) {
  const chosen = entry.activities[group.key] || [];
  const items = inOrder(group, group.items.filter((item) => item.section === section
    && (editing || !(item.hidden || away.has(item)) || chosen.includes(item.name))));
  if (section || editing) return items;
  const known = new Set(group.items.map((item) => item.name));
  return [...items, ...chosen.filter((name) => !known.has(name)).map((name) => ({ icon: "", name }))];
}

function groupCard(group) {
  const card = make("section", "group");
  card.dataset.key = group.key;
  const buttons = [];
  const away = peopleAway(group);
  if (group.items.length && !isList(group)) {
    const find = make("button", "round");
    find.append(drawing("0 0 20 20", "M9 3.5a5.5 5.5 0 1 0 0 11a5.5 5.5 0 1 0 0-11M13 13l4 4"));
    find.setAttribute("aria-label", `${group.name} catalogue`);
    find.onclick = () => openCatalogue(group.key);
    buttons.push(find);
  }
  const unfolded = foldable(card, "h2", group, "", buttons, away);
  if (isList(group)) card.firstElementChild.after(searchButton(group));
  if (!unfolded) return card;
  for (const section of group.sections) {
    const part = make("div", "section");
    foldable(part, "h3", group, section, [], away);
    card.append(part);
  }
  if (editing && group.key !== GOALS) {
    const place = `${group.key}/`;
    if (adding === place) card.append(adder(`New group inside ${group.name}`, (name) => ({ op: "add_section", group: group.name, section: name })));
    else card.append(plainButton(`Add a group inside ${group.name}`, () => showAdder(place)));
    if (!group.items.length && !group.sections.length) {
      card.append(plainButton("Remove group", () => editActivities({ op: "remove_group", group: group.name })));
    }
  }
  return card;
}

// Looks like a search box, and opens the list with the real one.
function searchButton(group) {
  const button = make("button", "find");
  button.append(drawing("0 0 20 20", "M9 3.5a5.5 5.5 0 1 0 0 11a5.5 5.5 0 1 0 0-11M13 13l4 4"), `Search all ${group.name.toLowerCase()}`);
  button.onclick = () => openCatalogue(group.key);
  return button;
}

// Fills `box` with a heading, its buttons and its items. Returns whether it's unfolded.
function foldable(box, level, group, section, buttons, away) {
  const place = placeOf(group, section);
  const name = section || group.name;
  const isGoals = group.key === GOALS;
  const unfolded = editing || adding === place || !folded.has(place);
  const items = shownItems(group, section, away);
  box.classList.add("region");
  box.region = { group, section };
  const title = make(level, "", name);
  const tally = make("span", "tally");
  const count = () => {
    const chosen = entry.activities[group.key] || [];
    // A group's own count takes in its sections, since folding it hides them too.
    const names = section ? group.items.filter((i) => i.section === section).map((i) => i.name) : chosen;
    const ticked = names.filter((n) => chosen.includes(n)).length;
    if (isGoals) tally.textContent = items.length ? `${ticked}/${items.length}` : "";
    else tally.textContent = ticked || "";
  };
  counters.set(tally, count);
  count();
  title.append(tally);
  const add = make("button", "round", "+");
  add.setAttribute("aria-label", `Add to ${name}`);
  add.onclick = () => showAdder(place);
  const head = make("div", "head");
  head.append(title, ...buttons, add);
  if (!isGoals) title.subject = { group, section };
  if (!editing) head.append(foldButton(name, place, unfolded));
  else if (!isGoals) {
    const more = make("button", "round");
    more.append(drawing("0 0 20 20", "M4 10h.01M10 10h.01M16 10h.01"));
    more.setAttribute("aria-label", `Rename or move ${name}`);
    more.onclick = () => openMenu(title, title.subject);
    head.append(more);
  }
  box.append(head);
  if (!unfolded) return false;

  if (adding === place) box.append(adder(`Add to ${name}`, (label) => ({ op: "add", group: group.name, section, label })));
  if (isGoals && !items.length) box.append(make("p", "hint", "Tap + to add something you want to do every day."));
  if (!section && !items.length && away.size) {
    box.append(make("p", "hint", `Anyone you've ticked on ${REGULAR_DAYS} days in the last year shows here. Search for everyone else.`));
  }
  const list = make("div", isGoals ? "list" : "list items");
  for (const item of items) {
    const button = isGoals ? goalButton(group, item) : activityButton(group, item);
    if (away.has(item)) button.classList.add("off");
    list.append(button);
  }
  box.append(list);
  if (editing && section && !items.length) {
    box.append(plainButton("Remove group", () => editActivities({ op: "remove_section", group: group.name, section })));
  }
  return true;
}

function foldButton(name, place, unfolded) {
  const fold = make("button", "round fold");
  fold.append(drawing("0 0 20 20", "M5 12.5 10 7.5 15 12.5"));
  fold.dataset.place = place;
  fold.setAttribute("aria-label", name);
  fold.setAttribute("aria-expanded", String(unfolded));
  fold.onclick = () => {
    if (unfolded) folded.add(place);
    else folded.delete(place);
    adding = null;
    storeFolded();
    renderGroups();
    [...document.querySelectorAll(".fold")].find((other) => other.dataset.place === place)?.focus();
  };
  return fold;
}

// The numbers beside headings, kept right without redrawing everything on each tap.
const counters = new Map();
function recount() {
  for (const [node, count] of counters) {
    if (node.isConnected) count();
    else counters.delete(node);
  }
}

function toggle(key, name) {
  const names = entry.activities[key] || [];
  const on = !names.includes(name);
  entry.activities[key] = on ? [...names, name] : names.filter((other) => other !== name);
  recount();
  changed();
  return on;
}

function streakText({ name, carried }, done) {
  const counts = done || isCovered(carried, entry.day);
  const days = (streaks[name] || 0) + (counts ? 1 : 0);
  if (!counts && entry.day < now.day) return "Not ticked";
  return days ? `${days}-day streak` : "Start your streak";
}

const isTicked = (group, item) => (entry.activities[group.key] || []).includes(item.name);

function goalButton(group, item) {
  const button = make("button", "goal");
  const words = make("span", "words");
  const streak = make("span", "small", streakText(item, isTicked(group, item)));
  words.append(make("span", "", item.name), streak);
  const tick = make("span", "tick");
  tick.append(drawing("0 0 20 20", "M5 10.5 8.5 14 15 6.5"));
  button.append(tick, make("span", "icon", item.icon), words);
  return tappable(button, group, item, (on) => { streak.textContent = streakText(item, on); });
}

function activityButton(group, item) {
  const button = make("button", "item");
  button.append(
    make("span", item.icon ? "disc" : "disc letter", item.icon || [...item.name][0].toUpperCase()),
    make("span", "", item.name),
  );
  return tappable(button, group, item);
}

// Tapping ticks it, or opens it for changes while editing.
function tappable(button, group, item, after) {
  button.classList.toggle("off", Boolean(item.hidden));
  if (item.aliases) button.subject = { group, item }; // not for names that are no longer on the list
  if (editing) {
    button.setAttribute("aria-label", `Edit ${item.name}`);
    button.onclick = () => openEditor(group, item);
    return button;
  }
  button.setAttribute("aria-pressed", String(isTicked(group, item)));
  button.onclick = () => {
    const on = toggle(group.key, item.name);
    button.setAttribute("aria-pressed", String(on));
    after?.(on);
  };
  return button;
}

// ---------- the catalogue: everything in a group, hidden or not ----------

let browsing = null; // the key of the group on show

async function openCatalogue(key) {
  browsing = key;
  $("search").value = "";
  renderCatalogue();
  $("catalogue").showModal();
  $("catalogue").scrollTop = 0;
  await sync();
  const latest = await api(`/api/catalogue?group=${encodeURIComponent(key)}`).catch(() => null);
  if (!latest) return;
  const news = JSON.stringify(seen[key]) !== JSON.stringify(latest);
  seen[key] = latest;
  if (news && browsing === key && $("catalogue").open) renderCatalogue();
}

// Names from entries that aren't on a group's list, most often picked first.
function unlisted(group) {
  return Object.entries(seen[group.key] || {}).filter(([name]) => !resolve(group, name))
    .sort(([, a], [, b]) => b.days - a.days)
    .map(([name]) => ({ icon: "", name, aliases: [], hidden: false, unlisted: true }));
}

function renderCatalogue() {
  const group = groups.find((g) => g.key === browsing);
  if (!group) return $("catalogue").close();
  $("catalogue-title").textContent = group.name;
  $("search").placeholder = `Search or add to ${group.name}`;
  $("search").setAttribute("aria-label", $("search").placeholder);
  const typed = $("search").value.trim();
  const box = $("found");
  box.replaceChildren();
  const away = peopleAway(group);
  const others = unlisted(group);
  const when = pickedIn(group);
  if (typed && !resolve(group, typed) && !others.some(({ name }) => name.toLowerCase() === typed.toLowerCase())) {
    box.append(plainButton(`Add “${typed}”`, async () => {
      if (await editActivities({ op: "add", group: group.name, label: typed })) {
        $("search").value = "";
        renderCatalogue();
      }
    }));
  }
  if (typed) {
    const matches = inOrder(group, [...group.items, ...others])
      .map((item) => ({ item, fit: nameFit(typed, [item.name, ...item.aliases]), days: when(item)?.days || 0 }))
      .filter((match) => match.fit < Infinity)
      .sort((a, b) => a.fit - b.fit || (isKind(group, "games") ? 0 : b.days - a.days));
    for (const { item } of matches) box.append(catalogueRow(group, item, away, when(item)));
    return;
  }
  const part = (title, items) => {
    if (title && items.length) box.append(make("h3", "", title));
    for (const item of inOrder(group, items)) box.append(catalogueRow(group, item, away, when(item)));
  };
  for (const section of ["", ...group.sections]) part(section, group.items.filter((item) => item.section === section));
  part("In your entries, but not on this list", others);
}

function catalogueRow(group, item, away, picked) {
  const row = make("div", "row");
  const button = make("button", "goal");
  const words = make("span", "words");
  const facts = [
    item.aliases.length && `also ${item.aliases.join(", ")}`,
    item.hidden ? "hidden" : away.has(item) && "put away",
    picked && `${count(picked.days, "day")}, last ${format(picked.last, { day: "numeric", month: "short", year: "numeric" })}`,
  ].filter(Boolean);
  words.append(make("span", "", item.name), make("span", "small", facts.join(" · ")));
  const tick = make("span", "tick");
  tick.append(drawing("0 0 20 20", "M5 10.5 8.5 14 15 6.5"));
  button.append(tick, make("span", "icon", item.icon), words);
  button.setAttribute("aria-pressed", String(isTicked(group, item)));
  button.onclick = async () => {
    const on = toggle(group.key, item.name);
    button.setAttribute("aria-pressed", String(on));
    renderGroups();
    // Someone who's around again belongs on the list, so they can be edited, and tapped once they're a regular.
    if (on && item.unlisted && entry.day === now.day) await addToList();
  };
  const addToList = () => editActivities({ op: "add", group: group.name, label: item.name }, false);
  if (item.unlisted) {
    const add = plainButton("Add", addToList);
    add.setAttribute("aria-label", `Add ${item.name} to the list`);
    row.append(button, add);
    return row;
  }
  const edit = plainButton("Edit", () => openEditor(group, item));
  edit.setAttribute("aria-label", `Edit ${item.name}`);
  row.append(button, edit);
  return row;
}

// ---------- changing one thing ----------

function openEditor(group, item) {
  $("editor-title").textContent = item.name;
  $("item-icon").value = item.icon;
  $("item-name").value = item.name;
  $("item-aliases").value = item.aliases.join(", ");
  $("item-hidden").checked = item.hidden;
  $("editor-problem").textContent = "";
  const chips = $("item-place");
  chips.replaceChildren();
  // Its own group's sections come first: moving between those is the common case.
  const others = groups.filter((g) => g.key !== group.key && g.key !== GOALS);
  const homes = group.key === GOALS ? [group] : [group, ...others];
  for (const home of homes) {
    for (const section of ["", ...home.sections]) {
      const chip = make("label", "chip");
      const radio = make("input");
      radio.type = "radio";
      radio.name = "place";
      radio.value = JSON.stringify([home.name, section]);
      radio.checked = home === group && section === item.section;
      chip.append(radio, make("span", "", section ? `${home.name}: ${section}` : home.name));
      chips.append(chip);
    }
  }
  const finish = async (change) => {
    const problem = await tryEdit(change);
    if (problem) $("editor-problem").textContent = problem;
    else $("editor").close();
  };
  $("editor-form").onsubmit = (event) => {
    event.preventDefault();
    const [home, section] = JSON.parse($("editor-form").elements.place.value);
    finish({ op: "update", group: group.name, label: item.name, item: {
      name: $("item-name").value, icon: $("item-icon").value, group: home, section,
      aliases: $("item-aliases").value.split(","), hidden: $("item-hidden").checked,
    } });
  };
  $("item-remove").onclick = () => finish({ op: "remove", group: group.name, label: item.name });
  $("editor").showModal();
}

function openGroupEditor(group, section) {
  const name = section || group.name;
  $("group-title").textContent = name;
  $("group-name").value = name;
  $("group-problem").textContent = "";
  // Groups go one level deep, so only a group with none inside can go in another.
  const others = groups.filter((g) => g !== group && g.key !== GOALS);
  const homes = [["On its own", ""], ...(section ? [[group.name, group.name]] : []),
    ...(section || !group.sections.length ? others.map((g) => [`Inside ${g.name}`, g.name]) : [])];
  if (section) homes[1][0] = `Inside ${group.name}`;
  const start = section ? group.name : "";
  $("group-place").replaceChildren(...homes.map(([text, value]) => {
    const chip = make("label", "chip");
    const radio = make("input");
    Object.assign(radio, { type: "radio", name: "home", value, checked: value === start });
    chip.append(radio, make("span", "", text));
    return chip;
  }));
  $("group-place").parentNode.hidden = homes.length === 1;
  $("group-form").onsubmit = async (event) => {
    event.preventDefault();
    const renamed = $("group-name").value.trim();
    const into = $("group-form").elements.home.value;
    let problem = "";
    let [currentGroup, currentSection] = [group.name, section];
    if (renamed !== name) {
      problem = await tryEdit({ op: "rename_group", group: currentGroup, section, item: { name: renamed } });
      if (!problem && section) currentSection = renamed;
      else if (!problem) currentGroup = renamed;
    }
    if (!problem && into !== start) {
      problem = await tryEdit({ op: "nest_group", group: currentGroup, section: currentSection, item: { into } });
    }
    if (!problem) return $("group-editor").close();
    $("group-problem").textContent = problem;
    // The rename may have worked, so start again from how things are now.
    if (currentGroup !== group.name || currentSection !== section) {
      openGroupEditorAgain(currentGroup, currentSection, problem);
    }
  };
  if (!$("group-editor").open) $("group-editor").showModal();
}

function openGroupEditorAgain(groupName, section, problem) {
  openGroupEditor(groups.find((g) => g.name === groupName), section);
  $("group-problem").textContent = problem;
}

function showAdder(key) {
  adding = adding === key ? null : key;
  renderGroups();
  document.querySelector(".adder input")?.focus();
}

function adder(label, changeFor) {
  const form = make("form", "adder");
  const input = make("input");
  input.setAttribute("aria-label", label);
  input.placeholder = label.startsWith("Add") ? "Name, with an emoji first if you like" : label;
  input.autocomplete = "off";
  form.append(input, make("button", "", "Add"));
  form.onsubmit = (event) => {
    event.preventDefault();
    const value = input.value.trim();
    if (value) editActivities(changeFor(value));
  };
  return form;
}

// Returns whether it worked, and puts any problem in the status line.
async function editActivities(change, tick = true) {
  const problem = await tryEdit(change, tick);
  if (problem) setStatus(problem);
  return !problem;
}

// Returns what went wrong, if anything. Adding something ticks it too, unless `tick` is false.
async function tryEdit(change, tick = true) {
  const before = new Set(groups.find((g) => g.name === change.group)?.items.map((i) => i.name));
  try {
    groups = await api("/api/activities", change);
    remember("groups", groups);
    if (change.group.toLowerCase() === GOALS) await fetchMonth().catch(() => {});
  } catch (error) {
    if (error.status) return error.message;
    if (change.op !== "add") return "You need to be online to change that.";
    addHere(change);
    additions = [...additions, change];
    remember("additions", additions);
    remember("groups", groups);
    clearTimeout(syncTimer);
    syncTimer = setTimeout(sync, 4000);
  }
  adding = null;
  settleAll();
  const group = groups.find((g) => g.name === change.group);
  if (change.op === "add" && group.key !== GOALS) {
    const item = group.items.find((i) => !before.has(i.name)) || resolve(group, change.label);
    // Adding something while writing means it happened today, so tick it too.
    if (item && tick && !editing && !isTicked(group, item)) toggle(group.key, item.name);
  }
  if (entry.day >= server.from) streaks = countStreaks(entry.day);
  renderGroups();
  if ($("catalogue").open) renderCatalogue();
  return "";
}

// Adds to the list on this device only. The server does it properly when it hears about it.
function addHere(change) {
  let group = groups.find((g) => g.name === change.group);
  if (!group) {
    group = { name: change.group, key: change.group.toLowerCase(), aliases: [], sections: [], items: [] };
    groups.push(group);
  }
  const label = change.label.replace(/(\s*(\(hidden\)|\(aka [^()]*\)|\[[^\]]*\]))+$/, "") || change.label;
  const [, icon, name] = label.match(/^(\p{Extended_Pictographic}\S*)\s+(.+)$/u) || [null, "", label];
  if (!resolve(group, name)) {
    group.items.push({ icon, name, aliases: [], hidden: false, carried: null, section: change.section || "" });
  }
}

// ---------- wiring ----------

for (let n = 1; n <= 10; n += 1) {
  const button = make("button", `mood-${n}`, String(n));
  button.onclick = () => {
    entry.rating = entry.rating === String(n) ? "" : String(n);
    renderRating();
    changed();
  };
  $("rating").append(button);
}
$("text").oninput = () => {
  if (recordEdit(edits, entry.text, $("text").value, Date.now())) storeEdits();
  editText($("text").value);
};
$("text-undo").onclick = () => goTo(stepBack(edits, entry.text));
$("text-redo").onclick = () => goTo(stepForward(edits, entry.text, Date.now()));
// Keeps the cursor in the box, so a phone's keyboard stays up.
for (const id of ["text-undo", "text-redo"]) $(id).onmousedown = (event) => event.preventDefault();
$("written").onchange = () => {
  if (!$("written").value) return renderTime();
  entry.written = $("written").value.slice(0, 16).replace("T", " ");
  renderTime();
  changed();
};
$("written").onclick = () => {
  try {
    $("written").showPicker();
  } catch { /* older browsers open it themselves */ }
};
$("search").oninput = () => {
  renderCatalogue();
  $("catalogue").scrollTop = 0;
};
$("search").onkeydown = (event) => {
  if (event.key === "Enter") $("search").blur(); // puts the keyboard away
};
for (const button of document.querySelectorAll("[data-close]")) button.onclick = () => button.closest("dialog").close();
$("song").oninput = () => {
  entry.song = $("song").value;
  changed();
};
$("song").onkeydown = (event) => {
  if (event.key === "Enter") $("song").blur();
};
for (const button of $("tabs").children) button.onclick = () => showTab(button.dataset.tab);
for (const button of $("stats-pages").children) button.onclick = () => showTab(button.dataset.page);
$("trophies").onclick = () => showTab("achievements");
$("edit").onclick = () => {
  editing = !editing;
  adding = null;
  renderGroups();
};
$("prev").onclick = () => (overviewing() ? movePeriod(-1) : entry && open(shift(entry.day, -1)));
$("next").onclick = () => (overviewing() ? movePeriod(1) : entry && open(shift(entry.day, 1)));
$("picker").onclick = () => {
  try {
    $("picker").showPicker();
  } catch { /* older browsers open it themselves */ }
};
$("picker").onchange = () => {
  const day = $("picker").value;
  if (day && overviewing()) lookAt(period.span, day > now.day ? now.day : day);
  else if (day && entry) open(day);
};
$("away").firstElementChild.onclick = () => open(now.day);
$("problem").lastElementChild.onclick = () => retry?.();
$("night").lastElementChild.onclick = () => {
  sleeps[now.calendar] = { slept: !now.slept, at: stamp(new Date()) };
  remember("sleeps", sleeps);
  now = today();
  open(now.day);
};
$("joined").lastElementChild.onclick = () => {
  if (!joined.includes(entry.day)) return open(joined[0]);
  joined = joined.filter((day) => day !== entry.day);
  remember("joined", joined);
  renderNotices();
};
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible") return refresh();
  const draft = drafts.get(entry?.day);
  if (!draft || syncing) return;
  const { tried = [], ...sent } = draft;
  draft.tried = [...tried, content(sent)].slice(-5);
  storeDraft(draft);
  api("/api/entry", { ...sent, by: device }, true).catch(() => {});
});
window.addEventListener("online", refresh);

// Browsers only allow this over HTTPS or on localhost. Without it the page still works, but
// it can't be opened with no signal.
let worker = null;
let outdated = false; // a newer page has been fetched and is used from the next load
if (navigator.serviceWorker) {
  const first = !navigator.serviceWorker.controller;
  navigator.serviceWorker.register("/worker").then((registration) => { worker = registration; }).catch(() => {});
  navigator.serviceWorker.addEventListener("controllerchange", () => { outdated = !first; });
}
navigator.storage?.persist?.().catch(() => {}); // ask not to be cleared when space runs low

setUpTimeline();
setUpContacts();
setUpNotes();
dropOldEdits();
recallFacts();
recallOverviews();
recallTrends();
setUpAsk();
setUpReturn();
recallAchievements();
start();
