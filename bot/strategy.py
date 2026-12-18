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
    raw_sl = swing - 0.25 * atr15 if d == 1 else swing + 0.25 * atr15
    sig = make_signal(d, entry, raw_sl, atr15, t, cfg, "pullback", score, reasons)
    ctx["note"] = "Signal generated"
    return sig, ctx


def make_signal(d: int, entry: float, raw_sl: float, atr15: float, t: pd.Timestamp,
                cfg: Config, strategy: str, score: int, reasons: list) -> dict:
    """Clamp the stop to 1-3 ATR, set take profit by the risk:reward ratio, size the position."""
    if d == 1:
        sl = min(raw_sl, entry - cfg.sl_atr_min * atr15)
        sl = max(sl, entry - cfg.sl_atr_max * atr15)
    else:
        sl = max(raw_sl, entry + cfg.sl_atr_min * atr15)
        sl = min(sl, entry + cfg.sl_atr_max * atr15)
    dist = abs(entry - sl)
    tp = entry + d * cfg.rr * dist
    lots, risk_usd = lot_size(dist, cfg)
    return {
        "time": t.isoformat(), "strategy": strategy,
        "direction": "BUY" if d == 1 else "SELL",
        "entry": round(entry, 2), "sl": round(sl, 2), "tp": round(tp, 2),
        "stop_distance": round(dist, 2), "rr": cfg.rr,
        "lot": lots, "risk_usd": risk_usd,
        "confidence": int(score), "reasons": reasons,
    }


def evaluate_london_breakout(fr: dict, t: pd.Timestamp, cfg: Config):
    """Trade the FIRST 15M close outside the Asian range (00:00-07:00 UTC) during the London morning."""
    f5, f15, f1h = fr["5min"], fr["15min"], fr["1h"]
    ctx = {"time": t.isoformat(), "note": ""}
    if len(f5) < 30 or len(f15) < 60 or len(f1h) < 210:
        ctx["note"] = "Not enough price history yet"
        return None, ctx
    b5, b15, b1h = f5.iloc[-1], f15.iloc[-1], f1h.iloc[-1]
    atr15 = float(b15["atr"])
    t1h = _trend(b1h, "ema50", "ema200")
    ctx.update(price=round(float(b5["close"]), 2), trend_1h=_name(t1h), atr_15m=round(atr15, 2))

    day = t.normalize()
    if t.weekday() >= 5:
        ctx["note"] = "Weekend"
        return None, ctx
    asian = f5[(f5.index >= day) & (f5.index < day + pd.Timedelta(hours=7))]
    if len(asian) < 60:
        ctx["note"] = "No Asian range yet"
        return None, ctx
    hi, lo = float(asian["high"].max()), float(asian["low"].min())
    ctx.update(asian_high=round(hi, 2), asian_low=round(lo, 2))
    ratio = (hi - lo) / atr15 if atr15 > 0 else 0
    if not (cfg.bo_range_min_atr <= ratio <= cfg.bo_range_max_atr):
        ctx["note"] = "Asian range too small or too large today"
        return None, ctx

    today = f15[f15.index >= day + pd.Timedelta(hours=7)]
    buf = cfg.bo_buffer_atr * atr15
    out = today[(today["close"] > hi + buf) | (today["close"] < lo - buf)]
    if out.empty:
        ctx["note"] = "Waiting for a breakout of the Asian range"
        return None, ctx
    first, first_end = out.iloc[0], out.index[0] + PERIOD["15min"]
    if first_end > day + pd.Timedelta(hours=cfg.bo_end_hour):
        ctx["note"] = "Breakout came too late in the session"
        return None, ctx
    if t - first_end > pd.Timedelta(minutes=30):
        ctx["note"] = "Today's breakout already happened earlier"
        return None, ctx

    d = 1 if first["close"] > hi else -1
    entry = float(b5["close"])
    edge = hi if d == 1 else lo
    if d * (entry - edge) > cfg.bo_max_chase_atr * atr15:
        ctx["note"] = "Price already ran too far from the range"
        return None, ctx
    if cfg.bo_trend_filter and t1h != d:
        ctx["note"] = "Breakout goes against the 1H trend"
        return None, ctx

    score = 60
    reasons = [f"First 15M close {'above' if d == 1 else 'below'} the Asian range ({lo:.2f} - {hi:.2f})"]
    if t1h == d:
        score += 20
        reasons.append("1H trend agrees with the breakout")
    body = abs(first["close"] - first["open"]) / max(first["high"] - first["low"], 1e-9)
    if body > 0.5:
        score += 10
        reasons.append("Strong breakout candle (large body)")
    if 3 <= ratio <= 10:
        score += 10
        reasons.append(f"Asian range is a normal size ({ratio:.1f} x ATR)")
    sig = make_signal(d, entry, (hi + lo) / 2, atr15, t, cfg, "london_breakout", score, reasons)
    ctx["note"] = "Signal generated"
    return sig, ctx


# name -> (function, max signals per day). None means no daily cap.
STRATEGIES = {
    "pullback": (evaluate, None),
    "london_breakout": (evaluate_london_breakout, 1),
}
