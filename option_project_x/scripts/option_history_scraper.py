import re
from datetime import datetime

import pandas as pd
import yfinance as yf
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from option_project_x.themes.app_theme import ThemeColors


def build_yahoo_history_url(contract_symbol: str) -> str:
    """Reference URL for the Yahoo Finance history page (used for display/linking only)."""
    contract_symbol = (contract_symbol or "").strip().upper()
    return f"https://finance.yahoo.com/quote/{contract_symbol}/history/"


def extract_underlying_ticker(contract_symbol: str):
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


def _normalize_yf_df(hist: pd.DataFrame) -> pd.DataFrame:
    """
    Shared clean-up applied to both yf.download() and Ticker.history() output:
      - reset index so Date becomes a regular column
      - flatten MultiIndex columns produced by newer yfinance versions
      - strip timezone from Date, normalize to midnight
      - ensure Adj Close exists
      - coerce all numeric columns
    """
    hist = hist.copy().reset_index()

    # yfinance >= 0.2.51 returns a MultiIndex (field, ticker) for downloads.
    # Flatten to plain column names when that happens.
    if isinstance(hist.columns, pd.MultiIndex):
        hist.columns = hist.columns.get_level_values(0)

    # The date column may be called 'Date', 'Datetime', or 'index'
    for candidate in ("Date", "Datetime", "index"):
        if candidate in hist.columns:
            hist = hist.rename(columns={candidate: "Date"})
            break

    hist["Date"] = pd.to_datetime(hist["Date"], errors="coerce")
    if getattr(hist["Date"].dt, "tz", None) is not None:
        hist["Date"] = hist["Date"].dt.tz_localize(None)
    hist["Date"] = hist["Date"].dt.normalize()

    # Adj Close may be absent for derivative symbols — fall back to Close
    if "Adj Close" not in hist.columns:
        hist["Adj Close"] = hist.get("Close")

    for col in ["Open", "High", "Low", "Close", "Adj Close", "Volume"]:
        if col in hist.columns:
            hist[col] = pd.to_numeric(hist[col], errors="coerce")

    keep = [c for c in ["Date", "Open", "High", "Low", "Close", "Adj Close", "Volume"]
            if c in hist.columns]
    return (
        hist[keep]
        .dropna(subset=["Date"])
        .sort_values("Date")
        .reset_index(drop=True)
    )


def scrape_option_history_table(contract_symbol: str) -> dict:
    """
    Fetch Yahoo Finance option contract price history using yfinance.

    yfinance calls the same Yahoo chart API (query2.finance.yahoo.com/v8/finance/chart)
    that the browser-based history page uses, so no Playwright, no headless Chromium,
    and no administrator privileges are required.

    Primary:  yf.download()       — goes straight to the chart API; period='max'
                                    returns the full available history.
    Fallback: Ticker.history()    — older yfinance interface; used if download()
                                    returns empty.
    """
    contract_symbol = (contract_symbol or "").strip().upper()
    url = build_yahoo_history_url(contract_symbol)

    df = pd.DataFrame()
    last_error = None

    # ── Primary: yf.download ─────────────────────────────────────────────────
    # Preferred because it skips the .info / timezone-detection round-trip that
    # Ticker.history() makes first, which can fail for option contract symbols.
    try:
        raw = yf.download(
            contract_symbol,
            period="max",
            interval="1d",
            auto_adjust=False,
            progress=False,
        )
        if raw is not None and not raw.empty:
            df = _normalize_yf_df(raw)
    except Exception as exc:
        last_error = str(exc)

    # ── Fallback: Ticker.history ──────────────────────────────────────────────
    if df.empty:
        try:
            raw = yf.Ticker(contract_symbol).history(
                period="max",
                interval="1d",
                auto_adjust=False,
            )
            if raw is not None and not raw.empty:
                df = _normalize_yf_df(raw)
        except Exception as exc:
            last_error = str(exc)

    if df.empty:
        return {
            "contract_symbol": contract_symbol,
            "history_url": url,
            "history_df": pd.DataFrame(),
            "error": f"No historical data returned by yfinance. Last error: {last_error}",
        }

    return {
        "contract_symbol": contract_symbol,
        "history_url": url,
        "history_df": df,
        "error": None,
    }


def filter_ytd(df: pd.DataFrame) -> pd.DataFrame:
    """Keep only rows from the current calendar year."""
    if df is None or df.empty:
        return pd.DataFrame()
    year_start = pd.Timestamp(datetime.now().year, 1, 1)
    return df[df["Date"] >= year_start].copy().reset_index(drop=True)


