"""The J&T 2.0 ruleset, encoded deterministically.

This module is the machine-readable form of
``programmes/J&T 2.0/reference.md``: which lifts sit in which tier on which
day, the per-week RM and percentage tables, warmup structure and rest periods.
The reference document is the human-readable write-up; this module is the copy
the generator actually executes, so the numbers cannot silently drift.

Only J&T 2.0 lives here. The generic machinery (turning a ``(week, day)` and a
set of difficulty scores into a workout, rounding to loadable weights, rendering
Strong CSV) lives in `engine.py`. Splitting it this way keeps the programme
specifics in one auditable place.

The `training_maxes` are *not* here: they belong to the athlete and change as
they progress, so they live in the programme config (``config/programmes.yaml``).
`DEFAULT_TRAINING_MAXES` mirrors the reference's "User's Training Maxes" table
only as a fallback for a programme config that omits them.
"""

from __future__ import annotations

from dataclasses import dataclass

# --- Days ------------------------------------------------------------------


@dataclass(frozen=True)
class Lift:
    name: str
    tier: str  # T1 | T2a | T2b | T2c | T3a | T3b
    tm: str | None = None


# One `Lift` per movement, in the order performed. Exercise names are the exact
# Strong names from the day templates in
# programmes/J&T 2.0/templates/day_*.csv, guarded by a test so the two cannot
# drift apart. `tm` is the key into the programme's training maxes; None means
# the movement is MRS work with no TM.
DAY_PLANS: dict[int, tuple[Lift, ...]] = {
    1: (
        Lift("Squat (Barbell)", "T1", "squat"),
        Lift("Romanian Deadlift (Barbell)", "T2a", "romanian_deadlift"),
        Lift("Chest Supported Row", "T2b"),
        Lift("Skullcrusher (Barbell)", "T2c"),
        Lift("T Bar Row", "T3a"),
        Lift("Hammer Curl (Dumbbell)", "T3b"),
    ),
    2: (
        Lift("Bench Press (Barbell)", "T1", "bench_press"),
        Lift("Bench Press - Close Grip (Barbell)", "T2a", "bench_press"),
        Lift("Seated Overhead Press (Dumbbell)", "T2b"),
        Lift("Shrug (Dumbbell)", "T2c"),
        Lift("Incline Bench Press (Dumbbell)", "T3a"),
        Lift("Reverse Fly (Dumbbell)", "T3b"),
    ),
    3: (
        Lift("Romanian Deadlift (Barbell)", "T1", "romanian_deadlift"),
        Lift("Squat (Barbell)", "T2a", "squat"),
        Lift("Pullover (Dumbbell)", "T2b"),
        Lift("Hip Thrust (Barbell)", "T2c"),
        Lift("Bent Over Row (Barbell)", "T3a"),
        Lift("Bicep Curl (Dumbbell)", "T3b"),
    ),
    4: (
        Lift("Overhead Press (Barbell)", "T1", "overhead_press"),
        Lift("Bench Press (Barbell)", "T2a", "bench_press"),
        Lift("Landmine Shoulder Press", "T2b"),
        Lift("Tricep Kickback Dumbbell", "T2c"),
        Lift("Shrug (Dumbbell)", "T3a"),
        Lift("Incline Curl (Dumbbell)", "T3b"),
    ),
}

# Fallback training maxes (kg). The programme's programmes.yaml is the source of
# truth; these match the reference's "User's Training Maxes" table so a
# programme with no explicit maxes still generates sensibly.
DEFAULT_TRAINING_MAXES: dict[str, float] = {
    "squat": 130.0,
    "bench_press": 106.0,
    "romanian_deadlift": 185.0,
    "overhead_press": 65.0,
}

# --- Rest and warmups ------------------------------------------------------

# Working rest per tier (seconds). T3a/T3b both use the "T3" entry.
TIER_REST: dict[str, int] = {
    "T1": 180,
    "T2a": 180,
    "T2b": 120,
    "T2c": 60,
    "T3": 60,
}
WARMUP_REST = 60

# Warmup sets per tier, and the fractions of the working weight they ramp
# through. T1 gets up to three ("up to", so always three here); T2a exactly one.
WARMUP_SETS: dict[str, int] = {"T1": 3, "T2a": 1}
T1_WARMUP_FRACTIONS = (0.5, 0.7, 0.9)
T2A_WARMUP_FRACTION = 0.7

# Every T2b, T2c and T3 movement is exactly three max-rep sets.
MRS_SETS = 3


def tier_rest(tier: str) -> int:
    """Working rest for a tier, folding T3a/T3b onto "T3"."""
    return TIER_REST["T3" if tier.startswith("T3") else tier]


# --- Week tables -----------------------------------------------------------


@dataclass(frozen=True)
class T1Week:
    reps: int  # reps for the RM set (1 = the 1RM attempt)
    drop_sets: int  # number of drop sets (0 during the 1RM weeks)
    drop_reps: int = 0
    drop_percent: float = 0.0
    drop_of_rm: bool = False  # Block 2: % of this session's RM attempt, not % of TM


@dataclass(frozen=True)
class T2aWeek:
    percent: float  # of the T2a lift's own training max
    reps: int
    sets: int


T1_WEEKS: dict[int, T1Week] = {
    1: T1Week(10, 3, 6, 0.70),
    2: T1Week(8, 3, 5, 0.75),
    3: T1Week(6, 3, 4, 0.80),
    4: T1Week(4, 3, 3, 0.825),
    5: T1Week(2, 4, 2, 0.85),
    6: T1Week(1, 0),
    7: T1Week(6, 5, 3, 0.85, drop_of_rm=True),
    8: T1Week(4, 5, 2, 0.85, drop_of_rm=True),
    9: T1Week(2, 5, 1, 0.85, drop_of_rm=True),
    10: T1Week(5, 3, 2, 0.90, drop_of_rm=True),
    11: T1Week(3, 3, 1, 0.90, drop_of_rm=True),
    12: T1Week(1, 0),
}

# T2a: None = a rest week (weeks 6 and 12).
T2A_WEEKS: dict[int, T2aWeek | None] = {
    1: T2aWeek(0.50, 10, 4),
    2: T2aWeek(0.60, 8, 4),
    3: T2aWeek(0.70, 6, 4),
    4: T2aWeek(0.75, 4, 5),
    5: T2aWeek(0.80, 2, 7),
    6: None,
    7: T2aWeek(0.70, 6, 5),
    8: T2aWeek(0.75, 5, 5),
    9: T2aWeek(0.80, 4, 5),
    10: T2aWeek(0.825, 3, 6),
    11: T2aWeek(0.85, 2, 7),
    12: None,
}

# MRS: (T2b/T2c target reps, T3 target reps). None = rest.
# Weeks 7-12 have no new T3 RM, so T3 continues at the most recent programmed
# 10RM; T2b/T2c rest in weeks 11-12.
MRS_WEEKS: dict[int, tuple[int | None, int | None]] = {
    1: (15, 20),
    2: (12, 18),
    3: (10, 16),
    4: (8, 14),
    5: (6, 12),
    6: (None, 10),
    7: (15, 10),
    8: (12, 10),
    9: (10, 10),
    10: (6, 10),
    11: (None, 10),
    12: (None, 10),
}

PROGRAMME_LENGTH_WEEKS = 12


def table_week(week: int) -> int:
    """Map an absolute week number onto the 1..12 table (cycles repeat)."""
    if week < 1:
        week = 1
    return ((week - 1) % PROGRAMME_LENGTH_WEEKS) + 1
