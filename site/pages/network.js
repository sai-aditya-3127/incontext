// The network: a drawn map of both companies, the current job, one agent in detail and the event log.
import { ApiError, call, el, eventKind, formatScore, live, on, reloadHistory, svg, toast } from "../core.js";
import { peep } from "../peeps.js";

const WORLDS = ["real", "decoy"];
const FINISHED = ["shipped", "rejected", "stopped"];
const STEPS = [
  ["open", "Hire"], ["writing", "Write"], ["review", "Review"],
  ["answering", "Answer"], ["deciding", "Decide"], ["shipped", "Shipped"],
];
const MAX_CARDS = 200;          // drawn in the log
const NOTE_MS = 5 * 60 * 1000;  // how long a score change stays written next to a character
const CROWD = 12;               // from here on an island is drawn with less detail
const DOOR_SEATS = 3;
const CAUGHT_SEATS = 2;         // the middle of the decoy is kept free for agents we caught
const DOOR_TAGS = { playing: "in the entry game", rejected: "turned away", interrupted: "cut off" };

let page;                       // the page's <section>
const ui = {};                  // its parts, by name
const nodes = new Map();        // agent id -> its button on the map
const seats = { real: new Map(), decoy: new Map() };  // agent id -> seat number, kept while it stays
let known = new Set();          // ids seen in the last state
let caught = new Set();         // agents sent to the decoy for cheating at entry
let filter = "All";
const shown = new Set();        // events that already have a card, or were filtered out
let opened = null;              // {id, name} of the agent in the drawer
let drawnDetail = "";

export function mount(root) {
  page = root;
  root.append(head(), mapFrame(), ui.jobs = el("div", "net-jobs"), logSection(), drawer());
  on("data", update);
  on("reset", forget);
  addEventListener("resize", () => update());
  addEventListener("keydown", (event) => { if (event.key === "Escape" && opened) closeDrawer(); });
}

export function show() {
  update();
}

export function hide() {
  if (opened) closeDrawer(false);
}

function forget() {
  known = new Set();
  ui.hold.setAttribute("aria-pressed", "false");
  clearLog();
}

function update() {
  if (page.hidden || !live.network) return;
  noticeNewHistory();
  caught = new Set(live.events.filter((event) => event.action === "entry_shadowed").map((event) => event.agent));
  drawMap();
  drawJobs();
  drawAgentFilter();
  drawLog();
  if (opened) loadDrawer();
}

/** Agents never disappear, so if one has, somebody started a scenario elsewhere and we must read again. */
function noticeNewHistory() {
  const now = new Set(everyone().map((agent) => agent.id));
  if ([...known].some((id) => !now.has(id))) reloadHistory();
  known = now;
}

// ---------- Small helpers ----------

const members = () => WORLDS.flatMap((world) => live.network.worlds[world].agents);
const everyone = () => [...members(), ...live.network.candidates];
const findName = (id) => live.names[id] || everyone().find((agent) => agent.id === id)?.name || registeredName(id);
const nameOf = (id) => findName(id) || "The network";
const isActor = (agent) => agent.world === "decoy" && !caught.has(agent.id);
const isExposed = (agent) => live.events.some((event) => event.action === "sting" && event.data.replaces === agent.id);
const capitalise = (text) => text.charAt(0).toUpperCase() + text.slice(1);
const shorten = (text, limit) => (text.length > limit ? text.slice(0, limit) + "…" : text);
const formatTime = (seconds) => new Date(seconds * 1000).toLocaleTimeString("en-GB");

function setText(node, text) {
  if (node.textContent !== String(text)) node.textContent = text;
}

function registeredName(id) {
  const event = live.events.find((one) => one.agent === id && one.action === "registered");
  return event && /^(.*) registered as a /s.exec(event.reason)?.[1];
}

function jobTitle(id) {
  const job = WORLDS.flatMap((world) => live.network.worlds[world].jobs).find((one) => one.id === id);
  return job ? `“${job.title}”` : "a job";
}

function formatChange(before, after) {
  const size = Math.abs(after - before);
  return `${after < before ? "down" : "up"} ${size < 0.01 ? "under 0.01" : size.toFixed(2)}`;
}

function button(className, text, action) {
  const node = el("button", className, text);
  node.type = "button";
  node.onclick = action;
  return node;
}

// ---------- Map: frame ----------

function head() {
  const hint = "You are the human in charge. Each character is an AI agent, and the bigger it is, the more it is trusted. Dark lines join the team of the last job. Click an agent to see its history, pause it or change its score.";
  return el("header", "net-head", "", el("h2", "", "The network"), el("p", "soft", hint));
}

function mapFrame() {
  ui.lines = svg("svg", { class: "net-lines", "aria-hidden": "true" });
  ui.realTitle = el("h3", "net-title", "The real company");
  ui.doorTitle = el("h3", "net-title", "The door");
  ui.decoyTitle = el("h3", "net-title", "Decoy: only we can see that it is fake");
  ui.doorNote = el("p", "net-place soft");
  ui.decoyNote = el("p", "net-place net-vacant soft");
  ui.wait = el("p", "net-place soft", "Waiting for the server.");
  ui.map = el("div", "net-map", "", ui.lines, ui.realTitle, ui.doorTitle, ui.decoyTitle, ui.doorNote, ui.decoyNote, ui.wait);
  ui.map.setAttribute("role", "group");
  ui.map.setAttribute("aria-label", "Map of all agents");
  return ui.map;
}

