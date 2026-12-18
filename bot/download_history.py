"""Download months of XAU/USD 5M candles from Twelve Data (free plan: 8 requests/minute).

    python -m bot.download_history --months 6 --out data/xauusd_5m.csv
"""
import argparse
import os
import time
from pathlib import Path

import pandas as pd

from .config import Config
from .data import fetch_twelvedata


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--months", type=float, default=6)
    ap.add_argument("--out", default="data/xauusd_5m.csv")
    args = ap.parse_args()
    key = os.environ["TWELVEDATA_API_KEY"]
    cfg = Config()

    target = pd.Timestamp.now(tz="UTC") - pd.Timedelta(days=30.5 * args.months)
    parts, end = [], None
    for _ in range(60):  # safety cap
        df = fetch_twelvedata(cfg.symbol, "5min", 5000, key, end_date=end)
        if df.empty:
            break
        parts.append(df)
        oldest = df.index[0]
        print(f"got {len(df)} bars back to {oldest}")
        if oldest <= target:
            break
        end = (oldest - pd.Timedelta(seconds=1)).strftime("%Y-%m-%d %H:%M:%S")
        time.sleep(9)  # stay under 8 requests per minute
    full = pd.concat(parts).sort_index()
    full = full[~full.index.duplicated(keep="last")]
    full = full[full.index >= target]
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    full.index.name = "time"
    full.to_csv(args.out)
    print(f"saved {len(full)} bars to {args.out}")


if __name__ == "__main__":
    main()
