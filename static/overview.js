"use strict";
// The Overview tab: numbers for a week, month or year. The server counts them from the files
// (stats.py) and this draws them. Loaded before app.js, whose helpers these functions use.

const SPANS = ["week", "month", "year"];
const TOP = 5;
const SHAPE = 7; // the same number as in stats.py: answers kept from before a change don't fit any more
const BUBBLES = 9;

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
    if (kept?.shape === SHAPE) overviews.set(`${span}/${kept.from}`, kept);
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
  sleep: { title: "Sleep", unit: "a night", icon: "😴", say: inHours, more: "more", less: "less" },
  steps: { title: "Steps", unit: "steps a day", icon: "👟", say: inWhole, more: "more", less: "fewer" },
};

// Happy and sad colours for how far a rating is from usual: green for better, red for worse.
const toneClass = (gap) => moodClass(5.5 + gap * 3);

// The top of the scale and the lines across it.
function scaleFor(name, highest) {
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

const longDay = (day) => format(day, { weekday: "long", day: "numeric", month: "long" });

function svgNode(tag, attributes = {}, className = "") {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
  if (className) node.setAttribute("class", className);
  return node;
}

// A curve through points that never swings past them, for a box 100 wide and 100 high.
function curve(points) {
  let path = `M${points[0].x} ${points[0].y}`;
  for (let i = 1; i < points.length; i += 1) {
    const [a, b] = [points[i - 1], points[i]];
    const middle = (a.x + b.x) / 2;
    path += `C${middle} ${a.y} ${middle} ${b.y} ${b.x} ${b.y}`;
  }
  return path;
}

// Ratings as a line that turns from red to green as it climbs. `places` is [{value, name, tick, ...}],
// and `low` and `high` are the ratings at the bottom and top.
let drawn = 0;
function moodLine(places, readout, { low = 0, high = 10, dots = true } = {}) {
  const box = make("div", `mood-line ${dots === "numbers" ? "numbers" : ""}`);
  const plot = make("div", "mood-plot");
  drawn += 1;
  const id = `mood-${drawn}`;
  const svg = svgNode("svg", { viewBox: "0 0 100 100", preserveAspectRatio: "none", "aria-hidden": "true" });
  const y = (value) => 100 - (100 * (value - low)) / (high - low);
  const colours = svgNode("linearGradient", { id, gradientUnits: "userSpaceOnUse", x1: 0, x2: 0, y1: y(1), y2: y(10) });
  for (let n = 1; n <= 10; n += 1) colours.append(svgNode("stop", { offset: `${(100 * (n - 1)) / 9}%` }, `mood-${n}`));
  svg.append(colours);
  const across = (i) => (100 * (i + 0.5)) / places.length;
  const runs = [[]];
  places.forEach(({ value }, i) => {
    if (value === null) runs.push([]);
    else runs.at(-1).push({ x: across(i), y: y(value) });
  });
  for (const run of runs.filter((r) => r.length > 1)) {
    const line = curve(run);
    svg.append(
      svgNode("path", { d: `${line}L${run.at(-1).x} 100L${run[0].x} 100Z`, fill: `url(#${id})` }, "mood-under"),
      svgNode("path", { d: line, stroke: `url(#${id})` }, "mood-over"),
    );
  }
  plot.append(svg);
  for (const value of [low, high]) {
    const edge = make("span", "mood-edge", String(value));
    edge.style.top = `${y(value)}%`;
    if (value) plot.append(edge);
  }
  const ticks = make("div", "mood-ticks");
  places.forEach((place, i) => {
    const tick = make("span", "", place.tick);
    tick.style.left = `${across(i)}%`;
    ticks.append(tick);
    if (place.value === null) return;
    const dot = make("button", `mood-dot ${moodClass(place.value)} ${dots ? "" : "quiet"}`, dots === "numbers" ? oneDecimal(place.value) : "");
    dot.style.left = `${across(i)}%`;
    dot.style.top = `${y(place.value)}%`;
    dot.style.width = dots === "numbers" ? "" : `${Math.min(100 / places.length, 9)}%`;
    const text = place.text || `${place.name}: ${oneDecimal(place.value)}`;
    dot.setAttribute("aria-label", text);
    dot.onclick = () => readout.show(dot, place, text);
    dot.onfocus = dot.onclick;
    dot.onpointerenter = (event) => event.pointerType === "mouse" && dot.onclick();
    plot.append(dot);
  });
  box.append(plot, ticks);
  return box;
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
    line.replaceChildren(make("span", "", text));
    if (place.to) line.append(plainButton(place.to === "month" ? "Open month" : "Open day", () => {
      if (place.to === "month") {
        if (!overviewing()) showTab("overview");
        return lookAt("month", place.day);
      }
      return openDay(place.day);
    }));
    if (place.thing) line.append(plainButton("See its trends", () => openThing(...place.thing)));
  };
  return line;
}

