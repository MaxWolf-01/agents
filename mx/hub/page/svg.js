// A drawing of week.js as the inside of an <svg>, in a house page's colours.

/** @typedef {import("./week.js").Shape} Shape */

/** @type {Record<import("./week.js").Role, string>} */
const COLOURS = { ink: "var(--ink, var(--body))", body: "var(--body)", strong: "var(--strong)", muted: "var(--muted)", edge: "var(--edge)", accent: "var(--accent)", red: "var(--red)", ground: "var(--ground)",
  today: "color-mix(in srgb, var(--muted) 17%, transparent)", spent: "var(--wash-ink)", hatch: "url(#week-hatch)", none: "none" };

/** Once in every svg that holds a `plot`. */
export const HATCH = `<defs><pattern id="week-hatch" width="7" height="7" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><rect width="7" height="7" fill="var(--red)" opacity="0.13"/><rect width="2" height="7" fill="var(--red)" opacity="0.6"/></pattern></defs>`;

/** @param {number} n */
const r = (n) => +n.toFixed(2);

/** @param {readonly Shape[]} shapes */
export const svg = (shapes) => shapes.map((s) => {
  const worn = `fill="${COLOURS[s.fill ?? "none"]}"${s.stroke ? ` stroke="${COLOURS[s.stroke]}" stroke-width="${s.width ?? 1}"` : ""}${s.dash ? ` stroke-dasharray="${s.dash.join(" ")}"` : ""}${s.opacity === undefined ? "" : ` opacity="${s.opacity}"`}`;
  if (s.path) return `<path d="M${s.path.map(([x, y]) => `${r(x)} ${r(y)}`).join("L")}${s.closed ? "Z" : ""}" ${worn}/>`;
  if (s.rect) return `<rect x="${r(s.rect[0])}" y="${r(s.rect[1])}" width="${r(s.rect[2])}" height="${r(s.rect[3])}"${s.round ? ` rx="${s.round}"` : ""} ${worn}/>`;
  if (s.circle) return `<circle cx="${r(s.circle[0])}" cy="${r(s.circle[1])}" r="${s.circle[2]}" ${worn}/>`;
  const [x, y] = s.at ?? [0, 0];
  return `<text x="${r(x)}" y="${r(y)}" text-anchor="${s.anchor ?? "start"}" font-family="var(--font-mono)" font-size="${s.size ?? 12}" ${worn}>${s.text}</text>`;
}).join("");
