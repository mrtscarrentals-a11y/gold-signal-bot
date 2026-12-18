"""Run with:  python -m tests.test_bot   (or pytest)"""
import json
import tempfile
from pathlib import Path

import pandas as pd

from bot.backtest import run_all, run_backtest
from bot.config import Config
from bot.data import PERIOD, completed, load_csv, resample_ohlc
from bot.signal_engine import run
from bot.strategy import STRATEGIES, build_frames, evaluate, lot_size, slice_frames
from tests.synth import make_5m


def test_lot_size():
    cfg = Config()  # $10,000 at 1% = $100 risk
    lots, risk = lot_size(5.0, cfg)  # $5 stop -> 0.20 lots -> $100
    assert lots == 0.20 and abs(risk - 100) < 0.01
    lots, risk = lot_size(7.3, cfg)
    assert lots == 0.13 and risk <= 100


def test_completed_bars_only():
    df5 = make_5m(5)
    f15 = resample_ohlc(df5, "15min")
    t = pd.Timestamp("2026-01-07 10:07", tz="UTC")
    c = completed(f15, PERIOD["15min"], t)
    assert c.index[-1] + PERIOD["15min"] <= t
    assert c.index[-1] == pd.Timestamp("2026-01-07 09:45", tz="UTC")


def test_no_lookahead():
    """A signal at time t must be identical if all data after t is deleted."""
    df5 = make_5m(40)
    cfg = Config()
    full = build_frames(df5)
    times = (full["15min"].index + pd.Timedelta(minutes=15))[300:]
    for name, (fn, _) in STRATEGIES.items():
        checked = 0
        for t in times[::3]:
            a, _ = fn(slice_frames(full, t), t, cfg)
            cut = df5[df5.index < t]
            b, _ = fn(slice_frames(build_frames(cut), t), t, cfg)
            assert (a is None) == (b is None), (name, t)
            if a:
                assert a["entry"] == b["entry"] and a["sl"] == b["sl"] and a["tp"] == b["tp"]
                checked += 1
        print(name, "signals compared:", checked)
        assert checked > 0


def test_backtest_and_engine_run():
    df5 = make_5m(60)
    cfg = Config()
    res = run_backtest(df5, cfg)
    s = res["stats"]
    print("backtest on FAKE data:", s)
    assert s["trades"] > 0
    for tr in res["trades"]:
        assert tr["tp"] != tr["sl"] and tr["status"] in ("tp", "sl", "expired")
        risk = abs(tr["entry"] - tr["sl"])
        reward = abs(tr["tp"] - tr["entry"])
        assert abs(reward / risk - cfg.rr) < 0.02

    # live engine, offline: run twice at different times, state carried over
    with tempfile.TemporaryDirectory() as d:
        state = {"history": []}
        for end in (df5.index[3000], df5.index[-1]):
            now = end + pd.Timedelta(minutes=5)
            state = run(df5[df5.index <= end], None, now, cfg, state)
        json.dumps(state)  # must be serialisable
        assert "market" in state and "history" in state


def test_breakout_and_run_all():
    df5 = make_5m(60)
    res = run_all(df5, Config())
    for name, r in res["strategies"].items():
        print(name, r["stats"].get("trades"), "train", r["train"].get("trades"), "test", r["test"].get("trades"))
    bo = res["strategies"]["london_breakout"]
    assert bo["stats"]["trades"] > 5
    days = [x["time"][:10] for x in bo["trades"]]
    assert len(days) == len(set(days)), "more than one breakout trade in a day"
    for x in bo["trades"]:
        assert 7 <= int(x["time"][11:13]) <= 11


def test_alert_events(monkeypatch=None):
    """New signals and closed trades produce alert texts, and nothing leaks into the saved file."""
    import bot.signal_engine as eng
    sent = []
    eng.send = sent.append
    df5 = make_5m(60)
    cfg = Config()
    state = {"history": []}
    texts = []
    for end in df5.index[400::36]:  # step through the data like repeated live runs
        state = run(df5[df5.index <= end], None, end + pd.Timedelta(minutes=5), cfg, state)
        texts += state.pop("_events")
    assert any(x.startswith(("🟢", "🔴")) for x in texts), "no new-signal alert produced"
    assert any(x.startswith(("✅", "❌", "⏱")) for x in texts), "no closed-trade alert produced"
    assert "_events" not in state


def test_csv_formats():
    df5 = make_5m(3).iloc[:50]
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "ours.csv"
        out = df5.copy()
        out.index.name = "time"
        out.to_csv(p)
        assert len(load_csv(str(p))) == 50

        p2 = Path(d) / "mt5.csv"  # MetaTrader export style
        mt = pd.DataFrame({
            "<DATE>": df5.index.strftime("%Y.%m.%d"), "<TIME>": df5.index.strftime("%H:%M:%S"),
            "<OPEN>": df5["open"].values, "<HIGH>": df5["high"].values,
            "<LOW>": df5["low"].values, "<CLOSE>": df5["close"].values,
        })
        mt.to_csv(p2, sep="\t", index=False)
        got = load_csv(str(p2))
        assert len(got) == 50 and got.index[0] == df5.index[0]

        p3 = Path(d) / "duka.csv"  # Dukascopy style
        du = pd.DataFrame({
            "Gmt time": df5.index.strftime("%d.%m.%Y %H:%M:%S.000"),
            "Open": df5["open"].values, "High": df5["high"].values,
            "Low": df5["low"].values, "Close": df5["close"].values,
        })
        du.to_csv(p3, index=False)
        got = load_csv(str(p3))
        assert len(got) == 50 and got.index[0] == df5.index[0]


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
