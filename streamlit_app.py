"""
Macro Dashboard: pulls U.S. macro data from FRED and re-checks for new data every hour.
The Stocks tab shows daily closing prices from Yahoo Finance (no key needed), updated after each market close.

It needs one secret in Streamlit Cloud (the app's Settings, then Secrets):
    FRED_API_KEY = "your_key_here"
Never paste the key into this file. The GitHub repo is public.
"""

import datetime as dt
import time
from concurrent.futures import ThreadPoolExecutor
from zoneinfo import ZoneInfo

import pandas as pd
import plotly.graph_objects as go
import requests
import streamlit as st
import yfinance as yf

st.set_page_config(page_title="Macro Dashboard", page_icon="📈", layout="wide")

FRED_URL = "https://api.stlouisfed.org/fred/series/observations"
HISTORY_START = "1999-01-01"
REFRESH_SECONDS = 60 * 60  # re-check FRED once an hour

# Line colors (the first three are the main ones)
COLORS = ["#257de0", "#f47230", "#00b894", "#a855f7", "#d6455d", "#b08900"]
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
    # Added from the BU Fed Challenge team's June 2025 presentation script
    "Headline PCE": dict(id="PCEPI", units="pc1", dec=1, suffix="%", better="down"),
    "Trimmed mean PCE": dict(id="PCETRIM12M159SFRBDAL", units="lin", dec=1, suffix="%", better="down"),
    "Supercore PCE": dict(id="IA001260M", units="pc1", dec=1, suffix="%", better="down"),
    "Shelter CPI": dict(id="CUSR0000SAH1", units="pc1", dec=1, suffix="%", better="down"),
    "Energy CPI": dict(id="CPIENGSL", units="pc1", dec=1, suffix="%", better="down"),
    "Consumers, next year (UMich)": dict(id="MICH", units="lin", dec=1, suffix="%", better="down"),
    "Markets, 10-year breakeven": dict(id="T10YIE", units="lin", dec=2, suffix="%", better=None),
    "Markets, 5y5y forward": dict(id="T5YIFR", units="lin", dec=2, suffix="%", better=None),
    "U-6 unemployment": dict(id="U6RATE", units="lin", dec=1, suffix="%", better="down"),
    "Participation rate": dict(id="CIVPART", units="lin", dec=1, suffix="%", better="up"),
    "Job openings rate": dict(id="JTSJOR", units="lin", dec=1, suffix="%", better="up"),
    "Sahm rule indicator": dict(id="SAHMREALTIME", units="lin", dec=2, suffix="", better="down"),
    "Hourly earnings (YoY)": dict(id="CES0500000003", units="pc1", dec=1, suffix="%", better=None),
    "Labor productivity (YoY)": dict(id="OPHNFB", units="pc1", dec=1, suffix="%", better="up"),
    "Savings rate": dict(id="PSAVERT", units="lin", dec=1, suffix="%", better=None),
    "Real spending (YoY)": dict(id="PCEC96", units="pc1", dec=1, suffix="%", better="up"),
    "Real disposable income (YoY)": dict(id="DSPIC96", units="pc1", dec=1, suffix="%", better="up"),
    "Credit card delinquency": dict(id="DRCCLACBS", units="lin", dec=2, suffix="%", better="down"),
    "Consumer loan delinquency": dict(id="DRCLACBS", units="lin", dec=2, suffix="%", better="down"),
    "Credit card balances ($B)": dict(id="CCLACBW027SBOG", units="lin", dec=0, suffix="", better=None),
    "Consumer sentiment": dict(id="UMCSENT", units="lin", dec=1, suffix="", better="up"),
    "30Y mortgage rate": dict(id="MORTGAGE30US", units="lin", dec=2, suffix="%", better=None),
    "Home prices (YoY)": dict(id="CSUSHPINSA", units="pc1", dec=1, suffix="%", better=None),
    "Housing starts": dict(id="HOUST", units="lin", dec=0, suffix="K", better="up"),
    "S&P 500": dict(id="SP500", units="lin", dec=0, suffix="", better="up"),
    "VIX": dict(id="VIXCLS", units="lin", dec=1, suffix="", better="down"),
    "Baa-10Y spread": dict(id="BAA10Y", units="lin", dec=2, suffix="%", better="down"),
    "Banks tightening, credit cards": dict(id="DRTSCLCC", units="lin", dec=1, suffix="%", better="down"),
    "Banks tightening, business loans": dict(id="DRTSCILM", units="lin", dec=1, suffix="%", better="down"),
    # Added from the Final FOMC Slides deck
    "Markets, 5-year breakeven": dict(id="T5YIE", units="lin", dec=2, suffix="%", better=None),
    "Unemployment: Black": dict(id="LNS14000006", units="lin", dec=1, suffix="%", better="down"),
    "Unemployment: Hispanic": dict(id="LNS14000009", units="lin", dec=1, suffix="%", better="down"),
    "Unemployment: White": dict(id="LNS14000003", units="lin", dec=1, suffix="%", better="down"),
    "Unemployment: Asian": dict(id="LNS14032183", units="lin", dec=1, suffix="%", better="down"),
    "Unemployment: 20-24": dict(id="LNS14000036", units="lin", dec=1, suffix="%", better="down"),
    "Unemployment: 25-34": dict(id="LNS14000089", units="lin", dec=1, suffix="%", better="down"),
    "Unemployment: 35-44": dict(id="LNS14000091", units="lin", dec=1, suffix="%", better="down"),
    "Unemployment: 45-54": dict(id="LNS14000093", units="lin", dec=1, suffix="%", better="down"),
    "Unemployment: 55+": dict(id="LNS14024230", units="lin", dec=1, suffix="%", better="down"),
    "25-34, no high school diploma": dict(id="LHSD2534", units="lin", dec=1, suffix="%", better="down"),
    "25-34, high school only": dict(id="HSGS2534", units="lin", dec=1, suffix="%", better="down"),
    "25-34, some college": dict(id="SCAD2534", units="lin", dec=1, suffix="%", better="down"),
    "25-34, bachelor's degree": dict(id="CGBD2534", units="lin", dec=1, suffix="%", better="down"),
    "20-24, bachelor's degree": dict(id="CGBD2024", units="lin", dec=1, suffix="%", better="down"),
    "Foreign-born labor force (YoY)": dict(id="LNU01073395", units="pc1", dec=1, suffix="%", better=None),
    "Wage growth: lowest-paid 25%": dict(id="FRBATLWGT12MMUMHWGWD1WP", units="lin", dec=1, suffix="%", better=None),
    "Wage growth: 26-50%": dict(id="FRBATLWGT12MMUMHWGWD26WP", units="lin", dec=1, suffix="%", better=None),
    "Wage growth: 51-75%": dict(id="FRBATLWGT12MMUMHWGWD51WP", units="lin", dec=1, suffix="%", better=None),
    "Wage growth: highest-paid 25%": dict(id="FRBATLWGT12MMUMHWGWD76WP", units="lin", dec=1, suffix="%", better=None),
    "Jobs: manufacturing (YoY)": dict(id="MANEMP", units="pc1", dec=1, suffix="%", better="up"),
    "Jobs: wholesale trade (YoY)": dict(id="USWTRADE", units="pc1", dec=1, suffix="%", better="up"),
    "Jobs: construction (YoY)": dict(id="USCONS", units="pc1", dec=1, suffix="%", better="up"),
    "Jobs: mining and logging (YoY)": dict(id="USMINE", units="pc1", dec=1, suffix="%", better="up"),
    "GDP contribution: consumers": dict(id="DPCERY2Q224SBEA", units="lin", dec=2, suffix="%", better="up"),
    "GDP contribution: investment": dict(id="A006RY2Q224SBEA", units="lin", dec=2, suffix="%", better="up"),
    "GDP contribution: net exports": dict(id="A019RY2Q224SBEA", units="lin", dec=2, suffix="%", better="up"),
    "GDP contribution: government": dict(id="A822RY2Q224SBEA", units="lin", dec=2, suffix="%", better="up"),
    "Indeed job postings (Feb 2020 = 100)": dict(id="IHLIDXUS", units="lin", dec=1, suffix="", better="up"),
    "Corporate productivity index": dict(id="PRS88003093", units="lin", dec=1, suffix="", better="up"),
    "Bank reserves ($B)": dict(id="WRESBAL", units="lin", dec=0, suffix="", better=None, scale=0.001),
    "Treasury's account at the Fed ($B)": dict(id="WTREGEN", units="lin", dec=0, suffix="", better=None, scale=0.001),
    "Overnight reverse repo ($B)": dict(id="RRPONTSYD", units="lin", dec=1, suffix="", better=None),
    "Overnight repo ($B)": dict(id="RPONTSYD", units="lin", dec=1, suffix="", better=None),
}

