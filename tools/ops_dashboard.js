"use strict";
const get = id => document.getElementById(id);
const node = (tag, value) => {
  const el = document.createElement(tag);
  el.textContent = value;
  return el;
};
let epoch = 0;

function clear(message) {
  get("workspace").hidden = true;
  get("cards").replaceChildren();
  get("missing").textContent = get("count").textContent = "";
  get("status").textContent = message;
}

function filter(review) {
  get("issues").setAttribute("aria-pressed", String(review));
  get("all").setAttribute("aria-pressed", String(!review));
  for (const card of get("cards").children) card.hidden = review && !card.querySelector(".alert");
}

function render(report) {
  const cards = get("cards");
  get("missing").textContent = report.sections.filter(s => s.label === "Unavailable").length;
  get("count").textContent = report.sections.reduce((n,s) => n + s.alerts.length, 0);
  for (const section of report.sections) {
    const card = document.createElement("article");
    card.append(node("h2", section.name), node("p", section.label));
    const list = document.createElement("dl");
    for (const [key, value] of section.rows) {
      const row = document.createElement("div");
      row.append(node("dt", key), node("dd", value));
      list.append(row);
    }
    card.append(list);
    for (const warning of section.alerts) {
      const alert = node("p", warning);
      alert.className = "alert";
      card.append(alert);
    }
    cards.append(card);
  }
  filter(get("issues").getAttribute("aria-pressed") === "true");
  get("status").textContent = "Checked " + new Date(report.checked).toUTCString();
  get("workspace").hidden = false;
}

async function api(path, body) {
  const request = {cache:"no-store", credentials:"same-origin"};
  if (body) Object.assign(request, {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(body)});
  const response = await fetch("/api/" + path, request);
  if (!response.ok) throw new Error(String(response.status));
  return response.json();
}

async function refresh(code) {
  const ticket = ++epoch;
  clear("Reading local evidence…");
  get("refresh").disabled = true;
  try {
    if (code) await api("sign-in", {code});
    const data = await api("report");
    if (ticket !== epoch) return;
    render(data);
    get("logout").hidden = get("refresh").hidden = false;
  } catch (error) {
    if (ticket !== epoch) return;
    const denied = ["401","403"].includes(error.message);
    clear(denied ? "Open the private operator link to sign in." : "Checks unavailable. Try refreshing.");
    get("logout").hidden = get("refresh").hidden = denied;
  } finally {
    if (ticket === epoch) get("refresh").disabled = false;
  }
}

get("logout").onclick = async () => {
  epoch++;
  clear("Signing out…");
  get("refresh").hidden = true;
  try {
    await api("sign-out", {});
    get("logout").hidden = true;
    clear("Signed out.");
  } catch {
    clear("Sign-out failed. Retry or stop the local server.");
  }
};
get("all").onclick = () => filter(false);
get("issues").onclick = () => filter(true);
get("refresh").onclick = () => refresh();
const code = new URLSearchParams(location.hash.slice(1)).get("code");
history.replaceState(null, "", "/");
refresh(code);
