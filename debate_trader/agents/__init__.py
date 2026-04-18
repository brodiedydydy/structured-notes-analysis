"""Multi-agent debate runners + weighted voting + track-record updates."""

from .schemas import Thesis, JudgeDecision, DebateResult
from .debate import run_debate
from .judge import run_judge
from .voting import weighted_verdict, score_sides
from .track_record import update_track_records_from_closed_trade

__all__ = [
    "Thesis",
    "JudgeDecision",
    "DebateResult",
    "run_debate",
    "run_judge",
    "weighted_verdict",
    "score_sides",
    "update_track_records_from_closed_trade",
]
