// translated from d32b5f750a74464cf20e8cc8352032700995efa11a984b0e2c415db64bcef0b8
var __defProp = Object.defineProperty;
var __returnValue = (v) => v;
function __exportSetter(name, newValue) {
  this[name] = __returnValue.bind(null, newValue);
}
var __export = (target, all) => {
  for (var name in all)
    __defProp(target, name, {
      get: all[name],
      enumerable: true,
      configurable: true,
      set: __exportSetter.bind(all, name)
    });
};

// mx/diffview/page/files.ts
var exports_files = {};
__export(exports_files, {
  FILTERS: () => FILTERS,
  changed: () => changed,
  churn: () => churn,
  dirOfPath: () => dirOfPath,
  foldHolding: () => foldHolding,
  foldKey: () => foldKey,
  foldOf: () => foldOf,
  holds: () => holds,
  passes: () => passes,
  sums: () => sums,
  treeOf: () => treeOf,
  viewOf: () => viewOf
});

// mx/hub/page/mount.ts
var SVG = "http://www.w3.org/2000/svg";
function mount(el, act = () => {}, inSvg = false) {
  const { dataset, do: does, ...props } = el.props, svg = inSvg || el.tag === "svg";
  const made = svg ? document.createElementNS(SVG, el.tag) : document.createElement(el.tag);
  if (svg)
    for (const [name, value] of Object.entries(props))
      name === "textContent" || name === "innerHTML" ? made[name] = String(value) : made.setAttribute(name === "className" ? "class" : name, String(value));
  else
    Object.assign(made, props);
  for (const [name, value] of Object.entries(dataset ?? {}))
    made.dataset[name] = String(value);
  if (does !== undefined)
    made.addEventListener("click", (e) => act(does, e));
  made.append(...el.children.map((c) => typeof c === "string" ? c : mount(c, act, svg)));
  return made;
}

// mx/diffview/page/data.ts
var WHOLE = "";

// mx/diffview/page/files.ts
var changed = (f) => f.status !== "untouched";
var NAME_ORDER = new Intl.Collator("en", { numeric: true, sensitivity: "base" });
function treeOrder(a, b) {
  if (changed(a) !== changed(b))
    return changed(a) ? -1 : 1;
  const pa = a.path.split("/"), pb = b.path.split("/");
  for (let i = 0;i < Math.min(pa.length, pb.length); i++) {
    const fileA = i === pa.length - 1, fileB = i === pb.length - 1;
    if (fileA !== fileB)
      return fileA ? -1 : 1;
    const c = NAME_ORDER.compare(pa[i], pb[i]) || (pa[i] < pb[i] ? -1 : pa[i] > pb[i] ? 1 : 0);
    if (c)
      return c;
  }
  return 0;
}
function viewOf(sources, keyOf) {
  sources.forEach((s, si) => s.files.sort(treeOrder).forEach((f) => {
    f.key = keyOf(s, si, f.path);
  }));
  const all = sources.flatMap((s, si) => s.files.map((f) => ({ s, si, f })));
  const hunks = all.flatMap((x) => x.f.hunks.length ? x.f.hunks.map((hk, hi) => ({ x, hk, hi })) : [{ x, hk: null, hi: -1 }]);
  for (const { x, hk } of hunks) {
    if (!hk)
      continue;
    hk.at = changed(x.f) ? `@@ −${hk.os} +${hk.ns}` : `L${hk.ns}`;
    hk.label = hk.at + (hk.header ? "  " + hk.header : "");
  }
  return { sources, all, hunks, churnMax: Math.max(...all.map((x) => x.f.adds + x.f.dels), 1), totals: {
    files: all.filter((x) => changed(x.f)).length,
    ...sums(all.map((x) => x.f))
  } };
}
var sums = (files) => ({ adds: files.reduce((n, f) => n + f.adds, 0), dels: files.reduce((n, f) => n + f.dels, 0) });
function churn(adds, dels, max) {
  const total = adds + dels || 1, w = Math.max(0.08, Math.sqrt(total / max)), part = (n) => (100 * n / total).toFixed(1);
  return { width: Math.round(52 * Math.min(1, w)), adds: part(adds), dels: part(dels) };
}
var dirOfPath = (path) => path.slice(0, path.lastIndexOf("/") + 1);
function treeOf(files) {
  const root = { name: "", dir: "", files: [], dirs: [] };
  for (const f of files) {
    let at = root;
    for (const name of f.path.split("/").slice(0, -1)) {
      let next = at.dirs.find((d) => d.name === name);
      if (!next)
        at.dirs.push(next = { name, dir: `${at.dir}${name}/`, files: [], dirs: [] });
      at = next;
    }
    at.files.push(f);
  }
  return root;
}
var foldKey = (fold) => [fold.si, fold.changed, fold.dir].join(":");
var foldOf = (x) => ({ si: x.si, changed: changed(x.f), dir: dirOfPath(x.f.path) });
var holds = (fold, x) => x.si === fold.si && changed(x.f) === fold.changed && x.f.path.startsWith(fold.dir);
function foldHolding(folded, x) {
  let out = null;
  for (const fold of folded)
    if (holds(fold, x) && (!out || fold.dir.length < out.dir.length))
      out = fold;
  return out;
}
var inPath = (f, q) => f.path.toLowerCase().includes(q);
var FILTERS = {
  path: { title: "by path", match: inPath },
  text: { title: "by path or any line of the diff", match: (f, q) => inPath(f, q) || f.hunks.some((hk) => hk.lines.some((ln) => ln[3].toLowerCase().includes(q))) },
  fuzzy: { title: "by the letters typed, in order, anywhere in the path", match: (f, q) => {
    let i = 0;
    for (const ch of f.path.toLowerCase())
      if (ch === q[i])
        i++;
    return i >= q.length;
  } }
};
function passes(f, mode, words) {
  const q = words.trim().toLowerCase();
  return !q || FILTERS[mode].match(f, q);
}

// mx/diffview/page/images.ts
var VIEWS = { "2-up": "twoup", swipe: "stacked swipe", "onion skin": "stacked onion", difference: "stacked difference" };
var VIEW_NAMES = Object.keys(VIEWS);
var viewKey = (view) => VIEW_NAMES.indexOf(view) + 1;
var nextView = (view) => VIEW_NAMES[(VIEW_NAMES.indexOf(view) + 1) % VIEW_NAMES.length];
var WITH_SLIDER = ["swipe", "onion skin"];
var hasSlider = (view) => WITH_SLIDER.includes(view);
var SLIDER_STEP = 10;
var SIDES = ["old", "new"];
var drawable = (v) => !!v?.src && !v.broken;
var versions = (f) => SIDES.flatMap((s) => f.image?.[s] ?? []);
var viewIn = (f, page) => SIDES.every((s) => drawable(f.image[s])) ? page : "2-up";
function slid(f, page, from, by) {
  const view = viewIn(f, page);
  if (hasSlider(view))
    return Math.max(0, Math.min(100, from + by));
  return view === page ? `the ${view} view has no slider; ${WITH_SLIDER.map((v) => `${viewKey(v)} switches to ${v}`).join(", ")}` : "this image has one version on the page, so there is nothing to slide between";
}
function drawn(f, zoom, room) {
  const widest = Math.max(0, ...versions(f).map((v) => v.w || 0)), tallest = Math.max(0, ...versions(f).map((v) => v.h || 0));
  if (!widest || !room.across)
    return null;
  const fit = Math.min(1, room.across / widest, room.cap / tallest), zoomed = zoom && zoom > fit ? zoom : null, scale = zoomed ?? fit;
  const bar = widest * scale > room.across + 0.5 ? room.scrollbar : 0, percent = `${Math.round(scale * 100)}%`;
  return {
    fit,
    scale,
    zoom: zoomed,
    width: widest * scale,
    height: tallest * scale,
    magnified: scale >= 2,
    says: zoomed ? percent : `fit · ${percent}`,
    window: `min(${tallest * scale + bar}px, max(${tallest * fit}px, var(--view-cap)))`
  };
}
var STOPS = [1 / 8, 1 / 6, 1 / 4, 1 / 3, 1 / 2, 2 / 3, 1, 1.5, 2, 3, 4, 6, 8, 12, 16, 24, 32];
var MOST = 32;
var zoomTo = (scale, fit) => scale > fit * 1.001 ? Math.min(scale, MOST) : null;
var zoomStep = ({ fit, scale }, dir) => Math.max(fit, dir === 0 ? fit : dir > 0 ? STOPS.find((s) => s > scale * 1.001) ?? MOST : STOPS.findLast((s) => s < scale / 1.001) ?? fit);
var zoomClick = ({ fit, zoom }, last) => zoom ? fit : last && last > fit ? last : STOPS.find((s) => s >= Math.max(1, 2 * fit)) ?? MOST;
function zoomWheel({ fit, scale }, delta, byLine) {
  const dy = Math.max(-40, Math.min(40, byLine ? 16 * delta : delta));
  return Math.max(fit, scale * Math.exp(-dy / 100));
}
var heldAt = (scroll, at, from, to) => (scroll + at) / from * to - at;
function humanSize(n) {
  if (n < 1024)
    return `${n} B`;
  if (n < 1048576)
    return `${Math.round(n / 1024)} KB`;
  return `${(n / 1048576).toFixed(1).replace(/\.0$/, "")} MB`;
}
var typeName = (mime) => mime.split("/")[1].replace(/^x-/, "").replace(/\+xml$/, "").toUpperCase();
function imageFacts(f) {
  const part = (get) => [...new Set(versions(f).map(get))].join(" → ");
  return part((v) => v.w ? `${v.w}×${v.h}` : drawable(v) ? "…" : "?") + " · " + part((v) => v.size == null ? "unreadable" : humanSize(v.size));
}
var sizeChange = (f) => versions(f).map((v) => v.size == null ? "?" : humanSize(v.size)).join(" → ");
function cardFacts(f) {
  if (!f.image)
    return [f.binary ? "binary file" : "no textual hunks (mode change or rename only)"];
  return SIDES.flatMap((s) => {
    const v = f.image[s];
    return v ? [(changed(f) ? s + " " : "") + typeName(v.type) + (v.w ? ` ${v.w}×${v.h}` : "") + (v.size == null ? "" : `, ${humanSize(v.size)}`)] : [];
  });
}
function missing(v, limit) {
  if (v.broken)
    return `not shown: these bytes do not decode as ${typeName(v.type)}`;
  if (v.size == null)
    return "not shown: the source has no readable copy of this version";
  return `not shown: ${v.size.toLocaleString("en-US")} bytes, over the ${limit.toLocaleString("en-US")} an image may bring into the page`;
}

// mx/diffview/page/linediff.ts
function wordDiff(a, b) {
  const words = (s) => [...s.matchAll(/\w+|\s+|[^\w\s]/g)].map((m) => [m[0], m.index]);
  const ta = words(a), tb = words(b);
  let p = 0;
  while (p < ta.length && p < tb.length && ta[p][0] === tb[p][0])
    p++;
  let q = 0;
  while (q < ta.length - p && q < tb.length - p && ta[ta.length - 1 - q][0] === tb[tb.length - 1 - q][0])
    q++;
  const ma = ta.slice(p, ta.length - q), mb = tb.slice(p, tb.length - q);
  const span = (t) => t.length ? [[t[0][1], t.at(-1)[1] + t.at(-1)[0].length]] : [];
  if (ma.length * mb.length > 40000)
    return [span(ma), span(mb)];
  const common = Array.from({ length: ma.length + 1 }, () => new Uint16Array(mb.length + 1));
  for (let i = ma.length - 1;i >= 0; i--)
    for (let j = mb.length - 1;j >= 0; j--)
      common[i][j] = ma[i][0] === mb[j][0] ? common[i + 1][j + 1] + 1 : Math.max(common[i + 1][j], common[i][j + 1]);
  const ra = [], rb = [];
  const push = (spans, [word, at]) => {
    if (spans.length && spans.at(-1)[1] >= at)
      spans.at(-1)[1] = at + word.length;
    else
      spans.push([at, at + word.length]);
  };
  let i = 0, j = 0;
  while (i < ma.length && j < mb.length) {
    if (ma[i][0] === mb[j][0]) {
      i++;
      j++;
    } else if (common[i + 1][j] >= common[i][j + 1])
      push(ra, ma[i++]);
    else
      push(rb, mb[j++]);
  }
  while (i < ma.length)
    push(ra, ma[i++]);
  while (j < mb.length)
    push(rb, mb[j++]);
  return [ra, rb];
}
function diffHunks(a, b, ctx) {
  let pre = 0, suf = 0;
  while (pre < a.length && pre < b.length && a[pre] === b[pre])
    pre++;
  while (suf < a.length - pre && suf < b.length - pre && a[a.length - 1 - suf] === b[b.length - 1 - suf])
    suf++;
  const ops = [];
  for (let k = 0;k < pre; k++)
    ops.push([0, k, k]);
  for (const [kind, x, y] of myers(a.slice(pre, a.length - suf), b.slice(pre, b.length - suf)))
    ops.push([kind, x == null ? null : x + pre, y == null ? null : y + pre]);
  for (let k = suf;k > 0; k--)
    ops.push([0, a.length - k, b.length - k]);
  const changes = ops.flatMap((op, k) => op[0] ? [k] : []);
  const hunks = [];
  for (let c = 0;c < changes.length; ) {
    let end = c;
    while (end + 1 < changes.length && changes[end + 1] - changes[end] <= 2 * ctx + 1)
      end++;
    const from = Math.max(0, changes[c] - ctx), to = Math.min(ops.length, changes[end] + ctx + 1);
    const lines = ops.slice(from, to).map(([kind, x, y]) => [kind, kind === 1 ? null : x + 1, kind === 2 ? null : y + 1, kind === 1 ? b[y] : a[x]]);
    const oldBefore = ops.slice(0, from).filter((op) => op[0] !== 1).length, newBefore = ops.slice(0, from).filter((op) => op[0] !== 2).length;
    const hasOld = lines.some((ln) => ln[1] != null), hasNew = lines.some((ln) => ln[2] != null);
    hunks.push({ os: oldBefore + (hasOld ? 1 : 0), ns: newBefore + (hasNew ? 1 : 0), header: "", lines });
    c = end + 1;
  }
  return hunks;
}
function myers(a, b) {
  const n = a.length, m = b.length, max = n + m, off = max + 1;
  const replace = () => [...a.map((_, x) => [2, x, null]), ...b.map((_, y) => [1, null, y])];
  if (!n || !m)
    return replace();
  const v = new Int32Array(2 * max + 3), trace = [];
  let found = -1;
  for (let d = 0;d <= max && found < 0; d++) {
    if ((d + 1) * v.length > 1e7)
      return replace();
    trace.push(v.slice());
    for (let k = -d;k <= d; k += 2) {
      let x = k === -d || k !== d && v[off + k - 1] < v[off + k + 1] ? v[off + k + 1] : v[off + k - 1] + 1;
      let y = x - k;
      while (x < n && y < m && a[x] === b[y]) {
        x++;
        y++;
      }
      v[off + k] = x;
      if (x >= n && y >= m) {
        found = d;
        break;
      }
    }
  }
  const ops = [];
  let x = n, y = m;
  for (let d = found;d > 0; d--) {
    const vd = trace[d], k = x - y;
    const pk = k === -d || k !== d && vd[off + k - 1] < vd[off + k + 1] ? k + 1 : k - 1;
    const px = vd[off + pk], py = px - pk;
    while (x > px && y > py)
      ops.push([0, --x, --y]);
    if (pk === k + 1)
      ops.push([1, null, --y]);
    else
      ops.push([2, --x, null]);
  }
  while (x > 0 && y > 0)
    ops.push([0, --x, --y]);
  ops.reverse();
  for (let s = 0;s < ops.length; ) {
    if (!ops[s][0]) {
      s++;
      continue;
    }
    let e = s;
    while (e < ops.length && ops[e][0])
      e++;
    ops.splice(s, e - s, ...ops.slice(s, e).sort((p, q) => q[0] - p[0] || (p[1] ?? p[2]) - (q[1] ?? q[2])));
    s = e;
  }
  return ops;
}

// mx/diffview/page/hunks.ts
var STEP = 20;
function contentOf(f, texts) {
  return f.content ??= f.text != null ? texts[f.text] : applyHunks(texts[f.old], f.hunks) || [];
}
function hunkEnd(hk) {
  let { os: on, ns: nn } = hk;
  for (const ln of hk.lines) {
    if (ln[1] != null)
      on++;
    if (ln[2] != null)
      nn++;
  }
  return [on, nn];
}
function gapAbove(f, hi) {
  return f.hunks[hi].ns - (hi > 0 ? hunkEnd(f.hunks[hi - 1])[1] : 1);
}
function gapBelow(f, hi) {
  const to = hi + 1 < f.hunks.length ? f.hunks[hi + 1].ns : f.length != null ? f.length + 1 : 0;
  return Math.max(0, to - hunkEnd(f.hunks[hi])[1]);
}
function expandAbove(f, hi, n, texts) {
  n = Math.min(n, f.length != null ? gapAbove(f, hi) : 0);
  if (n <= 0)
    return 0;
  const content = contentOf(f, texts), hk = f.hunks[hi], off = hk.ns - hk.os, rows = [];
  for (let no = hk.ns - n;no < hk.ns; no++)
    rows.push([0, changed(f) ? no - off : null, no, content[no - 1]]);
  hk.lines.unshift(...rows);
  hk.ns -= n;
  hk.os -= n;
  return n;
}
function expandBelow(f, hi, n, texts) {
  n = Math.min(n, f.length != null ? gapBelow(f, hi) : 0);
  if (n <= 0)
    return 0;
  const content = contentOf(f, texts), hk = f.hunks[hi], [on, nn] = hunkEnd(hk);
  for (let i = 0;i < n; i++)
    hk.lines.push([0, changed(f) ? on + i : null, nn + i, content[nn + i - 1]]);
  return n;
}
var opensWhole = (f) => f.length != null && (!!f.before || f.hunks.some((_, hi) => gapAbove(f, hi) > 0 || gapBelow(f, hi) > 0));
function openWhole(f, was, texts) {
  f.before ??= structuredClone(f.hunks);
  f.hunks.forEach((_, hi) => expandAbove(f, hi, Infinity, texts));
  expandBelow(f, f.hunks.length - 1, Infinity, texts);
  return { h: was?.h ?? {}, all: true };
}
function closeWhole(f, was) {
  f.hunks.forEach((hk, hi) => Object.assign(hk, f.before[hi]));
  delete f.before;
  const h = was?.h ?? {};
  return Object.keys(h).length ? { h, all: false } : null;
}
function reopen(f, e, texts) {
  if (f.length == null)
    return;
  for (const [hi, [above, below]] of Object.entries(e.h || {})) {
    if (!f.hunks[+hi])
      continue;
    expandAbove(f, +hi, above, texts);
    expandBelow(f, +hi, below, texts);
  }
  if (e.all)
    openWhole(f, e, texts);
}
function widened(e, hi, above, below) {
  const [a, b] = e?.h[hi] ?? [0, 0];
  return { h: { ...e?.h, [hi]: [a + above, b + below] }, all: e?.all ?? false };
}
var nothingToOpen = (f) => !f.hunks.length ? "nothing to expand: this card has no lines" : f.status === "added" || f.status === "deleted" ? "nothing to expand: the diff already holds this whole file" : "nothing to expand: this page has no copy of the file (unreadable, or over the size limit, when it was rendered)";
function applyHunks(old, hunks, loose = false) {
  const out = [];
  let i = 0, drift = 0;
  for (const hk of hunks) {
    let placed = null;
    for (let fuzz = 0;fuzz <= (loose ? 2 : 0) && !placed; fuzz++)
      placed = placeHunk(old, hk, fuzz, loose ? drift : null, i);
    if (!placed)
      return false;
    drift = placed.start - placed.stated;
    while (i < placed.start)
      out.push(old[i++]);
    for (const [kind, , , text] of placed.lines) {
      if (kind !== 1)
        i++;
      if (kind !== 2)
        out.push(text);
    }
  }
  while (i < old.length)
    out.push(old[i++]);
  return out;
}
function placeHunk(old, hk, fuzz, drift, from) {
  let a = 0, b = hk.lines.length;
  while (a < fuzz && a < b && hk.lines[a][0] === 0)
    a++;
  while (b > a && hk.lines.length - b < fuzz && hk.lines[b - 1][0] === 0)
    b--;
  const lines = hk.lines.slice(a, b), want = lines.filter((ln) => ln[0] !== 1).map((ln) => ln[3]);
  const stated = (hk.lines.some((ln) => ln[1] != null) ? hk.os - 1 : hk.os) + a;
  const fits = (p) => p >= from && p + want.length <= old.length && want.every((t, k) => old[p + k] === t);
  let start = -1;
  if (drift == null)
    start = fits(stated) ? stated : -1;
  else
    for (let d = 0, at = stated + drift;d <= old.length && start < 0; d++)
      start = fits(at - d) ? at - d : d && fits(at + d) ? at + d : -1;
  return start < 0 ? null : { start, lines, stated };
}
function rowsOf(hunk, split) {
  const number = (side, no) => ({ kind: "number", ...no != null && { side, no } });
  const code = (ln, marks = []) => ({ kind: "code", text: ln[3], marks });
  return pairs(hunk).flatMap((pair) => {
    if ("both" in pair) {
      const [, on, nn] = pair.both;
      return [{ cells: split ? [number("old", on), code(pair.both), number("new", nn), code(pair.both)] : [number("old", on), number("new", nn), code(pair.both)] }];
    }
    const { del, add } = pair, [was, now] = del && add ? wordDiff(del[3], add[3]) : [[], []];
    if (split) {
      const half = (side, ln, no, marks, cls) => ln ? [{ ...number(side, no), cls }, { ...code(ln, marks), cls }] : [{ kind: "number" }, { kind: "code", cls: "none" }];
      return [{ cls: "split", cells: [...half("old", del, del && del[1], was, "del"), ...half("new", add, add && add[2], now, "add")] }];
    }
    return [
      ...del ? [{ cls: "del", cells: [number("old", del[1]), { kind: "number" }, code(del, was)] }] : [],
      ...add ? [{ cls: "add", cells: [{ kind: "number" }, number("new", add[2]), code(add, now)] }] : []
    ];
  });
}
function pairs(hunk) {
  const out = [];
  let dels = [], adds = [];
  const flush = () => {
    for (let k = 0;k < Math.max(dels.length, adds.length); k++)
      out.push({ del: dels[k] ?? null, add: adds[k] ?? null });
    dels = [];
    adds = [];
  };
  for (const ln of hunk.lines) {
    if (ln[0] === 2)
      dels.push(ln);
    else if (ln[0] === 1)
      adds.push(ln);
    else {
      flush();
      out.push({ both: ln });
    }
  }
  flush();
  return out;
}
function gapsOf(f, hi) {
  const above = gapAbove(f, hi), below = hi === f.hunks.length - 1 ? gapBelow(f, hi) : 0, known = f.length != null;
  return {
    above: above > 0 ? { lines: above, opens: !known ? [] : [
      ...hi > 0 ? [{ label: `↓ ${STEP}`, key: "]", hi: hi - 1, dir: 1, lines: STEP, holds: hi }] : [],
      { label: `↑ ${STEP}`, key: "[", hi, dir: -1, lines: STEP },
      { label: "⇕ all", key: "{", hi, dir: -1, lines: Infinity }
    ] } : null,
    below: below > 0 ? { lines: below, opens: !known ? [] : [
      { label: `↓ ${STEP}`, key: "]", hi, dir: 1, lines: STEP },
      { label: "⇕ all", key: "}", hi, dir: 1, lines: Infinity }
    ] } : null
  };
}
var joined = (f, hi) => hi > 0 && gapAbove(f, hi) === 0;

