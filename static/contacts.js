"use strict";
// The Contacts page: which person and which accounts belong together, so that chats show the name
// you know someone by. Kept in contacts.md (contacts.py). Nothing here ticks anyone on a day.
// Loaded before app.js, whose helpers these functions use.

const ACCOUNT_KINDS = [["discord", "Discord"], ["whatsapp", "WhatsApp"], ["instagram", "Instagram"]];
const MOST_FOUND = 40; // rows in a search

let contactsPage = null; // the server's answer: {contacts, people: [{name, aliases, days, last}], accounts: {kind: [...]}}
let contactDraft = null; // what's in the form: {key, person, accounts: {kind: [{id, name}]}}
let pickingFor = ""; // "person" or a kind of account, while choosing

const accountsOf = (kind) => contactsPage.accounts[kind] || [];
const accountOf = (kind, id) => accountsOf(kind).find((account) => account.id === id);
const contactWith = (kind, id) => contactsPage.contacts.find((contact) => contact.accounts[kind]?.some((account) => account.id === id));
const messagesTo = (n) => (n ? `${count(n, "message")} from you` : "no messages from you");

// ---------- everyone, A to Z ----------

const contacting = () => !$("contacts").hidden;
let contactOn = ""; // whose page is open, or UNLINKED, or "" for the whole list
const UNLINKED = "\n"; // never anyone's name
let contactsTop = 0; // how far down the list was
let contactSearch = "";
const abouts = new Map(); // name -> what the server said about them

const contactTitle = () => (contactOn === UNLINKED ? "Not linked yet" : contactOn || "Contacts");

function contactLine(name, detail, action) {
  const row = make("button", "period");
  row.append(make("span", "", name), make("span", "small", detail));
  row.onclick = action;
  return row;
}

// Everyone on the list of people, and anyone who only has a nickname.
function everyone() {
  const found = new Map(contactsPage.people.map((person) => [person.name, { ...person, names: [person.name, ...person.aliases] }]));
  for (const contact of contactsPage.contacts) {
    const before = found.get(contact.name) || { name: contact.name, days: 0, names: [contact.name, ...contact.aliases] };
    const kinds = ACCOUNT_KINDS.filter(([kind]) => contact.accounts[kind]?.length);
    found.set(contact.name, { ...before, linked: kinds.map(([, title]) => title),
      names: [...before.names, ...kinds.flatMap(([kind]) => contact.accounts[kind].flatMap(({ id, name }) => [name, ...(accountOf(kind, id)?.also || [])]))].filter(Boolean) });
  }
  return [...found.values()].sort((a, b) => plain(a.name).localeCompare(plain(b.name)));
}

const letterOf = (name) => plain(name).match(/^\p{L}/u)?.[0].toUpperCase() || "#";
const faceOf = (name) => make("span", "disc letter", [...name][0].toUpperCase());

function personRow({ name, linked = [] }) {
  const row = make("button", "person");
  row.append(faceOf(name), make("span", "", name), make("span", "small", linked.join(", ")));
  row.onclick = () => openPerson(name);
  return row;
}

// The letters down the side. A finger can slide along them.
function letterStrip(letters, box) {
  const strip = make("div", "letters");
  strip.setAttribute("aria-hidden", "true"); // the headings do this for a screen reader
  strip.append(...letters.map((letter) => make("span", "", letter)));
  const go = ({ clientY }) => {
    const { top, height } = strip.getBoundingClientRect();
    const letter = letters[Math.min(letters.length - 1, Math.max(0, Math.floor(((clientY - top) / height) * letters.length)))];
    const head = [...box.querySelectorAll("h3")].find((node) => node.textContent === letter);
    head?.nextElementSibling.scrollIntoView({ block: "start" });
  };
  strip.onpointerdown = (event) => {
    event.preventDefault();
    strip.setPointerCapture(event.pointerId);
    go(event);
  };
  strip.onpointermove = (event) => { if (strip.hasPointerCapture(event.pointerId)) go(event); };
  return strip;
}

