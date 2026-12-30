"use strict";
/* The AI portfolio tab: the views, their weights, and how both have done. Uses the helpers in app.js,
   which loads after this file. pipeline/ideas.py and pipeline/portfolio.py make the data. */

const picked = { asset: null };
const share = (value, digits = 1) => `${minus((value * 100).toFixed(digits))}%`;
const signedShare = (value) => signed(value * 100, 1) + "%";
const plainDollars = (value) => `$${Math.round(Math.abs(value)).toLocaleString("en-SG")}`;
const dollars = (value) => (Math.round(value) === 0 ? "$0" : (value > 0 ? "+" : "\u2212") + plainDollars(value));
const assetName = (symbol) => bySymbol[symbol]?.label ?? bySymbol[symbol]?.name ?? symbol;
const paragraphs = (text) => text.split(/\n+/).filter(Boolean).map((part) => el("p", {}, part));

function viewRow(view) {
  const tag = ideas.alerts.includes(view.idea) ? "In drawdown" : { new: "New", changed: "Conviction changed" }[view.status];
  const track = ideas.track[view.idea];
  return el("tr", { onclick: () => openView(view) },
    el("th", { scope: "row" }, el("button", { "aria-haspopup": "dialog" }, `${view.idea}. ${view.name}`, tag && el("span", { class: "tag" }, tag), el("small", {}, view.reason))),
    el("td", { class: "move" }, [view.long, view.short].filter(Boolean).map((symbol) => el("div", { class: "ticker" }, symbol))),
    el("td", { class: "move latest", "aria-label": `${view.conviction} out of 5` }, String(view.conviction)),
    el("td", { class: "move" }, day(view.opened)),
    view.closed && el("td", { class: "move" }, day(view.closed)),
    el("td", { class: "move" }, String(track?.days ?? 0)),
    el("td", { class: "move latest" }, track ? `${signed(track.return * 100, 1)}%` : "\u2014"),
    el("td", { class: "move" }, track ? signed(track.sharpe, 1) : "\u2014"));
}
/* The open views, or the closed ones with their closing date. */
function viewsTable(views, closed = false) {
  const heads = [["View"], ["Ticker", "c-ticker"], ["Conviction", "c-conviction"], ["Open since", "c-since"], closed && ["Closed", "c-closed"], ["Days", "c-days"], ["Return", "c-return"], ["Sharpe", "c-days"]];
  return el("div", { class: "wide", tabindex: "0", role: "region", "aria-label": `${closed ? "Historical views" : "Views"} table, scrolls sideways` },
    el("table", { class: `screen views${closed ? " closed" : ""}` }, headRow(heads.filter(Boolean)), el("tbody", {}, views.map(viewRow))));
}
function openView(view) {
  const result = view.closed ? view.result : ideas.results[view.idea], size = (weight) => dollars(weight * ideas.notional);
  openChartSheet(`${view.idea}. ${view.name}`, `Opened ${day(view.opened)}${view.closed ? ` \u00b7 closed ${day(view.closed)}` : ""} \u00b7 conviction ${view.conviction} out of 5`,
    el("p", { class: "lead-in" }, view.reason),
    view.status !== "new" && view.change && el("p", {}, el("strong", {}, view.closed ? "Why it closed: " : "Latest review: "), view.change),
    view.challenge && el("p", {}, el("strong", {}, "Case against: "), view.challenge),
    paragraphs(view.commentary),
    el("p", {}, el("strong", {}, "Wrong if: "), view.wrong_if),
    statsTable(["Position", "Ticker", view.closed ? "Last amount" : "Amount"], [view.long && ["Long", view.long, size(view.long_weight)], view.short && ["Short", view.short, size(view.short_weight)]].filter(Boolean)),
    el("p", { class: "muted small" }, result === undefined ? "No result yet. The first return is that of the day after the view is traded." : view.closed ? `Result in the portfolio: ${dollars(result)}.` : `Result since it opened: ${dollars(result)}. It is ${ideas.drawdowns[view.idea].toFixed(1)} SD below its best point.`),
    view.sources.length > 0 && [el("h3", {}, "Sources"), el("ul", { class: "stories" }, view.sources.map((item) => el("li", {},
      el("a", { href: safeLink(item.link), target: "_blank", rel: "noopener noreferrer" }, el("span", { class: "t" }, item.title),
        el("small", {}, [item.source, item.time && day(item.time.slice(0, 10))].filter(Boolean).join(" \u00b7 "))))))]);
}

