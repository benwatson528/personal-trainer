"""Deterministic cycle summaries: tables, projections and narrative.

The numbers here come from the coded ruleset and the condensed session
records. No LLM is involved, so the tables can be presented verbatim.
"""

import pytest

from personal_trainer.equipment import load_equipment
from personal_trainer.jnt import parse_session_position, summarise_cycle
from personal_trainer.models import ProgrammePosition, WorkoutRef
from personal_trainer.strong.equipment_rules import round_to_loadable

from conftest import DATA_DIR

EQUIPMENT_PATH = DATA_DIR / "config" / "equipment.yaml"


def test_parse_session_position_handles_both_label_styles():
    assert parse_session_position("J&T 2.0 - Week 6 Day 1") == (6, 1)
    assert parse_session_position("J&T 2.0 - 4") == (None, 4)
    assert parse_session_position(None) == (None, None)


def _record(date, workout, squat_sets, notes=""):
    return {
        "date": date,
        "workout": workout,
        "sets": {"Squat (Barbell)": squat_sets},
        "notes": {"Squat (Barbell)": "brace harder"} if notes else {},
        "workout_notes": notes,
    }


def test_summarise_cycle_filters_by_absolute_cycle_and_projects_t1_loads():
    equipment = load_equipment(EQUIPMENT_PATH)
    history = [
        _record("2026-01-01", "J&T 2.0 - Week 1 Day 1", [(60, 5), (97.5, 10)], "felt good"),
        _record("2026-01-03", "J&T 2.0 - Week 2 Day 1", [(60, 5), (92.5, 8)]),
        _record("2026-01-05", "J&T 2.0 - Week 13 Day 1", [(100, 5)]),  # next cycle
        _record("2026-01-06", "J&T 2.0 - 4", [(80, 6)]),  # no week number
    ]
    latest = WorkoutRef(
        label="J&T 2.0 - Week 4 Day 2",
        programme_position=ProgrammePosition(week=4, session="day_2"),
    )

    result = summarise_cycle(
        programme_name="J&T 2.0",
        training_maxes={},
        equipment=equipment,
        latest_workout=latest,
        history_records=history,
    )

    assert result["cycle"] == 1
    assert result["cycle_weeks"] == [1, 12]
    assert result["position"]["cycle_week"] == 4
    assert result["facts"]["recorded_sessions"] == 2
    assert result["facts"]["unplaced_sessions"] == 1

    squat = result["facts"]["lifts"][0]
    assert squat["name"] == "Squat (Barbell)"
    assert squat["best"] == {"weight": 97.5, "reps": 10, "date": "2026-01-01"}
    assert squat["estimated_1rm"] == pytest.approx(130.0)
    assert squat["percent_of_tm"] == pytest.approx(100.0)
    assert squat["targets"]["12"] == pytest.approx(130.0)
    assert squat["targets"]["11"] == pytest.approx(
        round_to_loadable(equipment, "Squat (Barbell)", 130 * 30 / 33)
    )
    assert squat["targets"]["10"] < squat["targets"]["11"] < squat["targets"]["12"]

    assert "| Week | Day | Date | Workout | Top T1 set | Notes |" in result["sessions_table_md"]
    assert "Week 1" in result["sessions_table_md"]
    assert "Week 13" not in result["sessions_table_md"]
    assert "97.5×10" in result["lifts_table_md"]
    assert "week 4 of 12" in result["narrative"]
    assert "130kg at 1RM in week 12" in result["narrative"]
    assert "felt good" in result["narrative"]


def test_summarise_cycle_with_no_completed_sessions_is_honest():
    result = summarise_cycle(
        programme_name="J&T 2.0",
        training_maxes={},
        equipment=load_equipment(EQUIPMENT_PATH),
        latest_workout=None,
        history_records=[],
    )
    assert result["position"]["cycle_week"] == 1
    assert result["facts"]["recorded_sessions"] == 0
    assert "No recorded sessions in this cycle yet" in result["sessions_table_md"]
    assert "0 recorded sessions" in result["narrative"]


def test_summarise_cycle_infers_position_from_history_when_state_lags():
    records = [
        _record("2026-02-01", "J&T 2.0 - Week 2 Day 1", [(60, 5), (100, 5)]),
        _record("2026-01-01", "J&T 2.0 - Week 1 Day 1", [(60, 5), (97.5, 10)]),
    ]
    result = summarise_cycle(
        programme_name="J&T 2.0",
        training_maxes={},
        equipment=load_equipment(EQUIPMENT_PATH),
        latest_workout=None,
        history_records=records,
    )
    assert result["position"] == {
        "absolute_week": 2, "cycle_week": 2, "day": 1,
        "label": "J&T 2.0 - Week 2 Day 1",
    }
    assert "at week 2 of 12" in result["narrative"]


def test_summarise_cycle_can_review_a_past_cycle_without_claiming_it_is_current():
    records = [
        _record("2026-01-01", "J&T 2.0 - Week 1 Day 1", [(60, 5), (97.5, 10)]),
        _record("2026-03-01", "J&T 2.0 - Week 14 Day 1", [(62.5, 5), (105, 5)]),
    ]
    latest = WorkoutRef(
        label="J&T 2.0 - Week 14 Day 1",
        programme_position=ProgrammePosition(week=14, session="day_1"),
    )
    result = summarise_cycle(
        programme_name="J&T 2.0",
        training_maxes={},
        equipment=load_equipment(EQUIPMENT_PATH),
        latest_workout=latest,
        history_records=records,
        cycle=1,
    )
    assert result["cycle"] == 1
    assert result["facts"]["current_cycle"] == 2
    assert result["facts"]["recorded_sessions"] == 1
    assert "Here is the summary for cycle 1" in result["narrative"]
    assert "You are in cycle" not in result["narrative"]


def test_summarise_cycle_rejects_an_invalid_cycle():
    with pytest.raises(ValueError, match="positive integer"):
        summarise_cycle(
            programme_name="J&T 2.0",
            training_maxes={},
            equipment=load_equipment(EQUIPMENT_PATH),
            latest_workout=None,
            cycle=0,
        )
