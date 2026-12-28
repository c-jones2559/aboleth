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

const trendsBy = new Map(); // range, or range and thing -> the server's answer
let trendRange = "all";
let trendThing = null; // {key, name} when looking at one activity, person, game or place
let thingSearch = "";
let trendsTop = 0; // how far down the full list was, to go back to
const trendsKey = () => (trendThing ? `${trendRange}/${trendThing.key}/${trendThing.name}` : trendRange);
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

function openThing(key, name) {
  if (trending() && !trendThing) trendsTop = window.scrollY;
  trendThing = { key, name };
  if (!trending()) return showTab("trends");
  enterTrends();
  window.scrollTo({ top: 0 });
}

function closeThing() {
  trendThing = null;
  enterTrends();
  window.scrollTo({ top: trendsTop });
}

async function fetchTrends() {
  const wanted = trendsKey();
  const thing = trendThing;
  const query = new URLSearchParams({ range: trendRange, tz: TZ, ...thing });
  try {
    await sync(); // so that what was just typed counts
    const found = await api(`/api/trends?${query}`);
    const news = JSON.stringify(found) !== JSON.stringify(trendsBy.get(wanted));
    trendsBy.set(wanted, found);
    if (!thing) remember("trends-kept", found); // the last one looked at, for when there's no signal
    if ((news || $("trends-stale")) && wanted === trendsKey()) renderTrends();
  } catch (error) {
    if (wanted === trendsKey()) renderTrends(error.status ? error.message : "offline");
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

// A name that opens the trends for just that.
function thingLink(key, name, className = "") {
  const link = make("button", `thing ${className}`, name);
  link.setAttribute("aria-label", `${name}, see its trends`);
  link.onclick = () => openThing(key, name);
  return link;
}

const withYear = (day) => format(day, { day: "numeric", month: "long", year: "numeric" });

// Finds anything that's been ticked, since the lists below only have what stands out.
function thingsCard(things) {
  const card = statCard("Look at just one");
  const search = make("input", "thing-search");
  search.type = "search";
  search.placeholder = "Activity, person, game or place";
  search.setAttribute("aria-label", "Find something to see its trends");
  search.value = thingSearch;
  const list = make("div", "things");
  const show = () => {
    thingSearch = search.value;
    const wanted = plain(search.value.trim());
    const found = things.filter(([key, name]) => (wanted ? plain(name).includes(wanted) : key !== GOALS && key !== "places"));
    list.replaceChildren(...found.slice(0, wanted ? 20 : 8).map(([key, name, n]) => {
      const chip = thingLink(key, name, "thing-chip");
      chip.prepend(key === "places" ? "📍 " : `${iconFrom(key)(name) || ""} `);
      chip.append(make("span", "small", inWhole(n)));
      return chip;
    }));
    if (!found.length) list.append(make("p", "hint", "Nothing by that name in this time."));
  };
  search.oninput = show;
  show();
  card.append(search, list);
  return card;
}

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
    line.append(trendThing ? make("strong", "", row.title) : thingLink(key, name, "whole"), make("span", "lift-size", `${better ? "▲" : "▼"} ${percent(row)}% ${better ? "higher" : "lower"}`));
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
    if (!trendThing) faces.append(placeFace(...a));
    faces.append(placeFace(...b));
    const words = make("div");
    const names = make("span", "pair-names");
    if (trendThing) names.append(thingLink(...b, "whole"));
    else names.append(thingLink(...a), " and ", thingLink(...b));
    words.append(names,
      make("span", "small", `${days ? `Together on ${count(days, "day")}` : "Never on the same day"}, ${times(often)} ${end}`));
    item.append(faces, words);
    list.append(item);
  }
  card.append(list);
  return card;
}

