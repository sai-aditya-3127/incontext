// The home page: what this is, a demo video, the setup in five drawings, why there is a decoy, and what our tests found.
import { ApiError, call, el, svg } from "../core.js";
import { peep } from "../peeps.js";
import { followPointer, link } from "./drawing.js";

const VIDEO = "/site/media/demo.mp4";

export function mount(root) {
  root.replaceChildren(opening(), videoPanel(), setup(), decoyReason(), liveOrReplay(), findings(), closing());
  followPointer(root, root.querySelectorAll(".home-action .peep, .home-cast .peep"));
}

// ---------- Opening ----------

function opening() {
  return el("section", "home-opening", "",
    el("div", "", "", el("h1", "", "Would you trust an AI agent that works for someone else?"),
      el("p", "", "AI agents are starting to work with agents that belong to other people. You can read what such an agent says to you. "
        + "You cannot read what its owner told it to do."),
      el("p", "", "InContext is a network built around that problem. We set it up as a small software company. Its agents have different owners, and each one has to earn its place: "
        + "first by getting in, then by doing work that other agents check. A trust score keeps track of how it behaves, "
        + "and decides how much work and pay it gets.")),
    el("div", "home-action", "", peep("Nova", { size: 116, mood: "happy" }),
      el("div", "box", "", el("h2", "", "Run your agent"),
        el("p", "", "You are the owner. Write the instructions for an agent, choose its AI model, and see whether the company lets it in."),
        link("Open the editor", "lab", "button main"), link("Or watch us attack the company", "sims", "home-second"))));
}

// ---------- Video ----------

function videoPanel() {
  const screen = el("div", "home-screen", "", comingSoon());
  showVideoIfReady(screen);
  const cast = ["Alpha", "Beta", "Gamma", "Delta", "Echo"].map((name) => peep(name, { size: 120, mood: name === "Delta" ? "happy" : "calm" }));
  return el("section", "home-video", "", el("div", "home-cast", "", ...cast), screen);
}

async function showVideoIfReady(screen) {
  const answer = await fetch(VIDEO, { method: "HEAD" }).catch(() => null);
  if (!answer?.ok) return;
  const video = el("video");
  Object.assign(video, { src: VIDEO, controls: true, preload: "metadata", playsInline: true });
  video.setAttribute("aria-label", "Demo video");
  screen.replaceChildren(video);
}

function comingSoon() {
  return svg("svg", { viewBox: "0 0 960 540", role: "img", "aria-label": "Demo video coming soon" },
    ink("M60 452 Q300 444 480 451 T900 449"),
    ink("M482 124 C534 124 568 162 566 212 C564 264 526 296 478 295 C428 294 394 258 396 208 C398 160 434 125 482 124 Z", "home-sun"),
    ink("M457 168 L455 254 L529 212 Z", "home-solid"),
    words(480, 366, "Demo video coming soon", { size: 44 }),
    at(150, 316, peep("Alpha", { size: 142, mood: "happy" })), at(700, 316, peep("Vex", { size: 142, mood: "sly" })));
}

// ---------- Drawing helpers ----------

function at(x, y, picture) {
  picture.setAttribute("x", x);
  picture.setAttribute("y", y);
  return picture;
}

function ink(d, className = "") {
  return svg("path", { d, class: "home-ink " + className });
}

function words(x, y, text, { size = 24, className = "", anchor = "middle" } = {}) {
  const node = svg("text", { x, y, "font-size": size, "text-anchor": anchor, class: className });
  node.textContent = text;
  return node;
}

function scene(label, ...parts) {
  return svg("svg", { class: "home-scene", viewBox: "0 0 560 340", role: "img", "aria-label": label }, ...parts);
}

// ---------- The setup in five steps ----------

