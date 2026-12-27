"use strict";
// The Overview tab: numbers for a week, month or year. The server counts them from the files
// (stats.py) and this draws them. Loaded before app.js, whose helpers these functions use.

const SPANS = ["week", "month", "year"];
const TOP = 5;

// What's being looked at. `day` is any day in it, and `since` is the diary day it was opened from.
const period = { span: "week", day: "", since: "" };
const overviews = new Map(); // "week/2026-12-21" -> the server's answer
const unfolded = new Set(); // rankings shown in full

const overviewing = () => !$("overview").hidden;
const range = () => periodOf(period.span, period.day);
const rangeKey = () => `${period.span}/${range().from}`;
const isCurrent = ({ from, to }) => from <= now.day && now.day <= to;

function periodTitle({ span, from, to }) {
  if (span === "year") return from.slice(0, 4);
  if (span === "month") return format(from, { month: "long", year: "numeric" });
  const thisYear = now.day.slice(0, 4);
  const day = { day: "numeric" };
  const month = { ...day, month: "long" };
  const full = { ...month, year: "numeric" };
  const end = format(to, to.slice(0, 4) === thisYear && from.slice(0, 4) === thisYear ? month : full);
  if (from.slice(0, 7) === to.slice(0, 7)) return `${format(from, day)} to ${end}`;
  return `${format(from, from.slice(0, 4) === to.slice(0, 4) ? month : full)} to ${end}`;
}

// What the one before is called, to compare with.
function nameBefore({ span, from }) {
  const before = shift(from, -1);
  if (span === "week") return "the week before";
  return span === "year" ? before.slice(0, 4) : format(before, { month: "long" });
}

function lookAt(span, day) {
  const next = periodOf(span, day);
  period.span = span;
  period.day = isCurrent(next) ? now.day : day;
  remember("span", span);
  renderHead();
  renderOverview();
  fetchOverview();
}

function movePeriod(by) {
  const { from, to } = range();
  lookAt(period.span, by > 0 ? shift(to, 1) : periodOf(period.span, shift(from, -1)).from);
}

// Coming from another tab: stay where it was, unless the diary is on a different day now.
function enterOverview() {
  const day = entry?.day || now.day;
  if (period.since !== day) Object.assign(period, { day: day > now.day ? now.day : day, since: day });
  renderHead();
  renderOverview();
  fetchOverview();
}

// ---------- fetching and keeping ----------

function recallOverviews() {
  period.span = SPANS.includes(recall("span", "")) ? recall("span", "") : "week";
  for (const span of SPANS) {
    const kept = recall(`overview-${span}`, null);
    if (kept) overviews.set(`${span}/${kept.from}`, kept);
  }
}

function dropOverviews() {
  for (const span of SPANS) remember(`overview-${span}`, undefined);
}

async function fetchOverview() {
  const key = rangeKey();
  const { span, day } = period;
  try {
    await sync(); // so that what was just typed counts
    const found = await api(`/api/overview?span=${span}&day=${day}&tz=${encodeURIComponent(TZ)}`);
    const news = JSON.stringify(found) !== JSON.stringify(overviews.get(key));
    overviews.set(key, found);
    if (isCurrent(found)) remember(`overview-${span}`, found); // for when there's no signal
    if (news || $("stale")) if (key === rangeKey()) renderOverview();
  } catch (error) {
    if (key === rangeKey()) renderOverview(error.status ? error.message : "offline");
  }
}

// ---------- charts ----------

const oneDecimal = (n) => String(Math.round(n * 10) / 10);
const inHours = (n) => {
  const whole = Math.round(n);
  return whole < 60 ? `${whole}m` : `${Math.floor(whole / 60)}h ${pad(whole % 60)}m`;
};
const inWhole = (n) => Math.round(n).toLocaleString("en-GB");
const average = (values) => values.reduce((sum, n) => sum + n, 0) / values.length;
const moodClass = (n) => `mood-${Math.min(10, Math.max(1, Math.round(n)))}`;

const MEASURES = {
  rating: { title: "Rating", unit: "average out of 10", say: oneDecimal, round: (n) => Math.round(n * 10) / 10, more: "higher", less: "lower" },
  sleep: { title: "Sleep", unit: "a night on average", say: inHours, round: Math.round, more: "more", less: "less" },
  steps: { title: "Steps", unit: "a day on average", say: inWhole, round: Math.round, more: "more", less: "fewer" },
};

