"use strict";

const HORIZONS = [["1d", "1D", "1 day"], ["1w", "1W", "1 week"], ["1m", "1M", "1 month"]];
const $ = (id) => document.getElementById(id);
const VIEWS = ["markets", "insights", "ideas", "briefing", "econ", "news", "releases"];
const WITH_CHIPS = ["markets", "insights", "ideas", "news", "releases"];
const BIG_MOVE = 2; // standard deviations
const INLINE_DAYS = 131; // weekdays in 6 months, for the small charts in the table
const MEASURES = [["daily", "1-month correlation of daily moves", "1M daily"], ["weekly", "2-month correlation of weekly moves", "2M weekly"]];
const RANGES = {
  "1M": [21, "1 month"], "3M": [63, "3 months"], "6M": [126, "6 months"], "1Y": [252, "1 year"],
  "3Y": [756, "3 years"], "5Y": [1260, "5 years"], "10Y": [2520, "10 years"], Full: [Infinity, ""],
};
const WEEKDAY = 252 / 261; // prices are kept for every weekday, and the ranges above count trading days
const PRICE_RANGES = ["1M", "3M", "6M", "1Y", "5Y", "Full"];
const INSIGHT_RANGES = ["1Y", "3Y", "5Y", "10Y"];
const WEEKLY = 5; // the small Insights charts hold one point for every 5 days
const state = { view: "markets", range: "Full", insightRange: "3Y", group: "all", sort: null, descending: true, bigOnly: false,
  release: { side: "ahead", country: "all", topic: "all", keyOnly: true, all: false, range: "5Y" } };
let screen, news, summary, releases, macro, portfolios, ideas, bySymbol; // ideas is the portfolio on show

/* Build an element. Text always goes in as text, never as HTML. */
function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value === undefined || value === false) continue;
    if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value === true ? "" : value);
  }
  node.append(...children.flat(Infinity).filter((child) => child !== null && child !== undefined && child !== false));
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
/* Table cells are narrow, so SD is written as σ and big numbers lose their decimals. */
const sigma = (value) => (value === null ? "n/a" : signed(value, Math.abs(value) >= 9.95 ? 0 : 1) + "σ");
const short = (value, digits) => {
  const size = value === null ? 0 : Math.abs(value);
  return pct(value, size >= 9.95 ? 0 : size >= 0.995 ? 1 : digits).replace(/^(.)0\.(\d\d)/, "$1.$2");
};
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

/* Green or red unless the figure reads as zero: faint for small moves, strongest at 3 SD and above.
   perSd is how many of the move's own SDs count as one, for moves measured on another scale. */
function moveCell(move, digits, perSd = 1) {
  const text = short(move.pct, digits), size = Math.min(Math.abs(move.sd ?? 0) / perSd, 3);
  const heat = size < 1 ? 0.07 + size * 0.05 : 0.12 + (size - 1) * 0.13;
  const tone = text.startsWith("+") ? "up heat" : text.startsWith("\u2212") ? "down heat" : "";
  return el("td", { class: "move" }, el("div", { class: tone, style: `--heat:${heat.toFixed(2)}` }, text, el("small", {}, sigma(move.sd))));
}
const PEAK_SCALE = Math.sqrt(21); // a drop from the peak is in daily SDs, so shade it by monthly ones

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
/* "up" or "down" over the whole chart, which sets the colour of its line. */
function trend(values) {
  return values.at(-1) >= values.find((value) => value !== null) ? "rise" : "fall";
}
/* Ticks and short date labels under a small chart: quarter starts for a year or less, years beyond that.
   A compact axis has room on a phone for only the label nearest the middle, so the rest are marked "extra". */
function miniAxis(dates, compact = false) {
  const inMonths = dates.length && new Date(dates.at(-1)) - new Date(dates[0]) < 400 * 864e5;
  const part = inMonths ? 7 : 4;
  let marks = dates.map((_, i) => i).filter((i) => i && dates[i].slice(0, part) !== dates[i - 1].slice(0, part)
    && (!inMonths || ["01", "04", "07", "10"].includes(dates[i].slice(5, 7))));
  const every = Math.ceil(marks.length / 4);
  marks = marks.filter((_, k) => (marks.length - 1 - k) % every === 0);
  const offCentre = (i) => Math.abs(i / (dates.length - 1) - 0.5);
  const middle = marks.reduce((best, i) => (offCentre(i) < offCentre(best) ? i : best), marks[0]);
  return el("div", { class: "axis", "aria-hidden": "true" }, marks.map((i) => {
    const at = (1 + (i / (dates.length - 1)) * 56) / 60 * 100, style = `left:${at.toFixed(1)}%`;
    const place = at < 12 ? "first" : at > 88 ? "final" : "";
    return [el("i", { style }), el("span", { class: `${place} ${compact && i !== middle ? "extra" : ""}`, style },
      inMonths ? day(dates[i], { day: undefined }).slice(0, 3) : `\u2019${dates[i].slice(2, 4)}`)];
  }));
}
/* The dashed line marks where the period started. */
function sparkline(values, tone) {
  const { low, span } = range(values), from = values.find((value) => value !== null);
  const x = (i) => 1 + (i / (values.length - 1)) * 56, y = (v) => 25 - ((v - low) / span) * 22;
  const node = svg("svg", { class: `spark ${tone}`, viewBox: "0 0 60 28", preserveAspectRatio: "none", "aria-hidden": "true" },
    svg("path", { class: "from", d: `M0 ${y(from)}H60` }), svg("path", { d: linePath(values, x, y) }));
  return node;
}
/* The two shapes between a line and zero: green where it is above, red where it is below. */
function zeroFill(values, x, y) {
  return [["over", Math.max], ["under", Math.min]].map(([name, clamp]) => {
    let path = "", start = null;
    const close = (i) => { if (start !== null) path += `L${x(i).toFixed(1)} ${y(0).toFixed(1)}Z`; start = null; };
    values.forEach((value, i) => {
      if (value === null) return close(i - 1);
      if (start === null) { start = i; path += `M${x(i).toFixed(1)} ${y(0).toFixed(1)}`; }
      path += `L${x(i).toFixed(1)} ${y(clamp(value, 0)).toFixed(1)}`;
    });
    close(values.length - 1);
    return svg("path", { class: name, d: path });
  });
}
/* The last stretch of a series. step is how many days apart its points are. */
function lastPart(values, id, step = 1) {
  const length = RANGES[id][0];
  return length === Infinity ? values : values.slice(-Math.round(length / step) - 1);
}
function zeroSpark(weekly, mean, look = "") {
  const values = lastPart(weekly, state.insightRange, WEEKLY);
  const { low, span } = range([...values, 0]);
  const x = (i) => 1 + (i / (values.length - 1)) * 56, y = (v) => 25 - ((v - low) / span) * 22;
  const node = svg("svg", { class: `spark corr ${look}`, viewBox: "0 0 60 28", preserveAspectRatio: "none", "aria-hidden": "true" },
    ...zeroFill(values, x, y), svg("path", { class: "zero", d: `M0 ${y(0)}H60` }));
  if (typeof mean === "number") node.append(svg("path", { class: "mean", d: `M0 ${y(mean)}H60` }));
  node.append(svg("path", { d: linePath(values, x, y) }));
  /* A zero-length line with round ends stays a round dot however the chart is stretched. */
  if (values.at(-1) !== null) node.append(svg("path", { class: "end", d: `M${x(values.length - 1)} ${y(values.at(-1))}h0.01` }));
  return node;
}