# Pulled only to build other charts, so not listed in the table at the bottom
HIDDEN = {n: dict(id=i, units="lin", dec=2, suffix="%", better=None) for n, i in {
    "Job openings": "JTSJOL", "Natural unemployment": "NROU", "Fed assets": "WALCL", "GDP level": "GDP",
    "SOFR": "SOFR", "Effective fed funds": "EFFR", "TGCR": "TGCRRATE", "IORB": "IORB",
    "SEP fed funds": "FEDTARMD", "SEP fed funds high": "FEDTARRH", "SEP fed funds low": "FEDTARRL",
    "SEP fed funds longer run": "FEDTARMDLR", "SEP GDP": "GDPC1MD", "SEP unemployment": "UNRATEMD",
    "SEP PCE": "PCECTPIMD", "SEP core PCE": "JCXFEMD", "SEP GDP longer run": "GDPC1MDLR",
    "SEP unemployment longer run": "UNRATEMDLR", "SEP PCE longer run": "PCECTPIMDLR",
}.items()}

# Worked out from the series above in add_derived()
DERIVED = {
    "SOFR minus fed funds": dict(dec=0, suffix=" bps"),
    "Tri-party repo minus reserve rate": dict(dec=0, suffix=" bps"),
    "Job openings (Feb 2020 = 100)": dict(dec=1, suffix=""),
    "Fed balance sheet, % of GDP": dict(dec=1, suffix="%"),
}
CFG = {**INDICATORS, **HIDDEN, **DERIVED}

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
        ("PCE inflation measures, % change from a year ago", ["Headline PCE", "Trimmed mean PCE", "Supercore PCE"],
         dict(ref=2.0, ref_label="Fed 2% target")),
        ("Expected inflation: consumers vs. markets, %",
         ["Consumers, next year (UMich)", "Markets, 10-year breakeven", "Markets, 5y5y forward"], {}),
        ("Inflation implied by Treasury markets, %",
         ["Markets, 5-year breakeven", "Markets, 5y5y forward"], dict(ref=2.0, ref_label="Fed 2% target")),
        ("Phillips curve: core CPI vs. unemployment gap, quarterly", "phillips", {}),
        ("Shelter and energy prices, % change from a year ago", ["Shelter CPI", "Energy CPI"], dict(ref=0)),
    ],
    "Labor": [
        ("Unemployment, %: official and U-6 (broadest)", ["Unemployment rate", "U-6 unemployment"], {}),
        ("Nonfarm payrolls, monthly change (thousands)", ["Payrolls (monthly change)"],
         dict(bar=True, ref=0)),
        ("Initial jobless claims, weekly", ["Initial jobless claims"], {}),
        ("Beveridge curve: job openings rate vs. unemployment rate", "beveridge", {}),
        ("Job openings vs. Indeed postings (Feb 2020 = 100)",
         ["Job openings (Feb 2020 = 100)", "Indeed job postings (Feb 2020 = 100)"], dict(ref=100)),
        ("Labor force participation rate, %", ["Participation rate"], {}),
        ("Sahm rule recession indicator", ["Sahm rule indicator"],
         dict(ref=0.5, ref_label="Recession signal at 0.5")),
        ("Wages vs. productivity, % change from a year ago",
         ["Hourly earnings (YoY)", "Labor productivity (YoY)"], dict(ref=0)),
    ],
    "Workers": [
        ("Unemployment rate by race and ethnicity, %",
         ["Unemployment: Black", "Unemployment: Hispanic", "Unemployment: White", "Unemployment: Asian"], {}),
        ("Unemployment rate by age, %",
         ["Unemployment: 20-24", "Unemployment: 25-34", "Unemployment: 35-44", "Unemployment: 45-54",
          "Unemployment: 55+"], {}),
        ("Unemployment rate by state", "state_level", {}),
        ("Change in unemployment rate over 12 months, by state", "state_change", {}),
        ("Unemployment by education, ages 25-34, % (not seasonally adjusted)",
         ["25-34, no high school diploma", "25-34, high school only", "25-34, some college",
          "25-34, bachelor's degree"], {}),
        ("Young graduates vs. older graduates, unemployment % (not seasonally adjusted)",
         ["20-24, bachelor's degree", "25-34, bachelor's degree"], {}),
        ("Wage growth by pay level, % (12-month average)",
         ["Wage growth: lowest-paid 25%", "Wage growth: 26-50%", "Wage growth: 51-75%",
          "Wage growth: highest-paid 25%"], {}),
        ("Jobs in tariff-exposed sectors, % change from a year ago",
         ["Jobs: manufacturing (YoY)", "Jobs: wholesale trade (YoY)", "Jobs: construction (YoY)",
          "Jobs: mining and logging (YoY)"], dict(ref=0)),
        ("Foreign-born labor force, % change from a year ago", ["Foreign-born labor force (YoY)"], dict(ref=0)),
    ],
    "Rates": [
        ("Fed funds rate and Treasury yields, %", ["Fed funds rate", "2Y Treasury", "10Y Treasury"], {}),
        ("10Y minus 2Y Treasury spread, % pts", ["10Y-2Y spread"],
         dict(ref=0, ref_label="Inverted below 0")),
    ],
    "Growth": [
        ("Real GDP growth and what drove it, % pts", "gdp_parts", {}),
        ("Corporate productivity vs. trend (2017 = 100)", "productivity", {}),
        ("Retail sales, % change from a year ago", ["Retail sales (YoY)"], dict(ref=0)),
        ("Industrial production, % change from a year ago", ["Industrial production (YoY)"], dict(ref=0)),
    ],
    "Consumers": [
        ("Personal savings rate, %", ["Savings rate"], {}),
        ("Real spending vs. real income, % change from a year ago",
         ["Real spending (YoY)", "Real disposable income (YoY)"], dict(ref=0)),
        ("Delinquency rates at banks, %", ["Credit card delinquency", "Consumer loan delinquency"], {}),
        ("Credit card balances at banks, $ billions", ["Credit card balances ($B)"], {}),
        ("Consumer sentiment (University of Michigan)", ["Consumer sentiment"], {}),
        ("30-year mortgage rate, %", ["30Y mortgage rate"], {}),
        ("Home prices, % change from a year ago", ["Home prices (YoY)"], dict(ref=0)),
        ("Housing starts, annual rate (thousands)", ["Housing starts"], {}),
    ],
    "Markets": [
        ("S&P 500", ["S&P 500"], {}),
        ("VIX volatility index", ["VIX"], dict(ref=30, ref_label="Stress above 30")),
        ("Baa corporate bond spread over the 10Y Treasury, % pts", ["Baa-10Y spread"], {}),
        ("Net % of banks tightening lending standards",
         ["Banks tightening, credit cards", "Banks tightening, business loans"], dict(ref=0)),
    ],
    "Fed policy": [
        ("Fed officials' rate projections: median and range, %", "dots", {}),
        ("Fed officials' median economic projections, %", "sep", {}),
        ("Fed balance sheet, % of GDP", ["Fed balance sheet, % of GDP"], {}),
        ("Bank reserves and Treasury's account at the Fed, $ billions",
         ["Bank reserves ($B)", "Treasury's account at the Fed ($B)"], {}),
        ("Funding spreads, basis points", ["SOFR minus fed funds", "Tri-party repo minus reserve rate"], dict(ref=0)),
        ("Overnight reverse repo, $ billions", ["Overnight reverse repo ($B)"], {}),
        ("Overnight repo, $ billions", ["Overnight repo ($B)"], {}),
    ],
}

