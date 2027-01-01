"use strict";
// The Day tab: what was written, plus everything collected for that day. It only reads.
// Any markdown file in the day's folder shows up here, so a new source needs no change to this
// file unless it wants a nicer title or a place in the order. Loaded before app.js, whose
// helpers these functions use.

const TITLES = {
  calendar: "Calendar", reminders: "Reminders done", places: "Where you went", spending: "Spending",
  watching: "Films and TV", music: "Music",
  games: "Games", github: "GitHub", files: "Nextcloud files", discord: "Discord", whatsapp: "WhatsApp", instagram: "Instagram", heart: "Heart rate", health: "Workouts",
};
const SOURCES = {
  sleep: "sleep", health: "steps and workouts", heart: "heart rate", calendar: "calendar", reminders: "reminders",
  places: "places", spending: "spending", watching: "films and TV", music: "music", games: "Steam games", github: "GitHub", files: "Nextcloud files", discord: "Discord", whatsapp: "WhatsApp", instagram: "Instagram", weather: "weather",
};
const AT_A_GLANCE = ["sleep", "weather"]; // shown as facts at the top, not as lists
const SHORT_LIST = 6;
const CHAT_APPS = ["discord", "whatsapp", "instagram"]; // whose lines open to show what was said

const count = (n, one, many = `${one}s`) => `${Number(n).toLocaleString("en-GB")} ${Number(n) === 1 ? one : many}`;
const upperFirst = (text) => text.charAt(0).toUpperCase() + text.slice(1);
const listed = (names) => names.join(", ").replace(/, ([^,]*)$/, names.length > 2 ? ", and $1" : " and $1");

// "20:10 Some Film (1h 42m)" -> {time: "20:10", text: "Some Film", detail: "1h 42m"}
function readLine(line) {
  const [, time, until, timed] = line.match(/^(\d\d:\d\d)(?: to (\d\d:\d\d))?,? (.+)$/) || [];
  const [, allDay] = line.match(/^all day: (.+)$/) || [];
  const rest = timed || allDay || line;
  // Brackets that start with a length of time are ours. Others belong to the name.
  const [, text, detail] = rest.match(/^(.+) \(((?:\d+h )?\d+m\b[^()]*)\)$/) || [];
  return {
    time: allDay ? "All day" : time || "",
    text: text || rest,
    detail: [until && `until ${until}`, detail].filter(Boolean).join(", "),
    line,
  };
}

const money = (pounds) => Number(pounds).toLocaleString("en-GB", { style: "currency", currency: "GBP" }).replace("-", "−");

// "12:31 £4.50 Some Cafe (eating out)" in spending.md. A refund is -£4.50.
function readSpent(line) {
  const [, time, minus, pounds, text, category] = line.match(/^(\d\d:\d\d) (-?)£(\d+\.\d\d) (.+) \(([^()]+)\)$/) || [];
  if (!time) return readLine(line);
  return { time, text, line, detail: `${minus ? "Refund, " : ""}${upperFirst(category)}`, amount: money(minus + pounds) };
}

// `source` is the file it came from, for something that can have a note.
function factRow(name, value, detail, source) {
  const row = make("div", "fact");
  const words = make("dd", "", source ? undefined : value);
  if (source) words.append(noteButton(value, { source, item: name.toLowerCase(), detail: name }));
  if (detail) words.append(make("span", "small", detail));
  if (source) {
    addNote(row, words, source, name.toLowerCase());
    Object.assign(row.dataset, { source, item: name.toLowerCase() });
  }
  row.append(make("dt", "", name), words);
  return row;
}

