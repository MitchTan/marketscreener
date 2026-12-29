"use strict";
/* The Econs tab, and the positioning and volume views on the Insights tab. Uses the helpers in app.js,
   which loads after this file. */

const CURVE_ROWS = ["3M", "1Y", "2Y", "5Y", "10Y", "30Y", "2s10s", "3m10s", "real10", "breakeven"];
const view = { compare: "4W", how: "yy", insight: "links", volumeAll: false };
const VOLUME_LISTED = 12;

const basis = (value) => (value === null ? "\u2014" : signed(value, 0));
const level = (value, unit) => (unit === "bp" ? `${signed(value, 0)} bp` : `${minus(value.toFixed(2))}%`);
const monthName = (iso, year) => day(iso, { day: undefined, year });
const quarterName = (iso) => {
  const end = new Date(iso + "T00:00:00Z");
  end.setUTCMonth(end.getUTCMonth() + 3);
  return `${monthName(iso)}\u2013${monthName(end.toISOString().slice(0, 10), "2-digit")}`;
};
const times = (value) => `${value.toFixed(value >= 9.95 ? 0 : 1)}\u00d7`;
const count = (value) => Math.abs(value).toLocaleString("en-SG");
const signedCount = (value) => (value === 0 ? "0" : (value > 0 ? "+" : "\u2212") + count(value));
/* Green for up and red for down, stronger with size, where full is the size that gets the strongest shade. */
function tonedCell(text, value, full, small) {
  const heat = 0.07 + 0.3 * Math.min(Math.abs(value ?? 0) / full, 1);
  return el("td", { class: "move" }, el("div", { class: !value ? "" : value > 0 ? "up heat" : "down heat", style: `--heat:${heat.toFixed(2)}` }, text, small && el("small", {}, small)));
}
const headRow = (names) => el("thead", {}, el("tr", {}, names.map(([name, className]) => el("th", { scope: "col", class: className ?? "" }, name))));
const rowName = (name, small) => el("th", { scope: "row" }, el("button", { "aria-haspopup": "dialog" }, name, small && el("small", {}, small)));

function openChartSheet(title, subtitle, ...body) {
  const sheet = $("sheet");
  sheet.replaceChildren(el("div", { class: "sheet-body" },
    el("div", { class: "sheet-head" },
      el("div", {}, el("h2", { id: "sheet-title" }, title), el("p", { class: "muted small" }, subtitle)),
      el("button", { class: "close", onclick: () => sheet.close() }, "Close")),
    body));
  sheet.showModal();
  sheet.scrollTop = 0;
}