function fillPeople(box) {
  const people = everyone();
  const typed = contactSearch.trim();
  if (typed) {
    const found = people.map((person) => ({ person, fit: nameFit(typed, person.names) })).filter(({ fit }) => fit < Infinity)
      .sort((a, b) => a.fit - b.fit || b.person.days - a.person.days);
    box.replaceChildren(...found.map(({ person }) => personRow(person)), ...(found.length ? [] : [make("p", "hint", "Nobody by that name.")]));
    return;
  }
  const parts = [];
  const letters = [...new Set(people.map(({ name }) => letterOf(name)))].sort((a, b) => (a === "#") - (b === "#") || a.localeCompare(b));
  for (const letter of letters) parts.push(make("h3", "", letter), ...people.filter(({ name }) => letterOf(name) === letter).map(personRow));
  if (!people.length) parts.push(make("p", "hint", "The people you tick show up here."));
  const list = make("div");
  list.append(...parts);
  box.replaceChildren(list, ...(letters.length > 4 ? [letterStrip(letters, box)] : []));
}

const unlinkedOn = (kind) => accountsOf(kind).filter(({ id, messages, wrote }) => (messages || wrote) && !contactWith(kind, id));

function peopleList() {
  const box = make("div", "people");
  const search = make("input", "thing-search");
  Object.assign(search, { type: "search", autocomplete: "off", enterKeyHint: "search", value: contactSearch,
    placeholder: `Search ${count(everyone().length, "contact")}` });
  search.setAttribute("aria-label", "Search your contacts");
  search.oninput = () => {
    contactSearch = search.value;
    fillPeople(box);
  };
  search.onkeydown = (event) => { if (event.key === "Enter") search.blur(); };
  const top = make("div", "people-top");
  const left = ACCOUNT_KINDS.reduce((sum, [kind]) => sum + unlinkedOn(kind).length, 0);
  if (left) top.append(plainButton(`${count(left, "account")} to link`, () => openPerson(UNLINKED)));
  if (canLink()) top.append(plainButton("Add a nickname", () => openContact(null)));
  fillPeople(box);
  return [search, ...(top.children.length ? [top] : []), box];
}

// Whether there's anything to link people to.
const canLink = () => ACCOUNT_KINDS.some(([kind]) => accountsOf(kind).length) || contactsPage.contacts.length > 0;

// ---------- the latest messages with someone ----------

const previews = new Map(); // "kind/id" -> {messages, more, problem}, only in memory and never on the device
const shownPreviews = new Set(); // the "kind/id" of those that are open

// A box with the last messages, which fills itself.
function previewBox(kind, id, ...buttons) {
  const place = `${kind}/${id}`;
  const box = make("div", "talk");
  const draw = (busy) => {
    const { messages = [], more, problem } = previews.get(place) || {};
    const parts = [...buttons];
    if (busy) parts.push(make("p", "hint", "Getting them…"));
    else if (problem) parts.push(make("p", "hint", problem), plainButton("Try again", fetchMore));
    else if (more) parts.push(plainButton("Show earlier", fetchMore));
    else if (!messages.length) parts.push(make("p", "hint", "No messages are saved from this chat."));
    box.replaceChildren(...parts, ...bubbles(messages));
  };
  async function fetchMore() {
    const height = document.documentElement.scrollHeight;
    draw(true);
    const before = previews.get(place);
    try {
      const found = await api("/api/messages", { kind, id, skip: before?.more || 0 });
      previews.set(place, { messages: [...found.messages, ...(before?.messages || [])], more: found.more });
    } catch (error) {
      previews.set(place, { ...before, problem: error.status ? error.message : "This needs a connection." });
    }
    draw();
    // Earlier messages go in above, so stay with the ones that were being read.
    if (before?.messages?.length) window.scrollBy({ top: document.documentElement.scrollHeight - height });
  }
  if (previews.get(place)?.messages) draw();
  else fetchMore();
  return box;
}

