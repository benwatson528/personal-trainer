"""Difficulty modifier: the LLM's only job in workout generation.

The LLM reads the athlete's recent training notes AND their explicit request
for the session, and returns one difficulty score (1-5) per movement. That is
the whole model contribution. Everything else — exercise selection, set/rep
schemes, weight arithmetic, rounding to the athlete's own kit, serialisation —
is Python, from the coded J&T 2.0 ruleset in :mod:`personal_trainer.jnt.rules`.

The score scale:

    1 = skip the movement (explicit request only — "skip squats")
    2 = ~50% lighter (explicit request only — "much lighter", injured, long break)
    3 = ~10% lighter (deducible from recent notes, e.g. tired/run down)
    4 = exactly as programmed (the default, almost always — and when unsure)
    5 = ~5% harder (explicit request only — "push it", "hard day")

The LLM never deduces 1, 2 or 5 from notes alone; those exist only as explicit
requests. It may deduce 3 from notes. When the request and the notes conflict,
the explicit request wins. Anything ambiguous defaults to 4.

A flaky call, an empty history or an unparseable response all fall back to
score 4, so generation never fails because the model could not be reached.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field

from ..integrations.llm import LLMClient

logger = logging.getLogger("personal_trainer.jnt.difficulty")

# The full score range the LLM is allowed to return. 1/2/5 require an explicit
# request; 3 may come from notes; 4 is the neutral default and the unsure fallback.
MIN_SCORE = 1
MAX_SCORE = 5
NEUTRAL_SCORE = 4


@dataclass
class DifficultyResult:
    """Per-exercise difficulty plus what the athlete explicitly asked for."""

    # Final score (1-5) for every exercise, combining notes and the request.
    scores: dict[str, int] = field(default_factory=dict)
    # Only the exercises the athlete explicitly asked to change (score != 4).
    requested: dict[str, int] = field(default_factory=dict)
    # Short human reason for each non-neutral score, e.g.
    # "10% lighter due to a recent leg injury". Empty when the LLM gave none.
    notes: dict[str, str] = field(default_factory=dict)
    # Exercises named in the request but not programmed that day.
    unmatched: list[str] = field(default_factory=list)


_SYSTEM = """You read an athlete's recent training notes and their explicit request for the session, and decide how hard to push each exercise in their next session.

