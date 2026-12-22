"""The deterministic J&T 2.0 generator.

Given a (week, day), the programme's training maxes, the difficulty scores the
LLM returned and the athlete's recent history, this module produces every set
of the next workout — exercises, sets, reps, loads, rest and notes. It does all
the arithmetic the LLM used to get wrong:

- T1 RM attempt weight from the Epley-inverted formula, drop sets as % of TM
  (Block 1) or % of the session's RM (Block 2).
- T2a as % of the T2a lift's own training max.
- T2b/T2c/T3 MRS loads estimated from the athlete's recent sets for that
  movement and this week's target RM.
- Every working weight rounded to something the athlete can actually load.
- The difficulty modifier applied to every working weight.

Nothing here calls an LLM. The LLM's only contribution is the per-exercise
difficulty score, which is applied as a multiplier.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field

from ..equipment import Equipment
from ..strong.equipment_rules import implement_of, round_to_loadable
from . import rules
from .rules import Lift, table_week

# One point of the 1-5 scale is 2.5% of load; 3 is "exactly as programmed".
# Score 1 is handled separately (the exercise is dropped).
DIFFICULTY_MULTIPLIER: dict[int, float] = {
    2: 0.50,
    3: 0.90,
    4: 1.00,
    5: 1.05,
}
SKIP_SCORE = 1
NEUTRAL_SCORE = 4

_COLUMNS = (
    "Date",
    "Timezone",
    "Workout",
    "Workout Duration (s)",
    "Group",
    "Exercise",
    "Set",
    "Weight (kg)",
    "Reps",
    "RPE",
    "Distance (m)",
    "Duration (s)",
    "Rest Timer (s)",
    "Workout Notes",
    "Exercise Notes",
)


@dataclass
class SetRow:
    exercise: str
    set_id: str
    weight: float
    reps: int | None
    rest: int
    note: str


@dataclass
class Workout:
    label: str
    week: int
    day: int
    rows: list[SetRow] = field(default_factory=list)
    difficulty: dict[str, int] = field(default_factory=dict)
    skipped: list[str] = field(default_factory=list)
    # Human adjustment note per exercise (non-neutral only); rendered to the
    # Strong "Exercise Notes" column. Empty for neutral movements.
    notes: dict[str, str] = field(default_factory=dict)
    # (exercise, original_target_kg, rounded_kg) for any weight that had to be
    # rounded up because it wasn't loadable from the athlete's equipment.
    adjustments: list[tuple[str, float, float]] = field(default_factory=list)


# --------------------------------------------------------------------- schedule


def _day_number(session: str | None) -> int | None:
    """'day_3' / 'Day 3' -> 3. None if the string carries no day number."""
    if not session:
        return None
    match = re.search(r"day[_\s-]*(\d)", str(session), re.IGNORECASE)
    return int(match.group(1)) if match else None


def _position_week_day(position) -> tuple[int | None, int | None]:
    if position is None:
        return None, None
    return getattr(position, "week", None), _day_number(getattr(position, "session", None))


def next_session(prog_state) -> tuple[int, int]:
    """The (week, day) the programme state is pointing at.

    A pending prescription wins (the athlete has not trained it yet, so we
    regenerate the same day). Otherwise the session after the last confirmed
    one: day 1..4 within a week, rolling to day 1 of the next week. A brand-new
    programme starts at week 1 day 1.
    """
    pending = getattr(prog_state, "pending_workout", None) if prog_state else None
    if pending is not None:
        week, day = _position_week_day(getattr(pending, "programme_position", None))
        if week and day:
            return int(week), int(day)
        # Older pending records carry only a label such as "… Week 2 Day 3".
        label = getattr(pending, "label", None) or ""
        m = re.search(r"week[_\s-]*(\d+)", label, re.IGNORECASE)
        d = _day_number(label)
        if m and d:
            return int(m.group(1)), d

    latest = getattr(prog_state, "latest_confirmed_workout", None) if prog_state else None
    week, day = _position_week_day(getattr(latest, "programme_position", None))
    if week and day:
        if day >= 4:
            return int(week) + 1, 1
        return int(week), int(day) + 1
    return 1, 1


def active_lifts(week: int, day: int) -> list[Lift]:
    """The movements actually performed this week/day (rest weeks drop some)."""
    plan = rules.DAY_PLANS.get(day)
    if not plan:
        return []
    tw = table_week(week)
    t2a = rules.T2A_WEEKS.get(tw)
    t2_rm, t3_rm = rules.MRS_WEEKS.get(tw, (None, None))
    out: list[Lift] = []
    for lift in plan:
        if lift.tier == "T1":
            out.append(lift)
        elif lift.tier == "T2a":
            if t2a is not None:
                out.append(lift)
        elif lift.tier in ("T2b", "T2c"):
            if t2_rm is not None:
                out.append(lift)
        elif lift.tier.startswith("T3"):
            if t3_rm is not None:
                out.append(lift)
    return out


# --------------------------------------------------------------------- weights


def rm_attempt_weight(tm: float, reps: int) -> float:
    """The weight whose estimated 1RM equals the TM (Epley, inverted).

    A 1RM takes the TM directly: the formula inverts an estimate that is
    unreliable at a single rep, and a one-rep set *is* the maximum.
    """
    if reps <= 1:
        return tm
    return tm * 30.0 / (30.0 + reps)


def _round(
    equipment: Equipment, exercise: str, target: float,
    adjustments: list | None = None,
) -> float:
    return round_to_loadable(equipment, exercise, target, adjustments)


def _tm_for(training_maxes: dict[str, float], key: str | None) -> float:
    """A lift's training max, falling back to the documented default."""
    if key and key in training_maxes:
        return float(training_maxes[key])
    return float(rules.DEFAULT_TRAINING_MAXES.get(key or "", 0.0))


