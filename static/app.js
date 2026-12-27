"use strict";

const $ = (id) => document.getElementById(id);
const TZ = Intl.DateTimeFormat().resolvedOptions().timeZone;
const DRAFT = "aboleth-draft-";
const FOLDED = "aboleth-folded";
const GOALS = "goals"; // the group that is ticked daily and keeps streaks

let now = null; // what the server says about today
let groups = []; // [{name, key, sections: [name], items: [{icon, name, aliases, hidden, section}]}]
let streaks = {}; // {goal name: days in a row, up to the day before the one on screen}
let folded = readFolded(); // places folded away on this device
let entry = null; // the day on screen
let dirty = false; // the screen has changes the server hasn't confirmed
let edits = 0; // counts changes, to notice typing during a save
let saving = null; // the save in progress, if any
let saveTimer = 0;
let retryDelay = 0;
let theirs = null; // the other version, while a conflict is showing
let editing = false; // changing the lists instead of tapping them
let adding = null; // place being added to (see placeOf), or "" for a new group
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
const getStreaks = (day) => api(`/api/streaks?day=${day}`);

// ---------- which groups are folded, remembered on this device ----------

function readFolded() {
  try {
    return new Set(JSON.parse(localStorage.getItem(FOLDED)) || []);
  } catch {
    return new Set();
  }
}

function storeFolded() {
  try {
    localStorage.setItem(FOLDED, JSON.stringify([...folded]));
  } catch { /* they'll just open unfolded next time */ }
}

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
// An entry the server hasn't stamped yet has no time, which isn't a difference.
const same = (a, b) => content(a) === content(b)
  && (!a.written || !b.written || a.written === b.written);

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
    if (saved.version && target.written === sent.written) target.written = saved.written;
    retryDelay = 0;
    if (entry !== target) return;
    renderTime();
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
  let loaded, counts;
  try {
    [loaded, counts] = await Promise.all([getEntry(day), getStreaks(day)]);
  } catch (error) {
    if (mine === loadCount) showProblem(error);
    return;
  }
  if (mine !== loadCount) return;
  clearTimeout(saveTimer);
  entry = loaded;
  streaks = counts;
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
  renderTime();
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
  $("rating").classList.toggle("rated", [...$("rating").children].some((b) => b.textContent === entry.rating));
  for (const button of $("rating").children) {
    button.setAttribute("aria-pressed", String(button.textContent === entry.rating));
  }
}

