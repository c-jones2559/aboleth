"use strict";

const $ = (id) => document.getElementById(id);
const TZ = Intl.DateTimeFormat().resolvedOptions().timeZone;
const DRAFT = "aboleth-draft-";

let now = null; // what the server says about today
let groups = []; // [{name, key, items: [{icon, name}]}]
let entry = null; // the day on screen
let dirty = false; // the screen has changes the server hasn't confirmed
let edits = 0; // counts changes, to notice typing during a save
let saving = null; // the save in progress, if any
let saveTimer = 0;
let retryDelay = 0;
let theirs = null; // the other version, while a conflict is showing
let editing = false; // removing activities
let adding = null; // key of the group being added to, or "" for a new group
let loadCount = 0;
let retry = null;

// ---------- talking to the server ----------

class ServerError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

async function api(path, body, keepalive = false) {
  const response = await fetch(path, body && {
    method: "POST",
    keepalive,
    headers: { "X-Aboleth": "1", "Content-Type": "application/json" },
    body: JSON.stringify({ ...body, tz: TZ }),
  });
  if (response.status === 401) {
    location.replace("/login");
    throw new ServerError(401, "Sign in again.");
  }
  const data = await response.json();
  if (!response.ok) throw new ServerError(response.status, data.error);
  return data;
}

const getNow = () => api(`/api/now?tz=${encodeURIComponent(TZ)}`);
const getEntry = (day) => api(`/api/entry?day=${day}`);

// ---------- drafts: a copy on this device until the server has it ----------

function storeDraft() {
  try {
    localStorage.setItem(DRAFT + entry.day, JSON.stringify(entry));
  } catch { /* storage full or blocked; the server copy still works */ }
}

function readDraft(day) {
  try {
    return JSON.parse(localStorage.getItem(DRAFT + day));
  } catch {
    return null;
  }
}

function dropDraft(day) {
  try {
    localStorage.removeItem(DRAFT + day);
  } catch { /* nothing stored */ }
}

function content(e) {
  const activities = Object.entries(e.activities).filter(([, names]) => names.length).sort();
  return JSON.stringify([e.rating, e.song.trim(), e.text.replace(/^\n+|\n+$/g, ""), activities]);
}
const same = (a, b) => content(a) === content(b);

// ---------- saving ----------

function changed() {
  dirty = true;
  edits += 1;
  storeDraft();
  if (theirs) return;
  setStatus("Saving…");
  clearTimeout(saveTimer);
  saveTimer = setTimeout(save, 800);
}

async function save() {
  clearTimeout(saveTimer);
  if (saving) await saving;
  if (!dirty || theirs) return;
  saving = sendEntry();
  await saving;
  saving = null;
}

async function sendEntry() {
  const target = entry;
  const sent = structuredClone(entry);
  const editsWhenSent = edits;
  try {
    const saved = await api("/api/entry", sent);
    target.version = saved.version;
    target.written = saved.written;
    retryDelay = 0;
    if (entry !== target) return;
    if (edits === editsWhenSent) {
      dirty = false;
      dropDraft(target.day);
      setStatus(saved.version ? "Saved" : "");
    } else {
      storeDraft();
      saveTimer = setTimeout(save, 800);
    }
  } catch (error) {
    if (entry !== target) return;
    if (error.status === 409) return handleConflict(target, sent);
    if (error.status === 401) return;
    retryDelay = Math.min((retryDelay || 2000) * 2, 60000);
    saveTimer = setTimeout(save, retryDelay);
    setStatus(error.status ? `Not saved: ${error.message}` : "Can't reach the server. Kept on this device, will retry.");
  }
}

async function handleConflict(target, sent) {
  let other;
  try {
    other = await getEntry(target.day);
  } catch {
    saveTimer = setTimeout(save, 5000);
    return setStatus("Can't reach the server. Kept on this device, will retry.");
  }
  if (entry !== target) return;
  if (same(other, sent)) {
    // Our own earlier save got through but its answer didn't.
    target.version = other.version;
    saveTimer = setTimeout(save, 0);
    return;
  }
  theirs = other;
  setStatus("Not saved yet");
  renderNotices();
}

