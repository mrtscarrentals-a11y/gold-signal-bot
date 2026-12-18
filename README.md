# gold-signal-bot

Rule-based trade signals for XAUUSD (gold), with a web dashboard. Demo and learning use only. It does not place trades.

## Strategies running live (both on demo)

**London breakout** (about 3-7 AM Barbados time)
1. The Asian-session range is 00:00-07:00 UTC.
2. The first 15M candle that closes outside that range before 11:00 UTC gives the direction.

**New York opening range breakout** (about 9-11 AM Barbados time)
1. The opening range is the first 30 minutes after 08:00 New York time (daylight saving is handled).
2. The first 15M candle that closes outside that range before 11:00 New York time gives the direction.

Both: one trade per day per strategy, one open signal per strategy. Stop loss near the middle of the range (clamped to 1-3x ATR),
take profit 1.5x the stop distance. Lot size is calculated so a stop-out loses about 1% of the $10,000 demo balance (1.00 lot = 100 oz).
Signals pause after a 3% daily loss.

Trend pullback and ICC are in the code and the backtest but switched off. Every setting is in `bot/config.py`.

## Setup

1. Add your Twelve Data key: GitHub repo > Settings > Secrets and variables > Actions > New repository secret, name `TWELVEDATA_API_KEY`.
2. Actions tab > **Backtest** > Run workflow. Check `docs/backtest.json` (or the dashboard) before trusting anything.
3. Actions tab > **Gold signals** > Run workflow once to test. After that it runs every 15 minutes by itself during the session.
4. Publish the `docs/` folder as a website (see the hosting note in the chat).

## Run the checks locally

    pip install -r requirements.txt
    python -m tests.test_bot

The tests use made-up price data. They check the code, not whether the strategy makes money.

## Not built yet

- News filter (CPI, NFP, Fed)
- Claude-written reasoning layer and machine learning confidence adjustment
- Auto-execution of trades
