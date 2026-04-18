"""Judge agent: synthesizes 10 theses + weighted vote into a decision."""

from __future__ import annotations

from typing import Any

from ..core.market_data import MarketSnapshot
from ..core.portfolio import Portfolio
from ..prompts.judge import JUDGE_SYSTEM
from .schemas import AgentThesis, JudgeDecision


JUDGE_MODEL = "claude-sonnet-4-6"
JUDGE_MAX_TOKENS = 2048


def _format_theses(theses: list[AgentThesis]) -> str:
    lines = []
    for at in theses:
        t = at.thesis
        lines.append(
            f"- {at.display} ({at.side}, weight {at.weight:.2f}): "
            f"{t.stance.upper()} conv={t.conviction}/10\n"
            f"    thesis: {t.thesis}\n"
            f"    key_risk: {t.key_risk}"
        )
    return "\n".join(lines)


def _portfolio_block(portfolio: Portfolio, ticker: str, prices: dict[str, float]) -> str:
    nav = portfolio.nav(prices)
    cash_pct = portfolio.cash / nav * 100 if nav > 0 else 100.0
    pos = portfolio.positions.get(ticker)
    chunks = [f"NAV ${nav:,.2f}", f"Cash {cash_pct:.1f}%"]
    if pos:
        cur = prices.get(ticker, pos.entry_price)
        chunks.append(
            f"Holding {ticker}: {pos.shares} sh @ ${pos.entry_price:.2f} -> "
            f"${cur:.2f} ({pos.unrealized_pnl_pct(cur):+.2f}%), "
            f"held {pos.days_held()}d, "
            f"{portfolio.position_pct(ticker, prices):.1f}% of NAV, "
            f"high-water ${pos.high_water_mark:.2f}"
        )
    else:
        chunks.append(f"No {ticker} position")
    sectors = portfolio.sector_pct(prices)
    if sectors:
        top = sorted(sectors.items(), key=lambda kv: -kv[1])[:5]
        chunks.append("Sectors: " + ", ".join(f"{s}={p:.1f}%" for s, p in top))
    return " | ".join(chunks)


def _user_prompt(
    snap: MarketSnapshot,
    theses: list[AgentThesis],
    bull_score: float,
    bear_score: float,
    hold_score: float,
    verdict: str,
    portfolio_block: str,
) -> str:
    return (
        f"=== JUDGE BRIEF: {snap.ticker} ===\n\n"
        f"MARKET DATA:\n{snap.summary()}\n\n"
        f"PORTFOLIO:\n{portfolio_block}\n\n"
        f"WEIGHTED VOTE (conviction × track-record weight):\n"
        f"  bull_score = {bull_score:.2f}\n"
        f"  bear_score = {bear_score:.2f}\n"
        f"  hold_score = {hold_score:.2f}\n"
        f"  verdict    = {verdict}\n\n"
        f"10 AGENT THESES:\n{_format_theses(theses)}\n\n"
        "Synthesize. Output a JudgeDecision with action, target_position_pct "
        "(if buying), stop_loss_pct, confidence, reasoning, and the single "
        "most influential bull and bear agent names."
    )


def _fallback_decision(
    snap: MarketSnapshot,
    portfolio: Portfolio,
    verdict: str,
    bull_score: float,
    bear_score: float,
) -> JudgeDecision:
    """Simple heuristic when the judge API call fails or --dry-run."""
    has_pos = snap.ticker in portfolio.positions
    if verdict == "bullish":
        if has_pos:
            return JudgeDecision(
                action="hold",
                target_position_pct=0.0,
                stop_loss_pct=8.0,
                confidence=5,
                reasoning="[fallback] weighted vote bullish, already holding — no add without judge.",
            )
        # Modest size for mock runs
        return JudgeDecision(
            action="buy",
            target_position_pct=6.0,
            stop_loss_pct=8.0,
            confidence=6,
            reasoning=(
                f"[fallback] weighted vote bullish (bull={bull_score:.1f} vs "
                f"bear={bear_score:.1f}). Opening a 6% position with 8% trailing stop."
            ),
        )
    if verdict == "bearish":
        if has_pos:
            return JudgeDecision(
                action="close",
                target_position_pct=0.0,
                stop_loss_pct=8.0,
                confidence=6,
                reasoning="[fallback] weighted vote bearish on an existing holding. Closing.",
            )
        return JudgeDecision(
            action="avoid",
            target_position_pct=0.0,
            stop_loss_pct=8.0,
            confidence=6,
            reasoning="[fallback] weighted vote bearish. Staying flat.",
        )
    return JudgeDecision(
        action="hold",
        target_position_pct=0.0,
        stop_loss_pct=8.0,
        confidence=4,
        reasoning="[fallback] mixed debate, no edge.",
    )


async def run_judge(
    client: Any,
    snap: MarketSnapshot,
    portfolio: Portfolio,
    prices: dict[str, float],
    theses: list[AgentThesis],
    bull_score: float,
    bear_score: float,
    hold_score: float,
    verdict: str,
    *,
    dry_run: bool = False,
) -> JudgeDecision:
    if dry_run or client is None:
        return _fallback_decision(snap, portfolio, verdict, bull_score, bear_score)

    portfolio_block = _portfolio_block(portfolio, snap.ticker, prices)
    user_content = _user_prompt(
        snap, theses, bull_score, bear_score, hold_score, verdict, portfolio_block
    )
    try:
        response = await client.messages.parse(
            model=JUDGE_MODEL,
            max_tokens=JUDGE_MAX_TOKENS,
            system=JUDGE_SYSTEM,
            messages=[{"role": "user", "content": user_content}],
            output_format=JudgeDecision,
        )
        decision = response.parsed_output
        if decision is None:
            return _fallback_decision(snap, portfolio, verdict, bull_score, bear_score)
        # Enforce hard caps regardless of what the model returned
        decision.target_position_pct = min(12.0, max(0.0, decision.target_position_pct))
        decision.stop_loss_pct = min(15.0, max(3.0, decision.stop_loss_pct))
        return decision
    except Exception:
        return _fallback_decision(snap, portfolio, verdict, bull_score, bear_score)