// Opens and closes a preview that comes after `button`.
function previewOn(button, kind, id, ...buttons) {
  const place = `${kind}/${id}`;
  const box = make("div");
  const show = () => {
    const open = shownPreviews.has(place);
    button.setAttribute("aria-expanded", String(open));
    box.replaceChildren(...(open ? [previewBox(kind, id, ...buttons)] : []));
  };
  button.onclick = () => {
    if (!shownPreviews.delete(place)) shownPreviews.add(place);
    show();
  };
  show();
  return [button, box];
}

let unlinkedKind = ""; // which accounts are on show, once one was picked

// Each app, with how many are left on each.
function kindPicker(kinds, on) {
  const box = make("div", "spans kinds");
  box.setAttribute("role", "group");
  box.setAttribute("aria-label", "Which accounts to show");
  for (const [kind, title] of kinds) {
    const button = make("button", "", `${title} (${unlinkedOn(kind).length.toLocaleString("en-GB")})`);
    button.dataset.kind = kind;
    button.setAttribute("aria-pressed", String(kind === on));
    button.onclick = () => {
      unlinkedKind = kind;
      renderContacts();
      document.querySelector(`.kinds [data-kind=${kind}]`).focus({ preventScroll: true });
    };
    box.append(button);
  }
  return box;
}

function unlinkedList() {
  const kinds = ACCOUNT_KINDS.filter(([kind]) => accountsOf(kind).length);
  if (!kinds.length) return [];
  const [on, title] = kinds.find(([kind]) => kind === unlinkedKind) || kinds.find(([kind]) => unlinkedOn(kind).length) || kinds[0];
  const left = unlinkedOn(on);
  const card = make("section", "group");
  card.append(make("h2", "", title), make("p", "hint", left.length ? "Tap someone to read your latest messages with them." : "Everyone here is linked."),
    ...left.flatMap((account) => {
      const detail = [account.also[0], messagesTo(account.messages)].filter(Boolean).join(", ");
      const link = make("button", "main-button", "Link to someone");
      link.onclick = () => openContact(null, on, account);
      return previewOn(contactLine(account.name, detail), on, account.id, link);
    }));
  return [...(kinds.length > 1 ? [kindPicker(kinds, on)] : []), card];
}

// ---------- one person ----------

const wholeDay = (day) => format(day, { day: "numeric", month: "long", year: "numeric" });

function togetherCard(about) {
  const card = make("section", "group");
  const facts = make("dl", "facts");
  facts.append(factRow("Person tag", about.person ? about.name : "None, only a nickname", about.aliases.length ? `Also ${listed(about.aliases)}` : ""));
  facts.append(factRow("Ticked", about.days ? `On ${count(about.days, "day")}` : "Not yet"));
  if (about.days) {
    facts.append(factRow("First", wholeDay(about.first)), factRow("Last", wholeDay(about.latest[0][0])));
    if (about.rating !== null) {
      const gap = Math.round((about.rating - about.usual) * 10) / 10;
      facts.append(factRow("Your rating", `${oneDecimal(about.rating)} on those days`, gap ? `${Math.abs(gap)} ${gap > 0 ? "above" : "below"} your usual` : "The same as usual"));
    }
    if (about.others.length) facts.append(factRow("Often with", listed(about.others.map(([name]) => name))));
  }
  card.append(facts);
  if (about.days) card.append(plainButton("See their trends", () => openThing(about.group, about.name)));
  return card;
}

function latestCard({ latest }) {
  const card = make("section", "group");
  card.append(make("h2", "", "Last days together"), ...latest.map(([day, rating]) => {
    const row = make("button", "person");
    row.append(make("span", `score ${rating === null ? "" : moodClass(rating)}`, rating === null ? "–" : oneDecimal(rating)),
      make("span", "", format(day, { weekday: "long", day: "numeric", month: "long", year: "numeric" })));
    row.onclick = () => {
      open(day);
      showTab("day");
    };
    return row;
  }));
  return card;
}

