"""Narrow, validated instructions from the athlete's own request.

The LLM may pass the user's request to generation as ``user_request``. That is
useful — "go easy on squats today" should shape the session — but it must not
turn back into free-form workout generation. This module recognises only a
small vocabulary of *directives* and maps them onto the same 1-5 difficulty
scale used by :mod:`personal_trainer.jnt.difficulty`:

    1 skip the movement, 2 back off, 3 as programmed, 4 push, 5 push harder.

Everything else is ignored. In particular no weight, rep count, set count,
exercise name outside the day's programmed lifts, or CSV is ever taken from the
request. A number in the request ("make squats 102.5kg") has no effect; use the
notes-based difficulty score or the documented scale instead.

Recognised forms are deliberately plain:

    "skip deadlifts"
    "go easy on squats, push bench"
    "light day"
    "leave out close grip bench and hammer curls"

An instruction naming a movement that is not programmed that day is reported
as unmatched rather than applied to some vaguely similar lift.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

SKIP_SCORE = 1
BACK_OFF_SCORE = 2
NEUTRAL_SCORE = 3
PUSH_SCORE = 4

# Aliases -> exact Strong exercise names from rules.DAY_PLANS. The explicit
# aliases are short forms an athlete would actually type; the full canonical
# names are added below. Ambiguous short forms map to one sensible default,
# with a more specific alias available for the alternative.
_ALIASES: dict[str, tuple[str, ...]] = {
    "back squat": ("Squat (Barbell)",),
    "squat": ("Squat (Barbell)",),
    "squats": ("Squat (Barbell)",),
    "deadlift": ("Romanian Deadlift (Barbell)",),
    "deadlifts": ("Romanian Deadlift (Barbell)",),
    "rdl": ("Romanian Deadlift (Barbell)",),
    "romanian deadlift": ("Romanian Deadlift (Barbell)",),
    "chest supported row": ("Chest Supported Row",),
    "chest-supported row": ("Chest Supported Row",),
    "skullcrusher": ("Skullcrusher (Barbell)",),
    "skullcrushers": ("Skullcrusher (Barbell)",),
    "t bar row": ("T Bar Row",),
    "t-bar row": ("T Bar Row",),
    "t bar rows": ("T Bar Row",),
    "hammer curl": ("Hammer Curl (Dumbbell)",),
    "hammer curls": ("Hammer Curl (Dumbbell)",),
    "bench": ("Bench Press (Barbell)",),
    "bench press": ("Bench Press (Barbell)",),
    "close grip bench": ("Bench Press - Close Grip (Barbell)",),
    "close grip bench press": ("Bench Press - Close Grip (Barbell)",),
    "close-grip bench": ("Bench Press - Close Grip (Barbell)",),
    "seated ohp": ("Seated Overhead Press (Dumbbell)",),
    "seated overhead press": ("Seated Overhead Press (Dumbbell)",),
    "shrug": ("Shrug (Dumbbell)",),
    "shrugs": ("Shrug (Dumbbell)",),
    "incline bench": ("Incline Bench Press (Dumbbell)",),
    "incline bench press": ("Incline Bench Press (Dumbbell)",),
    "reverse fly": ("Reverse Fly (Dumbbell)",),
    "reverse flies": ("Reverse Fly (Dumbbell)",),
    "pullover": ("Pullover (Dumbbell)",),
    "pullovers": ("Pullover (Dumbbell)",),
    "hip thrust": ("Hip Thrust (Barbell)",),
    "hip thrusts": ("Hip Thrust (Barbell)",),
    "bent over row": ("Bent Over Row (Barbell)",),
    "bent-over row": ("Bent Over Row (Barbell)",),
    "bicep curl": ("Bicep Curl (Dumbbell)",),
    "bicep curls": ("Bicep Curl (Dumbbell)",),
    "ohp": ("Overhead Press (Barbell)",),
    "overhead press": ("Overhead Press (Barbell)",),
    "landmine press": ("Landmine Shoulder Press",),
    "landmine shoulder press": ("Landmine Shoulder Press",),
    "tricep kickback": ("Tricep Kickback Dumbbell",),
    "tricep kickbacks": ("Tricep Kickback Dumbbell",),
    "incline curl": ("Incline Curl (Dumbbell)",),
    "incline curls": ("Incline Curl (Dumbbell)",),
}
for _exercise in {name for names in _ALIASES.values() for name in names}:
    _ALIASES[_exercise.lower()] = (_exercise,)

# Longest phrase first, so "close grip bench press" wins over "bench press".
_ALIAS_ITEMS = sorted(_ALIASES.items(), key=lambda item: (-len(item[0]), len(item[1])))

_CLAUSE_SPLIT = re.compile(r"[,;.]|\band\b|\bthen\b|\bplus\b", re.IGNORECASE)

_GLOBAL_DIRECTIVES: tuple[tuple[re.Pattern[str], int], ...] = (
    (re.compile(r"\b(light day|easy day|take it easy|back off day)\b", re.IGNORECASE), BACK_OFF_SCORE),
    (re.compile(r"\b(hard day|push it|go hard)\b", re.IGNORECASE), PUSH_SCORE),
)

_NEGATED_ACTION = re.compile(
    r"\b(?:do ?n'?t|do not)\s+(?:skip|drop|omit|leave out)\b", re.IGNORECASE
)

_ACTIONS: tuple[tuple[re.Pattern[str], int], ...] = (
    (re.compile(r"\b(skip|leave out|drop|omit|without|don'?t do)\b", re.IGNORECASE), SKIP_SCORE),
    (re.compile(r"\b(go easy on|ease up on|back off|lighter|easier|reduce)\b", re.IGNORECASE), BACK_OFF_SCORE),
    (re.compile(r"\b(push|harder|heavier|increase|add weight to)\b", re.IGNORECASE), PUSH_SCORE),
)


@dataclass
class IntentResult:
    """Difficulty overrides taken from the request, plus names we could not apply."""

    overrides: dict[str, int] = field(default_factory=dict)
    unmatched: list[str] = field(default_factory=list)


def _exercises_in(clause: str, exercises: list[str]) -> tuple[list[str], list[str]]:
    """(active exercises named, alias forms named but not active)."""
    text = clause.lower()
    matches = [
        (alias, names)
        for alias, names in _ALIAS_ITEMS
        if re.search(rf"(?<!\w){re.escape(alias)}(?!\w)", text)
    ]
    if not matches:
        return [], []

    # The longest alias wins: "close grip bench press" must not also change the
    # ordinary bench press. Aliases are pre-sorted by descending length.
    longest = len(matches[0][0])
    matched: list[str] = []
    unmatched: list[str] = []
    for alias, names in matches:
        if len(alias) != longest:
            continue
        active = [name for name in names if name in exercises]
        for name in active:
            if name not in matched:
                matched.append(name)
        if not active and alias not in unmatched:
            unmatched.append(alias)
    return matched, unmatched


def parse_request(user_request: str, exercises: list[str]) -> IntentResult:
    """Map plain directives in `user_request` onto difficulty scores.

    Only names in `exercises` (the lifts actually programmed that day) can be
    changed. Numbers, loads, reps and anything else in the request are ignored.
    """
    result = IntentResult()
    if not user_request or not exercises:
        return result

    for pattern, score in _GLOBAL_DIRECTIVES:
        if pattern.search(user_request):
            result.overrides.update({exercise: score for exercise in exercises})
            break

    for clause in _CLAUSE_SPLIT.split(user_request):
        named, unmatched = _exercises_in(clause, exercises)
        if not named and not unmatched:
            continue
        if _NEGATED_ACTION.search(clause):
            continue
        if unmatched:
            result.unmatched.extend(unmatched)
        action = next((score for pattern, score in _ACTIONS if pattern.search(clause)), None)
        if action is not None:
            result.overrides.update({exercise: action for exercise in named})

    return result
