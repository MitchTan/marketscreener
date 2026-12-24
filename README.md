# Market Screener

A phone-friendly page of daily moves across country equities, US sectors, commodities, FX against SGD, and rates.
A GitHub Actions job refreshes it once a day and publishes it with GitHub Pages. There is no server.

## What the numbers mean

- **As-of date.** Every asset shows the same date: the last US trading day that has fully finished everywhere. All
  ETFs are US-listed, so they share one close. FX closes at the end of Yahoo's London day, one or two hours after
  New York. FX moves on US holidays are included in the next US trading day.
- **1D, 1W, 1M.** Price changes over 1, 5 and 21 US trading days. Dividends are not included.
- **SD.** The move divided by the standard deviation of all moves over the same horizon in the last 504 trading days
  (two years). A weekly move is compared with weekly moves. Colour starts at 1 SD and is strongest from 3 SD.
- **FX.** SGD per unit of foreign currency, built from each currency's US dollar rate. Up means a weaker SGD.

## How it works

| Step | Command | Writes |
|---|---|---|
| Prices | `python -m pipeline.prices` | `data/prices/*.csv`, three years at first, then only recent days |
| Screen | `python -m pipeline.screen` | `site/data/screener.json` |
| News | `python -m pipeline.news` | `site/data/news.json` |
| Briefing | `python -m pipeline.summary` | `data/summaries/<date>.json` and `site/data/summary.json` |

The job commits these files, so the repository is the database. If more than a fifth of price downloads fail, the job
stops and the last good page stays up. The page warns when its prices are more than five days old.

## Setup

1. In **Settings > Pages**, set **Source** to **GitHub Actions**.
2. Optional: in **Settings > Secrets and variables > Actions**, add a secret named `ANTHROPIC_API_KEY`. Without it
   the briefing is a plain list of the most unusual moves. A repository variable named `SUMMARY_MODEL` changes the model.
3. In **Actions > Daily update**, choose **Run workflow**. After that it runs at about 08:37 Singapore time, Tuesday
   to Saturday, with a second run at 11:37 in case the first fails.

## Changing the assets

Edit `config/assets.json`. Each asset needs a Yahoo ticker, a name and a news search. FX pairs list the USD rates they
are built from, and `unit` quotes them per 100 or 1,000 units.

## Asking questions later

`pipeline/context.py` turns the stored data into the text Claude reads for the briefing. A question box can send the
same text, but it needs a small server function to hold the API key. Never put the key in the page.

## Run it locally

```
pip install -r requirements-dev.txt
python -m pytest
python -m pipeline.prices && python -m pipeline.screen && python -m pipeline.news && python -m pipeline.summary
python -m http.server -d site
```

Yahoo's price feed is unofficial and can change without notice. This page is information, not advice.
