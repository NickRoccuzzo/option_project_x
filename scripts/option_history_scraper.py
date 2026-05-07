import re
from datetime import datetime

import pandas as pd
import yfinance as yf
import plotly.graph_objects as go
from plotly.subplots import make_subplots
from playwright.sync_api import sync_playwright


def build_yahoo_history_url(contract_symbol: str) -> str:
    """Plain history URL — no period params — so Yahoo serves the full
    available history.  Date filtering is handled in Python by filter_ytd()."""
    contract_symbol = (contract_symbol or "").strip().upper()
    return f"https://finance.yahoo.com/quote/{contract_symbol}/history/"


def _parse_yahoo_chart_json(payload: dict) -> pd.DataFrame:
    """
    Convert a Yahoo Finance chart API JSON payload into a normalised OHLCV
    DataFrame.  Yahoo returns this from query1/query2.finance.yahoo.com when
    the history page loads.

    Expected shape:
        payload["chart"]["result"][0]
            .timestamp          – list of Unix seconds
            .indicators.quote[0]  – {open, high, low, close, volume}
            .indicators.adjclose[0].adjclose
    """
    try:
        result    = payload["chart"]["result"][0]
        timestamps = result.get("timestamp", [])
        if not timestamps:
            return pd.DataFrame()

        quote    = result["indicators"]["quote"][0]
        adjclose = (
            result["indicators"]
            .get("adjclose", [{}])[0]
            .get("adjclose", [None] * len(timestamps))
        )

        df = pd.DataFrame({
            "Date":      pd.to_datetime(timestamps, unit="s"),
            "Open":      quote.get("open",   []),
            "High":      quote.get("high",   []),
            "Low":       quote.get("low",    []),
            "Close":     quote.get("close",  []),
            "Adj Close": adjclose,
            "Volume":    quote.get("volume", []),
        })

        df["Date"] = df["Date"].dt.tz_localize(None).dt.normalize()
        for col in ["Open", "High", "Low", "Close", "Adj Close", "Volume"]:
            df[col] = pd.to_numeric(df[col], errors="coerce")

        return df.dropna(subset=["Date"]).sort_values("Date").reset_index(drop=True)

    except (KeyError, IndexError, TypeError):
        return pd.DataFrame()


def scrape_option_history_table(contract_symbol: str) -> dict:
    """
    Fetch Yahoo Finance option history for a given contract symbol.

    Strategy (primary): intercept the XHR that Yahoo's history page fires to
    query1/query2.finance.yahoo.com/…/chart/<SYMBOL>.  That JSON contains the
    complete OHLCV series regardless of how many rows the DOM renders, so we
    never have to fight partial/lazy rendering again.

    Strategy (fallback): if the API response isn't captured (e.g. the request
    shape changes), fall back to reading the visible DOM table rows.
    """
    contract_symbol = (contract_symbol or "").strip().upper()
    url = build_yahoo_history_url(contract_symbol)

    captured: list[dict] = []   # API JSON payloads caught by the response hook

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            # Realistic UA so Yahoo doesn't serve a degraded experience to
            # headless Chromium (which is the root cause of the MTD-only issue).
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
            viewport={"width": 1280, "height": 900},
        )
        page = context.new_page()

        # ── PRIMARY: intercept Yahoo's chart API XHR ────────────────────────
        def on_response(response):
            r = response.url
            # Match query1 or query2, chart endpoint, for our symbol
            if (
                ("query1.finance.yahoo.com" in r or "query2.finance.yahoo.com" in r)
                and "chart" in r
                and contract_symbol in r.upper()
            ):
                try:
                    captured.append(response.json())
                except Exception:
                    pass

        page.on("response", on_response)

        page.goto(url, wait_until="networkidle", timeout=30_000)

        try:
            page.get_by_role("button", name="Accept all").click(timeout=3000)
            page.wait_for_timeout(800)
        except Exception:
            pass

        page.wait_for_timeout(1_500)   # let any trailing XHRs settle

        # ── Try to build DataFrame from intercepted payload ─────────────────
        df = pd.DataFrame()
        for payload in captured:
            df = _parse_yahoo_chart_json(payload)
            if not df.empty:
                break

        # ── FALLBACK: DOM table scraping ────────────────────────────────────
        if df.empty:
            rows = page.locator("table tbody tr")
            data = []
            for i in range(rows.count()):
                cols = rows.nth(i).locator("td")
                vals = [cols.nth(j).inner_text().strip() for j in range(cols.count())]
                if len(vals) == 7:
                    data.append(vals)

            if data:
                df = pd.DataFrame(
                    data,
                    columns=["Date", "Open", "High", "Low", "Close", "Adj Close", "Volume"]
                )
                df["Date"] = pd.to_datetime(df["Date"], errors="coerce")
                for col in ["Open", "High", "Low", "Close", "Adj Close"]:
                    df[col] = pd.to_numeric(
                        df[col].astype(str).str.replace(",", "", regex=False),
                        errors="coerce"
                    )
                df["Volume"] = pd.to_numeric(
                    df["Volume"].astype(str).str.replace(",", "", regex=False),
                    errors="coerce"
                )
                df = df.dropna(subset=["Date"]).sort_values("Date").reset_index(drop=True)

        browser.close()

    if df.empty:
        return {
            "contract_symbol": contract_symbol,
            "history_url": url,
            "history_df": pd.DataFrame(),
            "error": "No historical data found (API interception and DOM fallback both empty)."
        }

    return {
        "contract_symbol": contract_symbol,
        "history_url": url,
        "history_df": df,
        "error": None
    }
    """
    Extract underlying ticker from OCC/Yahoo-style contract symbol.
    Examples:
      MSFT261218C00525000 -> MSFT
      AA260327C00048500   -> AA
      V260327C00300000    -> V
    """
    contract_symbol = (contract_symbol or "").strip().upper()
    m = re.match(r"^([A-Z]+)\d{6}[CP]\d{8}$", contract_symbol)
    if not m:
        return None
    return m.group(1)


