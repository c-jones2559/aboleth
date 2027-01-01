"use strict";
// The life timeline: where you lived, what you were doing and so on. It's edited here, and each day
// shows the parts that were true then (status.py). Loaded before app.js, whose helpers these use.

const KINDS = ["Living", "Doing", "With", "Milestone"]; // offered to start with, any other name works too
const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September",
  "October", "November", "December"];

let timeline = null; // the server's answer: {born, unread: [line], asks: [{line, text, end, day}], periods: [{line, from, to, kind, text, auto, day}]}
let changing = null; // the period in the form, or null for a new one

// "2023-09" -> "September 2023"
function dateWords(text) {
  const [year, month, day] = text.split("-");
  return [day && Number(day), month && MONTHS[month - 1], year].filter(Boolean).join(" ");
}

const spanWords = ({ from, to }) =>
  (to === "now" ? `Since ${dateWords(from)}` : from === to ? dateWords(from) : `${dateWords(from)} to ${dateWords(to)}`);

// ---------- the card on each day ----------

function statusCard(rows) {
  const card = make("section", "group");
  const head = make("div", "head");
  head.append(make("h2", "", entry.day === now.day ? "Where life is" : "Where life was"), plainButton("Timeline", openTimeline));
  card.append(head);
  if (rows.length) {
    const facts = make("dl", "facts");
    facts.append(...rows.map(([name, text]) => factRow(name, upperFirst(text))));
    card.append(facts);
  }
  if (!rows.some(([name]) => ["Age", "Living", "Doing"].includes(name))) {
    card.append(make("p", "hint", "Put your birthday, where you've lived and what you were doing on the timeline, and every day will show it here."));
  }
  return card;
}

// ---------- the list ----------

// One of your own lines looks over. It's only changed if you say so.
function endedCard({ line, text, end, day }) {
  const card = make("div", "ended");
  const words = make("p", "", `Did “${text}” end in ${dateWords(end.slice(0, 7))}?`);
  if (day) words.append(make("span", "small", `Your entry on ${dateWords(day)} sounds like it.`));
  const answers = make("p", "answers");
  for (const [name, ended] of [["Yes, it ended", true], ["No", false]]) {
    answers.append(plainButton(name, async () => {
      try {
        await editTimeline({ op: "ended", line, ended });
      } catch (error) {
        renderTimeline(error.status ? error.message : "Not saved, because the server can't be reached.");
      }
    }));
  }
  card.append(words, answers);
  return card;
}

function periodRow(period) {
  const row = make("button", "period");
  row.append(make("span", "", period.text), make("span", "small", spanWords(period)));
  if (period.auto) row.append(make("span", "small", `Added automatically, from ${period.day ? `your entry on ${dateWords(period.day)}` : "your old summaries"}`));
  row.setAttribute("aria-label", `${period.kind}: ${period.text}, ${spanWords(period)}. Change it.`);
  row.onclick = () => openPeriod(period);
  return row;
}

function renderTimeline(trouble = "") {
  const parts = [];
  if (trouble) parts.push(make("p", "hint", trouble));
  $("born").disabled = $("period-add").disabled = !timeline;
  if (timeline) {
    parts.push(...timeline.asks.map(endedCard));
    $("born").value = timeline.born;
    if (!timeline.periods.length) {
      parts.push(make("p", "hint", "Add a line for each place you've lived and each thing you were doing, such as school, a course or a job. Rough dates are fine. Big changes you write about in new entries get added by themselves."));
    }
    const kinds = new Map(["living", "doing"].map((kind) => [kind, []]));
    for (const period of timeline.periods) {
      const key = period.kind.toLowerCase();
      kinds.set(key, [period, ...(kinds.get(key) || [])]); // latest first
    }
    for (const periods of kinds.values()) {
      if (periods.length) parts.push(make("h3", "", upperFirst(periods[0].kind)), ...periods.map(periodRow));
    }
    if (timeline.unread.length) {
      parts.push(make("p", "hint", `These lines in timeline.md couldn't be read:\n${timeline.unread.join("\n")}`));
    }
  }
  $("periods").replaceChildren(...parts);
}