// The top of the scale and the lines across it.
function scaleFor(name, highest) {
  if (name === "rating") return { top: 10, lines: [5, 10], label: String };
  if (name === "sleep") {
    const top = Math.max(8, Math.ceil(highest / 240) * 4);
    return { top: top * 60, lines: [top * 30, top * 60], label: (n) => `${n / 60}h` };
  }
  const size = 10 ** Math.floor(Math.log10(Math.max(highest, 10)));
  const top = [1, 2, 4, 6, 8, 10].find((n) => n * size >= highest) * size;
  return { top, lines: [top / 2, top], label: (n) => (top >= 10000 ? `${n / 1000}K` : n.toLocaleString("en-GB")) };
}

// One bar for each day, or for each month of a year.
function barsFor({ span, from, to }, values) {
  const bars = [];
  if (span === "year") {
    const months = Array.from({ length: 12 }, () => []);
    values.forEach((value, i) => value !== null && months[Number(shift(from, i).slice(5, 7)) - 1].push(value));
    months.forEach((found, i) => {
      const day = `${from.slice(0, 5)}${pad(i + 1)}-01`;
      bars.push({ day, to: "month", value: found.length ? average(found) : null,
        tick: format(day, { month: "narrow" }), name: format(day, { month: "long" }) });
    });
    return bars;
  }
  for (let day = from, i = 0; day <= to; day = shift(day, 1), i += 1) {
    const date = Number(day.slice(8));
    bars.push({ day, to: "day", value: values[i] ?? null,
      tick: span === "week" ? format(day, { weekday: "short" }) : date % 7 === 1 ? String(date) : "",
      name: format(day, { weekday: "long", day: "numeric", month: "long" }) });
  }
  return bars;
}

// The line under a chart that says what was tapped, with a way to open it.
function makeReadout(hint) {
  const line = make("p", "readout", hint);
  line.setAttribute("aria-live", "polite");
  let current = null;
  line.show = (mark, place, text) => {
    if (mark === current) return;
    current?.classList.remove("picked");
    current = mark;
    mark.classList.add("picked");
    line.replaceChildren(make("span", "", text), plainButton(place.to === "month" ? "Open month" : "Open day", () => {
      if (place.to === "month") return lookAt("month", place.day);
      open(place.day);
      return showTab("day");
    }));
  };
  return line;
}

function chart(name, data) {
  const { title, say } = MEASURES[name];
  const bars = barsFor(data, data.series[name]);
  const scale = scaleFor(name, Math.max(...bars.map((bar) => bar.value || 0)));
  const box = make("div", "chart");
  const plot = make("div", "plot");
  for (const value of scale.lines) {
    const line = make("span", "gridline");
    line.style.bottom = `${(100 * value) / scale.top}%`;
    line.append(make("span", "", scale.label(value)));
    plot.append(line);
  }
  const columns = make("div", `columns of-${bars.length > 12 ? "many" : "few"}`);
  const ticks = make("div", `ticks of-${bars.length > 12 ? "many" : "few"}`);
  const readout = makeReadout(data.span === "year" ? "Tap a bar to see that month." : "Tap a bar to see that day.");
  for (const bar of bars) {
    const column = make(bar.value === null ? "span" : "button", "column");
    if (bar.value !== null) {
      const fill = make("span", `bar ${name === "rating" ? moodClass(bar.value) : ""}`);
      fill.style.height = `${(100 * bar.value) / scale.top}%`;
      column.append(fill);
      const text = `${bar.name}: ${say(bar.value)}`;
      column.setAttribute("aria-label", `${title}, ${text}`);
      column.onclick = () => readout.show(column, bar, text);
      column.onfocus = column.onclick;
      column.onpointerenter = (event) => event.pointerType === "mouse" && column.onclick();
    }
    columns.append(column);
    ticks.append(make("span", "", bar.tick));
  }
  plot.append(columns);
  box.append(plot, ticks, readout);
  return box;
}

