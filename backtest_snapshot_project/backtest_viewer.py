"""
backtest_dashboard.py
─────────────────────
Simple Dash dashboard for visualizing backtest_results.db.

MVP goals:
  - Keep everything in one clear file.
  - Read directly from backtest_results.db.
  - Reuse the same metrics from analyze_backtest_results.py.
  - Focus on signal performance, sectors, tickers, and strength buckets.

Run:
  python backtest_dashboard.py
"""

import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.express as px
from dash import Dash, Input, Output, dash_table, dcc, html


# ── ROOT CONFIG ──────────────────────────────────────────────────────────────

DB_PATH = Path(__file__).parent / "backtest_results.db"

MIN_N_DEFAULT = 100
MIN_N_TICKERS = 25
MIN_UNIQUE_SIGNAL_DATES = 2

SAMPLE_LABEL_THRESHOLDS = {
    "Reliable": 1000,
    "Developing": 100,
    "Too Small": 0,
}

VALID_HORIZONS = ["1d", "3d", "5d", "10d", "30d", "at_expiry"]

PAGE_SIZE = 20


# ── DATA LOADING ─────────────────────────────────────────────────────────────

def load_joined_outcomes() -> pd.DataFrame:
    if not DB_PATH.exists():
        raise FileNotFoundError(f"Could not find database: {DB_PATH}")

    conn = sqlite3.connect(str(DB_PATH))

    sql = """
        SELECT
            s.id AS signal_id,
            s.snapshot_filename,
            s.signal_date,
            s.ticker,
            s.sector,
            s.industry,
            s.signal_type,
            s.signal_direction,
            s.signal_strength,
            s.days_to_expiry,
            s.strike_distance_pct,
            s.oi_concentration_ratio,
            s.total_premium,
            o.horizon,
            o.price_return_pct,
            o.direction_correct
        FROM outcomes o
        JOIN signals s ON s.id = o.signal_id
        WHERE o.direction_correct IS NOT NULL
          AND o.price_return_pct IS NOT NULL
          AND s.signal_direction IN ('BULLISH', 'BEARISH')
    """

    df = pd.read_sql_query(sql, conn)
    conn.close()

    if df.empty:
        return df

    df["signed_edge_pct"] = np.where(
        df["signal_direction"] == "BULLISH",
        df["price_return_pct"],
        -df["price_return_pct"],
    )

    df["abs_return_pct"] = df["price_return_pct"].abs()

    df["signal_date"] = pd.to_datetime(df["signal_date"], errors="coerce")

    return df


DATA = load_joined_outcomes()


# ── METRIC HELPERS ───────────────────────────────────────────────────────────

def sample_label(n: int) -> str:
    if n >= SAMPLE_LABEL_THRESHOLDS["Reliable"]:
        return "Reliable"
    if n >= SAMPLE_LABEL_THRESHOLDS["Developing"]:
        return "Developing"
    return "Too Small"


