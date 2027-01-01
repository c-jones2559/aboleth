"use strict";
// The Settings tab. The choices are kept on the server (settings.py), so they count on every device and
// for what runs at night. Loaded before app.js, whose helpers these functions use.

const FOR_CLAUDE = [
  ["spending", "Spending", "What you paid and where"],
  ["health", "Health", "Sleep, steps, heart rate and workouts"],
  ["discord", "Discord", "Who you messaged, calls and what was said"],
  ["whatsapp", "WhatsApp", "Who you messaged and what was said"],
  ["instagram", "Instagram", "Who you messaged and what was said"],
  ["notes", "Notes on collected things", "What you added to a payment, a song and so on"],
];
const SECTION_NAMES = {
  status: "Where life was", summary: "Claude's summary", sleep: "Sleep", weather: "Weather", health: "Steps and workouts",
  heart: "Heart rate", calendar: "Calendar", reminders: "Reminders done", places: "Where you went", spending: "Spending",
  watching: "Films and TV", music: "Music", games: "Games", github: "GitHub", files: "Nextcloud files", whatsapp: "WhatsApp", instagram: "Instagram", discord: "Discord",
};
const OLD_A_NIGHT = [0, 25, 50, 100, 150, 200, 300, 400, 500];
const BACKUP_LATE = 36 * 3600; // seconds

let settingsPage = null; // what the server last said
let settingsProblem = "";
let sectionsOpen = false;
const settling = () => !$("settings").hidden;

// The page's own choices, which work without a signal too. Everything shows until the server has said otherwise.
const choices = () => ({ hidden: [], fun_facts: true, on_this_day: true, ...server?.settings?.page });
const isPutAway = (section) => choices().hidden.includes(section);

function enterSettings() {
  closeLinking();
  renderHead();
  renderSettings();
  fetchSettings();
}

async function fetchSettings() {
  try {
    settingsPage = await api("/api/settings");
    rememberServer({ settings: settingsPage.settings });
    settingsProblem = "";
  } catch (error) {
    settingsProblem = error.status ? error.message : "Offline. You can change settings once you're connected again.";
  }
  renderSettings();
}

let settingsQueue = Promise.resolve(); // one at a time, so that quick taps can't overtake each other

// `change` is worked out when it's sent, since the one before it can matter.
function changeSetting(change) {
  settingsQueue = settingsQueue.then(async () => {
    try {
      const settings = await api("/api/settings", { change: change() });
      rememberServer({ settings });
      settingsPage.settings = settings;
      settingsProblem = "";
    } catch (error) {
      settingsProblem = error.status ? error.message : "That wasn't saved, because the server couldn't be reached.";
    }
    renderSettings();
    renderStreak();
    renderMemories();
  });
}

// ---------- drawing ----------

