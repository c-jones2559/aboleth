"use strict";
// Linking WhatsApp and Discord from the Settings tab. Both ask for the password again. What's typed here is
// only kept until it's sent, and the server never gives the Discord token back. Loaded before app.js, like settings.js.

const LOOK_EVERY = 2000;
const DISCORD_PATIENCE = 40000; // the server asks Discord about the token, and it may have to wait its turn
const SVG = "http://www.w3.org/2000/svg";

const NOTHING_TYPED = { open: "", password: "", token: "", said: "", busy: false, ticket: "", link: null };
let linkForm = { ...NOTHING_TYPED };

function closeLinking() {
  const { ticket } = linkForm;
  linkForm = { ...NOTHING_TYPED };
  if (ticket) api("/api/link", { op: "stop", ticket }).catch(() => {});
}

function openLinking(which) {
  closeLinking();
  linkForm.open = which;
  renderSettings();
  document.querySelector("#settings .link-form input")?.focus();
}

const linkProblem = (error) => (error.status ? error.message : "The server couldn't be reached.");

// Follows one try, until it's linked, it ends or another one starts.
async function followLink(form) {
  while (form === linkForm && form.ticket) {
    await new Promise((done) => setTimeout(done, LOOK_EVERY));
    if (form !== linkForm) return;
    if (!settling()) return closeLinking(); // they went to another tab
    try {
      const before = JSON.stringify(form.link);
      form.link = await api("/api/link", { op: "look", ticket: form.ticket });
      if (form !== linkForm) return;
      const { state, problem } = form.link;
      if (["unlinked", "stopped", "off", "linked"].includes(state)) {
        Object.assign(form, { ticket: "", link: null, said: state === "linked" ? "WhatsApp is linked. Anything more arrives by itself." : problem ? `${upperFirst(problem)}.` : "It stopped. Try again." });
        if (state === "linked") form.open = "";
        await fetchSettings();
      } else if (JSON.stringify(form.link) !== before) renderSettings();
    } catch (error) {
      if (!error.status) continue; // a moment without a signal
      if (form !== linkForm) return;
      Object.assign(form, { ticket: "", link: null, said: error.message });
      renderSettings();
    }
  }
}

async function sendLink(body, patience) {
  const form = linkForm;
  Object.assign(form, { busy: true, said: "", password: "" });
  renderSettings();
  try {
    return await api("/api/link", body, false, patience);
  } catch (error) {
    form.said = linkProblem(error);
  } finally {
    form.busy = false;
    if (form === linkForm) renderSettings();
  }
}

async function linkWhatsApp() {
  const form = linkForm;
  const reply = await sendLink({ op: "whatsapp", password: form.password });
  if (!reply || form !== linkForm) return;
  const { ticket, ...link } = reply;
  Object.assign(form, { ticket, link });
  renderSettings();
  followLink(form);
}

async function linkDiscord() {
  const form = linkForm;
  const reply = await sendLink({ op: "discord", password: form.password, token: form.token }, DISCORD_PATIENCE);
  if (!reply || form !== linkForm) return;
  linkForm = { ...NOTHING_TYPED, said: reply.unsure ? `The token is saved, but it couldn't be checked yet: ${reply.unsure}.` : "Discord accepted the token, and it's saved." };
  await fetchSettings();
}

async function forgetDiscord() {
  if (!await sendLink({ op: "forget discord" })) return;
  linkForm = { ...NOTHING_TYPED, said: "The token is deleted from aboleth. To cancel it everywhere, change your Discord password." };
  await fetchSettings();
}

// ---------- drawing ----------

function qrPicture(rows) {
  const edge = 4; // phones need some white around it
  const side = rows.length + 2 * edge;
  const picture = document.createElementNS(SVG, "svg");
  const add = (tag, attributes) => {
    const node = document.createElementNS(SVG, tag);
    for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
    picture.append(node);
  };
  picture.setAttribute("class", "qr");
  picture.setAttribute("viewBox", `0 0 ${side} ${side}`);
  picture.setAttribute("shape-rendering", "crispEdges");
  picture.setAttribute("role", "img");
  picture.setAttribute("aria-label", "QR code to scan with WhatsApp");
  add("rect", { width: side, height: side });
  const dark = rows.flatMap((row, y) => [...row.matchAll(/1+/g)].map((run) => `M${run.index + edge} ${y + edge}h${run[0].length}v1h-${run[0].length}z`));
  add("path", { d: dark.join("") });
  return picture;
}

