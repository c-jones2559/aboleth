"use strict";
// The Ask tab: a question about the diary, answered by Claude from what it asks ask.py to look up.
// Loaded before app.js, whose helpers these functions use.

const EXAMPLES = ["When did I first move to uni?", "What do my best days have in common?", "How has this year been compared to last year?"];
const SENT = `When you ask something, aboleth sends these to Claude, through your own plan:
• your question, and the last three in this chat
• the names on your lists, including people, and your life timeline
• anything in the diary it then asks to see: what you wrote on any day, sleep, health, spending, places, who you messaged and the rest, and your trends and summaries
• anything in your saved Discord, WhatsApp and Instagram chats it then asks to see, which includes what other people wrote to you. It decides, a few rounds at a time
People, groups and servers in chats go by their real names, or the name you gave them in Contacts. Someone on WhatsApp without a name goes by the last digits of their number. In chats, links are cut down to the site, and files aren't sent. Coordinates that someone wrote in a chat are taken out when aboleth recognises them. aboleth's own passwords and keys are never sent.
Claude can't open the diary itself or change anything: aboleth looks things up for it. Under each answer you can see what it looked at.`;
const DATA_WORDS = {
  logged: "what you ticked", watching: "films and TV", health: "steps, heart rate and workouts", heart: "hourly heart rate", github: "code",
  discord: "Discord", chats: "Discord chats", whatsapp: "WhatsApp", whatsapp_chats: "WhatsApp chats", instagram: "Instagram", instagram_chats: "Instagram chats", around: "where life was", files: "changed files", reminders: "finished tasks",
};
const CHAT = 20; // questions kept on this device

let chat = []; // [{question, id, state, ...what the server says}], oldest first
let askReady = null; // whether the server can reach Claude, or null if we don't know
let askTimer = null;
const asking = () => !$("ask").hidden;
const waiting = (item) => !["done", "declined", "failed", "stopped"].includes(item?.state);

function setUpAsk() {
  chat = recall("asked", []);
  $("ask-form").onsubmit = (event) => {
    event.preventDefault();
    askQuestion($("question").value);
  };
  $("question").onkeydown = (event) => {
    if (event.key !== "Enter" || event.shiftKey || event.isComposing) return;
    event.preventDefault();
    askQuestion($("question").value);
  };
  $("question").oninput = fitQuestion;
}

function fitQuestion() {
  const box = $("question");
  box.style.height = "";
  box.style.height = `${Math.min(box.scrollHeight + 2, 160)}px`;
}

function enterAsk() {
  renderHead();
  renderAsk();
  checkAsk();
}

async function checkAsk() {
  const before = askReady;
  try {
    askReady = (await api("/api/ask")).ready;
  } catch {
    askReady = null;
  }
  if (chat.length && waiting(chat.at(-1))) followUp();
  if (asking() && askReady !== before) renderAsk();
}

function keepChat() {
  chat = chat.slice(-CHAT);
  remember("asked", chat);
}

async function askQuestion(text) {
  const question = text.trim();
  if (!question || (chat.length && waiting(chat.at(-1)))) return;
  const earlier = chat.filter((item) => item.state === "done").slice(-3)
    .map(({ question, answer, kept_back }) => ({ question, answer, kept_back }));
  const item = { question, state: "looking", steps: [] };
  chat.push(item);
  $("question").value = "";
  fitQuestion();
  renderAsk();
  showLatest();
  try {
    await sync(); // so that what was just typed can be found
    item.id = (await api("/api/ask", { question, earlier })).id;
    keepChat();
    followUp();
  } catch (error) {
    Object.assign(item, { state: "failed", problem: error.status ? error.message : "Couldn't reach the server. Asking needs a connection." });
    keepChat();
    renderAsk();
  }
}

// Asks the server how the last question is going, until it's answered.
async function followUp() {
  clearTimeout(askTimer);
  const item = chat.at(-1);
  if (!item || !waiting(item)) return;
  if (item.id) {
    const before = JSON.stringify(item);
    try {
      const news = await api(`/api/ask?id=${item.id}`);
      if (chat.at(-1) !== item) return; // cleared meanwhile
      if (news.state === "lost") Object.assign(item, { state: "failed", problem: "The server restarted before it finished." });
      else Object.assign(item, news);
      item.unreachable = false;
    } catch (error) {
      if (error.status === 401) return;
      item.unreachable = true;
    }
    if (JSON.stringify(item) !== before) {
      keepChat();
      if (asking()) renderAsk();
    }
    if (!waiting(item)) return;
  }
  clearTimeout(askTimer);
  if (document.visibilityState === "visible") askTimer = setTimeout(followUp, 1500); // refresh() carries on after that
}

