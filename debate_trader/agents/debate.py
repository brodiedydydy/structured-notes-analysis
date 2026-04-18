"""Run one debate round per ticker: 10 personas in parallel, each emits a Thesis."""

from __future__ import annotations

import asyncio
import random
from typing import Any

from ..core.market_data import MarketSnapshot
from ..core.portfolio import Portfolio
from ..prompts.personas import BULLS, BEARS, PERSONAS, Persona
from .schemas import AgentThesis, Thesis


AGENT_MODEL = "claude-haiku-4-5"
AGENT_MAX_TOKENS = 1024


def _portfolio_snippet(portfolio: Portfolio, ticker: str, prices: dict[str, float]) -> str:
    nav = portfolio.nav(prices)
    cash_pct = portfolio.cash / nav * 100 if nav > 0 else 100.0
    pos = portfolio.positions.get(ticker)
    lines = [
        f"NAV: ${nav:,.2f}   Cash: {cash_pct:.1f}%",
    ]
    if pos:
        cur_price = prices.get(ticker, pos.entry_price)
        lines.append(
            f"Existing {ticker} position: {pos.shares} sh @ ${pos.entry_price:.2f}, "
            f"now ${cur_price:.2f} ({pos.unrealized_pnl_pct(cur_price):+.2f}%), "
            f"held {pos.days_held()}d, "
            f"high-water ${pos.high_water_mark:.2f}, "
            f"{portfolio.position_pct(ticker, prices):.1f}% of NAV"
        )
    else:
        lines.append(f"No existing {ticker} position.")
    sectors = portfolio.sector_pct(prices)
    if sectors:
        top = sorted(sectors.items(), key=lambda kv: -kv[1])[:5]
        lines.append("Sector exposure: " + ", ".join(f"{s} {p:.1f}%" for s, p in top))
    return "\n".join(lines)


def _user_prompt(snap: MarketSnapshot, portfolio_snippet: str) -> str:
    return (
        f"=== DEBATE TICKET: {snap.ticker} ===\n\n"
        f"Market data:\n{snap.summary()}\n\n"
        f"Portfolio state:\n{portfolio_snippet}\n\n"
        "Submit your thesis. Be concrete. Be specific to this ticker and "
        "these numbers — do not give a generic lecture. Pick a stance "
        "(buy/sell/hold/avoid), a conviction 1-10, a 2-4 sentence thesis, "
        "and a one-sentence key risk."
    )


# ---------------------------------------------------------------------
# Mock response generator for --dry-run
# ---------------------------------------------------------------------

_BULL_THESES = [
    "chart structure is clean, higher highs, volume confirming",
    "fundamentals improving, free cash flow inflecting",
    "compelling multi-year growth runway priced in only partially",
    "durable moat with pricing power and rising market share",
    "clear near-term catalyst with asymmetric setup",
]
_BEAR_THESES = [
    "accounting quality deteriorating, cash vs earnings divergence",
    "multiple materially above historical norms with decelerating growth",
    "macro regime unfavorable for high-duration assets",
    "insider selling and management incentives misaligned",
    "parabolic price action; mean reversion overdue",
]


def _mock_thesis(persona: Persona, ticker: str) -> Thesis:
    rng = random.Random(f"{persona.name}-{ticker}")
    if persona.side == "bull":
        stance = rng.choices(["buy", "hold", "avoid"], weights=[6, 3, 1])[0]
        txt = rng.choice(_BULL_THESES)
    else:
        stance = rng.choices(["sell", "avoid", "hold"], weights=[3, 5, 2])[0]
        txt = rng.choice(_BEAR_THESES)
    conviction = rng.randint(3, 9)
    return Thesis(
        stance=stance,
        conviction=conviction,
        thesis=f"[MOCK {persona.display}] {ticker}: {txt}.",
        key_risk="[mock] opposite side's main argument proves correct",
    )


# ---------------------------------------------------------------------
# Main entry
# ---------------------------------------------------------------------

async def _run_one_agent(
    client: Any,
    persona: Persona,
    snap: MarketSnapshot,
    portfolio_snippet: str,
    *,
    dry_run: bool,
) -> Thesis:
    if dry_run or client is None:
        return _mock_thesis(persona, snap.ticker)
    user_content = _user_prompt(snap, portfolio_snippet)
    try:
        # messages.parse gives us a validated Thesis back
        response = await client.messages.parse(
            model=AGENT_MODEL,
            max_tokens=AGENT_MAX_TOKENS,
            system=persona.system,
            messages=[{"role": "user", "content": user_content}],
            output_format=Thesis,
        )
        parsed = response.parsed_output
        if parsed is None:
            return _mock_thesis(persona, snap.ticker)
        return parsed
    except Exception as e:  # network, rate limit, parse — fall back gracefully
        return Thesis(
            stance="hold",
            conviction=3,
            thesis=f"[{persona.display}] error fetching thesis: {e.__class__.__name__}",
            key_risk="agent failed to produce a thesis",
        )


async def run_debate(
    client: Any,
    snap: MarketSnapshot,
    portfolio: Portfolio,
    prices: dict[str, float],
    track_weights: dict[str, float],
    *,
    dry_run: bool = False,
) -> list[AgentThesis]:
    """Fire all 10 personas in parallel; return thesis bundle."""
    portfolio_snippet = _portfolio_snippet(portfolio, snap.ticker, prices)
    personas = BULLS + BEARS
    tasks = [
        _run_one_agent(client, p, snap, portfolio_snippet, dry_run=dry_run)
        for p in personas
    ]
    theses = await asyncio.gather(*tasks)
    bundle = []
    for persona, thesis in zip(personas, theses):
        bundle.append(
            AgentThesis(
                agent=persona.name,
                display=persona.display,
                side=persona.side,
                weight=track_weights.get(persona.name, 1.0),
                thesis=thesis,
            )
        )
    return bundle


__all__ = ["run_debate", "PERSONAS"]
