"""Top-down XAUUSD strategy.

4H + 1H decide the trend, the 15M finds a pullback into the EMA zone, the 5M gives the trigger.
Rules decide whether there is a trade; the points score is shown as the confidence number.
"""
from __future__ import annotations
import math
import numpy as np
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


def _range_breakout(fr: dict, t: pd.Timestamp, cfg: Config, name: str, rs: pd.Timestamp,
                    re: pd.Timestamp, we: pd.Timestamp, rmin: float, rmax: float):
    """Trade the FIRST 15M close outside the range formed between rs and re, if it closes before we."""
    f5, f15, f1h = fr["5min"], fr["15min"], fr["1h"]
    ctx = {"time": t.isoformat(), "note": ""}
    if len(f5) < 30 or len(f15) < 60 or len(f1h) < 210:
        ctx["note"] = "Not enough price history yet"
        return None, ctx
    b5, b15, b1h = f5.iloc[-1], f15.iloc[-1], f1h.iloc[-1]
    atr15 = float(b15["atr"])
    t1h = _trend(b1h, "ema50", "ema200")
    ctx.update(price=round(float(b5["close"]), 2), trend_1h=_name(t1h), atr_15m=round(atr15, 2))

    if t.weekday() >= 5:
        ctx["note"] = "Weekend"
        return None, ctx
    if t < re:
        ctx["note"] = "Range still forming"
        return None, ctx
    rng5 = f5[(f5.index >= rs) & (f5.index < re)]
    if len(rng5) < 0.8 * (re - rs) / PERIOD["5min"]:
        ctx["note"] = "No range data for today"
        return None, ctx
    hi, lo = float(rng5["high"].max()), float(rng5["low"].min())
    ctx.update(range_high=round(hi, 2), range_low=round(lo, 2))
    ratio = (hi - lo) / atr15 if atr15 > 0 else 0
    if not (rmin <= ratio <= rmax):
        ctx["note"] = "Range too small or too large today"
        return None, ctx

    after = f15[f15.index >= re]
    buf = cfg.bo_buffer_atr * atr15
    out = after[(after["close"] > hi + buf) | (after["close"] < lo - buf)]
    if out.empty:
        ctx["note"] = "Waiting for a breakout of the range"
        return None, ctx
    first, first_end = out.iloc[0], out.index[0] + PERIOD["15min"]
    if first_end > we:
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
    reasons = [f"First 15M close {'above' if d == 1 else 'below'} the range ({lo:.2f} - {hi:.2f})"]
    if t1h == d:
        score += 20
        reasons.append("1H trend agrees with the breakout")
    body = abs(first["close"] - first["open"]) / max(first["high"] - first["low"], 1e-9)
    if body > 0.5:
        score += 10
        reasons.append("Strong breakout candle (large body)")
    if 3 <= ratio <= 10:
        score += 10
        reasons.append(f"Range is a normal size ({ratio:.1f} x ATR)")
    sig = make_signal(d, entry, (hi + lo) / 2, atr15, t, cfg, name, score, reasons)
    ctx["note"] = "Signal generated"
    return sig, ctx


def evaluate_london_breakout(fr: dict, t: pd.Timestamp, cfg: Config):
    """Asian range (00:00-07:00 UTC), breakout must close by bo_end_hour UTC."""
    day = t.normalize()
    return _range_breakout(fr, t, cfg, "london_breakout", day, day + pd.Timedelta(hours=7),
                           day + pd.Timedelta(hours=cfg.bo_end_hour), cfg.bo_range_min_atr, cfg.bo_range_max_atr)


def _et(date: str, hhmm: str) -> pd.Timestamp:
    return pd.Timestamp(f"{date} {hhmm}").tz_localize("America/New_York").tz_convert("UTC")


def evaluate_ny_orb(fr: dict, t: pd.Timestamp, cfg: Config):
    """New York opening range breakout. Times are New York time, so daylight saving is handled."""
    date = t.strftime("%Y-%m-%d")
    rs = _et(date, cfg.orb_open_et)
    re = rs + pd.Timedelta(minutes=cfg.orb_range_min)
    we = _et(date, cfg.orb_end_et)
    return _range_breakout(fr, t, cfg, "ny_orb", rs, re, we, cfg.orb_range_min_atr, cfg.orb_range_max_atr)


def _swing_idx(x: np.ndarray, k: int, high: bool) -> list:
    out = []
    for i in range(k, len(x) - k):
        seg = x[i - k:i + k + 1]
        ext = seg.max() if high else seg.min()
        if x[i] == ext and (seg == ext).sum() == 1:
            out.append(i)
    return out


