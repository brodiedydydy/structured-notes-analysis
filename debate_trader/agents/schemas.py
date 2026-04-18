"""Pydantic schemas for structured LLM output."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


Stance = Literal["buy", "sell", "hold", "avoid"]
JudgeAction = Literal["buy", "sell", "hold", "close", "avoid"]


class Thesis(BaseModel):
    """A single agent's verdict on a ticker."""

    stance: Stance
    conviction: int = Field(ge=1, le=10)
    thesis: str
    key_risk: str


class AgentThesis(BaseModel):
    """Thesis + the agent that produced it. Used in debate bundle."""

    agent: str         # e.g. "momentum_mike"
    display: str       # e.g. "Momentum Mike"
    side: str          # "bull" or "bear"
    weight: float      # current track-record weight
    thesis: Thesis


class JudgeDecision(BaseModel):
    """Judge's synthesized decision."""

    action: JudgeAction
    target_position_pct: float = Field(ge=0.0, le=12.0, default=0.0)
    stop_loss_pct: float = Field(ge=3.0, le=15.0, default=8.0)
    confidence: int = Field(ge=1, le=10)
    reasoning: str
    influential_bull: str = ""   # name of most persuasive bull (e.g. "moat_max")
    influential_bear: str = ""   # name of most persuasive bear


class DebateResult(BaseModel):
    """Full bundle returned per ticker."""

    ticker: str
    theses: list[AgentThesis]
    bull_score: float
    bear_score: float
    hold_avoid_score: float
    weighted_verdict: str          # "bullish" | "bearish" | "mixed"
    judge: JudgeDecision