// mx/diffview/page/lens.ts
var historyIds = (sources) => sources.flatMap((s, si) => (s.commits ?? []).map((c) => `${si}:${c.short}`));
function clicked(ids, selected, anchor, id, by) {
  const next = new Set(by.ctrl ? selected : []);
  if (by.shift && anchor != null) {
    const [a, b] = [ids.indexOf(anchor), ids.indexOf(id)].sort((m, n) => m - n);
    ids.slice(a, b + 1).forEach((i) => next.add(i));
    return { selected: next, anchor };
  }
  if (by.ctrl && next.has(id))
    next.delete(id);
  else
    next.add(id);
  return { selected: next, anchor: id };
}
function stepped(ids, selected, dir) {
  const at = [...selected].map((id) => ids.indexOf(id)).sort((a, b) => a - b);
  return ids[!at.length ? dir > 0 ? 0 : ids.length - 1 : dir > 0 ? at.at(-1) + 1 : at[0] - 1] ?? null;
}
function fromHash(hash, ids) {
  const m = hash.match(/^#lens=(.+)$/);
  return new Set(m ? m[1].split(",").filter((id) => ids.includes(id)) : []);
}
var hashOf = (selected) => selected.size ? "#lens=" + [...selected].join(",") : "";
function lensOf(fileKey, many) {
  const m = fileKey.match(many ? /^@(\d+)\.([^:]+):(.*)$/ : /^@()([^:]+):(.*)$/);
  return m && { si: +m[1] || 0, name: m[2], path: m[3] };
}
function runSelection({ si, name }, ids) {
  const [a, b = a] = name.split("..").map((short) => ids.indexOf(`${si}:${short}`));
  return a < 0 || b < 0 ? null : new Set(ids.slice(a, b + 1));
}
var fileIn = (sources, { si, short, path }) => sources.find((s) => s.srcIndex === si && s.run.some((c) => c.short === short))?.files.find((f) => f.path === path || f.oldPath === path)?.key ?? null;
function lensView(sources, selected, texts, context = 3) {
  const many = sources.length > 1, runs = sources.flatMap((s, si) => runsOf((s.commits ?? []).flatMap((c, i) => selected.has(`${si}:${c.short}`) ? [i] : [])).map(([i, j]) => runSource(s, si, i, j, texts, context)));
  return viewOf(runs, (s, _, path) => `@${many ? s.srcIndex + "." : ""}${s.name}:${path}`);
}
function runsOf(picked) {
  const runs = [];
  for (const i of picked)
    runs.at(-1)?.[1] === i - 1 ? runs.at(-1)[1] = i : runs.push([i, i]);
  return runs;
}
function runSource(s, si, i, j, texts, context) {
  const run = s.commits.slice(i, j + 1), first = run[0], alone = i === j;
  return {
    label: s.label,
    kind: "lens",
    detail: alone ? first.subject : `${run.length} commits`,
    srcIndex: si,
    name: alone ? first.short : `${first.short}..${run.at(-1).short}`,
    ...s.root !== undefined && { root: s.root },
    run,
    files: alone ? ofOneCommit(s, first, texts) : composeRun(s, i, j, texts, context),
    commits: null
  };
}
function ofOneCommit(s, c, texts) {
  const files = structuredClone(c.files), version = versions2(s, texts);
  for (const f of files) {
    const lines = version(newKey(c, f));
    if ((f.status === "modified" || f.status === "renamed") && f.hunks.length && lines) {
      f.content = lines;
      f.length = lines.length;
    }
  }
  return files;
}
var newKey = (c, f) => f.status === "deleted" ? null : f.blobs[1] || `${c.short}:${f.path}`;
var VERSIONS = new WeakMap;
function versions2(s, texts) {
  const known = VERSIONS.get(s);
  if (known)
    return known;
  const producer = new Map, memo = new Map;
  for (const c of s.commits)
    for (const f of c.files) {
      const key = newKey(c, f);
      if (key && !producer.has(key))
        producer.set(key, f);
    }
  const version = (key) => {
    if (key == null)
      return false;
    const had = memo.get(key);
    if (had !== undefined)
      return had;
    memo.set(key, false);
    let v = false;
    const f = producer.get(key);
    if (key in texts)
      v = texts[key];
    else if (f) {
      const old = f.status === "added" ? [] : version(f.blobs[0]);
      v = !f.binary && Array.isArray(old) && applyHunks(old, f.hunks);
    }
    memo.set(key, v);
    return v;
  };
  VERSIONS.set(s, version);
  return version;
}
var OVERLAP = "These commits were made on different versions of this file, and their changes overlap, so the page cannot put them together. Select them one at a time to see each change.";
var TOO_BIG = "This file is over the size limit, so the page carries no text of it to combine these commits with. Select them one at a time to see each change.";
function composeRun(s, i, j, texts, context) {
  const version = versions2(s, texts);
  const chains = new Map;
  for (const c of s.commits.slice(i, j + 1))
    for (const f of c.files) {
      const was = f.status === "renamed" ? f.oldPath : f.path;
      const chain = chains.get(was) ?? { from: was, steps: [] };
      chains.delete(was);
      chain.steps.push({ c, f });
      chains.set(f.path, chain);
    }
  const files = [];
  for (const [path, { from, steps }] of chains) {
    const first = steps[0].f, last = steps.at(-1).f;
    let key = first.status === "added" ? null : first.blobs[0];
    const old = key == null ? null : version(key);
    let now = old, overlap = false;
    for (const { c, f } of steps) {
      if (f.status === "deleted") {
        now = null;
        key = null;
        continue;
      }
      if (f.status === "added" || key != null && key === f.blobs[0]) {
        key = newKey(c, f);
        now = version(key);
        continue;
      }
      key = null;
      if (now === false || f.binary) {
        now = false;
        continue;
      }
      now = applyHunks(now ?? [], f.hunks, true);
      if (now === false)
        overlap = true;
    }
    if (old === null && now === null)
      continue;
    const status = old === null ? "added" : now === null ? "deleted" : from !== path ? "renamed" : "modified";
    const f = {
      path: status === "deleted" ? from : path,
      oldPath: status === "renamed" ? from : null,
      status,
      mode: last.mode || "100644",
      adds: 0,
      dels: 0,
      binary: false,
      lang: last.lang ?? null,
      hunks: [],
      key: ""
    };
    if (old === false || now === false) {
      f.binary = steps.some((st) => st.f.binary);
      if (!f.binary)
        f.why = overlap ? OVERLAP : TOO_BIG;
    } else {
      f.hunks = diffHunks(old ?? [], now ?? [], context);
      if (!f.hunks.length && status === "modified")
        continue;
      for (const hk of f.hunks)
        for (const ln of hk.lines) {
          if (ln[0] === 1)
            f.adds++;
          if (ln[0] === 2)
            f.dels++;
        }
      if (f.hunks.length && status !== "added" && status !== "deleted") {
        f.content = now;
        f.length = now.length;
      }
    }
    files.push(f);
  }
  return files;
}

// mx/diffview/page/annotations.ts
var annKey = (kind, id) => (kind === "note" ? "a" : "c") + id;
var keyOf = (a) => annKey(a.kind, a.obj.id);
function placedNotes(notes, files) {
  const out = new Map;
  for (const n of notes) {
    const at = placeOf(n, files);
    if (at)
      out.set(at.fileKey, [...out.get(at.fileKey) ?? [], { ...n, ...at }]);
  }
  return out;
}
function placeOf(n, files) {
  if (n.whole)
    return { fileKey: WHOLE, hi: -1, side: "diff" };
  if (n.lensKey)
    return { fileKey: n.lensKey, hi: -1, side: "new" };
  const matches = files.filter((x) => (!n.source || x.s.root === n.source) && (x.f.path === n.path || x.f.path.endsWith("/" + n.path)));
  const side = n.side === "old" ? "old" : "new";
  const hunkOf = (x) => n.line == null ? -1 : x.f.hunks.findIndex((hk) => hk.lines.some((ln) => (side === "new" ? ln[2] : ln[1]) === n.line));
  const x = matches.find((m) => hunkOf(m) >= 0) ?? matches[0];
  return x ? { fileKey: x.f.key, hi: hunkOf(x), side } : null;
}
var isSeen = (r, n) => r.seen.get(n.id) === n.text;
var isResolved = (r, id) => r.verdict.get(id) ?? r.agentResolved.has(id);
var isFolded = (r, a) => a.kind === "note" ? isSeen(r, a.obj) : isResolved(r, a.obj.id);
var unseenNotes = (r, fileKey) => (r.notes.get(fileKey) ?? []).filter((n) => !isSeen(r, n)).length;
var openComments = (r) => r.comments.filter((c) => !isResolved(r, c.id)).length;
function seenToggled(r, n) {
  const seen = new Map(r.seen);
  isSeen(r, n) ? seen.delete(n.id) : seen.set(n.id, n.text);
  return seen;
}
function verdictToggled(r, id) {
  const verdict = new Map(r.verdict), want = !isResolved(r, id);
  want === r.agentResolved.has(id) ? verdict.delete(id) : verdict.set(id, want);
  return verdict;
}
function shownOn(r, c) {
  const lens = lensOf(c.fileKey, r.many);
  return !lens || r.lensed ? c.fileKey : `${lens.si}:${lens.path}`;
}
var commentsOn = (r, fileKey) => r.comments.filter((c) => shownOn(r, c) === fileKey);
var openOn = (r, fileKey) => commentsOn(r, fileKey).filter((c) => !isResolved(r, c.id)).length;
var strays = (r, files) => r.comments.filter((c) => lensOf(c.fileKey, r.many) && !isResolved(r, c.id) && !files.some((x) => x.f.key === shownOn(r, c)));
function threads(r, fileKey) {
  const all = [...(r.notes.get(fileKey) ?? []).map((obj) => ({ kind: "note", obj })), ...commentsOn(r, fileKey).map((obj) => ({ kind: "comment", obj }))];
  const parentOf = (a) => a.obj.re == null ? null : annKey(a.kind === "note" ? "comment" : "note", a.obj.re);
  const present = new Set(all.map(keyOf)), kids = new Map, roots = [];
  for (const a of all) {
    const p = parentOf(a);
    if (p && present.has(p))
      kids.set(p, [...kids.get(p) ?? [], a]);
    else
      roots.push(a);
  }
  const at = (a) => a.kind === "note" ? { hi: a.obj.hi, side: a.obj.side, start: a.obj.line || 0, end: a.obj.end || a.obj.line || 0 } : a.obj.fileKey !== fileKey ? { hi: -1, side: "file", start: 0, end: 0 } : { hi: a.obj.hi, side: a.obj.side, start: a.obj.start, end: a.obj.end };
  const byId = (a, b) => a.obj.id - b.obj.id;
  roots.sort((a, b) => at(a).hi - at(b).hi || at(a).start - at(b).start || (a.kind === b.kind ? byId(a, b) : a.kind === "note" ? -1 : 1));
  const out = [], done = new Set;
  const walk = (a, depth, root) => {
    if (done.has(keyOf(a)))
      return;
    done.add(keyOf(a));
    out.push({ ...a, fileKey, depth, ...at(root) });
    for (const k of (kids.get(keyOf(a)) ?? []).sort(byId))
      walk(k, depth + 1, root);
  };
  for (const root of roots)
    walk(root, 0, root);
  for (const a of all)
    walk(a, 0, a);
  return out;
}
var lineOf = (hk, side, end) => side === "hunk" ? null : hk.lines.findLast((ln) => {
  const no = side === "old" ? ln[1] : ln[2];
  return no != null && no <= end;
})?.[side === "old" ? 1 : 2] ?? null;
function arranged(f, anns) {
  const isTop = (a) => !f.hunks[a.hi];
  return {
    rows: anns.filter((a) => !isTop(a)).map((ann) => ({ ann, no: lineOf(f.hunks[ann.hi], ann.side, ann.end) })),
    top: anns.filter(isTop).map((ann) => ({ ann, orphan: ann.kind === "comment" && ann.depth === 0 && ann.obj.side !== "file" }))
  };
}
var signature = (r, fileKey) => JSON.stringify([
  commentsOn(r, fileKey).map((c) => [c.id, c.text, c.hi, c.side, c.start, c.end, c.re ?? null, isResolved(r, c.id)]),
  (r.notes.get(fileKey) ?? []).map((n) => isSeen(r, n))
]);
function listed(r, fileKeys, { kind = "all", withFolded = false } = {}) {
  return fileKeys.flatMap((key) => threads(r, key)).filter((a) => (kind === "all" || a.kind === kind) && (withFolded || !isFolded(r, a)));
}
function nextAnn(everything, ring, standing, dir, kind) {
  const order = new Map(everything.map((a, i) => [keyOf(a), i])), pos = (a) => order.get(keyOf(a));
  const here = (standing && order.get(annKey(standing.kind, standing.id))) ?? (dir > 0 ? -1 : everything.length);
  const ahead = ring.filter((a) => dir > 0 ? pos(a) > here : pos(a) < here);
  if (ahead.length)
    return dir > 0 ? ahead[0] : ahead.at(-1);
  if (!standing || standing.kind === kind)
    return null;
  const behind = ring.filter((a) => dir > 0 ? pos(a) < here : pos(a) > here);
  return (dir > 0 ? behind.at(-1) : behind[0]) ?? null;
}
function jump(typed, r, onScreen, ids) {
  const q = typed.trim().toLowerCase().replace(/^#/, ""), none = { none: `no ${q || "annotation"} on this page` };
  const ann = onScreen.find((a) => keyOf(a) === q);
  if (ann)
    return { ann };
  const [, kind, id] = q.match(/^([ac])(\d+)$/) ?? [];
  const obj = kind === "c" ? r.comments.find((c) => c.id === +id) : kind === "a" ? [...r.notes.values()].flat().find((n) => n.id === +id) : null;
  if (!obj)
    return none;
  const lens = lensOf(obj.fileKey, r.many), select = lens ? runSelection(lens, ids) : new Set;
  return select ? { select, ...none } : none;
}
var span = (start, end) => `L${start}${end && end !== start ? "–" + end : ""}`;
function refLabel(f, { side, start, end }) {
  if (side === "diff")
    return "the whole diff";
  return `${f.path} · ${side === "hunk" ? "hunk" : side === "file" ? "whole file" : `${side} ${span(start, end)}`}`;
}
var editorRef = (f, ref, re, id) => (id != null ? `C${id} · ` : "") + refLabel(f, ref) + (re != null ? ` · re A${re}` : "");
var commitsNamed = (name) => name === "worktree" ? "the uncommitted changes" : `${name.includes("..") ? "commits" : "commit"} ${name}`;
function writtenOn(c, many) {
  const where = c.side === "hunk" ? "a hunk" : c.side === "file" ? "the file" : `${c.side} ${span(c.start, c.end)}`;
  return `written on ${commitsNamed(lensOf(c.fileKey, many).name)}, at ${where}`;
}
function commentRef(r, c, shownAt, f, orphan) {
  const resolved = isResolved(r, c.id) ? " · resolved" : "";
  if (c.fileKey !== shownAt)
    return `C${c.id} · ${f.path} · ${writtenOn(c, r.many)}${resolved}`;
  return editorRef(f, c, c.re, c.id) + resolved + (orphan ? "  (these lines are no longer in the diff)" : "");
}
function noteRef(r, n, depth) {
  const where = n.re != null ? `re C${n.re}${depth ? "" : " (deleted)"}` : n.line == null ? "whole file" : `${n.side} ${span(n.line, n.end)}`;
  return `A${n.id} · ${where}${isSeen(r, n) ? " · seen" : ""}`;
}
var MOST_QUOTED = 12;
function excerptFor(f, { hi, side, start, end }) {
  if (side === "diff")
    return [];
  if (side === "file")
    return f.hunks.length ? [`+${f.adds} −${f.dels}`] : cardFacts(f);
  if (side === "hunk")
    return [f.hunks[hi].label];
  const out = f.hunks[hi].lines.flatMap((ln) => {
    const no = side === "old" ? ln[1] : ln[2];
    return no != null && no >= start && no <= end ? [["  ", "+ ", "- "][ln[0]] + ln[3]] : [];
  });
  return out.length > MOST_QUOTED ? [...out.slice(0, MOST_QUOTED), `… (+${out.length - MOST_QUOTED} more lines)`] : out;
}
var onAll = { fileKey: WHOLE, hi: -1, side: "diff", start: 0, end: 0 };
var onFile = (fileKey) => ({ fileKey, hi: -1, side: "file", start: 0, end: 0 });
function replyTo(r, n) {
  const t = threads(r, n.fileKey).find((a) => a.kind === "note" && a.obj.id === n.id);
  if (t.hi >= 0)
    return { fileKey: n.fileKey, hi: t.hi, side: t.side, start: t.start, end: t.end, re: n.id };
  return { ...n.fileKey === WHOLE ? onAll : onFile(n.fileKey), re: n.id };
}
function about(r, at) {
  if (at.picked)
    return at.picked;
  if (at.note)
    return replyTo(r, at.note);
  if (!at.fileKey)
    return null;
  return at.hi >= 0 && !at.closed ? { fileKey: at.fileKey, hi: at.hi, side: "hunk", start: 0, end: 0 } : onFile(at.fileKey);
}
var OPENING = "Anchor by excerpt; line numbers may have drifted. Once a comment is addressed, list it as " + '"resolved": ["C4"] in the --notes file and it stops coming back. ' + 'A note with "re": "C4" answers it in the page but does not resolve it.';
function commentsMarkdown(r, title, full) {
  const out = [`# review comments: ${title}`, "", OPENING, ""], said = new Set;
  const section = (comments, heading, label) => {
    if (comments.length)
      out.push(...heading, "");
    for (const c of comments) {
      said.add(c.id);
      out.push(`- **C${c.id}** · ${label(c)}${c.re != null ? ` · reply to your note A${c.re}` : ""}`);
      if (c.excerpt.length)
        out.push("  ```", ...c.excerpt.map((ln) => "  " + ln), "  ```");
      out.push("  " + c.text.replace(/\n/g, `
  `), "");
    }
  };
  const open = r.comments.filter((c) => !isResolved(r, c.id));
  const lines = (c) => `${c.side} line ${c.start}${c.end !== c.start ? "–" + c.end : ""}`;
  section(open.filter((c) => c.side === "diff"), ["## the whole diff"], () => "the whole diff");
  for (const { s, f } of full.all)
    section(open.filter((c) => c.fileKey === f.key).sort((a, b) => a.hi - b.hi || a.start - b.start), [`## ${s.label} · ${f.path}${changed(f) ? "" : " (untouched by the diff)"}`], (c) => c.side === "hunk" ? f.hunks[c.hi] ? `hunk ${f.hunks[c.hi].at}` : "hunk (from an earlier version of this diff)" : c.side === "file" ? "whole file" : lines(c));
  section(open.filter((c) => lensOf(c.fileKey, r.many)).sort((a, b) => a.fileKey.localeCompare(b.fileKey) || a.hi - b.hi || a.start - b.start), ["## on selected commits", "", "Written while the page showed only some commits' changes. Line numbers are the file's as those " + "commits left it, and the line may no longer be in the full diff."], (c) => {
    const { si, name, path } = lensOf(c.fileKey, r.many);
    return `${r.many ? full.sources[si].label + " · " : ""}${path} · ${c.side === "hunk" ? "hunk" : c.side === "file" ? "whole file" : lines(c)} · in ${commitsNamed(name)}`;
  });
  section(open.filter((c) => !said.has(c.id)), ["## comments from an earlier version of this diff (file no longer in range)"], (c) => c.fileKey.replace(/^\d+:/, "") + (c.side === "hunk" ? " · hunk" : c.side === "file" ? " · whole file" : ` · ${c.side} line ${c.start}`));
  const read = listed(r, [WHOLE, ...full.all.map((x) => x.f.key)], { kind: "note", withFolded: true }).filter((a) => isFolded(r, a) && !r.comments.some((c) => c.re === a.obj.id));
  if (read.length)
    out.push("## notes read, nothing needed", "", read.map((a) => `A${a.obj.id}`).join(", "), "");
  return out.join(`
`);
}

// mx/hub/page/view.ts
var h = (tag, props = {}, ...children) => ({ tag, props, children });
var kept = (xs) => xs.filter((x) => !!x);
var escaped = (words) => words.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);

// mx/diffview/page/icons.ts
var ICONS = {
  tree: '<rect width="18" height="18" x="3" y="3" rx="2"/><path d="M9 3v18"/>',
  split: '<rect width="18" height="18" x="3" y="3" rx="2"/><path d="M12 3v18"/>',
  wrap: '<path d="m16 16-3 3 3 3"/><path d="M3 12h14.5a1 1 0 0 1 0 7H13"/><path d="M3 19h6"/><path d="M3 5h18"/>',
  agent: '<path d="M12 8V4H8"/><rect width="16" height="12" x="4" y="8" rx="2"/><path d="M2 14h2"/><path d="M20 14h2"/><path d="M15 13v2"/><path d="M9 13v2"/>',
  commit: '<circle cx="12" cy="12" r="3"/><path d="M3 12h6"/><path d="M15 12h6"/>',
  comment: '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>',
  addComment: '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/><path d="M12 7v6"/><path d="M9 10h6"/>',
  copy: '<rect width="14" height="14" x="8" y="8" rx="2"/><path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2"/>',
  patch: '<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/><path d="M9 10h6"/><path d="M12 13V7"/><path d="M9 17h6"/>',
  patchComments: '<path d="m5 19-2 2V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2z"/><path d="M9 9h6"/><path d="M12 6v6"/><path d="M9 15h6"/>',
  terminal: '<path d="m4 17 6-6-6-6"/><path d="M12 19h8"/>',
  eye: '<path d="M2.062 12.348a1 1 0 0 1 0-.696 10.75 10.75 0 0 1 19.876 0 1 1 0 0 1 0 .696 10.75 10.75 0 0 1-19.876 0"/><circle cx="12" cy="12" r="3"/>',
  more: '<circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/><circle cx="5" cy="12" r="1"/>',
  check: '<path d="M20 6 9 17l-5-5"/>',
  back: '<path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/>',
  again: '<path d="M21 12a9 9 0 1 1-9-9c2.52 0 4.93 1 6.74 2.74L21 8"/><path d="M21 3v5h-5"/>',
  edit: '<path d="M21.174 6.812a1 1 0 0 0-3.986-3.987L3.842 16.174a2 2 0 0 0-.5.83l-1.321 4.352a.5.5 0 0 0 .623.622l4.353-1.32a2 2 0 0 0 .83-.497z"/><path d="m15 5 4 4"/>',
  trash: '<path d="M3 6h18"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6"/><path d="M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/>',
  reply: '<path d="M20 18v-2a4 4 0 0 0-4-4H4"/><path d="m9 17-5-5 5-5"/>',
  close: '<path d="M18 6 6 18"/><path d="m6 6 12 12"/>',
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M2 12h2M20 12h2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
  moon: '<path d="M20.5 14.5A8.5 8.5 0 0 1 9.5 3.5a8.5 8.5 0 1 0 11 11z"/>'
};
var icon = (name, cls = "") => h("svg", { className: `icon ${cls}`, viewBox: "0 0 24 24", "aria-hidden": "true", innerHTML: ICONS[name] });

// mx/diffview/page/markdown.ts
var spans = (s) => escaped(s).trim().replace(/`([^`]+)`/g, "<code>$1</code>").replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>").replace(/(^|\s)\*([^*\n]+)\*(?=[\s.,;:)]|$)/g, "$1<i>$2</i>");
var inline = (s, breaks = false) => "<p>" + spans(s).replace(/\n{2,}/g, "</p><p>").replace(/\n/g, breaks ? "<br>" : " ") + "</p>";
var BLOCK = /^(`{3,})[^`\n]*\n([\s\S]*?)\n?^\1`* *$|^(#{1,6}) +(.+?)(?: +#+)? *$|^(\|.*)\n\|[ :|-]+$((?:\n\|.*)*)/gm;
function blocks(text) {
  const row = (line, cell) => "<tr>" + line.trim().replace(/^\||(?<!\\)\|$/g, "").split(/(?<!\\)\|/).map((c) => `<${cell}>${spans(c.replaceAll("\\|", "|"))}</${cell}>`).join("") + "</tr>";
  const out = [];
  let at = 0;
  const words = (to) => {
    const s = text.slice(at, to);
    if (s.trim())
      out.push(inline(s, true));
  };
  for (const m of text.matchAll(BLOCK)) {
    const [all, fence, code, marks, heading, head, rows] = m;
    words(m.index);
    at = m.index + all.length;
    if (fence)
      out.push(`<pre>${escaped(code)}</pre>`);
    else if (marks) {
      const tag = `h${Math.min(marks.length + 2, 5)}`;
      out.push(`<${tag}>${spans(heading)}</${tag}>`);
    } else
      out.push(`<div class="table"><table><thead>${row(head, "th")}</thead><tbody>${rows.split(`
`).slice(1).map((r) => row(r, "td")).join("")}</tbody></table></div>`);
  }
  words();
  return out.join("");
}

// mx/diffview/page/parts.ts
var button = (cls, name, label, title, does, disabled = false) => h("button", { className: `btn ${cls}`, title, do: does, disabled }, icon(name), label);
var dismiss = (does) => h("button", { className: "rox", title: "dismiss", ariaLabel: "dismiss", do: does }, icon("close"));
var LETTER = { added: "A", deleted: "D", modified: "M", renamed: "R", untouched: "·" };
var stat = (f) => h("span", { className: `st ${f.status}`, title: f.status }, LETTER[f.status]);
function churnBar(adds, dels, max) {
  const w = churn(adds, dels, max);
  return h("span", { className: "churn", title: `+${adds} −${dels}`, style: `width:${w.width}px` }, h("i", { className: "ca", style: `width:${w.adds}%` }), h("i", { className: "cd", style: `width:${w.dels}%` }));
}
var plusMinus = (adds, dels) => h("span", { style: "white-space:nowrap" }, h("span", { className: "adds" }, `+${adds}`), " ", h("span", { className: "dels" }, `−${dels}`));
var clickCopy = (text, value, what) => h("button", { className: "root-copy", title: `${value}
click to copy ${what}`, do: { copy: value } }, text);
var copyButton = (command) => h("button", { className: "btn", title: "copy the command", do: { copy: command } }, icon("copy"), "copy");
var rootCopy = (s, text) => s.root ? clickCopy(text, s.root, "the path") : text;
var specOf = (s, generated) => s.kind === "paths" || s.spec.endsWith("..") ? `${s.spec}  # as rendered ${generated}` : s.spec;
var rangeCopy = (s, generated) => s.spec ? clickCopy(s.detail, specOf(s, generated), "the range") : s.detail;

// mx/diffview/page/boxes.ts
var placed = (a, atTop) => ({ style: `--depth:${a.depth}`, dataset: { ann: annKey(a.kind, a.obj.id) }, do: { arrive: a }, cls: atTop ? " file" : "" });
var boxOf = (a, f, at, shown) => a.kind === "note" ? noteBox(a, at.top, shown) : commentBox(a, f, at, shown);
function noteBox(a, atTop, { r, saves }) {
  const n = a.obj, seen = isSeen(r, n), { cls, ...props } = placed(a, atTop);
  return h("div", { ...props, className: `abox${seen ? " seen" : ""}${cls}` }, h("div", { className: "aref" }, ...kept([
    icon("agent"),
    h("span", {}, noteRef(r, n, a.depth)),
    saves && h("span", { className: "btns", dataset: { keys: "below" } }, button("reply", "reply", "reply", "answer this note (c)", { reply: n }), seen ? button("seen", "back", "mark unseen", "open it again (r)", { see: n }) : button("seen", "eye", "mark seen", "read, nothing to add: fold it away (r)", { see: n }))
  ])), h("div", { className: "atext", innerHTML: inline(n.text) }));
}
function commentBox(a, f, { top, orphan }, { r, saves, ids }) {
  const c = a.obj, elsewhere = c.fileKey !== a.fileKey, resolved = isResolved(r, c.id), { cls, ...props } = placed(a, top);
  return h("div", { ...props, className: `cbox${resolved ? " resolved" : ""}${cls}` }, h("div", { className: "cref" }, commentRef(r, c, a.fileKey, f, orphan)), h("div", { className: "ctext" }, c.text), h("div", { className: "cbtns", dataset: { keys: "below" } }, ...kept([
    elsewhere && toCommits(r, c, ids, { comment: c }),
    saves && (resolved ? button("resolve", "back", "unresolve", "open it again (r)", { resolve: c }) : button("resolve", "check", "resolve", "dealt with: fold it away and leave it out of the copy (r)", { resolve: c })),
    saves && !orphan && !elsewhere && button("edit", "edit", "edit", "edit this comment (e)", { edit: c }),
    saves && button("delete", "trash", "delete", "delete this comment (Backspace); it asks first, and u brings it back", { ask: a })
  ])));
}
function toCommits(r, c, ids, then = {}) {
  const select = runSelection(lensOf(c.fileKey, r.many), ids);
  return button("", "commit", "show those commits", select ? "the page as it was when this was written" : "those commits are no longer in the history", { select: select ?? new Set, ...then }, !select);
}
var question = (c) => h("span", { className: "ask" }, "delete this comment?", h("button", { className: "btn yes", do: { remove: c } }, icon("trash"), "delete", h("kbd", {}, "enter")), h("button", { className: "btn keep", do: { keep: true } }, "keep", h("kbd", {}, "esc")));
var straysBox = (strays, { r, ids }) => h("div", { className: "strays" }, h("div", { className: "label" }, "comments on files the full diff does not show"), ...strays.map((c) => h("div", { className: "cbox file", dataset: { ann: annKey("comment", c.id) } }, h("div", { className: "cref" }, `C${c.id} · ${lensOf(c.fileKey, r.many).path} · ${writtenOn(c, r.many)}`), h("div", { className: "ctext" }, c.text), h("div", { className: "cbtns" }, toCommits(r, c, ids)))));
var editor = (ref, existing, f) => {
  const re = existing ? existing.re : ref.re, atFile = ref.side === "file";
  return h("div", { className: `cbox${atFile ? " file" : ""}`, dataset: {
    editing: "1",
    fileKey: ref.fileKey,
    hi: ref.hi,
    side: ref.side,
    start: ref.start,
    end: ref.end,
    ...re != null && { re },
    ...existing && { existingId: existing.id }
  } }, h("div", { className: "cref" }, editorRef(f, ref, re, existing?.id)), h("textarea", { placeholder: "a comment for the agent that wrote this" }), h("div", { className: "cbtns" }, ...kept([
    existing && button("", "trash", "delete", "delete this comment", "delete"),
    button("cancel", "close", "cancel", "leave it as it was (Esc)", "cancel"),
    button("solid save", "check", "save", "save the comment (Ctrl+Enter)", "save")
  ])));
};

// mx/diffview/page/highlight.ts
function just(hljs2) {
  const STRING = { className: "string", variants: [
    { begin: /"""/, end: /"""/ },
    { begin: /'''/, end: /'''/ },
    { begin: /"/, end: /"/, contains: [hljs2.BACKSLASH_ESCAPE] },
    { begin: /'/, end: /'/ },
    { begin: /`/, end: /`/ }
  ] };
  return {
    name: "just",
    keywords: { keyword: "if else", literal: "true false" },
    contains: [
      { begin: /^[ \t]+(?=\S)/, end: /$/, subLanguage: "bash" },
      hljs2.HASH_COMMENT_MODE,
      { className: "meta", begin: /^\[/, end: /\]/, contains: [STRING] },
      { className: "keyword", begin: /^(?:set|alias|export|unexport|import|mod)(?=[\s?])/ },
      { className: "variable", begin: /^[A-Za-z_][\w-]*(?=\s*:=)/ },
      { className: "title", begin: /^@?[A-Za-z_][\w-]*(?=[\s:])/ },
      { className: "template-variable", begin: /\{\{/, end: /\}\}/, contains: [STRING] },
      STRING
    ]
  };
}
function highlighted(hljs2, text, lang) {
  text = text.replace(/\r$/, "").replace(/\r/g, " ");
  if (text && hljs2 && lang && hljs2.getLanguage(lang)) {
    try {
      return hljs2.highlight(text, { language: lang, ignoreIllegals: true }).value;
    } catch (e) {}
  }
  return escaped(text);
}
function marked(markup, parts) {
  if (!parts.length)
    return markup;
  let pos = 0;
  return markup.split(/(<[^>]*>)/).map((piece) => {
    if (piece.startsWith("<"))
      return piece;
    const chars = piece.match(/&[^;]+;|[^]/g) ?? [], from = pos;
    pos += chars.length;
    const words = (x, y) => chars.slice(x, y).join("");
    let out = "", done = 0;
    for (const [s, e] of parts) {
      const a = Math.max(s, from) - from, b = Math.min(e, pos) - from;
      if (a >= b)
        continue;
      out += `${words(done, a)}<mark>${words(a, b)}</mark>`;
      done = b;
    }
    return out + words(done);
  }).join("");
}

// mx/diffview/page/cards.ts
var counts = (comments, notes) => [
  h("span", { className: `ccount${comments ? "" : " hidden"}` }, icon("comment"), h("span", {}, String(comments))),
  h("span", { className: `acount${notes ? "" : " hidden"}`, title: "agent notes not yet marked seen" }, icon("agent"), h("span", {}, String(notes)))
];
function cardHead(f, on) {
  const dir = dirOfPath(f.path);
  return h("div", { className: "fhead" }, ...kept([
    stat(f),
    h("span", { className: "path", title: f.path }, ...kept([f.oldPath && h("span", {}, f.oldPath + " → "), h("span", {}, dir), h("b", {}, f.path.slice(dir.length))])),
    changed(f) && churnBar(f.adds, f.dels, on.churnMax),
    !changed(f) ? h("span", { className: "dim" }, "untouched · here because a note points at it") : f.image && !f.hunks.length ? h("span", { className: "dim mono", style: "font-size:12px;white-space:nowrap" }, sizeChange(f)) : plusMinus(f.adds, f.dels),
    ...counts(on.comments, on.notes),
    h("span", { className: "spacer" }),
    h("span", { className: "pos" }),
    changed(f) && h("label", {}, h("input", { type: "checkbox", checked: on.viewed }), h("span", {}, "viewed"))
  ]));
}
var noLines = (f) => f.why || cardFacts(f)[0];
var roomFor = (f) => Math.min(600, 24 * f.hunks.reduce((n, hk) => n + hk.lines.length, 4));
function hunkBodies(f, twoColumns, code) {
  const split = twoColumns && changed(f), cols = split ? 4 : 3;
  const gap = (g) => g && h("tr", { className: "gap" }, h("td", { colSpan: cols }, `⋯ ${g.lines} unchanged lines`, ...g.opens.map((o) => h("button", { dataset: { opens: `${o.key} ${f.key}:${o.hi}` }, do: o }, o.label))));
  return f.hunks.map((hk, hi) => {
    const { above, below } = gapsOf(f, hi);
    return h("tbody", { className: "hunk", dataset: { key: f.key, hi, cols } }, ...kept([
      gap(above),
      h("tr", { className: `hunkhdr${joined(f, hi) ? " joined" : ""}` }, h("td", { colSpan: cols }, hk.label)),
      ...rowsOf(hk, split).map((row) => h("tr", row.cls ? { className: row.cls } : {}, ...row.cells.map((c) => cell(c, code)))),
      gap(below)
    ]));
  });
}
function cell({ kind, cls, side, no, text, marks }, code) {
  if (kind === "code")
    return h("td", { className: kept(["code", cls]).join(" "), ...text !== undefined && { innerHTML: marked(code(text), marks ?? []) } });
  return h("td", { className: kept(["no", cls]).join(" "), ...no != null && { dataset: { side, no }, title: "comment on this line; drag over several for a range" } }, ...no != null ? [String(no)] : []);
}
function imageBlock(f, slider, limit) {
  const both = SIDES.every((s) => f.image[s]);
  const version = (side) => {
    const v = f.image[side];
    return v && h("div", { className: `imgside ${side}`, dataset: { side } }, ...kept([both && h("div", { className: "imglabel" }, side), h("div", { className: "imgframe" }, v.src ? h("div", { className: "imgcanvas" }, h("img", {
      src: v.src,
      alt: `${side} version of ${f.path}`,
      draggable: false,
      title: "click: zoom in here ⇄ fit · Ctrl+scroll or pinch: zoom · drag or scroll: move both versions"
    }), h("div", { className: "imgghost" })) : h("div", { className: "imgmiss" }, missing(v, limit)))]));
  };
  return h("div", { className: `imgblock${changed(f) ? "" : " untouched"}`, dataset: { key: f.key } }, h("div", { className: "imgmeta" }, ...kept([
    h("span", { className: "imgdims" }),
    h("span", { className: "imgzoom" }),
    both && h("span", { className: "pills" }, ...VIEW_NAMES.map((view) => h("button", { className: "pill", dataset: { view }, title: "the view for every image on the page", do: view }, view)))
  ])), h("div", { className: "imgscroll" }, h("div", { className: "imgview" }, ...kept(SIDES.map(version)))), h("div", { className: "imgslider" }, h("span", {}, "old"), h("input", { type: "range", min: "0", max: "100", value: String(slider), ariaLabel: "from the old version to the new" }), h("span", {}, "new")));
}
function tree(files, si, viewed, churnMax) {
  const section = files.every(changed);
  const drawn = (d) => h("div", {}, ...d.files.map((f) => h("div", { className: `tree-file${viewed.has(f.key) ? " viewed" : ""}`, dataset: { key: f.key }, title: f.path, do: { file: f.key } }, stat(f), h("span", { className: "nm" }, f.path.split("/").pop()), churnBar(f.adds, f.dels, churnMax))), ...d.dirs.flatMap((kid) => {
    const fold = { si, changed: section, dir: kid.dir };
    return [h("div", { className: "tree-dir", dataset: { fold: foldKey(fold) }, do: { fold } }, kid.name + "/"), h("div", { className: "tree-kids" }, drawn(kid))];
  }));
  return drawn(treeOf(files));
}

// mx/diffview/page/following.ts
var baseOf = (path) => path.match(/^\/h\/[^/]+/)?.[0] ?? "";
var relayed = (ev, base) => ev.url ? { ...ev, url: base + ev.url } : ev;
var NOTHING = { follow: false, look: false, watch: null, newer: false };
function heard(ev, page) {
  if (ev.type === "code")
    return { ...NOTHING, newer: (ev.base ?? page.base) === page.base && !!ev.diffview && ev.diffview !== page.code };
  if (ev.type === "again" || ev.type === "reached")
    return { ...NOTHING, follow: true, look: page.watched };
  if (ev.type !== "page" || decodeURIComponent(ev.url) !== decodeURIComponent(page.path))
    return NOTHING;
  return { ...NOTHING, follow: !!ev.saved, watch: page.watched ? ev.watch ?? null : null };
}
var newerBuild = (watch, generated) => watch.alive && !!watch.g && watch.g !== generated;

// mx/diffview/page/motion.ts
function stopsOf(hunks, { hidden, closed, folded }) {
  const out = [];
  let last = null;
  hunks.forEach(({ x }, i) => {
    if (hidden(x.f.key))
      return;
    const fold = foldHolding(folded, x), unit = fold ? "fold " + foldKey(fold) : closed(x.f.key) ? "file " + x.f.key : null;
    if (unit === null || unit !== last)
      out.push(i);
    last = unit;
  });
  return out;
}
function step(hunks, stops, from, dir, by) {
  if (from < 0)
    return (dir > 0 ? stops[0] : stops.at(-1)) ?? null;
  const unit = (i) => {
    const { x } = hunks[i];
    return by === "hunk" ? i : by === "file" ? x.f.key : foldKey(foldOf(x));
  };
  const next = (dir > 0 ? stops.filter((i) => i > from) : stops.filter((i) => i < from).reverse()).find((i) => unit(i) !== unit(from));
  return next === undefined ? null : stops.find((i) => unit(i) === unit(next));
}
function pageOn({ top, bottom, under, height }, dir) {
  const page = Math.max(40, (height - under) * 0.85);
  if (dir > 0 && bottom > height + 1)
    return Math.min(page, bottom - height);
  if (dir < 0 && top < under - 1)
    return -Math.min(page, under - top);
  return null;
}
var arriveBy = ({ top, bottom, under, height }) => bottom - top <= height - under ? "center" : top - under;
var isDrag = (from, to) => Math.hypot(to[0] - from[0], to[1] - from[1]) > 4;
function firstLine(rows) {
  const tries = [(r) => r.edited && r.seen, (r) => r.seen, (r) => r.edited];
  return tries.map((is) => rows.findIndex(is)).find((i) => i >= 0) ?? 0;
}
var moved = (c, dir) => Math.max(0, Math.min(c.cur + dir, c.rows.length - 1));
function picked({ rows, cur, anchor }) {
  const [a, b] = [anchor ?? cur, cur].sort((m, n) => m - n), of = rows.slice(a, b + 1);
  const side = of.some((r) => r.side === "new") ? "new" : "old", nos = of.filter((r) => r.side === side).map((r) => r.no);
  return { side, start: Math.min(...nos), end: Math.max(...nos) };
}
var LEAVABLE = ["typing", "filter", "asked", "lines", "tree", "history", "annotation", "focus"];
var innermost = (open) => LEAVABLE.find((what) => open[what]) ?? null;

// mx/diffview/page/patch.ts
function patchOf(view, r, title, annotated, notes) {
  const showing = (a) => !isFolded(r, a) && (a.kind === "comment" || notes);
  const on = (key) => annotated ? threads(r, key).filter(showing) : [], top = on(WHOLE).flatMap(asText);
  return [
    ...annotated ? [`# ${title}`, '# "## C4" opens a reviewer comment, "## A3" an agent note, its text on the # lines after it; each sits under the line it is about.', ""] : [],
    ...top.length ? [...top, ""] : [],
    ...view.sources.flatMap((s) => [
      ...view.sources.length > 1 || r.lensed ? [`# ${s.label} · ${s.detail}`, ""] : [],
      ...s.files.flatMap((f) => {
        const anns = on(f.key);
        return changed(f) || anns.length ? fileDiff(f, anns) : [];
      })
    ])
  ].join(`
`) + `
`;
}
var TAG = [" ", "+", "-"];
function fileDiff(f, anns) {
  const from = f.oldPath || f.path, out = [`diff --git a/${from} b/${f.path}`];
  if (f.status === "renamed")
    out.push(`rename from ${from}`, `rename to ${f.path}`);
  if (f.status === "added")
    out.push(`new file mode ${f.mode}`);
  if (f.status === "deleted")
    out.push(`deleted file mode ${f.mode}`);
  if (!changed(f))
    out.push("# untouched by the diff; here for the notes on it");
  if (f.binary)
    out.push(`Binary files a/${from} and b/${f.path} differ`);
  else if (f.hunks.length)
    out.push(f.status === "added" ? "--- /dev/null" : `--- a/${from}`, f.status === "deleted" ? "+++ /dev/null" : `+++ b/${f.path}`);
  out.push(...anns.filter((a) => !f.hunks[a.hi]).flatMap(asText));
  f.hunks.forEach((hk, hi) => {
    const range = (start, n) => n === 1 ? `${start}` : `${start},${n}`;
    const olds = hk.lines.filter((ln) => ln[1] != null).length, news = hk.lines.filter((ln) => ln[2] != null).length;
    const at = (a) => a.side === "hunk" ? -1 : hk.lines.findLastIndex((ln) => {
      const no = a.side === "old" ? ln[1] : ln[2];
      return no != null && no <= a.end;
    });
    const after = Map.groupBy(anns.filter((a) => a.hi === hi), at), texts = (i) => (after.get(i) ?? []).flatMap(asText);
    out.push(`@@ -${range(hk.os, changed(f) ? olds : news)} +${range(hk.ns, news)} @@${hk.header ? " " + hk.header : ""}`, ...texts(-1));
    hk.lines.forEach((ln, i) => out.push(TAG[ln[0]] + ln[3], ...texts(i)));
  });
  return out;
}
function asText(a) {
  const where = a.side === "diff" ? "the whole diff" : a.kind === "note" ? a.obj.line == null ? "whole file" : `${a.obj.side} ${span(a.obj.line, a.obj.end)}` : a.obj.side === "hunk" ? "hunk" : a.obj.side === "file" ? "whole file" : `${a.obj.side} ${span(a.obj.start, a.obj.end)}`;
  const [letter, who, other] = a.kind === "note" ? ["A", "agent", "C"] : ["C", "reviewer", "A"];
  return [`## ${letter}${a.obj.id} · ${who} · ${where}${a.obj.re != null ? ` · re ${other}${a.obj.re}` : ""}`, ...a.obj.text.split(`
`).map((l) => "#  " + l)];
}

// mx/diffview/page/review.ts
var reviewOf = (file) => ({
  comments: structuredClone(file.comments ?? []),
  verdict: new Map(file.verdict ?? []),
  seen: new Map(file.seen ?? []),
  nextId: file.nextId || 1
});
var fileOf = (r) => ({ comments: structuredClone(r.comments), nextId: r.nextId, verdict: [...r.verdict], seen: [...r.seen] });
var same = (a, b) => a.fileKey === b.fileKey && a.hi === b.hi && a.side === b.side && a.start === b.start && a.end === b.end && a.text === b.text && (a.re ?? null) === (b.re ?? null);
function merged(landed, mine, theirs) {
  const byId = (r) => new Map(r.comments.map((c) => [c.id, c]));
  const was = byId(landed), here = byId(mine), there = byId(theirs);
  const out = new Map, renamed = new Map, dropped = [];
  let next = Math.max(theirs.nextId, mine.nextId);
  for (const t of theirs.comments) {
    const m = here.get(t.id), w = was.get(t.id);
    if (w) {
      if (!m)
        continue;
      out.set(t.id, same(m, w) ? Object.assign(m, t) : Object.assign(m, t, { text: m.text, start: m.start, end: m.end, excerpt: m.excerpt }));
    } else
      out.set(t.id, m && same(m, t) ? Object.assign(m, t) : t);
  }
  for (const c of mine.comments) {
    const w = was.get(c.id);
    if (w) {
      if (!same(c, w) && !there.has(c.id))
        dropped.push(c.id);
      continue;
    }
    if (out.get(c.id) === c)
      continue;
    if (out.has(c.id)) {
      while (out.has(next))
        next++;
      renamed.set(c.id, next);
      c.id = next++;
    }
    out.set(c.id, c);
    next = Math.max(next, c.id + 1);
  }
  const marks = (mine, was, held, idOf = (id) => id) => {
    const all = new Map(held);
    for (const id of new Set([...mine.keys(), ...was.keys()]))
      if (mine.get(id) !== was.get(id))
        mine.has(id) ? all.set(idOf(id), mine.get(id)) : all.delete(idOf(id));
    return all;
  };
  const comments = [...out.values()], says = [
    ...renamed.size ? [[...renamed].map(([from, to]) => `C${from} is now C${to}`).join(", ") + ": another page took the number first"] : [],
    ...dropped.length ? [`your edit of ${dropped.map((id) => "C" + id).join(", ")} was dropped: another page deleted it`] : []
  ];
  return { renamed, says: says.length ? says.join(". ") : null, review: {
    comments,
    nextId: Math.max(next, ...comments.map((c) => c.id + 1)),
    verdict: marks(mine.verdict, landed.verdict, theirs.verdict, (id) => renamed.get(id) ?? id),
    seen: marks(mine.seen, landed.seen, theirs.seen)
  } };
}

// mx/diffview/page/saving.ts
var parsed = (store, key) => {
  try {
    return JSON.parse(store.getItem(key));
  } catch (e) {
    return null;
  }
};
var RETRY_MS = 3000;
function saving(world, page) {
  let review = reviewOf({}), landed = reviewOf({});
  let since = null;
  let lastSent = 0, newest = 0, inFlight = 0, copyRefused = false;
  let stopRetrying = null;
  let taking = null, takeAgain = false;
  const copy = () => parsed(world.store, page.copyKey);
  const dropCopy = () => {
    try {
      world.store.removeItem(page.copyKey);
    } catch (e) {}
  };
  const merge = (file) => {
    const m = merged(landed, review, reviewOf(file));
    review = m.review;
    landed = reviewOf(file);
    since = file.savedAt ?? null;
    if (m.says)
      world.say(m.says);
    return m;
  };
  function persist() {
    lastSent = Math.max(world.now(), lastSent + 1);
    const file = { savedAt: lastSent, writer: page.writer, since, ...fileOf(review) };
    try {
      world.store.setItem(page.copyKey, JSON.stringify({ ...file, landed: fileOf(landed) }));
    } catch (e) {
      if (!copyRefused)
        world.say("the browser refused to keep a copy of this review (storage full?); the file is the only one");
      copyRefused = true;
    }
    inFlight++;
    world.write(file).then((status) => {
      if (status === 409)
        return take().then(persist);
      if (status < 200 || status > 299)
        throw new Error(String(status));
      land(file);
      if (stopRetrying) {
        stopRetrying();
        stopRetrying = null;
        world.works(true);
      }
    }).catch(() => {
      stopRetrying ??= world.every(RETRY_MS, persist);
      world.works(false);
    }).finally(() => {
      inFlight--;
    });
  }
  function land(file) {
    if (file.savedAt < newest)
      return;
    newest = since = file.savedAt;
    landed = reviewOf(file);
    if (copy()?.savedAt === file.savedAt)
      dropCopy();
  }
  function take() {
    if (taking) {
      takeAgain = true;
      return taking;
    }
    const then = newest;
    return taking = world.read().then((file) => {
      if (newest !== then)
        takeAgain = true;
      else if (file && file.savedAt !== since)
        world.merging(() => merge(file));
    }).finally(() => {
      taking = null;
      if (takeAgain) {
        takeAgain = false;
        take();
      }
    });
  }
  return {
    get review() {
      return review;
    },
    get stuck() {
      return !!stopRetrying;
    },
    load(file, baked, saves) {
      const held = saves ? copy() : null;
      if (held && !(file && file.savedAt === held.savedAt)) {
        review = reviewOf(held);
        landed = reviewOf(held.landed ?? {});
        since = held.since ?? null;
        if (file)
          merge(file);
        return { unsaved: true, from: file ?? held };
      }
      if (held)
        dropCopy();
      const from = file ?? baked ?? {};
      review = reviewOf(from);
      landed = reviewOf(from);
      since = file?.savedAt ?? null;
      return { unsaved: false, from };
    },
    persist,
    follow() {
      if (!inFlight && !stopRetrying)
        take();
    }
  };
}
async function serverSaves(health, wait) {
  for (let tries = 0;tries < 10; tries++) {
    try {
      const res = await health();
      if (res.status < 500)
        return res.ok && (await res.json().catch(() => null))?.saves === true;
    } catch (e) {}
    await wait();
  }
  return false;
}

// mx/diffview/page/reading.ts
var reading = (store, key) => {
  const kept = () => {
    const r = parsed(store, key);
    return r && typeof r === "object" ? r : null;
  };
  const marks = (r) => ({ viewed: new Set(r.viewed ?? []), expand: new Map(r.expand ?? []) });
  const keep = (m) => {
    try {
      store.setItem(key, JSON.stringify({ viewed: [...m.viewed], expand: [...m.expand] }));
    } catch (e) {}
  };
  return {
    load(file) {
      const here = kept();
      if (here)
        return marks(here);
      const taken = marks(file);
      if (taken.viewed.size || taken.expand.size)
        keep(taken);
      return taken;
    },
    change(mine, change) {
      const here = kept(), m = marks({ viewed: here?.viewed ?? [...mine.viewed], expand: here?.expand ?? [...mine.expand] });
      change(m);
      keep(m);
      return m.viewed;
    },
    changedElsewhere(viewed) {
      const here = kept(), now = new Set(here?.viewed ?? []);
      return !here || now.size === viewed.size && [...now].every((k) => viewed.has(k)) ? null : now;
    }
  };
};

// mx/diffview/page/sections.ts
var isRun = (s) => s.kind === "lens";
function heading(s, churnMax, generated) {
  const { adds, dels } = sums(s.files), size = [churnBar(adds, dels, churnMax), plusMinus(adds, dels)];
  if (isRun(s))
    return [h("div", { className: "src-hdr" }, h("h2", { className: "mono" }, rootCopy(s, s.name)), h("span", { className: "dim" }, s.run.length > 1 ? `${s.run.length} commits, as one diff` : s.label), ...size), messages(s.run)];
  return [h("div", { className: "src-hdr" }, h("h2", {}, rootCopy(s, s.label)), h("span", { className: "dim mono" }, rangeCopy(s, generated)), ...size, ...s.commits ? [h("span", { className: "dim" }, `${s.commits.length} commits`)] : [])];
}
function messages(run) {
  const [c] = run;
  if (run.length === 1)
    return h("div", { className: "src-msg" }, ...kept([
      h("div", { className: "subj" }, c.subject),
      c.author && h("div", { className: "dim mono" }, `${c.author} · ${c.date.replace("T", " ").slice(0, 16)}`),
      c.body && h("div", { className: "body" }, c.body)
    ]));
  return h("div", { className: "src-msg" }, ...run.map((c) => {
    const line = h("div", { className: `line${c.body ? " has-body" : ""}`, ...c.body && { do: "unfold" } }, h("span", { className: "fold" }), h("span", { className: "mono dim" }, c.short + "  "), h("span", { className: "t" }, c.subject));
    return c.body ? h("div", { className: "item" }, line, h("div", { className: "body" }, c.body)) : line;
  }));
}
function treeSections(s, generated) {
  if (isRun(s))
    return [{ heading: h("div", { className: "src" }, rootCopy(s, s.name), h("span", { className: "mono" }, s.detail)), files: s.files }];
  const untouched = s.files.filter((f) => !changed(f));
  return [
    { heading: h("div", { className: "src" }, rootCopy(s, s.label), h("span", { className: "mono" }, rangeCopy(s, generated))), files: s.files.filter(changed) },
    ...untouched.length ? [{ heading: h("div", { className: "src", title: "files the diff does not touch, shown because an agent note points at them" }, "untouched · noted"), files: untouched }] : []
  ];
}
var commitDay = (iso) => new Date(iso).toLocaleDateString("en", { weekday: "short", month: "short", day: "numeric" });
var commitTime = (iso) => iso ? new Date(iso).toLocaleTimeString("en", { hour: "2-digit", minute: "2-digit", hourCycle: "h23" }) : "";
var count = (cls, sign, n) => h("span", { className: cls + (n ? "" : " zero") }, sign + n);
var plural = (n) => `commit${n === 1 ? "" : "s"}`;
function history2(sources) {
  const n = sources.reduce((n, s) => n + (s.commits?.length ?? 0), 0);
  return [
    h("div", { className: "hist-top" }, h("span", { className: "label" }, `${n} ${plural(n)}, oldest first`), h("button", { className: "rox", style: "position:static", title: "close the history", ariaLabel: "close the history", do: "close" }, icon("close"))),
    h("div", { className: "hist-hint" }, "Click a commit to see its changes. Ctrl-click adds or removes one, Shift-click selects a range."),
    ...sources.flatMap((s, si) => {
      if (!s.commits?.length)
        return [];
      const max = Math.max(1, ...s.commits.flatMap((c) => c.files.map((f) => f.adds + f.dels)));
      let day = "";
      return [...sources.length > 1 ? [h("div", { className: "label", style: "margin:12px 4px 4px" }, s.label)] : [], ...s.commits.flatMap((c) => {
        const was = day;
        if (c.date)
          day = commitDay(c.date);
        return [...day !== was ? [h("div", { className: "hist-day" }, day)] : [], commitRow(c, si, max)];
      })];
    })
  ];
}
function commitRow(c, si, max) {
  const id = `${si}:${c.short}`;
  return h("div", { className: `hc${c.short === "worktree" ? " wt" : ""}`, dataset: { id }, do: { select: id } }, ...kept([
    h("div", { className: "hc-head" }, c.body ? h("button", { className: "fold", title: "show the whole commit message", do: "unfold" }) : h("span", { className: "fold" }), h("span", { className: "sha" }, c.short), h("span", { className: "subj", title: c.subject }, c.subject), h("span", { className: "when", title: c.date }, commitTime(c.date))),
    c.body && h("div", { className: "hc-body" }, c.body),
    h("div", { className: "hc-files" }, ...c.files.map((f) => {
      const dir = dirOfPath(f.path);
      return h("div", { className: "hc-file", title: (f.oldPath ? f.oldPath + " → " : "") + f.path, do: { file: id, si, short: c.short, path: f.path } }, stat(f), h("span", { className: "hc-p" }, ...kept([dir && h("span", { className: "d" }, dir), h("b", {}, f.path.slice(dir.length))])), count("adds", "+", f.adds), count("dels", "−", f.dels), churnBar(f.adds, f.dels, max));
    }))
  ]));
}
var widest = (sources, of) => String(Math.max(0, ...sources.flatMap((s) => (s.commits ?? []).flatMap((c) => c.files.map((f) => f[of]))))).length + 1;
var lensBar = (selected, commits) => h("div", { className: "lensbar" }, h("span", {}, h("b", {}, `${selected} of ${commits} ${plural(commits)} selected.`), ` Below are only ${selected === 1 ? "its" : "their"} changes. A comment written here shows on its file in the full diff too; the agent's notes on the full diff stay there.`), button("", "back", "full diff", "back to every change (H)", "full"));
var banner = (cls, strong, ...words) => h("div", { className: `readonly ${cls}` }, h("strong", {}, strong), ...words, dismiss("dismiss"));
var readOnly = (http, key) => http ? banner("", "read-only", ", served by a server that does not save comments: it shows the ones saved and takes no new ones.") : banner("", "read-only", ", opened as a file. To comment, run ", h("code", {}, `diffview --serve ${key}`), " and open the page it prints.");
var notSaving = (key) => banner("savefail", "not saving", ": the container hub stopped answering. What you type stays in this browser and is saved once the hub is back; reload only after that. Start it again with ", h("code", {}, `diffview --serve ${key}`), copyButton(`diffview --serve ${key}`), ", and this page saves everything back on its own. Or press ", h("code", {}, "y"), " to copy your comments out.");
var notFollowing = (gone, restart) => banner("watchgone", "not following its sources.", ...gone ? [" A repo this page was read from has been removed, so this page is final; comments still save."] : [" The diffview watcher that rebuilt this page has stopped; comments still save. Start it again with ", h("code", {}, restart), copyButton(restart), " and the page catches up."]);
var nothingHere = (lensed) => lensed ? "the selected commits undo each other, so together they change nothing" : "no changes in the sources yet. The page regenerates when they appear";
function tool(id, press, name, what, more, { count = false, end = false, rank } = {}) {
  return h("span", { className: `tool${end ? " end" : ""}`, ...rank && { dataset: { fold: rank } } }, h("button", { className: "icon-button", id, ariaLabel: what, do: { press } }, ...press === "scheme" ? [icon("sun", "sun"), icon("moon", "moon")] : [icon(name)], ...count ? [h("span", { className: "count" })] : []), h("div", { className: "tip", role: "tooltip" }, h("p", {}, what), ...more ? [h("p", {}, more)] : []));
}
function bar(data, commits, modes) {
  const specs = data.sources.filter((s) => s.spec).map((s) => specOf(s, data.generated)), copies = clickCopy(data.title, specs.join(`
`), "the ranges");
  const title = specs.length ? { ...copies, props: { ...copies.props, title: `${data.title}

${copies.props.title}` } } : data.title;
  const more = "the controls that do not fit in the bar";
  return h("div", { className: "top", dataset: { keys: "below" } }, h("span", { className: "title" }, h("h1", { id: "title", title: data.title }, title), ...data.session ? [tool("session-btn", "session", "terminal", "copy the command that resumes the session", data.resume, { rank: 4 })] : []), h("span", { className: "totals", title: "lines added and removed", dataset: { fold: 1 } }), h("span", { className: "progress", title: "files viewed" }, h("span", { className: "count", id: "viewed-count" })), h("span", { className: "filterbox", dataset: { fold: 7 } }, h("input", { type: "search", placeholder: "filter files", id: "filter", ariaLabel: "filter the files" }), h("span", { className: "modes" }, ...modes.map((m) => h("button", { className: `pill${m.on ? " on" : ""}`, title: m.title, dataset: { mode: m.mode } }, m.mode)))), h("span", { className: "tools" }, tool("side-btn", "side", "tree", "the file tree", null), tool("split-btn", "split", "split", "two columns, or one", "The old version beside the new, or removed lines above added ones.", { rank: 3 }), tool("wrap-btn", "wrap", "wrap", "wrap long lines", null, { rank: 2 }), tool("notes-btn", "notes", "agent", "the agent's notes", "Shown among the code, or hidden.", { rank: 5 }), ...commits ? [tool("hist-btn", "hist", "commit", "the commits", "The files each one changed. Select commits to see only their changes.", { count: true, rank: 9 })] : [], tool("comment-all", "all", "addComment", "comment on the whole diff", "On no file or line; it stands at the top of the page."), tool("copy-btn", "comments", "copy", "copy your comments", "The open ones, as markdown for the agent that wrote this.", { count: true }), tool("diff-btn", "diff", "patch", "copy the patch", "The diff as the page shows it, the lines you opened around it included.", { rank: 6 }), tool("diff-ann-btn", "annotated", "patchComments", "copy the patch with the comments in it", "Your open comments and the agent's notes, each under the lines it is about.", { end: true, rank: 8 }), h("span", { className: "tool end more-tool" }, h("button", { className: "icon-button", id: "more-btn", ariaLabel: more, title: more, do: { press: "more" } }, icon("more"))), tool("scheme", "scheme", "sun", "colour scheme", "Kept for every diff.", { end: true })));
}
function folding(ranks, over) {
  const order = [...ranks].sort((a, b) => a - b);
  for (let n = 0;n < order.length; n++)
    if (!over(order.slice(0, n)))
      return order.slice(0, n);
  return order;
}
var barNow = (at) => ({
  on: { "side-btn": at.side, "split-btn": at.split, "wrap-btn": at.wrap, "notes-btn": at.notes, "hist-btn": at.selected > 0 || at.history },
  counts: { "hist-btn": at.selected ? `${at.selected}/${at.commits}` : String(at.commits), "copy-btn": String(at.open) },
  viewed: `${at.viewed}/${at.files}`
});

// mx/diffview/page/summary.ts
function slotOf(page) {
  if (page.lensed)
    return null;
  if (page.saves && page.asked)
    return "awaited";
  if (page.summary)
    return "given";
  if (!page.saves)
    return null;
  return page.pending ? "awaited" : page.files && !page.declined ? "offered" : null;
}
var GIVES_UP_MS = 900000;
var arrived = (sidecar) => !sidecar ? null : sidecar.summary ? { summary: sidecar.summary, ...sidecar.error && { error: sidecar.error } } : sidecar.error ? { failed: sidecar.error } : "gone";
function rewrite(sidecar, now, watched, clock) {
  const was = sidecar?.for;
  if (!was)
    return null;
  if (!sidecar.summary)
    return { title: "no summary was written. Click to try again.", stale: true };
  if (!watched || !now)
    return null;
  const moved = Math.abs(now.adds - was.adds) + Math.abs(now.dels - was.dels) > 0, at = clock(was.at);
  return { stale: moved, title: moved ? `written ${at} for +${was.adds} −${was.dels}; the diff is now +${now.adds} −${now.dels}. Click to rewrite it for the diff as it is.` : `written ${at} for this diff. Click to rewrite it.` };
}

// mx/diffview/page/main.ts
var $ = (id) => document.getElementById(id);
var { changed: changed2 } = exports_files;
var TEXTS = null;
var unpacking = null;
function unpacked() {
  return unpacking ??= (async () => {
    const bytes = Uint8Array.from(atob(DATA.packed), (c) => c.charCodeAt(0));
    delete DATA.packed;
    const { texts, commits } = await new Response(new Blob([bytes]).stream().pipeThrough(new DecompressionStream("deflate"))).json();
    commits.forEach((cs, si) => cs.forEach((fs, ci) => fs.forEach((f, fi) => Object.assign(DATA.sources[si].commits[ci].files[fi], f))));
    TEXTS = texts;
  })();
}
var withTexts = (fn) => TEXTS ? fn() : unpacked().then(fn);
var RANGE = viewOf(DATA.sources, (s, si, path) => si + ":" + path);
var VIEW = RANGE;
var LENS = new Set;
var MANY = DATA.sources.length > 1;
var HIST_IDS = historyIds(DATA.sources);
var COMMITS = HIST_IDS.length;
var NOTES = placedNotes(DATA.notes ?? [], RANGE.all);
var AGENT_RESOLVED = new Set(DATA.agentResolved || []);
var HTTP = location.protocol.startsWith("http");
var SERVED = false;
var FROM_WATCH = !!DATA.restart;
var READING_KEY = "dv-reading:" + DATA.key;
var placeOf2 = (key) => VIEW.all.find((x) => x.f.key === key);
var fileOf2 = (key) => placeOf2(key)?.f;
var READY_STATE = false;
var S = {
  split: innerWidth >= 1000,
  wrap: true,
  filterMode: "path",
  imageView: "2-up",
  focus: -1,
  ann: null,
  undo: null,
  folded: new Map
};
var MARKS = { viewed: new Set, expand: new Map };
var STATE = location.pathname + ".state.json";
async function fetchBeside(suffix) {
  try {
    const res = await fetch(location.pathname + suffix, { cache: "no-store" });
    if (res.ok)
      return await res.json();
  } catch (e) {}
  return null;
}
var STORE = {
  getItem: (key) => localStorage.getItem(key),
  setItem: (key, value) => localStorage.setItem(key, value),
  removeItem: (key) => localStorage.removeItem(key)
};
var FILE = saving({
  read: () => fetchBeside(".state.json"),
  write: (file) => {
    const body = JSON.stringify(file);
    return fetch(STATE, { method: "POST", body, keepalive: body.length < 20000 }).then((res) => res.status);
  },
  store: STORE,
  now: Date.now,
  every: (ms, run) => {
    const timer = setInterval(run, ms);
    return () => clearInterval(timer);
  },
  merging,
  say: toast,
  works: saveWorks
}, { copyKey: "dv-state:" + DATA.key, writer: `${Date.now().toString(36)}.${Math.random().toString(36).slice(2, 8)}` });
var READING = reading(STORE, READING_KEY);
var reviewed = () => ({ ...FILE.review, notes: NOTES, agentResolved: AGENT_RESOLVED, lensed: LENS.size > 0, many: MANY });
var persist = () => {
  if (SERVED)
    FILE.persist();
};
var UNSAVED = false;
async function loadState() {
  SERVED = HTTP && await serverSaves(() => fetch("/.health", { cache: "no-store" }), () => new Promise((done) => setTimeout(done, 500)));
  const { unsaved, from } = FILE.load(HTTP ? await fetchBeside(".state.json") : null, DATA.saved, SERVED);
  UNSAVED = unsaved;
  MARKS = READING.load(from);
  READY_STATE = true;
}
function changeReading(change) {
  MARKS.viewed = READING.change(MARKS, change);
}
function syncReading() {
  const viewed = READING.changedElsewhere(MARKS.viewed);
  if (viewed) {
    MARKS.viewed = viewed;
    showViewed();
  }
}
function follow() {
  if (!READY_STATE)
    return;
  syncReading();
  FILE.follow();
}
function saveWorks(works) {
  if (works) {
    document.querySelector(".savefail")?.remove();
    reloadWhenFree();
  } else if (!document.querySelector(".savefail"))
    showBanner(notSaving(DATA.key));
}
function bannerOf(el, dismissed = () => {}) {
  const made = mount(el, (does, e) => {
    if (does === "dismiss") {
      made.remove();
      dismissed();
    } else if (does === "full")
      setLens(new Set);
    else
      copyFrom(does, e);
  });
  return made;
}
var showBanner = (el, dismissed) => document.querySelector(".top").after(bannerOf(el, dismissed));
function merging(merge) {
  const keys = [WHOLE, ...VIEW.all.map((x) => x.f.key)], sigs = () => {
    const r = reviewed();
    return keys.map((key) => signature(r, key));
  };
  const before = sigs(), { renamed } = merge(), after = sigs();
  if (S.ann?.kind === "comment")
    S.ann.id = renamed.get(S.ann.id) ?? S.ann.id;
  const dirty = keys.filter((_, i) => after[i] !== before[i]);
  if (!dirty.length)
    return;
  const draft = takeDraft();
  if (draft?.existingId)
    draft.existingId = renamed.get(draft.existingId) ?? draft.existingId;
  keepingPlace(() => {
    for (const key of dirty)
      refreshAnnotations(key);
    restoreDraft(draft);
  });
}
function keepingPlace(fn) {
  const top = document.querySelector(".top"), head = document.querySelector(".fhead"), main = document.querySelector(".main");
  let el = null, before = 0;
  if (top && head && main) {
    const r = main.getBoundingClientRect();
    let hit = document.elementsFromPoint(r.left + Math.min(240, r.width / 2), top.offsetHeight + head.offsetHeight + 2).map((e) => e.closest("table.diff tr, .imgblock, .binmsg, .summary, .src-hdr")).find(Boolean);
    while (hit && hit.matches("tr.crow, tr.arow"))
      hit = hit.previousElementSibling;
    if (hit) {
      el = hit;
      before = hit.getBoundingClientRect().top;
    }
  }
  fn();
  if (el && el.isConnected && el.getClientRects().length) {
    const after = el.getBoundingClientRect().top;
    if (after !== before)
      scrollBy(0, after - before);
  }
}
function canEdit() {
  if (SERVED)
    return true;
  toast(HTTP ? "read-only: this page's server does not save comments" : "read-only: this page is open as a file, so comments have nowhere to go");
  return false;
}
var toastTimer = null;
function toast(msg) {
  const el = $("toast");
  el.textContent = msg;
  el.style.display = "block";
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.style.display = "none", 8000);
}
window.addEventListener("error", (e) => {
  if (!/^ResizeObserver loop/.test(e.message))
    toast("JS error: " + e.message);
});
window.addEventListener("unhandledrejection", (e) => toast("JS error: " + (e.reason && e.reason.message || e.reason)));
function copyText(t, onDone) {
  const fallback = () => {
    const ta = document.createElement("textarea");
    ta.value = t;
    document.body.append(ta);
    ta.select();
    const ok = document.execCommand("copy");
    ta.remove();
    if (ok)
      onDone();
    else
      toast("copy failed: the clipboard is blocked here; in the browser console: copy(commentsMarkdown()), copy(diffText(false)) or copy(diffText(true))");
  };
  if (navigator.clipboard && navigator.clipboard.writeText)
    navigator.clipboard.writeText(t).then(onDone, fallback);
  else
    fallback();
}
Object.assign(window, { commentsMarkdown: commentsMarkdown2, diffText });
function copyFrom({ copy }, e) {
  const btn = e.currentTarget, words = btn.lastChild, was = btn.dataset.says ??= words.data;
  copyText(copy, () => {
    words.data = "copied";
    setTimeout(() => words.data = was, 1200);
  });
}
if (window.hljs)
  hljs.registerLanguage("just", just);
var codeIn = (lang) => (text) => highlighted(window.hljs, text, lang);
function expandHunk(f, hi, dir, n, anchorHi = dir < 0 ? hi : null) {
  if (f.length == null) {
    toast(nothingToOpen(f));
    return;
  }
  withTexts(() => {
    openCard(CARDS.get(f.key));
    ensureRendered(f.key);
    const anchor = anchorHi == null ? null : rowAnchor(hunkTbody(f.key, anchorHi));
    const done = (dir < 0 ? expandAbove : expandBelow)(f, hi, n, TEXTS);
    if (!done)
      return;
    keepOpened(f.key, widened(MARKS.expand.get(f.key), hi, dir < 0 ? done : 0, dir > 0 ? done : 0));
    rerenderCard(f.key);
    restoreAnchor(f.key, anchorHi, anchor);
  });
}
function toggleWholeFile(f) {
  if (f.length == null) {
    toast(nothingToOpen(f));
    return;
  }
  withTexts(() => {
    const was = MARKS.expand.get(f.key);
    keepOpened(f.key, f.before ? closeWhole(f, was) : openWhole(f, was, TEXTS));
    openCard(CARDS.get(f.key));
    rerenderCard(f.key);
  });
}
function keepOpened(key, opened) {
  const change = (m) => {
    opened ? m.expand.set(key, opened) : m.expand.delete(key);
  };
  change(MARKS);
  changeReading(change);
}
function applyStoredExpand() {
  for (const [key, opened] of MARKS.expand) {
    const f = fileOf2(key);
    if (f)
      reopen(f, opened, TEXTS);
  }
}
function hunkTbody(fileKey, hi) {
  return document.querySelector(`tbody.hunk[data-key="${CSS.escape(fileKey)}"][data-hi="${hi}"]`);
}
function rowAnchor(tbody) {
  const td = tbody && tbody.querySelector("td.no[data-no]");
  return td ? { side: td.dataset.side, no: td.dataset.no, top: td.getBoundingClientRect().top } : null;
}
function restoreAnchor(fileKey, hi, a) {
  const tbody = a && hi != null && hunkTbody(fileKey, hi);
  const td = tbody && tbody.querySelector(`td.no[data-side="${a.side}"][data-no="${a.no}"]`);
  if (td)
    scrollBy(0, td.getBoundingClientRect().top - a.top);
}
var LOOKS = new WeakMap;
function lookAt(f) {
  if (!LOOKS.has(f))
    LOOKS.set(f, { slider: 50, drawn: null, zoom: null, last: null, pan: [0, 0] });
  return LOOKS.get(f);
}
var viewIn2 = (f) => viewIn(f, S.imageView);
var imageOf = (f) => document.querySelector(`.imgblock[data-key="${CSS.escape(f.key)}"]`);
function imageBlock2(f) {
  const look = lookAt(f), block = mount(imageBlock(f, look.slider, DATA.imageLimit), setImageView);
  for (const img of block.querySelectorAll("img")) {
    const v = f.image[img.closest(".imgside").dataset.side];
    img.addEventListener("load", () => layoutImages(block, f));
    img.addEventListener("error", () => {
      v.broken = true;
      const miss = document.createElement("div");
      miss.className = "imgmiss";
      miss.textContent = missing(v, DATA.imageLimit);
      img.closest(".imgframe").replaceChildren(miss);
      layoutImages(block, f);
    });
  }
  const range = block.querySelector(".imgslider input");
  range.addEventListener("input", () => {
    look.slider = +range.value;
    layoutImages(block, f);
  });
  wireZoom(block, block.querySelector(".imgscroll"), f);
  let width = 0;
  new ResizeObserver(() => {
    if (block.clientWidth !== width) {
      width = block.clientWidth;
      requestAnimationFrame(() => layoutImages(block, f));
    }
  }).observe(block);
  layoutImages(block, f);
  return block;
}
function layoutImages(block, f) {
  const view = viewIn2(f), look = lookAt(f), stage = block.querySelector(".imgview"), scroller = block.querySelector(".imgscroll"), beside = view === "2-up";
  stage.style.setProperty("--p", look.slider);
  block.querySelectorAll(".pills .pill").forEach((c) => c.classList.toggle("on", c.dataset.view === view));
  block.querySelector(".imgslider").classList.toggle("hidden", !hasSlider(view));
  stage.className = `imgview ${VIEWS[view]}`;
  if (beside)
    stage.style.width = "";
  const imgs = [...stage.querySelectorAll("img")].map((img) => [img, f.image[img.closest(".imgside").dataset.side]]);
  for (const [img, v] of imgs)
    if (img.complete && img.naturalWidth)
      [v.w, v.h] = [img.naturalWidth, img.naturalHeight];
  block.querySelector(".imgdims").textContent = imageFacts(f);
  const across = beside ? Math.min(...[...stage.children].map((side) => side.clientWidth)) : scroller.offsetWidth;
  const drawn2 = drawn(f, look.zoom, { across, cap: parseFloat(getComputedStyle(block).getPropertyValue("--img-cap")), scrollbar: scrollbarThickness() });
  if (!drawn2)
    return;
  look.drawn = drawn2;
  look.zoom = drawn2.zoom;
  stage.classList.toggle("zoomed", !!drawn2.zoom);
  stage.classList.toggle("magnified", drawn2.magnified);
  for (const [img, v] of imgs)
    if (v.w)
      img.style.width = `${v.w * drawn2.scale}px`;
  for (const canvas of stage.querySelectorAll(".imgcanvas"))
    Object.assign(canvas.style, { width: `${drawn2.width}px`, height: `${drawn2.height}px` });
  if (!beside)
    stage.style.width = `${drawn2.width}px`;
  scroller.style.height = beside ? "" : drawn2.window;
  for (const frame of stage.querySelectorAll(".imgframe"))
    frame.style.height = beside && frame.querySelector(".imgcanvas") ? drawn2.window : "";
  block.querySelector(".imgzoom").textContent = drawn2.says;
  panTo(block, f, ...look.pan);
  placeGhost(block, f);
}
var SCROLLBAR = null;
function scrollbarThickness() {
  if (SCROLLBAR == null) {
    const probe = document.createElement("div");
    probe.style.cssText = "position:absolute;visibility:hidden;overflow:scroll;width:60px;height:60px";
    document.body.append(probe);
    SCROLLBAR = probe.offsetHeight - probe.clientHeight;
    probe.remove();
  }
  return SCROLLBAR;
}
var PANNED = new WeakMap;
function windowsOf(block, f) {
  return viewIn2(f) === "2-up" ? [...block.querySelectorAll(".imgframe:has(> .imgcanvas)")] : [block.querySelector(".imgscroll")];
}
function panTo(block, f, left, top) {
  for (const w of windowsOf(block, f)) {
    w.scrollLeft = left;
    w.scrollTop = top;
    PANNED.set(w, [w.scrollLeft, w.scrollTop]);
  }
  const w = windowsOf(block, f)[0];
  if (w)
    lookAt(f).pan = [w.scrollLeft, w.scrollTop];
}
function zoomAt(block, f, scale, w, x, y) {
  const look = lookAt(f), was = look.drawn, [left, top] = [w.scrollLeft, w.scrollTop];
  look.zoom = zoomTo(scale, was.fit);
  look.last = look.zoom ?? look.last;
  layoutImages(block, f);
  panTo(block, f, heldAt(left, x, was.scale, look.drawn.scale), heldAt(top, y, was.scale, look.drawn.scale));
}
function zoomStep2(f, dir) {
  const block = imageOf(f), w = block && windowsOf(block, f)[0], { drawn } = lookAt(f);
  if (!w || !drawn) {
    toast("this image has no version on the page to zoom");
    return;
  }
  zoomAt(block, f, zoomStep(drawn, dir), w, w.clientWidth / 2, w.clientHeight / 2);
}
var POINTER = new WeakMap;
function placeGhost(block, f) {
  const at = POINTER.get(block);
  const under = at && viewIn2(f) === "2-up" && document.elementFromPoint(...at);
  const here = under && under.closest(".imgcanvas");
  const r = here && here.getBoundingClientRect();
  for (const canvas of block.querySelectorAll(".imgcanvas")) {
    const ring = canvas.querySelector(".imgghost");
    ring.classList.toggle("on", !!here && block.contains(here) && canvas !== here);
    if (here)
      ring.style.transform = `translate(${at[0] - r.left}px, ${at[1] - r.top}px)`;
  }
}
function wireZoom(block, scroller, f) {
  const look = lookAt(f);
  const windowAt = (target) => windowsOf(block, f).find((w) => w.contains(target));
  const local = (w, e) => {
    const r = w.getBoundingClientRect();
    return [e.clientX - r.left - w.clientLeft, e.clientY - r.top - w.clientTop];
  };
  let dragged = false;
  scroller.addEventListener("scroll", (e) => {
    const w = e.target, was = PANNED.get(w);
    if (was && Math.abs(w.scrollLeft - was[0]) < 1 && Math.abs(w.scrollTop - was[1]) < 1)
      return;
    panTo(block, f, w.scrollLeft, w.scrollTop);
    placeGhost(block, f);
  }, true);
  scroller.addEventListener("click", (e) => {
    if (dragged) {
      dragged = false;
      return;
    }
    const w = e.target.tagName === "IMG" && windowAt(e.target);
    if (w && look.drawn)
      zoomAt(block, f, zoomClick(look.drawn, look.last), w, ...local(w, e));
  });
  scroller.addEventListener("wheel", (e) => {
    const w = e.ctrlKey && look.drawn && windowAt(e.target);
    if (!w)
      return;
    e.preventDefault();
    zoomAt(block, f, zoomWheel(look.drawn, e.deltaY, e.deltaMode === 1), w, ...local(w, e));
  }, { passive: false });
  scroller.addEventListener("pointerdown", (e) => {
    const w = e.button === 0 && look.zoom && windowAt(e.target);
    if (!w)
      return;
    const from = [e.clientX, e.clientY, w.scrollLeft, w.scrollTop];
    dragged = false;
    const move = (ev) => {
      const dx = ev.clientX - from[0], dy = ev.clientY - from[1];
      if (!dragged && !isDrag([0, 0], [dx, dy]))
        return;
      dragged = true;
      block.classList.add("panning");
      panTo(block, f, from[2] - dx, from[3] - dy);
    };
    const up = () => {
      removeEventListener("pointermove", move);
      removeEventListener("pointerup", up);
      block.classList.remove("panning");
    };
    addEventListener("pointermove", move);
    addEventListener("pointerup", up);
  });
  scroller.addEventListener("pointermove", (e) => {
    POINTER.set(block, [e.clientX, e.clientY]);
    placeGhost(block, f);
  });
  scroller.addEventListener("pointerleave", () => {
    POINTER.delete(block);
    placeGhost(block, f);
  });
}
function setImageView(view) {
  S.imageView = view;
  for (const block of document.querySelectorAll(".imgblock"))
    layoutImages(block, fileOf2(block.dataset.key));
}
function moveSlider(f, by) {
  const block = imageOf(f), look = lookAt(f);
  if (!block)
    return;
  const to = slid(f, S.imageView, look.slider, by);
  if (typeof to === "string") {
    toast(to);
    return;
  }
  block.querySelector(".imgslider input").value = look.slider = to;
  layoutImages(block, f);
}
var io = new IntersectionObserver((entries) => {
  for (const en of entries)
    if (en.isIntersecting) {
      io.unobserve(en.target);
      en.target.dispatchEvent(new Event("render"));
    }
}, { rootMargin: "600px" });
var CARDS = new Map;
function fileCard(f) {
  const r = reviewed(), viewed = MARKS.viewed.has(f.key), card = document.createElement("div"), body = document.createElement("div");
  card.className = "fcard" + (viewed ? " viewed collapsed" : "");
  card.dataset.key = f.key;
  CARDS.set(f.key, card);
  const head = mount(cardHead(f, { comments: openOn(r, f.key), notes: unseenNotes(r, f.key), viewed, churnMax: VIEW.churnMax }));
  const box = head.querySelector("input");
  box?.addEventListener("change", () => setViewed(f.key, box.checked));
  head.addEventListener("click", (e) => {
    if (e.target.tagName === "INPUT")
      return;
    const opening = isClosed(card);
    toggleCard(card);
    if (opening)
      focusFile(f.key);
  });
  body.className = "fbody";
  card.append(head, body);
  card.addEventListener("render", () => {
    if (body.dataset.done)
      return;
    body.dataset.done = "1";
    body.style.minHeight = "0";
    if (f.image)
      body.append(imageBlock2(f));
    if (f.hunks.length)
      body.append(diffTable(f));
    else if (!f.image)
      body.append(mount({ tag: "div", props: { className: "binmsg" }, children: [noLines(f)] }));
    placeAnnotations(f.key);
    spySoon();
  });
  body.style.minHeight = roomFor(f) + "px";
  io.observe(card);
  return card;
}
function diffTable(f) {
  const wrap = document.createElement("div"), table = document.createElement("table");
  wrap.className = "diffbody";
  table.className = "diff";
  wrap.append(table);
  table.append(...hunkBodies(f, S.split, codeIn(f.lang)).map((el) => mount(el, (o, e) => {
    e.stopPropagation();
    expandHunk(f, o.hi, o.dir, o.lines, o.holds);
  })));
  table.addEventListener("click", (e) => {
    const td = e.target.closest("td.no");
    if (td?.dataset.no)
      gutterClick(f, td, e.shiftKey);
  });
  table.addEventListener("pointerdown", (e) => dragLines(f, e));
  return wrap;
}
function ensureRendered(fileKey) {
  const card = CARDS.get(fileKey);
  if (card) {
    io.unobserve(card);
    card.dispatchEvent(new Event("render"));
  }
  return card;
}
function setViewed(key, on) {
  changeReading((r) => on ? r.viewed.add(key) : r.viewed.delete(key));
  showViewed();
}
function showViewed() {
  keepingPlace(() => {
    for (const el of document.querySelectorAll(".main .fcard, .tree-file")) {
      const on = MARKS.viewed.has(el.dataset.key);
      if (el.classList.contains("viewed") === on)
        continue;
      el.classList.toggle("viewed", on);
      if (el.classList.contains("fcard"))
        on ? el.classList.add("collapsed") : openCard(el);
      const box = el.querySelector(".fhead input[type=checkbox]");
      if (box)
        box.checked = on;
    }
  });
  drawBar();
}
function gutterClick(file, td, shift) {
  const side = td.dataset.side, no = +td.dataset.no;
  const tbody = td.closest("tbody.hunk");
  const hi = +tbody.dataset.hi;
  const openBox = document.querySelector(".cbox[data-editing]");
  if (shift && openBox && openBox.dataset.fileKey === file.key && +openBox.dataset.hi === hi && openBox.dataset.side === side) {
    const start = Math.min(+openBox.dataset.start, no), end = Math.max(+openBox.dataset.start, no);
    openBox.dataset.start = start;
    openBox.dataset.end = end;
    openBox.querySelector(".cref").textContent = editorRef(file, { side, start, end }, openBox.dataset.re ? +openBox.dataset.re : null, openBox.dataset.existingId ? +openBox.dataset.existingId : null);
    highlightSel(tbody, side, start, end);
    openBox.querySelector("textarea").focus({ preventScroll: true });
    return;
  }
  commentOn({ fileKey: file.key, hi, side, start: no, end: no });
}
function commentOn(ref) {
  exitLineMode();
  openCommentEditor(ref, null);
}
function editorFree() {
  const openBox = document.querySelector(".cbox[data-editing]");
  if (openBox?.querySelector("textarea").value.trim()) {
    const { fileKey, hi, side, start, end } = openBox.dataset, tbody = hunkTbody(fileKey, +hi);
    if (tbody)
      highlightSel(tbody, side, +start, +end);
    openBox.querySelector("textarea").focus();
    return false;
  }
  openBox?.querySelector(".cancel").click();
  return true;
}
function dragLines(file, e) {
  const from = e.target.closest("td.no[data-no]");
  if (!from || e.button || e.shiftKey || e.pointerType === "touch")
    return;
  const tbody = from.closest("tbody.hunk"), side = from.dataset.side;
  let start = +from.dataset.no, end = start;
  const over = (ev) => {
    const td = ev.target.closest?.("tr")?.querySelector(`td.no[data-side="${side}"][data-no]`);
    if (!td || !tbody.contains(td))
      return;
    [start, end] = [+from.dataset.no, +td.dataset.no].sort((a, b) => a - b);
    document.body.classList.add("dragging");
    highlightSel(tbody, side, start, end);
  };
  const done = (ev) => {
    removeEventListener("pointerover", over);
    removeEventListener("pointerup", done);
    removeEventListener("pointercancel", done);
    document.body.classList.remove("dragging");
    highlightSel(tbody, "hunk");
    if (ev.type === "pointerup" && start !== end)
      commentOn({ fileKey: file.key, hi: +tbody.dataset.hi, side, start, end });
  };
  addEventListener("pointerover", over);
  addEventListener("pointerup", done);
  addEventListener("pointercancel", done);
}
function rowOf(fileKey, hi, side, no) {
  const tbody = hunkTbody(fileKey, hi);
  return [tbody, no == null ? tbody.querySelector("tr.hunkhdr") : tbody.querySelector(`td.no[data-side="${side}"][data-no="${no}"]`).closest("tr")];
}
var codeOf = (td) => {
  while (td && !td.classList.contains("code"))
    td = td.nextElementSibling;
  return td;
};
function highlightSel(tbody, side, start, end) {
  tbody.querySelectorAll("td.csel").forEach((td) => td.classList.remove("csel"));
  if (side === "hunk")
    return;
  for (const td of tbody.querySelectorAll(`td.no[data-side="${side}"]`))
    if (+td.dataset.no >= start && +td.dataset.no <= end)
      [td, codeOf(td)].forEach((cell) => cell.classList.add("csel"));
}
function openCommentEditor(ref, existing, draft) {
  if (!canEdit() || !editorFree())
    return;
  const file = fileOf2(ref.fileKey), whole = ref.side === "diff";
  const atFile = ref.side === "file" || whole;
  if (!atFile && !hunkTbody(ref.fileKey, ref.hi))
    return;
  const [tbody, row] = atFile ? [null, null] : rowOf(ref.fileKey, ref.hi, ref.side, lineOf(file.hunks[ref.hi], ref.side, ref.end));
  if (existing)
    document.querySelectorAll(`[data-ann="c${existing.id}"]`).forEach((el) => (el.closest("tr.crow") || el).remove());
  if (tbody)
    highlightSel(tbody, ref.side, ref.start, ref.end);
  const re = existing ? existing.re : ref.re;
  const reading = whole && draft == null && scrollY > innerHeight / 2 ? document.documentElement.scrollHeight - scrollY : null;
  const close = () => {
    holder.remove();
    if (tbody)
      highlightSel(tbody, "hunk");
  };
  const goBack = () => {
    if (reading != null)
      scrollTo(0, document.documentElement.scrollHeight - reading);
  };
  const acts = {
    save() {
      const text = ta.value.trim();
      if (!text) {
        acts.cancel();
        return;
      }
      const start = +box.dataset.start, end = +box.dataset.end, on = { ...ref, start, end }, said = { text, start, end, excerpt: excerptFor(file, on) };
      if (existing)
        Object.assign(existing, said);
      else {
        const c = { id: FILE.review.nextId++, fileKey: ref.fileKey, hi: ref.hi, side: ref.side, ...said, ...re != null && { re } };
        FILE.review.comments.push(c);
        S.ann = { kind: "comment", id: c.id };
      }
      persist();
      close();
      refreshAnnotations(ref.fileKey);
      goBack();
    },
    cancel() {
      close();
      if (existing)
        refreshAnnotations(ref.fileKey);
      goBack();
    },
    delete() {
      close();
      deleteComment(existing);
    }
  };
  const box = mount(editor(ref, existing, file), (act) => acts[act]()), ta = box.querySelector("textarea");
  ta.value = draft ?? existing?.text ?? "";
  const holder = atFile ? box : inRow("crow", tbody, box);
  const parent2 = re != null && document.querySelector(`[data-ann="a${re}"]`);
  if (atFile) {
    const body = whole ? document.querySelector(".whole") : CARDS.get(ref.fileKey).children[1];
    const after = parent2 || [...body.querySelectorAll(":scope > :is(.cbox, .abox)")].pop();
    after ? after.insertAdjacentElement("afterend", holder) : body.prepend(holder);
  } else
    (parent2 && parent2.closest("tr.arow") || row).insertAdjacentElement("afterend", holder);
  ta.focus({ preventScroll: draft != null });
}
function inRow(cls, tbody, box) {
  const tr = document.createElement("tr"), td = document.createElement("td");
  tr.className = cls;
  td.colSpan = +tbody.dataset.cols;
  td.append(box);
  tr.append(td);
  return tr;
}
var boxOf2 = (a, top = false, orphan = false) => mount(boxOf(a, fileOf2(a.fileKey), { top, orphan }, { r: reviewed(), saves: SERVED, ids: HIST_IDS }), onBox);
function onBox(does, e) {
  if ("arrive" in does) {
    if (!e.target.closest("button, textarea, a"))
      gotoAnn(does.arrive, { scroll: false });
  } else if ("reply" in does)
    replyToNote(does.reply);
  else if ("see" in does)
    toggleSeen(does.see);
  else if ("resolve" in does)
    toggleResolved(does.resolve);
  else if ("edit" in does)
    openCommentEditor(does.edit, does.edit);
  else if ("ask" in does)
    askDelete(does.ask);
  else if ("remove" in does)
    deleteComment(does.remove);
  else if ("keep" in does)
    unask();
  else
    setLens(does.select, () => {
      const c = does.comment;
      if (c)
        gotoAnn(threads(reviewed(), c.fileKey).find((t) => t.kind === "comment" && t.obj.id === c.id));
    });
}
function placeWhole() {
  document.querySelector(".whole").replaceChildren(...threads(reviewed(), WHOLE).map((a) => boxOf2(a)));
}
function placeAnnotations(fileKey) {
  const card = CARDS.get(fileKey), body = card?.children[1];
  if (!body?.dataset.done)
    return;
  card.querySelectorAll("tr.crow, tr.arow, .cbox.file, .abox.file").forEach((el) => el.remove());
  const { top, rows } = arranged(fileOf2(fileKey), threads(reviewed(), fileKey));
  const under = new Map;
  for (const { ann, no } of rows) {
    const [tbody, row] = rowOf(fileKey, ann.hi, ann.side, no), tr = inRow(ann.kind === "note" ? "arow" : "crow", tbody, boxOf2(ann));
    if (ann.kind === "comment")
      tr.dataset.cid = String(ann.obj.id);
    (under.get(row) ?? row).after(tr);
    under.set(row, tr);
  }
  body.prepend(...top.map(({ ann, orphan }) => boxOf2(ann, true, orphan)));
}
function replyToNote(n) {
  openCard(CARDS.get(n.fileKey));
  ensureRendered(n.fileKey);
  openCommentEditor(replyTo(reviewed(), n), null);
}
function toggleSeen(n) {
  if (!canEdit())
    return;
  FILE.review.seen = seenToggled(reviewed(), n);
  persist();
  refreshAnnotations(n.fileKey);
}
var inHand = (c) => S.ann?.kind === "comment" && S.ann.id === c.id;
function toggleResolved(c) {
  if (!canEdit())
    return;
  FILE.review.verdict = verdictToggled(reviewed(), c.id);
  persist();
  refreshAnnotations(shownOn(reviewed(), c));
  if (isResolved(reviewed(), c.id) && inHand(c)) {
    moveAnn(1, "comment");
    if (inHand(c))
      clearAnn();
  }
}
function askDelete(a) {
  if (!canEdit())
    return;
  gotoAnn(a, { scroll: false });
  document.activeElement?.blur();
  const buttons = annIn(".cbtns")();
  buttons.append(mount(question(a.obj), onBox));
  buttons.scrollIntoView({ block: "nearest" });
}
function unask() {
  document.querySelectorAll(".ask").forEach((el) => el.remove());
}
function deleteComment(c) {
  if (!canEdit())
    return;
  S.undo = c;
  FILE.review.comments = FILE.review.comments.filter((cc) => cc !== c);
  if (inHand(c))
    S.ann = null;
  persist();
  refreshAnnotations(shownOn(reviewed(), c));
  toast(`deleted C${c.id} — u brings it back`);
}
function undoDelete() {
  const c = S.undo;
  if (!c)
    return;
  S.undo = null;
  FILE.review.comments.push(c);
  persist();
  const key = shownOn(reviewed(), c);
  refreshAnnotations(key);
  gotoAnn(threads(reviewed(), key).find((a) => a.kind === "comment" && a.obj === c));
}
function refreshAnnotations(fileKey) {
  const card = CARDS.get(fileKey), r = reviewed();
  if (fileKey === WHOLE)
    placeWhole();
  if (card) {
    placeAnnotations(fileKey);
    const drawn = counts(openOn(r, fileKey), unseenNotes(r, fileKey));
    card.querySelectorAll(".fhead :is(.ccount, .acount)").forEach((el, i) => el.replaceWith(mount(drawn[i])));
  }
  drawBar();
  drawAnn();
}
function commentsMarkdown2() {
  return commentsMarkdown(reviewed(), DATA.title, RANGE);
}
var notesShown = () => !document.body.classList.contains("hide-notes");
function diffText(annotated) {
  return patchOf(VIEW, reviewed(), DATA.title, annotated, notesShown());
}
var findNote = (id) => [...NOTES.values()].flat().find((n) => n.id === id);
var isHidden = (key) => !!CARDS.get(key)?.classList.contains("hidden");
var onPage = (withHidden = false) => [WHOLE, ...VIEW.all.map((x) => x.f.key)].filter((key) => withHidden || !isHidden(key));
var listed2 = (opts, withHidden = false) => listed(reviewed(), onPage(withHidden), opts);
var everyAnn = () => listed2({ withFolded: true }, true);
function moveAnn(dir, kind) {
  const next = nextAnn(everyAnn(), listed2({ kind }), S.ann, dir, kind);
  if (next)
    gotoAnn(next);
}
function gotoAnn(a, opts) {
  exitLineMode();
  const card = ensureRendered(a.fileKey);
  if (isHidden(a.fileKey)) {
    $("filter").value = "";
    applyFilter();
    toast("filter cleared to reach " + keyOf(a));
  }
  if (a.kind === "note" && !notesShown())
    toggleNotes();
  openCard(card);
  closeSideOver();
  S.ann = { kind: a.kind, id: a.obj.id };
  const idx = VIEW.hunks.findIndex((e) => e.x.f.key === a.fileKey && (a.hi < 0 ? !e.hk : e.hi === a.hi));
  if (idx >= 0)
    focusHunk(idx, { scroll: false });
  drawAnn({ scroll: opts?.scroll !== false });
}
function drawAnn(opts) {
  document.querySelectorAll(".focus-ann").forEach((el) => el.classList.remove("focus-ann"));
  unask();
  const el = annIn("")();
  if (!el)
    return;
  el.classList.add("focus-ann");
  if (opts?.scroll)
    el.scrollIntoView({ block: "center" });
}
function clearAnn() {
  S.ann = null;
  drawAnn();
}
function wireJump() {
  const box = $("jump"), input = box.querySelector("input");
  box.addEventListener("click", (e) => {
    if (e.target === box)
      box.close();
  });
  box.querySelector("form").addEventListener("submit", (e) => {
    e.preventDefault();
    const go = (elsewhere) => {
      const to = jump(input.value, reviewed(), everyAnn(), HIST_IDS);
      if ("ann" in to) {
        box.close();
        gotoAnn(to.ann);
      } else if ("select" in to && elsewhere)
        setLens(to.select, () => go(false));
      else
        toast(to.none);
    };
    go(true);
  });
}
function openJump() {
  exitLineMode();
  const box = $("jump");
  box.querySelector("input").value = "";
  box.showModal();
}
var foldOver = (x) => foldHolding(S.folded.values(), x);
function setFold(fold, on) {
  const key = foldKey(fold);
  on ? S.folded.set(key, fold) : S.folded.delete(key);
  document.querySelector(`.tree-dir[data-fold="${CSS.escape(key)}"]`)?.classList.toggle("closed", on);
  for (const x of VIEW.all) {
    if (holds(fold, x))
      CARDS.get(x.f.key)?.classList.toggle("collapsed", on || MARKS.viewed.has(x.f.key) || !!foldOver(x));
  }
  if (S.focus >= 0)
    focusHunk(S.focus, { scroll: false });
  spyCard?.querySelector(".fhead .pos").replaceChildren();
  spyCard = null;
  spy();
}
function openCard(card) {
  if (!card)
    return;
  const x = placeOf2(card.dataset.key);
  [...S.folded.values()].filter((fold) => holds(fold, x)).forEach((fold) => setFold(fold, false));
  card.classList.remove("collapsed");
}
function toggleCard(card) {
  exitLineMode();
  isClosed(card) ? openCard(card) : card.classList.add("collapsed");
}
var WHOLE_ASKED = new Map;
function levelsOf(x) {
  const { f } = x, card = CARDS.get(f.key), own = foldOf(x), focus = () => focusHunk(S.focus);
  return [
    own.dir ? { get open() {
      return !foldOver(x);
    }, set open(on) {
      exitLineMode();
      const fold = foldOver(x) ?? own;
      setFold(fold, !on);
      if (on) {
        for (const y of VIEW.all)
          if (holds(fold, y))
            CARDS.get(y.f.key)?.classList.add("collapsed");
      }
      focus();
    } } : null,
    { get open() {
      return !isClosed(card);
    }, set open(on) {
      toggleCard(card);
      focus();
    } },
    opensWhole(f) ? { get open() {
      return WHOLE_ASKED.get(f) ?? !!f.before;
    }, set open(on) {
      WHOLE_ASKED.set(f, on);
      withTexts(() => {
        WHOLE_ASKED.delete(f);
        if (on !== !!f.before)
          toggleWholeFile(f);
        focus();
      });
    } } : null
  ];
}
var DETAIL = {
  of: "the directory, the file, all its lines; of every file, short of its lines, where none is in hand",
  group: "open",
  hand: () => S.focus >= 0 ? levelsOf(VIEW.hunks[S.focus].x) : null,
  all: () => VIEW.all.filter((x) => !isHidden(x.f.key)).map((x) => levelsOf(x).slice(0, 2))
};
function isClosed(card) {
  return !card || card.classList.contains("collapsed");
}
var stops = () => stopsOf(VIEW.hunks, { hidden: isHidden, closed: (key) => isClosed(CARDS.get(key)), folded: [...S.folded.values()] });
function moveFocus(dir, by) {
  if (by === "hunk" && S.focus >= 0 && pageWithinHunk(dir))
    return;
  closeSideOver();
  clearAnn();
  const to = step(VIEW.hunks, stops(), S.focus, dir, by);
  if (to != null)
    focusHunk(to);
}
function focusHunk(idx, opts) {
  if (!VIEW.hunks.length || idx < 0)
    return;
  idx = Math.min(idx, VIEW.hunks.length - 1);
  const { x, hi } = VIEW.hunks[idx];
  if (LINE && (LINE.fileKey !== x.f.key || LINE.hi !== hi))
    exitLineMode();
  clearFocus();
  S.focus = idx;
  const card = CARDS.get(x.f.key), scroll = opts?.scroll !== false;
  if (isClosed(card)) {
    if (card) {
      card.querySelector(".fhead").classList.add("focus-file");
      if (scroll)
        card.scrollIntoView({ block: "center" });
    }
    spy();
    return;
  }
  ensureRendered(x.f.key);
  const target = focusTarget(x.f.key, hi);
  if (target) {
    target.classList.add("focus");
    const by = scroll && arriveBy(seenAt(target));
    if (by === "center")
      target.scrollIntoView({ block: "center" });
    else if (scroll)
      scrollBy(0, by);
  }
  spy();
}
function focusTarget(fileKey, hi) {
  return hi < 0 ? CARDS.get(fileKey)?.children[1] : hunkTbody(fileKey, hi);
}
function focusOnArrival(idx) {
  if (idx < 0)
    return;
  clearAnn();
  focusHunk(idx, { scroll: false });
}
function focusFile(key) {
  focusOnArrival(VIEW.hunks.findIndex((e) => e.x.f.key === key));
}
var pressAt = null;
function clickFocus(e) {
  if (pressAt && isDrag(pressAt, [e.clientX, e.clientY]))
    return;
  if (e.target.closest("button, input, textarea, a, .cbox, .abox, .fhead"))
    return;
  const tbody = e.target.closest("tbody.hunk");
  if (tbody) {
    focusOnArrival(VIEW.hunks.findIndex((stop) => stop.x.f.key === tbody.dataset.key && stop.hi === +tbody.dataset.hi));
    return;
  }
  const card = e.target.closest(".fcard");
  if (card && !card.querySelector("tbody.hunk"))
    focusFile(card.dataset.key);
}
var spyCard = null;
function spy() {
  const top = document.querySelector(".top"), head = document.querySelector(".fhead");
  if (!head)
    return;
  const y = top.offsetHeight + head.offsetHeight + 2;
  const below = (el) => el.getBoundingClientRect().bottom > y;
  const focused = document.querySelector(".main tbody.hunk.focus, .main .fbody.focus, .main .fhead.focus-file");
  const onScreen = focused && below(focused) && focused.getBoundingClientRect().top < innerHeight;
  const card = onScreen ? focused.closest(".fcard") : [...document.querySelectorAll(".main .fcard:not(.hidden)")].find(below);
  if (!card)
    return;
  const tbody = onScreen ? focused.closest("tbody.hunk") : [...card.querySelectorAll("tbody.hunk")].find(below);
  const key = card.dataset.key, f = fileOf2(key), pos = card.querySelector(".fhead .pos");
  pos.replaceChildren();
  if (tbody) {
    const hi = +tbody.dataset.hi, [where, label] = [document.createElement("b"), document.createElement("span")];
    where.textContent = `hunk ${hi + 1}/${f.hunks.length}`;
    label.textContent = " · " + f.hunks[hi].label;
    pos.append(where, label);
  }
  if (card === spyCard)
    return;
  if (spyCard)
    spyCard.querySelector(".fhead .pos").replaceChildren();
  spyCard = card;
  document.querySelectorAll(".side .current").forEach((el) => el.classList.remove("current"));
  let row = document.querySelector(`.tree-file[data-key="${CSS.escape(key)}"]`);
  if (!row)
    return;
  for (let kids = row.closest(".tree-kids");kids; kids = kids.parentElement.closest(".tree-kids"))
    if (kids.previousElementSibling.classList.contains("closed"))
      row = kids.previousElementSibling;
  row.classList.add("current");
  const side = document.querySelector(".side"), sr = side.getBoundingClientRect(), rr = row.getBoundingClientRect();
  if (rr.top < sr.top + 40)
    side.scrollTop -= sr.top + 40 - rr.top;
  else if (rr.bottom > sr.bottom - 40)
    side.scrollTop += rr.bottom - (sr.bottom - 40);
}
var spyQueued = false;
function spySoon() {
  if (spyQueued)
    return;
  spyQueued = true;
  requestAnimationFrame(() => {
    spyQueued = false;
    spy();
  });
}
addEventListener("scroll", spySoon, { passive: true });
addEventListener("resize", spySoon);
function focusedFile() {
  return S.focus >= 0 ? VIEW.hunks[S.focus].x.f : null;
}
function stickyHeight(el) {
  const head = el.closest(".fcard").querySelector(".fhead");
  return document.querySelector(".top").offsetHeight + (head ? head.offsetHeight : 0);
}
function seenAt(el) {
  const { top, bottom } = el.getBoundingClientRect();
  return { top, bottom, under: stickyHeight(el), height: innerHeight };
}
function pageWithinHunk(dir) {
  const { x, hi } = VIEW.hunks[S.focus], target = isClosed(CARDS.get(x.f.key)) ? null : focusTarget(x.f.key, hi);
  const by = target && pageOn(seenAt(target), dir);
  if (by != null)
    scrollBy(0, by);
  return by != null;
}
var LINE = null;
function enterLineMode() {
  if (!takenFile())
    return;
  clearAnn();
  const { x, hi } = VIEW.hunks[S.focus];
  if (isClosed(CARDS.get(x.f.key)))
    return;
  ensureRendered(x.f.key);
  const tbody = hunkTbody(x.f.key, hi);
  if (!tbody)
    return;
  const numbered = [...tbody.querySelectorAll("tr")].flatMap((tr) => {
    const td = tr.querySelector('td.no[data-side="new"][data-no]') || tr.querySelector('td.no[data-side="old"][data-no]');
    return td ? [{ tr, side: td.dataset.side, no: +td.dataset.no }] : [];
  });
  if (!numbered.length)
    return;
  const cur = firstLine(numbered.map(({ tr }) => {
    const at = seenAt(tr);
    return { edited: /(^| )(add|del|split)( |$)/.test(tr.className), seen: at.top >= at.under && at.bottom <= at.height };
  }));
  LINE = { fileKey: x.f.key, hi, rows: numbered, trs: numbered.map((r) => r.tr), cur, anchor: null };
  drawLineMode();
}
var pickedLines = () => ({ fileKey: LINE.fileKey, hi: LINE.hi, ...picked(LINE) });
function drawLineMode() {
  document.querySelectorAll("td.lcur").forEach((td) => td.classList.remove("lcur"));
  if (!LINE)
    return;
  const tr = LINE.trs[LINE.cur];
  if (!tr.isConnected) {
    exitLineMode();
    return;
  }
  const { side, start, end } = pickedLines();
  highlightSel(tr.closest("tbody"), side, start, end);
  tr.querySelectorAll("td").forEach((td) => td.classList.add("lcur"));
  tr.scrollIntoView({ block: "nearest" });
}
function exitLineMode() {
  if (!LINE)
    return;
  document.querySelectorAll("td.csel, td.lcur").forEach((td) => td.classList.remove("csel", "lcur"));
  LINE = null;
  setTimeout(reloadWhenFree);
}
function moveLine(dir) {
  LINE.cur = moved(LINE, dir);
  drawLineMode();
}
function startRange() {
  if (!LINE)
    enterLineMode();
  if (!LINE)
    return;
  LINE.anchor = LINE.cur;
  drawLineMode();
}
function commentHere() {
  const { x, hi = -1 } = VIEW.hunks[S.focus] ?? {}, key = x?.f.key ?? spyCard?.dataset.key, note = S.ann?.kind === "note" ? findNote(S.ann.id) : null;
  const ref = about(reviewed(), { picked: LINE && pickedLines(), note, fileKey: key, hi, closed: isClosed(CARDS.get(key)) });
  if (!ref)
    return;
  openCard(CARDS.get(ref.fileKey));
  ensureRendered(ref.fileKey);
  ref.re != null ? openCommentEditor(ref, null) : commentOn(ref);
}
function takenFile() {
  if (S.focus < 0)
    focusFile(spyCard?.dataset.key);
  return focusedFile();
}
function onFile2(act) {
  const f = takenFile();
  if (f) {
    act(f);
    focusHunk(S.focus, { scroll: false });
  }
}
function openGap(dir, whole = false) {
  if (S.focus < 0)
    return;
  const { x, hi } = VIEW.hunks[S.focus];
  if (hi < 0 && x.f.image)
    moveSlider(x.f, dir * (whole ? 100 : SLIDER_STEP));
  else
    expandHunk(x.f, hi, dir, whole ? Infinity : STEP);
}
function zoomFocused(dir) {
  const f = focusedFile();
  if (f && f.image)
    zoomStep2(f, dir);
}
var fileInHand = () => S.focus >= 0 || !!spyCard;
var hunkInHand = () => S.focus >= 0;
var annIn = (part) => () => S.ann && document.querySelector(`[data-ann="${annKey(S.ann.kind, S.ann.id)}"] ${part}`.trim());
var imagePart = (part) => () => {
  const f = focusedFile();
  return f?.image ? CARDS.get(f.key)?.querySelector(part) : null;
};
var way = (key, go) => (e) => go(e.key === key ? 1 : -1);
function leaving() {
  const filter = $("filter"), typing = document.activeElement?.closest?.(".cbox[data-editing]"), asked = annIn(".ask .keep")(), history2 = $("commits");
  switch (innermost({ typing, filter: document.activeElement === filter, asked, lines: LINE, tree: sideOver(), history: history2.classList.contains("open"), annotation: S.ann, focus: S.focus >= 0 })) {
    case "typing":
      return [typing.querySelector(".cancel")];
    case "filter":
      return [filter, () => filter.blur()];
    case "asked":
      return [asked];
    case "lines":
      return [true, exitLineMode];
    case "tree":
      return [true, () => toggleSide(false)];
    case "history":
      return [history2.querySelector(".rox")];
    case "annotation":
      return [true, clearAnn];
    case "focus":
      return [true, clearFocus];
    default:
      return [null];
  }
}
var KEYS = [
  {
    group: "move",
    key: ["j", "k"],
    short: "hunk, line",
    does: "next or previous hunk, a page of it first where it is taller than the window; once v has picked a line, the next or previous line",
    at: true,
    run: way("j", (d) => LINE ? moveLine(d) : moveFocus(d, "hunk"))
  },
  { group: "move", key: ["J", "K"], short: "file", does: "next or previous file", at: true, run: way("J", (d) => moveFocus(d, "file")) },
  { group: "move", key: ["d", "D"], short: "directory", does: "next or previous directory", at: true, run: way("d", (d) => moveFocus(d, "dir")) },
  { group: "move", key: ["g", "G"], short: "top, bottom", does: "to the top or the bottom of the page", at: true, run: (e) => {
    exitLineMode();
    if (e.key === "g") {
      scrollTo(0, 0);
      clearFocus();
      return;
    }
    scrollTo(0, document.body.scrollHeight);
    const last = stops().at(-1);
    if (last != null)
      focusHunk(last, { scroll: false });
  } },
  { group: "move", key: ["a", "A"], short: "note", does: "next or previous note of the agent's", at: () => listed2({ kind: "note" }).length > 0, run: way("a", (d) => moveAnn(d, "note")) },
  { group: "move", key: ["m", "M"], short: "comment", does: "next or previous comment of yours", at: () => listed2({ kind: "comment" }).length > 0, run: way("m", (d) => moveAnn(d, "comment")) },
  ...COMMITS ? [
    { group: "move", key: [">", "<"], short: "commit", does: "the next or previous commit on its own", at: true, run: way(">", (d) => stepLens(d)) },
    { group: "move", key: "H", short: "full diff", does: "back from the commits to the full diff", at: () => document.querySelector(".lensbar .btn") }
  ] : [],
  { group: "comment", key: "c", short: "comment, reply", does: "comment on the picked lines, else answer the note in hand, else comment on the hunk, else on the file", at: () => !LINE && annIn(".reply")() || fileInHand(), run: commentHere },
  { group: "comment", key: "C", short: "whole diff", does: "comment on the whole diff", at: "#comment-all" },
  { group: "comment", key: "v", short: "pick a line", does: "pick one line of the hunk; again, let it go", at: fileInHand, run: () => LINE ? exitLineMode() : enterLineMode() },
  { group: "comment", key: "V", short: "pick a range", does: "pick a range of lines, from here", at: fileInHand, run: startRange },
  { group: "comment", key: "ctrl+Enter", short: "save", does: "save the comment", at: () => document.querySelector(".cbox[data-editing] .save") },
  { group: "comment", key: "e", short: "edit", does: "edit the comment in hand", at: annIn(".edit") },
  { group: "comment", key: "r", short: "resolve, seen", does: "resolve the comment in hand, or mark the note seen; again, take it back", at: annIn(":is(.resolve, .seen)") },
  { group: "comment", key: "Backspace", short: "delete", does: "delete the comment in hand; it asks first: enter deletes, esc keeps", at: annIn(".delete") },
  { group: "comment", key: "Enter", short: "delete", does: "delete the comment, once it has asked", at: annIn(".ask .yes") },
  { group: "comment", key: "u", short: "undelete", does: "bring back the comment deleted last", at: () => !!S.undo, run: undoDelete },
  { group: "find", key: "/", short: "files", does: "filter the files", at: "#filter", run: () => {
    if (document.querySelector(".filterbox.folded"))
      toggleMore(true);
    $("filter").focus();
  } },
  { group: "find", key: "#", short: "note by id", does: "go to a note or a comment by its id", at: () => listed2({ withFolded: true }).length > 0, run: openJump },
  { group: "open", key: "Enter", short: "file", does: "fold or open the file", at: fileInHand, run: () => onFile2((f) => toggleCard(CARDS.get(f.key))) },
  { group: "open", key: ["[", "]"], short: `${STEP} lines`, does: `${STEP} more lines above or below the hunk; on an image, its slider`, at: hunkInHand, run: way("]", (d) => openGap(d)) },
  { group: "open", key: ["{", "}"], short: "all lines", does: "all the lines above or below the hunk", at: hunkInHand, run: way("}", (d) => openGap(d, true)) },
  { group: "open", key: "Escape", short: "leave", does: "leave what is open, or let go of what is in hand", at: () => leaving()[0], run: () => {
    const [el, how] = leaving();
    how ? how() : el.click();
  } },
  { group: "viewed", key: "x", short: "on, off", does: "mark the file viewed, or not", at: fileInHand, run: () => onFile2((f) => setViewed(f.key, !MARKS.viewed.has(f.key))) },
  { group: "viewed", key: " ", short: "and next file", does: "mark it viewed and go on to the next", at: fileInHand, run: () => {
    const f = takenFile();
    if (f) {
      setViewed(f.key, true);
      moveFocus(1, "file");
    }
  } },
  ...RANGE.all.some((x) => x.f.image) ? [
    ...VIEW_NAMES.map((view) => ({ group: "image", key: `${viewKey(view)}`, short: view, does: `every image as ${view}`, at: () => imagePart(`[data-view="${view}"]`)() ?? document.querySelector(`.pill[data-view="${view}"]`), run: () => setImageView(view) })),
    { group: "image", key: "l", short: "next view", does: "the next view of every image", at: () => !!document.querySelector(".imgmeta .pills"), run: () => setImageView(nextView(S.imageView)) },
    { group: "image", key: ["+", "=", "-"], short: "zoom", does: "zoom the image in, or with - out", at: imagePart(".imgzoom"), run: (e) => zoomFocused(e.key === "-" ? -1 : 1) },
    { group: "image", key: "0", short: "fit", does: "fit the image", at: imagePart(".imgzoom"), run: () => zoomFocused(0) }
  ] : [],
  { group: "show", key: "b", short: "file tree", does: "show or hide the file tree", at: "#side-btn" },
  { group: "show", key: "s", short: "two columns", does: "two columns, or one", at: "#split-btn" },
  { group: "show", key: "w", short: "wrap lines", does: "wrap long lines, or not", at: "#wrap-btn" },
  { group: "show", key: "N", short: "notes", does: "show or hide the agent's notes", at: "#notes-btn" },
  ...COMMITS ? [{ group: "show", key: "h", short: "commits", does: "show or hide the history", at: "#hist-btn" }] : [],
  ...schemeKeys.map((entry) => ({ group: "show", ...entry })),
  { group: "copy", key: "y", short: "comments", does: "copy your comments", at: "#copy-btn" },
  { group: "copy", key: "p", short: "patch", does: "copy the patch", at: "#diff-btn" },
  { group: "copy", key: "Y", short: "patch, comments", does: "copy the patch with the comments and notes in it", at: "#diff-ann-btn" },
  ...DATA.session ? [{ group: "copy", key: "R", short: "resume command", does: "copy the command that resumes the session", at: "#session-btn" }] : []
];
function onTree(does) {
  if ("fold" in does) {
    setFold(does.fold, !S.folded.has(foldKey(does.fold)));
    return;
  }
  gotoFile(does.file);
  closeSideOver();
}
function gotoFile(key) {
  const card = ensureRendered(key);
  if (card) {
    openCard(card);
    card.scrollIntoView({ block: "start" });
  }
  focusFile(key);
}
function applyFilter() {
  const words = $("filter").value, shown = new Set(VIEW.all.filter((x) => passes(x.f, S.filterMode, words)).map((x) => x.f.key));
  for (const el of document.querySelectorAll(".main .fcard, .tree-file"))
    el.classList.toggle("hidden", !shown.has(el.dataset.key));
  for (const kids of document.querySelectorAll(".side .tree-kids")) {
    const empty = ![...kids.querySelectorAll(".tree-file")].some((el) => shown.has(el.dataset.key));
    kids.classList.toggle("hidden", empty);
    kids.previousElementSibling.classList.toggle("hidden", empty);
  }
  if (S.focus >= 0 && isHidden(VIEW.hunks[S.focus].x.f.key))
    clearFocus();
  if (S.ann && !document.querySelector(`:is(.fcard:not(.hidden), .whole) [data-ann="${annKey(S.ann.kind, S.ann.id)}"]`))
    clearAnn();
  spySoon();
}
function clearFocus() {
  S.focus = -1;
  document.querySelectorAll("tbody.hunk.focus, .fbody.focus").forEach((el) => el.classList.remove("focus"));
  document.querySelectorAll(".fhead.focus-file").forEach((el) => el.classList.remove("focus-file"));
}
var histAnchor = null;
function stepLens(dir) {
  if (!HIST_IDS.length)
    return;
  const id = stepped(HIST_IDS, LENS, dir);
  if (!id) {
    toast(dir > 0 ? "no newer commit" : "no older commit");
    return;
  }
  histAnchor = id;
  setLens(new Set([id]));
}
function setLens(sel, then = () => {}) {
  const typing = document.querySelector(".cbox[data-editing] textarea");
  if (typing?.value.trim()) {
    toast("finish or cancel the comment you are writing first");
    typing.focus();
    return;
  }
  withTexts(() => {
    useLens(sel);
    history.replaceState(null, "", hashOf(sel) || location.pathname + location.search);
    rerenderApp();
    drawHistory();
    then();
  });
}
function useLens(sel) {
  LENS = sel;
  VIEW = sel.size ? lensView(DATA.sources, sel, TEXTS, DATA.context) : RANGE;
  if (sel.size)
    applyStoredExpand();
}
var lensFromHash = () => fromHash(location.hash, HIST_IDS);
function renderHistory() {
  const panel = $("commits");
  panel.replaceChildren(...history2(DATA.sources).map((el) => mount(el, onHistory)));
  for (const k of ["adds", "dels"])
    panel.style.setProperty(`--${k}-w`, `${widest(DATA.sources, k)}ch`);
  panel.addEventListener("mousedown", (e) => {
    if (e.shiftKey && e.target.closest(".hc"))
      e.preventDefault();
  });
  drawHistory();
}
function onHistory(does, e) {
  const ctrl = e.ctrlKey || e.metaKey;
  if (does === "close")
    return toggleHistory(false);
  if (does === "unfold") {
    e.stopPropagation();
    e.currentTarget.closest(".hc").classList.toggle("open");
    return;
  }
  if ("select" in does) {
    const { selected, anchor } = clicked(HIST_IDS, LENS, histAnchor, does.select, { ctrl, shift: e.shiftKey });
    histAnchor = anchor;
    setLens(selected);
    return;
  }
  if (ctrl || e.shiftKey)
    return;
  e.stopPropagation();
  histAnchor = does.file;
  const go = () => {
    const key = fileIn(VIEW.sources, does);
    key ? gotoFile(key) : toast("together these commits do not change that file");
  };
  LENS.has(does.file) ? go() : setLens(new Set([does.file]), go);
}
function drawHistory() {
  document.querySelectorAll("#commits .hc").forEach((el) => el.classList.toggle("sel", LENS.has(el.dataset.id)));
}
function toggleHistory(on = !$("commits").classList.contains("open")) {
  $("commits").classList.toggle("open", on);
  document.body.classList.toggle("history-open", on);
  sessionStorage.setItem("dv-history:" + DATA.key, on ? "1" : "");
  drawBar();
}
var COPIED = { session: ["terminal", () => DATA.resume], comments: ["copy", commentsMarkdown2], diff: ["patch", () => diffText(false)], annotated: ["patchComments", () => diffText(true)] };
var PRESSED = {
  side: () => toggleSide(),
  split: () => {
    S.split = !S.split;
    rerenderBodies();
    drawBar();
  },
  wrap: () => {
    S.wrap = !S.wrap;
    document.body.classList.toggle("wrap", S.wrap);
    drawBar();
  },
  notes: toggleNotes,
  hist: () => toggleHistory(),
  all: () => commentOn(onAll),
  more: () => toggleMore(),
  scheme: () => {}
};
function toggleNotes() {
  if (document.body.classList.toggle("hide-notes") && S.ann?.kind === "note")
    clearAnn();
  drawBar();
}
function renderBar() {
  const modes = Object.entries(FILTERS).map(([mode, { title }]) => ({ mode, title, on: mode === S.filterMode }));
  const top = mount(bar(DATA, COMMITS, modes), (does, e) => {
    if ("copy" in does)
      return copyFrom(does, e);
    if (!(does.press in COPIED))
      return PRESSED[does.press]();
    const btn = e.currentTarget, [name, text] = COPIED[does.press], show = (what) => btn.firstChild.replaceWith(mount(icon(what)));
    copyText(text(), () => {
      btn.classList.add("done");
      show("check");
      setTimeout(() => {
        btn.classList.remove("done");
        show(name);
      }, 1200);
    });
  });
  const filter = top.querySelector("#filter"), modesEl = top.querySelector(".modes");
  filter.addEventListener("input", applyFilter);
  modesEl.addEventListener("mousedown", (e) => e.preventDefault());
  modesEl.addEventListener("click", (e) => {
    if (!e.target.dataset.mode)
      return;
    S.filterMode = e.target.dataset.mode;
    modesEl.querySelectorAll(".pill").forEach((p) => p.classList.toggle("on", p === e.target));
    applyFilter();
    filter.focus();
  });
  $("app").before(top);
  top.addEventListener("focusin", (e) => {
    if (e.target.closest(".folded") && !top.classList.contains("more"))
      toggleMore(true);
  });
  TOP_SIZE.observe(top);
}
function drawBar() {
  const top = document.querySelector(".top"), is = (cls) => document.body.classList.contains(cls);
  if (!top)
    return;
  const { on, counts, viewed } = barNow({
    side: !is("no-side"),
    split: S.split,
    wrap: S.wrap,
    notes: notesShown(),
    history: is("history-open"),
    selected: LENS.size,
    commits: COMMITS,
    open: openComments(reviewed()),
    viewed: VIEW.all.filter((x) => changed2(x.f) && MARKS.viewed.has(x.f.key)).length,
    files: VIEW.totals.files
  });
  for (const [id, yes] of Object.entries(on))
    $(id)?.classList.toggle("on", yes);
  for (const [id, n] of Object.entries(counts)) {
    const el = $(id)?.querySelector(".count");
    if (el)
      el.textContent = n;
  }
  top.querySelector(".totals").replaceChildren(mount(plusMinus(VIEW.totals.adds, VIEW.totals.dels)));
  $("viewed-count").textContent = viewed;
  fitTop();
}
function render() {
  const app = $("app"), side = document.createElement("div"), main = document.createElement("div"), layout = document.createElement("div");
  [side.className, main.className, layout.className] = ["side", "main", "layout"];
  const div = (props) => mount({ tag: "div", props, children: [] });
  if (!SERVED)
    app.append(bannerOf(readOnly(HTTP, DATA.key)));
  main.addEventListener("mousedown", (e) => pressAt = [e.clientX, e.clientY]);
  main.addEventListener("click", clickFocus);
  if (LENS.size)
    main.append(bannerOf(lensBar(LENS.size, COMMITS)));
  const slot = slotOf({
    lensed: LENS.size > 0,
    saves: SERVED,
    asked: !!sessionStorage.getItem(ASKED),
    summary: DATA.summary,
    pending: DATA.summaryPending,
    files: VIEW.all.length,
    declined: !!sessionStorage.getItem(DECLINED)
  });
  if (slot) {
    const box = div({ className: "summary" });
    main.append(box);
    if (slot === "awaited")
      awaitSummary(box);
    else if (slot === "given") {
      box.innerHTML = inline(DATA.summary);
      if (SERVED)
        offerRewrite(box);
    } else {
      box.className = "summary pending";
      box.textContent = "No summary yet.";
      offerSummary(box);
    }
  }
  if (DATA.agentText) {
    const box = div({ className: "abox agent-text", innerHTML: `<div class="aref"><span>notes</span></div><div class="atext">${blocks(DATA.agentText)}</div>` });
    box.firstChild.prepend(mount(icon("agent")));
    main.append(box);
  }
  main.append(div({ className: "whole" }));
  const r = reviewed(), strays2 = LENS.size ? [] : strays(r, RANGE.all);
  if (strays2.length)
    main.append(mount(straysBox(strays2, { r, ids: HIST_IDS }), onBox));
  if (!VIEW.all.length)
    main.append(div({ className: "summary pending", textContent: nothingHere(LENS.size > 0) }));
  const unfoldOrCopy = (does, e) => does === "unfold" ? e.currentTarget.closest(".item").classList.toggle("open") : copyFrom(does, e);
  VIEW.sources.forEach((s, si) => {
    for (const { heading, files } of treeSections(s, DATA.generated))
      side.append(mount(heading, copyFrom), mount(tree(files, si, MARKS.viewed, VIEW.churnMax), onTree));
    main.append(...heading(s, VIEW.churnMax, DATA.generated).map((el) => mount(el, unfoldOrCopy)), ...s.files.map(fileCard));
  });
  layout.append(side, main);
  app.append(layout);
  placeWhole();
  document.body.classList.toggle("wrap", S.wrap);
  drawBar();
}
function fitTop() {
  const top = document.querySelector(".top");
  if (!top)
    return;
  const ranked = [...top.querySelectorAll("[data-fold]")], more = top.classList.contains("more");
  top.classList.remove("more");
  const show = (folded) => {
    top.classList.toggle("compact", folded.length > 0);
    ranked.forEach((el) => el.classList.toggle("folded", folded.includes(+el.dataset.fold)));
  };
  const folded = folding(ranked.map((el) => +el.dataset.fold), (tried) => {
    show(tried);
    return top.scrollWidth > top.clientWidth;
  });
  show(folded);
  if (more && folded.length)
    toggleMore(true);
}
function toggleMore(open) {
  open = document.querySelector(".top").classList.toggle("more", open);
  $("more-btn").classList.toggle("on", open);
}
var fitFrame = 0;
addEventListener("resize", () => {
  cancelAnimationFrame(fitFrame);
  fitFrame = requestAnimationFrame(fitTop);
});
var TOP_SIZE = new ResizeObserver((entries) => requestAnimationFrame(() => document.documentElement.style.setProperty("--topbar-h", entries[0].target.offsetHeight + "px")));
function rerenderApp() {
  exitLineMode();
  clearFocus();
  S.ann = null;
  S.folded.clear();
  CARDS.clear();
  io.disconnect();
  spyCard = null;
  $("app").replaceChildren();
  render();
  toggleSide(!document.body.classList.contains("no-side"));
  if ($("filter").value)
    applyFilter();
  scrollTo(0, 0);
  spySoon();
}
var SIDE_OVER = matchMedia("(max-width: 1099px)");
function toggleSide(on = document.body.classList.contains("no-side")) {
  document.body.classList.toggle("no-side", !on);
  drawBar();
}
var sideOver = () => SIDE_OVER.matches && !document.body.classList.contains("no-side");
function closeSideOver() {
  if (sideOver())
    toggleSide(false);
}
function rerenderBodies() {
  exitLineMode();
  const draft = takeDraft();
  for (const card of CARDS.values())
    rebuildBody(card);
  focusHunk(S.focus, { scroll: false });
  drawAnn();
  restoreDraft(draft);
}
function rerenderCard(fileKey) {
  exitLineMode();
  const draft = takeDraft();
  rebuildBody(CARDS.get(fileKey));
  focusHunk(S.focus, { scroll: false });
  drawAnn();
  restoreDraft(draft);
}
function rebuildBody(card) {
  const body = card && card.children[1];
  if (!body || !body.dataset.done)
    return;
  body.replaceChildren();
  delete body.dataset.done;
  card.dispatchEvent(new Event("render"));
}
function takeDraft() {
  const open = document.querySelector(".cbox[data-editing]");
  if (!open)
    return null;
  const ta = open.querySelector("textarea");
  return {
    ref: {
      fileKey: open.dataset.fileKey,
      hi: +open.dataset.hi,
      side: open.dataset.side,
      start: +open.dataset.start,
      end: +open.dataset.end,
      ...open.dataset.re ? { re: +open.dataset.re } : {}
    },
    text: ta.value,
    existingId: open.dataset.existingId ? +open.dataset.existingId : null,
    focused: document.activeElement === ta,
    caret: [ta.selectionStart, ta.selectionEnd]
  };
}
function restoreDraft(draft) {
  if (!draft || document.querySelector(".cbox[data-editing]"))
    return;
  ensureRendered(draft.ref.fileKey);
  const existing = draft.existingId ? FILE.review.comments.find((c) => c.id === draft.existingId) : null;
  if (draft.existingId && !existing)
    toast(`C${draft.existingId} was deleted in another tab; what you are typing goes on as a new comment`);
  openCommentEditor(draft.ref, existing, draft.text);
  const ta = document.querySelector(".cbox[data-editing] textarea");
  if (!ta)
    return;
  ta.setSelectionRange(...draft.caret);
  if (!draft.focused)
    ta.blur();
}
var ASKED = "dv-summary-asked:" + DATA.key;
var DECLINED = "dv-summary-declined:" + DATA.key;
function awaitSummary(box) {
  box.className = "summary pending";
  box.textContent = "writing a summary…";
  const deadline = (+sessionStorage.getItem(ASKED) || Date.now()) + GIVES_UP_MS;
  const stop = () => {
    clearInterval(poll);
    sessionStorage.removeItem(ASKED);
  };
  const poll = setInterval(async () => {
    if (Date.now() > deadline) {
      stop();
      noSummary(box, "none came within fifteen minutes");
      return;
    }
    const came = arrived(await fetchBeside(".summary.json"));
    if (!came)
      return;
    stop();
    showSummary(box, came);
  }, 1500);
}
function showSummary(box, came) {
  if (came === "gone") {
    box.remove();
    return;
  }
  if ("summary" in came) {
    box.className = "summary";
    box.innerHTML = inline(DATA.summary = came.summary);
    if (came.error)
      toast("summary not rewritten: " + came.error);
  } else
    box.textContent = "No summary: " + came.failed;
  offerRewrite(box);
}
function noSummary(box, why = "") {
  box.className = "summary pending";
  box.replaceChildren(why ? `No summary: ${why}.` : "No summary yet.", mount(button("", "edit", "write one", "a model reads the diff and says in a paragraph what it does", "write"), () => requestSummary(box)), mount(dismiss("dismiss"), () => {
    sessionStorage.setItem(DECLINED, "1");
    box.remove();
  }));
}
async function offerSummary(box) {
  const came = arrived(await fetchBeside(".summary.json"));
  if (!came || came === "gone") {
    noSummary(box);
    return;
  }
  box.className = "summary";
  showSummary(box, "summary" in came ? { summary: came.summary } : came);
}
async function requestSummary(box) {
  try {
    const answer = await fetch(location.pathname + ".summary.json", { method: "POST" });
    if (!answer.ok) {
      noSummary(box, await answer.text());
      return;
    }
  } catch (e) {
    noSummary(box, "the container hub did not answer");
    return;
  }
  sessionStorage.setItem(ASKED, String(Date.now()));
  awaitSummary(box);
}
async function offerRewrite(box) {
  const sidecar = await fetchBeside(".summary.json"), watched = FROM_WATCH && !!(await fetchBeside(".watch.json"))?.alive;
  const offer = rewrite(sidecar, DATA.size, watched, (at) => new Date(at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }));
  if (offer)
    box.append(mount({
      tag: "button",
      props: { className: "rewrite" + (offer.stale ? " stale" : ""), title: offer.title, ariaLabel: "write the summary again", do: "again" },
      children: [icon("again")]
    }, () => requestSummary(box)));
}
var READY = loadState().then(() => {
  if (MARKS.expand.size || lensFromHash().size)
    return unpacked();
});
READY.then(() => {
  applyStoredExpand();
  const lens = lensFromHash();
  if (lens.size)
    useLens(lens);
  renderBar();
  render();
  toggleSide(!SIDE_OVER.matches);
  renderHistory();
  wireJump();
  pageKeys(KEYS, "diffview", DETAIL);
  drawBar();
  if (sessionStorage.getItem("dv-history:" + DATA.key))
    toggleHistory(true);
  spySoon();
  if (UNSAVED)
    persist();
});
var SCROLL_KEY = "dv-scroll:" + DATA.key;
addEventListener("pagehide", () => {
  if (spyCard)
    sessionStorage.setItem(SCROLL_KEY, JSON.stringify({ key: spyCard.dataset.key, top: spyCard.getBoundingClientRect().top }));
});
var savedScroll = JSON.parse(sessionStorage.getItem(SCROLL_KEY));
sessionStorage.removeItem(SCROLL_KEY);
if (savedScroll)
  READY.then(() => {
    const card = ensureRendered(savedScroll.key);
    if (card)
      requestAnimationFrame(() => scrollBy(0, card.getBoundingClientRect().top - savedScroll.top));
  });