function glance(files) {
  const rows = [];
  const { sleep, weather, health } = files;
  if (sleep) {
    const stretches = sleep.lines.map((line) => line.replace(/, (?:\d+h )?\d+m(?= \(|$)/, ""));
    rows.push(factRow("Slept", sleep.fields.slept || "", stretches.join("\n"), "sleep"));
  }
  if (weather) {
    const { weather: sky, high_c: high, low_c: low, rain_mm: rain, sunrise, sunset } = weather.fields;
    const degrees = (value) => `${Math.round(value)}°`.replace("-", "−");
    const range = high && low && `${degrees(low)} to ${degrees(high)}`;
    rows.push(factRow("Weather", upperFirst([sky, range].filter(Boolean).join(", ")), [
      Number(rain) > 0 && `${rain} mm of rain or snow`,
      sunrise && sunset && `sunrise ${sunrise}, sunset ${sunset}`,
    ].filter(Boolean).join("\n"), "weather"));
  }
  if (health?.fields.steps) rows.push(factRow("Steps", Number(health.fields.steps).toLocaleString("en-GB"), "", "health"));
  if (health?.fields.resting_heart_rate) rows.push(factRow("Resting heart rate", `${health.fields.resting_heart_rate} bpm`, "", "health"));
  return rows;
}

function total(name, fields) {
  if (name === "music" && fields.plays) return count(fields.plays, "play");
  if (name === "github" && fields.commits) return count(fields.commits, "commit");
  if (CHAT_APPS.includes(name)) {
    return [Number(fields.messages) && count(fields.messages, "message"), fields.in_calls && `${fields.in_calls} in calls`].filter(Boolean).join(", ");
  }
  if (name === "files" && fields.files) return count(fields.files, "file");
  if (name === "places" && Number(fields.distance_km)) return `${fields.distance_km} km`;
  if (name === "spending" && fields.spent_gbp) return money(fields.spent_gbp);
  return { watching: fields.watched, games: fields.played }[name] || "";
}

function lineRow({ time, text, detail, amount, line }, timed, source) {
  const row = make("li", [timed && "timed", amount && "priced"].filter(Boolean).join(" "));
  if (timed) row.append(make("span", "when", time));
  const words = make("span", "", source ? undefined : text);
  if (source) words.append(noteButton(text, { source, item: line, detail: [time, amount, detail].filter(Boolean).join(", ") }));
  if (detail) words.append(make("span", "small", detail));
  row.append(words);
  if (source) addNote(row, words, source, line);
  if (amount) row.append(make("span", "amount", amount));
  return row;
}

// A long list of songs starts as the most played ones, since the first few say little.
// A note goes on the first play, or shows from whichever play has one.
function mostPlayed(lines) {
  const plays = new Map();
  for (const { text, line } of lines) {
    const song = plays.get(text) || { n: 0, line };
    if (!noteOn("music", song.line) && noteOn("music", line)) song.line = line;
    song.n += 1;
    plays.set(text, song);
  }
  return [...plays].sort((a, b) => b[1].n - a[1].n)
    .filter(([, { line }], i) => i < SHORT_LIST - 1 || noteOn("music", line))
    .map(([text, { n, line }]) => ({ text, line, detail: n > 1 ? `${n} times` : "" }));
}

// A chat, which opens to show what was said that day. That's asked for each time the page is
// opened and only kept in memory, never on the device.
const talks = new Map(); // "day/source/name" -> what the server sent
const drawTalk = new Map(); // "day/source/name" -> what draws it on the page as it is now

async function fetchTalk(day, source, name) {
  const place = `${day}/${source}/${name}`;
  const redraw = () => drawTalk.get(place)(); // the page can have been drawn again meanwhile
  const before = talks.get(place);
  talks.set(place, { ...before, problem: "", waiting: true });
  redraw();
  let found;
  try {
    found = await api("/api/conversation", { day, source, name, after: before?.more || 0 });
  } catch (error) {
    found = { problem: error.status ? error.message : "couldn't reach the server" };
  }
  const messages = [...(before?.messages || []), ...(found.messages || [])];
  talks.set(place, { ...found, messages, more: found.messages ? found.more : before?.more });
  redraw();
}

// What someone wrote, as text. Only addresses become links, and nothing is loaded from them.
function saidText(text) {
  const box = make("span", "said");
  for (const part of text.split(/(https?:\/\/[^\s<>]+)/)) {
    box.append(/^https?:\/\//.test(part) ? outLink(part, part) : part);
  }
  return box;
}

function outLink(address, text) {
  const link = make("a", "", text);
  link.href = address;
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  return link;
}

// What was said, as bubbles. Messages with a day on them get a line above each new day.
function bubbles(messages) {
  const rows = [];
  let last = null;
  let on = null;
  for (const { day, at, who, mine, text, files } of messages) {
    if (day && day !== on) {
      rows.push(make("p", "hint said-on", format(day, { day: "numeric", month: "long", year: "numeric" })));
      last = null;
    }
    on = day;
    const row = make("div", mine ? "message mine" : "message");
    const speaker = mine ? "You" : who;
    if (speaker !== last) row.append(make("span", "small", `${speaker}, ${at}`));
    last = speaker;
    if (text) row.append(saidText(text));
    for (const file of files) row.append(outLink(file.url, file.name));
    rows.push(row);
  }
  return rows;
}

function talkBox(day, source, name) {
  const { messages = [], more, note, problem, account, waiting: busy } = talks.get(`${day}/${source}/${name}`) || {};
  const box = make("div", "talk");
  if (account) {
    const button = plainButton(account.linked ? "Change who this is" : "Who is this?", async () => {
      const trouble = await openContactFor(account);
      if (trouble) button.replaceWith(make("p", "hint", trouble));
    });
    box.append(button);
  }
  if (note && messages.length) box.append(make("p", "hint", note));
  box.append(...bubbles(messages));
  if (busy) box.append(make("p", "hint", "Getting it…"));
  else if (problem && !messages.length) box.append(make("p", "hint", `Can't show this: ${problem}.`), plainButton("Try again", () => fetchTalk(day, source, name)));
  else if (problem) box.append(make("p", "hint", `There could be more, but ${problem}.`));
  else if (!messages.length) box.append(make("p", "hint", "Nothing left to show from this day."));
  if (more && !busy) box.append(plainButton("Show more", () => fetchTalk(day, source, name)));
  return box;
}

function chatRow(day, source, read) {
  const [, name] = read.text.match(/^(.+): \d+ messages?$/) || [];
  if (!name) return lineRow(read, true, source);
  const place = `${day}/${source}/${name}`;
  const row = lineRow(read, true);
  row.classList.add("chat");
  const words = row.lastChild;
  const draw = () => {
    const open = opened.has(`talk ${place}`);
    const button = make("button", "chat-name", read.text);
    button.setAttribute("aria-expanded", String(open));
    button.onclick = () => {
      if (open) opened.delete(`talk ${place}`);
      else opened.add(`talk ${place}`);
      if (!open && !talks.get(place)?.messages?.length && !talks.get(place)?.waiting) fetchTalk(day, source, name);
      else draw();
      words.querySelector("button").focus({ preventScroll: true });
    };
    words.replaceChildren(button, ...(read.detail ? [make("span", "small", read.detail)] : []));
    const note = noteOn(source, read.line);
    if (note) words.append(make("span", "note", note.text));
    row.querySelector(".talk")?.remove();
    if (!open) return;
    const talk = talkBox(day, source, name);
    const target = { source, item: read.line, title: name, detail: read.time };
    talk.prepend(plainButton(note ? "Change your note" : "Add a note", () => openNote(target)));
    row.append(talk);
  };
  drawTalk.set(place, draw);
  draw();
  return row;
}

const opened = new Set(); // "day/name" of lists shown in full

function factCard(day, { name, fields, lines }) {
  const card = make("section", "group");
  const title = make("h2", "", TITLES[name] || upperFirst(name.replace(/[-_]/g, " ")));
  const sum = total(name, fields);
  if (sum) title.append(make("span", "tally", sum));
  const head = make("div", "head");
  head.append(title);
  card.append(head);
  if (!SOURCES[name]) { // something we don't know, such as a file added by hand
    const extra = Object.entries(fields).filter(([key, value]) => value && !["day", "source"].includes(key));
    if (extra.length) {
      const facts = make("dl", "facts");
      for (const [key, value] of extra) facts.append(factRow(upperFirst(key.replace(/_/g, " ")), value));
      card.append(facts);
    }
  }
  if (name === "places" && lines.length) card.append(dayMap(day, lines, entry.rating) || "");
  const reader = name === "spending" ? readSpent : readLine;
  const read = lines.map(reader);
  const place = `${day}/${name}`;
  const long = read.length > SHORT_LIST;
  const full = !long || opened.has(place);
  const rows = full ? read : name === "music" ? mostPlayed(read)
    : read.filter(({ line }, i) => i < SHORT_LIST - 1 || noteOn(name, line));
  rows.push(...strayNotes(name, lines).map(({ item }) => ({ ...reader(item), detail: "Not in the list any more" })));
  const timed = rows.some((row) => row.time);
  const list = make("ul", "lines");
  for (const row of rows) list.append(CHAT_APPS.includes(name) ? chatRow(day, name, row) : lineRow(row, timed, name));
  if (rows.length) card.append(list);
  if (name === "places" && fields.travel) card.append(make("p", "hint", upperFirst(fields.travel)));
  if (long) {
    const more = plainButton(full ? "Show less" : `Show all ${read.length}`, () => {
      if (full) opened.delete(place);
      else opened.add(place);
      const next = factCard(day, { name, fields, lines });
      card.replaceWith(next);
      next.querySelector("[aria-expanded]").focus({ preventScroll: true });
    });
    more.setAttribute("aria-expanded", String(full));
    card.append(more);
  }
  return card;
}

// ---------- heart rate ----------

const SLOT = 10; // minutes covered by each point
const clockAt = (minutes) => `${pad(Math.floor(minutes / 60) % 24)}:${pad(minutes % 60)}`;

// "15:00 Outdoor Walk (1h 10m, 5 km)" -> {from: 900, to: 970, name: "Outdoor Walk"}
function workoutSpans(health, start) {
  return (health?.lines || []).map(readLine).flatMap(({ time, text, detail }) => {
    const [, hours = 0, minutes] = detail.match(/^(?:(\d+)h )?(\d+)m/) || [];
    if (!time || minutes === undefined) return [];
    let from = Number(time.slice(0, 2)) * 60 + Number(time.slice(3));
    if (from < start) from += 1440; // after midnight
    return [{ from, to: from + Number(hours) * 60 + Number(minutes), name: text }];
  });
}

function svgNode(tag, attributes) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, value);
  return node;
}