// Three or more things that turn up on the same days, strongest first.
function groupsCard(title, groups) {
  if (!groups?.length) return null;
  const card = statCard(title);
  card.append(make("p", "hint", "All of these turn up on the same day far more than luck would explain."));
  const list = make("ul", "pairs");
  for (const { group, days, luck, rating } of groups) {
    const item = make("li", "whole-group");
    const faces = make("span", "pair-faces");
    faces.append(...group.map(([key, name]) => placeFace(key, name)));
    const names = make("span", "pair-names");
    group.forEach(([key, name], i) => {
      if (i) names.append(i === group.length - 1 ? " and " : ", ");
      names.append(trendThing?.key === key && trendThing.name === name ? make("strong", "", name) : thingLink(key, name));
    });
    const chance = luck < 1 ? "less than one" : `about ${inWhole(luck)}`;
    const words = make("div");
    words.append(names, make("span", "small", `All ${group.length} on ${count(days, "day")}. Luck would give ${chance}.`));
    if (rating) {
      const better = rating.rated > rating.usual;
      words.append(rating.clear
        ? make("span", `small group-rating ${toneClass(rating.rated - rating.usual)}`, `${better ? "▲" : "▼"} Those days are rated ${percent(rating)}% ${better ? "higher" : "lower"}`)
        : make("span", "small", "Those days are rated about the same as others."));
    }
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
    const line = make("span", "pair-names");
    line.append(thingLink(key, name, "whole"), `: ${times(often)}`);
    words.append(line, make("span", "small", `${WEATHER_WORDS[sky]}. ${count(days, "day")}.`));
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

// Plain columns up from the bottom: {value, label, text, day, to}.
function columnsCard(title, hint, bars, { usual = 0, faint = false, named = false, tap }) {
  const card = statCard(title);
  if (hint) card.append(make("p", "hint", hint));
  const most = Math.max(usual * 1.25, ...bars.map(({ value }) => value));
  const box = make("div", `chart ${faint ? "faint" : ""}`);
  const plot = make("div", "plot");
  if (usual) {
    const line = make("span", "gridline usual");
    line.style.bottom = `${(100 * usual) / most}%`;
    line.append(make("span", "", "usual"));
    plot.append(line);
  }
  const many = bars.length > 12 ? "many" : "few";
  const columns = make("div", `columns of-${many}`);
  const ticks = make("div", `ticks of-${many} ${named ? "named" : ""}`);
  const readout = makeReadout(tap);
  for (const bar of bars) {
    const column = make("button", "column");
    column.setAttribute("aria-label", bar.text);
    if (bar.value) {
      const fill = make("span", "bar");
      fill.style.height = `${(100 * bar.value) / most}%`;
      column.append(fill);
    }
    column.onclick = () => readout.show(column, bar, bar.text);
    column.onpointerenter = (event) => event.pointerType === "mouse" && column.onclick();
    columns.append(column);
    ticks.append(make("span", "", bar.label));
  }
  plot.append(columns);
  box.append(plot, ticks);
  card.append(box, readout);
  return card;
}

function oftenCard({ range, often, first }) {
  if (often.length < 2) return null;
  const weekly = range === "season";
  const known = new Map(often.map(([day, ...rest]) => [day, rest]));
  const bars = [];
  for (let day = often[0][0]; day <= often.at(-1)[0];) {
    const [n = 0, logged = 0] = known.get(day) || [];
    const name = weekly ? `Week of ${format(day, { day: "numeric", month: "long" })}` : format(day, { month: "long", year: "numeric" });
    let label = "";
    if (weekly) label = bars.length % 4 ? "" : format(day, { day: "numeric", month: "short" });
    else if (range === "year") label = bars.length % 2 ? "" : format(day, { month: "short" });
    else if (day.slice(5, 7) === "01") label = day.slice(0, 4);
    bars.push({ value: n, label, day, ...(weekly ? {} : { to: "month" }), text: `${name}: ${logged ? `${n} of ${count(logged, "day")}` : "nothing written"}` });
    day = weekly ? shift(day, 7) : `${shift(day, 31).slice(0, 7)}-01`;
  }
  return columnsCard("How often", `Days in each ${weekly ? "week" : "month"}. The first was ${withYear(first)}.`, bars, { tap: `Tap a bar to see that ${weekly ? "week" : "month"}.` });
}

const share = (part) => (part > 0 && part < 0.01 ? "under 1%" : `${Math.round(100 * part)}%`);

function shareCard(name, { clear, bars }, { usual, name: thing }) {
  const [title, what] = CHARTS[name];
  const weight = ([, n, part]) => Math.abs(part - usual) * Math.sqrt(n);
  const [standout, , part] = bars.reduce((a, b) => (weight(b) > weight(a) ? b : a));
  const hint = clear ? `How often ${thing} comes up does change with ${what}. What stands out is “${standout}”, on ${share(part)} of days against ${share(usual)} usually.`
    : `No clear link between ${what} and how often ${thing} comes up.`;
  return columnsCard(title, hint, bars.map(([label, n, value]) => ({
    value, label: name === "sky" ? `${SKIES[label]}\n${label}` : label,
    text: `${upperFirst(label)}: on ${share(value)} of ${count(n, "day")}`,
  })), { usual, faint: !clear, named: true, tap: "Tap a bar to see the numbers." });
}

// Rating with and without the one thing being looked at, whether or not it stands out.
function thingLifts({ key, name, same, after, days, known }) {
  const rows = [["That day", same], ["The day after", after]].filter(([, row]) => row).map(([title, row]) => ({ ...row, key, name, title }));
  const clear = rows.filter((row) => row.clear);
  const cards = [liftCard("How those days are rated", clear, "Compared with other days in the same months.")];
  const rest = rows.filter((row) => !row.clear);
  if (rest.length || !rows.length) {
    const card = cards[0] || statCard("How those days are rated");
    cards[0] = card;
    for (const { title, rated, usual } of rest) {
      card.append(make("p", "hint", `${title}: no clear difference, ${oneDecimal(rated)} with it and ${oneDecimal(usual)} without.`));
    }
    if (!rows.length) {
      card.append(make("p", "hint", days === known ? "It's on every day here, so there are no days without it to compare."
        : "There aren't enough rated days both with and without it in the same months to compare."));
    }
  }
  return cards[0];
}

function thingCards(data) {
  const { key, name, days, known, last, fewest } = data;
  const top = make("section", "group thing-top");
  const words = make("div");
  words.append(make("strong", "", days ? `${count(days, "day")} of ${inWhole(known)}` : "Not in this time"));
  if (days) words.append(make("span", "small", `Last on ${withYear(last)}`), plainButton("Open that day", () => openDay(last)));
  top.append(placeFace(key, name), words);
  if (!days) return [top, make("p", "hint", "Try a longer time above.")];
  const cards = [top];
  if (days < fewest) {
    cards.push(make("p", "hint", `Too few days to look for links yet. It needs at least ${fewest}${data.range === "all" ? "" : ", so a longer time might have enough"}.`), oftenCard(data));
    return cards;
  }
  const charts = Object.keys(CHARTS).filter((chart) => data.charts[chart]);
  cards.push(
    thingLifts(data), oftenCard(data),
    groupsCard("Groups it's in", data.groups),
    pairCard("Often on the same day", data.together, "These turn up with it far more than luck would explain.", "than by luck"),
    pairCard("Rarely on the same day", data.apart, "These avoid it.", "than by luck"),
    ...charts.filter((chart) => data.charts[chart].clear).map((chart) => shareCard(chart, data.charts[chart], data)),
  );
  if (!data.together.length && !data.apart.length && !data.groups?.length && key !== "places" && key !== GOALS) {
    cards.push(make("p", "hint", "Nothing turns up with it more, or less, than luck would explain."));
  }
  const unclear = charts.filter((chart) => !data.charts[chart].clear);
  if (unclear.length) {
    const card = statCard("No clear link");
    card.append(make("p", "hint", `How often ${name} comes up doesn't clearly change with ${listed(unclear.map((chart) => CHARTS[chart][1]))}.`),
      plainButton("Show those charts", () => card.replaceWith(...unclear.map((chart) => shareCard(chart, data.charts[chart], data)))));
    cards.push(card);
  }
  cards.push(make("p", "hint", "These are patterns, not causes."));
  return cards;
}

function renderTrends(trouble = "") {
  if (!trending()) return;
  const data = trendsBy.get(trendsKey());
  const cards = [rangePicker()];
  if (trendThing) {
    const back = plainButton("‹ All trends", closeThing);
    back.classList.add("back");
    cards.unshift(back);
  }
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
  if (trendThing) {
    if (data) cards.push(...thingCards(data).filter(Boolean));
  } else if (data?.rated) {
    const found = [
      data.things?.length ? thingsCard(data.things) : null,
      historyCard(data),
      liftCard("😊 Better days", data.better, "Days with these are rated higher than other days in the same months."),
      liftCard("😔 Harder days", data.worse, "Days with these are rated lower than other days in the same months."),
      liftCard("The day after", data.after, "How the next day is rated."),
      groupsCard("Groups", data.groups),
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