function linkField(key, name, more) {
  const row = make("label", "field-row");
  const input = make("input");
  Object.assign(input, { type: "password", value: linkForm[key], required: true, autocapitalize: "off", spellcheck: false, disabled: linkForm.busy, ...more });
  input.dataset.name = `link ${key}`;
  input.oninput = () => { linkForm[key] = input.value; };
  row.append(make("span", "", name), input);
  return row;
}

function linkButton(text, label, action) {
  const button = make("button", "link-button", text);
  button.type = "button";
  button.setAttribute("aria-label", label);
  button.onclick = action;
  return button;
}

function passwordForm(hint, fields, text, send) {
  const form = make("form", "link-form");
  const go = make("button", "main-button", linkForm.busy ? "One moment…" : text);
  go.disabled = linkForm.busy;
  form.append(make("p", "hint", hint), ...fields, linkField("password", "Your aboleth password", { autocomplete: "current-password" }), go);
  form.onsubmit = (event) => {
    event.preventDefault();
    send();
  };
  return form;
}

function whatsappCode({ state, code, messages }) {
  const box = make("div", "link-form");
  if (state === "history") {
    box.append(make("p", "", `Linked. ${count(messages, "message")} so far.`),
      make("p", "hint", "Keep WhatsApp open on your phone until this stops going up. You can leave this page."));
    return box;
  }
  if (code) {
    box.append(make("p", "", "On your phone, open WhatsApp > Settings > Linked devices > Link a device, and scan this."),
      qrPicture(code), make("p", "hint", "It changes every so often, and stops if nobody scans it."));
  } else box.append(make("p", "", "Asking WhatsApp for a code…"));
  box.append(linkButton("Cancel", "Cancel linking WhatsApp", () => {
    closeLinking();
    renderSettings();
  }));
  return box;
}

function linkingCard({ linking: { whatsapp, discord } }) {
  const card = settingsCard("Link accounts");
  const row = (name, detail, ...buttons) => {
    const line = make("div", "connection");
    const words = make("span", "words");
    words.append(make("span", "", name), make("span", "small", detail));
    line.append(words, ...buttons);
    return line;
  };
  const { open, link } = linkForm;

  const about = {
    off: "Its part isn't running. On the server, put COMPOSE_PROFILES=whatsapp in .env, then run docker compose up -d --build",
    unlinked: "Not linked",
    stopped: "Linked, but it stopped. Connections says why",
    linked: "Linked. To link it again, first remove aboleth under Linked devices on your phone",
    history: "Linked, and your phone is sending its history",
  }[whatsapp.state] || "Being linked";
  const canLink = !["off", "linked", "history"].includes(whatsapp.state) && open !== "whatsapp";
  const verb = whatsapp.state === "stopped" ? "Try again" : "Link";
  card.append(row("WhatsApp", about, ...(canLink ? [linkButton(verb, `${verb}: WhatsApp`, () => openLinking("whatsapp"))] : [])));
  if (open === "whatsapp") {
    card.append(link ? whatsappCode(link) : whatsapp.state === "stopped"
      ? passwordForm("This connects to WhatsApp again with the link it has.", [], "Try again", linkWhatsApp)
      : passwordForm("You need your phone to scan a code, so open this page on a computer or another screen. WhatsApp doesn't allow clients other than its own, so there's some risk to your account.",
        [], "Show the code", linkWhatsApp));
  }

  const buttons = open === "discord" ? [] : [linkButton(discord.on ? "New token" : "Link", discord.on ? "New Discord token" : "Link: Discord", () => openLinking("discord"))];
  card.append(row("Discord", discord.here ? "Has a token from this page" : discord.on ? "Has a token from .env" : "No token", ...buttons));
  if (open === "discord") {
    const form = passwordForm("It's checked with Discord, saved on the server and never shown again. Whoever has it can use your account, and Discord doesn't allow programs to, so there's some risk to your account.",
      [linkField("token", "Your Discord token", { autocomplete: "off" })], "Save the token", linkDiscord);
    if (discord.here) form.append(make("p", "hint", "Deleting the token stops the reading, unless there's one in .env."), linkButton("Delete the saved token", "Delete the saved Discord token", forgetDiscord));
    card.append(form);
  }
  if (linkForm.said) {
    const line = make("p", "", linkForm.said);
    line.setAttribute("role", "status");
    card.append(line);
  }
  return card;
}