RANGES = {"1Y": 1, "2Y": 2, "5Y": 5, "10Y": 10, "Max": None}

# ---------------------------------------------------------------------------
# Stocks tab. To add or remove a company, add or delete a line here.
# ---------------------------------------------------------------------------
STOCKS = {
    "AEP": "American Electric Power",
    "ALAB": "Astera Labs",
    "AMAT": "Applied Materials",
    "AMD": "AMD",
    "AMKR": "Amkor",
    "AMZN": "Amazon",
    "ANET": "Arista Networks",
    "ANT": "Anthropic",
    "ARM": "Arm",
    "ASML": "ASML",
    "ASX": "ASE Technology",
    "AVGO": "Broadcom",
    "CBRS": "Cerebras",
    "CDNS": "Cadence",
    "CEG": "Constellation Energy",
    "COHR": "Coherent",
    "CRWV": "CoreWeave",
    "D": "Dominion Energy",
    "DELL": "Dell",
    "DLR": "Digital Realty",
    "DUK": "Duke Energy",
    "EQIX": "Equinix",
    "FCX": "Freeport-McMoRan",
    "FN": "Fabrinet",
    "GEV": "GE Vernova",
    "GOOGL": "Alphabet",
    "HPE": "Hewlett Packard Enterprise",
    "INTC": "Intel",
    "KLAC": "KLA",
    "LITE": "Lumentum",
    "LRCX": "Lam Research",
    "META": "Meta",
    "MP": "MP Materials",
    "MRVL": "Marvell",
    "MSFT": "Microsoft",
    "MU": "Micron",
    "NBIS": "Nebius",
    "NVDA": "Nvidia",
    "ORCL": "Oracle",
    "PWR": "Quanta Services",
    "SKHY": "SK Hynix",
    "SNDK": "Sandisk",
    "SNPS": "Synopsys",
    "SO": "Southern Company",
    "SOXQ": "Invesco PHLX Semiconductor ETF",
    "SPCX": "SpaceX",
    "TSM": "TSMC",
    "VRT": "Vertiv",
    "VST": "Vistra",
}
MAX_COMPARE = 8
CLOSE_READY = dt.time(16, 30)  # ET; the 4:00 PM close is posted by then
STOCK_RANGES = ["1M", "6M", "YTD", "1Y", "5Y"]
STOCK_COLORS = COLORS + ["#0ea5b7", "#8a8a8a"]


