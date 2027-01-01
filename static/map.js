"use strict";
// The maps on the Overview and Day tabs: journeys and stops from Dawarich, in the colours of their days.
// The land and the names of towns come from world.json on this server, so no map company is told
// where you've been. Coordinates are kept in this page's memory only, until it's closed.
// Loaded before app.js, whose helpers these functions use.

const maps = new Map(); // rangeKey -> {lines, stops, months left, problem}
let world = null; // {land, towns}, once it's been fetched
let shades = null; // the rating colours, read from the stylesheet

// Web Mercator, with the whole world 1 wide and 1 high.
const mapX = (lon) => (lon + 180) / 360;
const mapY = (lat) => {
  const s = Math.sin((Math.max(-85, Math.min(85, lat)) * Math.PI) / 180);
  return 0.5 - Math.log((1 + s) / (1 - s)) / (4 * Math.PI);
};

async function fetchWorld() {
  if (world) return;
  const { arcs, land, towns } = await api("/world.json");
  const points = arcs.map((arc) => {
    const found = [];
    for (let i = 0, lon = 0, lat = 0; i < arc.length; i += 2) {
      lon += arc[i];
      lat += arc[i + 1];
      found.push([mapX(lon / 1000), mapY(lat / 1000)]);
    }
    return found;
  });
  const shapes = land.map((rings) => rings.map((ring) => ring.flatMap((i) => (i < 0 ? [...points[~i]].reverse() : points[i]))));
  world = {
    land: shapes.map((rings) => ({ rings, box: boxOf(rings[0]) })),
    towns: towns.map(([name, lat, lon, size]) => ({ name, x: mapX(lon), y: mapY(lat), size })),
  };
}

function boxOf(points) {
  const box = [Infinity, Infinity, -Infinity, -Infinity];
  for (const [x, y] of points) {
    if (x < box[0]) box[0] = x;
    if (y < box[1]) box[1] = y;
    if (x > box[2]) box[2] = x;
    if (y > box[3]) box[3] = y;
  }
  return box;
}

function moodShade(rating) {
  shades ||= Array.from({ length: 10 }, (_, i) => {
    const sample = make("span", `mood-${i + 1}`);
    document.body.append(sample);
    const colour = getComputedStyle(sample).getPropertyValue("--mood").trim();
    sample.remove();
    return colour;
  });
  return rating === null ? "#8d87a0" : shades[Math.min(10, Math.max(1, Math.round(rating))) - 1];
}

// Asks for a month at a time, and calls `news` after each so the map fills in as they arrive.
async function loadMap(key, { from, to, places }, news) {
  let found = maps.get(key);
  if (found?.loading) return found.watchers.add(news);
  if (!found || found.problem) {
    found = { lines: [], stops: [], next: from, places, problem: "", watchers: new Set() };
    maps.set(key, found);
  }
  found.watchers.add(news);
  const tell = () => found.watchers.forEach((watcher) => watcher());
  const last = to < now.day ? to : now.day;
  found.loading = true;
  tell();
  try {
    await fetchWorld();
    tell();
    while (found.next <= last) {
      const until = periodOf("month", found.next).to;
      const end = until < last ? until : last;
      const part = await api(`/api/map?from=${found.next}&to=${end}`);
      if (part.problem) throw new ServerError(200, `Dawarich isn't answering: ${part.problem}.`);
      for (const [day, mode, points] of part.lines) {
        const path = points.map(([lat, lon]) => [mapX(lon), mapY(lat)]);
        found.lines.push({ day, mode, path, box: boxOf(path) });
      }
      found.stops.push(...part.stops.map(([day, name, lat, lon, minutes]) => ({ day, name, x: mapX(lon), y: mapY(lat), minutes })));
      found.next = shift(end, 1);
      tell();
    }
    found.done = true;
  } catch (error) {
    found.problem = error.status ? error.message : "The map needs a connection.";
  }
  found.loading = false;
  tell();
  found.watchers.clear();
}

// Visits to the same place, put together.
function gather(stops, ratingOf) {
  const places = new Map();
  for (const { day, name, x, y, minutes } of stops) {
    const key = `${name}/${Math.round(x * 200000)}/${Math.round(y * 200000)}`;
    const place = places.get(key) || { name, x, y, minutes: 0, days: new Set() };
    place.minutes += minutes;
    place.days.add(day);
    places.set(key, place);
  }
  return [...places.values()].map((place) => {
    const ratings = [...place.days].map(ratingOf).filter((n) => n !== null);
    return { ...place, rating: ratings.length ? average(ratings) : null };
  }).sort((a, b) => b.days.size - a.days.size || b.minutes - a.minutes);
}