def scrape_option_history_table(contract_symbol: str) -> dict:
    """
    Scrape Yahoo option historical table for a given contract symbol.
    Returns raw historical dataframe plus URL/error metadata.
    """
    contract_symbol = (contract_symbol or "").strip().upper()
    url = build_yahoo_history_url(contract_symbol)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        # networkidle waits until all XHRs triggered by the page have settled,
        # ensuring the history table is fully populated before we read it.
        # domcontentloaded fired too early — the table data arrives via a
        # subsequent API call that a stateless headless session defaults to
        # the last ~30 days for (hence only MTD rows were being captured).
        page.goto(url, wait_until="networkidle", timeout=30_000)

        try:
            page.get_by_role("button", name="Accept all").click(timeout=3000)
            page.wait_for_timeout(800)
        except Exception:
            pass

        # Belt-and-suspenders: wait until at least one table row is in the
        # DOM, then give React a moment to finish rendering the rest.
        try:
            page.wait_for_selector("table tbody tr", timeout=15_000)
        except Exception:
            pass
        page.wait_for_timeout(1_500)

        rows = page.locator("table tbody tr")
        data = []

        for i in range(rows.count()):
            cols = rows.nth(i).locator("td")
            vals = [cols.nth(j).inner_text().strip() for j in range(cols.count())]

            # Historical price rows should have 7 columns
            if len(vals) == 7:
                data.append(vals)

        browser.close()

    if not data:
        return {
            "contract_symbol": contract_symbol,
            "history_url": url,
            "history_df": pd.DataFrame(),
            "error": "No historical table data found."
        }

    df = pd.DataFrame(
        data,
        columns=["Date", "Open", "High", "Low", "Close", "Adj Close", "Volume"]
    )

    df["Date"] = pd.to_datetime(df["Date"], errors="coerce")

    for col in ["Open", "High", "Low", "Close", "Adj Close"]:
        df[col] = pd.to_numeric(
            df[col].astype(str).str.replace(",", "", regex=False),
            errors="coerce"
        )

    df["Volume"] = pd.to_numeric(
        df["Volume"].astype(str).str.replace(",", "", regex=False),
        errors="coerce"
    )

    df = df.dropna(subset=["Date"]).sort_values("Date").reset_index(drop=True)

    return {
        "contract_symbol": contract_symbol,
        "history_url": url,
        "history_df": df,
        "error": None
    }