def add_quality_columns(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df

    df = df.copy()

    df["n"] = pd.to_numeric(df["n"], errors="coerce").fillna(0)

    df["accuracy_multiplier"] = df["accuracy_pct"] / 50.0
    df["sample_weight"] = df["n"].apply(lambda x: np.log10(x) if x > 0 else 0)

    df["edge_quality_score"] = (
        df["avg_signed_edge_pct"]
        * df["sample_weight"]
        * df["accuracy_multiplier"]
    ).round(4)

    df["sample_label"] = df["n"].apply(lambda x: sample_label(int(x)))

    return df


def aggregate_performance(
    df: pd.DataFrame,
    group_cols: list[str],
    min_n: int,
) -> pd.DataFrame:
    if df.empty:
        return pd.DataFrame()

    grouped = (
        df.groupby(group_cols, dropna=False)
        .agg(
            n=("signal_id", "count"),
            unique_signal_dates=("signal_date", "nunique"),
            accuracy_pct=("direction_correct", lambda x: round(x.mean() * 100, 2)),
            avg_raw_return_pct=("price_return_pct", "mean"),
            avg_signed_edge_pct=("signed_edge_pct", "mean"),
            median_signed_edge_pct=("signed_edge_pct", "median"),
            avg_abs_return_pct=("abs_return_pct", "mean"),
        )
        .reset_index()
    )

    grouped = grouped[grouped["n"] >= min_n]

    for col in [
        "avg_raw_return_pct",
        "avg_signed_edge_pct",
        "median_signed_edge_pct",
        "avg_abs_return_pct",
    ]:
        grouped[col] = grouped[col].round(4)

    grouped = add_quality_columns(grouped)

    grouped = grouped.drop(
        columns=["accuracy_multiplier", "sample_weight"],
        errors="ignore",
    )

    return grouped


def apply_filters(
    df: pd.DataFrame,
    horizons: list[str] | None,
    signal_types: list[str] | None,
    directions: list[str] | None,
    sectors: list[str] | None,
) -> pd.DataFrame:
    filtered = df.copy()

    if horizons:
        filtered = filtered[filtered["horizon"].isin(horizons)]

    if signal_types:
        filtered = filtered[filtered["signal_type"].isin(signal_types)]

    if directions:
        filtered = filtered[filtered["signal_direction"].isin(directions)]

    if sectors:
        filtered = filtered[filtered["sector"].isin(sectors)]

    return filtered


def filter_sample_labels(df: pd.DataFrame, labels: list[str] | None) -> pd.DataFrame:
    if df.empty or not labels:
        return df

    return df[df["sample_label"].isin(labels)]


def sort_horizon(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty or "horizon" not in df.columns:
        return df

    order = {h: i for i, h in enumerate(VALID_HORIZONS)}
    df = df.copy()
    df["horizon_sort"] = df["horizon"].map(order).fillna(99)
    df = df.sort_values("horizon_sort").drop(columns=["horizon_sort"])
    return df


# ── UI HELPERS ───────────────────────────────────────────────────────────────

def metric_card(title: str, value: str) -> html.Div:
    return html.Div(
        [
            html.Div(title, style={"fontSize": "13px", "color": "#888"}),
            html.Div(value, style={"fontSize": "26px", "fontWeight": "700"}),
        ],
        style={
            "padding": "16px",
            "border": "1px solid #333",
            "borderRadius": "12px",
            "backgroundColor": "#151515",
            "minWidth": "180px",
        },
    )


def make_table(df: pd.DataFrame, page_size: int = PAGE_SIZE) -> dash_table.DataTable:
    if df.empty:
        return dash_table.DataTable(
            data=[],
            columns=[],
            style_table={"overflowX": "auto"},
        )

    display_df = df.copy()

    preferred_cols = [
        "signal_type",
        "signal_direction",
        "horizon",
        "sector",
        "industry",
        "ticker",
        "n",
        "unique_signal_dates",
        "accuracy_pct",
        "avg_signed_edge_pct",
        "median_signed_edge_pct",
        "avg_abs_return_pct",
        "avg_raw_return_pct",
        "edge_quality_score",
        "sample_label",
    ]

    cols = [c for c in preferred_cols if c in display_df.columns]
    remaining = [c for c in display_df.columns if c not in cols]
    display_df = display_df[cols + remaining]

    return dash_table.DataTable(
        data=display_df.to_dict("records"),
        columns=[{"name": c, "id": c} for c in display_df.columns],
        page_size=page_size,
        sort_action="native",
        filter_action="native",
        style_table={"overflowX": "auto"},
        style_header={
            "backgroundColor": "#222",
            "color": "white",
            "fontWeight": "bold",
        },
        style_cell={
            "backgroundColor": "#111",
            "color": "#eee",
            "border": "1px solid #333",
            "padding": "8px",
            "fontSize": "13px",
            "textAlign": "left",
            "minWidth": "90px",
            "maxWidth": "220px",
            "whiteSpace": "normal",
        },
    )


def chart_template(fig):
    fig.update_layout(
        template="plotly_dark",
        paper_bgcolor="#0b0b0b",
        plot_bgcolor="#0b0b0b",
        margin=dict(l=40, r=30, t=60, b=40),
    )
    return fig


# ── OPTIONS ──────────────────────────────────────────────────────────────────

signal_type_options = sorted(DATA["signal_type"].dropna().unique()) if not DATA.empty else []
direction_options = sorted(DATA["signal_direction"].dropna().unique()) if not DATA.empty else []
sector_options = sorted(DATA["sector"].dropna().unique()) if not DATA.empty else []
horizon_options = [h for h in VALID_HORIZONS if h in DATA["horizon"].unique()] if not DATA.empty else []


# ── APP SETUP ────────────────────────────────────────────────────────────────

app = Dash(__name__)
app.title = "Backtest Dashboard"


app.layout = html.Div(
    [
        html.H1(
            "Options Backtest Dashboard",
            style={"marginBottom": "4px"},
        ),
        html.Div(
            "MVP dashboard for reviewing signal performance, signed edge, sectors, tickers, and strength buckets.",
            style={"color": "#aaa", "marginBottom": "20px"},
        ),

        html.Div(
            [
                html.Div(
                    [
                        html.Label("Horizons"),
                        dcc.Dropdown(
                            id="horizon-filter",
                            options=[{"label": h, "value": h} for h in horizon_options],
                            value=horizon_options,
                            multi=True,
                            style={"color": "#111"},
                        ),
                    ],
                    style={"minWidth": "220px", "flex": "1"},
                ),
                html.Div(
                    [
                        html.Label("Signal Types"),
                        dcc.Dropdown(
                            id="signal-type-filter",
                            options=[{"label": s, "value": s} for s in signal_type_options],
                            value=signal_type_options,
                            multi=True,
                            style={"color": "#111"},
                        ),
                    ],
                    style={"minWidth": "240px", "flex": "1"},
                ),
                html.Div(
                    [
                        html.Label("Directions"),
                        dcc.Dropdown(
                            id="direction-filter",
                            options=[{"label": d, "value": d} for d in direction_options],
                            value=direction_options,
                            multi=True,
                            style={"color": "#111"},
                        ),
                    ],
                    style={"minWidth": "200px", "flex": "1"},
                ),
                html.Div(
                    [
                        html.Label("Sectors"),
                        dcc.Dropdown(
                            id="sector-filter",
                            options=[{"label": s, "value": s} for s in sector_options],
                            value=[],
                            multi=True,
                            placeholder="All sectors",
                            style={"color": "#111"},
                        ),
                    ],
                    style={"minWidth": "260px", "flex": "1"},
                ),
                html.Div(
                    [
                        html.Label("Min N"),
                        dcc.Input(
                            id="min-n-filter",
                            type="number",
                            value=MIN_N_DEFAULT,
                            min=1,
                            step=1,
                            style={
                                "width": "100%",
                                "height": "36px",
                                "backgroundColor": "#111",
                                "color": "white",
                                "border": "1px solid #444",
                                "borderRadius": "6px",
                                "padding": "4px",
                            },
                        ),
                    ],
                    style={"width": "120px"},
                ),
                html.Div(
                    [
                        html.Label("Sample Labels"),
                        dcc.Dropdown(
                            id="sample-label-filter",
                            options=[
                                {"label": "Reliable", "value": "Reliable"},
                                {"label": "Developing", "value": "Developing"},
                                {"label": "Too Small", "value": "Too Small"},
                            ],
                            value=["Reliable", "Developing", "Too Small"],
                            multi=True,
                            style={"color": "#111"},
                        ),
                    ],
                    style={"minWidth": "220px", "flex": "1"},
                ),
            ],
            style={
                "display": "flex",
                "gap": "12px",
                "flexWrap": "wrap",
                "marginBottom": "20px",
                "padding": "16px",
                "border": "1px solid #333",
                "borderRadius": "12px",
                "backgroundColor": "#151515",
            },
        ),

        dcc.Tabs(
            id="tabs",
            value="overview",
            children=[
                dcc.Tab(label="Overview", value="overview"),
                dcc.Tab(label="Signal Performance", value="signal-performance"),
                dcc.Tab(label="Sector / Industry Edge", value="sector-industry"),
                dcc.Tab(label="Ticker Leaderboard", value="ticker-leaderboard"),
                dcc.Tab(label="Strength Buckets", value="strength-buckets"),
            ],
            style={"marginBottom": "16px"},
        ),

        html.Div(id="tab-content"),
    ],
    style={
        "backgroundColor": "#0b0b0b",
        "color": "#eee",
        "minHeight": "100vh",
        "padding": "24px",
        "fontFamily": "Arial, sans-serif",
    },
)


# ── TAB RENDERERS ────────────────────────────────────────────────────────────

def render_overview(df: pd.DataFrame, min_n: int, labels: list[str]) -> html.Div:
    perf = aggregate_performance(df, ["signal_type", "horizon"], min_n)
    perf = filter_sample_labels(perf, labels)

    if not perf.empty:
        best = perf.sort_values("edge_quality_score", ascending=False).iloc[0]
        best_group = f"{best['signal_type']} / {best['horizon']}"
        best_score = f"{best['edge_quality_score']:.2f}"
    else:
        best_group = "N/A"
        best_score = "N/A"

    cards = html.Div(
        [
            metric_card("Outcome Rows", f"{len(df):,}"),
            metric_card("Unique Signals", f"{df['signal_id'].nunique():,}"),
            metric_card("Unique Tickers", f"{df['ticker'].nunique():,}"),
            metric_card("Best Group", best_group),
            metric_card("Best Score", best_score),
        ],
        style={"display": "flex", "gap": "12px", "flexWrap": "wrap", "marginBottom": "20px"},
    )

    by_horizon = df.groupby("horizon").size().reset_index(name="rows")
    by_horizon = sort_horizon(by_horizon)

    fig_horizon = px.bar(
        by_horizon,
        x="horizon",
        y="rows",
        title="Outcome Rows by Horizon",
    )
    fig_horizon = chart_template(fig_horizon)

    by_type = df.groupby("signal_type").size().reset_index(name="rows")
    fig_type = px.bar(
        by_type,
        x="signal_type",
        y="rows",
        title="Outcome Rows by Signal Type",
    )
    fig_type = chart_template(fig_type)

    return html.Div(
        [
            cards,
            html.Div(
                [
                    dcc.Graph(figure=fig_horizon, style={"flex": "1"}),
                    dcc.Graph(figure=fig_type, style={"flex": "1"}),
                ],
                style={"display": "flex", "gap": "16px", "flexWrap": "wrap"},
            ),
            html.H3("Signal Type / Horizon Summary"),
            make_table(perf.sort_values("edge_quality_score", ascending=False), page_size=15),
        ]
    )


def render_signal_performance(df: pd.DataFrame, min_n: int, labels: list[str]) -> html.Div:
    perf = aggregate_performance(df, ["signal_type", "horizon"], min_n)
    perf = filter_sample_labels(perf, labels)

    if perf.empty:
        return html.Div("No rows match the selected filters.")

    heat_edge = perf.pivot_table(
        index="signal_type",
        columns="horizon",
        values="avg_signed_edge_pct",
        aggfunc="mean",
    )

    heat_accuracy = perf.pivot_table(
        index="signal_type",
        columns="horizon",
        values="accuracy_pct",
        aggfunc="mean",
    )

    fig_edge = px.imshow(
        heat_edge,
        text_auto=True,
        title="Average Signed Edge % by Signal Type and Horizon",
        aspect="auto",
    )
    fig_edge = chart_template(fig_edge)

    fig_accuracy = px.imshow(
        heat_accuracy,
        text_auto=True,
        title="Accuracy % by Signal Type and Horizon",
        aspect="auto",
    )
    fig_accuracy = chart_template(fig_accuracy)

    bar_df = perf.sort_values("edge_quality_score", ascending=False).head(20)

    fig_bar = px.bar(
        bar_df,
        x="edge_quality_score",
        y="signal_type",
        color="horizon",
        orientation="h",
        title="Top Signal Groups by Edge Quality Score",
        hover_data=[
            "n",
            "accuracy_pct",
            "avg_signed_edge_pct",
            "median_signed_edge_pct",
            "avg_abs_return_pct",
            "sample_label",
        ],
    )
    fig_bar = chart_template(fig_bar)

    return html.Div(
        [
            html.Div(
                [
                    dcc.Graph(figure=fig_edge, style={"flex": "1"}),
                    dcc.Graph(figure=fig_accuracy, style={"flex": "1"}),
                ],
                style={"display": "flex", "gap": "16px", "flexWrap": "wrap"},
            ),
            dcc.Graph(figure=fig_bar),
            html.H3("Signal Performance Table"),
            make_table(perf.sort_values("edge_quality_score", ascending=False), page_size=25),
        ]
    )


def render_sector_industry(df: pd.DataFrame, min_n: int, labels: list[str]) -> html.Div:
    sector_perf = aggregate_performance(
        df[df["sector"].notna()],
        ["sector", "signal_type", "horizon"],
        min_n,
    )
    sector_perf = filter_sample_labels(sector_perf, labels)

    industry_perf = aggregate_performance(
        df[df["industry"].notna()],
        ["sector", "industry", "signal_type", "horizon"],
        min_n,
    )
    industry_perf = filter_sample_labels(industry_perf, labels)

    if not sector_perf.empty:
        top_sector = sector_perf.sort_values("edge_quality_score", ascending=False).head(20)
        fig_sector = px.bar(
            top_sector,
            x="edge_quality_score",
            y="sector",
            color="horizon",
            orientation="h",
            title="Top Sector Groups by Edge Quality Score",
            hover_data=[
                "signal_type",
                "n",
                "accuracy_pct",
                "avg_signed_edge_pct",
                "median_signed_edge_pct",
                "avg_abs_return_pct",
                "sample_label",
            ],
        )
        fig_sector = chart_template(fig_sector)
    else:
        fig_sector = px.bar(title="No sector rows match filters")
        fig_sector = chart_template(fig_sector)

    return html.Div(
        [
            dcc.Graph(figure=fig_sector),
            html.H3("Sector Leaderboard"),
            make_table(sector_perf.sort_values("edge_quality_score", ascending=False), page_size=20),
            html.H3("Industry Leaderboard"),
            make_table(industry_perf.sort_values("edge_quality_score", ascending=False), page_size=20),
        ]
    )


def render_ticker_leaderboard(df: pd.DataFrame, min_n: int, labels: list[str]) -> html.Div:
    ticker_min_n = max(min_n, MIN_N_TICKERS)

    ticker_perf = aggregate_performance(
        df,
        ["ticker", "sector", "industry", "signal_type", "horizon"],
        ticker_min_n,
    )

    if not ticker_perf.empty:
        ticker_perf = ticker_perf[
            ticker_perf["unique_signal_dates"] >= MIN_UNIQUE_SIGNAL_DATES
        ]

    ticker_perf = filter_sample_labels(ticker_perf, labels)

    if ticker_perf.empty:
        return html.Div("No ticker rows match the selected filters.")

    top = ticker_perf.sort_values("edge_quality_score", ascending=False).head(25)

    fig = px.bar(
        top,
        x="edge_quality_score",
        y="ticker",
        color="sample_label",
        orientation="h",
        title="Top Tickers by Edge Quality Score",
        hover_data=[
            "sector",
            "industry",
            "signal_type",
            "horizon",
            "n",
            "unique_signal_dates",
            "accuracy_pct",
            "avg_signed_edge_pct",
            "median_signed_edge_pct",
            "avg_abs_return_pct",
        ],
    )
    fig = chart_template(fig)

    return html.Div(
        [
            dcc.Graph(figure=fig),
            html.H3("Ticker Leaderboard"),
            make_table(ticker_perf.sort_values("edge_quality_score", ascending=False), page_size=25),
        ]
    )


def render_strength_buckets(df: pd.DataFrame, min_n: int, labels: list[str]) -> html.Div:
    work = df.copy()

    work["strength_bucket"] = pd.cut(
        work["signal_strength"],
        bins=[-0.01, 0.20, 0.40, 0.60, 0.80, 1.00],
        labels=[
            "0.00-0.20",
            "0.20-0.40",
            "0.40-0.60",
            "0.60-0.80",
            "0.80-1.00",
        ],
    )

    perf = aggregate_performance(
        work,
        ["signal_type", "horizon", "strength_bucket"],
        min_n,
    )
    perf = filter_sample_labels(perf, labels)

    if perf.empty:
        return html.Div("No strength bucket rows match the selected filters.")

    fig_edge = px.bar(
        perf,
        x="strength_bucket",
        y="avg_signed_edge_pct",
        color="signal_type",
        facet_col="horizon",
        title="Average Signed Edge by Strength Bucket",
        hover_data=[
            "n",
            "accuracy_pct",
            "median_signed_edge_pct",
            "avg_abs_return_pct",
            "edge_quality_score",
            "sample_label",
        ],
    )
    fig_edge = chart_template(fig_edge)

    fig_acc = px.bar(
        perf,
        x="strength_bucket",
        y="accuracy_pct",
        color="signal_type",
        facet_col="horizon",
        title="Accuracy by Strength Bucket",
        hover_data=[
            "n",
            "avg_signed_edge_pct",
            "median_signed_edge_pct",
            "avg_abs_return_pct",
            "edge_quality_score",
            "sample_label",
        ],
    )
    fig_acc = chart_template(fig_acc)

    return html.Div(
        [
            dcc.Graph(figure=fig_edge),
            dcc.Graph(figure=fig_acc),
            html.H3("Strength Bucket Table"),
            make_table(perf.sort_values("edge_quality_score", ascending=False), page_size=30),
        ]
    )


# ── CALLBACK ─────────────────────────────────────────────────────────────────

@app.callback(
    Output("tab-content", "children"),
    Input("tabs", "value"),
    Input("horizon-filter", "value"),
    Input("signal-type-filter", "value"),
    Input("direction-filter", "value"),
    Input("sector-filter", "value"),
    Input("min-n-filter", "value"),
    Input("sample-label-filter", "value"),
)
def update_tab(
    tab: str,
    horizons: list[str],
    signal_types: list[str],
    directions: list[str],
    sectors: list[str],
    min_n: int,
    sample_labels: list[str],
):
    min_n = int(min_n or MIN_N_DEFAULT)

    df = apply_filters(
        DATA,
        horizons=horizons,
        signal_types=signal_types,
        directions=directions,
        sectors=sectors,
    )

    if df.empty:
        return html.Div(
            "No rows match the selected filters.",
            style={"padding": "20px", "color": "#aaa"},
        )

    if tab == "overview":
        return render_overview(df, min_n, sample_labels)

    if tab == "signal-performance":
        return render_signal_performance(df, min_n, sample_labels)

    if tab == "sector-industry":
        return render_sector_industry(df, min_n, sample_labels)

    if tab == "ticker-leaderboard":
        return render_ticker_leaderboard(df, min_n, sample_labels)

    if tab == "strength-buckets":
        return render_strength_buckets(df, min_n, sample_labels)

    return html.Div("Unknown tab selected.")


# ── MAIN ─────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    print(f"Loaded {len(DATA):,} resolved outcome rows from {DB_PATH}")
    app.run(debug=True)