#!/usr/bin/env python3
"""Debate Trader CLI entry point.

Usage:
  python run_session.py init
  python run_session.py run --tickers MSFT,NVDA,PLTR [--dry-run]
  python run_session.py status
"""

from __future__ import annotations

import argparse
import sys


def cmd_init() -> int:
    from debate_trader.session import init_portfolio
    from debate_trader.core.state import PORTFOLIO_PATH, TRACK_RECORDS_PATH

    p = init_portfolio()
    print(f"Initialized portfolio: ${p.cash:,.2f} cash, 0 positions")
    print(f"  portfolio:     {PORTFOLIO_PATH}")
    print(f"  track records: {TRACK_RECORDS_PATH}")
    return 0


def cmd_run(tickers_arg: str, dry_run: bool) -> int:
    from debate_trader.session import run_session_sync

    tickers = [t.strip().upper() for t in tickers_arg.split(",") if t.strip()]
    if not tickers:
        print("error: no tickers provided", file=sys.stderr)
        return 2
    run_session_sync(tickers, dry_run=dry_run)
    return 0


def cmd_status() -> int:
    from debate_trader.core.market_data import MarketDataCache
    from debate_trader.core.state import load_portfolio, load_track_records

    p = load_portfolio()
    if p is None:
        print("no portfolio initialized — run: python run_session.py init")
        return 1

    mkt = MarketDataCache(use_mock=False)
    prices = mkt.price_map(list(p.positions.keys()))
    nav = p.nav(prices)
    print(f"Cash: ${p.cash:,.2f}")
    print(f"NAV:  ${nav:,.2f}  "
          f"({(nav - p.starting_capital) / p.starting_capital * 100:+.2f}% "
          f"vs ${p.starting_capital:,.0f} start)")
    print(f"\nPositions ({len(p.positions)}):")
    for ticker, pos in sorted(p.positions.items()):
        cur = prices.get(ticker, pos.entry_price)
        print(f"  {ticker:<6} {pos.shares:>6} sh @ ${pos.entry_price:>7.2f} "
              f"-> ${cur:>7.2f}  "
              f"({pos.unrealized_pnl_pct(cur):+6.2f}%)  "
              f"held {pos.days_held()}d  {pos.sector}")
    sectors = p.sector_pct(prices)
    if sectors:
        print("\nSector exposure:")
        for s, pct in sorted(sectors.items(), key=lambda kv: -kv[1]):
            print(f"  {s:<30} {pct:>5.1f}%")
    tr = load_track_records()
    print("\nAgent weights:")
    for name, rec in sorted(tr.records.items(), key=lambda kv: -kv[1].weight):
        print(f"  {name:<22} w={rec.weight:.2f}  W/L={rec.wins}/{rec.losses}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="debate-trader",
        description="5v5 Bull/Bear debate trader.",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("init", help="Initialize a fresh $100k portfolio")

    run = sub.add_parser("run", help="Run a debate session on a watchlist")
    run.add_argument(
        "--tickers", required=True,
        help="Comma-separated tickers, e.g. MSFT,NVDA,PLTR",
    )
    run.add_argument(
        "--dry-run", action="store_true",
        help="Skip API calls; use mock agent responses",
    )

    sub.add_parser("status", help="Show current portfolio + agent weights")

    args = parser.parse_args()

    if args.cmd == "init":
        return cmd_init()
    if args.cmd == "run":
        return cmd_run(args.tickers, args.dry_run)
    if args.cmd == "status":
        return cmd_status()
    parser.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
