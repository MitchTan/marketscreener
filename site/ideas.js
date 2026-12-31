"use strict";
/* The AI portfolio tab: a comparison of the portfolios, then each one's views, their weights, and how both have done.
   Uses the helpers in app.js, which loads after this file. pipeline/ideas.py and pipeline/portfolio.py make the data. */

const picked = { portfolio: "macro", asset: null, line: null };
const share = (value, digits = 1) => `${minus((value * 100).toFixed(digits))}%`;
const signedShare = (value) => signed(value * 100, 1) + "%";
const plainDollars = (value) => `$${Math.round(Math.abs(value)).toLocaleString("en-SG")}`;
const dollars = (value) => (Math.round(value) === 0 ? "$0" : (value > 0 ? "+" : "\u2212") + plainDollars(value));
const assetName = (symbol) => bySymbol[symbol]?.label ?? bySymbol[symbol]?.name ?? symbol;
const paragraphs = (text) => text.split(/\n+/).filter(Boolean).map((part) => el("p", {}, part));

/* Business days as the nearest round length: "8 days", "3 weeks", "5 months". */
function length(days) {
  const [count, unit] = days < 10 ? [days, "day"] : days < 44 ? [Math.round(days / 5), "week"] : [Math.round(days / 21.75), "month"];
  return `${count} ${unit}${count === 1 ? "" : "s"}`;
}
/* An open view shows the latest expectation, from its last review on. A closed one shows the first, to set beside its return. */
const expectation = (view) => (view.closed ? [view.first_move, view.first_horizon] : [view.expected_move, view.horizon_days]);

function viewRow(view) {
  const [move, horizon] = expectation(view);
  const tag = ideas.alerts.includes(view.idea) ? "In drawdown" : { new: "New", changed: "Conviction changed" }[view.status];
  const track = ideas.track[view.idea];
  return el("tr", { onclick: () => openView(view) },
    el("th", { scope: "row" }, el("button", { "aria-haspopup": "dialog" }, `${view.idea}. ${view.name}`, tag && el("span", { class: "tag" }, tag), el("small", {}, view.reason))),
    el("td", { class: "move" }, view.basket ? `${view.legs.length} asset${view.legs.length === 1 ? "" : "s"}` : [view.long, view.short].filter(Boolean).map((symbol) => el("div", { class: "ticker" }, symbol))),
    view.conviction && el("td", { class: "move latest", "aria-label": `${view.conviction} out of 5` }, String(view.conviction)),
    ideas.review !== "monthly" && [el("td", { class: "move" }, move == null ? "\u2014" : `${signed(move, 1)}%`), el("td", { class: "move" }, horizon == null ? "\u2014" : length(horizon))],
    el("td", { class: "move" }, day(view.opened)),
    view.closed && el("td", { class: "move" }, day(view.closed)),
    el("td", { class: "move" }, String(track?.days ?? 0)),
    !view.closed && ideas.hold_days && el("td", { class: "move" }, String(ideas.days_left[view.idea])),
    el("td", { class: "move latest" }, track ? `${signed(track.return * 100, 1)}%` : "\u2014"),
    el("td", { class: "move" }, track ? signed(track.sharpe, 1) : "\u2014"));
}
/* The open views, or the closed ones with their closing date. */
function viewsTable(views, closed = false) {
  const heads = [[ideas.id === "thematic" ? "Theme" : ideas.review === "monthly" ? "Group" : "View"], [views[0].basket ? "Holds" : "Ticker", "c-ticker"], ideas.review !== "monthly" && ["Conviction", "c-conviction"], ideas.review !== "monthly" && ["Expected", "c-expected"], ideas.review !== "monthly" && ["Over", "c-over"], ["Open since", "c-since"],
    closed && ["Closed", "c-closed"], ["Days", "c-days"], !closed && ideas.hold_days && ["Days left", "c-days"], ["Return", "c-return"], ["Sharpe", "c-days"]];
  return el("div", { class: "wide", tabindex: "0", role: "region", "aria-label": `${closed ? "Historical views" : "Views"} table, scrolls sideways` },
    el("table", { class: `screen views${closed ? " closed" : ""}` }, headRow(heads.filter(Boolean)), el("tbody", {}, views.map(viewRow))));
}
function openView(view) {
  const result = view.closed ? view.result : ideas.results[view.idea], size = (weight) => dollars(weight * ideas.notional);
  openChartSheet(`${view.idea}. ${view.name}`, `Opened ${day(view.opened)}${view.closed ? ` \u00b7 closed ${day(view.closed)}` : ""}${view.conviction ? ` \u00b7 conviction ${view.conviction} out of 5` : ""}`,
    el("p", { class: "lead-in" }, view.reason),
    view.status !== "new" && view.change && el("p", {}, el("strong", {}, view.closed ? "Why it closed: " : "Latest review: "), view.change),
    view.challenge && el("p", {}, el("strong", {}, "Case against: "), view.challenge),
    paragraphs(view.commentary),
    view.signs && el("p", {}, el("strong", {}, `${ideas.signs_label}: `), view.signs),
    view.wrong_if && el("p", {}, el("strong", {}, "Wrong if: "), view.wrong_if),
    view.expected_move != null && el("p", {}, el("strong", {}, "Expected: "), `${signed(view.expected_move, 1)}% over ${view.horizon_days} business day${view.horizon_days === 1 ? "" : "s"}, allowing for being wrong. This is the AI\u2019s own estimate at its latest review.`),
    !view.closed && ideas.hold_days && el("p", {}, el("strong", {}, "Closes: "), `in ${ideas.days_left[view.idea]} business days unless there is fresh news. The last was on ${day(view.refreshed)}.`),
    statsTable(["Position", "Ticker", view.closed ? "Last amount" : "Amount"], view.basket
      ? view.legs.map((leg) => [`${leg.weight > 0 ? "Long" : "Short"} ${assetName(leg.symbol)}`, leg.symbol, size(leg.weight)])
      : [view.long && ["Long", view.long, size(view.long_weight)], view.short && ["Short", view.short, size(view.short_weight)]].filter(Boolean)),
    el("p", { class: "muted small" }, result === undefined ? "No result yet. The first return is that of the day after the view is traded." : view.closed ? `Result in the portfolio: ${dollars(result)}.` : `Result since it opened: ${dollars(result)}. It is ${ideas.drawdowns[view.idea].toFixed(1)} SD below its best point.`),
    view.sources.length > 0 && [el("h3", {}, "Sources"), el("ul", { class: "stories" }, view.sources.map((item) => el("li", {},
      el("a", { href: safeLink(item.link), target: "_blank", rel: "noopener noreferrer" }, el("span", { class: "t" }, item.title),
        el("small", {}, [item.source, item.time && day(item.time.slice(0, 10))].filter(Boolean).join(" \u00b7 "))))))]);
}