function accountCard(kind, title, { id, name, also = [], mine, theirs, first, last }) {
  const card = make("section", "group");
  card.append(make("h2", "", title));
  const facts = make("dl", "facts");
  facts.append(factRow("Name there", name || "Not known", also.length ? `Also ${listed(also)}` : ""));
  if (first) {
    facts.append(factRow("Messages", `${(mine + theirs).toLocaleString("en-GB")} in your own chat`,
      `${mine.toLocaleString("en-GB")} from you, ${theirs.toLocaleString("en-GB")} from them`),
    factRow("First", wholeDay(first)), factRow("Last", wholeDay(last)));
  }
  card.append(facts);
  if (first) card.append(...previewOn(plainButton("Latest messages"), kind, id));
  return card;
}

function personPage() {
  const about = abouts.get(contactOn);
  const top = make("div", "thing-top person-top");
  top.append(plainButton("‹ Contacts", closePerson));
  if (contactOn === UNLINKED) return [top, ...unlinkedList()];
  if (!about || !contactsPage) return [top, make("p", "hint", "Getting it…")];
  const contact = contactsPage.contacts.find(({ name }) => name === contactOn);
  if (canLink()) top.append(plainButton(contact ? "Edit" : "Link accounts", () => openContact(contact, "", null, contactOn)));
  const parts = [top, faceOf(about.name), togetherCard(about)];
  if (about.latest.length) parts.push(latestCard(about));
  for (const [kind, title] of ACCOUNT_KINDS) parts.push(...(about.accounts[kind] || []).map((account) => accountCard(kind, title, account)));
  if (about.calls) {
    const card = make("section", "group");
    const facts = make("dl", "facts");
    facts.append(factRow("Time", inHours(about.calls.minutes)), factRow("On", count(about.calls.days, "day")), factRow("Last", wholeDay(about.calls.last)));
    card.append(make("h2", "", "Discord calls"), facts);
    parts.push(card);
  }
  return parts;
}

function openPerson(name) {
  if (!contactOn) contactsTop = window.scrollY;
  contactOn = name;
  renderContacts();
  // Past the logo and the streak, if the list was scrolled past them already.
  window.scrollTo({ top: Math.min(contactsTop, $("stats-pages").offsetTop - document.querySelector("header").offsetHeight) });
  fetchPerson();
}

function closePerson() {
  contactOn = "";
  renderContacts();
  window.scrollTo({ top: contactsTop });
}

async function fetchPerson() {
  const name = contactOn;
  if (!name || name === UNLINKED) return;
  let trouble = "";
  try {
    abouts.set(name, await api("/api/contact", { name }));
  } catch (error) {
    trouble = error.status ? error.message : "This needs a connection.";
  }
  if (contactOn === name) renderContacts(abouts.has(name) ? "" : trouble);
}

function renderContacts(trouble = "") {
  if (!contacting()) return;
  renderHead();
  const back = contactOn ? [plainButton("‹ Contacts", closePerson)] : [];
  $("contacts").classList.toggle("one", Boolean(contactOn));
  $("contacts").replaceChildren(...(trouble ? [...back, make("p", "hint", trouble)]
    : contactOn ? personPage() : contactsPage ? peopleList() : [make("p", "hint", "Getting them…")]));
}

async function loadContacts() {
  try {
    contactsPage = await api("/api/contacts");
    return "";
  } catch (error) {
    contactsPage = null; // it can't be changed without the server
    return error.status ? error.message : "Contacts need a connection.";
  }
}

async function enterContacts() {
  renderContacts();
  await sync(); // so that what was just ticked counts
  const trouble = await loadContacts();
  // Not while someone is searching, since drawing it again would close the keyboard.
  if (trouble || !contactSearch || contactOn) renderContacts(trouble);
  if (!trouble) fetchPerson();
}

