# option_project_x

A Dash app for reading the options market at a glance. It snapshots option chains
from Yahoo Finance into SQLite, then turns them into interactive views: where open
interest and premium are concentrated, which contracts are trading far above
normal, and which strikes are drawing paired call/put positioning.

![Home](docs/screenshots/home.png)

## Pages

### Home: option chain viewer
Search one or more tickers (`NVDA, MU AAPL`) to see each chain across every expiration:
- The top-2 open-interest strikes per side, sized by OI or by $ premium (toggle).  This provides the user with a total of 4 contracts per expiration date:
  ![Home](docs/screenshots/home_breakdown_1.png)
  
- The largest-premium call is highlighted gold and the largest-premium put purple to instantly draw attention to where the largest amount of money is focused on the option chain:
  ![Home](docs/screenshots/home_breakdown_2.png)
  
- The top-volume contracts are called out based on the cached SQLite DB results from the most recent query, or, if a live query is run, these may be subject to change:
  ![Home](docs/screenshots/home_breakdown_3.png)

  
- Click any contract square to see its year-to-date volume history next to the stock's 1-year price.
- Tickers that aren't in the snapshot can be queried live by selecting the 'Live Query' checkbox:



### Unusual Volume
Contracts trading far above their open interest, with a chain preview on click.
- **By Premium:** one row per contract, ranked by premium spent. The volume cell is shaded by how unusual it is, from 10x to 40x+.
- **Relative to Chain:** unusual premium rolled up per ticker and side, measured against the premium already open on that side of the whole chain. $3M of calls on a $600K call chain ranks above a bigger print on a chain that dwarfs it.

![Unusual Volume](docs/screenshots/unusual.png)

### Nodes
Strike "nodes": call and put open-interest premium stacked at the same (or nearly the same) strike, ranked by size, tightness and share of chain, with a lean toward calls or puts.

![Nodes](docs/screenshots/nodes.png)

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
