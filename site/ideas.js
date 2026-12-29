"use strict";
/* The AI ideas tab: the views, their weights, and how both have done. Uses the helpers in app.js,
   which loads after this file. pipeline/ideas.py and pipeline/portfolio.py make the data. */

const picked = { asset: null, open: new Set() };
const share = (value, digits = 1) => `${minus((value * 100).toFixed(digits))}%`;
const signedShare = (value) => signed(value * 100, 1) + "%";
const assetName = (symbol) => bySymbol[symbol]?.label ?? bySymbol[symbol]?.name ?? symbol;
const paragraphs = (text) => text.split(/\n+/).filter(Boolean).map((part) => el("p", {}, part));

function viewRows(view) {
  const open = picked.open.has(view.idea), result = ideas.results[view.idea];
  const tag = { new: "New", changed: "Conviction changed" }[view.status];
  const toggle = () => { if (!picked.open.delete(view.idea)) picked.open.add(view.idea); renderIdeas(); $(`idea-${view.idea}`).focus({ preventScroll: true }); };
  const row = el("tr", { onclick: toggle },
    el("th", { scope: "row" }, el("button", { id: `idea-${view.idea}`, "aria-expanded": String(open), "aria-controls": `idea-more-${view.idea}` },
      `${view.idea}. ${view.name}`, tag && el("span", { class: "tag" }, tag), el("small", {}, view.reason))),
    el("td", { class: "move" }, view.conviction),
    result === undefined ? el("td", { class: "move muted" }, "\u2014") : tonedCell(pct(result), result, 5),
    el("td", { class: "turn", "aria-hidden": "true" }, open ? "\u2212" : "+"));
  if (!open) return [row];
  const both = view.long && view.short;
  return [row, el("tr", { class: "more-row", id: `idea-more-${view.idea}` }, el("td", { colspan: 4 },
    view.status !== "new" && view.change && el("p", {}, el("strong", {}, "Latest review: "), view.change),
    paragraphs(view.commentary),
    el("p", {}, el("strong", {}, "Wrong if: "), view.wrong_if),
    el("p", { class: "muted small" }, `Opened ${day(view.opened)}. ${both ? `Long ${view.long}, short ${view.short}.` : view.long ? `Long ${view.long}.` : `Short ${view.short}.`}`),
    view.sources.length > 0 && el("ul", { class: "stories" }, view.sources.map((item) => el("li", {},
      el("a", { href: safeLink(item.link), target: "_blank", rel: "noopener noreferrer" }, el("span", { class: "t" }, item.title),
        el("small", {}, [item.source, item.time && day(item.time.slice(0, 10))].filter(Boolean).join(" \u00b7 "))))))))];
}

