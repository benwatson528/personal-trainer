"""Deterministic J&T 2.0 cycle summaries.

The chatbot can answer "how is my cycle going?" without doing any arithmetic:
this module reads the condensed session records and the coded ruleset, then
returns markdown tables and a plain-language narrative built from the same
facts. The model's job is only to present them — no estimated maxes, week
numbers or projections are invented in conversation.

A J&T cycle is 12 programmed weeks. Week numbers in state are absolute (they
keep increasing across cycles); ``table_week`` folds them onto the 1-12 tables.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from ..equipment import Equipment
from ..strong.equipment_rules import round_to_loadable
from . import rules
from .engine import rm_attempt_weight

_WEEK_RE = re.compile(r"week[_\s-]*(\d+)", re.IGNORECASE)
_DAY_RE = re.compile(r"day[_\s-]*(\d+)", re.IGNORECASE)
_TRAILING_DAY_RE = re.compile(r"(?:^|\s[-–]\s*)(\d{1,2})\s*$")
_CYCLE_WEEKS = rules.PROGRAMME_LENGTH_WEEKS
# End-of-cycle RM tests, taken from the coded T1 week table.
_PROJECTION_WEEKS = (10, 11, 12)


@dataclass(frozen=True)
class BestSet:
    weight: float
    reps: int
    date: str


def parse_session_position(label: str | None) -> tuple[int | None, int | None]:
    """(absolute week, day) from a session name.

    Handles both generated labels ("J&T 2.0 - Week 6 Day 1") and the older
    short form ("J&T 2.0 - 4"), which carries a day but no week.
    """
    text = str(label or "")
    week_match = _WEEK_RE.search(text)
    day_match = _DAY_RE.search(text)
    if day_match is None:
        trailing = _TRAILING_DAY_RE.search(text)
        day = int(trailing.group(1)) if trailing else None
    else:
        day = int(day_match.group(1))
    week = int(week_match.group(1)) if week_match else None
    return week, day


def _day_from_session(session: str | None) -> int | None:
    return parse_session_position(session)[1]


def _current_position(latest_workout, records: list[dict]) -> tuple[int, int, str | None]:
    """The active week/day, from state first and session history second.

    `training_state.yaml` is a cache, so it can lag behind the condensed
    sessions (for example after a manual import). A numbered session record is
    still a trustworthy statement of where the athlete got to.
    """
    position = getattr(latest_workout, "programme_position", None) if latest_workout else None
    label = getattr(latest_workout, "label", None) if latest_workout else None
    week, day = parse_session_position(label)
    if position is not None:
        if position.week is not None:
            week = int(position.week)
        from_position = _day_from_session(position.session)
        if from_position is not None:
            day = from_position
    if week is None:
        for record in records:  # newest first
            record_week, record_day = parse_session_position(record.get("workout"))
            if record_week is not None:
                week = record_week
                day = record_day or day
                label = label or str(record.get("workout") or "")
                break
    return (week or 1), (day or 0), label


def _normalise_cycle(cycle: int | None, default: int) -> int:
    """Accept only positive whole cycle numbers; reject booleans and junk."""
    if cycle is None:
        return default
    if isinstance(cycle, bool):
        raise ValueError("cycle must be a positive integer, not a boolean")
    try:
        number = int(cycle)
    except (TypeError, ValueError) as exc:
        raise ValueError("cycle must be a positive integer") from exc
    if number < 1 or number != cycle:
        raise ValueError("cycle must be a positive integer")
    return number


def _md(value) -> str:
    """Keep arbitrary notes from breaking the markdown table."""
    return str(value or "").replace("|", "\\|").replace("\n", " ").strip()


def _fmt(value: float | None) -> str:
    return f"{value:g}" if value is not None else "—"


def _best_set(records: list[dict], exercise: str) -> BestSet | None:
    """Heaviest set recorded for a lift in the cycle, with its date."""
    best: BestSet | None = None
    for record in records:
        for weight, reps in ((record.get("sets") or {}).get(exercise) or []):
            if weight <= 0 or reps <= 0:
                continue
            if best is None or weight > best.weight:
                best = BestSet(float(weight), int(reps), str(record.get("date", "")))
    return best


def _estimated_1rm(best: BestSet) -> float:
    """Epley from the heaviest set; a 1RM set is its own estimate."""
    if best.reps <= 1:
        return best.weight
    return best.weight * (30.0 + best.reps) / 30.0


def _t1_lifts() -> list[tuple[str, str, int]]:
    """(training-max key, Strong name, day) for the four T1 lifts."""
    out: list[tuple[str, str, int]] = []
    for day in range(1, 5):
        for lift in rules.DAY_PLANS.get(day, ()):
            if lift.tier == "T1" and lift.tm:
                out.append((lift.tm, lift.name, day))
    return out


def summarise_cycle(
    *,
    programme_name: str,
    training_maxes: dict[str, float],
    equipment: Equipment,
    latest_workout,
    history_records: list[dict] | None = None,
    cycle: int | None = None,
) -> dict:
    """Build the tables, facts and narrative for the current/selected cycle."""
    records = history_records or []
    week, day, label = _current_position(latest_workout, records)
    current_cycle = ((week - 1) // _CYCLE_WEEKS) + 1
    cycle = _normalise_cycle(cycle, current_cycle)
    start_week = (cycle - 1) * _CYCLE_WEEKS + 1
    end_week = cycle * _CYCLE_WEEKS
    cycle_week = ((week - 1) % _CYCLE_WEEKS) + 1

    in_cycle: list[dict] = []
    unplaced = 0
    for record in records:
        record_week, record_day = parse_session_position(record.get("workout"))
        if record_week is not None and start_week <= record_week <= end_week:
            in_cycle.append(record)
        elif record_week is None:
            unplaced += 1
    in_cycle.sort(key=lambda record: str(record.get("date", "")))

    # --- sessions table -----------------------------------------------------
    session_lines = [
        "| Week | Day | Date | Workout | Top T1 set | Notes |",
        "|---|---|---|---|---|---|",
    ]
    for record in in_cycle:
        rec_week, rec_day = parse_session_position(record.get("workout"))
        t1_name = ""
        if rec_day and rec_day in rules.DAY_PLANS:
            t1 = next((lift for lift in rules.DAY_PLANS[rec_day] if lift.tier == "T1"), None)
            t1_name = t1.name if t1 else ""
        top = _best_set([record], t1_name) if t1_name else None
        top_text = f"{_fmt(top.weight)}×{top.reps}" if top else "—"
        notes = record.get("workout_notes", "")
        per_exercise = record.get("notes") or {}
        extra = " ".join(f"{name}: {note}" for name, note in per_exercise.items())
        if extra:
            notes = f"{notes}; {extra}" if notes else extra
        session_lines.append(
            f"| {rec_week} | {rec_day or '—'} | {_md(record.get('date'))} | "
            f"{_md(record.get('workout'))} | {top_text} | {_md(notes) or '—'} |"
        )
    if len(session_lines) == 2:
        session_lines.append("| — | — | — | No recorded sessions in this cycle yet | — | — |")
    sessions_table = "\n".join(session_lines)

    # --- lift table ---------------------------------------------------------
    lift_lines = [
        "| Lift | TM | Best this cycle | Est. 1RM | Wk 10 5RM | Wk 11 3RM | Wk 12 1RM | vs TM |",
        "|---|---|---|---|---|---|---|---|",
    ]
    lift_facts: list[dict] = []
    for key, name, _day in _t1_lifts():
        tm = float(training_maxes.get(key, rules.DEFAULT_TRAINING_MAXES.get(key, 0.0)) or 0.0)
        best = _best_set(in_cycle, name)
        estimate = _estimated_1rm(best) if best else None
        targets = {
            week_no: round_to_loadable(
                equipment, name, rm_attempt_weight(tm, rules.T1_WEEKS[week_no].reps)
            )
            for week_no in _PROJECTION_WEEKS
        }
        ratio = (estimate / tm * 100.0) if estimate is not None and tm > 0 else None
        lift_lines.append(
            f"| {_md(name)} | {_fmt(tm)} | "
            f"{f'{_fmt(best.weight)}×{best.reps}' if best else '—'} | "
            f"{_fmt(estimate)} | {_fmt(targets[10])} | {_fmt(targets[11])} | "
            f"{_fmt(targets[12])} | {f'{ratio:.0f}%' if ratio is not None else '—'} |"
        )
        lift_facts.append({
            "key": key,
            "name": name,
            "tm": tm,
            "best": (
                {"weight": best.weight, "reps": best.reps, "date": best.date} if best else None
            ),
            "estimated_1rm": estimate,
            "targets": {str(week_no): targets[week_no] for week_no in _PROJECTION_WEEKS},
            "percent_of_tm": ratio,
        })
    lifts_table = "\n".join(lift_lines)

    # --- narrative, built from the same numbers as the tables ---------------
    if cycle == current_cycle:
        opening = (
            f"You are in cycle {cycle} of {programme_name}, at week {cycle_week} of "
            f"{_CYCLE_WEEKS} (absolute week {week}"
            + (f", {_md(label)}" if label else "")
            + ")"
        )
    else:
        opening = (
            f"Here is the summary for cycle {cycle} of {programme_name} "
            f"(absolute weeks {start_week}-{end_week})"
        )
    narrative = [
        opening + f". This cycle has {len(in_cycle)} recorded session"
        + ("s" if len(in_cycle) != 1 else "") + "."
    ]
    if unplaced:
        narrative.append(
            f"{unplaced} recent session(s) have no week number in their name, so they "
            "are not counted in these cycle tables."
        )
    with_best = [item for item in lift_facts if item["best"] is not None]
    if with_best:
        narrative.append(
            "Your heaviest T1 sets this cycle are "
            + ", ".join(
                f"{item['name']} {_fmt(item['best']['weight'])}×{item['best']['reps']}"
                for item in with_best
            )
            + "."
        )
        with_ratio = [item for item in with_best if item["percent_of_tm"] is not None]
        if with_ratio:
            narrative.append(
                "Against your training maxes, those sets estimate "
                + ", ".join(
                    f"{item['name']} {item['percent_of_tm']:.0f}% of TM"
                    for item in with_ratio
                )
                + "."
            )
    narrative.append(
        "If your training maxes hold, the programmed end-of-cycle attempts are "
        + ", ".join(
            f"{item['name']} {_fmt(item['targets']['12'])}kg at 1RM in week 12"
            for item in lift_facts
        )
        + ". The week 10 5RMs and week 11 3RMs are in the table on the way there. "
        "These are targets from the ruleset and your current maxes, not a prediction: "
        "the difficulty scores and how you respond decide what you actually lift."
    )
    notes = [
        f"{record.get('date', '')}: {record.get('workout_notes', '')}"
        for record in in_cycle
        if record.get("workout_notes")
    ]
    if notes:
        narrative.append("Notes so far: " + "; ".join(notes[:3]) + ".")

    return {
        "programme_name": programme_name,
        "cycle": cycle,
        "cycle_weeks": [start_week, end_week],
        "position": {
            "absolute_week": week,
            "cycle_week": cycle_week,
            "day": day,
            "label": label,
        },
        "facts": {
            "cycle": cycle,
            "current_cycle": current_cycle,
            "cycle_weeks": [start_week, end_week],
            "recorded_sessions": len(in_cycle),
            "unplaced_sessions": unplaced,
            "lifts": lift_facts,
        },
        "sessions_table_md": sessions_table,
        "lifts_table_md": lifts_table,
        "summary_md": f"## Sessions this cycle\n\n{sessions_table}\n\n"
                      f"## Lift targets this cycle\n\n{lifts_table}",
        "narrative": " ".join(narrative),
        "note": (
            "Present summary_md and narrative as returned. Do not recalculate weeks, "
            "weights or targets, and do not add lifts that are not in the tables."
        ),
    }