# ---------------------------------------------------------------------------
# Data
# ---------------------------------------------------------------------------
def get_api_key():
    try:
        return st.secrets["FRED_API_KEY"]
    except Exception:
        return None


def fred_get(url, params):
    """One FRED request. Waits and retries if FRED says we're going too fast."""
    for wait in (5, 20, 40, None):
        try:
            resp = requests.get(url, params=params, timeout=20)
        except requests.RequestException:
            # Generic message on purpose: the raw error contains the URL, which includes the key.
            raise RuntimeError("couldn't reach FRED") from None
        if resp.status_code != 429 or wait is None:
            return resp
        time.sleep(wait)


def fetch_fred(series_id, units, api_key):
    params = {
        "series_id": series_id,
        "units": units,
        "observation_start": HISTORY_START,
        "api_key": api_key,
        "file_type": "json",
    }
    resp = fred_get(FRED_URL, params)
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
    # A few requests at a time keeps the first load quick
    with ThreadPoolExecutor(max_workers=5) as pool:
        jobs = {name: pool.submit(fetch_fred, cfg["id"], cfg["units"], api_key)
                for name, cfg in {**INDICATORS, **HIDDEN}.items()}
    for name, cfg in {**INDICATORS, **HIDDEN}.items():
        try:
            series = jobs[name].result() * cfg.get("scale", 1)
            if not series.empty:
                data[name] = series
        except RuntimeError as exc:
            errors.append(f"{name} ({cfg['id']}): {exc}")
    add_derived(data)
    return data, errors, dt.datetime.now(dt.timezone.utc)