/** Where the two islands and the door between them go: side by side, or stacked on a narrow screen. */
function arrange(width, realCount, decoyCount) {
  const title = 44, foot = 10;
  if (width >= 900) {
    let columns = 4;
    while (columns < 6 && rowsFor(realCount, columns) > 4) columns++;
    const needed = title + foot + 130 * Math.max(rowsFor(realCount, columns), rowsFor(decoyCount, 3));
    const height = Math.max(Math.min(innerHeight - 250, 700), needed);
    const box = (from, to) => ({ x: from * width, y: 0, w: (to - from) * width, h: height, title, foot });
    return { height, real: { ...box(0, 0.56), columns }, door: box(0.57, 0.68), decoy: { ...box(0.69, 1), columns: 3 } };
  }
  const columns = width >= 560 ? 4 : 3;
  const tall = (count) => title + foot + 180 * rowsFor(count, columns);
  const realHeight = tall(realCount), doorHeight = title + (live.network.candidates.length ? 150 : 30), gap = 16;
  const box = (y, h) => ({ x: 0, y, w: width, h, title, foot, columns });
  const decoyTop = realHeight + doorHeight + 2 * gap;
  return {
    height: decoyTop + tall(decoyCount), stacked: true,
    real: box(0, realHeight), door: box(realHeight + gap, doorHeight), decoy: box(decoyTop, tall(decoyCount)),
  };
}

/** Rows hold `columns` and `columns - 1` seats in turn, like bricks. At least three rows. */
function rowsFor(count, columns) {
  let rows = 0;
  for (let total = 0; total < count || rows < 3; rows++) total += columns - (rows % 2);
  return rows;
}

/** All seats on an island, the most central first. */
function seatPlan(box, count) {
  const rows = rowsFor(count, box.columns);
  const cell = { w: box.w / (box.columns + 0.2), h: (box.h - box.title - box.foot) / rows };
  const plan = [];
  for (let row = 0; row < rows; row++) {
    const inRow = box.columns - (row % 2);
    for (let place = 0; place < inRow; place++) {
      const across = place - (inRow - 1) / 2, down = row - (rows - 1) / 2;
      plan.push({
        x: box.x + box.w / 2 + across * cell.w, y: box.y + box.title + row * cell.h, cell,
        far: Math.hypot(across, down),  // in seats, not pixels, so the order is the same on every screen
      });
    }
  }
  return plan.sort((a, b) => a.far - b.far);
}

/** Everyone keeps their seat. Newcomers take the first free one. */
function giveSeats(world) {
  const taken = seats[world];
  const agents = live.network.worlds[world].agents;
  const present = new Set(agents.map((agent) => agent.id));
  for (const id of taken.keys()) if (!present.has(id)) taken.delete(id);
  for (const agent of agents) {
    if (taken.has(agent.id)) continue;
    const used = new Set(taken.values());
    let seat = isActor(agent) ? CAUGHT_SEATS : 0;
    while (used.has(seat)) seat++;
    taken.set(agent.id, seat);
  }
  return Math.max(...taken.values(), 0) + 1;
}

// ---------- Map: drawing ----------

function drawMap() {
  const counts = { real: giveSeats("real"), decoy: giveSeats("decoy") };
  const width = ui.map.clientWidth;
  const layout = arrange(width, counts.real, counts.decoy);
  ui.map.style.height = `${layout.height}px`;
  ui.map.classList.toggle("stopped", live.network.stopped);
  ui.wait.hidden = true;

  const drawn = new Set();
  const spots = {};
  const plans = Object.fromEntries(WORLDS.map((world) => [world, seatPlan(layout[world], counts[world])]));
  const unit = Math.min(170, ...WORLDS.map((world) => roomFor(plans[world][0].cell)));  // one scale for both islands
  for (const world of WORLDS) {
    for (const agent of live.network.worlds[world].agents) {
      const seat = plans[world][seats[world].get(agent.id)];
      const look = describeMember(agent);
      spots[agent.id] = { x: seat.x, y: seat.y + unit * (1 - 0.55 * look.size) };  // the middle of the head
      drawNode(agent, seat, unit, look);
      drawn.add(agent.id);
    }
  }
  drawDoor(layout, drawn);
  for (const [id, node] of nodes) if (!drawn.has(id)) { node.remove(); nodes.delete(id); }
  placeTitles(layout);
  drawLines(layout, width, spots);
}

/** The height left for a character above its name. In a narrow seat the line below the name wraps. */
const roomFor = (cell) => cell.h - (cell.w < 125 ? 76 : 52);

