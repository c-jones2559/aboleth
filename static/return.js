"use strict";
// Refreshing the page goes back to where it was: the same tab, day and place on it. That's kept in
// sessionStorage, which goes when the page is closed, so opening aboleth again starts on Log.
// Loaded before app.js, whose helpers these functions use.

const PLACE = "aboleth-place";
const PLACE_SHAPE = 1; // goes up when what's kept changes, since a refresh can also bring a newer page
const SETTLE = 10000; // ms a page gets to fill in before its scroll position is given up on

let aim = null; // how far down to scroll, while the page is still too short or changing
let aimWatcher = null;

function keepPlace() {
  if (!entry) return; // nothing was opened yet, so what's kept still holds
  const place = {
    shape: PLACE_SHAPE,
    tab, statsPage, trendThing, trendsTop, contactOn, contactsTop, sectionsOpen,
    day: entry.day === now.day ? "" : entry.day, // so that today is still today after a night
    period: { ...period },
    unfolded: [...unfolded],
    top: aim ?? window.scrollY,
  };
  try {
    sessionStorage.setItem(PLACE, JSON.stringify(place));
  } catch { /* storage blocked */ }
}

function keptPlace() {
  try {
    const place = JSON.parse(sessionStorage.getItem(PLACE));
    return place?.shape === PLACE_SHAPE ? place : null;
  } catch {
    return null;
  }
}

function returnTo(place) {
  ({ statsPage, trendThing, trendsTop, contactOn, contactsTop, sectionsOpen } = place);
  for (const id of place.unfolded) unfolded.add(id);
  // Overview goes to the diary's day when that has changed since it was last open. It hasn't here,
  // but the day may still be on its way.
  Object.assign(period, place.period, { since: entry?.day || now.day });
  if (place.tab !== tab && VIEWS[place.tab]) showTab(place.tab);
  period.since = place.period.since;
  aimFor(place.top);
}

// Pages fill in as the server answers, so this keeps going back until they've settled or are touched.
function aimFor(top) {
  if (!top) return;
  aim = top;
  const scroll = () => window.scrollTo({ top: aim });
  aimWatcher = new ResizeObserver(scroll);
  aimWatcher.observe(document.body);
  scroll();
  for (const kind of ["pointerdown", "click", "touchstart", "wheel", "keydown"]) window.addEventListener(kind, stopAiming, { capture: true, passive: true });
  setTimeout(stopAiming, SETTLE);
}

function stopAiming() {
  aim = null;
  aimWatcher?.disconnect();
}

function setUpReturn() {
  history.scrollRestoration = "manual"; // the browser would scroll before there's anything there
  window.addEventListener("pagehide", keepPlace);
  // Phones can drop a page in the background without another word.
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "hidden") keepPlace(); });
}
