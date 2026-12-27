"use strict";
// The Trends tab: what tends to go with better and worse days. trends.py does the sums, and
// decides what stands out from luck. Loaded before app.js, whose helpers these functions use.

const RANGES = { all: "All time", year: "Past year", season: "3 months" };
const WEATHER_WORDS = { clear: "on clear days", rain: "on rainy days", snow: "on snowy days", hot: "on hot days (22° or more)", cold: "on cold days (5° or less)" };
const WEATHER_ICONS = { ...SKIES, hot: "🥵", cold: "🥶" };
const CHARTS = {
  sky: ["🌦️ Weather", "the weather"], heat: ["🌡️ Temperature", "the day's top temperature"],
  sleep: ["😴 Sleep the night before", "how long you slept"], steps: ["👟 Steps", "how much you walked"],
  weekday: ["📅 Day of the week", "the day of the week"], month: ["🗓️ Time of year", "the month"],
};

const trendsBy = new Map(); // range -> the server's answer
let trendRange = "all";
const trending = () => !$("trends").hidden;

function recallTrends() {
  if (RANGES[recall("trend-range", "")]) trendRange = recall("trend-range", "");
  const kept = recall("trends-kept", null);
  if (kept?.together) trendsBy.set(kept.range, kept);
}

function dropTrends() {
  remember("trends-kept", undefined);
}

function enterTrends() {
  renderHead();
  renderTrends();
  fetchTrends();
}

async function fetchTrends() {
  const wanted = trendRange;
  try {
    await sync(); // so that what was just typed counts
    const found = await api(`/api/trends?range=${wanted}&tz=${encodeURIComponent(TZ)}`);
    const news = JSON.stringify(found) !== JSON.stringify(trendsBy.get(wanted));
    trendsBy.set(wanted, found);
    remember("trends-kept", found); // the last one looked at, for when there's no signal
    if ((news || $("trends-stale")) && wanted === trendRange) renderTrends();
  } catch (error) {
    if (wanted === trendRange) renderTrends(error.status ? error.message : "offline");
  }
}

function rangePicker() {
  const box = make("div", "spans");
  box.setAttribute("role", "group");
  box.setAttribute("aria-label", "How far back to look");
  for (const [range, title] of Object.entries(RANGES)) {
    const button = make("button", "", title);
    button.dataset.range = range;
    button.setAttribute("aria-pressed", String(range === trendRange));
    button.onclick = () => {
      trendRange = range;
      remember("trend-range", range);
      renderTrends();
      fetchTrends();
      document.querySelector(`[data-range=${range}]`).focus({ preventScroll: true });
    };
    box.append(button);
  }
  return box;
}

const percent = ({ rated, usual }) => Math.round(100 * Math.abs(rated / usual - 1));
const placeFace = (key, name) => (key === "places" ? make("span", "disc", "📍") : face(key, name, "disc"));

function historyCard(data) {
  const points = data.timeline;
  if (points.length < 3) return null;
  const card = statCard("Your ratings over time");
  const weekly = data.range === "season";
  // Leave a gap where nothing was rated for a while.
  const byDay = new Map(points.map(([day, ...rest]) => [day, rest]));
  const places = [];
  let year = "";
  for (let day = points[0][0]; day <= points.at(-1)[0];) {
    const [value = null, n = 0] = byDay.get(day) || [];
    const name = weekly ? `Week of ${format(day, { day: "numeric", month: "long" })}` : format(day, { month: "long", year: "numeric" });
    let tick = "";
    if (weekly) tick = places.length % 4 ? "" : format(day, { day: "numeric", month: "short" });
    else if (data.range === "year") tick = places.length % 2 ? "" : format(day, { month: "short" });
    else if (day.slice(0, 4) !== year && day.slice(5, 7) === "01") tick = day.slice(0, 4);
    year = day.slice(0, 4);
    places.push({ value, name, tick, day, ...(weekly ? {} : { to: "month" }), text: value === null ? "" : `${name}: ${oneDecimal(value)}, from ${count(n, "day")}` });
    day = weekly ? shift(day, 7) : `${shift(day, 31).slice(0, 7)}-01`;
  }
  const values = points.map(([, value]) => value);
  const low = Math.max(0, Math.floor(Math.min(...values) - 0.5));
  const high = Math.min(10, Math.ceil(Math.max(...values) + 0.5));
  const readout = makeReadout(weekly ? "Each point is a week. Tap to see one." : "Each point is a month. Tap to see one.");
  card.append(moodLine(places, readout, { low, high, dots: places.length <= 14 }), readout);
  return card;
}

// Days with something against other days in the same months, as a bar for how far apart they are.
function liftCard(title, rows, hint) {
  if (!rows.length) return null;
  const card = statCard(title);
  card.append(make("p", "hint", hint));
  const most = Math.max(...rows.map(percent));
  const list = make("ul", "lifts");
  for (const row of rows) {
    const { key, name, days, rated, usual } = row;
    const better = rated > usual;
    const item = make("li", toneClass(rated - usual));
    const words = make("div", "lift-words");
    const line = make("p", "lift-name");
    line.append(make("strong", "", name), make("span", "lift-size", `${better ? "▲" : "▼"} ${percent(row)}% ${better ? "higher" : "lower"}`));
    const track = make("span", "lift-track");
    const fill = make("span");
    fill.style.width = `${(100 * percent(row)) / most}%`;
    track.append(fill);
    words.append(line, track, make("span", "small", `${oneDecimal(rated)} on ${count(days, "day")} with it, ${oneDecimal(usual)} without`));
    item.append(placeFace(key, name), words);
    list.append(item);
  }
  card.append(list);
  return card;
}