// Every day of a year as a coloured square, a row for each month.
function yearGrid(data) {
  const box = make("div", "year");
  const grid = make("div", "squares");
  const readout = makeReadout("Tap a square to see that day.");
  for (let month = 1; month <= 12; month += 1) {
    const first = `${data.from.slice(0, 5)}${pad(month)}-01`;
    grid.append(make("span", "month", format(first, { month: "narrow" })));
    for (let day = first; day.slice(0, 7) === first.slice(0, 7); day = shift(day, 1)) {
      const rating = data.series.rating[Math.round((asDate(day) - asDate(data.from)) / 86400000)] ?? null;
      const square = make("span", rating === null ? "square" : `square ${moodClass(rating)}`);
      if (rating !== null) Object.assign(square.dataset, { day, rating });
      square.style.gridColumn = Number(day.slice(8)) + 1;
      square.style.gridRow = month;
      grid.append(square);
    }
  }
  // The squares are smaller than a finger, so sliding along them works too.
  const pick = (event) => {
    if (event.pointerType !== "mouse" && event.type === "pointermove" && !event.buttons) return;
    const square = document.elementFromPoint(event.clientX, event.clientY)?.closest("[data-day]");
    if (!square || !grid.contains(square)) return;
    const { day, rating } = square.dataset;
    readout.show(square, { day, to: "day" }, `${format(day, { weekday: "long", day: "numeric", month: "long" })}: ${rating}`);
  };
  grid.onpointerdown = pick;
  grid.onpointermove = pick;
  grid.setAttribute("role", "img");
  grid.setAttribute("aria-label", "Every day's rating. The bars above have each month's average, and opening a month lists its days.");
  const key = make("p", "key");
  key.append(make("span", "", "1"));
  for (let n = 1; n <= 10; n += 1) key.append(make("span", `square mood-${n}`));
  key.append(make("span", "", "10"));
  box.append(make("h3", "", "Every day"), grid, key, readout);
  return box;
}

// ---------- cards ----------

function statCard(title, tally) {
  const card = make("section", "group");
  const heading = make("h2", "", title);
  if (tally) heading.append(make("span", "tally", tally));
  const head = make("div", "head");
  head.append(heading);
  card.append(head);
  return card;
}

function measureCard(name, data) {
  const { title, unit, say, round, more, less } = MEASURES[name];
  const value = data.averages[name];
  if (value === null) return null;
  const card = statCard(title);
  const figure = make("p", "figure");
  figure.append(make("strong", "", say(value)), make("span", "", unit));
  card.append(figure);
  if (data.before[name] !== null) {
    const change = round(value) - round(data.before[name]);
    const before = nameBefore(data);
    card.append(make("p", "hint", change
      ? `${say(Math.abs(change))} ${change > 0 ? more : less} than ${before}`
      : `The same as ${before}`));
  }
  card.append(chart(name, data));
  if (name === "rating" && data.span === "year") card.append(yearGrid(data));
  return card;
}

// Names with a bar each. `most` is what a full bar means, or the biggest one if left out.
function ranking(id, rows, { say = String, most = Math.max(...rows.map((row) => row[1])), icon = () => "", all = false } = {}) {
  const box = make("div");
  const list = make("ul", "ranking");
  const full = all || rows.length <= TOP + 1 || unfolded.has(id);
  for (const [name, n] of full ? rows : rows.slice(0, TOP)) {
    const row = make("li");
    const track = make("span", "track");
    const fill = make("span");
    fill.style.width = `${most ? (100 * n) / most : 0}%`;
    track.append(fill);
    row.append(make("span", "name", [icon(name), name].filter(Boolean).join(" ")), make("span", "amount", say(n)), track);
    list.append(row);
  }
  box.append(list);
  if (!all && rows.length > TOP + 1) {
    const more = plainButton(full ? "Show less" : "Show more", () => {
      if (full) unfolded.delete(id);
      else unfolded.add(id);
      const next = ranking(id, rows, { say, most, icon });
      box.replaceWith(next);
      next.querySelector("[aria-expanded]").focus({ preventScroll: true });
    });
    more.setAttribute("aria-expanded", String(full));
    box.append(more);
  }
  return box;
}

const iconFrom = (key) => (name) => {
  const group = groups.find((g) => g.key === key);
  return group && resolve(group, name)?.icon;
};