function heartGraph(points, health) {
  const measured = points.filter((point) => point[1] !== null);
  const first = Math.floor(points[0][0] / 60) * 60;
  const last = Math.ceil((points.at(-1)[0] + SLOT) / 60) * 60;
  const workouts = workoutSpans(health, first).filter(({ from, to }) => from < last && to > first);
  const x = (minutes) => (100 * (Math.min(last, Math.max(first, minutes)) - first)) / (last - first);
  const bottom = Math.floor(Math.min(...measured.map((point) => point[1])) / 20) * 20;
  const top = Math.max(bottom + 40, Math.ceil(Math.max(...measured.map((point) => point[3])) / 20) * 20);
  const y = (bpm) => 100 - (100 * (bpm - bottom)) / (top - bottom);
  const middle = (minutes) => x(minutes + SLOT / 2);

  const box = make("div", "chart heart");
  const across = make("div", "across");
  const plot = make("div", "plot");
  const gridline = (parent, at, label) => {
    const line = make("span", "gridline");
    line.style.bottom = `${at}%`;
    line.append(make("span", "", label));
    parent.append(line);
  };
  for (const { from, to } of workouts) {
    const shade = make("span", "workout");
    shade.style.left = `${x(from)}%`;
    shade.style.width = `${x(to) - x(from)}%`;
    plot.append(shade);
  }
  const step = top - bottom > 80 ? 40 : 20;
  for (let bpm = bottom; bpm <= top; bpm += step) gridline(plot, 100 - y(bpm), bpm);

  // Where the watch was off there's a gap, not a line drawn across it.
  const runs = [];
  for (const point of measured) {
    if (runs.length && point[0] - runs.at(-1).at(-1)[0] <= 3 * SLOT) runs.at(-1).push(point);
    else runs.push([point]);
  }
  const svg = svgNode("svg", { viewBox: "0 0 100 100", preserveAspectRatio: "none", "aria-hidden": "true" });
  for (const run of runs) {
    if (run.length === 1) run.push([run[0][0] + SLOT / 2, ...run[0].slice(1)]);
    const line = (values) => values.map(([at, bpm]) => `${middle(at).toFixed(2)} ${y(bpm).toFixed(2)}`).join("L");
    const highs = run.map((point) => [point[0], point[3]]);
    const lows = run.map((point) => [point[0], point[1]]).reverse();
    svg.append(svgNode("path", { class: "range", d: `M${line([...highs, ...lows])}Z` }),
      svgNode("path", { class: "average", d: `M${line(run.map((point) => [point[0], point[2]]))}` }));
  }
  plot.append(svg);
  across.append(plot);

  const most = Math.max(...points.map((point) => point[4]));
  if (most) {
    across.append(make("p", "strip-name", "Steps"));
    const strip = make("div", "plot strip");
    gridline(strip, 100, most.toLocaleString("en-GB"));
    for (const [at, , , , steps] of points) {
      if (!steps) continue;
      const bar = make("span", "steps");
      bar.style.left = `${x(at)}%`;
      bar.style.width = `${x(at + SLOT) - x(at)}%`;
      bar.style.height = `${(100 * steps) / most}%`;
      strip.append(bar);
    }
    across.append(strip);
  }
  const cursor = make("span", "cursor");
  cursor.hidden = true;
  across.append(cursor);

  const ticks = make("div", "times");
  const every = last - first > 1080 ? 360 : last - first > 480 ? 180 : 60;
  for (let at = Math.ceil(first / every) * every; at <= last; at += every) {
    const tick = make("span", at === first ? "start" : "", clockAt(at));
    tick.style.left = `${x(at)}%`;
    ticks.append(tick);
  }

  const readout = make("p", "readout", "Slide along the graph to see a moment.");
  const pick = (index) => {
    const [at, low, bpm, high, steps] = points[index];
    const during = workouts.filter(({ from, to }) => from < at + SLOT && to > at).map(({ name }) => name);
    const words = [low === null ? "no heart rate" : low === high ? `${bpm} bpm` : `${bpm} bpm, from ${low} to ${high}`,
      steps && count(steps, "step"), ...during].filter(Boolean).join(", ");
    cursor.hidden = false;
    cursor.style.left = `${middle(at)}%`;
    readout.replaceChildren(make("span", "", `${clockAt(at)}: ${words}`));
    across.setAttribute("aria-valuenow", index);
    across.setAttribute("aria-valuetext", `${clockAt(at)}, ${words}`);
  };
  const follow = (event) => {
    if (event.pointerType !== "mouse" && event.type === "pointermove" && !event.buttons) return;
    const area = plot.getBoundingClientRect();
    const at = first + ((event.clientX - area.left) / area.width) * (last - first) - SLOT / 2;
    let nearest = 0;
    points.forEach((point, i) => {
      if (Math.abs(point[0] - at) < Math.abs(points[nearest][0] - at)) nearest = i;
    });
    pick(nearest);
  };
  across.onpointerdown = follow;
  across.onpointermove = follow;
  across.tabIndex = 0;
  for (const [name, value] of Object.entries({ role: "slider", "aria-label": "Heart rate through the day",
    "aria-valuemin": 0, "aria-valuemax": points.length - 1, "aria-valuenow": 0, "aria-valuetext": "Nothing picked" })) {
    across.setAttribute(name, value);
  }
  let current = -1;
  across.onkeydown = (event) => {
    const move = { ArrowRight: 1, ArrowUp: 1, ArrowLeft: -1, ArrowDown: -1, PageUp: 6, PageDown: -6,
      Home: -Infinity, End: Infinity }[event.key];
    if (!move) return;
    event.preventDefault();
    current = cursor.hidden ? 0 : Number(across.getAttribute("aria-valuenow")) + move;
    pick(Math.min(points.length - 1, Math.max(0, current)));
  };
  box.append(across, ticks);
  const key = make("p", "key");
  const entries = [["line", "average"], ["band", "lowest to highest"], workouts.length && ["shade", "workout"]];
  for (const [kind, name] of entries.filter(Boolean)) key.append(make("span", `swatch ${kind}`), make("span", "", name));
  box.append(key, readout);
  return box;
}