def _icc_setup(h: np.ndarray, l: np.ndarray, c: np.ndarray, cfg: Config):
    """Long-side ICC on 15M arrays (shorts are handled by negating the series).
    Returns (pullback_low, depth) or None."""
    n, k = len(h), cfg.icc_swing_k
    best = None  # (break position, swing position)
    for s in _swing_idx(h, k, True):
        after = np.nonzero(c[s + 1:] > h[s])[0]
        if len(after) == 0:
            continue
        j = s + 1 + int(after[0])
        if best is None or j > best[0]:
            best = (j, s)
    if best is None:
        return None
    j, s = best
    if j < n - cfg.icc_max_age or j > n - 3:
        return None
    leg_low = l[s:j + 1].min()
    peak_pos = j + int(np.argmax(h[j:]))
    if peak_pos >= n - 1:
        return None  # still making new highs, no correction yet
    peak = h[peak_pos]
    pb_low = l[peak_pos:].min()
    if pb_low <= leg_low or peak <= leg_low:
        return None
    depth = (peak - pb_low) / (peak - leg_low)
    if not (cfg.icc_depth_min <= depth <= cfg.icc_depth_max):
        return None
    return float(pb_low), float(depth)


def evaluate_icc(fr: dict, t: pd.Timestamp, cfg: Config):
    f5, f15, f1h, f4h = fr["5min"], fr["15min"], fr["1h"], fr["4h"]
    ctx = {"time": t.isoformat(), "note": ""}
    if len(f5) < 30 or len(f15) < 60 or len(f1h) < 210 or len(f4h) < 55:
        ctx["note"] = "Not enough price history yet"
        return None, ctx
    b5, b15, b1h, b4h = f5.iloc[-1], f15.iloc[-1], f1h.iloc[-1], f4h.iloc[-1]
    t1h, t4h = _trend(b1h, "ema50", "ema200"), _trend(b4h, "ema20", "ema50")
    atr15 = float(b15["atr"])
    ctx.update(price=round(float(b5["close"]), 2), trend_4h=_name(t4h), trend_1h=_name(t1h),
               atr_15m=round(atr15, 2))
    if not in_session(t, cfg):
        ctx["note"] = "Outside London/New York session"
        return None, ctx
    d = t1h
    if d == 0 or t4h == -d:
        ctx["note"] = "1H trend unclear or 4H trend disagrees, no trade"
        return None, ctx

    w = f15.iloc[-cfg.icc_window:]
    h, l, c = w["high"].values, w["low"].values, w["close"].values
    setup = _icc_setup(h, l, c, cfg) if d == 1 else _icc_setup(-l, -h, -c, cfg)
    if setup is None:
        ctx["note"] = "Trend is " + _name(d) + ", no indication + correction setup yet"
        return None, ctx
    pb_ext, depth = setup
    pb_ext = pb_ext if d == 1 else -pb_ext  # back to real prices (pullback low or high)

    m = cfg.icc_micro_bars
    prev = f5.iloc[-(m + 1):-1]
    if d == 1:
        trig = b5["close"] > prev["high"].max() and b5["close"] > b5["open"] and b5["close"] > b5["ema20"]
    else:
        trig = b5["close"] < prev["low"].min() and b5["close"] < b5["open"] and b5["close"] < b5["ema20"]
    if not trig:
        ctx["note"] = "Correction found, waiting for the 5M continuation trigger"
        return None, ctx

    score = 60
    reasons = [
        f"1H trend {_name(t1h)}; 4H trend is not against it",
        "15M broke a swing level (indication), then pulled back " + f"{depth * 100:.0f}% of the leg (correction)",
        "5M closed beyond its recent range in the trend direction (continuation)",
    ]
    if t4h == d:
        score += 15
        reasons.append("4H trend also agrees")
    if 0.382 <= depth <= 0.618:
        score += 15
        reasons.append("Pullback depth is in the classic 38-62% zone")
    if (d == 1 and b15["rsi"] > 50) or (d == -1 and b15["rsi"] < 50):
        score += 10
        reasons.append("15M RSI is on the trend side of 50")
    entry = float(b5["close"])
    raw_sl = pb_ext - 0.25 * atr15 if d == 1 else pb_ext + 0.25 * atr15
    sig = make_signal(d, entry, raw_sl, atr15, t, cfg, "icc", score, reasons)
    ctx["note"] = "Signal generated"
    return sig, ctx


# name -> (function, max signals per day). None means no daily cap.
STRATEGIES = {
    "pullback": (evaluate, None),
    "london_breakout": (evaluate_london_breakout, 1),
    "ny_orb": (evaluate_ny_orb, 1),
    "icc": (evaluate_icc, 2),
}