/* ---- Yields */
function curveChart(curve) {
  const now = curve.curves[0], then = curve.curves.find((item) => item.label === view.compare) ?? now;
  const width = Math.min(document.documentElement.clientWidth, 720) - 24, height = 200, right = 40, top = 12, bottom = 24;
  const { low, high, span } = range(curve.curves.flatMap((item) => item.values));
  const x = (i) => 10 + (i / (curve.tenors.length - 1)) * (width - right - 20), y = (v) => top + (1 - (v - low) / span) * (height - top - bottom);
  const text = `Now, and ${then.label === "Now" ? "no earlier curve" : `${then.label} ago (${day(then.date)})`}. Touch the chart for each maturity.`;
  const node = svg("svg", { viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": `US yield curve. ${text}` });
  for (const value of [high, low]) {
    node.append(svg("line", { class: "grid", x1: 4, x2: width - right, y1: y(value), y2: y(value) }),
      svg("text", { x: width, y: y(value) + 4, "text-anchor": "end" }, value.toFixed(2)));
  }
  curve.tenors.forEach((name, i) => node.append(svg("text", { x: x(i), y: height - 6, "text-anchor": "middle" }, name)));
  for (const item of curve.curves.slice(1)) if (item !== then) node.append(svg("path", { class: "line faint", d: linePath(item.values, x, y) }));
  if (then !== now) node.append(svg("path", { class: "line then", d: linePath(then.values, x, y) }));
  node.append(svg("path", { class: "line now", d: linePath(now.values, x, y) }));
  now.values.forEach((value, i) => value !== null && node.append(svg("circle", { class: "last-dot", r: 3, cx: x(i), cy: y(value) })));
  const cross = svg("line", { class: "cross", y1: top, y2: height - bottom, visibility: "hidden" }), readout = el("p", { class: "readout" }, text);
  node.append(cross);
  const track = (event) => {
    const box = node.getBoundingClientRect(), at = ((event.clientX - box.left) / box.width) * width;
    const i = Math.max(0, Math.min(curve.tenors.length - 1, Math.round(((at - 10) / (width - right - 20)) * (curve.tenors.length - 1))));
    for (const key of ["x1", "x2"]) cross.setAttribute(key, x(i));
    cross.setAttribute("visibility", "visible");
    const [a, b] = [now.values[i], then.values[i]];
    readout.textContent = a === null ? `${curve.tenors[i]}: n/a` : `${curve.tenors[i]}: ${a.toFixed(2)}% now${b === null || then === now ? "" : `, ${b.toFixed(2)}% ${then.label} ago, ${signed((a - b) * 100, 0)} bp`}`;
  };
  node.addEventListener("pointerdown", track);
  node.addEventListener("pointermove", track);
  node.addEventListener("pointerleave", () => { cross.setAttribute("visibility", "hidden"); readout.textContent = text; });
  return el("div", { class: "chart curve" }, readout, node);
}
function curveSection(curve) {
  const past = curve.curves.slice(1), rows = CURVE_ROWS.map((id) => curve.rows.find((row) => row.id === id)).filter(Boolean);
  return el("div", { class: "group" }, el("h2", {}, "US yield curve"),
    el("p", {}, `Treasury yields on ${day(curve.date, { weekday: "short" })}. The bold line is now and the blue one is the date you pick.`),
    el("div", { class: "ranges", role: "group", "aria-label": "Compare with" }, past.map((item) => el("button", {
      "aria-pressed": String(item.label === view.compare), onclick: () => { view.compare = item.label; renderEcon(); },
    }, `${item.label} ago`))),
    curveChart(curve),
    el("table", { class: "screen macro yields" },
      headRow([["Yield"], ["Now", "c-now"], ...["1W", "2W", "3W", "4W"].map((label) => [label])]),
      el("tbody", {}, rows.map((row) => el("tr", { onclick: () => openYield(row, curve) },
        rowName(row.name), el("td", { class: "move latest" }, row.unit === "bp" ? signed(row.now, 0) : row.now.toFixed(2)),
        row.changes.map((change) => tonedCell(basis(change), change, 30)))))),
    el("p", { class: "muted small" }, "1W to 4W show the change since then in basis points (bp). Yields are in %, and the gaps between two yields in bp. Expected inflation is the 10Y yield less the 10Y real yield. Tap a row for its history."));
}
function openYield(row, curve) {
  const format = (value) => level(value, row.unit);
  openChartSheet(row.name, `US Treasury, ${day(curve.date, { year: "numeric" })}`,
    rangedCharts(`yield-${row.id}`, { dates: row.dates, values: row.values }, (data, cut) => {
      const { dates, values } = cut(data);
      return bigChart(values, dates, { name: row.name, tone: "", format, zero: row.unit === "bp" || undefined,
        text: `Latest ${format(row.now)}, ${signed((values.at(-1) - values[0]) * (row.unit === "bp" ? 1 : 100), 0)} bp over the period` });
    }, { ids: Object.keys(RANGES), selected: "1Y", onpick: () => {} }),
    statsTable(["", "1W", "2W", "3W", "4W"], [["Change, bp", ...row.changes.map(basis)]]));
}

/* ---- Rate expectations */
function pathSection(path) {
  const [low, high] = path.target, first = path.windows[0];
  const lean = first.hike >= first.cut ? ["above", first.hike] : ["below", first.cut];
  return el("div", { class: "group section" }, el("h2", {}, "Fed: hikes or cuts?"),
    el("p", {}, `The Fed\u2019s range is ${low.toFixed(2)}\u2013${high.toFixed(2)}%. Options prices on ${day(path.date)} give a ${lean[1].toFixed(0)}% chance that rates average ${lean[0]} that range in ${quarterName(first.start)}.`),
    el("div", { class: "keys" }, [["cut", "Lower"], ["hold", "In range"], ["hike", "Higher"]].map(([id, name]) => el("span", {}, el("i", { class: id }), name))),
    el("table", { class: "screen macro path" },
      headRow([["Quarter"], ["Chance", "c-odds"], ["Rate"], ["vs 4W"]]),
      el("tbody", {}, path.windows.map((item) => el("tr", { onclick: () => openPath(item, path) },
        rowName(quarterName(item.start)),
        el("td", {}, el("div", { class: "odds", role: "img", "aria-label": `Lower ${item.cut.toFixed(0)}%, in range ${item.hold.toFixed(0)}%, higher ${item.hike.toFixed(0)}%` },
          ["cut", "hold", "hike"].map((id) => el("i", { class: id, style: `flex-grow:${item[id]}` }))),
        el("small", { class: "odds-text" }, el("span", {}, `${item.cut.toFixed(0)}%`), el("span", {}, `${item.hike.toFixed(0)}%`))),
        el("td", { class: "move" }, el("div", {}, item.mean.toFixed(2) + "%", el("small", {}, movesText(item.moves)))),
        tonedCell(item.was ? signed((item.mean - item.was[0]) * 100, 0) : "\u2014", item.was && (item.mean - item.was[0]) * 100, 30, item.was && "bp"))))),
    el("p", { class: "muted small" }, "Rate is the average short-term rate (SOFR) the market expects over that quarter. The line under it is how many 0.25-point moves that is from the middle of today\u2019s range. Chances come from the Atlanta Fed, based on CME options, and can differ from CME\u2019s own FedWatch, which goes meeting by meeting."));
}
const movesText = (moves) => (Math.abs(moves) < 0.05 ? "no move" : `${Math.abs(moves).toFixed(1)} ${moves > 0 ? "hikes" : "cuts"}`);
function openPath(item, path) {
  const format = (value) => `${value.toFixed(2)}%`;
  openChartSheet(`Expected rate, ${quarterName(item.start)}`, `Atlanta Fed Market Probability Tracker, ${day(path.date, { year: "numeric" })}`,
    rangedCharts(`path-${item.start}`, { dates: item.dates, values: item.values }, (data, cut) => {
      const { dates, values } = cut(data);
      return bigChart(values, dates, { name: "Expected rate", tone: "", format, text: `Latest ${format(item.mean)}, about ${movesText(item.moves)} from today\u2019s range` });
    }, { ids: ["1M", "3M", "6M", "1Y", "Full"], selected: "1Y", onpick: () => {} }),
    statsTable(["Chance that rates are", "Now", "4W ago"], [
      ["Lower", item.cut.toFixed(0) + "%", item.was ? item.was[1].toFixed(0) + "%" : "\u2014"],
      ["In today\u2019s range", item.hold.toFixed(0) + "%", item.was ? Math.max(100 - item.was[1] - item.was[2], 0).toFixed(0) + "%" : "\u2014"],
      ["Higher", item.hike.toFixed(0) + "%", item.was ? item.was[2].toFixed(0) + "%" : "\u2014"],
    ]),
    el("p", { class: "muted small" }, "Lower, in range and higher compare with the Fed\u2019s target range on each date."));
}

/* ---- Inflation and jobs */
const percent = (value, item) => (value === null || value === undefined ? "\u2014" : minus(value.toFixed(item.how === "level" ? 1 : 2)) + "%");
function dataSection(items) {
  const shown = items.filter((item) => item.how === view.how || item.how === "level");
  return el("div", { class: "group section" }, el("h2", {}, "Inflation and unemployment"),
    el("p", {}, "Reported against expected, and what is expected next."),
    el("div", { class: "switch", role: "group", "aria-label": "Inflation measure" }, [["yy", "Over a year"], ["mm", "Over a month"]].map(([id, name]) => el("button", {
      "aria-pressed": String(view.how === id), onclick: () => { view.how = id; renderEcon(); } }, name))),
    el("table", { class: "screen macro data" },
      headRow([["US"], ["Actual"], ["Expected"], ["Surprise"], ["Next"]]),
      el("tbody", {}, shown.map((item) => el("tr", { onclick: () => openData(item) },
        rowName(item.name, monthName(item.month)),
        el("td", { class: "move latest" }, percent(item.actual, item)),
        el("td", { class: "move" }, percent(item.expected, item)),
        tonedCell(item.surprise === null ? "\u2014" : signed(item.surprise, item.how === "level" ? 1 : 2), item.surprise, item.how === "mm" ? 0.15 : 0.3),
        el("td", { class: "move" }, el("div", {}, item.consensus ? minus(item.consensus) : percent(item.next?.expected, item), item.at && el("small", {}, inSingapore(item.at, { day: "numeric", month: "short" })))))))),
    el("p", { class: "muted small" }, "Expected is the Cleveland Fed\u2019s daily model estimate just before each release, which has a full history for free. Economists\u2019 forecasts replace it under Next in the week of a release, and are the only ones used for unemployment. Two decimals show small surprises. The official headlines round to one."));
}
function openData(item) {
  const format = (value) => percent(value, item), model = item.source === "model";
  const label = item.how === "yy" ? "over a year" : item.how === "mm" ? "over a month" : "rate";
  const estimate = item.next?.path;
  openChartSheet(`US ${item.name}, ${label}`, model ? "Federal Reserve Bank of Cleveland" : "US Bureau of Labor Statistics",
    rangedCharts(`macro-${item.id}`, { dates: [item.month], values: [item.actual], expected: [item.expected] }, (data, cut) => {
      const { dates, values } = cut(data), expected = cut({ dates: data.dates, values: data.expected }).values;
      const rows = dates.map((date, i) => [monthName(date, "numeric"), format(values[i]), format(expected[i]), expected[i] === null ? "\u2014" : signed(values[i] - expected[i], model ? 2 : 1)]);
      return [el("div", { class: "keys" }, el("span", {}, el("i", { class: "solid" }), "Reported"), expected.some((v) => v !== null) && el("span", {}, el("i", { class: "dashed" }), "Expected")),
        bigChart(values, dates, { name: item.name, tone: "", format, every: "month", other: expected, text: `${monthName(item.month, "numeric")}: ${format(item.actual)}${item.expected === null ? "" : `, expected ${format(item.expected)}`}` }),
        statsTable(["Month", "Actual", "Expected", "Surprise"], rows.slice(-12).reverse())];
    }, { ids: ["1Y", "3Y", "5Y", "10Y", "Full"], selected: "3Y", step: 21, fullStep: 21, onpick: () => {} }),
    estimate?.length > 1 && [el("h3", {}, `Estimate for ${monthName(item.next.month, "numeric")}, day by day`),
      bigChart(estimate.map(([, value]) => value), estimate.map(([date]) => date), { name: "Estimate", tone: "", format, text: `Now ${format(item.next.expected)}, was ${format(estimate[0][1])} on ${day(estimate[0][0])}` })],
    !model && el("p", { class: "muted small" }, "Economists\u2019 forecasts are stored from December 2026 on, so the comparison builds up from here."));
}
function renderEcon() {
  $("tab-econ").hidden = !macro;
  if (!macro) return state.view === "econ" && show("markets");
  $("econ").replaceChildren(...[macro.curve && curveSection(macro.curve), macro.path && pathSection(macro.path), macro.data.length > 0 && dataSection(macro.data)].filter(Boolean));
}

/* ---- Futures positioning */
function insightSwitch() {
  const names = [["links", "Patterns"], macro?.positions && ["positions", "Positioning"], screen.volume && ["volume", "Volume"]].filter(Boolean);
  if (!names.some(([id]) => id === view.insight)) view.insight = "links";
  return names.length < 2 ? "" : el("div", { class: "switch", role: "group", "aria-label": "Insights" }, names.map(([id, name]) => el("button", {
    "aria-pressed": String(view.insight === id), onclick: () => { view.insight = id; renderInsights(); renderChips(); scrollTo(0, 0); } }, name)));
}
function rankBar(row) {
  const tone = row.rank >= 90 ? "hike" : row.rank <= 10 ? "cut" : "";
  return el("div", { class: "rank", role: "img", "aria-label": `${row.rank} on a scale from 0, the lowest in three years, to 100, the highest` }, el("i", { class: tone, style: `left:${row.rank}%` }));
}
function positionsView(positions) {
  const all = positions.groups.flatMap((group) => group.contracts), stretched = all.filter((row) => row.extreme);
  const listed = (word) => stretched.filter((row) => row.extreme.startsWith(word)).map((row) => row.name).join(", ");
  const lists = [["Crowded long", "Crowded longs"], ["Crowded short", "Crowded shorts"], ["Least long", "Least long in 3 years"], ["Least short", "Least short in 3 years"]]
    .map(([word, title]) => [title, listed(word)]).filter(([, names]) => names);
  return [
    el("div", { class: "group" }, el("h2", {}, "Futures positioning"),
      el("p", {}, `What speculative funds held in US futures on ${day(positions.date, { weekday: "short" })}. Net is longs minus shorts, as a share of all open contracts. The bar places it within its own past three years, from the lowest on the left to the highest on the right.`)),
    lists.length > 0 && el("div", { class: "notice" }, lists.map(([title, names]) => el("p", {}, el("strong", {}, `${title}: `), names))),
    positions.groups.map((group) => el("div", { class: "group" }, el("h3", {}, group.name),
      el("table", { class: "screen macro cot" }, headRow([[group.traders[0]], ["3Y range", "c-odds"], ["Net"], ["1W", "c-week"]]),
        el("tbody", {}, group.contracts.map((row) => el("tr", { onclick: () => openPosition(row, group) },
          rowName(row.name, row.extreme), el("td", {}, rankBar(row)),
          el("td", { class: "move latest" }, signed(row.net, 0) + "%"),
          tonedCell(signed(row.change, 1), row.change, 6, row.driver))))))),
    el("p", { class: "muted small group" }, "A crowded position can unwind fast, so an extreme is a warning, not a signal to trade. The 1W change shows what drove it: new longs and new shorts are fresh bets, while shorts covered and longs cut are old ones closing. Funds are often short Treasury and equity futures as a hedge against bonds or shares they own, so compare with the past rather than reading the sign. Changes are also distorted in the weeks when quarterly contracts expire, in March, June, September and December. Published late each week, usually with Tuesday\u2019s positions."),
  ].flat();
}
function openPosition(row, group) {
  const net = (value) => signed(value, 1) + "%", asset = bySymbol[row.asset], change = (value) => signedCount(value);
  openChartSheet(row.name, `${group.traders[0]}, ${day(row.date, { year: "numeric" })}`,
    rangedCharts(`cot-${row.id}`, { dates: row.dates, values: row.values }, (data, cut) => {
      const { dates, values } = cut(data);
      return bigChart(values, dates, { name: `${row.name}, net position`, tone: "", format: net, zero: true, every: "week", text: `Net ${net(row.net)} of open contracts` });
    }, { ids: ["6M", "1Y", "3Y", "5Y", "10Y", "Full"], selected: "3Y", step: 5, fullStep: 5, onpick: () => {} }),
    statsTable(["Contracts", "Held", "1W change"], [
      ["Long", count(row.long), change(row.long_change)], ["Short", count(row.short), change(row.short_change)],
      ["Net", signedCount(row.long - row.short), change(row.long_change - row.short_change)]]),
    el("p", { class: "muted small", style: "padding-top:10px" }, `Higher than ${row.rank}% of the past three years. ${group.traders[1]} are net ${row.other >= 0 ? "long" : "short"} ${Math.abs(row.other).toFixed(1)}% of open contracts. Source: CFTC.`),
    asset && el("button", { class: "more", onclick: () => { $("sheet").close(); openSheet(asset.symbol); } }, `See ${asset.name} price`));
}

/* ---- Volume */
function barSpark(volume, bars = 40) {
  const values = volume.chart.slice(-bars), rose = volume.rose.slice(-bars), top = Math.max(...values, 1.5);
  return svg("svg", { class: "spark bars", viewBox: `0 0 ${bars} 28`, preserveAspectRatio: "none", "aria-hidden": "true" },
    ...values.map((value, i) => svg("rect", { class: rose[i] ? "rose" : "fell", x: i + 0.12, width: 0.76, y: 27 - (value / top) * 26, height: (value / top) * 26 })));
}
function volumeChart(volume) {
  const { chart, dates, rose } = volume, width = Math.min(document.documentElement.clientWidth, 720) - 24, height = 130, right = 44, bottom = 24;
  const high = Math.max(...chart, 1.2), step = (width - right) / chart.length, y = (v) => 8 + (1 - v / high) * (height - bottom - 8);
  const text = `${day(volume.date)}: ${times(volume.times)} the usual volume`, readout = el("p", { class: "readout" }, text);
  const node = svg("svg", { viewBox: `0 0 ${width} ${height}`, style: `height:${height}px`, role: "img", "aria-label": text });
  chart.forEach((value, i) => node.append(svg("rect", { class: rose[i] ? "rose" : "fell", x: i * step + 0.5, width: Math.max(step - 1, 1), y: y(value), height: Math.max(height - bottom - y(value), 0) })));
  node.append(svg("line", { class: "from", x1: 0, x2: width - right, y1: y(1), y2: y(1) }), svg("text", { x: width, y: y(1) + 4, "text-anchor": "end" }, "usual"));
  for (const [i, words] of dateTicks(dates)) if (i * step > 16 && i * step < width - right - 12) node.append(svg("text", { x: i * step, y: height - 6, "text-anchor": "middle" }, words));
  const track = (event) => {
    const box = node.getBoundingClientRect(), i = Math.floor(((event.clientX - box.left) / box.width) * width / step);
    if (i >= 0 && i < chart.length) readout.textContent = `${day(dates[i])}: ${times(chart[i])} the usual volume, price ${rose[i] ? "up" : "down"}`;
  };
  node.addEventListener("pointerdown", track);
  node.addEventListener("pointermove", track);
  node.addEventListener("pointerleave", () => { readout.textContent = text; });
  return el("div", { class: "chart" }, readout, node);
}
const VOLUME_SIGNALS = {
  backed: ["Big moves on heavy volume", "Many traders took part, so the move is better supported."],
  thin: ["Big moves on light volume", "Few traders took part, so be more careful about reading much into it."],
  busy: ["Heavy volume, little price move", "Buyers and sellers are evenly matched. It can come before a bigger move."],
};
const volumeNote = (asset) => asset.volume && !asset.stale_from && asset.volume.times >= 1.5 ? `${times(asset.volume.times)}\u00a0vol` : "";
function volumeSection(asset) {
  const volume = asset.volume;
  if (!volume) return null;
  const about = VOLUME_SIGNALS[volume.signal];
  return [el("h3", {}, "Volume"), about && el("p", {}, `${about[0]}. ${about[1]}`), volumeChart(volume),
    statsTable(["", "Latest day", "Past week", "Up days, 1M"], [["Volume", times(volume.times), times(volume.week), volume.up_share === null ? "n/a" : `${volume.up_share}%`]]),
    el("p", { class: "muted small" }, "Compared with the fund\u2019s own median of three months. Up days is the share of the past month\u2019s volume that traded on days when the price rose: well above 50% suggests buying pressure, and well below suggests selling.")];
}
function volumeView() {
  const { date, market } = screen.volume, assets = screen.groups.flatMap((group) => group.assets).filter((asset) => asset.volume?.date === date);
  const ranked = [...assets].sort((a, b) => b.volume.times - a.volume.times), shown = view.volumeAll ? ranked : ranked.slice(0, VOLUME_LISTED);
  const table = (rows) => el("table", { class: "screen macro volume" }, headRow([["Fund"], ["2 months", "c-odds"], ["Volume"], ["1D"], ["Up days"]]),
    el("tbody", {}, rows.map((asset) => el("tr", { onclick: () => openSheet(asset.symbol) },
      rowName(asset.label ?? asset.name, asset.symbol), el("td", {}, barSpark(asset.volume)),
      el("td", { class: "move latest" }, times(asset.volume.times)),
      moveCell({ pct: asset.volume.move, sd: asset.volume.sd }, 1),
      el("td", { class: "move" }, asset.volume.up_share === null ? "n/a" : `${asset.volume.up_share}%`)))));
  return [
    el("div", { class: "group" }, el("h2", {}, "Volume"),
      el("p", {}, `Is a move backed by real activity? Volume is shown as a multiple of each fund\u2019s usual day. On ${day(date, { weekday: "short" })} the typical fund traded ${times(market)} its usual volume${market < 0.7 ? ", as on a holiday or early close, so the groups below compare funds with each other" : ""}.`)),
    Object.entries(VOLUME_SIGNALS).map(([id, [title, about]]) => {
      const rows = ranked.filter((asset) => asset.volume.signal === id);
      return el("div", { class: "group" }, el("h3", {}, title), el("p", {}, rows.length ? about : "None that day."), rows.length > 0 && table(rows));
    }),
    el("div", { class: "group section" }, el("h3", {}, view.volumeAll ? "All funds by volume" : "Busiest funds"),
      el("p", {}, "Green bars are days when the price rose. Up days is the share of the past month\u2019s volume on those days."), table(shown),
      !view.volumeAll && el("button", { class: "more", onclick: () => { view.volumeAll = true; renderInsights(); } }, "Show all funds")),
  ].flat();
}