def get_top_volume_dates(df: pd.DataFrame, top_n: int = 5) -> list[dict]:
    """Return top N volume dates from an option history dataframe."""
    if df is None or df.empty:
        return []
    work = df.dropna(subset=["Volume"]).copy()
    if work.empty:
        return []
    top_df = work.sort_values("Volume", ascending=False).head(top_n)
    return [
        {
            "date":   row["Date"].strftime("%Y-%m-%d"),
            "volume": int(row["Volume"]),
            "close":  float(row["Close"]) if pd.notna(row["Close"]) else None,
            "open":   float(row["Open"])  if pd.notna(row["Open"])  else None,
            "high":   float(row["High"])  if pd.notna(row["High"])  else None,
            "low":    float(row["Low"])   if pd.notna(row["Low"])   else None,
        }
        for _, row in top_df.iterrows()
    ]


def fetch_underlying_1y_history(ticker: str) -> pd.DataFrame:
    """Fetch underlying stock 1-year daily price history using yfinance."""
    if not ticker:
        return pd.DataFrame()
    try:
        hist = yf.Ticker(ticker).history(period="1y", interval="1d", auto_adjust=False)
    except Exception:
        return pd.DataFrame()
    if hist is None or hist.empty:
        return pd.DataFrame()
    return _normalize_yf_df(hist)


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
      - option volume bars in neutral grey
      - markers on top 5 YTD option-volume dates
    """
    if option_ytd_df is None or option_ytd_df.empty:
        return None

    fig = make_subplots(specs=[[{"secondary_y": True}]])

    # ── Underlying stock close line ───────────────────────────────────────────
    if stock_1y_df is not None and not stock_1y_df.empty:
        fig.add_trace(
            go.Scatter(
                x=stock_1y_df["Date"],
                y=stock_1y_df["Close"],
                mode="lines",
                name="Underlying Close",
                line=dict(color=ThemeColors.HISTORY_PRICE_LINE, width=2.2),
                fill="tozeroy",
                fillcolor=ThemeColors.HISTORY_PRICE_FILL,
                hovertemplate="Date: %{x|%Y-%m-%d}<br>Close: %{y:.2f}<extra></extra>",
            ),
            secondary_y=False,
        )

    # ── Option volume bars ────────────────────────────────────────────────────
    bar_df = option_ytd_df.copy()
    bar_df["Date"] = pd.to_datetime(bar_df["Date"], errors="coerce")
    if getattr(bar_df["Date"].dt, "tz", None) is not None:
        bar_df["Date"] = bar_df["Date"].dt.tz_localize(None)
    bar_df["Date"] = bar_df["Date"].dt.normalize()

    fig.add_trace(
        go.Bar(
            x=bar_df["Date"],
            y=bar_df["Volume"],
            name="Option Volume",
            marker=dict(color=ThemeColors.HISTORY_VOLUME_BAR),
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

    # ── Top-volume date markers on the stock line ─────────────────────────────
    if top_volume_dates_ytd:
        top_df = pd.DataFrame(top_volume_dates_ytd)
        top_df["date"] = pd.to_datetime(top_df["date"], errors="coerce")

        top_stock_close = {}
        if stock_1y_df is not None and not stock_1y_df.empty:
            for _, row in stock_1y_df.iterrows():
                top_stock_close[pd.Timestamp(row["Date"]).normalize()] = row["Close"]

        marker_y, marker_text = [], []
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
                    marker=dict(size=10, symbol="circle", color=ThemeColors.HISTORY_TOP_MARKER),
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
        range=[0, max_vol * 1.99] if max_vol > 0 else None,
    )

    return fig


def get_option_history_ytd_payload(contract_symbol: str, top_n: int = 5) -> dict:
    """
    End-to-end helper for the modal:
      - fetch full option history via yfinance (period='max')
      - filter to YTD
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
            "contract_symbol":      contract_symbol,
            "underlying_ticker":    underlying_ticker,
            "history_url":          scraped.get("history_url"),
            "top_volume_dates_ytd": [],
            "figure":               None,
            "error":                scraped["error"],
        }

    history_df = scraped["history_df"]
    ytd_df = filter_ytd(history_df)

    if ytd_df.empty:
        return {
            "contract_symbol":      contract_symbol,
            "underlying_ticker":    underlying_ticker,
            "history_url":          scraped.get("history_url"),
            "top_volume_dates_ytd": [],
            "figure":               None,
            "error":                "No YTD historical data found for this contract.",
        }

    top_volume_dates_ytd = get_top_volume_dates(ytd_df, top_n=top_n)
    stock_1y_df = (
        fetch_underlying_1y_history(underlying_ticker)
        if underlying_ticker
        else pd.DataFrame()
    )

    fig = build_option_volume_1y_figure(
        contract_symbol=contract_symbol,
        option_ytd_df=ytd_df,
        stock_1y_df=stock_1y_df,
        top_volume_dates_ytd=top_volume_dates_ytd,
    )

    return {
        "contract_symbol":      contract_symbol,
        "underlying_ticker":    underlying_ticker,
        "history_url":          scraped.get("history_url"),
        "top_volume_dates_ytd": top_volume_dates_ytd,
        "figure":               fig,
        "error":                None,
    }