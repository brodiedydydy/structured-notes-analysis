"""Session orchestrator: review positions, debate watchlist, execute trades."""

from __future__ import annotations

import asyncio
import os
from datetime import datetime, date
from typing import Any

from .agents.debate import run_debate
from .agents.judge import run_judge
from .agents.schemas import DebateResult
from .agents.track_record import update_track_records_from_closed_trade
from .agents.voting import score_sides, weighted_verdict
from .core.constraints import can_close, size_new_buy
from .core.market_data import MarketDataCache
from .core.portfolio import Portfolio, TradeLogEntry
from .core.state import (
    TrackRecords,
    append_trade_log,
    load_portfolio,
    load_track_records,
    save_portfolio,
    save_session_snapshot,
    save_track_records,
)


INITIAL_CAPITAL = 100_000.0


def init_portfolio() -> Portfolio:
    """Create a fresh $100k portfolio with no positions."""
    p = Portfolio(cash=INITIAL_CAPITAL, starting_capital=INITIAL_CAPITAL)
    save_portfolio(p)
    save_track_records(TrackRecords.default())
    return p


async def _get_client(dry_run: bool) -> Any | None:
    if dry_run:
        return None
    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("[warn] ANTHROPIC_API_KEY not set — falling back to dry-run behavior")
        return None
    try:
        from anthropic import AsyncAnthropic
        return AsyncAnthropic()
    except ImportError:
        print("[warn] anthropic package not installed — falling back to dry-run")
        return None


def _review_stops(portfolio: Portfolio, prices: dict[str, float]) -> list[str]:
    """Close positions whose stop-loss has tripped. Returns list of tickers closed."""
    closed = []
    for ticker in list(portfolio.positions):
        pos = portfolio.positions[ticker]
        price = prices.get(ticker)
        if price is None:
            continue
        tripped, reason = pos.should_stop_out(price)
        if tripped:
            trade = portfolio.close(ticker, price, f"stop-loss: {reason}")
            append_trade_log(TradeLogEntry(
                timestamp=datetime.utcnow().isoformat(timespec="seconds"),
                ticker=ticker,
                action="close",
                shares=trade.shares,
                price=price,
                reasoning=reason,
                weighted_verdict="(stop-loss)",
                judge_confidence=0,
            ))
            closed.append(ticker)
    return closed


async def _debate_ticker(
    client: Any,
    ticker: str,
    portfolio: Portfolio,
    prices: dict[str, float],
    mkt_cache: MarketDataCache,
    track: TrackRecords,
    *,
    dry_run: bool,
) -> DebateResult:
    snap = mkt_cache.get(ticker)
    weights = {name: rec.weight for name, rec in track.records.items()}
    theses = await run_debate(
        client, snap, portfolio, prices, weights, dry_run=dry_run,
    )
    bull, bear, hold = score_sides(theses)
    verdict = weighted_verdict(bull, bear, hold)
    decision = await run_judge(
        client, snap, portfolio, prices, theses,
        bull, bear, hold, verdict, dry_run=dry_run,
    )
    return DebateResult(
        ticker=ticker,
        theses=theses,
        bull_score=bull,
        bear_score=bear,
        hold_avoid_score=hold,
        weighted_verdict=verdict,
        judge=decision,
    )


