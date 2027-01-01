"use strict";
// The Contacts page: which person, Discord account and WhatsApp belong together, so that chats show the name
// you know someone by. Kept in contacts.md (contacts.py). Nothing here ticks anyone on a day.
// Loaded before app.js, whose helpers these functions use.

const ACCOUNT_KINDS = [["discord", "Discord"], ["whatsapp", "WhatsApp"]];
const TO_LINK = 10; // how many people who aren't linked are offered in the list
const MOST_FOUND = 40; // rows in a search

let contactsPage = null; // the server's answer: {contacts, people: [{name, aliases, days, last}], accounts: {kind: [...]}}
let contactDraft = null; // what's in the form: {key, person, accounts: {kind: [{id, name}]}}
let pickingFor = ""; // "person" or a kind of account, while choosing

const accountsOf = (kind) => contactsPage.accounts[kind] || [];
const accountOf = (kind, id) => accountsOf(kind).find((account) => account.id === id);
const contactWith = (kind, id) => contactsPage.contacts.find((contact) => contact.accounts[kind]?.some((account) => account.id === id));
const messagesTo = (n) => (n ? `${count(n, "message")} from you` : "no messages from you");

// ---------- the list ----------

function contactLine(name, detail, action) {
  const row = make("button", "period");
  row.append(make("span", "", name), make("span", "small", detail));
  row.onclick = action;
  return row;
}

function contactDetail({ person, accounts }) {
  const ticked = contactsPage.people.find(({ name }) => name === person);
  const parts = [person ? (ticked?.days ? `Ticked on ${count(ticked.days, "day")}` : "Not ticked yet") : "Nickname only"];
  for (const [kind, title] of ACCOUNT_KINDS) {
    const listedOnes = (accounts[kind] || []).map(({ id, name }) => accountOf(kind, id)?.name || name || "an account");
    const sent = (accounts[kind] || []).reduce((sum, { id }) => sum + (accountOf(kind, id)?.messages || 0), 0);
    if (listedOnes.length) parts.push(`${title}: ${listed(listedOnes)}, ${messagesTo(sent)}`);
  }
  return parts.join("\n");
}

function renderContacts(trouble = "") {
  const parts = trouble ? [make("p", "hint", trouble)] : [];
  $("contact-add").disabled = !contactsPage;
  if (contactsPage) {
    const { contacts } = contactsPage;
    if (contacts.length) parts.push(...[...contacts].sort((a, b) => a.name.localeCompare(b.name))
      .map((contact) => contactLine(contact.name, contactDetail(contact), () => openContact(contact))));
    for (const [kind, title] of ACCOUNT_KINDS) {
      const left = accountsOf(kind).filter(({ id, messages }) => messages && !contactWith(kind, id)).slice(0, TO_LINK);
      if (left.length) parts.push(make("h3", "", `Not linked yet on ${title}`), ...left.map((account) =>
        contactLine(account.name, upperFirst(messagesTo(account.messages)), () => openContact(null, kind, account))));
    }
  }
  $("contact-list").replaceChildren(...parts);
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

async function openContacts() {
  renderContacts(contactsPage ? "" : "Getting them…");
  $("contacts").showModal();
  $("contacts").scrollTop = 0;
  renderContacts(await loadContacts());
}

// From a chat on the Day tab. Returns what went wrong, if anything did.
async function openContactFor({ kind, id }) {
  const trouble = await loadContacts();
  if (trouble) return trouble;
  openContact(contactWith(kind, id), kind, accountOf(kind, id) || { id, name: "" });
  return "";
}

// ---------- adding and changing ----------

function openContact(contact, kind, account) {
  contactDraft = { key: contact?.key || "", person: contact?.person || "", accounts: {} };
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
    renderContacts();
    talks.clear(); // these have the old names in them
    renderSettings();
    for (const wait of RENAMED_AFTER) setTimeout(() => entry && fetchFacts(entry.day), wait);
  } catch (error) {
    $("contact-problem").textContent = error.status ? error.message : "Not saved, because the server can't be reached.";
  } finally {
    $("contact-save").disabled = $("contact-remove").disabled = false;
  }
}

function contactsCard({ contacts }) {
  const card = settingsCard("Contacts", "Say which Discord or WhatsApp account is who, and chats show the name you know them by. It never ticks anyone on a day.");
  const button = make("button", "main-button", contacts ? `Contacts (${contacts})` : "Link someone");
  button.onclick = openContacts;
  card.append(button);
  return card;
}

function setUpContacts() {
  $("contact-add").onclick = () => openContact(null);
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
