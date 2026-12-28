"use strict";
// Notes on the things that were collected, such as what a payment was for. Loaded before app.js,
// whose helpers these functions use. A note is found by the file it belongs to and the line it was
// put on. Changes are shown straight away and wait in `noteChanges` until the server has them.

let noting = null; // what the open editor is for: {day, source, item, was}
let notesSent = 0; // goes up with each change the server has dealt with

// [{source, item, line, text}] for a day. The item is the line as it was, and the line is how it is now.
function notesOf(day) {
  const notes = (kept.get(day)?.find(({ name }) => name === ".annotations")?.annotations || []).map((note) => ({ ...note }));
  for (const { source, item, text } of noteChanges.filter((change) => change.day === day)) {
    const note = notes.find((other) => other.source === source && other.item === item);
    if (note) note.text = text;
    else notes.push({ source, item, line: item, text });
  }
  return notes.filter(({ text }) => text);
}

const noteOn = (source, line) => notesOf(entry.day).find((note) => note.source === source && note.line === line);

// The rows at the top of the day, which aren't lines. The name is what a note on one is kept under.
const isGlance = (source, item) => [...$("day").querySelectorAll("[data-source]")]
  .some(({ dataset }) => dataset.source === source && dataset.item === item);

// Notes on something that isn't there any more, such as a payment that was cancelled.
const strayNotes = (source, lines) => notesOf(entry.day)
  .filter((note) => note.source === source && !lines.includes(note.line) && !isGlance(source, note.line));

function noteButton(text, { source, item, detail }) {
  const button = make("button", "note-on", text);
  button.title = noteOn(source, item) ? "Change your note" : "Add a note";
  button.onclick = () => openNote({ source, item, title: text, detail });
  return button;
}

function addNote(row, words, source, line) {
  row.classList.add("notable");
  const note = noteOn(source, line);
  if (note) words.append(make("span", "note", note.text));
}

function openNote({ source, item, title, detail }) {
  const note = noteOn(source, item);
  noting = { day: entry.day, source, item: note?.item || item, was: note?.text || "" };
  $("note-title").textContent = title;
  $("note-detail").textContent = detail;
  $("note-text").value = noting.was;
  $("note-remove").hidden = !note;
  $("note-editor").showModal();
  $("note-text").focus();
}

function saveNote(text) {
  $("note-editor").close();
  const { was } = noting;
  if (text === was) return;
  noteChanges = [...noteChanges, { ...noting, text }];
  if (!remember("annotations", noteChanges)) {
    dropFacts();
    storageFull = !remember("annotations", noteChanges);
  }
  problem = "";
  renderDay();
  showStatus();
  sync();
}

function storeNotes(day, annotations) {
  const files = (kept.get(day) || []).filter(({ name }) => name !== ".annotations");
  if (annotations.length) files.push({ name: ".annotations", fields: {}, lines: [], annotations });
  if (kept.has(day)) storeFacts(day, files);
}

function setUpNotes() {
  $("note-form").onsubmit = (event) => {
    event.preventDefault();
    saveNote($("note-text").value.trim());
  };
  $("note-remove").onclick = () => saveNote("");
}
