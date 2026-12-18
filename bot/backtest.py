"""Backtest the strategy on a 5M CSV.

    python -m bot.backtest data/xauusd_5m.csv --out docs/backtest.json

A signal is looked for at every 15-minute boundary using only candles that had closed by then.
One trade at a time. Costs: the spread in Config.spread is charged on every trade.
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from .config import Config
from .data import load_csv
from .simulate import resolve
from .strategy import build_frames, evaluate, slice_frames


def run_backtest(df5: pd.DataFrame, cfg: Config) -> dict:
    frames = build_frames(df5)
    f15 = frames["15min"]
    times = (f15.index + pd.Timedelta(minutes=15))[60:]  # 15M bar end times after warm-up
    trades, busy_until, day, day_r = [], None, None, 0.0
    limit_r = cfg.daily_loss_limit_pct / cfg.risk_pct

    for t in times:
        if busy_until is not None and t < busy_until:
            continue
        d = t.strftime("%Y-%m-%d")
        if d != day:
            day, day_r = d, 0.0
        if day_r <= -limit_r:
            continue
        sig, _ = evaluate(slice_frames(frames, t), t, cfg)
        if not sig:
            continue
        res = resolve(df5, sig["direction"], sig["entry"], sig["sl"], sig["tp"], t, cfg)
        if res is None:  # ran out of data before the trade finished
            break
        busy_until = pd.Timestamp(res["exit_time"])
        day_r += res["r"]
        trades.append({"time": sig["time"], "direction": sig["direction"], "entry": sig["entry"],
                       "sl": sig["sl"], "tp": sig["tp"], "confidence": sig["confidence"], **res})

    return {"stats": stats(trades, cfg), "trades": trades,
            "range": {"from": df5.index[0].isoformat(), "to": df5.index[-1].isoformat()}}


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


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("csv")
    ap.add_argument("--out", default="docs/backtest.json")
    args = ap.parse_args()
    cfg = Config()
    result = run_backtest(load_csv(args.csv), cfg)
    result["trades"] = result["trades"][-300:]
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(result, indent=2))
    print(json.dumps(result["stats"], indent=2))


if __name__ == "__main__":
    main()
