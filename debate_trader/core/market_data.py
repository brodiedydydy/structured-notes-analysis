"""Market data fetcher. Wraps yfinance with a small in-session cache.

Returns a compact snapshot suitable for dropping into an LLM prompt.
When yfinance is unavailable or offline, returns deterministic mock data
(useful for --dry-run and tests).
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


@dataclass
class MarketSnapshot:
    ticker: str
    price: float
    prev_close: float
    change_pct: float
    volume: int
    avg_volume_30d: int
    high_52w: float
    low_52w: float
    market_cap: float | None
    pe_ratio: float | None
    sector: str
    industry: str
    recent_prices: list[float] = field(default_factory=list)  # last 30 closes
    # Computed:
    rsi_14: float | None = None
    sma_20: float | None = None
    sma_50: float | None = None
    fetched_at: str = field(default_factory=lambda: datetime.utcnow().isoformat())

    def summary(self) -> str:
        """Dense, LLM-friendly one-block summary."""
        mcap = f"${self.market_cap / 1e9:.1f}B" if self.market_cap else "n/a"
        pe = f"{self.pe_ratio:.1f}" if self.pe_ratio else "n/a"
        rsi = f"{self.rsi_14:.1f}" if self.rsi_14 else "n/a"
        sma20 = f"${self.sma_20:.2f}" if self.sma_20 else "n/a"
        sma50 = f"${self.sma_50:.2f}" if self.sma_50 else "n/a"
        # position vs 52w range (0-100)
        rng = self.high_52w - self.low_52w
        pos_in_range = (
            (self.price - self.low_52w) / rng * 100 if rng > 0 else 50.0
        )
        return (
            f"{self.ticker} ({self.sector} / {self.industry})\n"
            f"  Price ${self.price:.2f}  prev ${self.prev_close:.2f}  "
            f"chg {self.change_pct:+.2f}%\n"
            f"  52w ${self.low_52w:.2f} - ${self.high_52w:.2f}  "
            f"({pos_in_range:.0f}% of range)\n"
            f"  Vol {self.volume:,}  30d avg {self.avg_volume_30d:,}  "
            f"(rel {self.volume / max(1, self.avg_volume_30d):.2f}x)\n"
            f"  Mcap {mcap}  P/E {pe}  RSI14 {rsi}  SMA20 {sma20}  SMA50 {sma50}"
        )


def _rsi(closes: list[float], period: int = 14) -> float | None:
    if len(closes) < period + 1:
        return None
    gains, losses = 0.0, 0.0
    for i in range(1, period + 1):
        chg = closes[-i] - closes[-i - 1]
        if chg >= 0:
            gains += chg
        else:
            losses -= chg
    if gains + losses == 0:
        return 50.0
    rs = (gains / period) / max(1e-9, losses / period)
    return 100 - (100 / (1 + rs))


def _sma(closes: list[float], period: int) -> float | None:
    if len(closes) < period:
        return None
    return sum(closes[-period:]) / period


def _mock_snapshot(ticker: str) -> MarketSnapshot:
    rng = random.Random(ticker)
    base = 50 + rng.random() * 400
    prev = base * (1 + rng.uniform(-0.02, 0.02))
    closes = [base * (1 + rng.uniform(-0.03, 0.03)) for _ in range(60)]
    closes[-1] = base
    sector_map = {
        "MSFT": "Technology", "NVDA": "Semiconductors", "PLTR": "Technology",
        "MU": "Semiconductors", "AVGO": "Semiconductors", "AAPL": "Technology",
        "GOOGL": "Technology", "META": "Technology", "AMZN": "Consumer Discretionary",
        "TSLA": "Consumer Discretionary", "JPM": "Financials", "UNH": "Healthcare",
    }
    sector = sector_map.get(ticker, "Technology")
    return MarketSnapshot(
        ticker=ticker,
        price=base,
        prev_close=prev,
        change_pct=(base - prev) / prev * 100,
        volume=int(rng.uniform(1e6, 5e7)),
        avg_volume_30d=int(rng.uniform(2e6, 3e7)),
        high_52w=base * 1.3,
        low_52w=base * 0.7,
        market_cap=base * rng.uniform(1e8, 3e9),
        pe_ratio=rng.uniform(15, 60),
        sector=sector,
        industry=f"{sector} - subsector",
        recent_prices=closes[-30:],
        rsi_14=_rsi(closes),
        sma_20=_sma(closes, 20),
        sma_50=_sma(closes, 50),
    )


def fetch(ticker: str, *, use_mock: bool = False) -> MarketSnapshot:
    """Fetch a market snapshot. Falls back to mock data if yfinance fails."""
    if use_mock:
        return _mock_snapshot(ticker)
    try:
        import yfinance as yf
    except ImportError:
        return _mock_snapshot(ticker)

    try:
        t = yf.Ticker(ticker)
        hist = t.history(period="90d", auto_adjust=True)
        if hist is None or hist.empty:
            return _mock_snapshot(ticker)
        closes: list[float] = [float(x) for x in hist["Close"].tolist()]
        volumes: list[int] = [int(x) for x in hist["Volume"].tolist()]
        price = closes[-1]
        prev = closes[-2] if len(closes) > 1 else price
        info: dict[str, Any] = {}
        try:
            info = t.info or {}
        except Exception:
            info = {}
        avg_vol = int(sum(volumes[-30:]) / max(1, len(volumes[-30:])))
        return MarketSnapshot(
            ticker=ticker,
            price=price,
            prev_close=prev,
            change_pct=(price - prev) / prev * 100 if prev else 0.0,
            volume=volumes[-1] if volumes else 0,
            avg_volume_30d=avg_vol,
            high_52w=float(max(closes)),
            low_52w=float(min(closes)),
            market_cap=info.get("marketCap"),
            pe_ratio=info.get("trailingPE"),
            sector=info.get("sector") or "Unknown",
            industry=info.get("industry") or "Unknown",
            recent_prices=closes[-30:],
            rsi_14=_rsi(closes),
            sma_20=_sma(closes, 20),
            sma_50=_sma(closes, 50),
        )
    except Exception:
        return _mock_snapshot(ticker)


class MarketDataCache:
    """Session-scoped cache — avoid re-hitting yfinance for the same ticker."""

    def __init__(self, *, use_mock: bool = False) -> None:
        self._cache: dict[str, MarketSnapshot] = {}
        self.use_mock = use_mock

    def get(self, ticker: str) -> MarketSnapshot:
        if ticker not in self._cache:
            self._cache[ticker] = fetch(ticker, use_mock=self.use_mock)
        return self._cache[ticker]

    def price_map(self, tickers: list[str]) -> dict[str, float]:
        return {t: self.get(t).price for t in tickers}
