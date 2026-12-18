"""Live signal engine. Run by GitHub Actions every 15 minutes.

    python -m bot.signal_engine                 (needs TWELVEDATA_API_KEY)
    python -m bot.signal_engine --csv file.csv  (offline test using a 5M CSV)
"""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path

import pandas as pd

from .config import Config
from .data import PERIOD, completed, fetch_twelvedata, load_csv
from .notify import closed_text, new_signal_text, send
from .simulate import resolve
from .strategy import STRATEGIES, build_frames, slice_frames

OUT = Path(__file__).resolve().parent.parent / "docs" / "signals.json"
MAX_HISTORY = 300


def load_state(path: Path) -> dict:
    if path.exists():
        try:
            return json.loads(path.read_text())
        except Exception:
            pass
    return {"history": []}


def update_open_signals(history: list, df5: pd.DataFrame, cfg: Config) -> list:
    """Closes finished signals. Returns alert texts for the ones that just ended."""
    events = []
    for s in history:
        if s.get("status") != "open":
            continue
        res = resolve(df5, s["direction"], s["entry"], s["sl"], s["tp"], pd.Timestamp(s["time"]), cfg)
        if res:
            s.update(res)
            events.append(closed_text(s))
    return events


def daily_loss_hit(history: list, t: pd.Timestamp, cfg: Config) -> bool:
    day = t.strftime("%Y-%m-%d")
    lost = sum(s.get("r", 0) for s in history
               if s.get("status") in ("tp", "sl", "expired") and s["time"].startswith(day))
    return lost <= -(cfg.daily_loss_limit_pct / cfg.risk_pct)


def run(df5: pd.DataFrame, df1h: pd.DataFrame | None, now: pd.Timestamp, cfg: Config, state: dict) -> dict:
    t = now.floor("5min")
    df5 = completed(df5, PERIOD["5min"], t)
    if df1h is not None:
        df1h = completed(df1h, PERIOD["1h"], t)
    history = state.get("history", [])
    events = update_open_signals(history, df5, cfg)

    frames = slice_frames(build_frames(df5, df1h), t)
    sig, ctx = None, {"time": t.isoformat(), "note": ""}
    day = t.strftime("%Y-%m-%d")
    for name in cfg.strategies:
        fn, max_per_day = STRATEGIES[name]
        s_sig, s_ctx = fn(frames, t, cfg)
        if name == cfg.strategies[0] or s_sig:
            ctx = s_ctx  # dashboard shows the first strategy's market view unless another fires
        if not s_sig:
            continue
        today = sum(1 for h in history if h.get("strategy") == name and h["time"].startswith(day))
        if any(h.get("status") == "open" and h.get("strategy") == name for h in history):
            ctx["note"] = f"{name}: a signal is already open, waiting for it to finish"
        elif daily_loss_hit(history, t, cfg):
            ctx["note"] = f"Daily loss limit ({cfg.daily_loss_limit_pct}%) reached, signals paused"
        elif max_per_day and today >= max_per_day:
            ctx["note"] = f"{name}: daily signal already used"
        else:
            sig = s_sig
            break
    if sig:
        sig["id"] = t.strftime("%Y%m%d%H%M")
        sig["status"] = "open"
        history.append(sig)
        events.append(new_signal_text(sig))

    state["_events"] = events  # alert texts, removed before saving
    state["history"] = history[-MAX_HISTORY:]
    state["updated"] = now.isoformat()
    state["market"] = ctx
    state["latest"] = sig or next((h for h in reversed(history) if h.get("status") == "open"), None)
    state["account"] = {"balance": cfg.account_balance, "risk_pct": cfg.risk_pct, "mode": "DEMO / signals only"}
    return state


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", help="5M CSV for an offline run")
    ap.add_argument("--out", default=str(OUT))
    args = ap.parse_args()
    cfg = Config()
    out = Path(args.out)

    if args.csv:
        df5, df1h = load_csv(args.csv), None
        now = df5.index[-1] + pd.Timedelta(minutes=5)
    else:
        key = os.environ["TWELVEDATA_API_KEY"]
        df5 = fetch_twelvedata(cfg.symbol, "5min", 1500, key)
        df1h = fetch_twelvedata(cfg.symbol, "1h", 500, key)
        now = pd.Timestamp.now(tz="UTC")

    state = run(df5, df1h, now, cfg, load_state(out))
    out.parent.mkdir(parents=True, exist_ok=True)
    for text in state.pop("_events", []):
        send(text)
    tmp = out.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2))
    tmp.replace(out)
    print(state["market"].get("note"), "|", "latest:", state["latest"])


if __name__ == "__main__":
    main()
