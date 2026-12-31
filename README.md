# Market Screener

A phone-friendly page of daily moves across country equities, US sectors, commodities, FX against SGD, and rates.
A GitHub Actions job refreshes it once a day and publishes it with GitHub Pages. There is no server.

## What the numbers mean

- **As-of date.** Every asset shows the same date: the last finished weekday, whichever markets were open. An
  asset that did not trade that day carries its last price, which is dated under its name. All ETFs are US-listed, those
  for other countries included, so on a US holiday only FX has new prices. FX uses Twelve Data's daily close for the same date, which is read at 7am in Sydney:
  3pm in New York in winter and 5pm in summer.
- **1D, 1W, 1M.** Price changes over 1, 5 and 22 weekdays. Dividends are not included.
- **SD.** The move divided by the standard deviation of all moves over the same horizon in the last two years. One-day
  moves leave out days when the asset did not trade. A weekly move is compared with weekly moves. Every move is green or red unless it
  rounds to zero, and the colour is strongest from 3 SD.
- **RSI.** 14-day relative strength index with Wilder's smoothing. Above 70 is marked high and above 90 very high.
  Below 30 is marked low and below 10 very low.
- **Peak.** How far the price is below its highest close in the stored history, about 20 years at most. The second line
  divides that by the standard deviation of one-day moves over two years. The detail view adds the one-year high.
- **Big movers.** Assets that moved by more than 2 SD over any of the three periods.
- **Instrument or index.** Country equities can show the main local index in its own currency, and commodities the
  front-month futures price. Where an index has no free history, a locally listed fund that follows it is used and marked
  "ETF". Argentina, the Philippines and agriculture have no free source. FX can switch between SGD and USD. The briefing
  and the Insights always use the instruments.
- **Insights** use US trading days only, so on a US holiday they stay at the previous day.
- **Rolling correlation.** For a group, the average correlation over every pair of its assets. The one-month figure uses
  21 daily moves. The two-month figure uses 5-day moves taken on each of 42 days, so the weeks overlap. The mean and SD
  it is compared with cover the last two years. FX pairs all share the SGD, which lifts their correlation.
- **Dispersion.** Each day, the standard deviation of a group's one-day returns around their average, smoothed over 10
  days. The chart shows how many SDs that is above or below its mean of the previous two years.
- **Cyclicals vs defensives.** The average one-day return of the cyclical side less that of the defensive side, smoothed
  over 10 days and divided by its SD of the previous two years. The sides are listed in `config/assets.json`.
- **Volume.** Each fund's latest volume as a multiple of its median over the previous three months. A move of at least 1 SD
  counts as backed at 1.5 times or more, and as thin at 0.7 times or less. Heavy volume with a move under 0.5 SD is listed
  too. On a quiet day, such as an early close, funds are compared with the typical fund that day. Currencies have no volume.
- **Futures positioning.** Longs less shorts as a share of all open contracts, for leveraged funds in financial futures and
  managed money in commodities. The bar ranks it within the last three years, and the top or bottom tenth is flagged.
- **FX.** SGD per unit of foreign currency, built from each currency's US dollar rate. Up means a weaker SGD.

## How it works

| Step | Command | Writes |
|---|---|---|
| Prices | `python -m pipeline.prices` | `data/prices/*.csv`, about 20 years at first, then only recent days |
| Indices | `python -m pipeline.indices` | `data/prices/idx-*.csv` |
| Screen | `python -m pipeline.screen` | `site/data/screener.json`, and one long series per asset in `site/data/history` |
| News | `python -m pipeline.news` | `site/data/news.json` |
| Econ | `python -m pipeline.macro` | `data/macro.json`, `site/data/macro.json` and one history file per line |
| Briefing | `python -m pipeline.summary` | `data/summaries/<date>.json` and `site/data/summary.json` |
| AI Portfolio | `python -m pipeline.ideas` | `data/portfolio/days.json` and one like it for each other style, three CSV files for each, and `site/data/ideas.json` |
| Archive | `bash scripts/archive.sh` | the `archive` branch: what each review read and answered, encrypted |
| Lock | `python -m pipeline.vault` | encrypted copies of the history and the page data |

Prices come from Twelve Data, whose free plan is for personal use only. Local indices and futures come from Yahoo Finance's
chart service, which is unofficial and for personal use too. If it stops working, the last stored prices stay. So the page and the stored history are encrypted
with your passphrase, and the readable files are never committed. The history is one encrypted file on the `data`
branch, replaced each day. If more than a fifth of price downloads fail, the job stops and the last good page stays up.