function visibleGroups() {
  return screen.groups.filter((group) => state.group === "all" || group.id === state.group);
}

/* Each class can be seen two ways: funds or indices, SGD or USD. The choice is kept on the device. */
const otherSide = JSON.parse(localStorage.getItem("other-side") ?? "{}");
const shownAssets = (group) => (group.other && otherSide[group.id] ? group.other.assets : group.assets);
function sideSwitch(group) {
  return el("div", { class: "switch sides", role: "group", "aria-label": `${group.name}, shown as` }, group.other.names.map((name, i) => el("button", {
    "aria-pressed": String(Boolean(otherSide[group.id]) === Boolean(i)),
    onclick: () => { otherSide[group.id] = Boolean(i); localStorage.setItem("other-side", JSON.stringify(otherSide)); renderMarkets(); },
  }, name)));
}
const isBigMover = (asset) => HORIZONS.some(([id]) => Math.abs(asset.moves[id].sd ?? 0) > BIG_MOVE);

function renderMarkets() {
  const groups = visibleGroups();
  const big = groups.flatMap(shownAssets).filter(isBigMover).length;
  const filter = el("div", { class: "filter" },
    el("button", { "aria-pressed": String(state.bigOnly), onclick: () => { state.bigOnly = !state.bigOnly; renderMarkets(); } }, `Big movers (${big})`),
    el("span", {}, `Over ${BIG_MOVE} SD on 1D, 1W or 1M`));
  const shown = state.bigOnly ? groups.filter((group) => shownAssets(group).some(isBigMover)) : groups;
  const lead = el("button", { class: "lead", onclick: () => show("briefing") },
    el("span", {}, summary?.by === "claude" ? "AI briefing" : "Today"), summary?.headline ?? "");
  const legend = el("p", { class: "muted small", style: "padding-top:10px" }, "Small figures are in SD (σ), and stronger colour means a more unusual move. Peak is the drop from the highest close, with its SD based on daily moves. The dashed line on each chart is the price six months ago.");
  $("markets").replaceChildren(...(summary && state.group === "all" ? [lead] : []), filter, legend, ...shown.map(marketGroup),
    ...(shown.length ? [] : [el("p", { class: "group muted" }, "Nothing here moved that much.")]));
}
function marketGroup(group) {
  const flipped = group.other && otherSide[group.id];
  const rows = shownAssets(group).filter((asset) => !state.bigOnly || isBigMover(asset));
  const digits = ["fx", "rates"].includes(group.id) ? 2 : 1; // their moves are small
  if (state.sort) {
    const key = (asset) => (state.sort === "rsi" ? asset.rsi : state.sort === "peak" ? asset.peak.pct : asset.moves[state.sort].sd ?? asset.moves[state.sort].pct) ?? 0;
    rows.sort((a, b) => (state.descending ? key(b) - key(a) : key(a) - key(b)));
  }
  const heads = [...HORIZONS.map(([id, label, long]) => [id, label, `${long} move`]), ["peak", "Peak", "distance from peak"], ["rsi", "RSI", "14-day RSI"]].map(([id, label, long]) => el("th", {
    scope: "col", class: `c-${{ rsi: "rsi", peak: "peak" }[id] ?? "move"}`,
    "aria-sort": state.sort === id && (state.descending ? "descending" : "ascending"),
  }, el("button", { "aria-label": `Sort by ${long}`, onclick: () => sortBy(id) },
    label + (state.sort === id ? (state.descending ? " ↓" : " ↑") : ""))));
  return el("div", { class: "group" },
    el("h2", {}, flipped && group.id === "fx" ? "FX vs USD" : group.name), group.other && sideSwitch(group), el("p", {}, `${flipped ? group.other.note : group.note}.`),
    el("table", { class: "screen" },
      el("thead", {}, el("tr", {}, el("th", { scope: "col" }, "Asset"), el("th", { scope: "col", class: "c-chart", style: "text-align:left" }, "6M"), heads)),
      el("tbody", {}, rows.map((asset) => el("tr", { onclick: () => openSheet(asset.symbol) },
        el("th", { scope: "row" }, el("button", { "aria-haspopup": "dialog" }, asset.label ?? asset.name,
          el("small", {}, asset.code ?? asset.symbol, volumeNote(asset) && ` ${volumeNote(asset)}`, asset.stale_from && ` ${day(asset.stale_from).replace(/ /g, "\u00a0")}`))),
        el("td", {}, sparkline(asset.chart.slice(-INLINE_DAYS), trend(asset.chart.slice(-INLINE_DAYS))), miniAxis(screen.dates.slice(-INLINE_DAYS), true)),
        HORIZONS.map(([id]) => moveCell(asset.moves[id], digits)),
        moveCell(asset.peak, 1, PEAK_SCALE), rsiCell(asset.rsi))))));
}
const RSI_ZONES = [
  [(v) => v > 90, "very-high", "v. high", "very high, above 90"], [(v) => v > 70, "high", "high", "high, above 70"],
  [(v) => v < 10, "very-low", "v. low", "very low, below 10"], [(v) => v < 30, "low", "low", "low, below 30"],
];
const rsiZone = (value) => (value === null ? undefined : RSI_ZONES.find(([test]) => test(value)));
function rsiCell(value) {
  const zone = rsiZone(value);
  return el("td", { class: "rsi" }, el("div", { class: zone?.[1] ?? "" }, value === null ? "n/a" : value.toFixed(0), zone && el("small", {}, zone[2])));
}
/* First tap: biggest rises first. Second: biggest falls. Third: original order. */
function sortBy(id) {
  if (state.sort !== id) Object.assign(state, { sort: id, descending: true });
  else if (state.descending) state.descending = false;
  else state.sort = null;
  renderMarkets();
}