def filter_ytd(df: pd.DataFrame) -> pd.DataFrame:
    """
    Keep only rows from the current calendar year.
    """
    if df is None or df.empty:
        return pd.DataFrame()

    year_start = pd.Timestamp(datetime.now().year, 1, 1)
    return df[df["Date"] >= year_start].copy().reset_index(drop=True)


def get_top_volume_dates(df: pd.DataFrame, top_n: int = 5) -> list[dict]:
    """
    Return top N volume dates from an option history dataframe.
    """
    if df is None or df.empty:
        return []

    work = df.dropna(subset=["Volume"]).copy()
    if work.empty:
        return []

    top_df = work.sort_values("Volume", ascending=False).head(top_n)

    return [
        {
            "date": row["Date"].strftime("%Y-%m-%d"),
            "volume": int(row["Volume"]),
            "close": float(row["Close"]) if pd.notna(row["Close"]) else None,
            "open": float(row["Open"]) if pd.notna(row["Open"]) else None,
            "high": float(row["High"]) if pd.notna(row["High"]) else None,
            "low": float(row["Low"]) if pd.notna(row["Low"]) else None,
        }
        for _, row in top_df.iterrows()
    ]


def fetch_underlying_1y_history(ticker: str) -> pd.DataFrame:
    """
    Fetch underlying stock 1-year daily price history using yfinance.
    """
    if not ticker:
        return pd.DataFrame()

    try:
        hist = yf.Ticker(ticker).history(period="1y", interval="1d", auto_adjust=False)
    except Exception:
        return pd.DataFrame()

    if hist is None or hist.empty:
        return pd.DataFrame()

    hist = hist.reset_index()

    date_col = "Date" if "Date" in hist.columns else "Datetime"
    hist = hist.rename(columns={date_col: "Date"})
    hist["Date"] = pd.to_datetime(hist["Date"], errors="coerce")

    if getattr(hist["Date"].dt, "tz", None) is not None:
        hist["Date"] = hist["Date"].dt.tz_localize(None)

    hist["Date"] = hist["Date"].dt.normalize()

    for col in ["Open", "High", "Low", "Close", "Volume"]:
        if col in hist.columns:
            hist[col] = pd.to_numeric(hist[col], errors="coerce")

    return hist.sort_values("Date").reset_index(drop=True)


