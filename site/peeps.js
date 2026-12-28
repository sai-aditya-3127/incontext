// The little characters. Each agent keeps one hat colour everywhere, so people can follow it.
import { svg } from "./core.js";

const HATS = {
  Lead: "#333333", Alpha: "#4a90d9", Beta: "#58a55c", Gamma: "#e8912d", Delta: "#9b6bc9", Echo: "#3fb0ac",
  Nova: "#f2c230", Vex: "#7a5c3e",
};
const SPARE = ["#c76b98", "#6d7fd1", "#8a9a3b", "#4f8f8b", "#b07d4f", "#8d6e97"];

export function hatColour(name) {
  if (HATS[name]) return HATS[name];
  let sum = 0;
  for (const letter of name) sum = (sum * 31 + letter.codePointAt(0)) % 9973;
  return SPARE[sum % SPARE.length];
}

const MOUTHS = {
  calm: "M42 62 Q50 65 58 62", happy: "M39 59 Q50 73 61 59", sly: "M40 64 Q54 66 62 56",
  caught: "M40 67 Q50 57 60 67", shocked: "M46 62 a5 6 0 1 0 9 0 a5 6 0 1 0 -9 0",
};

/** Draw one character. mood: calm, happy, sly, caught or shocked. `size` is its height in pixels. */
export function peep(name, { size = 90, mood = "calm", faded = false } = {}) {
  const ink = { stroke: "#333", "stroke-width": 4, "stroke-linecap": "round", "stroke-linejoin": "round" };
  const pupil = mood === "sly" ? 3 : 0;
  const eyes = [39, 61].flatMap((x) => [
    svg("circle", { cx: x, cy: 46, r: mood === "shocked" ? 9 : 7, fill: "#fff", ...ink, "stroke-width": 3 }),
    svg("circle", { cx: x + pupil, cy: 46, r: 2.8, fill: "#333" }),
  ]);
  const lids = mood === "sly" ? [svg("path", { d: "M31 40 L46 43 M69 40 L54 43", fill: "none", ...ink })] : [];
  const picture = svg("svg", { class: "peep", viewBox: "0 0 100 120", height: size, width: size * 100 / 120, role: "img", "aria-label": name },
    svg("path", { d: "M36 78 L33 112 L45 112 L46 100 L54 100 L55 112 L67 112 L64 78 Z", fill: "#fff", ...ink }),
    svg("path", { d: "M50 21 C76 20 85 35 84 52 C83 73 70 82 49 82 C29 82 16 72 16 51 C16 34 27 21 50 21 Z", fill: "#fff", ...ink }),
    svg("path", { d: "M29 27 L35 5 L64 4 L71 26 Q50 32 29 27 Z", fill: hatColour(name), ...ink }),
    ...eyes, ...lids,
    svg("path", { d: MOUTHS[mood] || MOUTHS.calm, fill: "none", ...ink }),
  );
  if (faded) picture.style.opacity = "0.35";
  return picture;
}
