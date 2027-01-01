"use strict";
// Swiping sideways on a touchscreen: between days on Log and Day, between weeks, months or years
// on the Overview, and between topics in Trends. Swiping left goes forward, like turning a page.
// It does what the arrows and buttons do, so everything here also works without it.

const EDGE = 24; // pixels at the sides left alone, where phones have their own swipe to go back
const SLOP = 10; // how far a finger moves before it's clear which way it's going

// Whether letting go here turns the page. `speed` is in pixels a millisecond, at the end.
function turns(moved, speed, width) {
  const onward = speed * Math.sign(moved);
  if (onward < -0.1) return false; // going back to where it started
  return Math.abs(moved) > Math.min(width / 4, 160) || (onward > 0.4 && Math.abs(moved) > 30);
}

if (typeof module !== "undefined") module.exports = { turns };
else setUpSwipes();

function setUpSwipes() {
  const calm = matchMedia("(prefers-reduced-motion: reduce)");
  let swipe = null; // {x, y, view, sideways, moved, places: [[x, time]]}
  let leaving = null; // {view, by, slide, timer} from letting go until the next page is there

  // What a swipe would open, or null at the end of the row.
  function pageAt(by) {
    if (overviewing()) return by > 0 && $("next").disabled ? null : () => movePeriod(by);
    if (trending()) {
      if (trendThing) return by < 0 ? closeThing : null;
      const data = trendsBy.get(trendsKey());
      if (!data) return null;
      const topics = ["", ...topicsIn(data)];
      const topic = topics[topics.indexOf(trendTopic) + by];
      return topic === undefined ? null : () => openTopic(topic);
    }
    if (contacting()) return by < 0 ? closePerson : null;
    const day = shift(entry.day, by);
    return by > 0 && day > now.day ? null : () => open(day);
  }

  // Things that already do something with a finger moving sideways.
  function taken(target) {
    const field = target.closest("input, textarea, select");
    if (field && field === document.activeElement) return true; // moving the cursor
    for (let node = target; node && node !== document.body; node = node.parentElement) {
      const { overflowX, touchAction } = getComputedStyle(node);
      if (touchAction === "none" || touchAction === "pan-y") return true; // graphs and maps
      if (/auto|scroll/.test(overflowX) && node.scrollWidth > node.clientWidth) return true;
    }
    return false;
  }

  function place(view, moved) {
    if (!calm.matches) view.style.transform = moved ? `translateX(${moved}px)` : "";
  }

  function putBack() {
    const { view, sideways } = swipe;
    swipe = null;
    const from = view.style.transform;
    view.style.transform = "";
    if (sideways && from) view.animate([{ transform: from }, { transform: "none" }], { duration: 180, easing: "ease-out" });
  }

  function turn(by, go) {
    const { view } = swipe;
    swipe = null;
    if (document.activeElement !== document.body) document.activeElement.blur(); // puts the keyboard away
    if (calm.matches) return go();
    const from = view.style.transform || "none";
    const slide = view.animate([{ transform: from, opacity: 1 }, { transform: `translateX(${-by * 40}%)`, opacity: 0 }],
      { duration: 120, easing: "ease-in", fill: "forwards" });
    view.style.transform = "";
    leaving = { view, by, slide };
    slide.onfinish = () => {
      // A day that has to be fetched first can take a while, so the old one comes back until then.
      leaving.timer = setTimeout(() => arrive(false), 600);
      go();
      if (overviewing() || trending() || contacting()) arrive();
    };
  }

  // Brings the page in from the side it was on. Called when a day is shown, swiped to or not.
  function arrive(moving = true) {
    if (!leaving?.timer) return;
    const { view, by, slide, timer } = leaving;
    clearTimeout(timer);
    leaving = null;
    slide.cancel();
    view.animate([{ transform: moving ? `translateX(${by * 40}%)` : "none", opacity: 0 }, { transform: "none", opacity: 1 }],
      { duration: 180, easing: "ease-out" });
  }
  window.arrive = arrive;

  document.addEventListener("touchstart", (event) => {
    if (swipe) return putBack(); // a second finger
    const { clientX: x, clientY: y } = event.touches[0];
    if (event.touches.length > 1 || leaving || !entry || !now || asking() || achieving() || (contacting() && !contactOn) || settling() || placing || swallow) return;
    if (x < EDGE || x > innerWidth - EDGE || visualViewport?.scale > 1.01) return;
    if (document.querySelector("dialog[open]") || !getSelection().isCollapsed) return;
    if (event.target.closest("#tabs, #menu") || taken(event.target)) return;
    const view = ["main", "day", "overview", "trends", "contacts"].map($).find((node) => !node.hidden);
    swipe = { x, y, view, sideways: false, moved: 0, places: [] };
  }, { passive: true });

  document.addEventListener("touchmove", (event) => {
    if (!swipe) return;
    if (held && held.phase !== "waiting") return putBack(); // it was a hold
    const { clientX, clientY } = event.touches[0];
    const across = clientX - swipe.x;
    const down = clientY - swipe.y;
    if (!swipe.sideways) {
      if (Math.hypot(across, down) < SLOP) return;
      if (Math.abs(across) < 1.5 * Math.abs(down) || !event.cancelable) {
        swipe = null; // scrolling
        return;
      }
      swipe.sideways = true;
      swipe.x += Math.sign(across) * SLOP; // so that it doesn't jump
      letGo();
    }
    if (event.cancelable) event.preventDefault(); // or the page would scroll too
    swipe.moved = clientX - swipe.x;
    swipe.places = [...swipe.places.filter(([, at]) => event.timeStamp - at < 100), [clientX, event.timeStamp]];
    place(swipe.view, pageAt(swipe.moved < 0 ? 1 : -1) ? swipe.moved : swipe.moved / 5);
  }, { passive: false });

  document.addEventListener("touchend", (event) => {
    if (!swipe) return;
    if (!swipe.sideways) {
      swipe = null;
      return;
    }
    const { moved, places, view } = swipe;
    const [x, at] = places[0];
    const last = places[places.length - 1];
    // A finger that stopped before letting go has no speed.
    const speed = event.timeStamp - last[1] < 100 && last[1] > at ? (last[0] - x) / (last[1] - at) : 0;
    const by = moved < 0 ? 1 : -1;
    const go = turns(moved, speed, view.clientWidth) && pageAt(by);
    if (go) turn(by, go);
    else putBack();
  });
  document.addEventListener("touchcancel", () => swipe && putBack());
}