/* Every asset's weight over time in one chart. The picked asset stands out and the rest stay grey. */
function weightsChart() {
  const { dates, amounts: weights } = ideas.timeline, symbols = Object.keys(weights);
  if (!symbols.length) return "";
  if (!symbols.includes(picked.asset)) picked.asset = symbols.reduce((a, b) => (Math.abs(weights[b].at(-1)) > Math.abs(weights[a].at(-1)) ? b : a));
  const width = Math.min(document.documentElement.clientWidth, 720) - 24, height = 200, right = 68, top = 12, bottom = 24;
  const { low, high, span } = range([...symbols.flatMap((symbol) => weights[symbol]), 0]);
  const x = (i) => (dates.length === 1 ? (width - right) / 2 : 6 + (i / (dates.length - 1)) * (width - right - 12));
  const y = (v) => top + (1 - (v - low) / span) * (height - top - bottom);
  const values = weights[picked.asset], format = dollars;
  const text = `${assetName(picked.asset)}: ${format(values.at(-1))} on ${day(dates.at(-1))}`;
  const node = svg("svg", { viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": `Weights over time. ${text}` });
  const labels = [];
  for (const value of [0, high, low]) {
    if (labels.some((at) => Math.abs(at - y(value)) < 14)) continue;
    labels.push(y(value));
    node.append(svg("line", { class: value === 0 ? "zero-line" : "grid", x1: 4, x2: width - right, y1: y(value), y2: y(value) }),
      svg("text", { x: width, y: y(value) + 4, "text-anchor": "end" }, value === 0 ? "0" : dollars(value)));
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
  return el("table", { class: "screen weights" }, headRow([["Asset"], ["Short or long", "c-bar"], ["Amount", "c-amount"]]),
    el("tbody", {}, symbols.map((symbol) => {
      const weight = ideas.weights[symbol], size = (Math.abs(weight) / widest) * 50;
      return el("tr", { onclick: () => openSheet(symbol) },
        el("th", { scope: "row" }, el("button", { "aria-haspopup": "dialog" }, assetName(symbol), el("small", {}, symbol))),
        el("td", {}, el("div", { class: "tilt", "aria-hidden": "true" }, el("i", { class: weight > 0 ? "is-long" : "is-short", style: `width:${size}%` }))),
        el("td", { class: "move latest" }, dollars(ideas.amounts[symbol]), el("small", {}, signedShare(weight))));
    })));
}

function sizingTable() {
  return el("table", { class: "screen sizing" }, headRow([["View"], ["1Y vol", "c-move"], ["Ratio", "c-move"], ["ERC", "c-move"], ["Size", "c-size"]]),
    el("tbody", {}, ideas.views.map((view) => el("tr", { class: "still" },
      el("th", { scope: "row" }, `${view.idea}. ${view.name}`),
      el("td", { class: "move" }, share(view.vol)),
      el("td", { class: "move" }, view.long && view.short ? `${view.multiplier.toFixed(2)}\u00d7` : "\u2014"),
      el("td", { class: "move" }, share(view.erc_weight)), el("td", { class: "move latest" }, plainDollars(view.weight * ideas.notional))))));
}

function performancePart() {
  const { dates, profit, parts, share: total } = ideas.performance;
  if (dates.length < 2) {
    return el("p", {}, "The first return comes from the day after the first weights are traded, so this chart starts once that day has closed.");
  }
  return [bigChart(profit, dates, { name: "Portfolio profit", tone: "", format: dollars, zero: true, text: `Since ${day(dates[0], { year: "numeric" })}: ${dollars(profit.at(-1))}, or ${pct(total, 2)} of ${plainDollars(ideas.notional)}` }),
    el("p", { class: "small" }, `Price moves ${dollars(parts.price)}, dividends ${dollars(parts.dividends)}, interest ${dollars(parts.interest)}.${ideas.missing_rates?.length ? ` Interest on ${ideas.missing_rates.join(", ")} is not counted yet because the source could not be read.` : ""}`)];
}

async function download(name, button) {
  const words = button.textContent;
  button.disabled = true;
  try {
    const csv = (ideas.files ?? await loadHistory("ideas-data"))[name];
    const link = el("a", { href: URL.createObjectURL(new Blob([csv], { type: "text/csv" })), download: `ai-portfolio-${name}.csv` });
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
    views.length ? block(el("h2", {}, "Portfolio weights"),
      el("p", { class: "muted small" }, `${ideas.capped ? `At the ${ideas.max_leverage}x leverage cap, so expected volatility is ${share(ideas.vol)} a year, below the ${share(ideas.target_vol, 0)} target,` : `Sized for ${share(ideas.target_vol, 0)} expected volatility a year`} on ${plainDollars(ideas.notional)}, the same amount every day. Longs and shorts together are ${plainDollars(ideas.gross * ideas.notional)}, or ${ideas.gross.toFixed(1)}x, and net ${dollars(ideas.net * ideas.notional)}.`),
      weightsTable()) : "",
    block(el("h2", {}, "Views"),
      views.length ? [el("p", { class: "muted small" }, "Conviction runs from 1, the lowest, to 5. Tap a view for the full reasoning."),
        viewsTable(views),
        el("p", { class: "muted small", style: "margin-top:8px" }, "Days are weekdays since the view opened. Return is the view on its own, long less short at equal size, with dividends and interest but not its weight. Sharpe puts that return at a yearly rate and divides it by one-year volatility, so it swings widely in the first weeks.")]
        : el("p", {}, "No view is compelling enough today, so the portfolio is empty."),
      removed.length > 0 && [el("h3", {}, "Removed in this review"), removed.map((item) => el("p", { class: "gone" }, el("strong", {}, `${item.idea}. ${item.name}. `), item.change))]),
    block(el("h2", {}, "Performance"), performancePart(),
      el("p", { class: "muted small" }, "Weights are traded at the close of their date and earn from the next day. Daily results are added up, not compounded. Includes dividends and the interest paid or earned to hold each position, but not trading or borrowing fees.")),
    views.length ? block(el("h2", {}, "How the views are sized"),
      el("p", { class: "muted small" }, `Equal risk weights (ERC) add up to 100% and give every view the same share of risk. Correlations are shrunk by 25% first. They are then multiplied by ${ideas.scale.toFixed(2)}${ideas.capped ? `, the most the ${ideas.max_leverage}x cap allows` : ` to reach ${share(ideas.target_vol, 0)} volatility`}. In a long-short view, size is the short side, and the long side is the ratio times that, so both sides are equally volatile. Conviction does not change the size.`),
      sizingTable()) : "",
    block(el("h2", {}, "Weights over time"),
      ideas.timeline.dates.length === 1 && el("p", { class: "muted small" }, "Weights are stored from today on, so the lines start from the second day."),
      weightsChart(),
      el("div", { class: "switch assets", role: "group", "aria-label": "Asset to highlight" }, Object.keys(ideas.timeline.amounts).map((symbol) => el("button", {
        "aria-pressed": String(symbol === picked.asset), onclick: () => { picked.asset = symbol; renderIdeas(); } }, assetName(symbol))))),
    block(el("h2", {}, "Historical views"),
      ideas.closed.length ? [el("p", { class: "muted small" }, "Closed views, the latest first. A view is sold at the close of its closing date, and its days, return and Sharpe stop there. Tap one for why it closed."), viewsTable(ideas.closed, true)]
        : el("p", {}, "No view has closed yet.")),
    block(el("h2", {}, "Download the data"), el("div", { class: "switch" },
      [["views", "Views"], ["weights", "Weights"], ["performance", "Performance"]].map(([name, words]) => el("button", { onclick: (event) => download(name, event.currentTarget) }, words))),
      el("p", { class: "muted small", style: "margin-top:8px" }, "CSV files with every day so far.")));
}