async function stopAsking(item) {
  item.stopping = true;
  renderAsk();
  try {
    await api("/api/ask", { stop: item.id });
  } catch {
    item.stopping = false;
    renderAsk();
  }
}

function showLatest() {
  $("answers").lastElementChild?.scrollIntoView({ block: "end" });
}

function dayButton(day, className) {
  const button = make("button", className, format(day, { weekday: "short", day: "numeric", month: "short", year: "numeric" }));
  button.onclick = async () => {
    await open(day);
    showTab("day");
  };
  return button;
}

// The lookups so far. Answers from before Claude could look for itself have none.
function stepList(steps) {
  const list = make("ul", "lookups");
  list.append(...steps.map((step) => make("li", "", step)));
  return list;
}

function sentDetails({ read, seen, data, steps = [], tokens }) {
  const box = make("details", "sent");
  const words = data.map((kind) => DATA_WORDS[kind] || kind);
  const parts = [read.length ? `Read ${count(read.length, "day")}` : "Read no whole days"];
  if (seen > read.length) parts.push(`saw parts of ${(seen - read.length).toLocaleString("en-GB")} more`);
  box.append(make("summary", "", parts.join(", ")));
  if (steps.length) box.append(stepList(steps));
  if (words.length) box.append(make("p", "hint", `Besides your entries, it used: ${listed(words)}.`));
  if (tokens) box.append(make("p", "hint", `This took about ${Number(tokens.toPrecision(2)).toLocaleString("en-GB")} tokens of your plan.`));
  if (read.length) box.append(make("p", "hint", "Days it read whole:"));
  const days = make("div", "sent-days");
  days.append(...read.map((day) => dayButton(day, "plain")));
  box.append(days);
  return box;
}

function answerCard(item) {
  const card = make("section", "group answer");
  card.setAttribute("aria-label", "Answer");
  if (item.state === "done") {
    card.append(make("p", "prose", item.answer));
    if (item.days.length) {
      const days = make("div", "chips");
      days.append(...item.days.map((day) => dayButton(day, "kind")));
      card.append(days);
    }
    card.append(sentDetails(item));
  } else if (waiting(item)) {
    const steps = item.steps || [];
    let text = steps.length ? "Thinking about what it found…" : "Working out what to look for…";
    if (item.unreachable) text = "No connection. The answer will show up here once there is one.";
    if (steps.length) card.append(stepList(steps));
    const line = make("p", "hint", text);
    line.setAttribute("role", "status");
    card.append(line);
    if (item.id && !item.stopping) card.append(plainButton("Stop", () => stopAsking(item)));
    else if (item.stopping) line.textContent = "Stopping…";
  } else {
    card.append(make("p", "", item.problem));
    if (item.state === "failed" || item.state === "stopped") {
      card.append(plainButton("Ask again", () => {
        if (chat.length && waiting(chat.at(-1))) return;
        chat = chat.filter((other) => other !== item);
        askQuestion(item.question);
      }));
    }
  }
  return card;
}

function sentText() {
  const off = FOR_CLAUDE.filter(([key]) => server?.settings?.claude[key] === false).map(([, name]) => name.toLowerCase());
  return off.length ? `${SENT}\nSwitched off in Settings, so not looked up: ${listed(off)}.` : SENT;
}

function renderAsk() {
  const nodes = [];
  if (askReady === false) {
    nodes.push(make("p", "notice", "Ask is off. The part that talks to Claude isn't running on the server, and the README says how to start it."));
  }
  if (!chat.length) {
    const examples = make("div", "chips");
    examples.append(...EXAMPLES.map((text) => {
      const button = make("button", "kind", text);
      button.onclick = () => {
        $("question").value = text;
        fitQuestion();
        $("question").focus();
      };
      return button;
    }));
    const about = statCard("Ask your diary");
    about.append(make("p", "hint", sentText()));
    nodes.push(about, examples);
  }
  for (const item of chat) nodes.push(make("p", "asked", item.question), answerCard(item));
  if (chat.length) {
    const more = make("details", "sent");
    more.append(make("summary", "", "What gets sent to Claude"), make("p", "hint", sentText()));
    const clear = plainButton("Clear this chat", () => {
      chat = [];
      remember("asked", undefined);
      renderAsk();
    });
    nodes.push(more, clear);
  }
  $("answers").replaceChildren(...nodes);
  $("ask-form").lastElementChild.disabled = askReady === false || Boolean(chat.length && waiting(chat.at(-1)));
}
