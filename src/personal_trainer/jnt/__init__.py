"""J&T 2.0: the deterministic programme engine and the LLM difficulty modifier.

The LLM reads recent notes and returns a 1-5 difficulty score per movement
(`difficulty`). Python then builds the whole workout from the coded ruleset
(`engine`), rounded to loadable weights, and the generator service renders and
uploads it as a Strong CSV.
"""

from __future__ import annotations

from . import rules
from .difficulty import score_difficulty
from .intents import IntentResult, parse_request
from .summary import parse_session_position, summarise_cycle
from .engine import (
    DIFFICULTY_MULTIPLIER,
    NEUTRAL_SCORE,
    SKIP_SCORE,
    SetRow,
    Workout,
    active_lifts,
    estimate_mrs_weight,
    next_session,
    prescribe,
    render_csv,
    rm_attempt_weight,
)

__all__ = [
    "rules",
    "score_difficulty",
    "IntentResult",
    "parse_request",
    "parse_session_position",
    "summarise_cycle",
    "DIFFICULTY_MULTIPLIER",
    "NEUTRAL_SCORE",
    "SKIP_SCORE",
    "SetRow",
    "Workout",
    "active_lifts",
    "estimate_mrs_weight",
    "next_session",
    "prescribe",
    "render_csv",
    "rm_attempt_weight",
]