def add_derived(data):
    def have(*names):
        return all(n in data for n in names)

    if have("SOFR", "Effective fed funds"):
        data["SOFR minus fed funds"] = ((data["SOFR"] - data["Effective fed funds"]) * 100).dropna().round(1)
    if have("TGCR", "IORB"):
        data["Tri-party repo minus reserve rate"] = ((data["TGCR"] - data["IORB"]) * 100).dropna().round(1)
    if have("Job openings"):
        s = data["Job openings"]
        if pd.Timestamp("2020-02-01") in s.index:
            data["Job openings (Feb 2020 = 100)"] = s / s[pd.Timestamp("2020-02-01")] * 100
    if have("Fed assets", "GDP level"):  # assets are in $ millions, GDP in $ billions
        assets = data["Fed assets"].resample("QS").mean() / 1000
        data["Fed balance sheet, % of GDP"] = (assets / data["GDP level"] * 100).dropna()
    for name in DERIVED:
        if name in data and data[name].empty:
            del data[name]


@st.cache_data(ttl=6 * 60 * 60, show_spinner="Pulling state data...")
def load_states(api_key):
    """Unemployment rate by state: the latest month and the same month a year earlier."""
    def pull(date=None):
        params = {"series_id": "CAUR", "api_key": api_key, "file_type": "json"}
        if date:
            params["date"] = date
        resp = fred_get("https://api.stlouisfed.org/geofred/series/data", params)
        if resp.status_code != 200:
            raise RuntimeError(f"FRED maps returned error {resp.status_code}")
        meta = resp.json()["meta"]
        rows, day = meta["data"], meta.get("date")
        if isinstance(rows, dict):  # FRED can also group the rows by date
            day = max(rows)
            rows = rows[day]
        values = {r["series_id"][:2]: pd.to_numeric(r["value"], errors="coerce") for r in rows}
        return pd.Series(values, dtype=float).dropna(), pd.Timestamp(day)

    now, day = pull()
    before, _ = pull(f"{day - pd.DateOffset(years=1):%Y-%m-%d}")
    if now.empty:
        raise RuntimeError("no state data returned")
    return now, before, day


def last_close_day():
    """The newest day whose closing prices can be shown: today only once the market has closed."""
    now = dt.datetime.now(ZoneInfo("America/New_York"))
    return now.date() if now.time() >= CLOSE_READY else now.date() - dt.timedelta(days=1)


@st.cache_data(ttl=2 * 60 * 60, show_spinner="Pulling closing prices...")
def load_stocks(tickers, through):
    """Daily closes up to `through`, adjusted for splits but not dividends."""
    # A start date, not a period: Yahoo can reject long periods for newly listed companies.
    raw = yf.download(list(tickers), start=through - dt.timedelta(days=5 * 366 + 10),
                      interval="1d", auto_adjust=False, progress=False, group_by="column")
    if raw is None or raw.empty:
        raise RuntimeError("no prices returned")  # raising keeps a failed pull from being cached
    close = raw["Close"]
    if isinstance(close, pd.Series):
        close = close.to_frame(tickers[0])
    close = close[close.index <= pd.Timestamp(through)]
    prices = {t: close[t].dropna() for t in tickers if t in close and close[t].notna().any()}
    if not prices:
        raise RuntimeError("no prices returned")
    return prices


def stock_window(s, choice):
    """Prices in the chosen range, starting from the last close on or before its first day."""
    today = pd.Timestamp.today().normalize()
    start = {
        "1M": today - pd.DateOffset(months=1),
        "6M": today - pd.DateOffset(months=6),
        "YTD": pd.Timestamp(today.year - 1, 12, 31),
        "1Y": today - pd.DateOffset(years=1),
        "5Y": today - pd.DateOffset(years=5),
    }[choice]
    before = s[s.index <= start]
    return s[s.index >= (before.index[-1] if len(before) else start)]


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
        cfg = CFG[name]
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


def base_layout(fig, height=340, **kw):
    fig.update_layout(height=height, margin=dict(l=0, r=0, t=30, b=0),
                      legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0, title_text=""), **kw)
    return fig


def since(s, start):
    return s if start is None else s[s.index >= start]