/* Several lines in one chart. The chosen one stands out and the rest stay grey. */
function linesChart(title, dates, lines, chosenName, nameOf, format) {
  const names = Object.keys(lines);
  const width = Math.min(document.documentElement.clientWidth, 720) - 24, height = 200, right = 68, top = 12, bottom = 24;
  const { low, high, span } = range([...names.flatMap((name) => lines[name]), 0]);
  const x = (i) => (dates.length === 1 ? (width - right) / 2 : 6 + (i / (dates.length - 1)) * (width - right - 12));
  const y = (v) => top + (1 - (v - low) / span) * (height - top - bottom);
  const values = lines[chosenName];
  const text = `${nameOf(chosenName)}: ${format(values.at(-1))} on ${day(dates.at(-1))}`;
  const node = svg("svg", { viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": `${title}. ${text}` });
  const labels = [];
  for (const value of [0, high, low]) {
    if (labels.some((at) => Math.abs(at - y(value)) < 14)) continue;
    labels.push(y(value));
    node.append(svg("line", { class: value === 0 ? "zero-line" : "grid", x1: 4, x2: width - right, y1: y(value), y2: y(value) }),
      svg("text", { x: width, y: y(value) + 4, "text-anchor": "end" }, value === 0 ? "0" : format(value)));
  }
  const ticks = dates.length === 1 ? [[0, day(dates[0])]] : dateTicks(dates);
  for (const [i, words] of ticks) if (dates.length === 1 || (x(i) > 20 && x(i) < width - right - 12)) node.append(svg("text", { x: x(i), y: height - 6, "text-anchor": "middle" }, words));
  for (const name of [...names.filter((name) => name !== chosenName), chosenName]) {
    const chosen = name === chosenName;
    if (dates.length > 1) node.append(svg("path", { class: `line ${chosen ? "chosen" : "faint"}`, d: linePath(lines[name], x, y) }));
    if (dates.length === 1 || chosen) node.append(svg("circle", { class: chosen ? "chosen-dot" : "faint-dot", r: 4, cx: x(dates.length - 1), cy: y(lines[name].at(-1)) }));
  }
  const cross = svg("line", { class: "cross", y1: top, y2: height - bottom, visibility: "hidden" }), readout = el("p", { class: "readout" }, text);
  node.append(cross);
  const track = (event) => {
    const box = node.getBoundingClientRect(), at = ((event.clientX - box.left) / box.width) * width;
    const i = Math.max(0, Math.min(dates.length - 1, Math.round(((at - 6) / (width - right - 12)) * (dates.length - 1))));
    for (const key of ["x1", "x2"]) cross.setAttribute(key, x(i));
    cross.setAttribute("visibility", "visible");
    readout.textContent = `${nameOf(chosenName)}: ${values[i] === null ? "not started" : format(values[i])} on ${day(dates[i], { year: "numeric" })}`;
  };
  node.addEventListener("pointerdown", track);
  node.addEventListener("pointermove", track);
  node.addEventListener("pointerleave", () => { cross.setAttribute("visibility", "hidden"); readout.textContent = text; });
  return el("div", { class: "chart curve" }, readout, node);
}

function weightsChart() {
  const { dates, amounts } = ideas.timeline, symbols = Object.keys(amounts);
  if (!symbols.length) return "";
  if (!symbols.includes(picked.asset)) picked.asset = symbols.reduce((a, b) => (Math.abs(amounts[b].at(-1)) > Math.abs(amounts[a].at(-1)) ? b : a));
  return linesChart("Weights over time", dates, amounts, picked.asset, assetName, dollars);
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
      el("td", { class: "move" }, share(view.erc_weight, view.erc_weight > 0.9995 ? 0 : 1)), el("td", { class: "move latest" }, plainDollars(view.weight * ideas.notional))))));
}