## Setup

1. In **Settings > Pages**, set **Source** to **GitHub Actions**.
2. In **Settings > Secrets and variables > Actions**, add these secrets:
   - `TWELVE_DATA_API_KEY`: a free key from https://twelvedata.com
   - `PAGE_PASSPHRASE`: at least 12 characters. Four or more random words work well. Anyone can download the encrypted
     file and guess at it, so do not reuse a password.
   - `ANTHROPIC_API_KEY`, optional. Without it the briefing is a plain list of the most unusual moves. A repository
     variable named `SUMMARY_MODEL` changes the model.
3. In **Actions > Daily update**, choose **Run workflow**. The first run takes about 12 minutes because of the free
   plan's limit of 8 prices a minute. After that it runs at about 06:23 Singapore time every day, after the
   New York close. GitHub can start runs hours late, so there are others at 07:07, 08:37, 14:17, 22:23 and 02:23, and whichever
   comes first after the close brings in the new day. The first run from
   08:37 also reads the closes once more, because currencies trade on after New York closes.

## Using the price history

The stored closes are on the `data` branch in one encrypted file. To unpack them into one CSV per series:

```
git fetch origin data && git show FETCH_HEAD:store.enc > store.enc
PAGE_PASSPHRASE='your passphrase' python -m pipeline.vault open store.enc
```

The files appear in `data/prices`, which git ignores. Keep it that way, because the prices are licensed for personal use.

## Using the archive

`data/portfolio` is enough for returns and portfolio construction. The `archive` branch is for questions about the AI itself. Every run that reviews
or sizes a portfolio adds one encrypted file, and files there are never replaced. Each holds the full text and instructions Claude got, the
headlines, its full answer, new ideas the rules turned down and why, the last 10 closes as they were known, and the records as they were stored, so a day in
`data/portfolio` can be rebuilt from it. To read a file:

```
git fetch origin archive && git show FETCH_HEAD:2026/2026-12-30T223000Z.enc > day.enc
PAGE_PASSPHRASE='the passphrase of that day' python -m pipeline.vault open day.enc
```

It appears in `data/archive`. `{market_text}` in a prompt stands for the text under `market_text`. The files keep the passphrase they were made with, so **note the old one when you
change it**. `before-the-archive` holds three copies of the whole history from the first two days. Unpacking one replaces your local `data`, so do it in a separate folder.

## The briefing

Claude writes one briefing for each weekday, from the day's moves, headlines for each asset, the release calendar and the
stories in 16 publishers' public feeds (`pipeline/stories.py`), which include a one or two sentence summary each. It does not read full
articles. On Monday from about 6am Singapore time, a weekend edition covers what happened since Friday's close. Each
briefing is stored in `data/summaries` and written only once, so more runs do not cost more. Raising `VERSION` in
`pipeline/summary.py` rewrites the current one.

## Changing the passphrase

1. Add the current passphrase as a secret named `PAGE_PASSPHRASE_OLD`.
2. Change `PAGE_PASSPHRASE` to the new one, at least 12 characters.
3. In **Actions > Daily update**, choose **Run workflow**. It opens the history with the old passphrase and locks
   everything with the new one. Nothing is downloaded again.
4. Keep a note of the old passphrase, which the archive files made so far still need.
5. Delete the `PAGE_PASSPHRASE_OLD` secret, then enter the new passphrase on each device.

## Econs tab and futures positioning

`pipeline/macro.py` reads four free sources that need no key. If one fails, its stored figures stay up with their own date.
The maturities, inflation measures and futures contracts are listed in `config/macro.json`.

| Shown | Source | Updated |
|---|---|---|
| Yields | US Treasury par yield curves, nominal and real | each US business day |
| Rate expectations | Atlanta Fed Market Probability Tracker, from CME options on three-month SOFR | each US business day |
| Inflation, reported and expected | Cleveland Fed inflation nowcasting | each US business day |
| Futures positions | CFTC Commitments of Traders | weekly |

- **Expected inflation figures are a model's**, the Cleveland Fed's last estimate before each release. Economists' forecasts
  appear in the week of a release, from the feed described below. Unemployment comes from the BLS and has only those.
- **Rate expectations** cover the average rate over a quarter, not a single Fed meeting.
- The Atlanta Fed and Cleveland Fed data are for personal, noncommercial use.

## AI Portfolio