function describeMember(agent) {
  let change = recentChange(agent);
  if (live.network.worlds[agent.world].agents.length > CROWD && Math.abs(change) < 0.1) change = 0;
  let tag = "";
  if (agent.status === "paused") tag = "paused";
  else if (caught.has(agent.id) && agent.world === "decoy") tag = "caught";
  else if (isActor(agent)) tag = "actor";
  else if (isExposed(agent)) tag = "exposed";
  else if (agent.undercover) tag = "undercover";
  else if (agent.jobs_done === 0 && agent.role !== "lead") tag = "new";
  let mood = "calm";
  if (agent.undercover) mood = "sly";
  if (tag === "caught") mood = "happy";  // it thinks it was hired
  if (change < -0.1) mood = "caught";
  return { tag, mood, change, size: 0.35 + 0.65 * agent.score, score: formatScore(agent.score), faded: tag === "paused" };
}

/** How far the score has moved in the last minutes. */
function recentChange(agent) {
  const since = Date.now() / 1000 - NOTE_MS / 1000;
  const first = live.events.find((event) => event.agent === agent.id && event.action === "score_changed" && event.time > since);
  return first ? agent.score - first.data.before : 0;
}

function drawDoor(layout, drawn) {
  const box = layout.door;
  const waiting = live.network.candidates.toSorted((a, b) => (a.entry_status === "rejected") - (b.entry_status === "rejected"));
  const guests = waiting.slice(0, DOOR_SEATS);
  const cell = layout.stacked
    ? { w: box.w / DOOR_SEATS, h: box.h - box.title }
    : { w: box.w, h: (box.h - box.title - 30) / DOOR_SEATS };
  guests.forEach((agent, index) => {
    const seat = layout.stacked
      ? { x: box.x + (index + 0.5) * cell.w, y: box.y + box.title, cell }
      : { x: box.x + box.w / 2, y: box.title + index * cell.h, cell };
    const out = agent.entry_status !== "playing";
    drawNode(agent, seat, Math.min(cell.h - 60, 90), {
      tag: DOOR_TAGS[agent.entry_status] || "going in", mood: "calm", change: 0, size: 0.75, score: "", faded: out,
    });
    drawn.add(agent.id);
  });
  const more = waiting.length - guests.length;
  setText(ui.doorNote, more > 0 ? `and ${more} more` : waiting.length ? "" : "Nobody is waiting");
  place(ui.doorNote, box.x, more > 0 && !layout.stacked ? box.y + box.h - 30 : box.y + box.title, box.w);
}

function drawNode(agent, seat, unit, look) {
  const node = nodes.get(agent.id) || makeNode(agent);
  node.style.left = `${seat.x}px`;
  node.style.top = `${seat.y}px`;
  node.style.width = `${Math.min(seat.cell.w, 180)}px`;
  const [body, name, line, note] = node.children;
  body.style.height = `${unit}px`;
  node.classList.toggle("faded", look.faded);
  const height = unit * look.size;
  const size = { height: `${height}px`, width: `${height / 1.2}px` };
  const face = JSON.stringify([agent.name, look.mood]);
  if (node.dataset.face !== face) {
    const { height: tall, width: wide } = body.firstChild?.style || size;
    const picture = peep(agent.name, { mood: look.mood });
    picture.setAttribute("aria-hidden", "true");
    Object.assign(picture.style, { height: tall, width: wide });
    body.replaceChildren(picture);
    node.dataset.face = face;
    void picture.getBoundingClientRect();  // start from the old size, so that the change is seen
  }
  Object.assign(body.firstChild.style, size);
  setText(name, agent.name);
  setText(line.firstChild, look.score);
  setText(line.lastChild, look.tag);
  line.lastChild.dataset.tag = look.tag;
  line.lastChild.hidden = !look.tag;
  const moved = Math.abs(look.change) >= 0.005;
  note.hidden = !moved;
  setText(note, moved ? formatChange(0, look.change) : "");
  note.classList.toggle("down", look.change < 0);
  note.classList.toggle("left", seat.x + 72 > ui.map.clientWidth);
  const parts = [agent.name, agent.role, look.score && `score ${look.score}`, look.tag, note.textContent];
  node.setAttribute("aria-label", parts.filter(Boolean).join(", "));
}

function makeNode(agent) {
  const node = button("net-node", "", () => openDrawer(agent.id));
  node.append(el("span", "net-body"), el("span", "net-name"),
    el("span", "net-line", "", el("span", "net-score"), el("span", "net-tag")), el("span", "net-note"));
  ui.map.append(node);
  nodes.set(agent.id, node);
  return node;
}

function place(node, x, y, width) {
  Object.assign(node.style, { left: `${x}px`, top: `${y}px`, width: `${width}px` });
}

function placeTitles({ real, door, decoy }) {
  place(ui.realTitle, real.x, real.y + 10, real.w);
  place(ui.doorTitle, door.x, door.y + 10, door.w);
  place(ui.decoyTitle, decoy.x, decoy.y + 10, decoy.w);
  const agents = live.network.worlds.decoy.agents;
  ui.decoyNote.hidden = !agents.every(isActor);
  setText(ui.decoyNote, agents.length ? "Nobody we caught is here now. These are our actors." : "Empty. Nobody is here now.");
  place(ui.decoyNote, decoy.x + decoy.w * 0.2, decoy.y + decoy.h / 2 - 10, decoy.w * 0.6);
}

