# option_project_x

A Dash app for reading the options market at a glance. It snapshots option chain data
from Yahoo Finance's free API (yfinance) into SQLite, then turns them into interactive views: where open
interest (OI) and premium are concentrated, which contracts are trading far above
normal, and which strikes are drawing paired call/put positioning.

<p align="center">
  <img src="docs/screenshots/home.png" width="850" alt="Home">
</p>

## Pages

---

## 'Home'
<sub><i>The main page and option chain viewer. Search one or more tickers (<code>NVDA, MU, AAPL</code>) to see each one's full option chain across every available expiration date. Toggle the chain between <b>Open Interest</b> and <b>Premium</b> to compare where contracts are concentrated against where the money is concentrated. The two views often tell different stories.</i></sub>


- **Live Query:** tickers not in the SQLite snapshot can be pulled live with the <i>Live Query</i> checkbox outlined below.  This also allows the tool the be used <i>without</i> any SQLite.db file in place, allowing users to still view option chains at their discretion.

<p align="center">
  <img src="docs/screenshots/home_breakdown_6.png" alt="live_check">
</p>


- **Square markers:** Each expiration date for an option chain will contain 4 individual contracts, the top 2 call contracts (green) and the top 2 put contracts (red). They're ranked and sized by open interest or by $ premium, depending on the toggle the user chooses at the top of the page.

<p align="center">
  <img src="docs/screenshots/home_breakdown_1.png" alt="Top open interest per expiration">
</p>


- **Biggest money:** the call contract containing the largest-premium is highlighted with a gold color, and the put contract containing the largest-premium is highlighted with purple, so you can instantly see where the most money sits across the entire chain.

<p align="center">
  <img src="docs/screenshots/home_breakdown_2.png" alt="Largest premium call and put">
</p>


- **Top volume:** the highest-volume contracts are called out from the latest cached snapshot, or from a live query if one is run.  This allows the user to quickly see which contracts saw the largest volume on that given query along with the premium paid ($).

<p align="center">
  <img src="docs/screenshots/home_breakdown_3.png" alt="Top volume callouts">
</p>


- **Hover for information:** You can hover the mouse cursor over any of the squares (contracts) to gain information regarding open interest, premium, and volume seen that day:

<p align="center">
  <img src="docs/screenshots/home_breakdown_5.png" alt="contract information">
</p>


- **Contract history:** The user can then manually click on any of the contract squares across the chain to then access a pop-up window which shows that contract's year-to-date volume next to the stock's 1-year price.  This is how the user can diagnose when the majority of the open interest was established and if it was very recently, or at an earlier time.  See the example below:

<p align="center">
  <img src="docs/screenshots/home_breakdown_4.png" alt="contract history">
</p>




---

---

## 'Nodes'
<sub><i>Strikes where call and put open-interest premium stack up together under the same expiration date.</i></sub>

- Call and put OI premium at the same (or nearly the same) strike, ranked by size, tightness and share of chain, with a lean toward calls or puts.
- The price of a stock tends to gravitate towards these areas during markup and markdown phases.

<p align="center">
  <img src="docs/screenshots/nodes.png" width="850" alt="Nodes">
</p>

---

---

## 'Unusual Volume'
<sub><i>Contracts trading far above their open interest, with a chain preview on click.</i></sub>

- **By Premium:** one row per contract, ranked by premium spent. The volume cell is shaded by how unusual it is, from 10x to 40x+.
- **Relative to Chain:** unusual premium rolled up per ticker and side, measured against the premium already open on that side of the whole chain. $3M of calls on a $600K call chain ranks above a bigger print on a chain that dwarfs it.

<p align="center">
  <img src="docs/screenshots/unusual.png" width="850" alt="Unusual Volume">
</p>


## How it works

```
tickers.json ──► query_options.py ──► upsert_options.py ──► options_YYYYMMDD_HHMMSS.db ──► app.py (Dash)
                 (yfinance pull,       (SQLAlchemy upsert)    (latest 2 snapshots kept)
                  scoring, diffs)
```

- **`query_options.py`** walks every ticker in `tickers.json`. For each expiration it records the top open-interest contracts, unusual volume (vol/OI tiers from 4x to 60x+), whole-chain premium and a snapshot-to-snapshot OI diff.
- **`upsert_options.py`** writes those rows to SQLite (Postgres also works via `DB_URL`).
- **The app** always reads the newest `options_*.db`.

## Setup

```bash
git clone https://github.com/NickRoccuzzo/option_project_x.git
cd option_project_x
python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
```

## Run

From the repository root:

```bash
# 1. Pull a fresh snapshot (writes options_YYYYMMDD_HHMMSS.db)
python -m option_project_x.query_options

# 2. Start the app at http://127.0.0.1:8050
python -m option_project_x.app
```

Run both from the same folder: the app looks for the newest `options_*.db` in the current directory.

## Customizing the look

Every font and color lives in [`option_project_x/themes/app_theme.py`](option_project_x/themes/app_theme.py):

- **`Fonts`:** font families and one named size per kind of text (`CONTROL`, `CHART_TICKER`, `CALLOUT` and so on).
- **`ThemeColors`:** chart, table and UI colors.
- **`CSS_VARS`:** the values the stylesheets in `assets/` use, injected as CSS custom properties.

Change a value there and it applies everywhere.

## Project layout

```
option_project_x/
├── app.py                  # Dash entry point, nav, CSS variables
├── query_options.py        # snapshot ingest (yfinance)
├── upsert_options.py       # database tables + upserts
├── tickers.json            # sector / industry / ticker universe
├── pages/                  # Home, Unusual Volume, Nodes
├── scripts/                # chart builders, live queries, DB helpers
├── themes/app_theme.py     # fonts, colors, table styles
└── assets/                 # CSS + keyboard navigation (Shift+Arrow between pages)
```

## Notes

- Data comes from Yahoo Finance via [yfinance](https://ranaroussi.github.io/yfinance/), so it's delayed and best-effort. This is a research tool, not trading advice.
- `scripts/ohlcv_helper.py` is an optional price-chart add-on. It reads a separate `OHLCV.db`, located with the `OHLCV_DB_PATH` environment variable.
