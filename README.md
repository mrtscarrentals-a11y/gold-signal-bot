# gold-signal-bot

Rule-based trade signals for XAUUSD (gold), with a web dashboard. Demo and learning use only. It does not place trades.

## How a signal is made

1. **4H + 1H** must agree on the trend (EMA20/50 on 4H, EMA50/200 on 1H).
2. **15M** must pull back to its EMA20 and close back in the trend direction.
3. **5M** must print a trigger candle in the trade direction.
4. RSI and MACD momentum and normal volatility add to a 0-100 confidence score (minimum 75 to show a signal).
5. Only 07:00-20:00 UTC, Monday to Friday. One open signal at a time. Signals pause after a 3% daily loss.

Stop loss sits beyond the recent 15M swing, clamped to 1-3x ATR. Take profit is 1.5x the stop distance.
Lot size is calculated so a stop-out loses about 1% of the $10,000 demo balance (1.00 lot = 100 oz).
Every setting is in `bot/config.py`.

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
