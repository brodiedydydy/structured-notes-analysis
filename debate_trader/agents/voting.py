"""Weighted voting over agent theses.

Score per side = sum(weight * conviction) across agents who voted that way.
"buy" counts toward bull_score. "sell" and "avoid" count toward bear_score.
"hold" counts toward hold_avoid_score with half weight (it's a soft signal).
"""

from __future__ import annotations

from .schemas import AgentThesis


def score_sides(theses: list[AgentThesis]) -> tuple[float, float, float]:
    """Return (bull_score, bear_score, hold_avoid_score)."""
    bull, bear, hold = 0.0, 0.0, 0.0
    for at in theses:
        w = max(0.0, at.weight) * at.thesis.conviction
        stance = at.thesis.stance
        if stance == "buy":
            bull += w
        elif stance == "sell":
            bear += w
        elif stance == "avoid":
            # "avoid" is a bearish view but slightly softer than "sell"
            bear += w * 0.8
        elif stance == "hold":
            hold += w * 0.5
    return bull, bear, hold


def weighted_verdict(bull: float, bear: float, hold: float) -> str:
    total = bull + bear + hold
    if total == 0:
        return "mixed"
    bull_pct = bull / total
    bear_pct = bear / total
    # Require a meaningful gap — otherwise "mixed"
    if bull_pct - bear_pct >= 0.15:
        return "bullish"
    if bear_pct - bull_pct >= 0.15:
        return "bearish"
    return "mixed"