// "3 minutes ago", from a time in seconds.
function agoText(at) {
  const minutes = Math.max(0, Math.round((Date.now() / 1000 - at) / 60));
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${count(minutes, "minute")} ago`;
  if (minutes < 48 * 60) return `${count(Math.round(minutes / 60), "hour")} ago`;
  return `${count(Math.round(minutes / 1440), "day")} ago`;
}

function settingsCard(title, hint) {
  const card = make("section", "group setting-card");
  card.append(make("h2", "", title));
  if (hint) card.append(make("p", "hint", hint));
  return card;
}

function switchRow(name, detail, on, flip) {
  const button = make("button", "switch-row");
  button.setAttribute("role", "switch");
  button.setAttribute("aria-checked", String(on));
  button.dataset.name = name;
  const words = make("span", "words");
  words.append(make("span", "", name));
  if (detail) words.append(make("span", "small", detail));
  button.append(words, make("span", "switch"));
  button.onclick = () => {
    const next = button.getAttribute("aria-checked") !== "true";
    button.setAttribute("aria-checked", String(next));
    flip(next);
  };
  return button;
}

function connectionRow({ name, state, at, problem, link }) {
  const row = make("li", `connection ${state}`);
  const words = make("span", "words");
  const known = { on: "Working", starting: "Starting", problem: "Needs a look" }[state];
  words.append(make("span", "", name), make("span", "small", [known, at && `updated ${agoText(at)}`].filter(Boolean).join(", ")));
  if (problem) words.append(make("span", "small", `${upperFirst(problem)}.`));
  row.append(make("span", "light"), words);
  if (link) {
    const address = make("a", "", state === "on" ? "Reconnect" : "Connect");
    address.href = link;
    address.setAttribute("aria-label", `${address.textContent} ${name}`);
    row.append(address);
  }
  return row;
}

function connectionsCard({ connections, ask }) {
  const card = settingsCard("Connections");
  const order = ["problem", "starting", "on"];
  const rows = [...connections, { name: "Claude, for Ask", state: ask ? "on" : "off" }];
  const list = make("ul", "connections");
  const used = rows.filter(({ state, link }) => state !== "off" || link);
  used.sort((a, b) => order.indexOf(a.state) - order.indexOf(b.state));
  list.append(...used.map((row) => connectionRow(row.state === "off" ? { ...row, state: "starting", problem: "not set up yet" } : row)));
  card.append(list);
  const off = rows.filter((row) => !used.includes(row)).map(({ name }) => name);
  if (off.length) card.append(make("p", "hint", `Not set up: ${listed(off)}.`));
  card.append(make("p", "hint", "Keys and passwords are kept on the server and never shown here."));
  return card;
}

function claudeCard({ settings }) {
  const card = settingsCard("What Claude sees", "For both Ask and the summaries. What you write and tick is always included.");
  for (const [key, name, detail] of FOR_CLAUDE) {
    card.append(switchRow(name, detail, settings.claude[key], (on) => changeSetting(() => ({ claude: { [key]: on } }))));
  }
  card.append(make("p", "hint", "This is for what Claude gets from now on. Summaries it wrote before can still mention something you turn off, and it can still read those."));
  return card;
}

const shareText = (n) => (n > 0 && n < 1 ? "under 1%" : `${Math.round(n)}%`);

function runText({ at, written, tokens, used = {}, limited }) {
  const parts = [`${format(at.slice(0, 10), { day: "numeric", month: "long" })}: ${written.toLocaleString("en-GB")} written`];
  const limits = [["five_hour", "five-hour"], ["seven_day", "weekly"]].filter(([key]) => used[key] !== undefined)
    .map(([key, name]) => `${shareText(used[key])} of your ${name} limit`);
  if (limits.length) parts.push(limits.join(" and "));
  else if (tokens) parts.push(`about ${Number(tokens.toPrecision(2)).toLocaleString("en-GB")} tokens`);
  return `${parts.join(", ")}${limited ? ". It stopped because your plan's limit was reached" : ""}.`;
}

function summariesCard({ settings, summaries }) {
  const { on, old } = settings.summaries;
  const card = settingsCard("AI summaries");
  card.append(switchRow("Write summaries each night", "", on, (next) => changeSetting(() => ({ summaries: { on: next } }))));
  if (on) {
    const row = make("label", "choice-row");
    const words = make("span", "words");
    words.append(make("span", "", "Old days a night"), make("span", "small", "Catches up on your past, newest first"));
    const select = make("select");
    const usual = summaries?.old;
    const numbers = [...new Set([...OLD_A_NIGHT, ...(old === null ? [] : [old])])].sort((a, b) => a - b);
    select.append(new Option(usual === undefined ? "Default" : `Default: ${usual}`, ""),
      ...numbers.map((n) => new Option(n || "None", n)));
    select.value = old ?? "";
    select.onchange = () => {
      const value = select.value === "" ? null : Number(select.value);
      changeSetting(() => ({ summaries: { old: value } }));
    };
    row.append(words, select);
    card.append(row);
  }
  const runs = summaries?.runs || [];
  if (runs.length) {
    card.append(make("h3", "", "What they've used"));
    const list = make("ul", "runs");
    list.append(...runs.slice(-5).reverse().map((run) => make("li", "", runText(run))));
    card.append(list, make("p", "hint", "Anything else you did with Claude at the same time is counted in too."));
  } else card.append(make("p", "hint", "After the next night's run, this shows how much of your Claude limit it used."));
  return card;
}

const ntfyDrafts = {}; // what's typed but not saved
let ntfySaid = ""; // how the last test went

// `page` is where tapping a reminder goes: whatever address aboleth was open at.
const changeReminder = (change) => changeSetting(() => ({ reminder: { page: location.origin, ...change } }));

async function testReminder(button) {
  button.disabled = true;
  await settingsQueue; // something that was only just typed
  try {
    const { problem } = await api("/api/reminder/test", {});
    ntfySaid = problem ? `Not sent: ${problem}.` : "Sent. If it doesn't show up, check the topic in the ntfy app.";
  } catch (error) {
    ntfySaid = error.status ? error.message : "Not sent, because the server couldn't be reached.";
  }
  renderSettings();
}

// A box for one of the reminder's settings, saved when it's left.
function ntfyField(key, name, saved, type) {
  const row = make("label", "field-row");
  const input = make("input");
  Object.assign(input, { ...type, value: ntfyDrafts[key] ?? saved, autocapitalize: "off", autocomplete: "off", spellcheck: false });
  input.setAttribute("autocorrect", "off");
  input.dataset.name = `ntfy ${key}`;
  input.oninput = () => { ntfyDrafts[key] = input.value; };
  input.onkeydown = (event) => { if (event.key === "Enter") input.blur(); };
  input.onchange = () => {
    const typed = input.value;
    ntfySaid = "";
    changeReminder({ [key]: typed });
    settingsQueue = settingsQueue.then(() => {
      if (settingsProblem || ntfyDrafts[key] !== typed) return; // keep it there to put right
      delete ntfyDrafts[key];
      renderSettings();
    });
  };
  row.append(make("span", "", name), input);
  return row;
}

function reminderCard({ settings, reminder: { zone, problem } }) {
  const { on, time, address, topic } = settings.reminder;
  const card = settingsCard("Reminder");
  card.append(switchRow("Remind me to write", "Only when the day has nothing in it yet", on, (next) => changeReminder({ on: next })));

  const when = make("label", "choice-row");
  const select = make("select");
  const times = Array.from({ length: 48 }, (_, n) => `${String(n >> 1).padStart(2, "0")}:${n % 2 ? "30" : "00"}`);
  select.append(...[...new Set([...times, time])].sort().map((each) => new Option(each, each)));
  select.value = time;
  select.dataset.name = "reminder time";
  select.onchange = () => changeReminder({ time: select.value });
  const words = make("span", "words");
  words.append(make("span", "", "Time"));
  if (zone !== Intl.DateTimeFormat().resolvedOptions().timeZone) words.append(make("span", "small", `In the server's timezone, ${zone}`));
  when.append(words, select);

  card.append(when,
    ntfyField("address", "Your ntfy address", address, { type: "url", placeholder: "https://ntfy.example.com" }),
    ntfyField("topic", "Topic", topic, { type: "text", placeholder: "Leave empty for a random one" }),
    make("p", "hint", "Subscribe to this topic in the ntfy app, with your ntfy address as the server. You can change it to any name, but anyone who guesses it can read the reminders and send to it."));

  const copy = make("button", "main-button", "Copy the topic");
  copy.onclick = async () => {
    try {
      await navigator.clipboard.writeText(topic);
      copy.textContent = "Copied";
    } catch { copy.textContent = "Couldn't copy it"; }
  };
  const buttons = make("div", "button-pair");
  buttons.append(copy);
  if (address) {
    const test = make("button", "main-button", "Send a test");
    test.dataset.name = "reminder test";
    test.onclick = () => testReminder(test);
    buttons.append(test);
  }
  card.append(buttons);
  const said = ntfySaid || (on && !address && "Add your ntfy address to get reminders.") || (problem && `The last reminder wasn't sent: ${problem}.`);
  if (said) {
    const line = make("p", "", said);
    line.setAttribute("role", "status");
    card.append(line);
  }
  return card;
}