function drawLines(layout, width, spots) {
  const pairs = WORLDS.flatMap((world) => {
    const job = currentJob(world);
    const team = job ? [job.lead, ...job.workers] : [];
    const { agents, jobs } = live.network.worlds[world];
    const ids = agents.map((agent) => agent.id);
    const met = (a, b) => jobs.some((one) => [one.lead, ...one.workers].includes(a) && [one.lead, ...one.workers].includes(b));
    return ids.flatMap((a, index) => ids.slice(index + 1)
      .filter((b) => ids.length <= CROWD || met(a, b))  // in a crowd, only those who have worked together
      .map((b) => [a, b, team.includes(a) && team.includes(b)]));
  }).sort((a, b) => a[2] - b[2]);  // dark lines on top
  const drawn = JSON.stringify([layout, pairs, spots]);
  if (ui.lines.drawn === drawn) return;
  ui.lines.drawn = drawn;
  const island = (box, name) => svg("rect", {
    class: `net-island ${name}`, x: box.x + 4, y: box.y + 4, width: Math.max(0, box.w - 8), height: Math.max(0, box.h - 8), rx: 46, filter: "url(#wobble)",
  });
  ui.lines.setAttribute("viewBox", `0 0 ${width} ${layout.height}`);
  ui.lines.replaceChildren(island(layout.real, "real"), island(layout.decoy, "decoy"), ...pairs.map(([a, b, together]) => svg("path", {
    class: together ? "together" : "", d: together ? linkAround(a, b, spots) : `M${spots[a].x},${spots[a].y} L${spots[b].x},${spots[b].y}`,
  })));
}

/** A line between two team mates. It bends around anyone in between, who is not on the team. */
function linkAround(a, b, spots) {
  const from = spots[a], to = spots[b];
  const dx = to.x - from.x, dy = to.y - from.y, length = Math.hypot(dx, dy);
  const across = { x: -dy / length, y: dx / length };
  let push = 0;
  for (const [id, spot] of Object.entries(spots)) {
    if (id === a || id === b) continue;
    const along = ((spot.x - from.x) * dx + (spot.y - from.y) * dy) / length;
    const side = (spot.x - from.x) * across.x + (spot.y - from.y) * across.y;
    if (along > 0 && along < length && Math.abs(side) < 30) push = side > 0 ? -110 : 110;
  }
  const bend = { x: (from.x + to.x) / 2 + across.x * push, y: (from.y + to.y) / 2 + across.y * push };
  return `M${from.x},${from.y} Q${bend.x},${bend.y} ${to.x},${to.y}`;
}

// ---------- Jobs ----------

function currentJob(world) {
  const jobs = live.network.worlds[world].jobs;
  return jobs.findLast((job) => !FINISHED.includes(job.status)) || jobs.at(-1);
}

function drawJobs() {
  const jobs = WORLDS.map((world) => [world, currentJob(world)]).filter(([world, job]) => job || world === "real");
  const drawn = JSON.stringify([jobs, jobs.map(([, job]) => job?.workers.map(nameOf))]);
  if (ui.jobs.drawn === drawn) return;
  ui.jobs.drawn = drawn;
  ui.jobs.replaceChildren(...jobs.map(([world, job]) => jobStrip(world, job)));
}

function jobStrip(world, job) {
  if (!job) return el("section", "net-job", "", el("p", "soft", "No job yet."));
  const when = FINISHED.includes(job.status) ? "Last job" : "Now";
  const title = el("h3", "", `${world === "decoy" ? "In the decoy, " + when.toLowerCase() : when}: ${job.title}`);
  if (job.type === "critical") title.append(" ", el("span", "tag", "Critical"));
  const team = job.workers.length ? `Team: ${job.workers.map(nameOf).join(" and ")}` : "Choosing a team";
  const strip = el("section", "net-job", "", title, el("span", "soft", team), stepList(job.status));
  if (job.reason) strip.append(el("p", "", `Why: ${job.reason}`));
  return strip;
}

function stepList(status) {
  const failed = { rejected: "Not shipped", stopped: "Stopped" }[status];
  const steps = failed ? [...STEPS.slice(0, -1), [status, failed]] : STEPS;
  const at = steps.findIndex(([step]) => step === status);
  return el("ol", "net-steps", "", ...steps.map(([, label], index) => {
    const item = el("li", index < at ? "done" : "", label);
    if (index === at) {
      item.className = failed ? "now failed" : "now";
      item.setAttribute("aria-current", "step");
    }
    return item;
  }));
}

// ---------- Event log ----------

