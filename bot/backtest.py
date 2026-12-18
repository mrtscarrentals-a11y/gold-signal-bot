"""Backtest every strategy on a 5M CSV, including an honest train/test split.

    python -m bot.backtest data/xauusd_5m.csv --out docs/backtest.json

A signal is looked for at every 15-minute boundary using only candles that had closed by then.
One trade at a time. The spread in Config.spread is charged on every trade.
Stats are shown for all data, the first two thirds (train) and the last third (test).
"""
from __future__ import annotations
import argparse
import json
from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd

from .config import Config
from .data import load_csv
from .simulate import resolve
from .strategy import STRATEGIES, build_frames, slice_frames


def run_backtest(df5: pd.DataFrame, cfg: Config, strategy: str = "pullback", frames: dict | None = None) -> dict:
    fn, max_per_day = STRATEGIES[strategy]
    frames = frames or build_frames(df5)
    f15 = frames["15min"]
    times = (f15.index + pd.Timedelta(minutes=15))[60:]  # 15M bar end times after warm-up
    trades, busy_until, day, day_r, day_n = [], None, None, 0.0, 0
    limit_r = cfg.daily_loss_limit_pct / cfg.risk_pct

    for t in times:
        if busy_until is not None and t < busy_until:
            continue
        d = t.strftime("%Y-%m-%d")
        if d != day:
            day, day_r, day_n = d, 0.0, 0
        if day_r <= -limit_r or (max_per_day and day_n >= max_per_day):
            continue
        sig, _ = fn(slice_frames(frames, t), t, cfg)
        if not sig:
            continue
        res = resolve(df5, sig["direction"], sig["entry"], sig["sl"], sig["tp"], t, cfg)
        if res is None:  # ran out of data before the trade finished
            break
        busy_until = pd.Timestamp(res["exit_time"])
        day_r += res["r"]
        day_n += 1
        trades.append({"time": sig["time"], "direction": sig["direction"], "entry": sig["entry"],
                       "sl": sig["sl"], "tp": sig["tp"], "confidence": sig["confidence"], **res})
    return {"stats": stats(trades, cfg), "trades": trades}


def split_stats(trades: list, cut: pd.Timestamp, cfg: Config) -> dict:
    train = [x for x in trades if pd.Timestamp(x["time"]) < cut]
    test = [x for x in trades if pd.Timestamp(x["time"]) >= cut]
    return {"train": stats(train, cfg), "test": stats(test, cfg)}


def stats(trades: list, cfg: Config) -> dict:
    if not trades:
        return {"trades": 0}
    r = np.array([x["r"] for x in trades])
    wins, losses = r[r > 0], r[r <= 0]
    curve = np.cumsum(r)
    dd = float((np.maximum.accumulate(np.maximum(curve, 0)) - curve).max())
    bal = cfg.account_balance
    for x in r:
        bal *= 1 + cfg.risk_pct / 100 * x
    return {
        "trades": int(len(r)),
        "win_rate_pct": round(float((r > 0).mean() * 100), 1),
        "avg_r": round(float(r.mean()), 3),
        "total_r": round(float(r.sum()), 1),
        "profit_factor": round(float(wins.sum() / -losses.sum()), 2) if losses.sum() < 0 else None,
        "max_drawdown_r": round(dd, 1),
        "buys": sum(1 for x in trades if x["direction"] == "BUY"),
        "sells": sum(1 for x in trades if x["direction"] == "SELL"),
        "start_balance": cfg.account_balance,
        "end_balance_at_risk_pct": round(float(bal), 2),
    }


def variants(cfg: Config) -> dict:
    """name -> (strategy function name, config). Keep this list short, every extra variant is a chance to fool ourselves."""
    return {
        "pullback": ("pullback", cfg),
        "london_breakout": ("london_breakout", cfg),
        "london_breakout_1h_trend": ("london_breakout", replace(cfg, bo_trend_filter=True)),
        "ny_orb": ("ny_orb", cfg),
        "icc": ("icc", cfg),
    }


def run_all(df5: pd.DataFrame, cfg: Config) -> dict:
    frames = build_frames(df5)
    span = df5.index[-1] - df5.index[0]
    cut = df5.index[0] + span * 2 / 3
    out = {}
    for name, (strat, c) in variants(cfg).items():
        res = run_backtest(df5, c, strat, frames)
        res.update(split_stats(res["trades"], cut, c))
        res["trades"] = res["trades"][-300:]
        out[name] = res
    return {"range": {"from": df5.index[0].isoformat(), "to": df5.index[-1].isoformat(),
                      "split": cut.isoformat()}, "strategies": out}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("csv")
    ap.add_argument("--out", default="docs/backtest.json")
    args = ap.parse_args()
    result = run_all(load_csv(args.csv), Config())
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(result, indent=2))
    for name, res in result["strategies"].items():
        print(name)
        for k in ("stats", "train", "test"):
            s = res[k]
            print(f"  {k:6}", {x: s.get(x) for x in ("trades", "win_rate_pct", "total_r", "avg_r", "profit_factor")})


if __name__ == "__main__":
    main()