function totalsCard(data) {
  const { averages } = data;
  const rows = [];
  if (data.days) rows.push(["Days written", `${inWhole(data.written)} of ${inWhole(data.days)}`]);
  if (data.words) rows.push(["Words written", inWhole(data.words)]);
  if (averages.heart !== null) rows.push(["Resting heart rate", `${inWhole(averages.heart)} bpm on average`]);
  if (data.distance) rows.push(["Travelled", `${data.distance < 100 ? oneDecimal(data.distance) : inWhole(data.distance)} km`]);
  if (data.workouts.total) rows.push(["Workouts", `${inWhole(data.workouts.total)}`]);
  if (data.calendar) rows.push(["Calendar", count(data.calendar, "event")]);
  if (data.files) rows.push(["Files changed in Nextcloud", inWhole(data.files)]);
  if (data.reminders) rows.push(["Reminders done", inWhole(data.reminders)]);
  if (!rows.length) return null;
  const list = make("dl", "facts group");
  for (const [name, value] of rows) list.append(factRow(name, value));
  return list;
}

function rankedCard(id, title, tally, rows, options) {
  if (!rows.length) return null;
  const card = statCard(title, tally);
  card.append(ranking(id, rows, options));
  return card;
}

function musicCard({ music }) {
  if (!music.total) return null;
  const card = statCard("Music", count(music.total, "play"));
  card.append(make("h3", "", "Artists"), ranking("artists", music.artists), make("h3", "", "Songs"), ranking("music", music.top));
  return card;
}

function spendingCard({ spending }) {
  // An overview kept on the phone from before spending was counted doesn't have it.
  if (!spending?.shops.length) return null;
  const say = (pence) => money(pence / 100);
  const card = statCard("Spending", say(spending.total));
  card.append(make("h3", "", "What on"), ranking("kinds", spending.kinds.map(([name, n]) => [upperFirst(name), n]), { say }),
    make("h3", "", "Where"), ranking("shops", spending.shops, { say }));
  return card;
}

function spanPicker() {
  const box = make("div", "spans");
  box.setAttribute("role", "group");
  box.setAttribute("aria-label", "How much to show");
  for (const span of SPANS) {
    const button = make("button", "", upperFirst(span));
    button.dataset.span = span;
    button.setAttribute("aria-pressed", String(span === period.span));
    button.onclick = () => {
      lookAt(span, period.day);
      document.querySelector(`[data-span=${span}]`).focus({ preventScroll: true });
    };
    box.append(button);
  }
  return box;
}

function renderOverview(trouble = "") {
  if (!overviewing()) return;
  const box = $("overview");
  const data = overviews.get(rangeKey());
  const here = period.span;
  const cards = [spanPicker()];
  if (!isCurrent(range())) {
    const back = make("p", "notice");
    back.append(plainButton(`Go to this ${here}`, () => lookAt(period.span, now.day)));
    cards.push(back);
  }
  if (trouble || !data) {
    let text = `Counting this ${here}…`;
    if (trouble === "offline") {
      text = data ? "Offline, so this is from the last time it was opened with a connection."
        : `Offline, and this ${here} isn't on this device.`;
    } else if (trouble) text = trouble;
    const note = make("p", "hint", text);
    note.id = "stale";
    note.setAttribute("role", "status");
    cards.push(note);
  }
  if (data) {
    const days = { say: (n) => count(n, "day") };
    const found = [
      measureCard("rating", data),
      totalsCard(data),
      data.days ? rankedCard("goals", "Goals", `out of ${count(data.days, "day")}`, data.goals,
        { most: data.days, icon: iconFrom(GOALS), all: true }) : null,
      ...data.groups.map(({ key, name, top }) => rankedCard(`group ${key}`, name, "", top, { ...days, icon: iconFrom(key) })),
      rankedCard("songs", "Your songs", "", data.songs, days),
      measureCard("sleep", data),
      measureCard("steps", data),
      // An overview kept on the phone from before places were counted doesn't have them.
      data.places ? rankedCard("places", "Where you went", "", data.places.top, days) : null,
      spendingCard(data),
      musicCard(data),
      rankedCard("games", "Time in games", inHours(data.games.total), data.games.top, { say: inHours }),
      rankedCard("watching", "Films and TV", inHours(data.watching.total), data.watching.top, { say: inHours }),
      rankedCard("github", "GitHub", count(data.github.total, "commit"), data.github.top),
      data.workouts.top.length > 1 ? rankedCard("workouts", "Workouts", "", data.workouts.top) : null,
    ].filter(Boolean);
    cards.push(...found);
    if (!found.length) cards.push(make("p", "hint", `Nothing from this ${here}${isCurrent(range()) ? " yet" : ""}.`));
  }
  box.replaceChildren(...cards);
}