function pageCard() {
  const page = choices();
  const card = settingsCard("Your page");
  const flip = (key) => (on) => changeSetting(() => ({ page: { [key]: on } }));
  card.append(switchRow("Fun facts", "The yellow line by your streak", page.fun_facts, flip("fun_facts")),
    switchRow("On this day", "Entries from earlier years, on Log", page.on_this_day, flip("on_this_day")));
  const more = make("details", "sections");
  more.open = sectionsOpen;
  more.ontoggle = () => { sectionsOpen = more.open; };
  const names = Object.keys(SECTION_NAMES);
  const away = page.hidden.length;
  const words = make("span", "words");
  words.append(make("span", "", "What shows on a day"), make("span", "small", away ? `${away} of ${names.length} put away` : "Everything"));
  const summary = make("summary");
  summary.append(words);
  more.append(summary, ...names.map((key) => switchRow(SECTION_NAMES[key], "", !page.hidden.includes(key), (on) => changeSetting(() => {
    const others = choices().hidden.filter((other) => other !== key);
    return { page: { hidden: on ? others : [...others, key] } };
  }))), make("p", "hint", "Putting something away only hides it on the Day tab. It's still collected."));
  card.append(more);
  return card;
}

function housekeepingCard({ backup }) {
  const card = settingsCard("Housekeeping");
  const late = backup && Date.now() / 1000 - backup > BACKUP_LATE;
  card.append(make("p", late ? "late" : "", backup ? `Last backup ${agoText(backup)}${late ? ", which is later than it should be" : ""}.`
    : "The nightly backup hasn't reported here yet."));
  const download = make("a", "main-button", "Download your diary");
  download.href = "/api/download";
  download.setAttribute("download", "");
  card.append(download, make("p", "hint", "A zip of everything in the diary folder as plain files: your entries, collected data and summaries. Saved Discord, WhatsApp and Instagram chats aren't in it."));
  return card;
}

function renderSettings() {
  if (!settling()) return;
  showStatus(); // at the top of the screen, however far down the switch was
  const focused = document.activeElement?.dataset?.name;
  const nodes = [];
  if (!settingsPage) {
    if (!settingsProblem) nodes.push(make("p", "hint", "Getting your settings…"));
  } else {
    nodes.push(connectionsCard(settingsPage), ...(settingsPage.linking ? [linkingCard(settingsPage)] : []), claudeCard(settingsPage), summariesCard(settingsPage), ...(settingsPage.contacts === null ? [] : [contactsCard(settingsPage)]), ...(settingsPage.reminder ? [reminderCard(settingsPage)] : []), pageCard(), housekeepingCard(settingsPage));
  }
  $("settings").replaceChildren(...nodes);
  if (focused) [...document.querySelectorAll("#settings [data-name]")].find((node) => node.dataset.name === focused)?.focus({ preventScroll: true });
}
