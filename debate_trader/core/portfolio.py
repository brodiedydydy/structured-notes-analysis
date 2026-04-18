"""Portfolio, positions, trades. Pydantic-backed for JSON round-tripping."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field


Action = Literal["buy", "sell", "hold", "close", "avoid"]


class Position(BaseModel):
    ticker: str
    shares: int
    entry_price: float
    entry_date: str  # ISO date
    high_water_mark: float  # max price since entry, for trailing stop
    sector: str
    stop_loss_pct: float = 8.0  # trailing stop percent from high_water_mark

    def unrealized_pnl(self, current_price: float) -> float:
        return (current_price - self.entry_price) * self.shares

    def unrealized_pnl_pct(self, current_price: float) -> float:
        if self.entry_price == 0:
            return 0.0
        return (current_price - self.entry_price) / self.entry_price * 100

    def days_held(self, as_of: date | None = None) -> int:
        as_of = as_of or date.today()
        entry = date.fromisoformat(self.entry_date)
        return (as_of - entry).days

    def should_stop_out(self, current_price: float) -> tuple[bool, str]:
        """Trailing -8% from high water mark OR -15% absolute from entry."""
        abs_loss = (current_price - self.entry_price) / self.entry_price * 100
        if abs_loss <= -15.0:
            return True, f"absolute stop: {abs_loss:.2f}% from entry"
        trailing = (current_price - self.high_water_mark) / self.high_water_mark * 100
        if trailing <= -self.stop_loss_pct:
            return True, (
                f"trailing stop: {trailing:.2f}% from high ${self.high_water_mark:.2f}"
            )
        return False, ""


class ClosedTrade(BaseModel):
    ticker: str
    sector: str
    shares: int
    entry_price: float
    entry_date: str
    exit_price: float
    exit_date: str
    pnl: float
    pnl_pct: float
    reason: str  # why closed: stop, judge sell, manual, etc.
    agent_votes: dict[str, str] = Field(default_factory=dict)  # agent_name -> stance at entry


class TradeLogEntry(BaseModel):
    """One entry in the session trade log (any action, including HOLDs)."""

    timestamp: str
    ticker: str
    action: Action
    shares: int = 0
    price: float = 0.0
    reasoning: str = ""
    bull_score: float = 0.0
    bear_score: float = 0.0
    weighted_verdict: str = ""
    judge_confidence: int = 0


class Portfolio(BaseModel):
    cash: float
    starting_capital: float
    positions: dict[str, Position] = Field(default_factory=dict)
    closed_trades: list[ClosedTrade] = Field(default_factory=list)
    created_at: str = Field(default_factory=lambda: datetime.utcnow().isoformat())

    def nav(self, prices: dict[str, float]) -> float:
        """Net asset value: cash + sum of positions at current prices."""
        equity = sum(
            pos.shares * prices.get(pos.ticker, pos.entry_price)
            for pos in self.positions.values()
        )
        return self.cash + equity

    def sector_exposure(self, prices: dict[str, float]) -> dict[str, float]:
        """Sector → dollar exposure (position market value)."""
        exposure: dict[str, float] = {}
        for pos in self.positions.values():
            mv = pos.shares * prices.get(pos.ticker, pos.entry_price)
            exposure[pos.sector] = exposure.get(pos.sector, 0.0) + mv
        return exposure

    def sector_pct(self, prices: dict[str, float]) -> dict[str, float]:
        nav = self.nav(prices)
        if nav <= 0:
            return {}
        return {s: mv / nav * 100 for s, mv in self.sector_exposure(prices).items()}

    def position_pct(self, ticker: str, prices: dict[str, float]) -> float:
        pos = self.positions.get(ticker)
        if not pos:
            return 0.0
        nav = self.nav(prices)
        if nav <= 0:
            return 0.0
        return pos.shares * prices.get(ticker, pos.entry_price) / nav * 100

    def open_buy(
        self,
        ticker: str,
        shares: int,
        price: float,
        sector: str,
        as_of: date | None = None,
    ) -> None:
        cost = shares * price
        if cost > self.cash:
            raise ValueError(f"insufficient cash: need ${cost:.2f}, have ${self.cash:.2f}")
        self.cash -= cost
        as_of = as_of or date.today()
        if ticker in self.positions:
            # Add to existing — weighted-average entry price
            existing = self.positions[ticker]
            total_cost = existing.shares * existing.entry_price + cost
            total_shares = existing.shares + shares
            existing.entry_price = total_cost / total_shares
            existing.shares = total_shares
            existing.high_water_mark = max(existing.high_water_mark, price)
        else:
            self.positions[ticker] = Position(
                ticker=ticker,
                shares=shares,
                entry_price=price,
                entry_date=as_of.isoformat(),
                high_water_mark=price,
                sector=sector,
            )

    def close(
        self,
        ticker: str,
        price: float,
        reason: str,
        agent_votes: dict[str, str] | None = None,
        as_of: date | None = None,
    ) -> ClosedTrade:
        if ticker not in self.positions:
            raise ValueError(f"no position in {ticker}")
        pos = self.positions.pop(ticker)
        proceeds = pos.shares * price
        self.cash += proceeds
        pnl = (price - pos.entry_price) * pos.shares
        pnl_pct = (price - pos.entry_price) / pos.entry_price * 100
        as_of = as_of or date.today()
        trade = ClosedTrade(
            ticker=ticker,
            sector=pos.sector,
            shares=pos.shares,
            entry_price=pos.entry_price,
            entry_date=pos.entry_date,
            exit_price=price,
            exit_date=as_of.isoformat(),
            pnl=pnl,
            pnl_pct=pnl_pct,
            reason=reason,
            agent_votes=agent_votes or {},
        )
        self.closed_trades.append(trade)
        return trade

    def mark_to_market(self, prices: dict[str, float]) -> None:
        """Update high_water_mark on all open positions."""
        for pos in self.positions.values():
            price = prices.get(pos.ticker)
            if price is not None and price > pos.high_water_mark:
                pos.high_water_mark = price