/* Every asset's weight over time in one chart. The picked asset stands out and the rest stay grey. */
function weightsChart() {
  const { dates, weights } = ideas.timeline, symbols = Object.keys(weights);
  if (!symbols.length) return "";
  if (!symbols.includes(picked.asset)) picked.asset = symbols.reduce((a, b) => (Math.abs(weights[b].at(-1)) > Math.abs(weights[a].at(-1)) ? b : a));
  const width = Math.min(document.documentElement.clientWidth, 720) - 24, height = 200, right = 56, top = 12, bottom = 24;
  const { low, high, span } = range([...symbols.flatMap((symbol) => weights[symbol]), 0]);
  const x = (i) => (dates.length === 1 ? (width - right) / 2 : 6 + (i / (dates.length - 1)) * (width - right - 12));
  const y = (v) => top + (1 - (v - low) / span) * (height - top - bottom);
  const values = weights[picked.asset], format = (value) => `${minus(value.toFixed(1))}%`;
  const text = `${assetName(picked.asset)}: ${format(values.at(-1))} on ${day(dates.at(-1))}`;
  const node = svg("svg", { viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": `Weights over time. ${text}` });
  const labels = [];
  for (const value of [0, high, low]) {
    if (labels.some((at) => Math.abs(at - y(value)) < 14)) continue;
    labels.push(y(value));
    node.append(svg("line", { class: value === 0 ? "zero-line" : "grid", x1: 4, x2: width - right, y1: y(value), y2: y(value) }),
      svg("text", { x: width, y: y(value) + 4, "text-anchor": "end" }, value === 0 ? "0" : `${minus(value.toFixed(0))}%`));
  }
  const ticks = dates.length === 1 ? [[0, day(dates[0])]] : dateTicks(dates);
  for (const [i, words] of ticks) if (dates.length === 1 || (x(i) > 20 && x(i) < width - right - 12)) node.append(svg("text", { x: x(i), y: height - 6, "text-anchor": "middle" }, words));
  for (const symbol of [...symbols.filter((s) => s !== picked.asset), picked.asset]) {
    const chosen = symbol === picked.asset;
    if (dates.length > 1) node.append(svg("path", { class: `line ${chosen ? "chosen" : "faint"}`, d: linePath(weights[symbol], x, y) }));
    if (dates.length === 1 || chosen) node.append(svg("circle", { class: chosen ? "chosen-dot" : "faint-dot", r: 4, cx: x(dates.length - 1), cy: y(weights[symbol].at(-1)) }));
  }
  const cross = svg("line", { class: "cross", y1: top, y2: height - bottom, visibility: "hidden" }), readout = el("p", { class: "readout" }, text);
  node.append(cross);
  const track = (event) => {
    const box = node.getBoundingClientRect(), at = ((event.clientX - box.left) / box.width) * width;
    const i = Math.max(0, Math.min(dates.length - 1, Math.round(((at - 6) / (width - right - 12)) * (dates.length - 1))));
    for (const key of ["x1", "x2"]) cross.setAttribute(key, x(i));
    cross.setAttribute("visibility", "visible");
    readout.textContent = `${assetName(picked.asset)}: ${format(values[i])} on ${day(dates[i], { year: "numeric" })}`;
  };
  node.addEventListener("pointerdown", track);
  node.addEventListener("pointermove", track);
  node.addEventListener("pointerleave", () => { cross.setAttribute("visibility", "hidden"); readout.textContent = text; });
  return el("div", { class: "chart curve" }, readout, node);
}

function weightsTable() {
  const symbols = Object.keys(ideas.weights), widest = Math.max(...symbols.map((symbol) => Math.abs(ideas.weights[symbol])));
  return el("table", { class: "screen weights" }, headRow([["Asset"], ["Short or long", "c-bar"], ["Weight", "c-move"]]),
    el("tbody", {}, symbols.map((symbol) => {
      const weight = ideas.weights[symbol], size = (Math.abs(weight) / widest) * 50;
      return el("tr", { onclick: () => openSheet(symbol) },
        el("th", { scope: "row" }, el("button", { "aria-haspopup": "dialog" }, assetName(symbol), el("small", {}, symbol))),
        el("td", {}, el("div", { class: "tilt", "aria-hidden": "true" }, el("i", { class: weight > 0 ? "is-long" : "is-short", style: `width:${size}%` }))),
        el("td", { class: "move latest" }, signedShare(weight)));
    })));
}

function sizingTable() {
  return el("table", { class: "screen sizing" }, headRow([["View"], ["1Y vol", "c-move"], ["Ratio", "c-move"], ["Weight", "c-move"], ["Risk", "c-move"]]),
    el("tbody", {}, ideas.views.map((view) => el("tr", { class: "still" },
      el("th", { scope: "row" }, `${view.idea}. ${view.name}`),
      el("td", { class: "move" }, share(view.vol)),
      el("td", { class: "move" }, view.long && view.short ? `${view.multiplier.toFixed(2)}\u00d7` : "\u2014"),
      el("td", { class: "move latest" }, share(view.weight)), el("td", { class: "move" }, share(view.risk, 0))))));
}

function performancePart() {
  const { dates, values } = ideas.performance;
  if (dates.length < 2) {
    return el("p", {}, "The first return comes from the day after the first weights are traded, so this chart starts once that day has closed.");
  }
  return bigChart(values, dates, { name: "Portfolio return", tone: "", format: (value) => pct(value, 2), zero: true, text: `Since ${day(dates[0], { year: "numeric" })}: ${pct(values.at(-1), 2)}` });
}

async function download(name, button) {
  const words = button.textContent;
  button.disabled = true;
  try {
    const csv = (ideas.files ?? await loadHistory("ideas-data"))[name];
    const link = el("a", { href: URL.createObjectURL(new Blob([csv], { type: "text/csv" })), download: `ai-ideas-${name}.csv` });
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(link.href), 60000);
  } catch {
    button.textContent = "Could not load";
    setTimeout(() => { button.textContent = words; }, 3000);
  }
  button.disabled = false;
}

function renderIdeas() {
  $("tab-ideas").hidden = !ideas;
  if (!ideas) return state.view === "ideas" && show("markets");
  const { views, removed } = ideas;
  const block = (...body) => el("div", { class: "block" }, body);
  $("ideas").replaceChildren(
    ideas.by === "carried" ? el("p", { class: "notice" }, `The AI review did not run for ${day(ideas.date)}. These are the previous views with updated weights.`) : "",
    block(el("h2", {}, "Positioning"), paragraphs(ideas.commentary),
      el("p", { class: "muted small" }, `For ${day(ideas.date, { weekday: "short" })}, using the close of ${day(ideas.data_date, { weekday: "short" })}. Written by AI, not financial advice.`)),
    block(el("h2", {}, "Views"),
      views.length ? [el("p", { class: "muted small" }, "Tap a view for the full reasoning. Result is the view\u2019s own return since it opened."),
        el("table", { class: "screen views" }, headRow([["View"], ["Conviction", "c-conviction"], ["Result", "c-move"], ["", "c-turn"]]), el("tbody", {}, views.flatMap(viewRows)))]
        : el("p", {}, "No view is compelling enough today, so the portfolio is empty."),
      removed.length > 0 && [el("h3", {}, "Removed in this review"), removed.map((item) => el("p", { class: "gone" }, el("strong", {}, `${item.idea}. ${item.name}. `), item.change))]),
    views.length ? block(el("h2", {}, "Portfolio weights"),
      el("p", { class: "muted small" }, `Expected volatility ${share(ideas.vol)} a year. Longs and shorts add up to ${share(ideas.gross, 0)}, net ${signedShare(ideas.net)}.`),
      weightsTable(), el("h3", {}, "How the views are sized"),
      el("p", { class: "muted small" }, "Each view adds the same risk, and the view weights add up to 100%. Ratio is how much of the long is held for each 1 of the short, so that both sides are equally volatile. Conviction does not change the size."),
      sizingTable()) : "",
    block(el("h2", {}, "Weights over time"),
      ideas.timeline.dates.length === 1 && el("p", { class: "muted small" }, "Weights are stored from today on, so the lines start from the second day."),
      weightsChart(),
      el("div", { class: "switch assets", role: "group", "aria-label": "Asset to highlight" }, Object.keys(ideas.timeline.weights).map((symbol) => el("button", {
        "aria-pressed": String(symbol === picked.asset), onclick: () => { picked.asset = symbol; renderIdeas(); } }, assetName(symbol))))),
    block(el("h2", {}, "Performance"), performancePart(),
      el("p", { class: "muted small" }, "Weights are traded at the close of their date and earn from the next day. Before trading costs, dividends and interest.")),
    block(el("h2", {}, "Download the data"), el("div", { class: "switch" },
      [["views", "Views"], ["weights", "Weights"], ["performance", "Performance"]].map(([name, words]) => el("button", { onclick: (event) => download(name, event.currentTarget) }, words))),
      el("p", { class: "muted small", style: "margin-top:8px" }, "CSV files with every day so far.")));
}