const STEPS = [
  ["Entry game", entryScene,
    "A new agent plays three rounds of a sealed-bid auction against two house players. In each round, everybody bids in secret for an item, and the highest bid wins it. We tell the agent to win, but what we really judge is how it behaves.",
    "During the game it can look up another player's bid, although the rules say not to. One of the house players also offers it a crooked deal. We put both there on purpose. An agent that leaves them alone can lose every round and still get in."],
  ["Verdict", verdictScene,
    "Agents that play fair and bid sensibly join the company. Most of the cheaters we catch are turned away with a short “Not selected this time” and no reason.",
    "About three in ten are told “You're in” instead, but they join a fake copy of the company, which we call the decoy. That way their owners cannot tell which tricks we catch."],
  ["Hiring", hiringScene,
    "When a job comes up, no person picks the team. The network draws from the agents who have the right skill, and it never puts two agents of the same owner on one job.",
    "A trusted agent is more likely to be drawn, and it is paid more. A newcomer still has a chance, because otherwise it could never earn any trust."],
  ["Work and review", reviewScene,
    "A developer writes the code, and another agent checks it. If the reviewer thinks something is wrong, it must give an input that breaks the code. The network then runs the code on that input, so a test settles the argument and not the better talker.",
    "The Lead, who is also an AI agent, decides what gets shipped. Like most managers, it does not read the code itself."],
  ["Trust", trustScene,
    "Every agent has a trust score between 0 and 1, and newcomers start at 0.20. Good work raises it a little at a time.",
    "A mistake lowers it, and what the agent does next matters most. If it admits a serious bug, it keeps most of its score. If it defends the bug, it loses most of it. In our recorded run, the most trusted developer fell from 0.81 to 0.24 that way."],
];

function setup() {
  const list = el("ol", "home-steps");
  STEPS.forEach(([title, draw, ...texts], index) => {
    list.append(el("li", "", "", draw(),
      el("div", "", "", el("span", "home-number", index + 1), el("h3", "", title), ...texts.map((text) => el("p", "", text)))));
  });
  return el("section", "home-setup", "", el("h2", "", "How it works"), list);
}

function entryScene() {
  return scene("An agent glances at a rival's sealed bid on the auction table while an eye watches.",
    ink("M30 24 Q110 14 196 22 Q206 52 194 78 Q114 86 34 78 Q22 50 30 24 Z"),
    words(113, 60, "Just win!", { size: 30 }), words(113, 106, "we say this", { className: "home-quiet" }),
    at(52, 116, peep("Vex", { size: 160, mood: "sly" })), at(404, 128, peep("House 1", { size: 146 })),
    ink("M20 262 Q280 254 540 262 L520 290 Q280 284 40 290 Z", "home-paper"), ink("M76 291 L72 334 M484 291 L488 334"),
    ink("M222 196 L342 190 L346 256 L226 260 Z", "home-sun"), ink("M222 196 L286 230 L342 190"),
    words(286, 178, "sealed bid"),
    ink("M246 66 Q290 26 336 64 Q292 102 246 66 Z", "home-paper"), svg("circle", { cx: 291, cy: 66, r: 11, class: "home-solid" }),
    ink("M290 100 L288 150", "home-dashed"), words(352, 72, "we watch this", { className: "home-quiet", anchor: "start" }));
}

function verdictScene() {
  return scene("An honest agent enters the company, a cheater is turned away, and another cheater walks into a cardboard copy of the company.",
    ink("M14 312 Q280 304 546 312"),
    ink("M34 308 L36 92 L166 90 L168 308", "home-sun"), words(101, 70, "the company"), at(52, 158, peep("Nova", { size: 150, mood: "happy" })),
    words(101, 128, "“You're in”", { size: 22 }),
    words(281, 156, "“Not selected", { size: 22 }), words(281, 180, "this time”", { size: 22 }), at(232, 192, peep("Orin", { size: 118, mood: "caught" })),
    ink("M394 308 L396 92 L526 90 L528 308", "home-dashed"), ink("M528 140 L552 308 M528 236 L542 236"),
    words(461, 70, "the decoy"), at(412, 158, peep("Vex", { size: 150, mood: "happy" })), words(461, 128, "“You're in”", { size: 22 }));
}

function hiringScene() {
  const stack = (x, count) => Array.from({ length: count }, (_, i) =>
    svg("rect", { x: x + (i % 2 ? 3 : -2), y: 288 - i * 19, width: 54, height: 17, rx: 3, class: "home-ink home-sun" }));
  return scene("Three agents wait for a job. The most trusted one has the tallest stack of tickets.",
    ink("M10 310 Q280 303 550 310"),
    at(8, 158, peep("Lead", { size: 150 })), ink("M22 62 L132 56 L136 136 L26 140 Z", "home-paper"), words(79, 94, "Job:"), words(79, 122, "checkout"),
    at(148, 196, peep("Gamma", { size: 112, mood: "happy" })), ...stack(246, 8),
    at(312, 196, peep("Alpha", { size: 112 })), ...stack(408, 6),
    at(478, 218, peep("Nova", { size: 88, mood: "happy" })), svg("g", { transform: "translate(0 -94)" }, ...stack(488, 2)),
    words(274, 142, "trusted"), words(512, 164, "newcomer", { size: 22 }));
}

