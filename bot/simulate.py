"""Decides how a trade ended by walking forward through 5M candles.
If a candle touches both stop loss and take profit, we assume the stop loss came first (pessimistic)."""
import pandas as pd

from .config import Config


def resolve(df5: pd.DataFrame, direction: str, entry: float, sl: float, tp: float,
            start: pd.Timestamp, cfg: Config):
    """Returns None while the trade is still open, otherwise
    {"status": "tp"|"sl"|"expired", "exit": price, "exit_time": iso, "r": result in R after spread}."""
    d = 1 if direction == "BUY" else -1
    dist = abs(entry - sl)
    i0 = df5.index.searchsorted(start)
    sub = df5.iloc[i0:i0 + cfg.max_hold_bars_5m]
    if len(sub) == 0:
        return None
    hi, lo, cl = sub["high"].values, sub["low"].values, sub["close"].values
    status, exit_px, k = None, None, None
    for k in range(len(sub)):
        hit_sl = lo[k] <= sl if d == 1 else hi[k] >= sl
        hit_tp = hi[k] >= tp if d == 1 else lo[k] <= tp
        if hit_sl:
            status, exit_px = "sl", sl
            break
        if hit_tp:
            status, exit_px = "tp", tp
            break
    if status is None:
        if len(sub) < cfg.max_hold_bars_5m:
            return None
        status, exit_px, k = "expired", float(cl[-1]), len(sub) - 1
    r = (d * (exit_px - entry) - cfg.spread) / dist
    return {
        "status": status,
        "exit": round(float(exit_px), 2),
        "exit_time": (sub.index[k] + pd.Timedelta(minutes=5)).isoformat(),
        "r": round(float(r), 3),
    }
