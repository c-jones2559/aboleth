"use strict";
// Connects aboleth to Monzo, and says how that's going.

const $ = (id) => document.getElementById(id);
const REDIRECT = `${location.origin}/monzo/callback`;
let shown = "";

function make(tag, text, ...inside) {
  const node = document.createElement(tag);
  if (text) node.textContent = text;
  node.append(...inside);
  return node;
}

async function api(path, body) {
  const response = await fetch(path, body && {
    method: "POST",
    headers: { "X-Aboleth": "1", "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const reply = await response.json();
  if (!response.ok) throw Object.assign(new Error(reply.error), { status: response.status });
  return reply;
}

function button(text, className, action) {
  const node = make("button", text);
  node.className = className;
  node.onclick = async () => {
    node.disabled = true;
    try {
      await action();
    } catch (error) {
      $("problem").textContent = error.status ? error.message : "Can't reach the server.";
    }
    node.disabled = false;
  };
  return node;
}

const connect = (text, className = "main-button") => button(text, className, async () => {
  location.assign((await api("/api/monzo/connect", { redirect: REDIRECT })).address);
});

const disconnect = () => button("Disconnect", "plain", async () => {
  draw(await api("/api/monzo/disconnect", {}));
});

function instructions() {
  const site = make("a", "developers.monzo.com");
  site.href = "https://developers.monzo.com/";
  const steps = make("ol", "",
    make("li", "", "Sign in at ", site, " and approve it in the Monzo app."),
    make("li", "", "Go to Clients, then New OAuth Client. Any name and description will do."),
    make("li", "", "Set the redirect URL to ", make("code", REDIRECT)),
    make("li", "", "Set Confidentiality to Confidential. Without that, Monzo cuts aboleth off after a few hours."),
    make("li", "", "Put the client ID and client secret in .env on the server, as MONZO_CLIENT_ID and MONZO_CLIENT_SECRET."),
    make("li", "", "Run ", make("code", "docker compose up -d"), " there, then reload this page."));
  return [steps];
}

const dated = (seconds) => new Date(seconds * 1000).toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" });

function view(status) {
  if (!status.keys) return [instructions(), []];
  if (!status.connected) {
    return [[make("p", "Have your phone ready with the Monzo app. Monzo emails you a link, then asks you to approve it in the app."),
      make("p", "Approve it straight away: Monzo only hands over your full history in the first five minutes. After that it's the last 90 days.")],
    [connect("Connect Monzo")]];
  }
  if (!status.approved) {
    return [[make("p", "Now open the Monzo app and approve access. aboleth starts fetching as soon as you do.")],
      [connect("Start again", "plain"), disconnect()]];
  }
  if (!status.complete) {
    return [[make("p", status.reached ? `Fetching your history. It's back to ${dated(status.reached)} so far.` : "Approved. Fetching your history.")],
      [disconnect()]];
  }
  const text = status.short
    ? `Connected, with your spending since ${dated(status.reached)}. Monzo stopped there because more than five minutes had passed. To get the rest, connect again and approve it straight away.`
    : `Connected, with all your spending since ${dated(status.reached)}. New spending shows up within about ten minutes.`;
  return [[make("p", text), make("p", "Disconnecting keeps what's already in your diary.")],
    [connect("Connect again", status.short ? "main-button" : "plain"), disconnect()]];
}

function draw(status) {
  const now = JSON.stringify(status);
  if (now === shown) return;
  shown = now;
  const [words, actions] = view(status);
  $("state").replaceChildren(...words);
  $("actions").replaceChildren(...actions);
  $("problem").textContent = status.problem
    || (location.search === "?expired" && !status.connected ? "That sign-in ran out or was already used. Connect again." : "");
}

async function refresh() {
  let wait = 3000;
  try {
    const status = await api("/api/monzo");
    draw(status);
    if (!status.connected || status.complete) wait = 0;
  } catch (error) {
    if (error.status === 401) {
      // The link in Monzo's email can open in a browser that isn't signed in here. It still worked.
      const link = make("a", "Sign in");
      link.href = "/login";
      $("state").replaceChildren(make("p", location.search === "?expired"
        ? "That sign-in ran out or was already used. Go back to where you started and connect again."
        : "If you've just come from Monzo, open the Monzo app and approve access. You can close this page."),
      make("p", "", link, " to see how it's going."));
      wait = 0;
    } else if (!shown) $("problem").textContent = "Can't reach the server.";
  }
  if (wait) setTimeout(refresh, wait);
}

refresh();
