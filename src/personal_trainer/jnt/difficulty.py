"""Difficulty modifier: the LLM's only job in workout generation.

The LLM reads the athlete's recent training notes and returns one difficulty
score (1-5) per movement for the next session. That is the whole model
contribution. Everything else — exercise selection, set/rep schemes, weight
arithmetic, rounding to the athlete's own kit, serialisation — is Python, from
the coded J&T 2.0 ruleset in :mod:`personal_trainer.jnt.rules`.

    1 = skip the movement
    2 = back off ~2.5%
    3 = exactly as programmed (default)
    4 = push ~2.5% harder
    5 = push ~5% harder

A flaky call, an empty history or an unparseable response all fall back to
score 3, so generation never fails because the model could not be reached.
"""

from __future__ import annotations

import json
import logging
import re

from ..integrations.llm import LLMClient

logger = logging.getLogger("personal_trainer.jnt.difficulty")

MIN_SCORE = 1
MAX_SCORE = 5
NEUTRAL_SCORE = 3

_SYSTEM = """You read an athlete's recent training notes and decide how hard to push each exercise in their next session.

For each exercise, return a difficulty score from 1 to 5:
 1 = skip it entirely
 2 = back off (about 2.5% lighter)
 3 = exactly as programmed
 4 = push a little harder (about 2.5% heavier)
 5 = push harder (about 5% heavier)

Judge ONLY from what the athlete wrote in their notes: how sessions felt, niggles
and pain, form cues, grip, energy, sleep, and anything they asked to fix. The
weights and reps are context only — do NOT do any arithmetic and do NOT try to
choose loads.

Be conservative. A note about a different movement — or a general comment such
as poor sleep — is NOT a reason to change every movement. Change a movement only
when the notes name that movement, or when there is an explicit whole-session
statement ("everything felt heavy", "take it easy today"). Do not generalise a
niggle to movements it does not obviously involve. When a movement has no
specific note, return 3, not a guess.

Return JSON only, exactly: {"scores": {"<exercise>": <1-5>, ...}} with one entry
for every exercise listed. Nothing else."""


def _clamp(value) -> int:
    try:
        score = int(value)
    except (TypeError, ValueError):
        return NEUTRAL_SCORE
    if score < MIN_SCORE or score > MAX_SCORE:
        return NEUTRAL_SCORE
    return score


def _parse_scores(content: str) -> dict:
    """Pull the {exercise: score} mapping out of a model response."""
    if not content:
        return {}
    candidates = []
    fenced = re.search(r"```(?:json)?\s*\n(.*?)```", content, re.DOTALL)
    if fenced:
        candidates.append(fenced.group(1))
    candidates.append(content)
    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if not isinstance(parsed, dict):
            continue
        scores = parsed.get("scores", parsed)
        if isinstance(scores, dict):
            return scores
    return {}


def score_difficulty(
    llm: LLMClient,
    *,
    programme_name: str,
    week: int,
    day: int,
    exercises: list[str],
    history_text: str,
) -> dict[str, int]:
    """Return a 1-5 difficulty score for every exercise in the next session."""
    if not exercises:
        return {}
    neutral = {exercise: NEUTRAL_SCORE for exercise in exercises}
    if not history_text.strip():
        # No notes to read: programmed verbatim.
        return neutral

    listing = "\n".join(f"- {exercise}" for exercise in exercises)
    prompt = (
        f"Next session: {programme_name} Week {week} Day {day}.\n\n"
        f"Score every one of these movements:\n{listing}\n\n"
        "The athlete's recent sessions, newest first. Their notes are what "
        "matter — read them closely:\n\n"
        f"{history_text}\n\n"
        'Answer with JSON only: {"scores": {"<exercise>": 1-5, ...}}'
    )
    try:
        response = llm.complete(
            messages=[
                {"role": "system", "content": _SYSTEM},
                {"role": "user", "content": prompt},
            ],
            response_format={"type": "json_object"},
        )
    except Exception as exc:  # a flaky call must not block the workout
        logger.warning("difficulty: LLM call failed: %s", exc)
        return neutral

    scores = _parse_scores(getattr(response, "content", "") or "")
    if not scores:
        logger.warning("difficulty: could not parse a score map; using neutral scores")
        return neutral
    return {exercise: _clamp(scores.get(exercise, NEUTRAL_SCORE)) for exercise in exercises}