def chart_beveridge(data, start):
    if not {"Job openings rate", "Unemployment rate"} <= data.keys():
        return None
    df = pd.concat([data["Unemployment rate"], data["Job openings rate"]], axis=1, keys=["u", "v"]).dropna()
    df = since(df, start)
    if df.empty:
        return None
    labels = [f"{d:%b %Y}" if d.month == 1 or d == df.index[-1] else "" for d in df.index]
    fig = go.Figure(go.Scatter(
        x=df["u"], y=df["v"], mode="lines+markers+text", text=labels, textposition="top right",
        line=dict(color="#b8c4d0", width=1), customdata=[f"{d:%b %Y}" for d in df.index],
        marker=dict(size=7, color=list(range(len(df))), colorscale=[[0, "#9db4cc"], [0.5, "#257de0"], [1, "#f47230"]]),
        hovertemplate="%{customdata}: unemployment %{x:.1f}%, openings %{y:.1f}%<extra></extra>"))
    return base_layout(fig, showlegend=False, xaxis_title="Unemployment rate, %", yaxis_title="Job openings rate, %")


def chart_phillips(data, start):
    if not {"Core CPI", "Unemployment rate", "Natural unemployment"} <= data.keys():
        return None
    gap = data["Unemployment rate"].resample("QS").mean() - data["Natural unemployment"]
    df = pd.concat([gap, data["Core CPI"].resample("QS").mean()], axis=1, keys=["gap", "cpi"]).dropna()
    fig = go.Figure()
    for label, part, color in [("Before the pandemic (1999-2019)", df[:"2019-12-31"], COLORS[0]),
                               ("Since 2021", df["2021-01-01":], COLORS[1])]:
        if len(part) < 3:
            continue
        fig.add_scatter(x=part["gap"], y=part["cpi"], mode="markers", name=label, marker=dict(color=color, size=7),
                        customdata=[f"Q{d.quarter} {d.year}" for d in part.index],
                        hovertemplate="%{customdata}: gap %{x:.1f}, core CPI %{y:.1f}%<extra></extra>")
        x = part["gap"] - part["gap"].mean()
        if (x ** 2).sum() > 0:
            slope = (x * part["cpi"]).sum() / (x ** 2).sum()
            ends = [part["gap"].min(), part["gap"].max()]
            fig.add_scatter(x=ends, y=[part["cpi"].mean() + slope * (e - part["gap"].mean()) for e in ends],
                            mode="lines", line=dict(color=color, width=2), showlegend=False, hoverinfo="skip")
    return base_layout(fig, xaxis_title="Unemployment rate minus natural rate, % pts", yaxis_title="Core CPI, %")


def chart_gdp_parts(data, start):
    parts = {"Consumers": "GDP contribution: consumers", "Investment": "GDP contribution: investment",
             "Net exports": "GDP contribution: net exports", "Government": "GDP contribution: government"}
    if not any(n in data for n in parts.values()):
        return None
    fig = go.Figure()
    for (label, name), color in zip(parts.items(), COLORS):
        if name in data:
            s = since(data[name], start)
            fig.add_bar(x=s.index, y=s.values, name=label, marker_color=color,
                        hovertemplate=f"{label}: %{{y:+.2f}}<extra></extra>")
    if "Real GDP growth" in data:
        s = since(data["Real GDP growth"], start)
        fig.add_scatter(x=s.index, y=s.values, name="Real GDP growth, %", mode="lines+markers",
                        line=dict(color="#d6455d", width=2), hovertemplate="Real GDP: %{y:.1f}%<extra></extra>")
    return base_layout(fig, barmode="relative", hovermode="x unified", bargap=0.15)


def chart_productivity(data, start):
    if "Corporate productivity index" not in data:
        return None
    s = data["Corporate productivity index"]["2007-01-01":]
    if s.empty:
        return None
    fig = go.Figure(go.Scatter(x=s.index, y=s.values, name="Productivity", mode="lines",
                               line=dict(color=COLORS[0], width=2), hovertemplate="%{y:.1f}<extra>Productivity</extra>"))
    for label, fit, shown, color in [("2007-2019 pace", s[:"2019-12-31"], s, COLORS[1]),
                                     ("Pace since 2020", s["2020-01-01":], s["2020-01-01":], COLORS[2])]:
        if len(fit) < 5:
            continue
        rate = (fit.iloc[-1] / fit.iloc[0]) ** (4 / (len(fit) - 1))  # yearly growth
        fig.add_scatter(x=shown.index, y=[fit.iloc[0] * rate ** (i / 4) for i in range(len(shown))], mode="lines",
                        name=f"{label}: {(rate - 1) * 100:.1f}% a year", line=dict(color=color, width=2, dash="dash"),
                        hoverinfo="skip")
    return base_layout(fig)


def sep_years(s):
    s = s[s.index.year >= dt.date.today().year]
    return {str(d.year): v for d, v in s.items()}


