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

    # London breakout: Asian range is 00:00-07:00 UTC, breakout must close by bo_end_hour
    bo_end_hour: int = 11
    bo_buffer_atr: float = 0.1       # close must clear the range by this much ATR
    bo_range_min_atr: float = 2.0    # Asian range size in 15M ATRs: skip tiny or huge ranges
    bo_range_max_atr: float = 15.0
    bo_trend_filter: bool = False    # require the 1H trend to agree with the breakout
    bo_max_chase_atr: float = 1.0

    # New York opening range breakout (times are New York time)
    orb_open_et: str = "08:00"
    orb_range_min: int = 30          # opening range length in minutes
    orb_end_et: str = "11:00"
    orb_range_min_atr: float = 1.0
    orb_range_max_atr: float = 10.0

    # ICC (Indication, Correction, Continuation)
    icc_swing_k: int = 3             # bars each side that define a swing high/low on the 15M
    icc_window: int = 48             # 15M bars to scan (12 hours)
    icc_max_age: int = 24            # the break (indication) must be within the last 24 15M bars
    icc_depth_min: float = 0.30      # pullback must retrace 30%-80% of the leg
    icc_depth_max: float = 0.80
    icc_micro_bars: int = 6          # 5M trigger: close beyond the high/low of the last 6 5M bars

    # Strategies the live engine checks, in priority order
    strategies: tuple = ("pullback", "london_breakout")

    # Sessions (UTC), Monday to Friday only: London + New York
    session_start_utc: int = 7
    session_end_utc: int = 20

    # Trade management
    max_hold_bars_5m: int = 96       # close a trade after 8 hours if neither SL nor TP is hit