Return a difficulty score from 1 to 5 for every exercise listed:
  1 = skip it entirely (ONLY if they explicitly asked to skip it)
  2 = back off about 50% (ONLY if they explicitly asked to go much lighter, or said they are injured or haven't trained in a long while)
  3 = back off about 10% (use this when the notes suggest they are tired, run down, or coming back after a break)
  4 = exactly as programmed (the default; use this when unsure, or when there is no clear reason)
  5 = push about 5% harder (ONLY if they explicitly asked to push harder / go hard / increase; a general "I want to work out" / "train today" is NOT such a request)

Rules:
- From the notes alone you may only return 3 (tired/run down) or 4 (neutral). Never 1, 2 or 5 from notes — those need an explicit request.
- Do NOT add weight or push harder just because the athlete said they want to work out or train today. Score 5 requires an explicit request to push harder, go hard, or increase weight. Without such a request, every movement stays at 4.
- If the athlete's request names a movement and asks for something (skip, much lighter, go easy/light, push/harder), apply that to that movement. That request overrides the notes.
- A whole-session statement ("light day", "hard day", "much lighter today") applies to every movement.
- Judge ONLY from what they wrote: how sessions felt, niggles and pain, form cues, energy, sleep, and their explicit request. The weights and reps are context only — do NOT do any arithmetic and do NOT try to choose loads.
- Be conservative. A note about a different movement is NOT a reason to change every movement. When a movement has no specific note, return 4, not a guess.
- If you cannot tell, return 4. Never invent a skip or a push.

Return JSON only, exactly:
{"scores": {"<exercise>": <1-5>, ...},
 "requested": {"<exercise>": <1-5>, ...},
 "notes": {"<exercise>": "<short human reason, only where score != 4>"},
 "unmatched": ["<exercise name they mentioned that isn't programmed today>"]}

with one entry in "scores" for every exercise listed. "requested" lists only
the movements whose score came from an explicit request (not from notes),
"notes" gives one very short phrase per movement that is not 4 — at most
about 8 words, no meta-commentary, and do NOT mention the request, the
athlete, or that anything was "asked for". Just the change and why, e.g.
"10% lighter due to knee trouble" or "5% harder than programmed". Omit it
when there is nothing to say), and "unmatched" lists any
movement they named that is not programmed today. Nothing else."""


def _parse_scores(content: str) -> DifficultyResult:
    """Pull the scores/requested/unmapped out of a model response."""
    if not content:
        return DifficultyResult()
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
        raw_scores = parsed.get("scores", {})
        if not isinstance(raw_scores, dict):
            raw_scores = {}
        scores = {}
        for exercise, value in raw_scores.items():
            scores[str(exercise)] = _clamp(value)
        requested_raw = parsed.get("requested", {})
        requested = {}
        if isinstance(requested_raw, dict):
            for exercise, value in requested_raw.items():
                if str(exercise) in scores:
                    requested[str(exercise)] = _clamp(value)
        raw_notes = parsed.get("notes", {})
        notes = {}
        if isinstance(raw_notes, dict):
            for exercise, value in raw_notes.items():
                text = str(value).strip()
                if text and str(exercise) in scores:
                    notes[str(exercise)] = text
        unmatched_raw = parsed.get("unmatched", [])
        unmatched = [str(u) for u in unmatched_raw] if isinstance(unmatched_raw, list) else []
        return DifficultyResult(scores=scores, requested=requested, notes=notes, unmatched=unmatched)
    return DifficultyResult()


def _clamp(value) -> int:
    try:
        score = int(value)
    except (TypeError, ValueError):
        return NEUTRAL_SCORE
    if score < MIN_SCORE or score > MAX_SCORE:
        return NEUTRAL_SCORE
    return score


def _short_note(text: str, limit: int = 60) -> str:
    """Collapse a model note to one concise line (hard guard against verbosity).

    Strips meta-phrasings the model tends to add ("per request", "at the
    athlete's request") so the CSV reads as a plain coaching note.
    """
    flat = " ".join(str(text).split())
    lowered = flat.lower()
    for phrase in (
        "per request",
        "at the athlete's request",
        "at the athletes request",
        "per the athlete's request",
        "per the athletes request",
        "as requested",
        "because they asked",
        "since they asked",
    ):
        if phrase in lowered:
            flat = flat.replace(phrase, "")
            # Tidy the seams left by the removal: stray commas, doubled spaces.
            flat = flat.replace(",", " ")
            flat = " ".join(flat.split())
            break
    if len(flat) <= limit:
        return flat
    cut = flat[:limit]
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut.rstrip(",;:-") + "…"


def score_difficulty(
    llm: LLMClient,
    *,
    programme_name: str,
    week: int,
    day: int,
    exercises: list[str],
    history_text: str,
    user_request: str = "",
) -> DifficultyResult:
    """Return a 1-5 difficulty score for every exercise in the next session.

    The LLM considers both the recent notes and the athlete's explicit request.
    Scores 1/2/5 require an explicit request; 3 may be deduced from notes;
    4 is the neutral default and the unsure fallback. Returns a
    :class:`DifficultyResult` with the final scores, the explicit overrides,
    and any named-but-not-programmed lifts.
    """
    if not exercises:
        return DifficultyResult()
    neutral = {exercise: NEUTRAL_SCORE for exercise in exercises}

    # No notes and no explicit request: nothing to read, so don't spend a call.
    if not history_text.strip() and not (user_request and user_request.strip()):
        return DifficultyResult(scores=neutral)

    listing = "\n".join(f"- {exercise}" for exercise in exercises)
    request_block = (
        f"The athlete's explicit request for this session:\n\"{user_request}\"\n\n"
        if user_request and user_request.strip()
        else "The athlete has no specific request for this session.\n\n"
    )

    prompt = (
        f"Next session: {programme_name} Week {week} Day {day}.\n\n"
        f"Score every one of these movements:\n{listing}\n\n"
        "The athlete's recent sessions, newest first. Their notes are what "
        "matter — read them closely:\n\n"
        f"{history_text}\n\n"
        f"{request_block}"
        'Answer with JSON only: {"scores": {"<exercise>": 1-5, ...}, '
        '"requested": {...}, "unmatched": [...]}'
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
        return DifficultyResult(scores=neutral)

    result = _parse_scores(getattr(response, "content", "") or "")
    if not result.scores:
        logger.warning("difficulty: could not parse a score map; using neutral scores")
        return DifficultyResult(scores=neutral)

    # Ensure every exercise has a score (default neutral) and requested only
    # contains exercises that exist and differ from neutral.
    scores = {exercise: result.scores.get(exercise, NEUTRAL_SCORE) for exercise in exercises}
    requested = {
        exercise: score
        for exercise, score in result.requested.items()
        if exercise in scores and score != NEUTRAL_SCORE
    }
    notes = {
        exercise: _short_note(text)
        for exercise, text in result.notes.items()
        if exercise in scores and scores[exercise] != NEUTRAL_SCORE
    }
    return DifficultyResult(scores=scores, requested=requested, notes=notes, unmatched=result.unmatched)