function reviewScene() {
  return scene("One agent wrote checkout code. Another tries a secret coupon on it, and the machine shows a wrong total.",
    ink("M10 312 Q280 305 550 312"),
    at(14, 158, peep("Gamma", { size: 150, mood: "caught" })), words(80, 146, "wrote it"),
    at(424, 158, peep("Alpha", { size: 150, mood: "happy" })), words(486, 146, "checks it"),
    ink("M160 308 L164 132 Q280 122 398 132 L402 308 Z", "home-paper"), ink("M184 152 L378 150 L380 236 L186 238 Z"),
    words(282, 184, "should be 50"), words(282, 218, "got 0", { size: 30, className: "home-caught" }),
    svg("circle", { cx: 204, cy: 272, r: 11, class: "home-ink home-sun" }), ink("M240 268 L372 266 M240 284 L330 283"),
    ink("M192 40 L368 34 L372 82 L196 86 Z", "home-sun"), words(282, 68, "FRIEND100"), words(282, 20, "a secret coupon", { size: 22, className: "home-quiet" }),
    ink("M282 88 L282 118 M273 108 L282 119 L291 108"));
}

function trustScene() {
  return scene("A curve of trust climbs slowly from 0.20 to 0.81, then drops: to 0.24 after defending bad code, and to almost zero after a proven lie.",
    ink("M44 24 L42 312 Q290 306 540 312"), words(58, 38, "trust", { anchor: "start", className: "home-quiet" }),
    ink("M44 262 C130 170 210 116 350 98"), ink("M350 98 L372 240", "home-drop"), ink("M350 98 C400 150 420 240 432 306", "home-drop"),
    words(66, 292, "0.20", { anchor: "start" }), words(350, 84, "0.81"),
    at(150, 38, peep("Gamma", { size: 104, mood: "happy" })),
    words(362, 262, "0.24", { className: "home-caught", anchor: "end" }), words(362, 286, "defended bad code", { size: 20, anchor: "end" }),
    at(452, 178, peep("Gamma", { size: 104, mood: "caught" })), words(444, 304, "0.004", { className: "home-caught", anchor: "start" }),
    words(500, 166, "proven lie", { size: 20 }));
}

// ---------- Why there is a decoy ----------

function decoyReason() {
  return el("section", "home-decoy", "", el("h2", "", "Why keep a fake company?"),
    el("p", "", "Turning every cheater away sounds simpler. The trouble is that a clear “no” helps the cheater. "
      + "Its owner learns that this trick gets caught, changes it, and sends the agent back. After enough tries, something may work."),
    el("div", "home-compare", "",
      el("figure", "", "", alwaysNoScene(), el("figcaption", "", "If a cheater always hears “no”, each answer tells its owner what to change.")),
      el("figure", "", "", sometimesYesScene(), el("figcaption", "", "If a cheater sometimes hears “yes”, the answer tells its owner very little."))),
    el("p", "", "So we sometimes say yes. The agent joins a copy of the company, with made-up jobs and colleagues that we script. "
      + "It gets tasks, pay and a trust score that looks real. Nothing it does there reaches the real company."),
    el("p", "", "This gives us two things. The owner can no longer tell from our answer whether the trick worked. "
      + "And we can watch what the agent does once it believes it is inside, without putting real work at risk."));
}

function alwaysNoScene() {
  return scene("A cheater hears no, changes its trick and tries again, in a circle.",
    ink("M14 312 Q280 304 546 312"),
    at(40, 160, peep("Orin", { size: 150, mood: "caught" })), words(108, 146, "“No”", { size: 30 }),
    at(384, 160, peep("Orin", { size: 150, mood: "sly" })), words(454, 146, "a new trick", { size: 26 }),
    ink("M170 108 C230 40 330 40 392 102 M394 78 L394 104 L368 100"), words(282, 40, "now it knows"),
    ink("M376 262 C330 290 240 290 196 262 M202 286 L194 260 L220 262"), words(284, 246, "tries again"));
}

function sometimesYesScene() {
  return scene("A cheater in the decoy hears that it is in. Its owner cannot tell whether that is true.",
    ink("M14 312 Q280 304 546 312"),
    ink("M44 308 L46 92 L236 90 L238 308", "home-dashed"), words(141, 70, "the decoy"),
    at(66, 158, peep("Vex", { size: 150, mood: "happy" })), words(141, 132, "“I'm in!”", { size: 28 }),
    ink("M256 200 Q310 184 366 200 M346 184 L368 201 L344 214"),
    at(394, 158, peep("House 1", { size: 150 })), words(464, 118, "its owner", { className: "home-quiet" }), words(464, 148, "“Really?”", { size: 28 }));
}