The tab compares six portfolios that differ in style. `pipeline/styles.py` holds the brief that Claude gets for each and the rules the code enforces.
Every portfolio has its own US$100,000 notional, the same sizing, and its own record. None of them sees another's views.

| Portfolio | Reviewed | Rules enforced by the code |
|---|---|---|
| Global Macro | every weekday | the original portfolio, stored in `days.json` |
| Sentiment | every weekday | a view closes after 10 business days without fresh news, or 1.5 SD of its one-month return below its best point. Claude must cite a headline published since the last refresh to restart the 10 days, and cannot drop a view without one |
| Long Horizon | once a week, after Friday's close | sizes are still updated every weekday |
| Thematic | every weekday | at most 5 themes, each a basket of 3 to 5 instruments that is opened and closed as a whole. Baskets may hold a currency long, never short |
| Contrarian | every weekday | Claude starts from the assets beyond 2 SD or with an RSI beyond 70 or 30, and is told to name a catalyst |
| All Weather | rebalanced on the first weekday of a month | no AI. Long only, equal risk across the groups under `all_weather` in `config/ideas.json`, and across the instruments inside each group |

To change how All Weather is built, edit its groups. One group for each instrument gives equal risk across all instruments. A change takes effect on the next
day. The other styles store their files with their name in front, such as `sentiment-days.json`. The four newer AI styles send the same market data first, so that three of them read it from Claude's prompt cache.

**The rest of this section** describes Global Macro and what all portfolios share. In a basket, the instruments get equal risk contributions, and the basket then counts as one view. The comparison starts on
the first day all portfolios have results. "How alike they are" correlates today's weights over the past year of weekly returns.

`pipeline/ideas.py` asks Claude once for every weekday. It first decides whether each open view still holds, then adds new ones if any
are compelling. It reads the Markets, Insights and Econ figures, the briefings of the past month, the latest headlines, and
headlines of the past week and month on the themes in `config/ideas.json`. On Monday morning in Singapore it reviews the views
made on Saturday once more, to take in the weekend's news. Currency views are long only against the Singapore dollar.
If at least half of the Google News searches failed
for a review, a later run the same day does it again once, from the day before, if the news works by then and the 3pm New York cut-off has not passed. The first version stays in the archive.
If Claude cannot be asked, the previous views stay and only
their sizes change.

`pipeline/portfolio.py` does the arithmetic:

- **Volatility** is the standard deviation of 5-day returns over the last year, taken on each of 261 weekdays, times the square root of 52.
- **Long-short views.** The long leg is multiplied by vol(short) / vol(long), which makes both legs equally volatile. The view's volatility
  is that of the scaled long return less the short return. The same ratio is kept in the weights.
- **Weights** form an equal risk contribution portfolio, using the covariance of the views' weekly returns, with every
  correlation shrunk by 25% towards zero, scaled to 10% expected volatility a
  year on a fixed notional of US$100,000. These are set in `config/ideas.json`. Longs plus shorts, after netting
  each asset across views, are capped at 2x the notional. When the cap applies, expected volatility is below 10%. Conviction does not change them. An asset in several views gets the sum of its weights.
- **Timing.** Weights dated D use the close before D and are traded at the close of D, so their first return is that of the next day.
  When New York is closed on D, they wait for the next open day.
  Weights for D must be written before 3pm in New York, or 1pm before some holidays, and an answer that arrives later is not used. Funds close at 4pm, but the daily currency
  prices are read at 7am in Sydney, which is 3pm in New York in winter and 5pm in summer.
- **Performance** is each day's weights times that day's price returns on the same notional, added up and not compounded, plus dividends and interest. FX returns are against SGD
  and fund returns are in USD.
- **Dividends and interest** are explained in `pipeline/carry.py`. Long funds pay the US overnight rate and short funds earn it. A long currency earns
  its own policy rate less the Singapore rate. Policy rates only approximate what currency forwards charge, above all for restricted currencies such
  as the won, rupee and rupiah. Fees are left out. `config/carry.json` also
  holds dated rates, used until the BIS feed gives a later one. **Those for Taiwan and China have no feed and need an update there when they change.**
- **Views table.** Days are the weekdays after the opening date, holidays included. Return is the long leg's total return less the short leg's at equal
  size, without the volatility ratio or the weight. Sharpe is that return times 261 / days, divided by the one-year volatility of the same position.
  A view closes on the date of the first weights without it, which are traded at that close, and moves to the historical views table with its figures fixed.
