"""
Macro Dashboard: pulls U.S. macro data from FRED and re-checks for new data every hour.

It needs one secret in Streamlit Cloud (the app's Settings, then Secrets):
    FRED_API_KEY = "your_key_here"
Never paste the key into this file. The GitHub repo is public.
"""

import datetime as dt
from zoneinfo import ZoneInfo

import pandas as pd
import plotly.graph_objects as go
import requests
import streamlit as st

st.set_page_config(page_title="Macro Dashboard", page_icon="📈", layout="wide")

FRED_URL = "https://api.stlouisfed.org/fred/series/observations"
HISTORY_START = "1999-01-01"
REFRESH_SECONDS = 60 * 60  # re-check FRED once an hour

# Line colors (the first three slots of a colorblind-checked palette)
COLORS = ["#257de0", "#f47230", "#00b894"]
REF_LINE = "#8a8a8a"

# ---------------------------------------------------------------------------
# Every indicator on the dashboard. To add one, find its series ID on
# fred.stlouisfed.org and add a line here.
#   id     = FRED series ID
#   units  = "lin" as reported, "chg" change vs prior period, "pc1" % change vs a year ago
#   dec    = decimals shown;  suffix = unit label
#   better = "up", "down" or None (sets green/red on the change arrows)
# ---------------------------------------------------------------------------
INDICATORS = {
    "Headline CPI": dict(id="CPIAUCSL", units="pc1", dec=1, suffix="%", better="down"),
    "Core CPI": dict(id="CPILFESL", units="pc1", dec=1, suffix="%", better="down"),
    "Core PCE": dict(id="PCEPILFE", units="pc1", dec=1, suffix="%", better="down"),
    "Unemployment rate": dict(id="UNRATE", units="lin", dec=1, suffix="%", better="down"),
    "Payrolls (monthly change)": dict(id="PAYEMS", units="chg", dec=0, suffix="K", better="up"),
    "Initial jobless claims": dict(id="ICSA", units="lin", dec=0, suffix="", better="down"),
    "Fed funds rate": dict(id="FEDFUNDS", units="lin", dec=2, suffix="%", better=None),
    "2Y Treasury": dict(id="DGS2", units="lin", dec=2, suffix="%", better=None),
    "10Y Treasury": dict(id="DGS10", units="lin", dec=2, suffix="%", better=None),
    "10Y-2Y spread": dict(id="T10Y2Y", units="lin", dec=2, suffix="%", better=None),
    "Real GDP growth": dict(id="A191RL1Q225SBEA", units="lin", dec=1, suffix="%", better="up"),
    "Retail sales (YoY)": dict(id="RSAFS", units="pc1", dec=1, suffix="%", better="up"),
    "Industrial production (YoY)": dict(id="INDPRO", units="pc1", dec=1, suffix="%", better="up"),
}

# Headline numbers across the top
HEADLINE = [
    "Core CPI",
    "Unemployment rate",
    "Payrolls (monthly change)",
    "Fed funds rate",
    "10Y Treasury",
    "Real GDP growth",
]

# What goes on each tab: (chart title, [indicators], chart options)
TABS = {
    "Inflation": [
        ("Inflation, % change from a year ago", ["Headline CPI", "Core CPI", "Core PCE"],
         dict(ref=2.0, ref_label="Fed 2% target")),
    ],
    "Labor": [
        ("Unemployment rate, %", ["Unemployment rate"], {}),
        ("Nonfarm payrolls, monthly change (thousands)", ["Payrolls (monthly change)"],
         dict(bar=True, ref=0)),
        ("Initial jobless claims, weekly", ["Initial jobless claims"], {}),
    ],
    "Rates": [
        ("Fed funds rate and Treasury yields, %", ["Fed funds rate", "2Y Treasury", "10Y Treasury"], {}),
        ("10Y minus 2Y Treasury spread, % pts", ["10Y-2Y spread"],
         dict(ref=0, ref_label="Inverted below 0")),
    ],
    "Growth": [
        ("Real GDP growth, quarterly annualized %", ["Real GDP growth"], dict(bar=True, ref=0)),
        ("Retail sales, % change from a year ago", ["Retail sales (YoY)"], dict(ref=0)),
        ("Industrial production, % change from a year ago", ["Industrial production (YoY)"], dict(ref=0)),
    ],
}

RANGES = {"1Y": 1, "2Y": 2, "5Y": 5, "10Y": 10, "Max": None}


# ---------------------------------------------------------------------------
# Data
# ---------------------------------------------------------------------------
def get_api_key():
    try:
        return st.secrets["FRED_API_KEY"]
    except Exception:
        return None


def fetch_fred(series_id, units, api_key):
    params = {
        "series_id": series_id,
        "units": units,
        "observation_start": HISTORY_START,
        "api_key": api_key,
        "file_type": "json",
    }
    try:
        resp = requests.get(FRED_URL, params=params, timeout=20)
    except requests.RequestException:
        # Generic message on purpose: the raw error contains the URL, which includes the key.
        raise RuntimeError("couldn't reach FRED") from None
    if resp.status_code != 200:
        try:
            detail = resp.json().get("error_message", "")
        except ValueError:
            detail = ""
        raise RuntimeError(f"FRED returned error {resp.status_code}. {detail}".strip())
    df = pd.DataFrame(resp.json()["observations"])
    values = pd.to_numeric(df["value"], errors="coerce")  # FRED marks gaps with "."
    return pd.Series(values.values, index=pd.to_datetime(df["date"]), name=series_id).dropna()


