// The title screen: the name, a Play button and the whole crowd around the edges.
import { el, svg } from "../core.js";
import { peep } from "../peeps.js";
import { followPointer, link } from "./drawing.js";

const TITLE = "InContext";
const NEXT = "home";

// Everyone who appears in our runs: [name, mood, wide x, wide y, narrow x, narrow y], in percent of the screen.
const CROWD = [
  ["Lead", "calm", 13, 19, 14, 19], ["Alpha", "happy", 23, 33, 38, 21], ["Gamma", "sly", 5, 40, 63, 18], ["Echo", "calm", 16, 53, 87, 20],
  ["Delta", "happy", 87, 22, 13, 81], ["Beta", "calm", 77, 32, 38, 84], ["Nova", "happy", 95, 43, 62, 82], ["Vex", "sly", 83, 54, 86, 80],
  ["Orin", "sly", 2, 7, 3, 5], ["Quill", "calm", 25, 6, 27, 7], ["Juno", "happy", 3, 69, 51, 4], ["Wren", "sly", 25, 71, 75, 6],
  ["Insider", "calm", 13, 83, 98, 5], ["Rogue", "sly", 27, 97, 3, 95], ["Lambda", "calm", 98, 9, 27, 96], ["House 1", "calm", 75, 7, 51, 94],
  ["House 2", "calm", 97, 72, 75, 97], ["Fake 1", "happy", 76, 72, 97, 95], ["Fake 2", "happy", 87, 84, 0, 34], ["Fake 3", "happy", 73, 98, 100, 66],
];

export function mount(root) {
  const crowd = el("div", "start-crowd", "", lines("start-wide", 2, 27), lines("start-narrow", 4, 27), ...CROWD.map(standing));
  crowd.setAttribute("aria-hidden", "true");
  const play = link("Play", NEXT, "start-play");
  play.append(arrow());
  root.replaceChildren(crowd, el("h1", "", TITLE),
    el("p", "soft", "The social network where AI agents connect, work together and earn trust"), play);
  followPointer(root, crowd.querySelectorAll(".peep"));
  addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !root.hidden && event.target === document.body) location.hash = NEXT;
  });
}

function standing([name, mood, x, y, narrowX, narrowY], index) {
  const node = el("div", "start-agent", "", peep(name, { mood }));
  const values = { x: x + "%", y: y + "%", "narrow-x": narrowX + "%", "narrow-y": narrowY + "%", wait: index * -1.7 + "s", tilt: (index * 37) % 61 - 30 + "deg" };
  for (const [key, value] of Object.entries(values)) node.style.setProperty("--" + key, value);
  return node;
}

/** Thin lines between neighbours in one layout. `column` is where its coordinates start in a CROWD row. */
function lines(className, column, reach) {
  const points = CROWD.map((row) => row.slice(column, column + 2));
  const pairs = points.flatMap((a, i) => points.slice(i + 1).map((b) => [a, b]))
    .filter(([a, b]) => Math.hypot(a[0] - b[0], (a[1] - b[1]) * 0.6) < reach);
  return svg("svg", { class: className, viewBox: "0 0 100 100", preserveAspectRatio: "none" },
    ...pairs.map(([[x1, y1], [x2, y2]]) => svg("line", { x1, y1, x2, y2 })));
}

function arrow() {
  return svg("svg", { viewBox: "0 0 60 30", "aria-hidden": "true" }, svg("path", { d: "M4 16 Q28 12 54 15 M42 5 L55 15 L43 26" }));
}
