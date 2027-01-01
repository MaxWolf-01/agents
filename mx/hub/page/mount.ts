// view.ts's data made into elements.
import type { Child, El } from "./view.ts";

const SVG = "http://www.w3.org/2000/svg";

/** The element, whose buttons and links hand `act` what they do, with the click, and whose selects do as one of their options is picked. */
export function mount<Do>(el: El<Do>, act: (what: Do, e: Event) => void = () => {}, inSvg = false): HTMLElement {
  const { dataset, do: does, ...props } = el.props, svg = inSvg || el.tag === "svg";
  const made = svg ? document.createElementNS(SVG, el.tag) : document.createElement(el.tag);
  if (svg) for (const [name, value] of Object.entries(props)) name === "textContent" || name === "innerHTML" ? (made[name] = String(value)) : made.setAttribute(name === "className" ? "class" : name, String(value));
  else Object.assign(made, props);
  for (const [name, value] of Object.entries(dataset ?? {})) (made as HTMLElement).dataset[name] = String(value);
  if (does !== undefined) made.addEventListener(el.tag === "select" ? "change" : "click", (e) => act(does, e));
  made.append(...el.children.map((c: Child<Do>) => (typeof c === "string" ? c : mount(c, act, svg))));
  return made as HTMLElement;
}