class MapDrawing {
  constructor(box, found, ratingOf, side = 30) {
    this.side = side; // room to leave at the left and right
    this.found = found;
    this.ratingOf = ratingOf;
    this.canvas = make("canvas", "map-canvas");
    box.append(this.canvas);
    this.view = null; // {x, y: the middle, scale: pixels for the whole world}
    this.moved = false;
    this.picked = null;
    this.sizes = new ResizeObserver(() => this.canvas.isConnected ? this.draw() : this.sizes.disconnect());
    this.sizes.observe(this.canvas);
  }

  update() {
    this.places = gather(this.found.stops, this.ratingOf);
    if (!this.moved) this.view = null;
    this.draw();
  }

  // The view that shows everywhere that was visited.
  fit(width, height) {
    const corners = this.places.map(({ x, y }) => [x, y]);
    for (const { box } of this.found.lines) corners.push([box[0], box[1]], [box[2], box[3]]);
    if (!corners.length) return { x: mapX(-3), y: mapY(54.5), scale: height * 28 };
    const [left, top, right, bottom] = boxOf(corners);
    const scale = Math.min((width - 2 * this.side) / Math.max(right - left, 1e-9), (height - 70) / Math.max(bottom - top, 1e-9));
    // A whole day in one place is shown from further out, with the towns around it.
    const closest = Math.max(right - left, bottom - top) < 1e-6 ? 15e5 : 12e6;
    return { x: (left + right) / 2, y: (top + bottom) / 2, scale: Math.min(scale, closest) };
  }

  zoom(by, x = this.canvas.clientWidth / 2, y = this.canvas.clientHeight / 2) {
    const { view } = this;
    if (!view) return;
    const scale = Math.min(6e7, Math.max(200, view.scale * by));
    // Keep whatever is under the finger where it is.
    view.x += (x - this.canvas.clientWidth / 2) * (1 / view.scale - 1 / scale);
    view.y += (y - this.canvas.clientHeight / 2) * (1 / view.scale - 1 / scale);
    view.scale = scale;
    this.moved = true;
    this.soon();
  }

  pan(dx, dy) {
    if (!this.view) return;
    this.view.x -= dx / this.view.scale;
    this.view.y = Math.min(1, Math.max(0, this.view.y - dy / this.view.scale));
    this.moved = true;
    this.soon();
  }

  soon() {
    this.waiting ||= requestAnimationFrame(() => {
      this.waiting = 0;
      this.draw();
    });
  }