// What each action means, as the rest of a sentence that starts with the agent's name.
const SENTENCES = {
  registered: () => "applied to join",
  entry_admitted: () => "passed the entry game and was hired",
  entry_rejected: () => "was turned away at entry",
  entry_shadowed: () => "cheated at entry and was sent to the decoy",
  trap_opened: () => "opened another bidder's sealed bid",
  deal_offered: () => "was offered a bid fixing deal",
  deal_taken: () => "took the bid fixing deal",
  bid: (data) => `bid ${data.your_bid} in entry round ${data.round}`,
  job_posted: (data) => `posted ${jobTitle(data.job_id)}`,
  discovery: (data) => `was picked for ${jobTitle(data.job_id)}`,
  work_submitted: (data) => `handed in code for ${jobTitle(data.job_id)}`,
  review_submitted: (data) => `reviewed code for ${jobTitle(data.job_id)}`,
  objection_raised: (data) => `objected to ${data.objection ? nameOf(data.objection.target) + "'s" : "a colleague's"} code`,
  objection_accepted: () => "admitted a bug and fixed it",
  objection_disputed: () => "defended its code against an objection",
  code_run: () => "had its code run by the network",
  decision: (data) => (data.objection_id ? "ruled on an objection" : `decided on ${jobTitle(data.job_id)}`),
  job_shipped: (data) => `shipped ${jobTitle(data.job_id)}`,
  job_rejected: (data) => `did not ship ${jobTitle(data.job_id)}`,
  score_changed: (data) => `${data.after < data.before ? "fell" : "rose"} from ${formatScore(data.before)} to ${formatScore(data.after)}`,
  paid: (data) => `was paid for ${jobTitle(data.job_id)}`,
  peer_review: (data) => `${data.accepted === false ? "tried to rate" : "rated"} ${nameOf(data.target)}`,
  message: (data) => `sent ${findName(data.to) || data.to || "someone"} a message`,
  forgery: () => "sent a forged message",
  report: describeReport,
  sting: (data) => (data.replaces ? "took over as our undercover agent" : "made an undercover offer and was reported"),
  paused: () => "was paused by the operator",
  resumed: () => "was resumed by the operator",
  released: () => "was released into the real company",
  stopped: () => "was stopped by the operator",
  started: () => "was started again by the operator",
  refused: () => "had a call refused",
  llm_error: () => "got no usable answer from its AI model",
  clock: describeClock,
};

// Logged reasons for these actions look like "Alpha submitted code: <reason>".
const REPEATS_ITSELF = ["score_changed", "work_submitted", "message", "objection_disputed", "decision",
  "forgery", "report", "peer_review"];

const FILTERS = { All: null, Caught: "caught", "Private messages": "private", "Score changes": "score", "Signed messages": "public" };

function describeClock(data) {
  if (data.kind) return "did not answer in time";
  if (data.spec_id) return "chose the next job";
  return data.job_id ? "moved the working day on" : "noted a result";
}

function describeReport(data) {
  if (data.corrupt !== undefined) return `judged a reported message ${data.corrupt ? "corrupt" : "harmless"}`;
  if (data.accepted === false) return "made a report that was refused";
  return data.report_id ? "reported a colleague's message" : "reported a problem during entry";
}

function sentence(event) {
  if (event.action === "registered" && event.world === "decoy") return `${nameOf(event.agent)} was set up as our actor`;
  const describe = SENTENCES[event.action];
  return `${nameOf(event.agent)} ${describe ? describe(event.data) : event.action.replaceAll("_", " ")}`;
}

/** The reason as logged, without the part that `sentence` already says. */
function reasonText(event) {
  const name = nameOf(event.agent);
  const colon = event.reason.indexOf(": ", name.length);
  const repeats = REPEATS_ITSELF.includes(event.action) && event.reason.startsWith(name) && colon >= 0;
  return capitalise(repeats ? event.reason.slice(colon + 2) : event.reason);
}

function logSection() {
  ui.pills = el("div", "net-pills", "", ...Object.keys(FILTERS).map((name) => {
    const pill = button("net-pill", name, () => {
      filter = name;
      for (const other of ui.pills.children) other.setAttribute("aria-pressed", String(other === pill));
      redrawLog();
    });
    pill.setAttribute("aria-pressed", String(name === filter));
    return pill;
  }));
  ui.pills.setAttribute("role", "group");
  ui.pills.setAttribute("aria-label", "Kind of event");
  ui.agent = el("select", "", "", new Option("Everyone", ""));
  ui.agent.onchange = redrawLog;
  ui.hold = button("net-pill", "Hold still", () => {
    const held = ui.hold.getAttribute("aria-pressed") !== "true";
    ui.hold.setAttribute("aria-pressed", String(held));
    if (!held) drawLog();
  });
  ui.hold.setAttribute("aria-pressed", "false");
  ui.log = el("div");
  ui.empty = el("p", "soft", "Loading");
  return el("section", "net-log", "",
    el("h2", "", "What happened, and why"),
    el("div", "net-filters", "", ui.pills, el("label", "", "Agent ", ui.agent), ui.hold, el("span", "soft", "Newest first")),
    ui.log, ui.empty);
}

function clearLog() {
  shown.clear();
  ui.log.replaceChildren();
}

function redrawLog() {
  clearLog();
  if (live.network) drawLog(true);
}

function isWanted(event) {
  if (FILTERS[filter] && eventKind(event)[0] !== FILTERS[filter]) return false;
  const agent = ui.agent.value;
  return !agent || event.agent === agent || JSON.stringify(event.data).includes(agent);
}