function openDay(day) {
  open(day);
  showTab("day");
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
      const fill = make("span", `bar of-${name}`);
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
  for (let month = 1; month <= 12; month += 1) {
    const first = `${data.from.slice(0, 5)}${pad(month)}-01`;
    grid.append(make("span", "month", format(first, { month: "narrow" })));
    for (let day = first; day.slice(0, 7) === first.slice(0, 7); day = shift(day, 1)) {
      const rating = data.series.rating[Math.round((asDate(day) - asDate(data.from)) / 86400000)] ?? null;
      const square = make("span", rating === null ? "square" : `square ${moodClass(rating)}`);
      if (day <= now.day) Object.assign(square.dataset, { day, rating: rating ?? "not rated" });
      square.style.gridColumn = Number(day.slice(8)) + 1;
      square.style.gridRow = month;
      grid.append(square);
    }
  }
  // The squares are smaller than a finger. So the day under it is named above it, sliding moves to
  // another, and it opens on letting go. Scrolling the page cancels that.
  const bubble = make("span", "day-bubble");
  bubble.hidden = true;
  let picked = null;
  const drop = () => {
    picked?.classList.remove("picked");
    picked = null;
    bubble.hidden = true;
  };
  const pick = (event) => {
    if (event.pointerType !== "mouse" && event.type === "pointermove" && !picked) return;
    const square = document.elementFromPoint(event.clientX, event.clientY)?.closest("[data-day]");
    if (!square || !grid.contains(square)) return drop();
    if (square === picked) return;
    drop();
    picked = square;
    square.classList.add("picked");
    const { day, rating } = square.dataset;
    bubble.textContent = `${format(day, { weekday: "short", day: "numeric", month: "long" })}: ${rating}`;
    bubble.hidden = false;
    const half = bubble.offsetWidth / 2;
    bubble.style.left = `${Math.min(grid.clientWidth - half, Math.max(half, square.offsetLeft + square.offsetWidth / 2))}px`;
    bubble.style.top = `${square.offsetTop}px`;
  };
  grid.append(bubble);
  grid.onpointerdown = pick;
  grid.onpointermove = pick;
  grid.onpointercancel = drop;
  grid.onpointerleave = drop;
  // Otherwise the tap goes on to press whatever the Day tab has in the same spot.
  grid.addEventListener("touchend", (event) => event.cancelable && event.preventDefault());
  grid.onpointerup = (event) => {
    if (event.button) return;
    const day = picked?.dataset.day;
    drop();
    if (day) openDay(day);
  };
  grid.setAttribute("role", "img");
  grid.setAttribute("aria-label", "Every day's rating. The bars above have each month's average, and opening a month lists its days.");
  box.append(make("h3", "", "Every day"), grid, colourKey("1", "10"),
    make("p", "hint", "Tap a day to open it. Hold and slide to find the right one."));
  return box;
}

function colourKey(from, to) {
  const key = make("p", "key");
  key.append(make("span", "", from));
  for (let n = 1; n <= 10; n += 1) key.append(make("span", `square mood-${n}`));
  key.append(make("span", "", to));
  return key;
}