READY.then(() => {
  if (!SERVED)
    return;
  addEventListener("focus", follow);
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible")
      follow();
  });
  addEventListener("storage", (e) => {
    if (e.key === READING_KEY)
      syncReading();
  });
  if (FROM_WATCH)
    lookAtWatch();
  const page = { path: location.pathname, base: BASE, watched: FROM_WATCH, code: document.querySelector('meta[name="diffview-code"]').content };
  hearHub((ev) => {
    const { follow: moved, look, watch, newer } = heard(ev, page);
    if (moved)
      follow();
    if (look)
      lookAtWatch();
    if (watch)
      onWatch(watch);
    if (newer)
      loadNewer();
  });
});
var BASE = baseOf(location.pathname);
function hearHub(told) {
  let hubTab = false;
  try {
    hubTab = parent !== window && parent.HUB_TELLS_PAGES === true;
  } catch (e) {}
  if (hubTab) {
    window.hubTold = told;
    return;
  }
  const listen = (tell) => {
    const stream = new EventSource(BASE + "/events/pages");
    stream.onopen = () => tell({ type: "again" });
    stream.onmessage = (e) => tell(relayed(JSON.parse(e.data), BASE));
  };
  if (!navigator.locks || !window.BroadcastChannel)
    return listen(told);
  const name = "diffview-told" + BASE, channel = new BroadcastChannel(name);
  channel.onmessage = (e) => told(e.data);
  navigator.locks.request(name, () => new Promise(() => listen((ev) => {
    channel.postMessage(ev);
    told(ev);
  })));
}
async function lookAtWatch() {
  const watch = await fetchBeside(".watch.json");
  if (watch)
    onWatch(watch);
}
var NEWER_WAITS = false;
function onWatch(watch) {
  watcherStopped(!watch.alive, watch);
  if (newerBuild(watch, DATA.generated))
    loadNewer();
}
function loadNewer() {
  NEWER_WAITS = true;
  reloadWhenFree();
}
function reloadWhenFree() {
  if (reloadWouldLose())
    return;
  try {
    if (parent !== window)
      parent.pageFree?.(window);
  } catch (e) {}
  if (NEWER_WAITS)
    location.reload();
}
addEventListener("click", reloadWhenFree);
function reloadWouldLose() {
  return !!(document.querySelector(".cbox[data-editing]") || LINE || FILE.stuck);
}
window.reloadWouldLose = reloadWouldLose;
var watcherBarDismissed = false;
function watcherStopped(stopped, watch) {
  const bar = document.querySelector(".watchgone");
  if (!stopped) {
    bar?.remove();
    watcherBarDismissed = false;
    return;
  }
  if (!bar && !watcherBarDismissed)
    showBanner(notFollowing(!!watch.gone, DATA.restart), () => {
      watcherBarDismissed = true;
    });
}