def _execute_decision(
    portfolio: Portfolio,
    track: TrackRecords,
    result: DebateResult,
    price: float,
    sector: str,
    prices: dict[str, float],
) -> TradeLogEntry:
    action = result.judge.action
    ticker = result.ticker
    votes = {at.agent: at.thesis.stance for at in result.theses}
    entry = TradeLogEntry(
        timestamp=datetime.utcnow().isoformat(timespec="seconds"),
        ticker=ticker,
        action=action,
        price=price,
        reasoning=result.judge.reasoning,
        bull_score=result.bull_score,
        bear_score=result.bear_score,
        weighted_verdict=result.weighted_verdict,
        judge_confidence=result.judge.confidence,
    )

    if action == "buy":
        sizing = size_new_buy(
            portfolio, ticker, sector, price,
            result.judge.target_position_pct, prices,
        )
        if not sizing.allowed or sizing.shares == 0:
            entry.action = "hold"
            entry.reasoning = f"buy blocked — {sizing.reason}. {entry.reasoning}"
        else:
            portfolio.open_buy(ticker, sizing.shares, price, sector)
            pos = portfolio.positions[ticker]
            pos.stop_loss_pct = result.judge.stop_loss_pct
            entry.shares = sizing.shares

    elif action == "close":
        if ticker in portfolio.positions:
            allowed, why = can_close(portfolio, ticker)
            if not allowed:
                entry.action = "hold"
                entry.reasoning = f"close blocked — {why}. {entry.reasoning}"
            else:
                trade = portfolio.close(
                    ticker, price, "judge: close", agent_votes=votes,
                )
                update_track_records_from_closed_trade(track, trade)
                entry.shares = trade.shares
        else:
            entry.action = "hold"
            entry.reasoning = f"close requested but no position. {entry.reasoning}"

    elif action == "sell":
        # Treat "sell" as partial-close by cutting position in half.
        if ticker in portfolio.positions:
            allowed, why = can_close(portfolio, ticker)
            if not allowed:
                entry.action = "hold"
                entry.reasoning = f"trim blocked — {why}. {entry.reasoning}"
            else:
                pos = portfolio.positions[ticker]
                half = max(1, pos.shares // 2)
                # Close the whole thing then re-open at half to track cleanly
                trade = portfolio.close(
                    ticker, price, "judge: trim half", agent_votes=votes,
                )
                update_track_records_from_closed_trade(track, trade)
                remainder = pos.shares - half
                if remainder > 0:
                    portfolio.open_buy(ticker, remainder, price, sector)
                    portfolio.positions[ticker].stop_loss_pct = result.judge.stop_loss_pct
                entry.shares = half
        else:
            entry.action = "hold"
            entry.reasoning = f"sell requested but no position. {entry.reasoning}"

    # hold / avoid: no portfolio change
    return entry


async def run_session(
    tickers: list[str],
    *,
    dry_run: bool = False,
    session_name: str | None = None,
) -> dict:
    """Main session entry point."""
    portfolio = load_portfolio()
    if portfolio is None:
        print("[info] no portfolio found — initializing fresh $100k account")
        portfolio = init_portfolio()
    track = load_track_records()

    client = await _get_client(dry_run)
    effective_dry = client is None

    all_tickers = list({*tickers, *portfolio.positions.keys()})
    mkt_cache = MarketDataCache(use_mock=effective_dry)
    # Prime the cache serially to avoid hammering yfinance
    for t in all_tickers:
        mkt_cache.get(t)
    prices = mkt_cache.price_map(all_tickers)
    portfolio.mark_to_market(prices)

    # 1. Stop-loss sweep on existing positions
    stopped = _review_stops(portfolio, prices)
    if stopped:
        print(f"[stops] closed: {', '.join(stopped)}")

    # 2. Debate each ticker — fan out one ticker at a time but personas in parallel
    session_log: list[dict] = []
    for ticker in tickers:
        print(f"\n=== debating {ticker} ===")
        result = await _debate_ticker(
            client, ticker, portfolio, prices, mkt_cache, track,
            dry_run=effective_dry,
        )
        snap = mkt_cache.get(ticker)
        entry = _execute_decision(
            portfolio, track, result, snap.price, snap.sector, prices,
        )
        append_trade_log(entry)
        print(
            f"  verdict: {result.weighted_verdict}  "
            f"(bull={result.bull_score:.1f} bear={result.bear_score:.1f})  "
            f"judge: {result.judge.action.upper()} conf={result.judge.confidence}  "
            f"→ executed as {entry.action}"
            + (f" {entry.shares}sh @ ${entry.price:.2f}" if entry.shares else "")
        )
        session_log.append({
            "ticker": ticker,
            "result": result.model_dump(),
            "executed": entry.model_dump(),
        })

    # 3. Persist state
    save_portfolio(portfolio)
    save_track_records(track)
    name = session_name or datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    snapshot_path = save_session_snapshot(name, {
        "started": datetime.utcnow().isoformat(),
        "dry_run": effective_dry,
        "portfolio_end": portfolio.model_dump(),
        "tickers": tickers,
        "debates": session_log,
    })

    nav = portfolio.nav(prices)
    print(f"\n=== session done ===")
    print(f"  NAV: ${nav:,.2f}  "
          f"(starting ${portfolio.starting_capital:,.2f}, "
          f"{(nav - portfolio.starting_capital) / portfolio.starting_capital * 100:+.2f}%)")
    print(f"  positions: {len(portfolio.positions)}")
    print(f"  snapshot: {snapshot_path}")
    return {
        "nav": nav,
        "positions": len(portfolio.positions),
        "snapshot": str(snapshot_path),
        "session_name": name,
    }


def run_session_sync(tickers: list[str], *, dry_run: bool = False) -> dict:
    """Sync wrapper for the CLI."""
    return asyncio.run(run_session(tickers, dry_run=dry_run))
