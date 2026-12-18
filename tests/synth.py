"""Fake XAUUSD 5M candles (trending regimes + noise) used only to test the code, not the strategy."""
import numpy as np
import pandas as pd


def make_5m(days: int = 60, seed: int = 1, start_price: float = 2600.0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2026-01-05", periods=days * 24 * 12, freq="5min", tz="UTC")
    idx = idx[idx.weekday < 5]
    n = len(idx)
    drift = np.zeros(n)
    i = 0
    while i < n:
        L = int(rng.integers(300, 1500))
        drift[i:i + L] = rng.normal(0, 0.05)
        i += L
    ret = drift + rng.normal(0, 0.45, n)
    close = start_price + np.cumsum(ret)
    open_ = np.r_[start_price, close[:-1]]
    wick = np.abs(rng.normal(0, 0.25, n))
    high = np.maximum(open_, close) + wick
    low = np.minimum(open_, close) - wick
    return pd.DataFrame({"open": open_, "high": high, "low": low, "close": close}, index=idx)