// From a chat on the Day tab. Returns what went wrong, if anything did.
async function openContactFor({ kind, id }) {
  const trouble = await loadContacts();
  if (trouble) return trouble;
  openContact(contactWith(kind, id), kind, accountOf(kind, id) || { id, name: "" });
  return "";
}

// ---------- adding and changing ----------

function openContact(contact, kind, account, person = "") {
  contactDraft = { key: contact?.key || "", person: contact ? contact.person : person, accounts: {} };
  for (const [each] of ACCOUNT_KINDS) contactDraft.accounts[each] = [...(contact?.accounts[each] || [])];
  if (!contact && account) contactDraft.accounts[kind].push({ id: account.id, name: account.name });
  $("contact-title").textContent = contact ? contact.name : "New contact";
  $("contact-name").value = contact && !contact.person ? contact.name : "";
  $("contact-remove").hidden = !contact;
  $("contact-problem").textContent = "";
  renderContactForm();
  $("contact-editor").showModal();
}

// Something that's been chosen, with a way to take it off again.
function chosenRow(name, detail, drop) {
  const row = make("div", "row chosen");
  const words = make("span", "words");
  words.append(make("span", "", name));
  if (detail) words.append(make("span", "small", detail));
  const button = plainButton("Unlink", () => {
    drop();
    renderContactForm();
  });
  button.type = "button";
  button.setAttribute("aria-label", `Unlink ${name}`);
  row.append(words, button);
  return row;
}

function pickButton(text, what) {
  const button = plainButton(text, () => openPicker(what));
  button.type = "button";
  return button;
}

function renderContactForm() {
  const { person, accounts } = contactDraft;
  const ticked = contactsPage.people.find(({ name }) => name === person);
  $("contact-person").replaceChildren(person
    ? chosenRow(person, ticked?.days ? `Ticked on ${count(ticked.days, "day")}` : "", () => { contactDraft.person = ""; })
    : pickButton("Choose from your people", "person"));
  $("contact-name").parentElement.hidden = Boolean(person);
  $("contact-accounts").replaceChildren(...ACCOUNT_KINDS.filter(([kind]) => accountsOf(kind).length || accounts[kind].length).map(([kind, title]) => {
    const box = make("fieldset");
    box.append(make("legend", "", title), ...accounts[kind].map(({ id, name }) => {
      const known = accountOf(kind, id);
      return chosenRow(known?.name || name || "An account", [known?.also[0], known && messagesTo(known.messages)].filter(Boolean).join(", "),
        () => { accounts[kind] = accounts[kind].filter((other) => other.id !== id); });
    }), pickButton(accounts[kind].length ? "Add another" : `Choose a ${title} account`, kind));
    return box;
  }));
}

// ---------- choosing a person or an account ----------

function openPicker(what) {
  pickingFor = what;
  const title = ACCOUNT_KINDS.find(([kind]) => kind === what)?.[1];
  $("picker-title").textContent = title ? `${title} account` : "Person";
  $("picker-search").value = "";
  $("picker-search").placeholder = title ? "Search names and usernames" : "Search your people";
  $("picker-search").setAttribute("aria-label", $("picker-search").placeholder);
  renderPicker();
  $("contact-picker").showModal();
  $("contact-picker").scrollTop = 0;
}

function pickable() {
  if (pickingFor === "person") {
    return contactsPage.people.map(({ name, aliases, days }) => {
      const other = contactsPage.contacts.find((contact) => contact.person === name && contact.key !== contactDraft.key);
      return {
        name, names: [name, ...aliases], weight: days,
        detail: other ? "Already a contact, so this adds to it" : days ? `Ticked on ${count(days, "day")}` : "Not ticked yet",
        taken: contactDraft.key && other,
        pick: () => (other ? joinContact(other) : Object.assign(contactDraft, { person: name })),
      };
    }).sort((a, b) => b.weight - a.weight);
  }
  const chosen = contactDraft.accounts[pickingFor];
  return accountsOf(pickingFor).filter(({ id }) => !chosen.some((account) => account.id === id)).map(({ id, name, also, messages }) => ({
    name, names: [name, ...also], detail: [also[0], messagesTo(messages)].filter(Boolean).join(", "), weight: messages,
    taken: [contactWith(pickingFor, id)].find((contact) => contact && contact.key !== contactDraft.key),
    pick: () => { chosen.push({ id, name }); },
  }));
}

