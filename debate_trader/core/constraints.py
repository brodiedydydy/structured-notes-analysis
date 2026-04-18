"""Portfolio risk rules — matches the user's personal trading rules."""

from __future__ import annotations

from dataclasses import dataclass

from .portfolio import Portfolio


MAX_POSITION_PCT = 12.0
MAX_SECTOR_PCT = 35.0
CASH_FLOOR_PCT = 5.0
MIN_HOLD_DAYS = 3


@dataclass
class SizingDecision:
    allowed: bool
    shares: int
    reason: str


def size_new_buy(
    portfolio: Portfolio,
    ticker: str,
    sector: str,
    price: float,
    target_pct: float,
    prices: dict[str, float],
) -> SizingDecision:
    """Return how many shares we can actually buy under all constraints.

    Clips target_pct to MAX_POSITION_PCT, respects cash floor and sector cap.
    Returns shares=0 and allowed=False if any hard constraint blocks the trade.
    """
    if target_pct <= 0:
        return SizingDecision(False, 0, "target <= 0")

    target = min(target_pct, MAX_POSITION_PCT)
    nav = portfolio.nav(prices)
    if nav <= 0:
        return SizingDecision(False, 0, "NAV non-positive")

    # Sector cap
    sector_now = portfolio.sector_pct(prices).get(sector, 0.0)
    sector_headroom = max(0.0, MAX_SECTOR_PCT - sector_now)
    if target > sector_headroom:
        if sector_headroom <= 0.5:
            return SizingDecision(
                False, 0,
                f"sector {sector} at {sector_now:.1f}% (cap {MAX_SECTOR_PCT}%)",
            )
        target = sector_headroom

    # Existing position — target is *total* target %, not incremental
    existing_pct = portfolio.position_pct(ticker, prices)
    incremental_pct = max(0.0, target - existing_pct)
    if incremental_pct <= 0.25:  # rounding slack — don't trade for < 25bps
        return SizingDecision(
            False, 0,
            f"already at {existing_pct:.1f}% (target {target:.1f}%)",
        )

    # Cash floor
    cash_pct = portfolio.cash / nav * 100
    cash_avail_pct = max(0.0, cash_pct - CASH_FLOOR_PCT)
    if incremental_pct > cash_avail_pct:
        if cash_avail_pct <= 0.5:
            return SizingDecision(
                False, 0,
                f"cash at {cash_pct:.1f}% (floor {CASH_FLOOR_PCT}%)",
            )
        incremental_pct = cash_avail_pct

    dollar_target = nav * incremental_pct / 100
    shares = int(dollar_target // price)
    if shares <= 0:
        return SizingDecision(False, 0, f"< 1 share at ${price:.2f}")
    cost = shares * price
    if cost > portfolio.cash - (nav * CASH_FLOOR_PCT / 100):
        # Reduce share count to stay above cash floor
        max_spend = portfolio.cash - (nav * CASH_FLOOR_PCT / 100)
        shares = int(max_spend // price)
        if shares <= 0:
            return SizingDecision(False, 0, "cash floor would be breached")
    return SizingDecision(
        True, shares,
        f"{shares} shares @ ${price:.2f} = {incremental_pct:.1f}% of NAV",
    )


def can_close(portfolio: Portfolio, ticker: str) -> tuple[bool, str]:
    """Min hold period check (unless stop-loss triggers, handled elsewhere)."""
    pos = portfolio.positions.get(ticker)
    if not pos:
        return False, "no position"
    days = pos.days_held()
    if days < MIN_HOLD_DAYS:
        return False, f"min hold: {days}/{MIN_HOLD_DAYS} days"
    return True, "ok"