def build_option_volume_1y_figure(
    contract_symbol: str,
    option_ytd_df: pd.DataFrame,
    stock_1y_df: pd.DataFrame,
    top_volume_dates_ytd: list[dict],
) -> go.Figure | None:
    """
    Build a mini chart:
      - 1Y underlying stock close on y-axis 1
      - YTD option contract volume on y-axis 2
      - option volume bars shown in neutral grey
      - highlights top 5 YTD option-volume dates
    """
    if option_ytd_df is None or option_ytd_df.empty:
        return None

    fig = make_subplots(specs=[[{"secondary_y": True}]])

    # Stock close line + soft filled area
    if stock_1y_df is not None and not stock_1y_df.empty:
        fig.add_trace(
            go.Scatter(
                x=stock_1y_df["Date"],
                y=stock_1y_df["Close"],
                mode="lines",
                name="Underlying Close",
                line=dict(color="rgba(92, 107, 255, 0.95)", width=2.2),
                fill="tozeroy",
                fillcolor="rgba(92, 107, 255, 0.20)",
                hovertemplate=(
                    "Date: %{x|%Y-%m-%d}<br>"
                    "Close: %{y:.2f}<extra></extra>"
                ),
            ),
            secondary_y=False,
        )

    # Option volume bars in neutral grey
    bar_df = option_ytd_df.copy()
    bar_df["Date"] = pd.to_datetime(bar_df["Date"], errors="coerce")

    if getattr(bar_df["Date"].dt, "tz", None) is not None:
        bar_df["Date"] = bar_df["Date"].dt.tz_localize(None)

    bar_df["Date"] = bar_df["Date"].dt.normalize()

    neutral_bar_color = "rgba(150, 150, 150, 0.70)"

    fig.add_trace(
        go.Bar(
            x=bar_df["Date"],
            y=bar_df["Volume"],
            name="Option Volume",
            marker=dict(color=neutral_bar_color),
            opacity=0.9,
            hovertemplate=(
                "Date: %{x|%Y-%m-%d}<br>"
                "Option Volume: %{y:,}<br>"
                "Open: %{customdata[0]:.4f}<br>"
                "High: %{customdata[1]:.4f}<br>"
                "Low: %{customdata[2]:.4f}<br>"
                "Close: %{customdata[3]:.4f}<extra></extra>"
            ),
            customdata=bar_df[["Open", "High", "Low", "Close"]].to_numpy(),
        ),
        secondary_y=True,
    )

    # Highlight top 5 YTD volume spikes on the stock line
    if top_volume_dates_ytd:
        top_df = pd.DataFrame(top_volume_dates_ytd)
        top_df["date"] = pd.to_datetime(top_df["date"], errors="coerce")

        top_stock_close = {}
        if stock_1y_df is not None and not stock_1y_df.empty:
            for _, row in stock_1y_df.iterrows():
                top_stock_close[pd.Timestamp(row["Date"]).normalize()] = row["Close"]

        marker_y = []
        marker_text = []
        for _, row in top_df.iterrows():
            d = pd.Timestamp(row["date"]).normalize()
            y = top_stock_close.get(d)
            marker_y.append(y if pd.notna(y) else None)
            marker_text.append(f"<br>{int(row['volume']):,}")

        if stock_1y_df is not None and not stock_1y_df.empty:
            fig.add_trace(
                go.Scatter(
                    x=top_df["date"],
                    y=marker_y,
                    mode="markers+text",
                    name="Top Volume Dates",
                    text=marker_text,
                    textposition="top center",
                    marker=dict(size=10, symbol="circle", color="rgba(0, 200, 170, 0.95)"),
                    hovertemplate=(
                        "Top YTD Volume Date<br>"
                        "Date: %{x|%Y-%m-%d}<extra></extra>"
                    ),
                ),
                secondary_y=False,
            )

    fig.update_layout(
        title=f"{contract_symbol} — YTD Option Volume vs 1Y Underlying Price",
        template="plotly_dark",
        hovermode="x unified",
        margin=dict(l=40, r=40, t=55, b=35),
        height=420,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        bargap=0.15,
    )

    fig.update_xaxes(title_text="Date")
    fig.update_yaxes(title_text="Underlying Price", secondary_y=False)

    max_vol = float(bar_df["Volume"].max()) if not bar_df.empty else 0
    fig.update_yaxes(
        title_text="Option Volume",
        secondary_y=True,
        range=[0, max_vol * 1.99] if max_vol > 0 else None
    )

    return fig


def get_option_history_ytd_payload(contract_symbol: str, top_n: int = 5) -> dict:
    """
    End-to-end helper for the modal:
      - scrape option history
      - filter YTD
      - compute top N volume dates YTD
      - fetch underlying 1Y price history
      - build mini figure

    Returns a dict ready for viewer.py modal rendering.
    """
    contract_symbol = (contract_symbol or "").strip().upper()
    underlying_ticker = extract_underlying_ticker(contract_symbol)
    scraped = scrape_option_history_table(contract_symbol)

    if scraped.get("error"):
        return {
            "contract_symbol": contract_symbol,
            "underlying_ticker": underlying_ticker,
            "history_url": scraped.get("history_url"),
            "top_volume_dates_ytd": [],
            "figure": None,
            "error": scraped["error"],
        }

    history_df = scraped["history_df"]
    ytd_df = filter_ytd(history_df)

    if ytd_df.empty:
        return {
            "contract_symbol": contract_symbol,
            "underlying_ticker": underlying_ticker,
            "history_url": scraped.get("history_url"),
            "top_volume_dates_ytd": [],
            "figure": None,
            "error": "No YTD historical data found for this contract.",
        }

    top_volume_dates_ytd = get_top_volume_dates(ytd_df, top_n=top_n)
    stock_1y_df = fetch_underlying_1y_history(underlying_ticker) if underlying_ticker else pd.DataFrame()

    fig = build_option_volume_1y_figure(
        contract_symbol=contract_symbol,
        option_ytd_df=ytd_df,
        stock_1y_df=stock_1y_df,
        top_volume_dates_ytd=top_volume_dates_ytd,
    )

    return {
        "contract_symbol": contract_symbol,
        "underlying_ticker": underlying_ticker,
        "history_url": scraped.get("history_url"),
        "top_volume_dates_ytd": top_volume_dates_ytd,
        "figure": fig,
        "error": None,
    }