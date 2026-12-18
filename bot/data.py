"""Loading and reshaping price data. Every frame has a UTC DatetimeIndex (bar START time)
and the columns open, high, low, close."""
import io
import pandas as pd
import requests

OHLC = ["open", "high", "low", "close"]
PERIOD = {
    "5min": pd.Timedelta(minutes=5),
    "15min": pd.Timedelta(minutes=15),
    "1h": pd.Timedelta(hours=1),
    "4h": pd.Timedelta(hours=4),
}


def resample_ohlc(df: pd.DataFrame, rule: str) -> pd.DataFrame:
    out = df.resample(rule, label="left", closed="left").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}
    )
    return out.dropna()


def completed(df: pd.DataFrame, period: pd.Timedelta, t: pd.Timestamp) -> pd.DataFrame:
    """Only bars that were fully closed at time t (bar start + period <= t)."""
    n = df.index.searchsorted(t - period, side="right")
    return df.iloc[:n]


def market_hours(df: pd.DataFrame) -> pd.DataFrame:
    """Gold only trades Sunday ~22:00 UTC to Friday ~22:00 UTC. Some data feeds also contain weekend
    quotes, which distort EMAs and ATR, so drop anything outside those hours."""
    dow, hour = df.index.dayofweek, df.index.hour
    closed = (dow == 5) | ((dow == 6) & (hour < 22)) | ((dow == 4) & (hour >= 22))
    return df[~closed]


def _clean(df: pd.DataFrame) -> pd.DataFrame:
    df = df[OHLC].astype(float)
    df = df[~df.index.duplicated(keep="last")].sort_index()
    return market_hours(df.dropna())


def fetch_twelvedata(symbol: str, interval: str, outputsize: int, apikey: str,
                     end_date: str | None = None) -> pd.DataFrame:
    params = {
        "symbol": symbol, "interval": interval, "outputsize": outputsize,
        "apikey": apikey, "timezone": "UTC", "order": "ASC", "format": "JSON",
    }
    if end_date:
        params["end_date"] = end_date
    r = requests.get("https://api.twelvedata.com/time_series", params=params, timeout=30)
    r.raise_for_status()
    js = r.json()
    if js.get("status") == "error" or "values" not in js:
        raise RuntimeError(f"Twelve Data error: {js.get('message', js)}")
    df = pd.DataFrame(js["values"])
    df.index = pd.to_datetime(df["datetime"], utc=True)
    return _clean(df)


def load_csv(path: str) -> pd.DataFrame:
    """Reads our own CSV, a MetaTrader export (tab separated, <DATE> <TIME> ...) or a Dukascopy export."""
    with open(path, "r", encoding="utf-8-sig") as f:
        text = f.read()
    df = pd.read_csv(io.StringIO(text), sep=None, engine="python")
    df.columns = [str(c).strip().strip("<>").lower() for c in df.columns]
    if "date" in df.columns and "time" in df.columns:
        stamp = df["date"].astype(str) + " " + df["time"].astype(str)
    else:
        first = next(c for c in df.columns if c in ("time", "datetime", "date", "gmt time", "timestamp"))
        stamp = df[first].astype(str)
    sample = stamp.iloc[0]
    dayfirst = len(sample) > 2 and sample[2] == "." and sample[5] == "."
    df.index = pd.to_datetime(stamp, utc=True, dayfirst=dayfirst)
    return _clean(df)
