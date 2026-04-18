"""Update agent weights based on closed-trade outcomes.

Rule: when a trade closes profitable, bulls who voted "buy" get +nudge,
bears who voted "sell"/"avoid" get -nudge. Symmetric for losing trades.
"hold" is neutral (no nudge). Nudge magnitude scales with |pnl_pct|.

Weights are clamped to [0.25, 4.0] so no agent dominates or is silenced.
"""

from __future__ import annotations

from ..core.portfolio import ClosedTrade
from ..core.state import TrackRecords


def update_track_records_from_closed_trade(
    tr: TrackRecords,
    trade: ClosedTrade,
) -> None:
    if not trade.agent_votes:
        return

    # Nudge magnitude: ±0.03 base, scaled up to ±0.10 on big moves.
    mag = min(0.10, 0.03 + abs(trade.pnl_pct) * 0.002)
    winning_side = "bull" if trade.pnl > 0 else "bear" if trade.pnl < 0 else None

    for agent, stance in trade.agent_votes.items():
        rec = tr.records.get(agent)
        if rec is None:
            continue
        if stance == "hold":
            rec.pushes += 1
            continue
        agent_bullish = stance == "buy"
        agent_bearish = stance in ("sell", "avoid")
        if winning_side is None:
            rec.pushes += 1
            continue
        correct = (
            (winning_side == "bull" and agent_bullish)
            or (winning_side == "bear" and agent_bearish)
        )
        if correct:
            rec.wins += 1
            rec.nudge(+mag)
        else:
            rec.losses += 1
            rec.nudge(-mag)