- **Turnover** is two-way and leaves out building the portfolio on the first day. Portfolio turnover is buys plus sells over the notional, measured from positions that
  have moved with prices since the last trade. It is split into trades from views opened or closed and trades from resizing. Idea turnover ignores size: views opened plus views closed,
  over the average number held. A theme is one view. `performance.csv` has the figures for each day, and its first row does include building the portfolio.
- **Expected move and horizon.** At each review Claude states the return it expects from a view, in percent on the same basis as Return, and over how many business days, allowing
  for being wrong. They are its own estimates. They do not change the size, and are there to test and to weigh against trading costs later.
- **Versions.** Each record names the model, the code and a short code for the instructions that made it. The page lists the days when either changed, because the results before and after
  come from what is in effect a different manager.
- **Assets taken off the list** keep their prices up to date if a portfolio ever held them, so past results stay. Open views on them close.
- **Drawdowns.** When a view is 2 SD of its one-month return below its best point, Claude must argue against it before it may
  keep it, and its conviction cannot rise.

**Start date.** `start` in `config/ideas.json` is when the current record of all portfolios began. A new date there starts every portfolio again with no views at the next run. The old
records stay in `data/portfolio` with `before-` and that date in front of their names.

Every day is stored as it was published, from the start date on. There is no backfill. `data/portfolio` in the unpacked store, and the buttons at the
bottom of the tab, give three tables: `views.csv` (one row per view and day, with `long_asset`, `short_asset`, conviction, volatilities, ratio,
weights, expected move, horizon, time, model and version), `weights.csv` (one row per asset and day) and `performance.csv`.

## Economic releases

**This page is hidden for now.** Two switches at the top of `config/releases.json` control it:

- `show_page`: `true` brings back this list of releases, as a tab named Releases. While it is `false`, dates, forecasts and official figures are still
  collected every day at no cost, because a missed forecast cannot be recovered later.
- `web_lookup`: `true` lets Claude search the web for missing figures, which is charged to the Anthropic API key.

`pipeline/releases.py` keeps dates, forecasts, actual figures and their history in `data/releases.json`, inside the
encrypted store.

- **Dates and forecasts** come from Forex Factory's public feed, which covers the current week and gives no actual
  figures. Later dates come from the official calendars of the BEA, the Census Bureau and the ONS, and from the lists in
  `config/releases.json`. **The BLS and central bank lists there run to December 2027 and need a yearly update.**
  Singapore has no calendar a program can read, so its dates are the usual ones and are marked that way.
- **Forecast changes.** Every run notes each forecast until the release, one value a day.
- **Actual figures** come from the office that publishes them. Where there is no free official source, such as the ISM
  surveys, Claude searches the web for it and the page links to where it was found. `pipeline/lookup.py` limits this to
  12 releases a day and 8 searches a run. If that finds nothing, the "previous" value of the next report is used.
- **BLS figures** (CPI, jobs, PPI) can arrive a day late. Requests without a key are limited per address, so a run may
  miss them and the next one tries again.

To follow another release, add it to `config/releases.json` with its name in the feed and its official source.

## Day and night colours

The button at the top switches between Auto, Day and Night, and each device remembers its choice. Auto follows the
device's clock: night from 7pm to 7am. The hours are in `site/theme.js`.

## Counting visits

The page keeps plain totals on [Abacus](https://v2.jasoncameron.dev/abacus), a free counting service that needs no account.
It counts each time the screener opens, the devices per day, and how often the passphrase box is shown. It sends no names
and no passphrase. The counter's name is in `site/app.js`, so anyone who reads the code can see or raise the totals.

Add one of these to the end of the page's address:

- `#visits` shows the totals and the last 10 days.
- `#nocount` leaves this browser out, and `#count` puts it back.

## Changing the assets

Edit `config/assets.json`. Each asset needs a Twelve Data ticker, a name and a news search. FX pairs list the USD rates they
are built from, and `unit` quotes them per 100 or 1,000 units.

## Asking questions later

`pipeline/context.py` turns the stored data into the text Claude reads for the briefing. A question box can send the
same text, but it needs a small server function to hold the API key. Never put the key in the page.

## Run it locally

```
pip install -r requirements-dev.txt
python -m pytest
export TWELVE_DATA_API_KEY=... PAGE_PASSPHRASE=...
python -m pipeline.prices && python -m pipeline.indices && python -m pipeline.screen && python -m pipeline.news && python -m pipeline.macro && python -m pipeline.summary && python -m pipeline.ideas
python -m pipeline.vault publish
python -m http.server -d site
```

This page is information, not advice.