@st.cache_data(ttl=REFRESH_SECONDS, show_spinner="Pulling the latest data from FRED...")
def load_all(api_key):
    data, errors = {}, []
    for name, cfg in INDICATORS.items():
        try:
            series = fetch_fred(cfg["id"], cfg["units"], api_key)
            if not series.empty:
                data[name] = series
        except RuntimeError as exc:
            errors.append(f"{name} ({cfg['id']}): {exc}")
    return data, errors, dt.datetime.now(dt.timezone.utc)


# ---------------------------------------------------------------------------
# Formatting helpers
# ---------------------------------------------------------------------------
def fmt_value(v, cfg):
    return f"{v:,.{cfg['dec']}f}{cfg['suffix']}"


def fmt_delta(d, cfg):
    unit = " pts" if cfg["suffix"] == "%" else cfg["suffix"]
    return f"{d:+,.{cfg['dec']}f}{unit}"


def latest_and_prior(s):
    """Latest reading, plus the reading from the prior release (about a month back for daily/weekly data)."""
    latest_date = s.index[-1]
    earlier = s[s.index <= latest_date - pd.Timedelta(days=28)]
    prior = earlier.iloc[-1] if len(earlier) else None
    return s.iloc[-1], prior


def date_label(s):
    d = s.index[-1]
    gap = (s.index[-1] - s.index[-2]).days if len(s) > 1 else 30
    if gap > 80:
        return f"Q{(d.month - 1) // 3 + 1} {d.year}"
    if gap > 20:
        return f"{d:%b} {d.year}"
    return f"{d:%b} {d.day}, {d.year}"


DELTA_COLOR = {"up": "normal", "down": "inverse", None: "off"}


def make_chart(names, data, start, bar=False, ref=None, ref_label=None):
    fig = go.Figure()
    shown = [n for n in names if n in data]
    for i, name in enumerate(shown):
        cfg = INDICATORS[name]
        s = data[name]
        if start is not None:
            s = s[s.index >= start]
        hover = f"{name}: %{{y:,.{cfg['dec']}f}}{cfg['suffix']}<extra></extra>"
        if bar:
            fig.add_bar(x=s.index, y=s.values, name=name, marker_color=COLORS[i], hovertemplate=hover)
        else:
            fig.add_scatter(x=s.index, y=s.values, name=name, mode="lines",
                            line=dict(color=COLORS[i], width=2), hovertemplate=hover)
    if ref is not None:
        fig.add_hline(y=ref, line_dash="dot", line_width=1, line_color=REF_LINE,
                      annotation_text=ref_label or "", annotation_position="top left",
                      annotation_font_color=REF_LINE)
    fig.update_layout(
        height=340,
        margin=dict(l=0, r=0, t=30, b=0),
        hovermode="x unified",
        showlegend=len(shown) > 1,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0, title_text=""),
        xaxis=dict(showgrid=False),
        yaxis=dict(zeroline=False),
        bargap=0.15,
    )
    return fig


# ---------------------------------------------------------------------------
# Page
# ---------------------------------------------------------------------------
st.title("📈 Macro Dashboard")

api_key = get_api_key()
if not api_key:
    st.error(
        "No FRED API key found. In Streamlit Cloud, open this app's **Settings**, then **Secrets**, "
        'and paste in:\n\n`FRED_API_KEY = "your_key_here"`'
    )
    st.stop()

data, errors, fetched_at = load_all(api_key)

left, right = st.columns([4, 1])
with left:
    range_choice = st.radio("Time range", list(RANGES), index=2, horizontal=True)
with right:
    if st.button("🔄 Refresh data"):
        load_all.clear()
        st.rerun()

checked = fetched_at.astimezone(ZoneInfo("America/New_York"))
st.caption(
    f"Source: FRED, St. Louis Fed (includes BLS and BEA data). "
    f"Last checked {checked:%b} {checked.day}, {checked:%I:%M %p} ET; re-checks every hour."
)

if errors:
    st.warning("Some series didn't load:\n\n" + "\n".join(f"- {e}" for e in errors))

# Headline numbers
cols = st.columns(len(HEADLINE))
for col, name in zip(cols, HEADLINE):
    cfg = INDICATORS[name]
    if name not in data:
        col.metric(name, "n/a")
        continue
    s = data[name]
    value, prior = latest_and_prior(s)
    col.metric(
        name,
        fmt_value(value, cfg),
        fmt_delta(value - prior, cfg) if prior is not None else None,
        delta_color=DELTA_COLOR[cfg["better"]],
        help=f"Change vs. the prior reading. FRED series {cfg['id']}.",
    )
    col.caption(f"as of {date_label(s)}")

st.divider()

# Charts
years = RANGES[range_choice]
start = None if years is None else pd.Timestamp.today().normalize() - pd.DateOffset(years=years)

for tab, (tab_name, charts) in zip(st.tabs(list(TABS)), TABS.items()):
    with tab:
        slots = st.columns(2) if len(charts) > 1 else [st.container()]
        for i, (title, names, opts) in enumerate(charts):
            with slots[i % len(slots)]:
                st.markdown(f"**{title}**")
                st.plotly_chart(make_chart(names, data, start, **opts), key=f"{tab_name}-{i}")

# Table view of every indicator
with st.expander("All indicators: latest readings"):
    rows = []
    for name, cfg in INDICATORS.items():
        if name not in data:
            continue
        s = data[name]
        value, prior = latest_and_prior(s)
        rows.append({
            "Indicator": name,
            "Latest": fmt_value(value, cfg),
            "Change": fmt_delta(value - prior, cfg) if prior is not None else "",
            "As of": date_label(s),
            "FRED ID": cfg["id"],
        })
    st.dataframe(pd.DataFrame(rows), hide_index=True)