/* In a briefing, a source shows when it was published, since "2h ago" would not say how it relates to the close. */
const published = (iso) => `${inSingapore(iso, { weekday: "short", day: "numeric", month: "short", hour: "numeric", minute: "2-digit" })} SGT`;
function stories(items, { withSymbol, dated } = {}) {
  return el("ul", { class: "stories" }, items.map((item) => el("li", {},
    el("a", { href: safeLink(item.link), target: "_blank", rel: "noopener noreferrer" },
      el("span", { class: "t" }, item.title),
      el("small", {}, [withSymbol && item.name, item.source, item.time && (dated ? published(item.time) : ago(item.time))].filter(Boolean).join(" · "))))));
}

function renderBriefing() {
  if (!summary) return $("briefing").replaceChildren(el("p", { class: "notice" }, "There is no briefing yet."));
  const byClaude = summary.by === "claude";
  const groups = screen.groups.filter((group) => summary.groups[group.id]), told = summary.stories ?? [];
  const words = [summary.overview, ...told.map((story) => story.text), ...Object.values(summary.groups), ...summary.movers.map((mover) => mover.note)].join(" ").split(/\s+/).length;
  const about = [summary.edition === "weekend" ? "Weekend edition" : "", `Prices at the close of ${day(summary.as_of, { weekday: "short" })}`,
    summary.generated_at && `written ${published(summary.generated_at)}`, words > 400 && `${Math.round(words / 220)} min read`].filter(Boolean).join(" · ");
  $("briefing").replaceChildren(
    el("div", { class: "block" },
      el("p", { class: "muted small" }, about), el("p", { class: "headline" }, summary.headline), el("p", {}, summary.overview),
      el("p", { class: "muted small" }, `${byClaude ? "Written by AI from the day's moves and headlines. Check before relying on it." : "Listed by size of move. AI notes are not switched on."}`)),
    told.length ? el("div", { class: "block" }, el("h2", {}, "What happened"), told.map((story) => el("article", { class: "story" },
      el("h3", {}, story.title), story.text.split(/\n+/).filter(Boolean).map((text) => el("p", {}, text)),
      story.sources.length > 0 && el("details", {}, el("summary", {}, `Sources (${story.sources.length})`), stories(story.sources, { dated: true }))))) : "",
    groups.length ? el("div", { class: "block" }, el("h2", {}, "By asset class"), groups.map((group) => [el("h3", { class: "small muted" }, group.name), el("p", { style: "margin-bottom:12px" }, summary.groups[group.id])])) : "",
    el("div", { class: "block" }, el("h2", {}, "Most unusual moves"),
      summary.movers.filter((mover) => bySymbol[mover.symbol]).map((mover) => {
        const asset = bySymbol[mover.symbol], move = asset.moves["1d"];
        return el("div", { class: "mover" },
          el("button", { "aria-haspopup": "dialog", onclick: () => openSheet(asset.symbol) }, el("span", {}, asset.name), el("span", {}, `${pct(move.pct)} · ${sd(move.sd)}`)),
          mover.note && el("p", {}, mover.note),
          mover.sources.length > 0 && stories(mover.sources, { dated: true }));
      })),
    summary.watch?.length ? el("div", { class: "block" }, el("h2", {}, "What to watch"), el("ul", { class: "watch" }, summary.watch.map((text) => el("li", {}, text)))) : "");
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
  const top = all && news.top?.length ? el("div", { class: "block" }, el("h2", {}, "Top stories"), stories(news.top.slice(0, 12))) : "";
  $("news").replaceChildren(top, ...visibleGroups().map((group) => {
    const items = topStories(group, all ? 5 : 25);
    return el("div", { class: "block" }, el("h2", {}, group.name),
      items.length ? stories(items, { withSymbol: true }) : el("p", { class: "muted" }, "No recent headlines."));
  }));
}