function heartCard(day, file, health) {
  const { fields, lines, points = [] } = file;
  if (!points.some((point) => point[1] !== null)) return factCard(day, file); // only the hours are kept
  const card = make("section", "group");
  const head = make("div", "head");
  head.append(make("h2", "", TITLES.heart));
  const figures = make("dl", "figures");
  for (const name of ["lowest", "average", "highest"]) {
    const figure = make("div");
    figure.append(make("dt", "", upperFirst(name)), make("dd", "", fields[name] || "–"));
    figures.append(figure);
  }
  card.append(head, figures, heartGraph(points, health));
  const place = `${day}/heart`;
  const full = opened.has(place);
  const shown = [...lines.filter((line) => full || noteOn("heart", line)), ...strayNotes("heart", lines).map(({ item }) => item)];
  if (shown.length) {
    const list = make("ul", "lines");
    for (const line of shown) list.append(lineRow(readLine(line), true, "heart"));
    card.append(list);
  }
  const more = plainButton(full ? "Hide the hours" : "Show each hour", () => {
    if (full) opened.delete(place);
    else opened.add(place);
    const next = heartCard(day, file, health);
    card.replaceWith(next);
    next.querySelector("[aria-expanded]").focus({ preventScroll: true });
  });
  more.setAttribute("aria-expanded", String(full));
  card.append(more);
  return card;
}

