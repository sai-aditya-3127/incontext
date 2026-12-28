// Shared by the start page and the home page.
import { el } from "../core.js";

export function link(text, target, className = "button") {
  const node = el("a", className, text);
  node.href = "#" + target;
  return node;
}

/** The characters in `heads` look at the pointer while it moves over `area`. */
export function followPointer(area, heads) {
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  area.addEventListener("pointermove", (event) => {
    for (const head of heads) {
      const box = head.getBoundingClientRect();
      const angle = Math.atan2(event.clientY - box.top - box.height * 0.4, event.clientX - box.left - box.width / 2);
      for (const pupil of head.querySelectorAll('circle[fill="#333"]')) {
        const eye = pupil.previousElementSibling;
        pupil.setAttribute("cx", Number(eye.getAttribute("cx")) + 3 * Math.cos(angle));
        pupil.setAttribute("cy", Number(eye.getAttribute("cy")) + 3 * Math.sin(angle));
      }
    }
  });
}
