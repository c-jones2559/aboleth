"use strict";
document.getElementById("login").addEventListener("submit", async (event) => {
  event.preventDefault();
  const error = document.getElementById("error");
  error.textContent = "";
  try {
    const response = await fetch("/api/login", {
      method: "POST",
      headers: { "X-Aboleth": "1", "Content-Type": "application/json" },
      body: JSON.stringify({ password: document.getElementById("password").value }),
    });
    if (response.ok) location.replace("/");
    else error.textContent = (await response.json()).error;
  } catch {
    error.textContent = "Can't reach the server.";
  }
});