/* Every portfolio's profit in one chart, with the open one standing out. Each line starts at zero on its own first day. */
function performancePart() {
  const { dates: own, profit, parts, share: total } = ideas.performance;
  const started = portfolios.portfolios.filter((item) => item.performance.dates.length), dates = [...new Set(started.flatMap((item) => item.performance.dates))].sort();
  if (dates.length < 2 || !own.length) {
    return el("p", {}, "The first return comes from the day after the first weights are traded, so this chart starts once that day has closed.");
  }
  const lines = Object.fromEntries(started.map(({ id, performance }) => [id, dates.map((date) => performance.profit[performance.dates.indexOf(date)] ?? null)]));
  const nameOf = (id) => started.find((item) => item.id === id).name;
  return [el("p", {}, `Since ${day(own[0], { year: "numeric" })}: ${dollars(profit.at(-1))}, or ${pct(total, 2)} of ${plainDollars(ideas.notional)}.`),
    linesChart("Profit of each portfolio", dates, lines, ideas.id, nameOf, dollars),
    el("div", { class: "switch assets", id: "line-switch", role: "group", "aria-label": "Portfolio to show" }, started.map(({ id, name }) => el("button", {
      "aria-pressed": String(id === ideas.id), onclick: () => openPortfolio(id, true) }, name))),
    el("p", { class: "muted small", style: "margin-top:10px" }, "The grey lines are the other portfolios. Pick one to switch to it."),
    el("p", { class: "small" }, `Price moves ${dollars(parts.price)}, dividends ${dollars(parts.dividends)}, interest ${dollars(parts.interest)}.${ideas.missing_rates?.length ? ` Interest on ${ideas.missing_rates.join(", ")} is not counted yet because the source could not be read.` : ""}`),
    ideas.changes.length > 0 && el("p", { class: "muted small" }, `Changes to how the AI works, after which results are less comparable: ${ideas.changes.map(({ date, what }) => `${day(date)} (${what.join(" and ")})`).join(", ")}.`)];
}

