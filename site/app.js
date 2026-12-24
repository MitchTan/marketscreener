"use strict";

const HORIZONS = [["1d", "1D", "1 day"], ["1w", "1W", "1 week"], ["1m", "1M", "1 month"]];
const $ = (id) => document.getElementById(id);
const state = { view: "markets", group: "all", sort: null, descending: true };
let screen, news, summary, bySymbol;

/* Build an element. Text always goes in as text, never as HTML. */
function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value === undefined || value === false) continue;
    if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value === true ? "" : value);
  }
  node.append(...children.flat().filter((child) => child !== null && child !== undefined && child !== false));
  return node;
}
function svg(tag, props = {}, ...children) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [key, value] of Object.entries(props)) node.setAttribute(key, value);
  node.append(...children);
  return node;
}

const signed = (value, digits) => {
  const text = Math.abs(value).toFixed(digits);
  return Number(text) === 0 ? text : (value > 0 ? "+" : "\u2212") + text;
};
const pct = (value, digits = 1) => (value === null ? "n/a" : signed(value, digits) + "%");
const sd = (value) => (value === null ? "n/a" : signed(value, 1) + " SD");
const price = (value) => value.toLocaleString("en-SG", value >= 10
  ? { minimumFractionDigits: 2, maximumFractionDigits: 2 }
  : { minimumFractionDigits: 4, maximumFractionDigits: 4 });
const day = (iso, options) => new Date(iso + "T00:00:00Z")
  .toLocaleDateString("en-SG", { timeZone: "UTC", day: "numeric", month: "short", ...options });