def _accessory_entry(history: list[dict], exercise: str) -> tuple[float, int] | None:
    """(working weight, reps of the first working set) from the most recent
    session that recorded this movement."""
    for record in history or []:
        sets = (record.get("sets") or {}).get(exercise)
        if not sets:
            continue
        best_weight = max(w for w, _ in sets)
        first_reps = next(r for w, r in sets if w == best_weight)
        if best_weight <= 0 or first_reps <= 0:
            return None
        return best_weight, first_reps
    return None


def _default_accessory_weight(equipment: Equipment, exercise: str) -> float:
    """A safe starting load when a movement has no history yet."""
    if implement_of(exercise) == "Dumbbell" and equipment.dumbbells:
        return min(equipment.dumbbells)
    bar = equipment.bars.get("barbell")
    return bar if bar else 20.0


def estimate_mrs_weight(
    history: list[dict], exercise: str, target_rm: int, equipment: Equipment
) -> float:
    """Estimate the load for a target RM from the athlete's recent sets.

    From the last session's working set, estimate a one-rep max (Epley) and
    solve for the weight that lands `target_rm`. When the movement is new, fall
    back to a conservatively light load rather than guess.
    """
    entry = _accessory_entry(history, exercise)
    if entry is None:
        return _default_accessory_weight(equipment, exercise)
    weight, reps = entry
    if reps == target_rm:
        return weight
    return weight * (30.0 + reps) / (30.0 + target_rm)


# ------------------------------------------------------------------- prescribing


def _t1_rows(
    lift: Lift, week_table: rules.T1Week, multiplier: float, tm: float,
    equipment: Equipment, adjustments: list | None = None,
) -> list[SetRow]:
    work = rm_attempt_weight(tm, week_table.reps) * multiplier
    rows: list[SetRow] = []
    for fraction in rules.T1_WARMUP_FRACTIONS[: rules.WARMUP_SETS["T1"]]:
        rows.append(
            SetRow(lift.name, "W", _round(equipment, lift.name, work * fraction, adjustments),
                   None, rules.WARMUP_REST, f"T1 Warmup")
        )
    rows.append(
        SetRow(lift.name, "1", _round(equipment, lift.name, work, adjustments),
               week_table.reps, rules.TIER_REST["T1"], f"T1 RM set")
    )
    if week_table.drop_sets:
        base = work if week_table.drop_of_rm else tm
        drop = base * week_table.drop_percent * multiplier
        for index in range(week_table.drop_sets):
            last = index == week_table.drop_sets - 1
            rows.append(
                SetRow(
                    lift.name,
                    str(index + 2),
                    _round(equipment, lift.name, drop, adjustments),
                    week_table.drop_reps,
                    rules.TIER_REST["T1"],
                    "T1 Drop set — optional AMRAP" if last else "T1 Drop set",
                )
            )
    return rows


def _t2a_rows(
    lift: Lift, week_table: rules.T2aWeek, multiplier: float, tm: float,
    equipment: Equipment, adjustments: list | None = None,
) -> list[SetRow]:
    target = tm * week_table.percent * multiplier
    weight = _round(equipment, lift.name, target, adjustments)
    rows = [
        SetRow(
            lift.name,
            "W",
            _round(equipment, lift.name, target * rules.T2A_WARMUP_FRACTION, adjustments),
            None,
            rules.WARMUP_REST,
            f"{lift.tier} Warmup",
        )
    ]
    for index in range(1, week_table.sets + 1):
        rows.append(
            SetRow(lift.name, str(index), weight, week_table.reps,
                   rules.TIER_REST["T2a"], f"{lift.tier} working set")
        )
    return rows