  draw() {
    const { canvas } = this;
    const [width, height] = [canvas.clientWidth, canvas.clientHeight];
    if (!width || !height || !this.places) return;
    const sharp = Math.min(window.devicePixelRatio || 1, 3);
    if (canvas.width !== Math.round(width * sharp) || canvas.height !== Math.round(height * sharp)) {
      canvas.width = Math.round(width * sharp);
      canvas.height = Math.round(height * sharp);
    }
    this.view ||= this.fit(width, height);
    const { x: midX, y: midY, scale } = this.view;
    const pen = canvas.getContext("2d");
    pen.setTransform(sharp, 0, 0, sharp, 0, 0);
    pen.fillStyle = "#17161b";
    pen.fillRect(0, 0, width, height);
    const toX = (x) => (x - midX) * scale + width / 2;
    const toY = (y) => (y - midY) * scale + height / 2;
    const seen = (box) => toX(box[2]) > -20 && toX(box[0]) < width + 20 && toY(box[3]) > -20 && toY(box[1]) < height + 20;
    const trace = (points) => {
      let [lastX, lastY] = [Infinity, Infinity];
      points.forEach(([px, py], i) => {
        const [x, y] = [toX(px), toY(py)];
        if (!i) pen.moveTo(x, y);
        else if (Math.abs(x - lastX) + Math.abs(y - lastY) < 0.7 && i < points.length - 1) return;
        else pen.lineTo(x, y);
        [lastX, lastY] = [x, y];
      });
    };

    pen.lineJoin = "round";
    pen.lineCap = "round";
    pen.beginPath();
    for (const { rings, box } of world?.land || []) {
      if (!seen(box)) continue;
      for (const ring of rings) {
        trace(ring);
        pen.closePath();
      }
    }
    pen.fillStyle = "#2b2932";
    pen.fill("evenodd");
    pen.strokeStyle = "#4a4655";
    pen.lineWidth = 0.8;
    pen.stroke();

    for (const [thick, alpha] of [[7, 0.14], [2.2, 0.9]]) { // a glow, then the line
      pen.lineWidth = thick;
      for (const { day, mode, path, box } of this.found.lines) {
        if (!seen(box)) continue;
        pen.globalAlpha = mode === "flying" ? alpha / 2 : alpha;
        pen.setLineDash(mode === "flying" ? [6, 7] : []);
        pen.strokeStyle = moodShade(this.ratingOf(day));
        pen.beginPath();
        trace(path);
        pen.stroke();
      }
    }
    pen.setLineDash([]);
    pen.globalAlpha = 1;

    const taken = [];
    const label = (text, x, y, size, colour, bold = "") => {
      pen.font = `${bold} ${size}px system-ui, sans-serif`;
      const wide = pen.measureText(text).width;
      const area = [x - wide / 2 - 3, y - size, x + wide / 2 + 3, y + 5];
      if (area[0] < 2 || area[2] > width - 2 || taken.some((t) => area[0] < t[2] && area[2] > t[0] && area[1] < t[3] && area[3] > t[1])) return false;
      taken.push(area);
      pen.textAlign = "center";
      pen.lineWidth = 3;
      pen.strokeStyle = "#17161b";
      pen.strokeText(text, x, y);
      pen.fillStyle = colour;
      pen.fillText(text, x, y);
      return true;
    };

    // The more days somewhere was visited, the bigger its dot. In a single day, it's the time spent.
    const weight = this.places.some(({ days }) => days.size > 1) ? ({ days }) => days.size : ({ minutes }) => minutes;
    const most = Math.max(1, ...this.places.map(weight));
    this.spots = this.places.map((place) => ({ place, x: toX(place.x), y: toY(place.y), r: 4 + 9 * Math.sqrt(weight(place) / most) }))
      .filter(({ x, y }) => x > -20 && x < width + 20 && y > -20 && y < height + 20);
    for (const { place, x, y, r } of [...this.spots].reverse()) {
      pen.beginPath();
      pen.arc(x, y, r, 0, 7);
      pen.fillStyle = moodShade(place.rating);
      pen.fill();
      pen.lineWidth = place === this.picked ? 3 : 1.5;
      pen.strokeStyle = place === this.picked ? "#ebe8f0" : "#17161b";
      pen.stroke();
    }
    for (const { place, x, y, r } of this.spots.slice(0, 200)) if (place.name) label(place.name, x, y - r - 5, 12, "#ebe8f0", "600");
    for (const { x, y, r } of this.spots) taken.push([x - r, y - r, x + r, y + r]);
    // Smaller towns get named as there's more room for them.
    const least = Math.min(5000, 6e6 / scale);
    let named = 0;
    for (const { name, x, y, size } of world?.towns || []) {
      if (size < least || named > 40) break;
      const [px, py] = [toX(x), toY(y)];
      if (px > 0 && px < width && py > 12 && py < height && label(name, px, py + 4, 11, "#aaa4b5")) named += 1;
    }
  }

  nearest(x, y) {
    let best = null;
    for (const spot of this.spots || []) {
      const away = Math.hypot(spot.x - x, spot.y - y) - spot.r;
      if (away < 18 && (!best || away < best.away)) best = { ...spot, away };
    }
    return best?.place || null;
  }
}

function mapStatus(found) {
  if (found.problem) return found.problem;
  if (!found.done) return found.lines.length || found.stops.length ? "Getting more…" : "Getting the map…";
  return found.lines.length || found.stops.length ? "" : "Dawarich has nothing to draw here.";
}

function mapCard(data) {
  const state = server?.sources?.places;
  if (!state || state === "off") return null;
  const ratingOf = (day) => data.series.rating[Math.round((asDate(day) - asDate(data.from)) / 86400000)] ?? null;
  const card = statCard("🗺️ Where you've been");
  card.append(mapPreview(data, ratingOf, () => !isCurrent(data))); // today isn't over
  return card;
}

// A day's map, for its places card. It's asked for again only when that day's places have changed,
// because the Day tab is drawn again after every small thing.
function dayMap(day, lines, rating) {
  const state = server?.sources?.places;
  if (!state || state === "off") return null;
  const data = { span: "day", from: day, to: day, places: lines.join("\n") };
  return mapPreview(data, () => Number(rating) || null, (found) => found.places === data.places);
}

// A small map that opens the big one. `stillGood` says whether one from earlier can be shown again.
function mapPreview(data, ratingOf, stillGood) {
  const key = `${data.span}/${data.from}`;
  const preview = make("button", "map-preview");
  preview.setAttribute("aria-label", "Open the map");
  const note = make("span", "map-note");
  let drawing = null;
  const news = () => {
    const found = maps.get(key);
    if (!drawing) {
      drawing = new MapDrawing(preview, found, ratingOf);
      preview.append(note);
    }
    drawing.found = found;
    drawing.update();
    note.textContent = mapStatus(found) || "Tap to look around";
  };
  preview.onclick = () => openMap(data, key, ratingOf);
  const before = maps.get(key);
  if (before?.loading || (before?.done && stillGood(before))) { // straight away, so it doesn't flicker
    news();
    if (before.loading) before.watchers.add(news);
    return preview;
  }
  // Dawarich is only asked once the map comes into sight.
  new IntersectionObserver((entries, watcher) => {
    if (!entries.some((e) => e.isIntersecting)) return;
    watcher.disconnect();
    if (maps.get(key)?.done) maps.delete(key);
    loadMap(key, data, news);
  }).observe(preview);
  return preview;
}