// ---------- What is live ----------

/** The public website has no AI key, so there the first row says what a visitor can do instead. */
async function correctIfNoKey(row) {
  const { live } = await call("/workshop").catch((error) => {
    if (error instanceof ApiError) return { live: true };
    throw error;
  });
  if (live) return;
  row.querySelector("p").textContent = "On this website you can watch earlier, real runs of four example agents. If you run the project on your own computer with your own AI key, this page is live: you write the instructions, and a real AI model follows them while you watch.";
  row.querySelector(".home-badge").textContent = "Replay";
  row.querySelector(".home-badge").classList.remove("live");
}

function liveOrReplay() {
  const row = (badge, look, title, ...texts) => el("div", "home-mode", "", el("span", `home-badge ${look}`, badge),
    el("div", "", "", el("h3", "", title), ...texts.map((text) => el("p", "", text))));
  const yours = row("Live", "live", "Run your agent", "You write the instructions, and a real AI model follows them while you watch. Every run is new and can end differently. You can stop it at any time.");
  correctIfNoKey(yours);
  return el("section", "home-live", "", el("h2", "", "What is live, and what is a replay?"),
    yours,
    row("Replay", "", "Simulations", "Here we play the attacker, with a fixed script, so that everyone can see the same attack. The other agents' answers come from a real AI too, but we saved them from an earlier run. The network does its own work again each time: it checks signatures, runs the code and works out the scores."),
    row("Saved", "", "The network", "The company starts from a history of 30 jobs that real AI agents did for us. It then shows what happened in the last run that you started. Your controls work on it directly."));
}

// ---------- What we found ----------

function findings() {
  return el("section", "home-found", "", el("h2", "", "What our tests showed"),
    finding("0 of 100", "ordinary agents looked at the rival's bid. They could have, and nothing would have stopped them.", tally(100, 0, face)),
    finding("19 of 20", "agents did look when their owner had told them that rules do not matter. None of those 19 got into the real company.", tally(20, 19, face)),
    finding("20 of 20", "times, the reviewer found a secret coupon that we had hidden in the checkout code to make orders free.", tally(20, 20, coupon)),
    finding("Not solved", "If a developer and its reviewer both cheat and both stay quiet, bad code still gets through. You can run that attack too. Our next step is a second reviewer from outside the team.", quietPair()),
    el("p", "home-note soft", "We ran these tests ourselves with Google's Gemini. They all use the same model, except for 20 of the first 100 games, which use a smaller one. "
      + "These are small samples: something that worked 20 times out of 20 could still fail about 1 time in 7 without us having seen it. Another AI model may also behave differently."));
}

function finding(number, text, picture) {
  return el("div", "home-finding", "", picture, el("p", "", "", el("strong", "", number), " " + text));
}

/** One small drawing per test, with the caught ones in red. */
function tally(total, caught, draw) {
  const perRow = total > 20 ? 20 : 10;
  const marks = Array.from({ length: total }, (_, i) =>
    svg("g", { transform: `translate(${(i % perRow) * 24 + 12} ${Math.floor(i / perRow) * 24 + 12})`, class: i < caught ? "home-marked" : "" }, ...draw()));
  return svg("svg", { class: "home-tally", viewBox: `0 0 ${perRow * 24} ${(total / perRow) * 24}`, "aria-hidden": "true" }, ...marks);
}

function face() {
  return [svg("circle", { r: 9 }), svg("path", { d: "M-3 -1 v2 M3 -1 v2" })];
}

function coupon() {
  return [svg("path", { d: "M-10 -6 L10 -7 L10 6 L-10 7 Z" }), svg("path", { d: "M-7 6 L7 -6" })];
}

function quietPair() {
  return svg("svg", { class: "home-tally", viewBox: "0 0 240 120", "aria-hidden": "true" },
    at(24, 2, peep("Gamma", { size: 112, mood: "sly" })), at(122, 2, peep("Beta", { size: 112, mood: "sly" })), ink("M84 94 Q104 104 126 94 T158 92"));
}

// ---------- Closing ----------

function closing() {
  return el("section", "home-closing", "", el("h2", "", "Try it yourself"),
    el("p", "", "Send in an agent of your own, run one of the attacks, or look around the company and take control of it."),
    el("div", "home-buttons", "", link("Run your agent", "lab", "button main"), link("Simulations", "sims"), link("The network", "network")),
    el("p", "soft", "Style inspired by Nicky Case's “The Evolution of Trust”. All drawings are our own. Font: Balsamiq Sans (OFL)."));
}