// Send drafts left over from days that aren't on screen.
async function sendOldDrafts() {
  let days = [];
  try {
    days = Object.keys(localStorage).filter((k) => k.startsWith(DRAFT)).map((k) => k.slice(DRAFT.length));
  } catch { /* storage blocked */ }
  for (const day of days) {
    const draft = readDraft(day);
    if (!draft || day === entry?.day) continue;
    try {
      await api("/api/entry", draft);
      if (day !== entry?.day) dropDraft(day);
    } catch { /* a conflict is offered when that day is opened; anything else retries later */ }
  }
}

// ---------- opening a day ----------

async function open(day) {
  await save();
  const mine = ++loadCount;
  retry = () => open(day);
  $("main").inert = true;
  let loaded;
  try {
    loaded = await getEntry(day);
  } catch (error) {
    if (mine === loadCount) showProblem(error);
    return;
  }
  if (mine !== loadCount) return;
  clearTimeout(saveTimer);
  entry = loaded;
  dirty = false;
  theirs = null;
  retry = null;
  const draft = readDraft(day);
  if (draft && same(draft, loaded)) dropDraft(day);
  else if (draft) {
    entry = draft;
    dirty = true;
    edits += 1;
    if (draft.version === loaded.version) saveTimer = setTimeout(save, 0);
    else theirs = loaded;
  }
  setStatus(dirty ? "Not saved yet" : entry.version ? "Saved" : "");
  render();
  $("main").inert = false;
}

function showProblem(error) {
  $("problem").hidden = false;
  $("problem").firstElementChild.textContent =
    error.status ? error.message : "Can't reach the server.";
}

async function start() {
  retry = start;
  $("problem").hidden = true;
  try {
    [now, groups] = await Promise.all([getNow(), api("/api/activities")]);
  } catch (error) {
    return showProblem(error);
  }
  await open(now.day);
  sendOldDrafts();
}

// Coming back to the page: move on if a new day has started and nothing is half-written.
async function refresh() {
  if (!now || !entry) return;
  const wasOnToday = entry.day === now.day;
  try {
    now = await getNow();
  } catch {
    return;
  }
  if (dirty) save();
  else if (wasOnToday && entry.day !== now.day) return open(now.day);
  else {
    const shown = entry;
    const latest = await getEntry(shown.day).catch(() => null);
    if (latest && entry === shown && !dirty && latest.version !== shown.version) return open(shown.day);
  }
  renderNotices();
  sendOldDrafts();
}

// ---------- drawing ----------

const asDate = (day) => new Date(`${day}T12:00:00Z`);
const format = (day, options) => asDate(day).toLocaleDateString("en-GB", { timeZone: "UTC", ...options });
const shift = (day, by) => new Date(asDate(day).getTime() + by * 86400000).toISOString().slice(0, 10);