def chart_dots(data, start):
    if "SEP fed funds" not in data:
        return None
    mid = sep_years(data["SEP fed funds"])
    if not mid:
        return None
    fig = go.Figure()
    if {"SEP fed funds high", "SEP fed funds low"} <= data.keys():
        hi, lo = sep_years(data["SEP fed funds high"]), sep_years(data["SEP fed funds low"])
        years = [y for y in mid if y in hi and y in lo]
        fig.add_bar(x=years, y=[hi[y] - lo[y] for y in years], base=[lo[y] for y in years], width=0.35,
                    name="Range of officials' views", marker_color="rgba(37,125,224,0.35)",
                    customdata=[[lo[y], hi[y]] for y in years],
                    hovertemplate="Range: %{customdata[0]:.2f}% to %{customdata[1]:.2f}%<extra></extra>")
    if "SEP fed funds longer run" in data:
        mid["Longer run (r*)"] = data["SEP fed funds longer run"].iloc[-1]
    fig.add_scatter(x=list(mid), y=list(mid.values()), name="Median", mode="markers+text",
                    text=[f"{v:.2f}%" for v in mid.values()], textposition="top center",
                    marker=dict(color="#f47230", size=11), hovertemplate="Median: %{y:.2f}%<extra></extra>")
    return base_layout(fig, xaxis=dict(type="category"))


def chart_sep(data, start):
    fig = go.Figure()
    for label, color in zip(["GDP", "unemployment", "PCE", "core PCE"], COLORS):
        if f"SEP {label}" not in data:
            continue
        pts = sep_years(data[f"SEP {label}"])
        if f"SEP {label} longer run" in data:
            pts["Longer run"] = data[f"SEP {label} longer run"].iloc[-1]
        name = {"GDP": "Real GDP growth", "unemployment": "Unemployment", "PCE": "PCE inflation",
                "core PCE": "Core PCE inflation"}[label]
        fig.add_scatter(x=list(pts), y=list(pts.values()), name=name, mode="lines+markers",
                        line=dict(color=color, width=2), hovertemplate=f"{name}: %{{y:.1f}}%<extra></extra>")
    if not fig.data:
        return None
    return base_layout(fig, hovermode="x unified", xaxis=dict(type="category"))


def state_map(change):
    try:
        now, before, day = load_states(get_api_key())
    except Exception:
        return None
    v = (now - before).dropna().round(1) if change else now
    if v.empty:
        return None
    if change:
        top = max(abs(v.min()), abs(v.max()), 0.1)
        scale = dict(colorscale=[[0, "#257de0"], [0.5, "#f2f2f2"], [1, "#f47230"]], zmin=-top, zmax=top)
    else:
        scale = dict(colorscale=[[0, "#e6f0fc"], [1, "#0b3a75"]])
    fmt = "%{z:+.1f} pts" if change else "%{z:.1f}%"
    fig = go.Figure(go.Choropleth(locations=v.index, z=v.values, locationmode="USA-states",
                                  marker_line_color="white", colorbar=dict(thickness=10, title=""),
                                  hovertemplate=f"%{{location}}: {fmt}<extra></extra>", **scale))
    fig.add_annotation(text=f"{day:%b %Y}", x=0, y=1.05, xref="paper", yref="paper", showarrow=False)
    fig.update_geos(scope="usa", bgcolor="rgba(0,0,0,0)")
    return base_layout(fig)


CUSTOM = {
    "beveridge": chart_beveridge, "phillips": chart_phillips, "gdp_parts": chart_gdp_parts,
    "productivity": chart_productivity, "dots": chart_dots, "sep": chart_sep,
    "state_level": lambda data, start: state_map(False), "state_change": lambda data, start: state_map(True),
}
NOTES = {
    "phillips": "Uses all data since 1999; the time range above doesn't apply.",
    "productivity": "Starts in 2007; the time range above doesn't apply.",
    "dots": "From the Fed's latest quarterly projections.",
    "sep": "From the Fed's latest quarterly projections.",
}


def fmt_price(ticker, v):
    foreign_or_index = "." in ticker or ticker.startswith("^")
    return f"{v:,.2f}" if foreign_or_index else f"${v:,.2f}"


def make_stock_chart(windows, colors, pct):
    fig = go.Figure()
    for t, s in windows.items():
        y = (s / s.iloc[0] - 1) * 100 if pct else s
        fmt = "%{y:+,.1f}%" if pct else "%{y:,.2f}"
        fig.add_scatter(x=s.index, y=y.values, name=t, mode="lines",
                        line=dict(color=colors[t], width=2 if pct else 1.5),
                        hovertemplate=f"{t}: {fmt}<extra></extra>")
    if pct:
        fig.add_hline(y=0, line_dash="dot", line_width=1, line_color=REF_LINE)
    fig.update_layout(
        height=420 if pct else 170,
        margin=dict(l=0, r=0, t=30 if pct else 5, b=0),
        hovermode="x unified",
        showlegend=pct,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0, title_text=""),
        xaxis=dict(showgrid=False, nticks=None if pct else 4),
        yaxis=dict(zeroline=False, ticksuffix="%" if pct else "", nticks=None if pct else 4),
    )
    return fig


def day_label(d):
    return f"{d:%b} {d.day}, {d.year}"


