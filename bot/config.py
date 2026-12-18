"""All tunable settings in one place."""
from dataclasses import dataclass


@dataclass
class Config:
    symbol: str = "XAU/USD"

    # Account / risk (demo account)
    account_balance: float = 10_000.0
    risk_pct: float = 1.0            # % of balance risked per trade
    daily_loss_limit_pct: float = 3.0  # pause signals after losing this much in a UTC day
    contract_size: float = 100.0     # XAUUSD: 1.00 lot = 100 oz, so $1 move = $100 per lot
    min_lot: float = 0.01
    max_lot: float = 5.0
    spread: float = 0.30             # assumed total spread cost in dollars per ounce

    # Strategy
    rr: float = 1.5                  # take-profit = rr x stop distance
    min_confidence: int = 75
    pullback_bars: int = 8           # 15M bars to look back for the pullback
    sl_atr_min: float = 1.0
    sl_atr_max: float = 3.0
    max_chase_atr: float = 1.5       # skip if price already ran this far from the 15M EMA20
    atr_ratio_min: float = 0.6       # 15M ATR vs its 50-bar median: avoid dead or wild markets
    atr_ratio_max: float = 2.5

    # Sessions (UTC), Monday to Friday only: London + New York
    session_start_utc: int = 7
    session_end_utc: int = 20

    # Trade management
    max_hold_bars_5m: int = 96       # close a trade after 8 hours if neither SL nor TP is hit