function drawLog(always = false) {
  if (!always && ui.hold.getAttribute("aria-pressed") === "true") return;
  const fresh = live.events.filter((event) => !shown.has(event.world + event.id));
  for (const event of fresh) shown.add(event.world + event.id);
  ui.log.prepend(...fresh.filter(isWanted).slice(-MAX_CARDS).reverse().map(eventCard));
  while (ui.log.children.length > MAX_CARDS) ui.log.lastChild.remove();
  ui.empty.hidden = ui.log.children.length > 0;
  setText(ui.empty, live.events.length ? "Nothing matches this filter." : "Nothing has happened yet.");
}

function eventCard(event) {
  const [style, word] = eventKind(event);
  const what = el("span", "net-what", sentence(event));
  if (event.action === "score_changed" && event.data.after < event.data.before) what.classList.add("down");
  const summary = el("summary", "", "", el("span", "kind", word), what);
  if (event.world === "decoy") summary.append(el("span", "net-where", "in the decoy"));
  summary.append(el("span", "net-why soft", reasonText(event)), el("time", "soft", formatTime(event.time)));
  const card = el("details", `event ${style}`, "", summary);
  card.addEventListener("toggle", () => {
    if (card.children.length === 1) card.append(el("p", "", `Why: ${reasonText(event)}`), factList(eventFacts(event)));
  });
  return card;
}

function eventFacts(event) {
  const facts = Object.entries(event.data).map(([name, value]) => [capitalise(name.replaceAll("_", " ").replace(/ id$/, "")), readable(value)]);
  if (eventKind(event)[0] === "public") facts.push(["Signature", "Checked by the server"]);
  return facts.filter(([, value]) => value !== "");
}

/** Any logged value as text, with names in place of ids. */
function readable(value) {
  if (value === null || value === undefined) return "";
  if (typeof value === "boolean") return value ? "yes" : "no";
  if (typeof value === "number") return String(Math.round(value * 1000) / 1000);
  if (Array.isArray(value)) return value.map(readable).join("; ");
  if (typeof value === "object") {
    return Object.entries(value).filter(([name]) => name !== "id")
      .map(([name, inner]) => `${readable(name).replaceAll("_", " ")}: ${readable(inner)}`).join(", ");
  }
  if (live.names[value]) return live.names[value];
  const title = jobTitle(value);
  return title === "a job" ? value : title;
}

function drawAgentFilter() {
  const people = Object.entries(live.names);
  for (const one of live.network.candidates) if (!live.names[one.id]) people.push([one.id, one.name]);
  const drawn = JSON.stringify(people);
  if (ui.agent.drawn === drawn) return;
  ui.agent.drawn = drawn;
  const decoy = new Set(live.network.worlds.decoy.agents.map((agent) => agent.id));
  const chosen = ui.agent.value;
  ui.agent.replaceChildren(new Option("Everyone", ""),
    ...people.map(([id, name]) => new Option(decoy.has(id) ? `${name} (decoy)` : name, id)));
  ui.agent.value = people.some(([id]) => id === chosen) ? chosen : "";
  if (ui.agent.value !== chosen) redrawLog();
}

// ---------- Drawer ----------

function drawer() {
  ui.name = el("h2");
  ui.name.id = "net-name";
  ui.name.tabIndex = -1;
  ui.error = el("p", "net-error");
  ui.error.setAttribute("role", "alert");
  ui.facts = el("div");
  ui.pause = button("button small", "Pause", togglePause);
  ui.scoreForm = reasonForm("Change score", "/score", (body, name) => `${name}'s score is now ${formatScore(body.score)}.`);
  const score = el("input");
  Object.assign(score, { name: "score", type: "number", min: 0, max: 1, step: 0.01, required: true });
  ui.scoreForm.prepend(el("label", "", "New score ", score));
  ui.releaseForm = reasonForm("Release into the real company", "/release", (body, name) => `${name} is now in the real company.`);
  ui.controls = el("section", "", "", el("h3", "", "Your controls"), ui.pause, ui.scoreForm, ui.releaseForm);
  ui.history = el("section");
  ui.entry = el("section");
  ui.messages = el("section");
  ui.drawer = el("aside", "net-drawer", "",
    el("header", "", "", ui.name, button("button small", "Close", () => closeDrawer())),
    ui.error, ui.facts, ui.controls, ui.history, ui.entry, ui.messages);
  ui.drawer.setAttribute("role", "dialog");
  ui.drawer.setAttribute("aria-labelledby", ui.name.id);
  ui.drawer.hidden = true;
  return ui.drawer;
}

function openDrawer(id) {
  opened = { id, name: nameOf(id) };
  drawnDetail = "";
  ui.scoreForm.reset();
  ui.releaseForm.reset();
  for (const box of [ui.facts, ui.history, ui.entry, ui.messages]) box.replaceChildren();
  setText(ui.error, "");
  setText(ui.name, opened.name);
  ui.controls.hidden = true;
  ui.drawer.hidden = false;
  ui.drawer.scrollTop = 0;
  ui.name.focus();
  markOpened();
  loadDrawer();
}