def show_stocks():
    picked = st.multiselect(
        "Companies (leave blank to show all)", list(STOCKS),
        format_func=lambda t: f"{t} - {STOCKS[t]}" if t in STOCKS else t,
        accept_new_options=True, placeholder="Pick companies, or type any other ticker",
    )
    picked = list(dict.fromkeys(t.strip().upper() for t in picked if t.strip()))
    through = last_close_day()
    prices = {}
    # The main list is one cached pull; any extra tickers typed in are pulled separately.
    for group in (tuple(STOCKS), tuple(t for t in picked if t not in STOCKS)):
        if group:
            try:
                prices.update(load_stocks(group, through))
            except Exception:
                pass
    if not prices:
        st.warning("Couldn't load share prices. Try again in a few minutes: Yahoo Finance sometimes limits requests.")
        return
    wanted = picked or list(STOCKS)
    missing = [t for t in wanted if t not in prices]
    if missing:
        st.warning("No prices found for: " + ", ".join(missing))

    a, b, c = st.columns(3)
    choice = a.radio("Share price range", STOCK_RANGES, index=3, horizontal=True)
    order = b.selectbox("Sort by", ["Ticker", "Best day", "Worst day", "Best over range", "Worst over range"])
    view = c.radio("Show", ["Price charts", "Compare % change"], horizontal=True)

    rows = {}
    for t in wanted:
        if t not in prices:
            continue
        s = prices[t]
        w = stock_window(s, choice)
        if w.empty:
            continue
        rows[t] = dict(s=s, w=w, day=(s.iloc[-1] / s.iloc[-2] - 1) * 100 if len(s) > 1 else 0.0,
                       span=(w.iloc[-1] / w.iloc[0] - 1) * 100)
    if not rows:
        return
    newest = max(r["s"].index[-1] for r in rows.values())
    st.caption(f"Closing prices as of {day_label(newest)}. Updates after each market close (4:30 PM ET). "
               "Source: Yahoo Finance; excludes dividends.")

    if view == "Compare % change":
        if len(rows) > MAX_COMPARE:
            st.info(f"Pick up to {MAX_COMPARE} companies in the box above to compare them on one chart.")
            return
        st.markdown(f"**Share price change, {choice}**")
        st.plotly_chart(make_stock_chart({t: r["w"] for t, r in rows.items()},
                                         dict(zip(rows, STOCK_COLORS)), pct=True), key="stocks-pct")
        first = min(r["w"].index[0] for r in rows.values())
        late = [f"{t} ({day_label(r['w'].index[0])})" for t, r in rows.items()
                if r["w"].index[0] - first > pd.Timedelta(days=7)]
        if late:
            st.caption("Shorter price history, so measured from a later date: " + ", ".join(late))
        return

    if order == "Ticker":
        tickers = sorted(rows)
    else:
        field = "day" if "day" in order else "span"
        tickers = sorted(rows, key=lambda t: rows[t][field], reverse=order.startswith("Best"))
    for i in range(0, len(tickers), 3):
        for col, t in zip(st.columns(3, gap="medium"), tickers[i:i + 3]):
            r = rows[t]
            with col:
                st.metric(f"**{t}** {STOCKS.get(t, '')}", fmt_price(t, r["s"].iloc[-1]),
                          f"{r['day']:+.2f}% on the day")
                note = f"{r['span']:+.1f}% over {choice}"
                if r["w"].index[0] == r["s"].index[0] and len(r["w"]) == len(r["s"]):
                    note = f"{r['span']:+.1f}% since {day_label(r['w'].index[0])}"
                if r["s"].index[-1] != newest:
                    note += f" (last price {day_label(r['s'].index[-1])})"
                st.caption(note)
                st.plotly_chart(make_stock_chart({t: r["w"]}, {t: COLORS[0]}, pct=False),
                                key=f"stocks-{t}", config={"displayModeBar": False})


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
        load_stocks.clear()
        load_states.clear()
        st.rerun()

checked = fetched_at.astimezone(ZoneInfo("America/New_York"))
st.caption(
    f"Source: FRED, St. Louis Fed (includes BLS, BEA and University of Michigan data). "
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

*macro_tabs, stocks_tab = st.tabs(list(TABS) + ["Stocks"])

for tab, (tab_name, charts) in zip(macro_tabs, TABS.items()):
    with tab:
        slots = st.columns(2) if len(charts) > 1 else [st.container()]
        for i, (title, names, opts) in enumerate(charts):
            with slots[i % len(slots)]:
                st.markdown(f"**{title}**")
                if isinstance(names, str):
                    fig = CUSTOM[names](data, start)
                    if names in NOTES and fig is not None:
                        st.caption(NOTES[names])
                else:
                    fig = make_chart(names, data, start, **opts) if any(n in data for n in names) else None
                if fig is None:
                    st.info("This chart's data didn't load. Try Refresh data in a few minutes.")
                else:
                    st.plotly_chart(fig, key=f"{tab_name}-{i}")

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

# Stocks go last so a slow price pull never holds up the macro charts
with stocks_tab:
    show_stocks()