def _mrs_rows(
    lift: Lift,
    target_rm: int,
    multiplier: float,
    equipment: Equipment,
    history: list[dict],
    adjustments: list | None = None,
) -> list[SetRow]:
    base = estimate_mrs_weight(history, lift.name, target_rm, equipment)
    weight = _round(equipment, lift.name, base * multiplier, adjustments)
    note = f"{lift.tier} MRS working set"
    return [
        SetRow(lift.name, str(i), weight, target_rm, rules.tier_rest(lift.tier), note)
        for i in range(1, rules.MRS_SETS + 1)
    ]


def prescribe(
    *,
    programme_name: str,
    week: int,
    day: int,
    difficulty: dict[str, int] | None,
    training_maxes: dict[str, float],
    equipment: Equipment,
    history: list[dict] | None = None,
    extra_notes: dict[str, str] | None = None,
) -> Workout:
    """Build the full workout for (week, day)."""
    lifts = active_lifts(week, day)
    if not lifts:
        raise ValueError(f"No movements programmed for week {week} day {day}")

    tw = table_week(week)
    t1_table = rules.T1_WEEKS[tw]
    t2a_table = rules.T2A_WEEKS[tw]
    t2_rm, t3_rm = rules.MRS_WEEKS[tw]
    scores = dict(difficulty or {})
    notes = dict(extra_notes or {})
    history = history or []
    adjustments: list[tuple[str, float, float]] = []

    label = f"{programme_name} - Week {week} Day {day}"
    workout = Workout(label=label, week=week, day=day)

    for lift in lifts:
        score = scores.get(lift.name, NEUTRAL_SCORE)
        if score == SKIP_SCORE:
            workout.skipped.append(lift.name)
            workout.difficulty[lift.name] = score
            continue
        multiplier = DIFFICULTY_MULTIPLIER.get(score, 1.0)
        workout.difficulty[lift.name] = score
        if note := notes.get(lift.name):
            workout.notes[lift.name] = note

        if lift.tier == "T1":
            workout.rows += _t1_rows(
                lift, t1_table, multiplier, _tm_for(training_maxes, lift.tm), equipment,
                adjustments,
            )
        elif lift.tier == "T2a":
            if t2a_table is None:
                continue
            workout.rows += _t2a_rows(
                lift, t2a_table, multiplier, _tm_for(training_maxes, lift.tm), equipment,
                adjustments,
            )
        elif lift.tier in ("T2b", "T2c"):
            if t2_rm is None:
                continue
            workout.rows += _mrs_rows(lift, t2_rm, multiplier, equipment, history, adjustments)
        else:  # T3a / T3b
            if t3_rm is None:
                continue
            workout.rows += _mrs_rows(lift, t3_rm, multiplier, equipment, history, adjustments)

    workout.adjustments = adjustments
    return workout


# --------------------------------------------------------------------- rendering


def _fmt_weight(value: float) -> str:
    return f"{value:g}"


def _row_record(workout: Workout, row: SetRow, timestamp: str) -> dict[str, str]:
    return {
        "Date": timestamp,
        "Timezone": "",
        "Workout": workout.label,
        "Workout Duration (s)": "1",
        "Group": "",
        "Exercise": row.exercise,
        "Set": row.set_id,
        "Weight (kg)": _fmt_weight(row.weight),
        "Reps": str(row.reps) if row.reps is not None else "",
        "RPE": "",
        "Distance (m)": "",
        "Duration (s)": "",
        "Rest Timer (s)": str(row.rest) if row.rest else "",
        "Workout Notes": "",
        "Exercise Notes": row.note,
    }


def render_csv(workout: Workout, timestamp: str, headers: list[str] | None = None) -> str:
    """Render the workout as a Strong CSV in the given (or canonical) column order.

    The "Exercise Notes" column is a single field per exercise in Strong, so it
    carries one human adjustment note per movement (empty when programmed as
    written) rather than the per-set tier labels.
    """
    columns = list(headers) if headers else list(_COLUMNS)
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n", quoting=csv.QUOTE_MINIMAL)
    writer.writerow(columns)
    for row in workout.rows:
        record = _row_record(workout, row, timestamp)
        record["Exercise Notes"] = workout.notes.get(row.exercise, "")
        writer.writerow([record.get(column, "") for column in columns])
    return out.getvalue()