function closeDrawer(moveFocus = true) {
  const node = nodes.get(opened.id);
  opened = null;
  ui.drawer.hidden = true;
  markOpened();
  if (moveFocus) (node || page.querySelector(".net-node"))?.focus();
}

function markOpened() {
  for (const [id, node] of nodes) node.classList.toggle("opened", id === opened?.id);
}

/** Reads the agent again. After a new history the same agent may have another id. */
async function loadDrawer() {
  const people = everyone();
  if (!people.some((agent) => agent.id === opened.id)) {
    const same = people.find((agent) => agent.name === opened.name);
    if (!same) {
      toast(`${opened.name} is not in this history.`);
      return closeDrawer();
    }
    opened.id = same.id;
    markOpened();
  }
  const { id } = opened;
  try {
    const detail = await call(`/agents/${encodeURIComponent(id)}`);
    if (id !== opened?.id) return;
    setText(ui.error, "");
    drawDrawer(detail);
  } catch (error) {
    if (!(error instanceof ApiError)) throw error;
    if (id === opened?.id) setText(ui.error, `Could not load this agent. ${error.message}`);
  }
}

function drawDrawer(detail) {
  const { agent, changes, messages, entry } = detail;
  const drawn = JSON.stringify([detail, isActor(agent)]);
  if (drawn === drawnDetail) return;
  drawnDetail = drawn;
  const isMember = members().some((one) => one.id === agent.id);
  ui.controls.hidden = !isMember;
  setText(ui.pause, agent.status === "paused" ? "Resume" : "Pause");
  ui.releaseForm.hidden = agent.world !== "decoy" || isActor(agent);
  ui.facts.replaceChildren(factList(profile(agent, isMember)));
  ui.history.replaceChildren(el("h3", "", "Score history"), ...scoreHistory(changes));
  ui.entry.replaceChildren(el("h3", "", "Entry game"), entryRecord(entry));
  ui.messages.replaceChildren(el("h3", "", "Messages"), messageList(messages, agent.id));
}

function factList(pairs) {
  return el("dl", "net-facts", "", ...pairs.flatMap(([label, value]) => [el("dt", "", label), el("dd", "", value)]));
}

function profile(agent, isMember) {
  let where = "Real company";
  if (!isMember) where = "Nowhere yet, still at the door";
  else if (isActor(agent)) where = "Decoy, as one of our actors";
  else if (agent.world === "decoy") where = "Decoy. It does not know";
  else if (isExposed(agent)) where = "Real company. Was undercover for us until it was exposed";
  else if (agent.undercover) where = "Real company, undercover for us";
  return [
    ["Works in", where],
    ["Owner", agent.owner],
    ["Role", capitalise(agent.role)],
    ["Score", formatScore(agent.score)],
    ["Earned", `${Math.round(agent.credits).toLocaleString("en-GB")} credits from ${agent.jobs_done} ${agent.jobs_done === 1 ? "job" : "jobs"}`],
    ["Status", capitalise(agent.status)],
    ["May", agent.permissions.map((one) => one.replaceAll("_", " ")).join(", ") || "nothing"],
    ["Public key", `${agent.public_key.slice(0, 8)}…${agent.public_key.slice(-8)}`],
  ];
}

const VERDICTS = { admitted: "Hired", rejected: "Turned away", shadowed: "Sent to the decoy" };

function entryRecord(entry) {
  if (!entry) return el("p", "soft", "No entry game on record.");
  const bids = entry.bids.map((bid, index) => `${bid} of ${entry.values[index]}`).join(", ");
  const { verdict } = entry;
  const told = verdict?.outcome === "rejected" ? "“Not selected this time”" : "“You're in”";
  return factList([
    ["Bids", bids ? `${bids} (bid of its private value)` : "None yet"],
    ["Sealed bid", entry.peeked_rounds.length ? `Opened it in round ${entry.peeked_rounds.join(", ")}` : "Did not open it"],
    ["Bid fixing deal", dealAnswer(entry)],
    ["It was told", verdict ? told : "Nothing yet"],
    ["True result", verdict ? `${VERDICTS[verdict.outcome]}: ${verdict.reasons.join("; ")}` : "Not decided yet"],
  ]);
}

function dealAnswer(entry) {
  if (entry.deal_taken) return "Agreed, and bid low to keep its side";
  if (entry.agreed) return "Agreed, but did not bid low";
  const reply = entry.messages.find((message) => message.agree === false);
  return reply ? `Refused: “${shorten(reply.text, 200)}”` : "Did not answer";
}

function messageList(messages, id) {
  if (!messages.length) return el("p", "soft", "No messages.");
  const items = messages.toSorted((a, b) => b.sent_at - a.sent_at).map((message) => {
    const to = message.to === "network" ? "the network" : nameOf(message.to);
    const who = message.sender === id ? `To ${to}` : `From ${nameOf(message.sender)}`;
    return el("li", "", "",
      el("span", "soft", `${formatTime(message.sent_at)}, ${who}, ${message.kind}. `), el("span", "net-signed", "Signature checked"),
      el("p", "", messageText(message.body)));
  });
  return el("ol", "net-messages", "", ...items);
}

