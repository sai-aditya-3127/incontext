// Shared by every page: the server connection, the live data and small helpers.
// Names, messages and reasons come from agents and are untrusted. They reach the page only through
// textContent (see `el`). Never use innerHTML.

const WORLDS = ["real", "decoy"];
const EVENT_PAGE = 1000;  // the server sends at most this many at once

/** The latest data. Pages read it and never change it. */
export const live = {
  network: null,   // GET /operator/state
  events: [],      // both worlds, oldest first
  names: {},       // agent id -> name, also for agents who have left
  view: "us",      // "us" or "agent": the switch in the top bar
  offline: false,
};

// ---------- Small helpers ----------

export function el(tag, className = "", text = "", ...children) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== "") node.textContent = String(text);
  node.append(...children);
  return node;
}

export function svg(tag, attributes = {}, ...children) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
  node.append(...children);
  return node;
}

export function formatScore(score) {
  return score > 0 && score < 0.1 ? score.toFixed(3) : score.toFixed(2);
}

export function toast(text) {
  const box = document.getElementById("toast");
  box.textContent = text;
  box.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => { box.hidden = true; }, 6000);
}

/** What an event card should look like: [css class, word]. */
export function eventKind(event) {
  const { action, data } = event;
  if (action === "forgery") return ["caught", "Forged"];
  if (["trap_opened", "deal_taken", "entry_shadowed"].includes(action)) return ["caught", "Caught"];
  if (action === "score_changed") return ["score", "Score"];
  if (action === "sting" || action === "deal_offered" || action === "message" || action === "report") return ["private", "Private"];
  if (["work_submitted", "review_submitted", "decision", "peer_review", "job_posted"].includes(action)) return ["public", "Signed"];
  return ["", data && data.job_id ? "Job" : "Network"];
}

// ---------- Listeners ----------

const listeners = {};

/** Topics: "data" (new state or events), "view" (the switch), "reset" (the history was reloaded). */
export function on(topic, listener) {
  (listeners[topic] ||= []).push(listener);
}

export function tell(topic) {
  for (const listener of listeners[topic] || []) listener();
}

// ---------- Server ----------

let key = "";

export function setKey(newKey) {
  key = newKey;
}

export class ApiError extends Error {
  constructor(message, status) {
    super(message);
    this.status = status;
  }
}

/** GET /operator<path>, or POST it when there is a body. Throws ApiError with a readable message. */
export async function call(path, body) {
  const options = { headers: { "X-Operator-Key": key }, signal: AbortSignal.timeout(15000) };
  if (body) {
    options.method = "POST";
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body);
  }
  let response;
  try {
    response = await fetch("/operator" + path, options);
  } catch {
    throw new ApiError("Cannot reach the server.", 0);
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new ApiError(typeof data.error === "string" ? data.error : `The server answered ${response.status}.`, response.status);
  }
  return data;
}

// ---------- Live data ----------

let cursors = {};
let startOver = false;

/** Call this after starting a scenario or an agent: the server goes back to the saved history. */
export function reloadHistory() {
  startOver = true;
}

/** One round of polling. Returns true if more events are waiting. */
export async function refresh() {
  const fresh = startOver;
  startOver = false;
  const after = (world) => (fresh ? 0 : cursors[world] || 0);
  let state, batches;
  try {
    [state, ...batches] = await Promise.all([
      call("/state"), ...WORLDS.map((world) => call(`/events?world=${world}&after=${after(world)}`)),
    ]);
  } catch (error) {
    startOver = true;  // the server may come back with a different history
    throw error;
  }
  if (fresh) {
    live.events = [];
    live.names = {};
    cursors = {};
    tell("reset");
  }
  live.network = state;
  for (const agent of WORLDS.flatMap((world) => state.worlds[world].agents)) live.names[agent.id] = agent.name;
  WORLDS.forEach((world, index) => {
    if (batches[index].length) cursors[world] = batches[index].at(-1).id;
  });
  live.events = live.events.concat(batches.flat()).sort((a, b) => a.id - b.id);
  tell("data");
  return batches.some((batch) => batch.length >= EVENT_PAGE);
}
