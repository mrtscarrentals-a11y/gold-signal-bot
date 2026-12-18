"""Top-down XAUUSD strategy.

4H + 1H decide the trend, the 15M finds a pullback into the EMA zone, the 5M gives the trigger.
Rules decide whether there is a trade; the points score is shown as the confidence number.
"""
from __future__ import annotations
import math
import pandas as pd

from .config import Config
from .data import PERIOD, completed, resample_ohlc
from .indicators import add_indicators


def build_frames(df5: pd.DataFrame, df1h: pd.DataFrame | None = None) -> dict:
    """Make every timeframe (with indicators) from a 5M frame, and optionally a separate 1H frame."""
    f15 = resample_ohlc(df5, "15min")
    if df1h is None:
        df1h = resample_ohlc(df5, "1h")
    f4h = resample_ohlc(df1h, "4h")
    return {
        "5min": add_indicators(df5),
        "15min": add_indicators(f15),
        "1h": add_indicators(df1h),
        "4h": add_indicators(f4h),
    }


def slice_frames(frames: dict, t: pd.Timestamp) -> dict:
    return {k: completed(v, PERIOD[k], t) for k, v in frames.items()}


def in_session(t: pd.Timestamp, cfg: Config) -> bool:
    return t.weekday() < 5 and cfg.session_start_utc <= t.hour < cfg.session_end_utc


def _trend(row, fast: str, slow: str) -> int:
    if row[fast] > row[slow] and row["close"] > row[slow]:
        return 1
    if row[fast] < row[slow] and row["close"] < row[slow]:
        return -1
    return 0


def _name(d: int) -> str:
    return {1: "up", -1: "down", 0: "mixed"}[d]


def lot_size(dist: float, cfg: Config) -> tuple[float, float]:
    """Returns (lots, actual dollars at risk) so a stop-out loses about risk_pct of the balance."""
    risk_usd = cfg.account_balance * cfg.risk_pct / 100
    lots = math.floor(risk_usd / (dist * cfg.contract_size) * 100) / 100
    lots = min(max(lots, cfg.min_lot), cfg.max_lot)
    return lots, round(lots * dist * cfg.contract_size, 2)


def evaluate(fr: dict, t: pd.Timestamp, cfg: Config):
    """fr = frames already cut at time t. Returns (signal or None, context dict)."""
    f5, f15, f1h, f4h = fr["5min"], fr["15min"], fr["1h"], fr["4h"]
    ctx = {"time": t.isoformat(), "note": ""}
    if len(f5) < 30 or len(f15) < 60 or len(f1h) < 210 or len(f4h) < 55:
        ctx["note"] = "Not enough price history yet"
        return None, ctx

    b5, b15, b1h, b4h = f5.iloc[-1], f15.iloc[-1], f1h.iloc[-1], f4h.iloc[-1]
    t4h, t1h = _trend(b4h, "ema20", "ema50"), _trend(b1h, "ema50", "ema200")
    atr15 = float(b15["atr"])
    ctx.update(price=round(float(b5["close"]), 2), trend_4h=_name(t4h), trend_1h=_name(t1h),
               atr_15m=round(atr15, 2))

    if not in_session(t, cfg):
        ctx["note"] = "Outside London/New York session"
        return None, ctx
    if t4h == 0 or t4h != t1h:
        ctx["note"] = "4H and 1H trends do not agree, no trade"
        return None, ctx
    d = t4h  # 1 = long, -1 = short

    ratio = atr15 / float(b15["atr_med"]) if b15["atr_med"] and b15["atr_med"] > 0 else 1.0
    if not (cfg.atr_ratio_min <= ratio <= cfg.atr_ratio_max):
        ctx["note"] = "Volatility outside the normal range"
        return None, ctx

    # 15M pullback into the EMA20 zone, and price resuming the trend
    w = f15.iloc[-cfg.pullback_bars:]
    if d == 1:
        touched = bool((w["low"] <= w["ema20"] + 0.25 * atr15).any())
        resumed = b15["close"] > b15["ema20"] and b15["close"] > b15["ema50"]
        extended = (b15["close"] - b15["ema20"]) > cfg.max_chase_atr * atr15
    else:
        touched = bool((w["high"] >= w["ema20"] - 0.25 * atr15).any())
        resumed = b15["close"] < b15["ema20"] and b15["close"] < b15["ema50"]
        extended = (b15["ema20"] - b15["close"]) > cfg.max_chase_atr * atr15
    if not (touched and resumed) or extended:
        ctx["note"] = "Trend is " + _name(d) + ", waiting for a pullback to the 15M EMA"
        return None, ctx

    # 5M trigger candle
    trigger = (b5["close"] > b5["open"] and b5["close"] > b5["ema20"]) if d == 1 else \
              (b5["close"] < b5["open"] and b5["close"] < b5["ema20"])
    if not trigger:
        ctx["note"] = "Pullback found, waiting for a 5M trigger candle"
        return None, ctx

    # Points score (hard rules passed = 60 points, soft confirmations add up to 40)
    score = 60
    reasons = [
        f"4H trend {_name(t4h)} (EMA20 vs EMA50) and 1H trend {_name(t1h)} (EMA50 vs EMA200) agree",
        "15M pulled back to the EMA20 zone and closed back in the trend direction",
        "5M trigger candle closed in the trade direction above/below its EMA20",
    ]
    prev15 = f15.iloc[-2]
    rsi_ok = (45 < b15["rsi"] < 70 and b15["rsi"] > prev15["rsi"]) if d == 1 else \
             (30 < b15["rsi"] < 55 and b15["rsi"] < prev15["rsi"])
    if rsi_ok:
        score += 15
        reasons.append(f"15M RSI {b15['rsi']:.0f} is turning with the trend")
    macd_ok = (b15["macdh"] > prev15["macdh"]) if d == 1 else (b15["macdh"] < prev15["macdh"])
    if macd_ok:
        score += 15
        reasons.append("15M MACD momentum is turning with the trend")
    if 0.8 <= ratio <= 1.6:
        score += 10
        reasons.append(f"Volatility is normal (ATR ratio {ratio:.2f})")
    if score < cfg.min_confidence:
        ctx["note"] = f"Setup found but confidence {score} is below {cfg.min_confidence}"
        return None, ctx

    entry = float(b5["close"])
    swing = float(w["low"].min() if d == 1 else w["high"].max())
    if d == 1:
        sl = min(swing - 0.25 * atr15, entry - cfg.sl_atr_min * atr15)
        sl = max(sl, entry - cfg.sl_atr_max * atr15)
    else:
        sl = max(swing + 0.25 * atr15, entry + cfg.sl_atr_min * atr15)
        sl = min(sl, entry + cfg.sl_atr_max * atr15)
    dist = abs(entry - sl)
    tp = entry + d * cfg.rr * dist
    lots, risk_usd = lot_size(dist, cfg)

    sig = {
        "time": t.isoformat(),
        "direction": "BUY" if d == 1 else "SELL",
        "entry": round(entry, 2), "sl": round(sl, 2), "tp": round(tp, 2),
        "stop_distance": round(dist, 2), "rr": cfg.rr,
        "lot": lots, "risk_usd": risk_usd,
        "confidence": int(score), "reasons": reasons,
    }
    ctx["note"] = "Signal generated"
    return sig, ctx
