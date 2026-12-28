// The frame around the pages: the key, the top bar, moving between pages and polling.
import { ApiError, call, live, on, refresh, setKey, tell, toast } from "./core.js";
import * as start from "./pages/start.js";
import * as home from "./pages/home.js";
import * as lab from "./pages/lab.js";
import * as sims from "./pages/sims.js";
import * as network from "./pages/network.js";

// Each page exports mount(root), called once, and may export show(argument) and hide().
const PAGES = { start, home, lab, sims, network };
const TITLES = { start: "Start", home: "Home", lab: "Run your agent", sims: "Simulations", network: "The network" };
const POLL_MS = 1000;
const byId = (id) => document.getElementById(id);
let current = "";
let started = false;

// ---------- Key ----------

function open() {
  const fromUrl = new URLSearchParams(location.hash.slice(1)).get("key");
  if (fromUrl) history.replaceState(null, "", location.pathname + "#start");
  const key = fromUrl || sessionStorage.getItem("operatorKey");
  if (key) logIn(key); else askForKey("");
}

function logIn(key) {
  if (!/^[\x21-\x7e]+$/.test(key)) return askForKey("That key was refused.");
  setKey(key);
  sessionStorage.setItem("operatorKey", key);
  byId("login").hidden = true;
  if (!started) {
    started = true;
    for (const [name, page] of Object.entries(PAGES)) page.mount(byId("page-" + name));
    addEventListener("hashchange", route);
  }
  route();
  poll();
}

function askForKey(message) {
  sessionStorage.removeItem("operatorKey");
  for (const name of Object.keys(PAGES)) byId("page-" + name).hidden = true;
  current = "";
  byId("bar").hidden = byId("banner").hidden = true;
  byId("login").hidden = false;
  byId("login-error").textContent = message;
}

// ---------- Pages: #lab, or #sims/bad-work with an argument ----------

function route() {
  const [wanted, ...rest] = location.hash.slice(1).split("/");
  const name = PAGES[wanted] ? wanted : "start";
  if (name !== current) {
    if (current) PAGES[current].hide?.();
    current = name;
    for (const other of Object.keys(PAGES)) byId("page-" + other).hidden = other !== name;
    for (const link of document.querySelectorAll("#bar nav a")) {
      if (link.hash === "#" + name) link.setAttribute("aria-current", "page"); else link.removeAttribute("aria-current");
    }
    byId("bar").hidden = name === "start";  // the title screen stands alone
    byId("view").hidden = name !== "lab";
    drawBar();
    document.title = `${TITLES[name]} | InContext`;
    scrollTo(0, 0);
  }
  PAGES[name].show?.(decodeURIComponent(rest.join("/")));
}

// ---------- Polling ----------

async function poll() {
  let wait = POLL_MS;
  try {
    if (await refresh()) wait = 0;
    live.offline = false;
  } catch (error) {
    if (!(error instanceof ApiError)) throw error;
    if (error.status === 401 || error.status === 403) return askForKey("That key was refused.");
    live.offline = true;
  }
  drawBar();
  setTimeout(poll, wait);
}

function drawBar() {
  const stopped = Boolean(live.network?.stopped);
  byId("stop").textContent = stopped ? "Start again" : "Stop everything";
  byId("stop").classList.toggle("stopped", stopped);
  byId("recorded").hidden = !live.network?.replay || current !== "sims";  // the other pages label each run themselves
  byId("banner").hidden = !live.offline && !stopped;
  byId("banner").textContent = live.offline ? "Cannot reach the server. Trying again every second."
    : "Everything is stopped. Every call from an agent is refused until you start again.";
}

byId("stop").addEventListener("click", async () => {
  const stopped = Boolean(live.network?.stopped);
  try {
    await call(stopped ? "/start" : "/stop", { reason: "pressed on the website" });
    live.network.stopped = !stopped;
    drawBar();
  } catch (error) {
    toast(`That did not work: ${error.message}`);
  }
});

byId("view").addEventListener("click", (event) => {
  const view = event.target.dataset.view;
  if (!view || view === live.view) return;
  live.view = view;
  tell("view");
});
on("view", () => {
  for (const button of byId("view").children) button.setAttribute("aria-pressed", String(button.dataset.view === live.view));
});

byId("login").addEventListener("submit", (event) => {
  event.preventDefault();
  logIn(byId("login-key").value.trim());
});

open();
