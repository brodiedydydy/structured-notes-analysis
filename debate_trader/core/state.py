"""Load/save persistent state files under ./data/."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel, Field

from .portfolio import Portfolio, TradeLogEntry


DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data"
PORTFOLIO_PATH = DATA_DIR / "portfolio.json"
TRACK_RECORDS_PATH = DATA_DIR / "track_records.json"
TRADE_LOG_MD_PATH = DATA_DIR / "trade_log.md"

# 5 bulls + 5 bears — single source of truth for agent names.
BULL_NAMES = [
    "momentum_mike",
    "value_victor",
    "growth_grace",
    "moat_max",
    "catalyst_cathy",
]
BEAR_NAMES = [
    "short_seller_sam",
    "valuation_val",
    "macro_mindy",
    "fraud_finder_fred",
    "reversion_rita",
]
ALL_AGENTS = BULL_NAMES + BEAR_NAMES


class TrackRecord(BaseModel):
    agent_name: str
    side: str  # "bull" or "bear"
    weight: float = 1.0
    wins: int = 0
    losses: int = 0
    pushes: int = 0  # flat outcome or hold-agreed

    def nudge(self, delta: float, *, min_w: float = 0.25, max_w: float = 4.0) -> None:
        self.weight = max(min_w, min(max_w, self.weight + delta))

    @property
    def win_rate(self) -> float:
        n = self.wins + self.losses
        return self.wins / n if n else 0.0


class TrackRecords(BaseModel):
    records: dict[str, TrackRecord] = Field(default_factory=dict)
    updated_at: str = Field(default_factory=lambda: datetime.utcnow().isoformat())

    @classmethod
    def default(cls) -> "TrackRecords":
        tr = cls()
        for n in BULL_NAMES:
            tr.records[n] = TrackRecord(agent_name=n, side="bull")
        for n in BEAR_NAMES:
            tr.records[n] = TrackRecord(agent_name=n, side="bear")
        return tr

    def weight_of(self, agent: str) -> float:
        rec = self.records.get(agent)
        return rec.weight if rec else 1.0


def _ensure_dir() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)


def save_portfolio(p: Portfolio) -> None:
    _ensure_dir()
    PORTFOLIO_PATH.write_text(p.model_dump_json(indent=2))


def load_portfolio() -> Portfolio | None:
    if not PORTFOLIO_PATH.exists():
        return None
    return Portfolio.model_validate_json(PORTFOLIO_PATH.read_text())


def save_track_records(tr: TrackRecords) -> None:
    _ensure_dir()
    tr.updated_at = datetime.utcnow().isoformat()
    TRACK_RECORDS_PATH.write_text(tr.model_dump_json(indent=2))


def load_track_records() -> TrackRecords:
    if not TRACK_RECORDS_PATH.exists():
        return TrackRecords.default()
    return TrackRecords.model_validate_json(TRACK_RECORDS_PATH.read_text())


def append_trade_log(entry: TradeLogEntry) -> None:
    _ensure_dir()
    header = (
        "# Trade Log\n\n"
        "| Timestamp | Ticker | Action | Shares | Price | Bull | Bear | Verdict | Conf | Reasoning |\n"
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |\n"
    )
    if not TRADE_LOG_MD_PATH.exists():
        TRADE_LOG_MD_PATH.write_text(header)
    row = (
        f"| {entry.timestamp} | {entry.ticker} | {entry.action} | "
        f"{entry.shares} | ${entry.price:.2f} | "
        f"{entry.bull_score:.2f} | {entry.bear_score:.2f} | "
        f"{entry.weighted_verdict} | {entry.judge_confidence} | "
        f"{entry.reasoning.replace(chr(10), ' ').replace('|', '/')[:200]} |\n"
    )
    with TRADE_LOG_MD_PATH.open("a") as fh:
        fh.write(row)


def save_session_snapshot(name: str, payload: dict) -> Path:
    """Write a session_*.json with full debate transcripts + decisions."""
    _ensure_dir()
    path = DATA_DIR / f"session_{name}.json"
    path.write_text(json.dumps(payload, indent=2, default=str))
    return path