// What was logged, laid out for reading.
function writtenCard() {
  const card = make("section", "group written");
  const today = entry.day === now.day;
  const activities = groups.map((group) => [group, entry.activities[group.key] || []]).filter(([, names]) => names.length);
  const empty = !entry.text.trim() && !entry.rating && !entry.song.trim() && !activities.length;
  const head = make("div", "head");
  const title = make("h2", "", empty ? (today ? "Nothing logged yet" : "Nothing logged") : "Your log");
  const edit = plainButton(empty ? (today ? "Log today" : "Log this day") : "Edit", () => showTab("log"));
  if (entry.rating) {
    const known = /^([1-9]|10)$/.test(entry.rating);
    const rating = make("span", `score ${known ? `mood-${entry.rating}` : ""}`, entry.rating);
    rating.setAttribute("role", "img");
    rating.setAttribute("aria-label", `Rated ${entry.rating}`);
    head.append(rating);
  }
  head.append(title, edit);
  card.append(head);
  if (entry.text.trim()) card.append(make("p", "prose", entry.text.trim()));
  const facts = make("dl", "facts");
  if (entry.song.trim()) facts.append(factRow("Song", entry.song.trim()));
  for (const [group, names] of activities) {
    facts.append(factRow(group.name, names.map((name) => [resolve(group, name)?.icon, name].filter(Boolean).join(" ")).join(", ")));
  }
  if (facts.children.length) card.append(facts);
  return card;
}