function renderTime() {
  const pad = (n) => String(n).padStart(2, "0");
  const d = new Date();
  const local = `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
  // A time typed into the file by hand might not be one the picker understands.
  const [, day, time] = (entry.written || local).match(/^(\d{4}-\d\d-\d\d) (\d\d:\d\d)$/) || [];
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

function renderGroups() {
  const box = $("groups");
  box.replaceChildren();
  $("main").classList.toggle("editing", editing);
  $("edit").textContent = editing ? "Done" : "Edit activities and goals";
  for (const group of groups) if (group.key !== GOALS) box.append(groupCard(group));
  if (editing) {
    if (adding === "") box.append(adder("New group name", (name) => ({ op: "add_group", group: name })));
    else box.append(plainButton("Add a group", () => showAdder("")));
  }
  const goals = groups.find((g) => g.key === GOALS) || { name: "Goals", key: GOALS, sections: [], items: [] };
  $("goals").replaceChildren(groupCard(goals));
}

function plainButton(text, action) {
  const button = make("button", "plain", text);
  button.onclick = action;
  return button;
}

// What to show: hidden things only when editing or ticked, plus names on this entry
// that have since been taken off the list.
function shownItems(group, section) {
  const chosen = entry.activities[group.key] || [];
  const items = group.items.filter((item) => item.section === section
    && (editing || !item.hidden || chosen.includes(item.name)));
  if (section || editing) return items;
  const known = new Set(group.items.map((item) => item.name));
  return [...items, ...chosen.filter((name) => !known.has(name)).map((name) => ({ icon: "", name }))];
}

function groupCard(group) {
  const card = make("section", "group");
  card.dataset.key = group.key;
  const buttons = [];
  if (group.items.length) {
    const find = make("button", "round");
    find.append(drawing("0 0 20 20", "M9 3.5a5.5 5.5 0 1 0 0 11a5.5 5.5 0 1 0 0-11M13 13l4 4"));
    find.setAttribute("aria-label", `${group.name} catalogue`);
    find.onclick = () => openCatalogue(group.key);
    buttons.push(find);
  }
  if (!foldable(card, "h2", group, "", buttons)) return card;
  for (const section of group.sections) {
    const part = make("div", "section");
    foldable(part, "h3", group, section, []);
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

// Fills `box` with a heading, its buttons and its items. Returns whether it's unfolded.
function foldable(box, level, group, section, buttons) {
  const place = placeOf(group, section);
  const name = section || group.name;
  const unfolded = editing || adding === place || !folded.has(place);
  const items = shownItems(group, section);
  const title = make(level, "", name);
  const tally = make("span", "tally");
  const count = () => {
    const chosen = entry.activities[group.key] || [];
    // A group's own count takes in its sections, since folding it hides them too.
    const names = section ? group.items.filter((i) => i.section === section).map((i) => i.name) : chosen;
    const ticked = names.filter((n) => chosen.includes(n)).length;
    if (group.key === GOALS) tally.textContent = items.length ? `${ticked}/${items.length}` : "";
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
  if (!editing) head.append(foldButton(name, place, unfolded));
  box.append(head);
  if (!unfolded) return false;

  if (adding === place) box.append(adder(`Add to ${name}`, (label) => ({ op: "add", group: group.name, section, label })));
  const body = make("div", group.key === GOALS ? "" : "items");
  for (const item of items) body.append(group.key === GOALS ? goalButton(group, item) : activityButton(group, item));
  if (items.length) box.append(body);
  else if (group.key === GOALS) box.append(make("p", "hint", "Tap + to add something you want to do every day."));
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

function streakText(name, done) {
  const days = (streaks[name] || 0) + (done ? 1 : 0);
  if (!done && entry.day < now.day) return "Not ticked";
  return days ? `${days}-day streak` : "Start your streak";
}

const isTicked = (group, item) => (entry.activities[group.key] || []).includes(item.name);

function goalButton(group, item) {
  const button = make("button", "goal");
  const words = make("span", "words");
  const streak = make("span", "small", streakText(item.name, isTicked(group, item)));
  words.append(make("span", "", item.name), streak);
  const tick = make("span", "tick");
  tick.append(drawing("0 0 20 20", "M5 10.5 8.5 14 15 6.5"));
  button.append(tick, make("span", "icon", item.icon), words);
  return tappable(button, group, item, (on) => { streak.textContent = streakText(item.name, on); });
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

let browsing = null; // {key, seen: {name: {days, last}}}

async function openCatalogue(key) {
  browsing = { key, seen: {} };
  const mine = browsing;
  $("search").value = "";
  renderCatalogue();
  $("catalogue").showModal();
  await save();
  const seen = await api(`/api/catalogue?group=${encodeURIComponent(key)}`).catch(() => null);
  if (browsing !== mine || !seen) return;
  mine.seen = seen;
  renderCatalogue();
}

const plain = (text) => text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();

function renderCatalogue() {
  const group = groups.find((g) => g.key === browsing.key);
  if (!group) return $("catalogue").close();
  $("catalogue-title").textContent = group.name;
  $("search").placeholder = `Search or add to ${group.name}`;
  $("search").setAttribute("aria-label", $("search").placeholder);
  const typed = $("search").value.trim();
  const box = $("found");
  box.replaceChildren();
  const matches = group.items.filter((item) => [item.name, ...item.aliases].some((n) => plain(n).includes(plain(typed))));
  if (typed && !resolve(group, typed)) {
    box.append(plainButton(`Add “${typed}”`, async () => {
      if (await editActivities({ op: "add", group: group.name, label: typed })) {
        $("search").value = "";
        renderCatalogue();
      }
    }));
  }
  for (const section of ["", ...group.sections]) {
    const items = matches.filter((item) => item.section === section);
    if (!items.length) continue;
    if (section) box.append(make("h3", "", section));
    for (const item of items) box.append(catalogueRow(group, item));
  }
}

function catalogueRow(group, item) {
  const row = make("div", "row");
  const button = make("button", "goal");
  const words = make("span", "words");
  const seen = browsing.seen[item.name];
  const facts = [
    item.aliases.length && `also ${item.aliases.join(", ")}`,
    item.hidden && "hidden",
    seen && `${seen.days} ${seen.days === 1 ? "day" : "days"}, last ${format(seen.last, { day: "numeric", month: "short", year: "numeric" })}`,
  ].filter(Boolean);
  words.append(make("span", "", item.name), make("span", "small", facts.join(" · ")));
  const tick = make("span", "tick");
  tick.append(drawing("0 0 20 20", "M5 10.5 8.5 14 15 6.5"));
  button.append(tick, make("span", "icon", item.icon), words);
  button.setAttribute("aria-pressed", String(isTicked(group, item)));
  button.onclick = () => {
    button.setAttribute("aria-pressed", String(toggle(group.key, item.name)));
    renderGroups();
  };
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

function resolve(group, name) {
  const wanted = name.toLowerCase();
  return group.items.find((item) => item.name === name)
    || group.items.find((item) => item.name.toLowerCase() === wanted)
    || group.items.find((item) => item.aliases.some((alias) => alias.toLowerCase() === wanted));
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
async function editActivities(change) {
  const problem = await tryEdit(change);
  if (problem) setStatus(problem);
  return !problem;
}

// Returns what went wrong, if anything.
async function tryEdit(change) {
  const before = new Set(groups.find((g) => g.name === change.group)?.items.map((i) => i.name));
  try {
    groups = await api("/api/activities", change);
    streaks = await getStreaks(entry.day).catch(() => streaks);
  } catch (error) {
    return error.status ? error.message : "Can't reach the server, so the list wasn't changed.";
  }
  adding = null;
  for (const group of groups) {
    // Something renamed keeps its old name as an alias, so follow it.
    const names = entry.activities[group.key];
    if (names) entry.activities[group.key] = [...new Set(names.map((name) => resolve(group, name)?.name || name))];
  }
  const group = groups.find((g) => g.name === change.group);
  if (change.op === "update" && change.item.group !== change.group) {
    // Moved to another group: take today's tick along. Earlier days keep theirs where it was.
    const names = entry.activities[group.key] || [];
    const target = groups.find((g) => g.name === change.item.group);
    const item = resolve(target, change.item.name.trim());
    if (names.includes(change.label) && item) {
      entry.activities[group.key] = names.filter((name) => name !== change.label);
      if (!isTicked(target, item)) toggle(target.key, item.name);
    }
  }
  if (change.op === "add" && !editing && group.key !== GOALS) {
    // Adding something while writing means it happened today, so tick it too.
    const item = group.items.find((i) => !before.has(i.name)) || resolve(group, change.label);
    if (item && !isTicked(group, item)) toggle(group.key, item.name);
  }
  renderGroups();
  if ($("catalogue").open) renderCatalogue();
  return "";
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
  entry.text = $("text").value;
  $("text").parentNode.dataset.text = entry.text;
  changed();
};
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
$("search").oninput = renderCatalogue;
for (const button of document.querySelectorAll("[data-close]")) button.onclick = () => button.closest("dialog").close();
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