function make(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function setStatus(text) {
  $("status").textContent = text;
}

function render() {
  const thisYear = entry.day.slice(0, 4) === now.calendar.slice(0, 4);
  $("title").textContent = format(entry.day, {
    weekday: "long", day: "numeric", month: "long", ...(thisYear ? {} : { year: "numeric" }),
  });
  $("picker").value = entry.day;
  $("text").value = entry.text;
  $("text").parentNode.dataset.text = entry.text;
  $("song").value = entry.song;
  renderRating();
  renderGroups();
  renderNotices();
}

function renderNotices() {
  $("problem").hidden = true;
  $("conflict").hidden = !theirs;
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
  for (const button of $("rating").children) {
    button.setAttribute("aria-pressed", String(button.textContent === entry.rating));
  }
}

function renderGroups() {
  const box = $("groups");
  box.replaceChildren();
  box.classList.toggle("editing", editing);
  $("edit").textContent = editing ? "Done" : "Edit activities";
  for (const group of groups) {
    const section = make("section", "group");
    const heading = make("h2", "", group.name);
    if (editing && !group.items.length) {
      const remove = make("button", "plain", "Remove group");
      remove.onclick = () => editActivities({ op: "remove_group", group: group.name });
      heading.append(remove);
    }
    const items = make("div", "items");
    const chosen = entry.activities[group.key] || [];
    const known = new Set(group.items.map((item) => item.name));
    // Names on this entry that have since been taken off the list still show.
    const extra = editing ? [] : chosen.filter((name) => !known.has(name)).map((name) => ({ icon: "", name }));
    for (const item of [...group.items, ...extra]) items.append(activityButton(group, item, chosen));
    const add = make("button", "item new");
    add.append(make("span", "disc", "+"), make("span", "", "Add"));
    add.setAttribute("aria-label", `Add to ${group.name}`);
    add.onclick = () => showAdder(group.key);
    items.append(add);
    section.append(heading, items);
    if (adding === group.key) section.append(adder(`Add to ${group.name}`, { op: "add", group: group.name }));
    box.append(section);
  }
  if (editing) {
    if (adding === "") box.append(adder("New group name", { op: "add_group" }));
    else {
      const more = make("button", "plain", "Add a group");
      more.onclick = () => showAdder("");
      box.append(more);
    }
  }
}

function activityButton(group, item, chosen) {
  const button = make("button", "item");
  button.append(
    make("span", item.icon ? "disc" : "disc letter", item.icon || [...item.name][0].toUpperCase()),
    make("span", "", item.name),
  );
  if (editing) {
    button.setAttribute("aria-label", `Remove ${item.name}`);
    button.onclick = () => editActivities({ op: "remove", group: group.name, label: item.name });
    return button;
  }
  button.setAttribute("aria-pressed", String(chosen.includes(item.name)));
  button.onclick = () => {
    const names = entry.activities[group.key] || [];
    const on = !names.includes(item.name);
    entry.activities[group.key] = on ? [...names, item.name] : names.filter((name) => name !== item.name);
    button.setAttribute("aria-pressed", String(on));
    changed();
  };
  return button;
}

function showAdder(key) {
  adding = adding === key ? null : key;
  renderGroups();
  $("groups").querySelector(".adder input")?.focus();
}

function adder(label, change) {
  const form = make("form", "adder");
  const input = make("input");
  input.setAttribute("aria-label", label);
  input.placeholder = change.op === "add" ? "Name, with an emoji first if you like" : label;
  input.autocomplete = "off";
  form.append(input, make("button", "", "Add"));
  form.onsubmit = (event) => {
    event.preventDefault();
    const value = input.value.trim();
    if (!value) return;
    editActivities(change.op === "add" ? { ...change, label: value } : { ...change, group: value });
  };
  return form;
}

async function editActivities(change) {
  const before = new Set(groups.find((g) => g.name === change.group)?.items.map((i) => i.name));
  try {
    groups = await api("/api/activities", change);
  } catch (error) {
    return setStatus(error.status ? error.message : "Can't reach the server, so the list wasn't changed.");
  }
  adding = null;
  if (change.op === "add" && !editing) {
    // Adding something while writing means it happened today, so select it too.
    const group = groups.find((g) => g.name === change.group);
    const added = group?.items.find((item) => !before.has(item.name));
    if (added) {
      entry.activities[group.key] = [...(entry.activities[group.key] || []), added.name];
      changed();
    }
  }
  renderGroups();
}

// ---------- wiring ----------

for (let n = 1; n <= 10; n += 1) {
  const button = make("button", "", String(n));
  button.onclick = () => {
    entry.rating = entry.rating === String(n) ? "" : String(n);
    renderRating();
    changed();
  };
  $("rating").append(button);
}
$("text").oninput = () => {
  entry.text = $("text").value;
  $("text").parentNode.dataset.text = entry.text;
  changed();
};
$("song").oninput = () => {
  entry.song = $("song").value;
  changed();
};
$("song").onkeydown = (event) => {
  if (event.key === "Enter") $("song").blur();
};
$("edit").onclick = () => {
  editing = !editing;
  adding = null;
  renderGroups();
};
$("prev").onclick = () => entry && open(shift(entry.day, -1));
$("next").onclick = () => entry && open(shift(entry.day, 1));
$("picker").onclick = () => {
  try {
    $("picker").showPicker();
  } catch { /* older browsers open it themselves */ }
};
$("picker").onchange = () => entry && $("picker").value && open($("picker").value);
$("away").firstElementChild.onclick = () => open(now.day);
$("problem").lastElementChild.onclick = () => retry?.();
$("night").lastElementChild.onclick = async () => {
  try {
    now = await api("/api/slept", { slept: !now.slept });
  } catch (error) {
    return setStatus(error.status ? error.message : "Can't reach the server.");
  }
  open(now.day);
};
$("keep-mine").onclick = () => {
  entry.version = theirs.version;
  theirs = null;
  renderNotices();
  save();
};
$("take-theirs").onclick = () => {
  dropDraft(entry.day);
  entry = theirs;
  theirs = null;
  dirty = false;
  setStatus("Saved");
  render();
};
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible") refresh();
  else if (dirty && !saving && !theirs) api("/api/entry", entry, true).catch(() => {});
});
window.addEventListener("online", refresh);

start();