// What Claude wrote about a day, week, month or year. It's only ever shown as text.
function summaryCard(summary) {
  if (!summary) return null;
  const { title, paragraphs, points, declined, model, written } = summary;
  if (declined) return make("p", "hint", "Claude declined to summarise this.");
  const card = make("section", "group summary");
  card.append(make("h2", "", title || "Summary"));
  for (const text of paragraphs) {
    card.append(text.startsWith("### ") ? make("h3", "", text.slice(4)) : make("p", "prose", text));
  }
  const facts = make("dl", "facts");
  for (const [name, text] of points) facts.append(factRow(name, text));
  if (points.length) card.append(facts);
  if (model) card.append(make("p", "hint", `Written by ${model}${written ? `, ${written}` : ""}`));
  return card;
}

// Says what's missing, so an empty day doesn't look broken. Setup only matters for today.
function footnotes(files, facts) {
  const notes = [];
  const say = (text) => notes.push(make("p", "hint", text));
  const sources = Object.fromEntries(Object.entries(server?.sources || {}).filter(([name]) => !isPutAway(name)));
  const named = (test) => Object.keys(sources).filter((name) => test(sources[name], name)).map((name) => SOURCES[name] || name);
  if (!facts) {
    say(offline ? "Offline, and this day's collected data isn't on this device." : "Getting the rest of this day…");
    return notes;
  }
  const quiet = named((state, name) => state === "on" && !files[name]);
  if (quiet.length) say(`Nothing${entry.day === now.day ? " yet" : ""} from ${listed(quiet)}.`);
  if (entry.day === now.day) {
    for (const [name, state] of Object.entries(sources)) {
      if (!["on", "off"].includes(state)) say(`${upperFirst(SOURCES[name] || name)} isn't working: ${state}.`);
    }
    const off = named((state) => state === "off");
    if (off.length) say(`Not connected: ${listed(off)}.`);
  } else if (!quiet.length && !Object.keys(files).length) say("Nothing else was collected for this day.");
  if (entry.day === now.day && sources.spending && sources.spending !== "on") {
    const setup = make("p", "hint");
    const link = make("a", "", "Set up spending from Monzo");
    link.href = "/monzo";
    setup.append(link);
    notes.push(setup);
  }
  if (Object.keys(files).length) say("Tap anything that was collected to add a note to it.");
  if (files.weather?.fields.source) {
    const credit = make("p", "hint", "Weather from ");
    const link = make("a", "", "Open-Meteo");
    link.href = "https://open-meteo.com/";
    credit.append(link, ".");
    notes.push(credit);
  }
  return notes;
}