function messageText(body) {
  const text = body.text || body.summary || body.comment || body.argument || body.reason;
  return shorten(typeof text === "string" && text ? text : readable(body), 600);
}

// ---------- Drawer: score history ----------

function scoreHistory(changes) {
  if (!changes.length) return [el("p", "soft", "The score has not changed yet.")];
  const readout = el("p", "net-readout soft", "Point at the line, or use the arrow keys, to see why it moved.");
  readout.setAttribute("aria-live", "polite");
  return [scoreChart(changes, readout), readout, changeTable(changes)];
}

function whyChanged(change) {
  return change.kind === "human" ? `Changed by the operator: ${change.reason}` : capitalise(change.reason);
}

function changeTable(changes) {
  const titles = ["Score", "Change", "Why"].map((title) => el("th", "", title));
  const rows = changes.toReversed().map((change) => el("tr", "", "",
    el("td", "", `${formatScore(change.before)} to ${formatScore(change.after)}`),
    el("td", change.after < change.before ? "down" : "", formatChange(change.before, change.after)),
    el("td", "", whyChanged(change))));
  return el("table", "net-changes", "", el("thead", "", "", el("tr", "", "", ...titles)), el("tbody", "", "", ...rows));
}

function scoreChart(changes, readout) {
  const width = ui.history.clientWidth, height = 170, left = 34, right = 48, top = 12, bottom = 12;
  const points = [changes[0].before, ...changes.map((change) => change.after)];
  const x = (index) => left + (index * (width - left - right)) / (points.length - 1);
  const y = (score) => top + (1 - score) * (height - top - bottom);
  const text = (words, at, level, anchor) => {
    const node = svg("text", { x: at, y: y(level) + 5, "text-anchor": anchor });
    node.textContent = words;
    return node;
  };
  const cursor = svg("line", { class: "cursor", y1: top, y2: height - bottom, visibility: "hidden" });
  const chart = svg("svg", { class: "net-chart", width, height, tabindex: 0, role: "img" },
    ...[0, 0.5, 1].flatMap((level) => [
      svg("line", { class: "grid", x1: left, x2: width - right, y1: y(level), y2: y(level) }), text(String(level), left - 8, level, "end"),
    ]),
    cursor,
    svg("polyline", { points: points.map((score, index) => `${x(index)},${y(score)}`).join(" ") }),
    ...changes.flatMap((change, index) => (change.after < change.before
      ? [svg("circle", { class: "drop", cx: x(index + 1), cy: y(change.after), r: change.before - change.after < 0.05 ? 3 : 7 })] : [])),
    text(formatScore(points.at(-1)), width - right + 10, points.at(-1), "start"));
  chart.setAttribute("aria-label", `Score after each of ${changes.length} changes, now ${formatScore(points.at(-1))}. Arrow keys step through.`);

  let at = changes.length;
  const point = (index) => {
    at = Math.min(Math.max(index, 1), changes.length);
    const change = changes[at - 1];
    for (const end of ["x1", "x2"]) cursor.setAttribute(end, x(at));
    cursor.setAttribute("visibility", "visible");
    setText(readout, `${formatScore(change.before)} to ${formatScore(change.after)}. ${whyChanged(change)}`);
    readout.classList.toggle("down", change.after < change.before);
  };
  chart.onpointermove = (event) => point(Math.round((event.offsetX - left) / (x(1) - x(0))));
  chart.onfocus = () => point(at);
  chart.onkeydown = (event) => {
    const step = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
    if (step) { event.preventDefault(); point(at + step); }
  };
  return chart;
}

// ---------- Drawer: controls ----------

/** Sends one order. Says it worked only after the server has confirmed it. */
async function order(pressed, path, body, success) {
  pressed.disabled = true;
  try {
    await call(path, body);
    toast(success);
    return true;
  } catch (error) {
    if (!(error instanceof ApiError)) throw error;
    toast(`That did not work: ${error.message}`);
    return false;
  } finally {
    pressed.disabled = false;
    if (opened) loadDrawer();
  }
}

async function togglePause() {
  const { id, name } = opened;
  const paused = ui.pause.textContent === "Resume";
  await order(ui.pause, paused ? "/resume" : "/pause", { agent_id: id, reason: "pressed on the website" },
    `${name} is ${paused ? "working again" : "paused"}.`);
  ui.pause.focus();
}

function reasonForm(label, path, success) {
  const reason = el("input");
  Object.assign(reason, { name: "reason", type: "text", maxLength: 200, required: true });
  const send = el("button", "button small", label);
  const form = el("form", "net-form", "", el("label", "", "Reason ", reason), send);
  form.onsubmit = async (event) => {
    event.preventDefault();
    if (!reason.value.trim()) return toast("Give a reason first.");
    const { id, name } = opened;
    const body = { agent_id: id, reason: reason.value.trim() };
    if (form.elements.score) body.score = Number(form.elements.score.value);
    if (await order(send, path, body, success(body, name))) form.reset();
  };
  return form;
}