// A month laid out like a calendar, each day in the colour of its rating.
function monthGrid(data) {
  const grid = make("div", "calendar");
  for (let i = 0; i < 7; i += 1) grid.append(make("span", "weekday", format(shift("2026-12-21", i), { weekday: "narrow" })));
  for (let day = data.from, i = 0; day <= data.to; day = shift(day, 1), i += 1) {
    const rating = data.series.rating[i] ?? null;
    const cell = make(day <= now.day ? "button" : "span", `date ${rating === null ? "" : moodClass(rating)}`, String(i + 1));
    if (!i) cell.style.gridColumnStart = ((asDate(day).getUTCDay() + 6) % 7) + 1;
    if (day <= now.day) {
      cell.setAttribute("aria-label", `Open ${longDay(day)}, ${rating === null ? "not rated" : `rated ${oneDecimal(rating)}`}`);
      cell.onclick = () => openDay(day);
    }
    grid.append(cell);
  }
  return [grid, colourKey("1", "10"), make("p", "hint", "Tap a day to open it.")];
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

const change = (now_, before, { say, more, less }, data) => {
  if (now_ === null || before === null) return "";
  const said = say(Math.abs(now_ - before));
  if (said === say(0)) return `same as ${nameBefore(data)}`;
  return `${now_ > before ? "▲" : "▼"} ${said} ${now_ > before ? more : less} than ${nameBefore(data)}`;
};

const SKIES = { clear: "☀️", cloudy: "☁️", drizzle: "🌦️", rain: "🌧️", snow: "❄️" };

// The big card at the top, in the colour of the average.
function moodCard(data) {
  const value = data.averages.rating;
  if (value === null) return null;
  const card = make("section", `group mood-card ${moodClass(value)}`);
  const top = make("div", "mood-top");
  const words = make("div");
  words.append(make("h2", "", "Average rating"),
    make("p", "mood-change", change(value, data.before.rating, { say: oneDecimal, more: "higher", less: "lower" }, data)));
  top.append(make("strong", "mood-blob", oneDecimal(value)), words);
  card.append(top);
  if (data.span === "month") card.append(...monthGrid(data));
  else {
    const readout = makeReadout(data.span === "year" ? "Tap a dot to see that month." : "Tap a dot to see that day.");
    const places = barsFor(data, data.series.rating);
    if (data.span === "week") {
      places.forEach((place, i) => { place.tick = [place.tick, SKIES[data.series.sky[i]]].filter(Boolean).join("\n"); });
    }
    card.append(moodLine(places, readout, { dots: data.span === "week" ? "numbers" : true }), readout);
  }
  const ratings = data.series.rating.filter((n) => n !== null);
  card.append(moodSplit(ratings));
  if (data.span === "year") card.append(yearGrid(data));
  return card;
}

// How many good, middling and hard days there were, as one bar.
function moodSplit(ratings) {
  const parts = [["Good", 9, ratings.filter((n) => n >= 7).length], ["In between", 5, ratings.filter((n) => n > 4 && n < 7).length],
    ["Hard", 1, ratings.filter((n) => n <= 4).length]].filter(([, , n]) => n);
  const box = make("div", "split");
  const bar = make("div", "split-bar");
  const names = make("p", "split-names");
  for (const [name, mood, n] of parts) {
    const part = make("span", `mood-${mood}`);
    part.style.flexGrow = n;
    bar.append(part);
    const label = make("span");
    label.append(make("i", `mood-${mood}`), `${name} ${n}`);
    names.append(label);
  }
  box.append(bar, names);
  return box;
}

// The share of a normal curve below a point, that many standard deviations from the average.
function normalBelow(z) {
  const t = 1 / (1 + 0.2316419 * Math.abs(z));
  const tail = (Math.exp(-z * z / 2) / Math.sqrt(2 * Math.PI))
    * t * (0.31938153 + t * (-0.356563782 + t * (1.781477937 + t * (-1.821255978 + t * 1.330274429))));
  return z > 0 ? 1 - tail : tail;
}

// How many days got each rating next to a normal curve with the same average and spread.
// `counted` is [[rating, days]]. Halves are put with the rating above.
function spreadOf(counted) {
  const total = counted.reduce((sum, [, n]) => sum + n, 0);
  const middle = counted.reduce((sum, [rating, n]) => sum + rating * n, 0) / total;
  const wide = Math.sqrt(counted.reduce((sum, [rating, n]) => sum + n * (rating - middle) ** 2, 0) / total);
  const lowest = Math.min(1, ...counted.map(([rating]) => Math.round(rating)));
  const bars = [];
  for (let rating = lowest; rating <= 10; rating += 1) {
    // Nothing can be rated past the ends, so what the curve has out there goes to the last bars.
    const below = rating === lowest ? 0 : normalBelow((rating - 0.5 - middle) / wide);
    const above = rating === 10 ? 1 : normalBelow((rating + 0.5 - middle) / wide);
    bars.push({ rating, days: counted.reduce((sum, [n, days]) => sum + (Math.round(n) === rating ? days : 0), 0), expected: total * (above - below) });
  }
  // The share of days that would have to move to fit the curve, less what luck alone would leave.
  const off = bars.reduce((sum, { days, expected }) => sum + Math.abs(days - expected), 0) / 2 / total;
  const luck = bars.reduce((sum, { expected }) => sum + Math.sqrt((expected / total) * (1 - expected / total)), 0) * 0.4 / Math.sqrt(total);
  return { total, middle, wide, bars, off, beyondLuck: off - luck };
}

function spreadCard(counted) {
  const { total, middle, wide, bars, off, beyondLuck } = spreadOf(counted);
  if (total < 30 || !wide) return null;
  const card = statCard("🔔 How your ratings are spread");
  let fit = "Not much like a normal curve";
  if (beyondLuck < 0.07) fit = beyondLuck < 0.03 ? "Very close to a normal curve" : "Fairly close to a normal curve";
  // With this few, even ratings spread evenly from 1 to 10 can look close.
  if (beyondLuck < 0.07 && total < 300) fit = `Could be a normal curve, but ${count(total, "day")} is too few to be sure`;
  card.append(make("p", "answer", `${fit}: ${Math.round(100 * (1 - off))}% of days are where it would put them.`),
    make("p", "hint", `The line is a normal curve with your average, ${oneDecimal(middle)}, and your spread, ${oneDecimal(wide)} either side.`));
  const height = (rating) => (total / (wide * Math.sqrt(2 * Math.PI))) * Math.exp(-(((rating - middle) / wide) ** 2) / 2);
  const scale = scaleFor("days", Math.max(...bars.map(({ days }) => days), height(middle)));
  const box = make("div", "chart");
  const plot = make("div", "plot");
  for (const value of scale.lines) {
    const line = make("span", "gridline");
    line.style.bottom = `${(100 * value) / scale.top}%`;
    line.append(make("span", "", scale.label(value)));
    plot.append(line);
  }
  const columns = make("div", "columns of-few");
  const ticks = make("div", "ticks of-few");
  const readout = makeReadout("Tap a bar to see the numbers.");
  for (const { rating, days, expected } of bars) {
    const column = make("button", `column ${moodClass(rating)}`);
    const text = `Rated ${rating}: ${count(days, "day")}, ${Math.round((100 * days) / total)}%. The curve would have ${inWhole(expected)}.`;
    column.setAttribute("aria-label", text);
    if (days) {
      const fill = make("span", "bar");
      fill.style.height = `${(100 * days) / scale.top}%`;
      column.append(fill);
    }
    column.onclick = () => readout.show(column, {}, text);
    column.onfocus = column.onclick;
    column.onpointerenter = (event) => event.pointerType === "mouse" && column.onclick();
    columns.append(column);
    ticks.append(make("span", "", String(rating)));
  }
  const svg = svgNode("svg", { viewBox: "0 0 100 100", preserveAspectRatio: "none", "aria-hidden": "true" }, "bell");
  const points = Array.from({ length: 101 }, (_, x) => `${x} ${100 - (100 * height(bars[0].rating - 0.5 + (x * bars.length) / 100)) / scale.top}`);
  svg.append(svgNode("path", { d: `M${points.join("L")}` }));
  plot.append(columns, svg);
  box.append(plot, ticks, readout);
  card.append(box);
  return card;
}

// The best and hardest days, when there are enough to choose from.
function extremes(data) {
  const rated = data.series.rating.map((rating, i) => ({ rating, day: shift(data.from, i) })).filter(({ rating }) => rating !== null);
  if (rated.length < 3) return null;
  const best = rated.reduce((a, b) => (b.rating >= a.rating ? b : a));
  const worst = rated.reduce((a, b) => (b.rating <= a.rating ? b : a));
  if (best.rating === worst.rating) return null;
  const box = make("div", "extremes");
  for (const [title, { rating, day }] of [["Best day", best], ["Hardest day", worst]]) {
    const button = make("button", `extreme ${moodClass(rating)}`);
    button.append(make("span", "small", title), make("strong", "", oneDecimal(rating)),
      make("span", "", format(day, { weekday: "short", day: "numeric", month: "short" })));
    button.onclick = () => openDay(day);
    box.append(button);
  }
  return box;
}

// Names, each on a bar. `most` is what a full bar means, or the biggest one if left out.
function ranking(id, rows, { say = String, most = Math.max(...rows.map((row) => row[1])), icon = () => "" } = {}) {
  const box = make("div");
  const list = make("ul", "ranking");
  const full = rows.length <= TOP + 1 || unfolded.has(id);
  for (const [name, n] of full ? rows : rows.slice(0, TOP)) {
    const row = make("li");
    const fill = make("span", "fill");
    fill.style.width = `${most ? (100 * n) / most : 0}%`;
    row.append(fill, make("span", "name", [icon(name), name].filter(Boolean).join(" ")), make("span", "amount", say(n)));
    list.append(row);
  }
  box.append(list);
  if (rows.length > TOP + 1) {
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

// A round picture of something from the lists: its icon, or its first letter.
function face(key, name, className) {
  const icon = iconFrom(key)(name);
  return make("span", `${className} ${icon ? "" : "letter"}`, icon || [...name][0].toUpperCase());
}

// Bigger for more days, and coloured by how those days were rated next to the rest.
function bubbleCard({ key, name, top }, usual, withKey) {
  const card = statCard(name);
  const field = make("div", "bubbles");
  const id = `group ${key}`;
  const full = top.length <= BUBBLES + 1 || unfolded.has(id);
  const readout = makeReadout("Tap one to see how those days went.");
  for (const [item, n, mood] of full ? top : top.slice(0, BUBBLES)) {
    const known = typeof mood === "number" && usual !== null;
    const bubble = make("button", "bubble");
    const ball = face(key, item, `ball ${known ? toneClass(mood - usual) : ""}`);
    const size = 40 + 48 * Math.sqrt(n / top[0][1]);
    ball.style.width = `${size}px`;
    ball.style.height = `${size}px`;
    ball.style.fontSize = `${size * 0.42}px`;
    bubble.append(ball, make("span", "bubble-name", item), make("span", "bubble-count", String(n)));
    const text = `${item}: ${count(n, "day")}${known ? `, rated ${oneDecimal(mood)} on average` : ""}`;
    bubble.setAttribute("aria-label", text);
    bubble.onclick = () => readout.show(bubble, { thing: [key, item] }, text);
    field.append(bubble);
  }
  card.append(field);
  if (withKey) card.append(colourKey("Worse days than usual", "Better"));
  card.append(readout);
  if (top.length > BUBBLES + 1) {
    const more = plainButton(full ? "Show fewer" : `Show all ${top.length}`, () => {
      if (full) unfolded.delete(id);
      else unfolded.add(id);
      const next = bubbleCard({ key, name, top }, usual, withKey);
      card.replaceWith(next);
      next.querySelector("[aria-expanded]").focus({ preventScroll: true });
    });
    more.setAttribute("aria-expanded", String(full));
    card.append(more);
  }
  return card;
}

function goalsCard({ goals, days }) {
  if (!goals.length || !days) return null;
  const card = statCard("Goals", `out of ${count(days, "day")}`);
  const field = make("div", "rings");
  for (const [name, n] of goals) {
    const goal = make("div", "ring-item");
    const ring = make("span", "ring");
    ring.style.setProperty("--part", `${(100 * n) / days}%`);
    ring.append(face(GOALS, name, "ring-face"));
    goal.append(ring, make("span", "bubble-name", name), make("span", "bubble-count", String(n)));
    field.append(goal);
  }
  card.append(field);
  return card;
}

// Small bars with no scale, to show the shape of a week, month or year.
function spark(name, data) {
  const bars = barsFor(data, data.series[name]);
  const most = Math.max(...bars.map((bar) => bar.value || 0));
  const box = make("span", "spark");
  for (const { value } of bars) {
    const bar = make("span", `bar of-${name}`);
    bar.style.height = value === null ? "0" : `${Math.max(6, (100 * value) / most)}%`;
    if (value === null) bar.style.minHeight = "0";
    box.append(bar);
  }
  return box;
}

// Numbers as tiles. Sleep and steps open into a full chart.
function tiles(data) {
  const { averages, before } = data;
  const box = make("div", "tiles");
  const tile = (icon, value, unit, note = "", tag = "div") => {
    const node = make(tag, "tile");
    node.append(make("span", "tile-icon", icon), make("strong", "", value), make("span", "small", unit));
    if (note) node.append(make("span", "small", note));
    box.append(node);
    return node;
  };
  for (const [name, measure] of Object.entries(MEASURES)) {
    if (averages[name] === null) continue;
    const id = `chart ${name}`;
    const node = tile(measure.icon, measure.say(averages[name]), measure.unit, change(averages[name], before[name], measure, data), "button");
    node.append(spark(name, data));
    node.setAttribute("aria-expanded", String(unfolded.has(id)));
    node.dataset.chart = name;
    node.onclick = () => {
      if (unfolded.has(id)) unfolded.delete(id);
      else unfolded.add(id);
      const next = tiles(data);
      box.replaceWith(next);
      next.querySelector(`[data-chart=${name}]`).focus({ preventScroll: true });
    };
  }
  for (const name of Object.keys(MEASURES)) {
    if (averages[name] === null || !unfolded.has(`chart ${name}`)) continue;
    const wide = make("div", "tile wide");
    wide.append(make("h3", "", MEASURES[name].title), chart(name, data));
    box.append(wide);
  }
  if (data.days) tile("📖", `${inWhole(data.written)} of ${inWhole(data.days)}`, "days written");
  if (data.words) tile("✍️", inWhole(data.words), "words written");
  if (data.distance) tile("🧭", `${data.distance < 100 ? oneDecimal(data.distance) : inWhole(data.distance)} km`, "travelled");
  if (averages.heart !== null) tile("❤️", `${inWhole(averages.heart)} bpm`, "resting heart rate");
  if (data.workouts.total) tile("🏋️", inWhole(data.workouts.total), data.workouts.total === 1 ? "workout" : "workouts");
  if (data.calendar) tile("📅", inWhole(data.calendar), data.calendar === 1 ? "calendar event" : "calendar events");
  if (data.files) tile("🗂️", inWhole(data.files), data.files === 1 ? "file changed" : "files changed");
  if (data.reminders) tile("✅", inWhole(data.reminders), data.reminders === 1 ? "reminder done" : "reminders done");
  if (data.github.total) tile("💻", inWhole(data.github.total), data.github.total === 1 ? "commit" : "commits");
  const small = [...box.children].filter((node) => !node.classList.contains("wide"));
  if (small.length % 2) small.at(-1).classList.add("wide"); // nobody next to it
  return small.length ? box : null;
}

function rankedCard(id, title, tally, rows, options) {
  if (!rows.length) return null;
  const card = statCard(title, tally);
  card.append(ranking(id, rows, options));
  return card;
}

function musicCard({ music }) {
  if (!music.total) return null;
  const card = statCard("🎧 Music", count(music.total, "play"));
  card.append(make("h3", "", "Artists"), ranking("artists", music.artists), make("h3", "", "Songs"), ranking("music", music.top));
  return card;
}

function spendingCard({ spending }) {
  if (!spending.shops.length) return null;
  const say = (pence) => money(pence / 100);
  const card = statCard("💷 Spending", say(spending.total));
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
    const usual = data.averages.rating;
    const found = [
      summaryCard(data.summary),
      moodCard(data),
      extremes(data),
      data.span === "year" ? spreadCard(data.series.rating.filter((n) => n !== null).map((n) => [n, 1])) : null,
      tiles(data),
      mapCard(data),
      goalsCard(data),
      ...data.groups.map((group, i) => bubbleCard(group, usual, !i && usual !== null)),
      rankedCard("places", "📍 Where you went", "", data.places.top, days),
      rankedCard("songs", "🎵 Your songs", "", data.songs, days),
      spendingCard(data),
      musicCard(data),
      rankedCard("games", "🎮 Time in games", inHours(data.games.total), data.games.top, { say: inHours }),
      rankedCard("watching", "🍿 Films and TV", inHours(data.watching.total), data.watching.top, { say: inHours }),
      rankedCard("discord", "💬 Discord", [count(data.discord.total, "message"), data.called && `${inHours(data.called)} in calls`].filter(Boolean).join(", "), data.discord.top),
      rankedCard("whatsapp", "💬 WhatsApp", count(data.whatsapp.total, "message"), data.whatsapp.top),
      rankedCard("instagram", "💬 Instagram", count(data.instagram.total, "message"), data.instagram.top),
      data.github.top.length > 1 ? rankedCard("github", "💻 GitHub", count(data.github.total, "commit"), data.github.top) : null,
      data.workouts.top.length > 1 ? rankedCard("workouts", "🏋️ Workouts", "", data.workouts.top) : null,
    ].filter(Boolean);
    cards.push(...found);
    if (!found.length) cards.push(make("p", "hint", `Nothing from this ${here}${isCurrent(range()) ? " yet" : ""}.`));
  }
  box.replaceChildren(...cards);
}