async function download(name, button) {
  const words = button.textContent;
  button.disabled = true;
  try {
    const csv = (ideas.files ?? await loadHistory(`ideas-${ideas.id}`))[name];
    const link = el("a", { href: URL.createObjectURL(new Blob([csv], { type: "text/csv" })), download: `ai-portfolio-${ideas.id}-${name}.csv` });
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

/* From the performance chart, the chart stays where it is on the screen while the page around it changes. */
function openPortfolio(id, stay = false) {
  const place = () => $("line-switch")?.getBoundingClientRect().top, before = place();
  picked.portfolio = id;
  renderIdeas();
  renderChips();
  if (stay) scrollBy(0, place() - before);
  else scrollTo(0, 0);
}

/* Correlations as a triangle. Columns carry the numbers of the rows to fit a phone. */
function alikeTable(values) {
  const listed = portfolios.portfolios;
  return el("table", { class: "screen alike" }, headRow([["Portfolio"], ...listed.slice(0, -1).map((_, i) => [String(i + 1), "c-corr"])]),
    el("tbody", {}, listed.map((row, i) => el("tr", { class: "still" }, el("th", { scope: "row" }, `${i + 1}. ${row.name}`),
      listed.slice(0, -1).map((column, j) => {
        const value = j < i ? values[row.id][column.id] : undefined;
        return el("td", { class: "move", style: value ? `background:rgb(var(--${value > 0 ? "hot" : "cold"}) / ${(Math.abs(value) * 0.45).toFixed(2)})` : "" }, value === undefined ? "" : value === null ? "\u2014" : corr(value));
      })))));
}

function comparePart(block) {
  const { portfolios: listed, comparison } = portfolios, { dates, stats, lines } = comparison;
  const nameOf = (id) => listed.find((item) => item.id === id).name, percent = (value) => `${signed(value * 100, 2)}%`;
  if (!lines[picked.line]) picked.line = Object.keys(lines)[0];
  return [
    block(el("h2", {}, "Six ways to invest"),
      el("p", { class: "muted small" }, `Each portfolio runs on its own ${plainDollars(listed[0].notional)}, aims for ${share(listed[0].target_vol, 0)} volatility a year with at most ${listed[0].max_leverage}x leverage, and never sees the others\u2019 views. Tap one to open it.`),
      el("table", { class: "screen compare" }, headRow([["Portfolio"], ["Views", "c-views"], ["Return", "c-figure"], ["Max fall", "c-figure"], ["Sharpe", "c-figure"]]),
        el("tbody", {}, listed.map((item) => {
          const made = dates.length > 1 && stats[item.id];
          return el("tr", { onclick: () => openPortfolio(item.id) },
            el("th", { scope: "row" }, el("button", {}, item.name, el("small", {}, item.motto))),
            el("td", { class: "move" }, String(item.views.length)),
            el("td", { class: "move latest" }, made ? percent(made.return) : "\u2014"),
            el("td", { class: "move" }, made ? share(made.drawdown, 2) : "\u2014"),
            el("td", { class: "move" }, made && made.sharpe !== null ? signed(made.sharpe, 1) : "\u2014"));
        }))),
      el("p", { class: "muted small", style: "margin-top:8px" }, `${dates.length > 1 ? `Results count from ${day(dates[0], { year: "numeric" })}, the first day all of them were running, so the figures can differ from a portfolio\u2019s own page.` : "Results start once the first day after all of them were traded has closed."} Max fall is the largest drop from a best point. Sharpe needs ${comparison.min_days} days of results.`)),
    dates.length > 1 && block(el("h2", {}, "Return over time"), linesChart("Return over time", dates, lines, picked.line, nameOf, percent),
      el("div", { class: "switch assets", role: "group", "aria-label": "Portfolio to highlight" }, Object.keys(lines).map((id) => el("button", {
        "aria-pressed": String(id === picked.line), onclick: () => { picked.line = id; renderIdeas(); } }, nameOf(id))))),
    comparison.days > 0 && block(el("h2", {}, "Turnover"),
      statsTable(["Two-way", "Portfolio", "Ideas"], listed.filter((item) => stats[item.id]).map((item) => {
        const { portfolio: total, ideas: byIdea } = stats[item.id].turnover;
        return [item.name, whole(total), item.review === "monthly" || byIdea === null ? "\u2014" : whole(byIdea)];
      })),
      el("p", { class: "muted small", style: "margin-top:8px" }, `Over ${comparison.days} day${comparison.days === 1 ? "" : "s"}. Portfolio is buys plus sells as a share of the notional. Ideas is views opened plus closed over the average number held, whatever their size.`)),
    block(el("h2", {}, "How alike they are"),
      el("p", { class: "muted small" }, "Correlations if today\u2019s weights had been held for the past year. Near 1 means two portfolios are making the same bet, 0 means unrelated ones, and \u22121 opposite ones."),
      alikeTable(comparison.today),
      comparison.realised && [el("h3", {}, "In actual results"), el("p", { class: "muted small" }, `Correlations of daily returns over ${comparison.days} days.`), alikeTable(comparison.realised)]),
  ];
}

const whole = (value) => `${Math.round(value * 100).toLocaleString("en-SG")}%`;
/* Two-way turnover so far, and at a yearly rate once there are enough days to give one. */
function turnoverPart() {
  const { days, portfolio: total, from_ideas: fromIdeas, from_sizing: fromSizing, ideas: byIdea, opened, closed, average_views: average } = ideas.turnover;
  if (!days) return el("p", {}, "Turnover starts from the second day of trading. Building the portfolio on the first day does not count.");
  const yearly = days >= portfolios.comparison.min_days, row = (name, value) => [name, value === null ? "\u2014" : whole(value), yearly && (value === null ? "\u2014" : whole(value * 261 / days))].filter((cell) => cell !== false);
  const byRule = ideas.review === "monthly";
  return [statsTable(["Two-way", `${days} day${days === 1 ? "" : "s"}`, yearly && "Yearly rate"].filter(Boolean), [row("Portfolio", total), ...(byRule ? [] : [row("\u2022 from changed ideas", fromIdeas), row("\u2022 from resizing", fromSizing), row("Ideas, ignoring size", byIdea)])]),
    el("p", { class: "muted small", style: "margin-top:8px" }, `Portfolio turnover is buys plus sells as a share of ${plainDollars(ideas.notional)}, including trades back to target after prices move. ${byRule ? "" : `Idea turnover is ${opened} opened plus ${closed} closed, over ${average.toFixed(1)} held on average, so a large position counts the same as a small one. Replacing everything once is 200% for ideas, and twice the leverage for the portfolio. `}Building the portfolio on the first day does not count.${yearly ? "" : ` A yearly rate appears after ${portfolios.comparison.min_days} days.`}`)];
}

const reviewNote = () => ({
  weekly: ` Last reviewed for ${day(ideas.reviewed ?? ideas.date, { weekday: "short" })}. The next review follows Friday\u2019s close, and sizes are updated every weekday.`,
  monthly: ` Last rebalanced for ${day(ideas.reviewed ?? ideas.date, { weekday: "short" })}. The next one is on the first weekday of the month.`,
}[ideas.review] ?? "");

function renderIdeas() {
  $("tab-ideas").hidden = !portfolios;
  if (!portfolios) return state.view === "ideas" && show("markets");
  const block = (...body) => el("div", { class: "block" }, body);
  ideas = portfolios.portfolios.find((item) => item.id === picked.portfolio);
  if (!ideas) {
    picked.portfolio = "compare";
    return $("ideas").replaceChildren(...comparePart(block).filter(Boolean));
  }
  const { views, removed } = ideas, byRule = ideas.review === "monthly";
  $("ideas").replaceChildren(
    ideas.by === "carried" ? el("p", { class: "notice" }, `The AI review did not run for ${day(ideas.date)}. These are the previous views with updated weights.`) : "",
    ideas.by === "claude" && ideas.news_ok === false ? el("p", { class: "notice" }, `Many news searches failed for the review of ${day(ideas.date)}, so it saw fewer headlines than usual.`) : "",
    block(el("h2", {}, ideas.name), el("p", { class: "muted small" }, ideas.about), el("h3", {}, byRule ? "How it works" : "Positioning"), paragraphs(ideas.commentary),
      el("p", { class: "muted small" }, `For ${day(ideas.date, { weekday: "short" })}, using the close of ${day(ideas.data_date, { weekday: "short" })}.${reviewNote()} ${byRule ? "Set by fixed rules" : "Written by AI"}, not financial advice.`)),
    views.length ? block(el("h2", {}, "Portfolio weights"),
      el("p", { class: "muted small" }, `${ideas.capped ? `At the ${ideas.max_leverage}x leverage cap, so expected volatility is ${share(ideas.vol)} a year, below the ${share(ideas.target_vol, 0)} target,` : `Sized for ${share(ideas.target_vol, 0)} expected volatility a year`} on ${plainDollars(ideas.notional)}, the same amount every day. Longs and shorts together are ${plainDollars(ideas.gross * ideas.notional)}, or ${ideas.gross.toFixed(1)}x, and net ${dollars(ideas.net * ideas.notional)}.`),
      weightsTable()) : "",
    block(el("h2", {}, ideas.id === "thematic" ? "Themes" : byRule ? "Groups" : "Views"),
      views.length ? [el("p", { class: "muted small" }, byRule ? "Tap a group for what it holds." : `Conviction runs from 1, the lowest, to 5. Tap a ${ideas.id === "thematic" ? "theme for its basket and" : "view for"} the full reasoning.`),
        viewsTable(views),
        el("p", { class: "muted small", style: "margin-top:8px" }, `Days are weekdays since the ${byRule ? "group" : "view"} opened. Return is the ${byRule ? "group" : "view"} on its own, ${views[0].basket ? "per dollar of its longs plus shorts" : "long less short at equal size"}, with dividends and interest but not its weight. ${byRule ? "" : "Expected is the AI\u2019s own estimate of that return from its latest review on, over the time shown, so it is not a target since opening. "}Sharpe puts that return at a yearly rate and divides it by one-year volatility, so it swings widely in the first weeks.`)]
        : el("p", {}, "No view is compelling enough today, so the portfolio is empty."),
      removed.length > 0 && [el("h3", {}, "Removed today"), removed.map((item) => el("p", { class: "gone" }, el("strong", {}, `${item.idea}. ${item.name}. `), item.change))]),
    block(el("h2", {}, "Performance"), performancePart(),
      el("p", { class: "muted small" }, "Weights are traded at the close of their date and earn from the next day. Daily results are added up, not compounded. Includes dividends and the interest paid or earned to hold each position, but not trading or borrowing fees.")),
    block(el("h2", {}, "Turnover"), turnoverPart()),
    views.length ? block(el("h2", {}, "How the views are sized"),
      el("p", { class: "muted small" }, `Equal risk weights (ERC) add up to 100% and give every view the same share of risk. Correlations are shrunk by 25% first. They are then multiplied by ${ideas.scale.toFixed(2)}${ideas.capped ? `, the most the ${ideas.max_leverage}x cap allows` : ` to reach ${share(ideas.target_vol, 0)} volatility`}. ${views[0].basket ? "Size is a basket\u2019s longs plus shorts, and the instruments inside it share its risk equally." : "In a long-short view, size is the short side, and the long side is the ratio times that, so both sides are equally volatile."}${byRule ? "" : " Conviction does not change the size."}`),
      sizingTable()) : "",
    block(el("h2", {}, "Weights over time"),
      ideas.timeline.dates.length === 1 && el("p", { class: "muted small" }, "Weights are stored from today on, so the lines start from the second day."),
      weightsChart(),
      el("div", { class: "switch assets", role: "group", "aria-label": "Asset to highlight" }, Object.keys(ideas.timeline.amounts).map((symbol) => el("button", {
        "aria-pressed": String(symbol === picked.asset), onclick: () => { picked.asset = symbol; renderIdeas(); } }, assetName(symbol))))),
    !byRule && block(el("h2", {}, "Historical views"),
      ideas.closed.length ? [el("p", { class: "muted small" }, "Closed views, the latest first. A view is sold at the close of its closing date, and its days, return and Sharpe stop there. Expected is what the AI estimated when it opened the view. Tap one for why it closed."), viewsTable(ideas.closed, true)]
        : el("p", {}, "No view has closed yet.")) || "",
    block(el("h2", {}, "Download the data"), el("div", { class: "switch" },
      [["views", "Views"], ["weights", "Weights"], ["performance", "Performance"]].map(([name, words]) => el("button", { onclick: (event) => download(name, event.currentTarget) }, words))),
      el("p", { class: "muted small", style: "margin-top:8px" }, "CSV files with every day so far.")));
}