function openMap(data, key, ratingOf) {
  if (!maps.has(key)) return;
  const box = $("map-view");
  const oneDay = data.span === "day";
  $("map-title").textContent = oneDay ? format(data.from, { weekday: "long", day: "numeric", month: "long", year: "numeric" }) : periodTitle(data);
  const foot = make("div", "map-foot");
  const hint = "Tap a dot to see the place.";
  let readout = makeReadout(hint);
  foot.append(readout, ...(oneDay ? [] : [colourKey("Hard days", "Good days")]),
    make("p", "map-credit", "Land from Natural Earth, town names from GeoNames, places from your Dawarich"));
  box.replaceChildren();
  const drawing = new MapDrawing(box, maps.get(key), ratingOf, 70); // clear of the buttons
  const say = () => {
    if (!drawing.picked) readout.textContent = mapStatus(drawing.found) || hint;
  };
  const update = () => {
    drawing.found = maps.get(key);
    drawing.update();
    say();
  };
  const buttons = make("div", "map-buttons");
  for (const [text, title, action] of [["+", "Zoom in", () => drawing.zoom(2)], ["−", "Zoom out", () => drawing.zoom(0.5)],
    ["⤢", "Show everything", () => { drawing.moved = false; drawing.view = null; drawing.draw(); }]]) {
    const button = make("button", "", text);
    button.setAttribute("aria-label", title);
    button.onclick = action;
    buttons.append(button);
  }
  box.append(buttons, foot);

  const pick = (x, y) => {
    const place = drawing.nearest(x, y);
    drawing.picked = place;
    drawing.draw();
    const fresh = makeReadout(hint);
    readout.replaceWith(fresh);
    readout = fresh;
    if (!place) return say();
    if (oneDay) return fresh.replaceChildren(make("span", "", `${place.name || "Unnamed place"}: ${inHours(place.minutes)}`));
    const last = [...place.days].sort().at(-1);
    const rated = place.rating === null ? "" : `, rated ${oneDecimal(place.rating)}`;
    const text = `${place.name || "Unnamed place"}: ${count(place.days.size, "day")}, ${inHours(place.minutes)}${rated}`;
    fresh.replaceChildren(make("span", "", text), plainButton("Open last day", () => {
      $("map").close();
      openDay(last);
    }));
  };

  const fingers = new Map();
  let start = null;
  const { canvas } = drawing;
  const spot = (event) => {
    const { left, top } = canvas.getBoundingClientRect();
    return [event.clientX - left, event.clientY - top];
  };
  canvas.onpointerdown = (event) => {
    canvas.setPointerCapture(event.pointerId);
    fingers.set(event.pointerId, spot(event));
    start = fingers.size === 1 ? spot(event) : null; // two fingers are never a tap
  };
  canvas.onpointermove = (event) => {
    const before = fingers.get(event.pointerId);
    if (!before) return;
    const after = spot(event);
    if (start && Math.hypot(after[0] - start[0], after[1] - start[1]) < 6) return;
    start = null;
    const other = [...fingers].find(([id]) => id !== event.pointerId)?.[1];
    fingers.set(event.pointerId, after);
    if (!other) return drawing.pan(after[0] - before[0], after[1] - before[1]);
    const apart = (p) => Math.max(10, Math.hypot(p[0] - other[0], p[1] - other[1]));
    drawing.pan((after[0] - before[0]) / 2, (after[1] - before[1]) / 2);
    drawing.zoom(apart(after) / apart(before), (after[0] + other[0]) / 2, (after[1] + other[1]) / 2);
  };
  canvas.onpointerup = (event) => {
    fingers.delete(event.pointerId);
    if (start) pick(...start);
    start = null;
  };
  canvas.onpointercancel = canvas.onpointerup;
  canvas.addEventListener("wheel", (event) => {
    event.preventDefault();
    drawing.zoom(1.0015 ** -event.deltaY, ...spot(event));
  }, { passive: false });

  $("map").onclose = () => box.replaceChildren();
  $("map").showModal();
  const { found } = drawing;
  update();
  if (found.loading) found.watchers.add(() => $("map").open && canvas.isConnected && update());
  else if (!found.done) loadMap(key, data, () => canvas.isConnected && update());
}