/* A month, a quarter or a week, for series that are not daily. */
function periodName(iso, every) {
  if (every === "quarter") return `Q${Math.ceil(Number(iso.slice(5, 7)) / 3)} ${iso.slice(0, 4)}`;
  return day(iso, every === "week" ? { year: "numeric" } : { day: undefined, year: "numeric" });
}
function periodTicks(dates, every) {
  const years = dates.map((_, i) => i).filter((i) => i && dates[i].slice(0, 4) !== dates[i - 1].slice(0, 4));
  const marks = years.length > 1 ? years : dates.map((_, i) => i), step = Math.ceil(marks.length / 5);
  return marks.filter((_, k) => (marks.length - 1 - k) % step === 0)
    .map((i) => [i, years.length > 1 ? dates[i].slice(0, 4) : every === "week" ? day(dates[i]) : day(dates[i], { day: undefined, year: "2-digit" })]);
}
/* About five date labels: days, months or years, depending on the length. */
function dateTicks(dates) {
  const n = dates.length;
  let ticks;
  if (n <= 70) ticks = dates.map((_, i) => i);
  else {
    const part = n > 700 ? 4 : 7;
    ticks = dates.map((_, i) => i).filter((i) => i && dates[i].slice(0, part) !== dates[i - 1].slice(0, part));
  }
  const every = Math.ceil(ticks.length / 5);
  const options = n <= 70 ? {} : n <= 300 ? { day: undefined } : { day: undefined, year: "2-digit" };
  return ticks.filter((_, k) => k % every === Math.floor(every / 2))
    .map((i) => [i, n > 700 ? dates[i].slice(0, 4) : day(dates[i], options)]);
}
/* options: name, tone, format, text (shown until you touch the chart), for correlations mean, and other for a second, dashed line. */
function bigChart(values, dates, { name, tone, format, text, mean, zero, from, every, other, look = "" }) {
  const width = Math.min(document.documentElement.clientWidth, 720) - 24, height = 170;
  const signedChart = zero || mean !== undefined, meanLine = mean !== undefined;
  const { low, high, span } = range(signedChart ? [...values, 0, mean ?? 0] : [...values, ...(other ?? [])]);
  const right = 56, top = 12, bottom = 24;
  const x = (i) => 4 + (i / Math.max(values.length - 1, 1)) * (width - right - 4);
  const y = (v) => top + (1 - (v - low) / span) * (height - top - bottom);
  const cross = svg("line", { class: "cross", y1: top, y2: height - bottom, visibility: "hidden" });
  const dot = svg("circle", { class: "dot", r: 5, visibility: "hidden" });
  const readout = el("p", { class: "readout" });
  const reset = () => {
    cross.setAttribute("visibility", "hidden"); dot.setAttribute("visibility", "hidden");
    readout.textContent = text;
  };
  const node = svg("svg", { viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": `${name}. ${text}` });
  const across = (value, className) => svg("line", { class: className, x1: 4, x2: width - right, y1: y(value), y2: y(value) });
  if (signedChart) node.append(...zeroFill(values, x, y));
  const labels = [];
  const label = (value, words) => {
    if (labels.some((at) => Math.abs(at - y(value)) < 14)) return;
    labels.push(y(value));
    node.append(svg("text", { x: width, y: y(value) + 4, "text-anchor": "end" }, words));
  };
  for (const value of high === low ? [high] : [high, low]) { node.append(across(value, "grid")); label(value, format(value)); }
  if (from !== undefined) { node.append(across(from, "from")); label(from, "start"); }
  if (signedChart) label(0, "0");
  if (meanLine) label(mean, "mean");
  for (const [i, words] of every ? periodTicks(dates, every) : dateTicks(dates)) {
    if (x(i) > 20 && x(i) < width - right - 12) node.append(svg("text", { x: x(i), y: height - 6, "text-anchor": "middle" }, words));
  }
  node.append(svg("path", { class: `line ${tone} ${signedChart && values.length > 600 ? "dense" : ""}`, d: linePath(values, x, y) }));
  if (other) node.append(svg("path", { class: "line other", d: linePath(other, x, y) }));
  if (signedChart) node.append(across(0, "zero"));
  if (meanLine) node.append(across(mean, "mean"));
  node.append(cross, dot);
  if (values.at(-1) !== null) node.append(svg("circle", { class: `last-dot ${tone}`, r: 4, cx: x(values.length - 1), cy: y(values.at(-1)) }));
  const track = (event) => {
    const box = node.getBoundingClientRect();
    const at = ((event.clientX - box.left) / box.width) * width;
    const i = Math.max(0, Math.min(values.length - 1, Math.round(((at - 4) / (width - right - 4)) * (values.length - 1))));
    if (values[i] === null) return;
    for (const key of ["x1", "x2"]) cross.setAttribute(key, x(i));
    dot.setAttribute("cx", x(i)); dot.setAttribute("cy", y(values[i]));
    cross.setAttribute("visibility", "visible"); dot.setAttribute("visibility", "visible");
    readout.textContent = `${every ? periodName(dates[i], every) : day(dates[i], { year: "numeric" })}: ${format(values[i])}${typeof other?.[i] === "number" ? `, expected ${format(other[i])}` : ""}`;
  };
  node.addEventListener("pointerdown", track);
  node.addEventListener("pointermove", track);
  node.addEventListener("pointerleave", reset);
  reset();
  return el("div", { class: `chart ${look}` }, readout, node);
}

/* Range buttons over one or more charts. Starts with the data already on the
   page and swaps in the full history, a separate small file, once it arrives. */
function rangedCharts(file, starting, draw, { ids = PRICE_RANGES, selected = state.range, step = 1, fullStep = 1, onpick = (id) => { state.range = id; } } = {}) {
  const slot = el("div"), buttons = el("div", { class: "ranges", role: "group", "aria-label": "Chart period" });
  const note = el("p", { class: "muted small", role: "status" }, "Loading the full history\u2026");
  let data = starting, spacing = step;
  const render = () => {
    buttons.replaceChildren(...ids.map((id) => el("button", {
      "aria-pressed": String(id === selected), onclick: () => { selected = id; onpick(id); render(); },
    }, id)));
    const cut = ({ dates, values }) => ({ dates: lastPart(dates, selected, spacing), values: lastPart(values, selected, spacing) });
    slot.replaceChildren(...[draw(data, cut, RANGES[selected][1])].flat(Infinity));
  };
  render();
  loadHistory(file).then((full) => { data = full; spacing = fullStep; note.remove(); render(); })
    .catch(() => { note.textContent = "The full history could not be loaded, so this chart stops earlier."; });
  return [buttons, slot, note];
}

function openSheet(symbol) {
  const asset = bySymbol[symbol], sheet = $("sheet");
  const mover = summary?.movers.find((item) => item.symbol === symbol && item.note);
  const items = news.assets[asset.base ?? symbol] ?? [];
  sheet.replaceChildren(el("div", { class: "sheet-body" },
    el("div", { class: "sheet-head" },
      el("div", {}, el("h2", { id: "sheet-title" }, asset.name), el("p", { class: "muted small" }, asset.code ?? symbol)),
      el("button", { class: "close", onclick: () => sheet.close() }, "Close")),
    el("p", { class: "last" }, price(asset.last), " ", el("small", {},
      [asset.quote ?? (asset.unit && `SGD per ${asset.unit.toLocaleString("en-SG")} ${symbol.slice(0, 3)}`), `close of ${day(asset.stale_from ?? screen.as_of)}`].filter(Boolean).join(" · "))),
    rangedCharts(symbol, { dates: screen.dates, values: asset.chart }, (data, cut, words) => {
      const { dates, values } = cut(data);
      const tone = trend(values);
      return bigChart(values, dates, {
        name: asset.name, tone, format: price, from: values.find((v) => v !== null),
        text: `${words && dates.length < data.dates.length ? words[0].toUpperCase() + words.slice(1) : `Since ${day(dates[0], { day: undefined, year: "numeric" })}`}: ${pct((values.at(-1) / values.find((v) => v !== null) - 1) * 100)}`,
      });
    }, { step: WEEKDAY, fullStep: WEEKDAY }),
    el("table", { class: "stats" },
      el("thead", {}, el("tr", {}, ["Period", "Move", "In SD", "1 SD is"].map((text) => el("th", { scope: "col" }, text)))),
      el("tbody", {}, HORIZONS.map(([id, , long]) => {
        const move = asset.moves[id];
        return el("tr", {}, el("th", { scope: "row" }, long), el("td", {}, pct(move.pct, 2)), el("td", {}, sd(move.sd)),
          el("td", {}, move.normal === null ? "n/a" : `±${move.normal.toFixed(2)}%`));
      }))),
    el("table", { class: "stats highs" },
      el("thead", {}, el("tr", {}, ["Below", "Date", "Distance", "In daily SD"].map((text) => el("th", { scope: "col" }, text)))),
      el("tbody", {}, [["Peak", asset.peak], ["1-year high", asset.year_high]].map(([name, high]) => el("tr", {},
        el("th", { scope: "row" }, name), el("td", {}, day(high.date, { year: "2-digit" })), el("td", {}, pct(high.pct)), el("td", {}, sd(high.sd)))))),
    el("p", { class: "rsi-line" }, "14-day RSI ", el("strong", {}, asset.rsi === null ? "n/a" : asset.rsi.toFixed(1)),
      rsiZone(asset.rsi) && `, ${rsiZone(asset.rsi)[3]}`),
    volumeSection(asset),
    mover && [el("h3", {}, "AI note"), el("p", {}, mover.note), mover.sources.length > 0 && stories(mover.sources, { dated: true })],
    el("h3", {}, "Headlines"),
    items.length ? stories(items) : el("p", { class: "muted" }, "No recent headlines.")));
  sheet.showModal();
  sheet.scrollTop = 0;
}

/* Correlations */
const corr = (value) => (value === null ? "n/a" : value.toFixed(2).replace(/^-(?=0\.00$)/, "").replace("-", "\u2212"));
function zCell(z) {
  const size = z === null ? 0 : Math.min(Math.abs(z), 3);
  const heat = size < 1 ? 0 : 0.12 + (size - 1) * 0.12;
  return el("td", { class: "move" }, el("div", { class: "far", style: `--heat:${heat.toFixed(2)}` }, sd(z)));
}
const SPREADS = {
  dispersion: {
    title: "Dispersion", look: "neutral", columns: ["2W avg", "Vs normal"],
    about: "How differently the assets in a group are moving. Each day takes the standard deviation of their returns around the group average, as a two-week moving average. The chart shows it in SD from its two-year mean: above zero, assets are moving further apart than usual.",
    detail: "Each point compares that day with the two years before it.",
  },
  cyclicals: {
    title: "Cyclicals vs defensives", look: "", columns: ["2W gap", "In SD"],
    about: "The cyclical side\u2019s average daily return less the defensive side\u2019s, as a two-week moving average, shown in SD of the past two years. Green means cyclicals are ahead, red means defensives are.",
    detail: "Each point is divided by the SD of the two years before it. The 2W gap adds up the daily differences over the two weeks.",
  },
};
function insightTable(columns, items, cells) {
  const axis = lastPart(screen.insights.dates, state.insightRange, WEEKLY);
  return el("table", { class: "screen insight" },
    el("thead", {}, el("tr", {}, el("th", { scope: "col" }, "Group"), el("th", { scope: "col", class: "c-wide", style: "text-align:left" }, state.insightRange),
      columns.map((name) => el("th", { scope: "col", class: "c-move" }, name)))),
    el("tbody", {}, items.map((item) => {
      const { open, spark, latest, z } = cells(item);
      return el("tr", { onclick: open },
        el("th", { scope: "row" }, el("button", { "aria-haspopup": "dialog" }, item.label)),
        el("td", {}, spark, miniAxis(axis)), el("td", { class: "move latest" }, latest), zCell(z));
    })));
}
function renderInsights() {
  const data = screen.insights;
  if (!data) return $("insights").replaceChildren(el("p", { class: "notice" }, "Insights will appear after the next update."));
  const chooser = insightSwitch();
  if (view.insight === "positions") return $("insights").replaceChildren(...[chooser, ...positionsView(macro.positions)].filter(Boolean));
  if (view.insight === "volume") return $("insights").replaceChildren(...[chooser, ...volumeView()].filter(Boolean));
  $("insights").replaceChildren(
    chooser,
    el("div", { class: "group" }, el("h2", {}, "Rolling correlation"),
      el("p", {}, "How closely assets move together, from \u22121 (opposite) to 1 (in step). \u201cVs mean\u201d is how far the latest value is from its two-year mean. Charts are green above zero and red below, with the mean dashed.")),
    ...MEASURES.map(([id, title]) => el("div", { class: "group" }, el("h3", {}, title),
      insightTable(["Latest", "Vs mean"], data.correlations, (item) => ({
        open: () => openCorrelation(item), spark: zeroSpark(item[id].chart, item[id].mean), latest: corr(item[id].latest), z: item[id].z,
      })))),
    ...Object.entries(SPREADS).map(([kind, spec]) => el("div", { class: "group section" }, el("h2", {}, spec.title), el("p", {}, spec.about),
      insightTable(spec.columns, data[kind], (item) => ({
        open: () => openSpread(kind, item), spark: zeroSpark(item.chart, null, spec.look), latest: spreadValue(kind, item.latest), z: item.z,
      })))));
}
const spreadValue = (kind, value) => (value === null ? "n/a" : kind === "cyclicals" ? pct(value) : value.toFixed(2) + "%");

function insightSheet(item, file, starting, draw, ...rest) {
  const sheet = $("sheet");
  sheet.replaceChildren(el("div", { class: "sheet-body" },
    el("div", { class: "sheet-head" },
      el("div", {}, el("h2", { id: "sheet-title" }, item.name), el("p", { class: "muted small" }, item.note)),
      el("button", { class: "close", onclick: () => sheet.close() }, "Close")),
    rangedCharts(file, starting, draw, { ids: Object.keys(RANGES), selected: state.insightRange, step: WEEKLY, onpick: () => {} }),
    rest));
  sheet.showModal();
  sheet.scrollTop = 0;
}
const starting = (values) => ({ dates: screen.insights.dates.slice(-values.length), values });
function statsTable(heads, rows) {
  return el("table", { class: "stats" },
    el("thead", {}, el("tr", {}, heads.map((text) => el("th", { scope: "col" }, text)))),
    el("tbody", {}, rows.map(([name, ...cells]) => el("tr", {}, el("th", { scope: "row" }, name), cells.map((cell) => el("td", {}, cell))))));
}
function openCorrelation(item) {
  insightSheet(item, `corr-${item.id}`, Object.fromEntries(MEASURES.map(([id]) => [id, starting(item[id].chart)])),
    (data, cut) => MEASURES.map(([id, title]) => {
      const m = item[id];
      if (m.latest === null || !m.sd) return [el("h3", {}, title), el("p", { class: "muted" }, "Not enough history yet.")];
      const { values, dates } = cut(data[id]);
      return [el("h3", {}, title), bigChart(values, dates, {
        name: `${item.name}, ${title}`, tone: "", format: corr, mean: m.mean, text: `Latest ${corr(m.latest)}, ${sd(m.z)} from the mean`,
      })];
    }),
    el("p", { class: "muted small" }, "The dashed line is the mean of the last two years. In early years a group has fewer assets, because some funds are newer."),
    statsTable(["Window", "Latest", "Mean", "1 SD is", "Vs mean"], MEASURES.map(([id, , short]) => [short, corr(item[id].latest), corr(item[id].mean), corr(item[id].sd), sd(item[id].z)])));
}
function openSpread(kind, item) {
  const spec = SPREADS[kind], show = (value) => spreadValue(kind, value);
  insightSheet(item, `${kind}-${item.id}`, { z: starting(item.chart) },
    (data, cut) => {
      const { values, dates } = cut(data.z);
      return bigChart(values, dates, { name: `${item.name}, ${spec.title}`, tone: "", format: sd, zero: true, look: spec.look, text: `Latest ${sd(item.z)}` });
    },
    el("p", { class: "muted small" }, spec.detail),
    statsTable(["", spec.columns[0], "2Y mean", "1 SD is", "In SD"], [["Latest", show(item.latest), show(item.mean), item.sd === null ? "n/a" : item.sd.toFixed(2) + "%", sd(item.z)]]));
}

/* Economic releases. All times are Singapore time. */
const COUNTRIES = { US: "US", EU: "Euro area", UK: "UK", JP: "Japan", CN: "China", SG: "Singapore", AU: "Australia", CA: "Canada", NZ: "New Zealand", CH: "Switzerland" };
const DAYS_LISTED = 10;
const POINTS_APART = { week: 5, month: 21, quarter: 63 }; // in trading days, which the chart periods are counted in
const inSingapore = (iso, options) => new Date(iso).toLocaleString("en-SG", { timeZone: "Asia/Singapore", ...options });
const releaseDay = (iso) => inSingapore(iso, { weekday: "short", day: "numeric", month: "short" });
const releaseTime = (event) => (event.usual ? "usual date" : inSingapore(event.at, { hour: "numeric", minute: "2-digit" }).replace(/\s/g, ""));
const minus = (text) => text.replace("-", "\u2212");
const figure = (text) => (text ? minus(text) : "\u2014");
const unitOf = (text) => (/[%KMBT]$/.exec(text) ?? [""])[0];
/* A gap between two percentages is in percentage points. */
function gapText(gap, actual) {
  if (gap === null) return "\u2014";
  const places = (/\.(\d+)/.exec(actual) ?? ["", ""])[1].length;
  return signed(gap, places) + unitOf(actual).replace("%", "pp");
}
function gapCell(gap, actual) {
  const text = gapText(gap, actual), tone = text.startsWith("+") ? "up heat" : text.startsWith("\u2212") ? "down heat" : "";
  return el("td", { class: "move" }, el("div", { class: tone, style: "--heat:0.14" }, text));
}
const earlierForecast = (event) => event.log.map(([, value]) => value).findLast((value) => value !== event.forecast);

function renderReleases() {
  const pick = state.release;
  $("tab-releases").hidden = !releases; // the page can be switched off in config/releases.json
  if (!releases) return state.view === "releases" && show("markets");
  const now = Date.now(), ahead = pick.side === "ahead";
  const inTime = releases.events.filter((event) => {
    const days = (new Date(event.at) - now) / 864e5 * (ahead ? 1 : -1);
    return days > 0 && (pick.all || days <= DAYS_LISTED);
  });
  const shown = inTime.filter((event) => (pick.country === "all" || event.country === pick.country)
    && (pick.topic === "all" || event.topic === pick.topic) && (!pick.keyOnly || event.key));
  if (!ahead) shown.reverse();
  const button = (words, on, change) => el("button", { "aria-pressed": String(on), onclick: () => { Object.assign(pick, change); renderReleases(); } }, words);
  const topics = [...new Set(releases.events.map((event) => event.topic))].sort();
  const select = el("select", { "aria-label": "Topic", onchange: (event) => { pick.topic = event.target.value; renderReleases(); } },
    ["all", ...topics].map((name) => el("option", { value: name, selected: name === pick.topic }, name === "all" ? "All topics" : name)));
  const heads = ahead ? ["Forecast", "Previous"] : ["Actual", "Forecast", "Surprise"];
  const rows = [];
  shown.forEach((event, i) => {
    const heading = releaseDay(event.at);
    if (!i || heading !== releaseDay(shown[i - 1].at)) rows.push(el("tr", { class: "day" }, el("th", { colspan: heads.length + 1, scope: "colgroup" }, heading)));
    const before = earlierForecast(event);
    const forecast = el("td", { class: "move" }, figure(event.forecast), ahead && before && el("small", {}, `was ${minus(before)}`));
    rows.push(el("tr", { onclick: () => openRelease(event) },
      el("th", { scope: "row" }, el("button", { "aria-haspopup": "dialog" }, event.name, el("small", {}, `${COUNTRIES[event.country]} \u00b7 ${releaseTime(event)}`))),
      ahead ? [forecast, el("td", { class: "move" }, figure(event.previous))]
        : [el("td", { class: "move actual" }, figure(event.actual)), forecast, gapCell(event.surprise, event.actual)]));
  });
  $("releases").replaceChildren(
    el("div", { class: "switch", role: "group", "aria-label": "Which releases" },
      button("Upcoming", ahead, { side: "ahead", all: false }), button("Past", !ahead, { side: "past", all: false }),
      button("Key only", pick.keyOnly, { keyOnly: !pick.keyOnly }), select),
    el("p", { class: "muted small", style: "padding-top:10px" }, ahead
      ? "Singapore time. Forecasts appear in the week of the release. Tap a row for its past figures and how the forecast has changed."
      : "Singapore time. Surprise is actual less forecast: green is above and red is below, which is not the same as good or bad. A dash means no figure found yet."),
    shown.length ? el("table", { class: "screen releases" },
      el("thead", {}, el("tr", {}, el("th", { scope: "col" }, "Release"), heads.map((name) => el("th", { scope: "col", class: "c-figure" }, name)))),
      el("tbody", {}, rows)) : el("p", { class: "group muted" }, `Nothing ${ahead ? "coming up" : "came out"} in this period for these filters.`),
    !pick.all && el("button", { class: "more", onclick: () => { pick.all = true; renderReleases(); } }, ahead ? "Show further ahead" : "Show further back") || "");
}

function openRelease(event) {
  const sheet = $("sheet"), chart = releases.charts[event.base], reports = releases.reports[event.base] ?? [];
  const isOut = new Date(event.at) <= Date.now();
  const forecasts = () => {
    const usable = event.log.map(([date, text]) => [date, parseFloat(text.replace(/[<>,]/g, ""))]).filter(([, value]) => !Number.isNaN(value));
    const title = el("h3", {}, "Forecast by day");
    if (usable.length < 2) {
      return [title, el("p", { class: "muted" }, event.log.length && isOut ? `${minus(event.log[0][1])}. Only one day\u2019s forecast was noted for this one.`
        : event.log.length ? `${minus(event.log[0][1])} on ${day(event.log[0][0])}. It is noted every day until the release, so changes show here from the second day.`
        : isOut ? "No forecast was published." : "No forecast yet. They appear in the week of the release and are noted every day.")];
    }
    const unit = unitOf(event.forecast), places = (/\.(\d+)/.exec(event.forecast) ?? ["", ""])[1].length, changed = earlierForecast(event);
    return [title, bigChart(usable.map(([, value]) => value), usable.map(([date]) => date), {
      name: `${event.name}, forecast by day`, tone: "", format: (value) => minus(value.toFixed(places)) + unit,
      text: changed ? `Now ${minus(event.forecast)}, was ${minus(changed)}` : `${minus(event.forecast)}, no change since ${day(usable[0][0])}`,
    })];
  };
  const history = () => {
    const title = el("h3", {}, "Past figures");
    if (!chart) return [title, el("p", { class: "muted" }, "There is no free official history for this one yet. The chart builds up as new figures come in.")];
    const format = (value) => minus(value.toFixed(chart.decimals)) + chart.unit, step = POINTS_APART[chart.every];
    return [title, rangedCharts(chart.file, { dates: chart.dates, values: chart.values }, (data, cut) => {
      const { dates, values } = cut(data);
      return bigChart(values, dates, { name: event.name, tone: "", format, every: chart.every, zero: chart.zero || undefined,
        text: `Latest ${format(values.at(-1))} for ${periodName(dates.at(-1), chart.every)}` });
    }, { ids: ["1Y", "3Y", "5Y", "10Y", "Full"], selected: state.release.range, step, fullStep: step, onpick: (id) => { state.release.range = id; } }),
    chart.source && el("p", { class: "muted small" }, `Source: ${chart.source}. Includes later revisions, so it can differ from the first figure.`)];
  };
  sheet.replaceChildren(el("div", { class: "sheet-body" },
    el("div", { class: "sheet-head" },
      el("div", {}, el("h2", { id: "sheet-title" }, event.name), el("p", { class: "muted small" }, `${COUNTRIES[event.country]} \u00b7 ${releaseDay(event.at)}, ${releaseTime(event)}`)),
      el("button", { class: "close", onclick: () => sheet.close() }, "Close")),
    statsTable(isOut ? ["", "Actual", "Forecast", "Surprise", "Previous"] : ["", "Forecast", "Previous"],
      [isOut ? ["Figure", figure(event.actual), figure(event.forecast), gapText(event.surprise, event.actual), figure(event.previous)] : ["Figure", figure(event.forecast), figure(event.previous)]]),
    event.by === "web" && el("p", { class: "muted small" }, "Claude found the actual figure on the web: ",
      el("a", { href: safeLink(event.link), target: "_blank", rel: "noopener noreferrer" }, new URL(event.link).hostname.replace(/^www\./, "")), "."),
    event.by === "next report" && el("p", { class: "muted small" }, "The actual figure is the \u201cprevious\u201d value given in the next report, so it may include a revision."),
    isOut ? [history(), forecasts()] : [forecasts(), history()],
    reports.length > 1 && [el("h3", {}, "Forecast against actual"), statsTable(["Date", "Actual", "Forecast", "Surprise"],
      reports.map(([at, actual, forecast, gap]) => [inSingapore(at, { day: "numeric", month: "short", year: "2-digit" }), figure(actual), figure(forecast), gapText(gap, actual)]))]));
  sheet.showModal();
  sheet.scrollTop = 0;
}

function show(name) {
  state.view = name;
  for (const id of VIEWS) {
    $(id).hidden = id !== name;
    $("tab-" + id).setAttribute("aria-selected", id === name);
  }
  $("chips").hidden = !WITH_CHIPS.includes(name);
  if (screen) renderChips();
  scrollTo(0, 0);
}
function renderChips() {
  const chip = (words, on, pick) => el("button", { "aria-pressed": String(on), onclick: pick }, words);
  if (state.view === "releases") {
    const pick = state.release, listed = new Set((releases?.events ?? []).map((event) => event.country));
    $("chips").setAttribute("aria-label", "Country");
    $("chips").replaceChildren(...[["all", "All"], ...Object.entries(COUNTRIES).filter(([id]) => listed.has(id))].map(([id, name]) => chip(name, pick.country === id,
      () => { pick.country = id; renderChips(); renderReleases(); scrollTo(0, 0); })));
    return;
  }
  if (state.view === "insights") {
    $("chips").hidden = view.insight !== "links"; // only those charts share a period
    $("chips").setAttribute("aria-label", "Chart period");
    $("chips").replaceChildren(...INSIGHT_RANGES.map((id) => chip(id, state.insightRange === id, () => { state.insightRange = id; renderChips(); renderInsights(); })));
    return;
  }
  if (state.view === "ideas") {
    $("chips").setAttribute("aria-label", "Portfolio");
    $("chips").replaceChildren(...[...(portfolios?.portfolios ?? []), { id: "compare", name: "Compare" }].map(({ id, name }) => chip(name, picked.portfolio === id, () => openPortfolio(id))));
    const chosen = $("chips").querySelector('[aria-pressed="true"]');
    if (chosen) $("chips").scrollLeft = chosen.offsetLeft - ($("chips").clientWidth - chosen.offsetWidth) / 2;
    return;
  }
  $("chips").setAttribute("aria-label", "Asset class");
  $("chips").replaceChildren(...[{ id: "all", short: "All" }, ...screen.groups].map((group) => chip(group.short, state.group === group.id,
    () => { state.group = group.id; renderChips(); renderMarkets(); renderNews(); scrollTo(0, 0); })));
}

/* The published data is encrypted. pipeline/vault.py is the other half of this. */
const keys = new Map();
function deriveKey(salt, passphrase) {
  const id = passphrase + new Uint8Array(salt).join();
  if (!keys.has(id)) keys.set(id, crypto.subtle.importKey("raw", new TextEncoder().encode(passphrase), "PBKDF2", false, ["deriveKey"])
    .then((material) => crypto.subtle.deriveKey({ name: "PBKDF2", hash: "SHA-256", salt, iterations: 600000 },
      material, { name: "AES-GCM", length: 256 }, false, ["decrypt"])));
  return keys.get(id);
}
async function decrypt(blob, passphrase) {
  const key = await deriveKey(blob.slice(0, 16), passphrase);
  const packed = await crypto.subtle.decrypt({ name: "AES-GCM", iv: blob.slice(16, 28) }, key, blob.slice(28));
  return new Response(new Blob([packed]).stream().pipeThrough(new DecompressionStream("gzip"))).json();
}
async function loadHistory(file) {
  const response = await fetch(`data/history/${file}.enc`, { cache: "no-cache" });
  if (!response.ok) throw new Error(response.status);
  return decrypt(await response.arrayBuffer(), unlockedWith);
}
let unlockedWith;

/* Visits are plain totals on Abacus, a free counting service that needs no account. Only the
   counter's name is sent. #visits shows the totals, #nocount leaves this browser out, #count puts it back. */
const COUNTER = "https://abacus.jasoncameron.dev", COUNTER_SPACE = "screener-q7x2m9kd4w";
const DAYS_SHOWN = 10; // two requests each, and the service allows 30 in 10 seconds
const singaporeDay = (daysAgo = 0) => new Date(Date.now() + 8 * 36e5 - daysAgo * 864e5).toISOString().slice(0, 10);
const counterCall = (action, name) => fetch(`${COUNTER}/${action}/${COUNTER_SPACE}/${name}`, { referrerPolicy: "no-referrer", credentials: "omit", cache: "no-store" });
function countVisit(opened) {
  if (location.protocol !== "https:" || localStorage.getItem("nocount")) return;
  const today = singaporeDay(), names = opened ? ["opened", `opened-${today}`] : ["locked"];
  if (opened && localStorage.getItem("counted") !== today) {
    localStorage.setItem("counted", today);
    names.push(`devices-${today}`);
  }
  for (const name of names) counterCall("hit", name).catch(() => {});
}
async function readCount(name) {
  const response = await counterCall("get", name);
  if (response.status === 404) return 0; // nothing counted yet
  if (!response.ok) throw new Error(response.status);
  return (await response.json()).value;
}
async function openVisits() {
  const sheet = $("sheet"), slot = el("div", {}, el("p", { class: "muted" }, "Loading\u2026"));
  sheet.replaceChildren(el("div", { class: "sheet-body" },
    el("div", { class: "sheet-head" }, el("h2", { id: "sheet-title" }, "Visits"), el("button", { class: "close", onclick: () => sheet.close() }, "Close")), slot));
  if (!sheet.open) sheet.showModal();
  const days = Array.from({ length: DAYS_SHOWN }, (_, i) => singaporeDay(i));
  try {
    const [opened, locked, ...daily] = await Promise.all([readCount("opened"), readCount("locked"),
      ...days.map((date) => Promise.all([readCount(`opened-${date}`), readCount(`devices-${date}`)]))]);
    slot.replaceChildren(
      el("p", {}, `Opened ${opened} times in total. The passphrase box was shown ${locked} times.`),
      statsTable(["Day (SGT)", "Opened", "Devices"], days.map((date, i) => [day(date, { weekday: "short" }), String(daily[i][0]), String(daily[i][1])])));
  } catch {
    slot.replaceChildren(el("p", { class: "muted" }, "The visit counts could not be loaded. Try again in a minute."));
  }
}
function readAddress() {
  const choice = location.hash;
  if (!["#visits", "#nocount", "#count"].includes(choice)) return;
  history.replaceState(null, "", location.pathname + location.search);
  if (choice === "#visits") return openVisits();
  if (choice === "#nocount") localStorage.setItem("nocount", "1");
  else localStorage.removeItem("nocount");
  $("counting").textContent = `Visits from this browser are ${choice === "#nocount" ? "not " : ""}counted.`;
  $("counting").hidden = false;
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
      unlockedWith = passphrase;
      localStorage.setItem("passphrase", passphrase);
      $("unlock").hidden = true;
      render(data);
      countVisit(true);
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
  if (!saved) { countVisit(false); return askPassphrase(blob, "You only need to enter this once on this device."); }
  let data;
  try { data = await decrypt(blob, saved); }
  catch { countVisit(false); return askPassphrase(blob, "The passphrase has changed. Enter the new one."); }
  unlockedWith = saved;
  render(data);
  countVisit(true);
}
function render(data) {
  document.querySelector(".tabs").hidden = false;
  $("chips").hidden = !WITH_CHIPS.includes(state.view);
  $("notice").hidden = true;
  screen = data.screener;
  news = data.news ?? { assets: {} };
  summary = data.summary ?? null;
  releases = data.releases ?? null;
  macro = data.macro ?? null;
  portfolios = data.ideas?.portfolios ? data.ideas : null;
  bySymbol = Object.fromEntries(screen.groups.flatMap((group) => [...group.assets, ...(group.other?.assets ?? [])]).map((asset) => [asset.symbol, asset]));
  $("asof").textContent = `Close of ${day(screen.as_of, { weekday: "short" })}`;
  if (Date.now() - new Date(screen.as_of) > 5 * 864e5) {
    $("notice").textContent = `These prices are from ${day(screen.as_of, { year: "numeric" })}. The daily update may have stopped.`;
    $("notice").hidden = false;
  }
  if (data.banner) { $("notice").textContent = data.banner; $("notice").hidden = false; }
  renderMarkets(); renderBriefing(); renderInsights(); renderNews(); renderEcon(); renderReleases(); renderIdeas(); renderChips();
}

for (const name of VIEWS) $("tab-" + name).addEventListener("click", () => show(name));
$("sheet").addEventListener("click", (event) => { if (event.target === $("sheet")) $("sheet").close(); });
/* A home-screen app can stay open for days, so refresh when it comes back. */
document.addEventListener("visibilitychange", () => {
  if (!document.hidden && screen && !window.SCREENER_DATA && !$("sheet").open && Date.now() - loadedAt > 36e5) { loadedAt = Date.now(); start(); }
});
let loadedAt = Date.now();
readAddress();
addEventListener("hashchange", readAddress);
start();