// A new contact for someone who has one already becomes a change to that one.
function joinContact({ key, name, person, accounts }) {
  const added = contactDraft.accounts;
  contactDraft = { key, person, accounts: {} };
  for (const [kind] of ACCOUNT_KINDS) {
    const before = accounts[kind] || [];
    contactDraft.accounts[kind] = [...before, ...added[kind].filter(({ id }) => !before.some((account) => account.id === id))];
  }
  $("contact-title").textContent = name;
  $("contact-remove").hidden = false;
}

function renderPicker() {
  const typed = $("picker-search").value.trim();
  let rows = pickable();
  if (typed) {
    rows = rows.map((row) => ({ ...row, fit: nameFit(typed, row.names) })).filter(({ fit }) => fit < Infinity)
      .sort((a, b) => a.fit - b.fit || b.weight - a.weight);
  }
  const shown = rows.slice(0, MOST_FOUND).map(({ name, detail, taken, pick }) => {
    const row = contactLine(name, taken ? `Already linked to ${taken.name}` : detail, () => {
      pick();
      $("contact-picker").close();
      renderContactForm();
    });
    row.disabled = Boolean(taken);
    return row;
  });
  if (rows.length > MOST_FOUND) shown.push(make("p", "hint", `${(rows.length - MOST_FOUND).toLocaleString("en-GB")} more. Type a name to find them.`));
  if (!rows.length) shown.push(make("p", "hint", "Nobody by that name."));
  $("picker-found").replaceChildren(...shown);
}

// ---------- saving ----------

const RENAMED_AFTER = [2000, 6000, 15000, 40000]; // the server writes years of days again, which takes a few seconds

async function sendContact(change) {
  $("contact-save").disabled = $("contact-remove").disabled = true;
  try {
    contactsPage = await api("/api/contacts", change);
    $("contact-editor").close();
    abouts.clear();
    if (contactOn && contactOn !== UNLINKED) { // it can have a new name, or be nobody any more
      contactOn = change.op === "save" ? change.person || change.name.trim() : contactsPage.people.some(({ name }) => name === contactOn) ? contactOn : "";
    }
    renderContacts();
    previews.clear();
    shownPreviews.clear();
    talks.clear(); // these have the old names in them
    renderSettings();
    fetchPerson();
    for (const wait of RENAMED_AFTER) {
      setTimeout(() => {
        if (entry) fetchFacts(entry.day);
        if (contacting()) fetchPerson();
      }, wait);
    }
  } catch (error) {
    $("contact-problem").textContent = error.status ? error.message : "Not saved, because the server can't be reached.";
  } finally {
    $("contact-save").disabled = $("contact-remove").disabled = false;
  }
}

function contactsCard({ contacts }) {
  const card = settingsCard("Contacts", "Say which Discord, WhatsApp or Instagram account is who, and chats show the name you know them by. It never ticks anyone on a day.");
  const button = make("button", "main-button", contacts ? `Contacts (${contacts})` : "Link someone");
  button.onclick = () => showTab("contacts");
  card.append(button);
  return card;
}

function setUpContacts() {
  $("picker-search").oninput = () => {
    renderPicker();
    $("contact-picker").scrollTop = 0;
  };
  $("picker-search").onkeydown = (event) => { if (event.key === "Enter") $("picker-search").blur(); };
  $("contact-form").onsubmit = (event) => {
    event.preventDefault();
    const { key, person, accounts } = contactDraft;
    sendContact({ op: "save", key, person, name: $("contact-name").value, accounts });
  };
  $("contact-remove").onclick = () => sendContact({ op: "remove", key: contactDraft.key });
}