async function openTimeline() {
  $("born-problem").textContent = "";
  renderTimeline(timeline ? "" : "Getting it…");
  $("timeline").showModal();
  $("timeline").scrollTop = 0;
  try {
    timeline = await api("/api/timeline");
    renderTimeline();
  } catch (error) {
    timeline = null; // it can't be changed without the server
    renderTimeline(error.status ? error.message : "The timeline needs a connection.");
  }
}

async function editTimeline(change) {
  timeline = await api("/api/timeline", change);
  renderTimeline();
  if (entry) fetchFacts(entry.day);
}

// ---------- adding and changing ----------

const dateFields = (which) => ["year", "month", "day"].map((part) => $(`period-${which}-${part}`));

function setDate(which, text) {
  const parts = text.split("-");
  dateFields(which).forEach((field, i) => { field.value = parts[i] ? Number(parts[i]) : ""; });
}

function readDate(which) {
  const [year, month, day] = dateFields(which).map((field) => field.value.trim());
  if (!/^\d{4}$/.test(year)) throw new Error("Put in a year, such as 2023.");
  if (day && !month) throw new Error("Choose the month as well as the day.");
  return [year, month && pad(month), day && pad(day)].filter(Boolean).join("-");
}

// An ongoing period of the same kind that this new one could take over from.
function takesOver() {
  if (changing) return null;
  const kind = $("period-kind").value.trim().toLowerCase();
  let from;
  try {
    from = readDate("from");
  } catch {
    return null;
  }
  return timeline.periods.findLast((p) => p.to === "now" && p.kind.toLowerCase() === kind && p.from < from) || null;
}

function updatePeriodForm() {
  $("period-until").hidden = $("period-ending").value !== "date";
  const old = takesOver();
  const row = $("period-ends").parentElement;
  if (old && row.dataset.line !== old.line) {
    // You usually live in one place at a time, but can do two things at once.
    $("period-ends").checked = old.kind.toLowerCase() === "living";
  }
  row.dataset.line = old?.line || "";
  row.hidden = !old;
  if (old) row.lastElementChild.textContent = `“${old.text}” ended then`;
}

function openPeriod(period) {
  changing = period;
  $("period-title").textContent = period ? "Change this" : "Add to the timeline";
  $("period-kinds").replaceChildren(...[...new Set([...KINDS, ...timeline.periods.map((p) => p.kind)])].map((kind) => {
    const chip = make("button", "kind", kind);
    chip.type = "button";
    chip.onclick = () => {
      $("period-kind").value = kind;
      if (kind === "Milestone") $("period-ending").value = "once";
      updatePeriodForm();
    };
    return chip;
  }));
  $("period-kind").value = period?.kind || "Living";
  $("period-text").value = period?.text || "";
  setDate("from", period?.from || "");
  $("period-ending").value = !period || period.to === "now" ? "now" : period.to === period.from ? "once" : "date";
  setDate("to", $("period-ending").value === "date" ? period.to : "");
  $("period-problem").textContent = "";
  $("period-remove").hidden = !period;
  updatePeriodForm();
  $("period-editor").showModal();
}

function setUpTimeline() {
  for (const which of ["from", "to"]) {
    const [, month] = dateFields(which);
    month.append(new Option("Month", ""), ...MONTHS.map((name, i) => new Option(name, i + 1)));
  }
  $("period-add").onclick = () => openPeriod(null);
  $("period-form").oninput = updatePeriodForm;
  $("born").onchange = async () => {
    $("born-problem").textContent = "";
    try {
      await editTimeline({ op: "born", born: $("born").value });
    } catch (error) {
      $("born-problem").textContent = error.status ? error.message : "Not saved, because the server can't be reached.";
    }
  };
  const save = async (change) => {
    try {
      await editTimeline(change());
      $("period-editor").close();
    } catch (error) {
      $("period-problem").textContent = offline ? "Not saved, because the server can't be reached." : error.message;
    }
  };
  $("period-form").onsubmit = (event) => {
    event.preventDefault();
    save(() => {
      const from = readDate("from");
      const ending = $("period-ending").value;
      const old = takesOver();
      return {
        op: changing ? "change" : "add", line: changing?.line, from,
        to: ending === "date" ? readDate("to") : ending === "once" ? from : "now",
        kind: $("period-kind").value, text: $("period-text").value,
        ends: old && $("period-ends").checked ? old.line : "",
      };
    });
  };
  $("period-remove").onclick = () => save(() => ({ op: "remove", line: changing.line }));
}