function renderDay() {
  const box = $("day");
  if (box.hidden || !entry) return;
  const facts = kept.get(entry.day);
  const files = Object.fromEntries((facts || []).map((file) => [file.name, file]));
  const status = (!isPutAway("status") && files[".status"]?.rows) || [];
  const summary = isPutAway("summary") ? null : files.summary?.summary;
  delete files[".status"];
  delete files[".annotations"]; // noteOn finds these
  delete files.summary;
  for (const name of Object.keys(files)) if (isPutAway(name)) delete files[name];
  box.replaceChildren(...[facts && statusCard(status), summaryCard(summary), writtenCard()].filter(Boolean));
  const rows = glance(files);
  if (rows.length) {
    const list = make("dl", "facts group");
    list.append(...rows);
    box.append(list);
  }
  if (facts) { // a note stays, even when nothing is left of what it was on
    for (const { source } of notesOf(entry.day)) if (!isPutAway(source)) files[source] ||= { name: source, fields: {}, lines: [] };
  }
  const order = Object.keys(TITLES);
  const rank = (name) => (order.includes(name) ? order.indexOf(name) : order.length);
  const cards = Object.values(files).filter(({ name, lines }) => strayNotes(name, lines).length
    || (!AT_A_GLANCE.includes(name) && (lines.length || name === "places" || !SOURCES[name])));
  for (const file of cards.sort((a, b) => rank(a.name) - rank(b.name))) {
    box.append(file.name === "heart" ? heartCard(entry.day, file, files.health) : factCard(entry.day, file));
  }
  box.append(...footnotes(files, facts));
}

// ---------- fetching and keeping ----------

const kept = new Map(); // day -> [{name, fields, lines}] as last collected

function recallFacts() {
  for (const [day, files] of recallDays("facts-")) kept.set(day, files);
}

function storeFacts(day, files) {
  const changed = JSON.stringify(kept.get(day)) !== JSON.stringify(files);
  kept.set(day, files);
  if (changed) remember(`facts-${day}`, files);
  if (changed && day === entry?.day) renderDay();
}

// The server has these, so they make way when a phone is too full to keep what was typed.
function dropFacts(test = () => true) {
  for (const day of recallDays("facts-").keys()) if (test(day)) remember(`facts-${day}`, undefined);
}

async function fetchFacts(day) {
  const before = notesSent;
  try {
    const files = await api(`/api/facts?day=${day}&tz=${encodeURIComponent(TZ)}`);
    if (before !== notesSent) return fetchFacts(day); // from before a note was saved
    storeFacts(day, files);
  } catch {
    if (day === entry?.day) renderDay();
  }
}

const STATS = ["overview", "trends", "achievements", "contacts"]; // the pages behind the Stats button
const VIEWS = { log: "main", day: "day", overview: "overview", trends: "trends", achievements: "achievements", contacts: "contacts", ask: "ask", settings: "settings" };
let tab = "log"; // the page on show
let statsPage = "overview"; // the one Stats goes back to
const scrolls = {};
const scrollKey = (name) => ({ overview: () => rangeKey(), trends: () => trendsPlace(), contacts: () => contactOn }[name] || (() => entry?.day))();

function showTab(name) {
  const before = tab;
  if (name === "stats") name = STATS.includes(before) ? before : statsPage;
  if (name === before) {
    if (name === "trends" && trendThing) return closeThing();
    if (name === "contacts" && contactOn) return closePerson();
    if (name === "trends" && trendTopic && !window.scrollY) return openTopic("");
    return window.scrollTo({ top: 0 });
  }
  if (placing) stopPlacing();
  scrolls[before] = [scrollKey(before), window.scrollY];
  tab = name;
  const inStats = STATS.includes(name);
  if (inStats) statsPage = name;
  for (const [view, id] of Object.entries(VIEWS)) $(id).hidden = view !== name;
  $("stats-pages").hidden = !inStats;
  const here = [inStats ? "stats" : name, name];
  for (const button of [...$("tabs").children, ...$("stats-pages").children]) {
    if (here.includes(button.dataset.tab || button.dataset.page)) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  }
  const enter = { overview: enterOverview, trends: enterTrends, achievements: enterAchievements, contacts: enterContacts, ask: enterAsk, settings: enterSettings }[name];
  if (enter) enter();
  else {
    renderHead();
    renderDay();
  }
  showStatus();
  const [key, top] = scrolls[name] || [];
  window.scrollTo({ top: key === scrollKey(name) ? top : 0 });
}