const times = (n) => (n >= 1.95 ? `${oneDecimal(n)} times as often` : `${Math.round(100 * Math.abs(n - 1))}% ${n > 1 ? "more" : "less"} often`);

function pairCard(title, rows, hint, end) {
  if (!rows.length) return null;
  const card = statCard(title);
  card.append(make("p", "hint", hint));
  const list = make("ul", "pairs");
  for (const { a, b, days, times: often } of rows) {
    const item = make("li");
    const faces = make("span", "pair-faces");
    faces.append(placeFace(...a), placeFace(...b));
    const words = make("div");
    words.append(make("strong", "", `${a[1]} and ${b[1]}`),
      make("span", "small", `${days ? `Together on ${count(days, "day")}` : "Never on the same day"}, ${times(often)} ${end}`));
    item.append(faces, words);
    list.append(item);
  }
  card.append(list);
  return card;
}

function weatherCard(rows) {
  if (!rows.length) return null;
  const card = statCard("What you do in different weather");
  const list = make("ul", "pairs");
  for (const { sky, key, name, days, times: often } of rows) {
    const item = make("li");
    const faces = make("span", "pair-faces");
    faces.append(make("span", "disc", WEATHER_ICONS[sky]), placeFace(key, name));
    const words = make("div");
    words.append(make("strong", "", `${name}: ${times(often)}`), make("span", "small", `${WEATHER_WORDS[sky]}. ${count(days, "day")}.`));
    item.append(faces, words);
    list.append(item);
  }
  card.append(list);
  return card;
}

// Bars up for better than usual and down for worse.
function gapCard(name, { clear, bars }) {
  const [title, thing] = CHARTS[name];
  const card = statCard(title);
  const weight = ([, n, gap]) => Math.abs(gap) * Math.sqrt(n);
  const [standout, , by] = bars.reduce((a, b) => (weight(b) > weight(a) ? b : a));
  card.append(make("p", "hint", clear ? `Ratings do change with ${thing}. What stands out most is “${standout}”, with ${by > 0 ? "higher" : "lower"} ratings.` : `No clear link between ${thing} and your ratings.`));
  const most = Math.max(0.8, ...bars.map(([, , gap]) => Math.abs(gap)));
  const box = make("div", `gaps ${clear ? "" : "unclear"}`);
  const readout = makeReadout("Tap a bar to see the numbers.");
  for (const [label, n, gap] of bars) {
    const size = oneDecimal(Math.abs(gap));
    const text = `${upperFirst(label)}: ${size === "0" ? "about usual" : `${size} ${gap > 0 ? "above" : "below"} usual`}, from ${count(n, "day")}`;
    const column = make("button", `gap ${toneClass(gap)}`);
    column.setAttribute("aria-label", text);
    const half = make("span", "gap-plot");
    const bar = make("span", gap >= 0 ? "up" : "down");
    bar.style.height = `${(50 * Math.abs(gap)) / most}%`;
    half.append(bar);
    column.append(half, make("span", "gap-name", name === "sky" ? `${SKIES[label]}\n${label}` : label));
    column.onclick = () => readout.show(column, {}, text);
    column.onpointerenter = (event) => event.pointerType === "mouse" && column.onclick();
    box.append(column);
  }
  card.append(box, readout);
  return card;
}

function renderTrends(trouble = "") {
  if (!trending()) return;
  const data = trendsBy.get(trendRange);
  const cards = [rangePicker()];
  if (trouble || !data) {
    let text = "Looking for patterns…";
    if (trouble === "offline") {
      text = data ? "Offline, so this is from the last time it was opened with a connection." : "Offline, and this isn't on this device.";
    } else if (trouble) text = trouble;
    const note = make("p", "hint", text);
    note.id = "trends-stale";
    note.setAttribute("role", "status");
    cards.push(note);
  }
  if (data?.rated) {
    const found = [
      historyCard(data),
      liftCard("😊 Better days", data.better, "Days with these are rated higher than other days in the same months."),
      liftCard("😔 Harder days", data.worse, "Days with these are rated lower than other days in the same months."),
      liftCard("The day after", data.after, "How the next day is rated."),
      pairCard("Often together", data.together, "These turn up on the same day far more than luck would explain.", "than by luck"),
      pairCard("Rarely together", data.apart, "These avoid each other.", "than by luck"),
      ...["sky", "heat"].filter((name) => data.charts[name]).map((name) => gapCard(name, data.charts[name])),
      weatherCard(data.weather),
      ...["sleep", "steps", "weekday", "month"].filter((name) => data.charts[name]).map((name) => gapCard(name, data.charts[name])),
    ].filter(Boolean);
    cards.push(...found);
    if (!data.better.length && !data.worse.length) {
      cards.push(make("p", "hint", "Nothing stands out from luck yet. Things need at least 15 days, and more days make smaller links show."));
    }
    cards.push(make("p", "hint", `From ${count(data.rated, "rated day")}. These are patterns, not causes: a better day might be why you did something, rather than the other way round. With this many things compared, one or two may still be luck.`));
  } else if (data) cards.push(make("p", "hint", "Nothing to compare yet. Trends appear once there are a few weeks of rated days."));
  $("trends").replaceChildren(...cards);
}