function ago(iso) {
  const hours = Math.floor((Date.now() - new Date(iso)) / 36e5);
  if (hours < 1) return "just now";
  return hours < 24 ? `${hours}h ago` : `${Math.floor(hours / 24)}d ago`;
}
const safeLink = (url) => (/^https:\/\//.test(url) ? url : undefined);

/* Shade by size in SD: nothing under 1, strongest at 3 and above. */
function moveCell(move, digits) {
  const size = move.sd === null ? 0 : Math.min(Math.abs(move.sd), 3);
  const heat = size < 1 ? 0 : 0.1 + (size - 1) * 0.14;
  return el("td", { class: "move" }, el("div", {
    class: `${move.pct >= 0 ? "up" : "down"}${heat ? " heat" : ""}`, style: `--heat:${heat.toFixed(2)}`,
  }, pct(move.pct, digits), el("small", {}, sd(move.sd))));
}

function linePath(values, x, y) {
  let path = "", drawing = false;
  values.forEach((value, i) => {
    if (value === null) { drawing = false; return; }
    path += `${drawing ? "L" : "M"}${x(i).toFixed(1)} ${y(value).toFixed(1)}`;
    drawing = true;
  });
  return path;
}
function range(values) {
  const known = values.filter((value) => value !== null);
  const low = Math.min(...known), high = Math.max(...known);
  return { low, high, span: high - low || 1 };
}
function sparkline(values) {
  const { low, span } = range(values);
  return svg("svg", { class: "spark", viewBox: "0 0 60 28", preserveAspectRatio: "none", "aria-hidden": "true" },
    svg("path", { d: linePath(values, (i) => (i / (values.length - 1)) * 60, (v) => 26 - ((v - low) / span) * 24) }));
}

function visibleGroups() {
  return screen.groups.filter((group) => state.group === "all" || group.id === state.group);
}

function renderMarkets() {
  const lead = el("button", { class: "lead", onclick: () => show("briefing") },
    el("span", {}, summary?.by === "claude" ? "AI briefing" : "Today"), summary?.headline ?? "");
  $("markets").replaceChildren(...(summary && state.group === "all" ? [lead] : []), ...visibleGroups().map(marketGroup));
}
function marketGroup(group) {
  const rows = [...group.assets];
  const digits = ["fx", "rates"].includes(group.id) ? 2 : 1; // their moves are small
  if (state.sort) {
    const key = (asset) => asset.moves[state.sort].sd ?? asset.moves[state.sort].pct ?? 0;
    rows.sort((a, b) => (state.descending ? key(b) - key(a) : key(a) - key(b)));
  }
  const heads = HORIZONS.map(([id, label, long]) => el("th", {
    scope: "col", class: "c-move",
    "aria-sort": state.sort === id && (state.descending ? "descending" : "ascending"),
  }, el("button", { "aria-label": `Sort by ${long} move`, onclick: () => sortBy(id) },
    label + (state.sort === id ? (state.descending ? " ↓" : " ↑") : ""))));
  return el("div", { class: "group" },
    el("h2", {}, group.name), el("p", {}, group.note),
    el("table", { class: "screen" },
      el("thead", {}, el("tr", {}, el("th", { scope: "col" }, "Asset"), el("th", { scope: "col", class: "c-chart", style: "text-align:left" }, "6M"), heads)),
      el("tbody", {}, rows.map((asset) => el("tr", { onclick: () => openSheet(asset.symbol) },
        el("th", { scope: "row" }, el("button", { "aria-haspopup": "dialog" }, asset.name,
          el("small", {}, asset.symbol + (asset.stale_from ? ` · ${day(asset.stale_from)}` : "")))),
        el("td", {}, sparkline(asset.chart)),
        HORIZONS.map(([id]) => moveCell(asset.moves[id], digits)))))));
}
/* First tap: biggest rises first. Second: biggest falls. Third: original order. */
function sortBy(id) {
  if (state.sort !== id) Object.assign(state, { sort: id, descending: true });
  else if (state.descending) state.descending = false;
  else state.sort = null;
  renderMarkets();
}

function stories(items, withSymbol) {
  return el("ul", { class: "stories" }, items.map((item) => el("li", {},
    el("a", { href: safeLink(item.link), target: "_blank", rel: "noopener noreferrer" },
      el("span", { class: "t" }, item.title),
      el("small", {}, [withSymbol && item.name, item.source, item.time && ago(item.time)].filter(Boolean).join(" · "))))));
}

function renderBriefing() {
  if (!summary) return $("briefing").replaceChildren(el("p", { class: "notice" }, "There is no briefing yet."));
  const byClaude = summary.by === "claude";
  const groups = screen.groups.filter((group) => summary.groups[group.id]);
  $("briefing").replaceChildren(
    el("div", { class: "block" },
      el("p", { class: "headline" }, summary.headline), el("p", {}, summary.overview),
      el("p", { class: "muted small" }, `${byClaude ? "Written by AI from the day's moves and headlines. Check before relying on it." : "Listed by size of move. AI notes are not switched on."} Close of ${day(summary.as_of)}.`)),
    groups.length ? el("div", { class: "block" }, groups.map((group) => [el("h3", { class: "small muted" }, group.name), el("p", { style: "margin-bottom:12px" }, summary.groups[group.id])])) : "",
    el("div", { class: "block" }, el("h2", {}, "Most unusual moves"),
      summary.movers.filter((mover) => bySymbol[mover.symbol]).map((mover) => {
        const asset = bySymbol[mover.symbol], move = asset.moves["1d"];
        return el("div", { class: "mover" },
          el("button", { "aria-haspopup": "dialog", onclick: () => openSheet(asset.symbol) }, el("span", {}, asset.name), el("span", {}, `${pct(move.pct)} · ${sd(move.sd)}`)),
          mover.note && el("p", {}, mover.note),
          mover.sources.length > 0 && stories(mover.sources));
      })));
}

/* Top stories: the leading headlines of each class's biggest movers. */
function topStories(group, limit) {
  const ranked = [...group.assets].sort((a, b) => Math.abs(b.moves["1d"].sd ?? 0) - Math.abs(a.moves["1d"].sd ?? 0));
  const seen = new Set(), out = [];
  for (let depth = 0; depth < 6; depth++) for (const asset of ranked) {
    const item = news.assets[asset.symbol]?.[depth];
    if (!item || seen.has(item.title)) continue;
    seen.add(item.title);
    out.push({ ...item, name: asset.name });
    if (out.length === limit) return out;
  }
  return out;
}
function renderNews() {
  const all = state.group === "all";
  $("news").replaceChildren(...visibleGroups().map((group) => {
    const items = topStories(group, all ? 5 : 25);
    return el("div", { class: "block" }, el("h2", {}, group.name),
      items.length ? stories(items, true) : el("p", { class: "muted" }, "No recent headlines."));
  }));
}

function bigChart(asset) {
  const width = Math.min(document.documentElement.clientWidth, 720) - 32, height = 170;
  const values = asset.chart, dates = screen.dates;
  const { low, high, span } = range(values);
  const right = 56, top = 12, bottom = 24;
  const x = (i) => 4 + (i / (values.length - 1)) * (width - right - 4);
  const y = (v) => top + (1 - (v - low) / span) * (height - top - bottom);
  const cross = svg("line", { class: "cross", y1: top, y2: height - bottom, visibility: "hidden" });
  const dot = svg("circle", { class: "dot", r: 5, visibility: "hidden" });
  const readout = el("p", { class: "readout", "aria-live": "off" });
  const reset = () => {
    cross.setAttribute("visibility", "hidden"); dot.setAttribute("visibility", "hidden");
    const first = values.find((v) => v !== null);
    readout.textContent = `6 months: ${pct((values.at(-1) / first - 1) * 100)}`;
  };
  const node = svg("svg", { viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": `${asset.name}, six-month price, low ${price(low)}, high ${price(high)}` });
  for (const value of high === low ? [high] : [high, low]) node.append(
    svg("line", { class: "grid", x1: 4, x2: width - right, y1: y(value), y2: y(value) }),
    svg("text", { x: width, y: y(value) + 4, "text-anchor": "end" }, price(value)));
  let month = dates[0].slice(0, 7);
  dates.forEach((date, i) => {
    if (date.slice(0, 7) === month) return;
    month = date.slice(0, 7);
    if (x(i) < width - right - 14) node.append(svg("text", { x: x(i), y: height - 6, "text-anchor": "middle" }, day(date, { day: undefined })));
  });
  node.append(svg("path", { class: "line", d: linePath(values, x, y) }), cross, dot);
  const track = (event) => {
    const box = node.getBoundingClientRect();
    const at = ((event.clientX - box.left) / box.width) * width;
    const i = Math.max(0, Math.min(values.length - 1, Math.round(((at - 4) / (width - right - 4)) * (values.length - 1))));
    if (values[i] === null) return;
    for (const key of ["x1", "x2"]) cross.setAttribute(key, x(i));
    dot.setAttribute("cx", x(i)); dot.setAttribute("cy", y(values[i]));
    cross.setAttribute("visibility", "visible"); dot.setAttribute("visibility", "visible");
    readout.textContent = `${day(dates[i], { year: "numeric" })}: ${price(values[i])}`;
  };
  node.addEventListener("pointerdown", track);
  node.addEventListener("pointermove", track);
  node.addEventListener("pointerleave", reset);
  reset();
  return el("div", { class: "chart" }, readout, node);
}

function openSheet(symbol) {
  const asset = bySymbol[symbol], sheet = $("sheet");
  const mover = summary?.movers.find((item) => item.symbol === symbol && item.note);
  const items = news.assets[symbol] ?? [];
  sheet.replaceChildren(el("div", { class: "sheet-body" },
    el("div", { class: "sheet-head" },
      el("div", {}, el("h2", { id: "sheet-title" }, asset.name), el("p", { class: "muted small" }, symbol)),
      el("button", { class: "close", onclick: () => sheet.close() }, "Close")),
    el("p", { class: "last" }, price(asset.last), " ", el("small", {},
      [asset.unit && `SGD per ${asset.unit.toLocaleString("en-SG")} ${symbol.slice(0, 3)}`, `close of ${day(asset.stale_from ?? screen.as_of)}`].filter(Boolean).join(" · "))),
    bigChart(asset),
    el("table", { class: "stats" },
      el("thead", {}, el("tr", {}, ["Period", "Move", "In SD", "1 SD is"].map((text) => el("th", { scope: "col" }, text)))),
      el("tbody", {}, HORIZONS.map(([id, , long]) => {
        const move = asset.moves[id];
        return el("tr", {}, el("th", { scope: "row" }, long), el("td", {}, pct(move.pct, 2)), el("td", {}, sd(move.sd)),
          el("td", {}, move.normal === null ? "n/a" : `±${move.normal.toFixed(2)}%`));
      }))),
    mover && [el("h3", {}, "AI note"), el("p", {}, mover.note), mover.sources.length > 0 && stories(mover.sources)],
    el("h3", {}, "Headlines"),
    items.length ? stories(items) : el("p", { class: "muted" }, "No recent headlines.")));
  sheet.showModal();
  sheet.scrollTop = 0;
}

function show(view) {
  state.view = view;
  for (const name of ["markets", "briefing", "news"]) {
    $(name).hidden = name !== view;
    $("tab-" + name).setAttribute("aria-selected", name === view);
  }
  $("chips").hidden = view === "briefing";
  scrollTo(0, 0);
}
function renderChips() {
  const options = [{ id: "all", short: "All" }, ...screen.groups];
  $("chips").replaceChildren(...options.map((group) => el("button", {
    "aria-pressed": String(state.group === group.id),
    onclick: () => { state.group = group.id; renderChips(); renderMarkets(); renderNews(); scrollTo(0, 0); },
  }, group.short)));
}

/* The published data is encrypted. pipeline/vault.py is the other half of this. */
async function decrypt(blob, passphrase) {
  const material = await crypto.subtle.importKey("raw", new TextEncoder().encode(passphrase), "PBKDF2", false, ["deriveKey"]);
  const key = await crypto.subtle.deriveKey({ name: "PBKDF2", hash: "SHA-256", salt: blob.slice(0, 16), iterations: 600000 },
    material, { name: "AES-GCM", length: 256 }, false, ["decrypt"]);
  const packed = await crypto.subtle.decrypt({ name: "AES-GCM", iv: blob.slice(16, 28) }, key, blob.slice(28));
  return new Response(new Blob([packed]).stream().pipeThrough(new DecompressionStream("gzip"))).json();
}
function askPassphrase(blob, message) {
  const input = el("input", { type: "password", id: "passphrase", autocomplete: "current-password", required: true });
  const status = el("p", { class: "muted small", role: "status" }, message);
  const button = el("button", { class: "primary" }, "Open");
  $("unlock").replaceChildren(el("form", { onsubmit: async (event) => {
    event.preventDefault();
    const passphrase = input.value.trim();
    button.disabled = true;
    try {
      const data = await decrypt(blob, passphrase);
      localStorage.setItem("passphrase", passphrase);
      $("unlock").hidden = true;
      render(data);
    } catch {
      status.textContent = "That passphrase did not work. Try again.";
      button.disabled = false;
      input.select();
    }
  } }, el("label", { for: "passphrase" }, "Passphrase"), input, button, status));
  $("unlock").hidden = false;
  document.querySelector(".tabs").hidden = $("chips").hidden = true;
}
async function start() {
  if (window.SCREENER_DATA) return render(window.SCREENER_DATA);
  let blob;
  try {
    const response = await fetch("data/bundle.enc", { cache: "no-cache" });
    if (!response.ok) throw new Error(response.status);
    blob = await response.arrayBuffer();
  } catch {
    $("notice").textContent = "Prices could not be loaded. Check your connection and reload.";
    $("notice").hidden = false;
    return;
  }
  const saved = localStorage.getItem("passphrase");
  if (!saved) return askPassphrase(blob, "You only need to enter this once on this device.");
  let data;
  try { data = await decrypt(blob, saved); }
  catch { return askPassphrase(blob, "The passphrase has changed. Enter the new one."); }
  render(data);
}
function render(data) {
  document.querySelector(".tabs").hidden = false;
  $("chips").hidden = state.view === "briefing";
  $("notice").hidden = true;
  screen = data.screener;
  news = data.news ?? { assets: {} };
  summary = data.summary ?? null;
  bySymbol = Object.fromEntries(screen.groups.flatMap((group) => group.assets).map((asset) => [asset.symbol, asset]));
  $("asof").textContent = `Close of ${day(screen.as_of, { weekday: "short" })}`;
  if (Date.now() - new Date(screen.as_of) > 5 * 864e5) {
    $("notice").textContent = `These prices are from ${day(screen.as_of, { year: "numeric" })}. The daily update may have stopped.`;
    $("notice").hidden = false;
  }
  if (data.banner) { $("notice").textContent = data.banner; $("notice").hidden = false; }
  renderChips(); renderMarkets(); renderBriefing(); renderNews();
}

for (const name of ["markets", "briefing", "news"]) $("tab-" + name).addEventListener("click", () => show(name));
$("sheet").addEventListener("click", (event) => { if (event.target === $("sheet")) $("sheet").close(); });
/* A home-screen app can stay open for days, so refresh when it comes back. */
document.addEventListener("visibilitychange", () => {
  if (!document.hidden && screen && !window.SCREENER_DATA && !$("sheet").open && Date.now() - loadedAt > 36e5) { loadedAt = Date.now(); start(); }
});
let loadedAt = Date.now();
start();
