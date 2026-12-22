"""Strong generation service: deterministic Python build + LLM difficulty score.

The generator itself is Python (see tests/test_jnt.py for the ruleset and engine
unit tests). These tests cover the service orchestration: work out the next
programme position, ask the LLM *only* for a per-exercise difficulty score, build
and validate the Strong CSV, and save it. The LLM never writes the CSV.
"""

import csv
import json

import pytest

from personal_trainer.strong.generation import StrongGenerationService
from personal_trainer.strong.validation import validate_strong_csv

from conftest import DATA_DIR, SESSION_DATE, SESSION_TIMESTAMP, make_llm_response

HEADER = (
    "Date,Timezone,Workout,Workout Duration (s),Group,Exercise,Set,"
    "Weight (kg),Reps,RPE,Distance (m),Duration (s),Rest Timer (s),"
    "Workout Notes,Exercise Notes"
)

# A hand-built valid Strong CSV for the validate/save tools. Stamped with the
# pinned session timestamp so save()'s date check passes.
VALID_CSV = (
    HEADER
    + "\n"
    + f"{SESSION_TIMESTAMP},,J&T 2.0 - Week 1 Day 1,1,,Squat (Barbell),1,97.5,10,,,,180,,RM set\n"
)
BROKEN_CSV = (
    HEADER
    + "\n"
    + f"{SESSION_TIMESTAMP},,J&T 2.0 - Week 1 Day 1,1,,Squat (Barbell),1,97.5kg,10,,,,180,,RM set\n"
)


def scores(mapping: dict, requested: dict | None = None, unmatched: list | None = None,
           notes: dict | None = None) -> object:
    payload = {"scores": mapping}
    if requested is not None:
        payload["requested"] = requested
    if unmatched is not None:
        payload["unmatched"] = unmatched
    if notes is not None:
        payload["notes"] = notes
    return make_llm_response(json.dumps(payload))


def _note_a_session(storage, body="Squat (Barbell): ['97.5x10']\n"):
    from personal_trainer.sessions import SessionSummaries

    SessionSummaries(storage, "sessions").save("2026-06-23", "J&T 2.0 - 4", body)


# ------------------------------------------------------------------ generate


def test_generate_produces_a_valid_csv_without_history(strong_service, stub_llm):
    """No notes means nothing for the LLM to read, so it is never called."""
    result = strong_service.generate("jnt_2")
    assert result.success, result.errors
    assert result.label == "J&T 2.0 - Week 1 Day 1"
    assert (result.week, result.day) == (1, 1)
    assert result.csv is not None
    assert validate_strong_csv(result.csv, strong_service.schema("jnt_2")) == []
    # Programmed verbatim: every movement scored 4 (neutral).
    assert set(result.difficulty.values()) == {4}
    assert stub_llm.calls == []


def test_difficulty_scores_come_from_the_notes(strong_service, storage, stub_llm):
    _note_a_session(
        storage,
        "workout_notes: felt strong\nSquat (Barbell): ['60x5', '97.5x10']\n",
    )
    stub_llm.responses = [scores({"Squat (Barbell)": 5}, requested={"Squat (Barbell)": 5})]
    result = strong_service.generate("jnt_2")
    assert result.success, result.errors
    # The LLM may ask to push harder (explicit request), and it is surfaced.
    assert result.difficulty["Squat (Barbell)"] == 5
    assert result.request_overrides == {"Squat (Barbell)": 5}
    # The prompt the model saw carried the athlete's note.
    prompt = stub_llm.calls[0]["messages"][-1]["content"]
    assert "felt strong" in prompt
    # And the top set was pushed harder than the unmodified 97.5kg.
    assert "102.5" in result.csv


def test_score_one_skips_the_movement(strong_service, storage, stub_llm):
    _note_a_session(storage)
    stub_llm.responses = [scores(
        {"Squat (Barbell)": 1},
        requested={"Squat (Barbell)": 1},
    )]
    result = strong_service.generate("jnt_2", user_request="skip squats")
    assert result.success, result.errors
    assert "Squat (Barbell)" in result.skipped
    assert "Squat (Barbell)" not in result.csv
    # Skip is an explicit override the LLM surfaced in the requested map.
    assert result.difficulty["Squat (Barbell)"] == 1
    assert result.request_overrides == {"Squat (Barbell)": 1}


def test_exercise_notes_carry_the_human_adjustment_reason(strong_service, storage, stub_llm):
    _note_a_session(storage, "Squat (Barbell): ['97.5x10']\nnotes: {Squat (Barbell): 'legs felt rough after a leg injury'}\n")
    stub_llm.responses = [scores(
        {"Squat (Barbell)": 3},
        notes={"Squat (Barbell)": "10% lighter due to a recent leg injury"},
    )]
    result = strong_service.generate("jnt_2")
    assert result.success, result.errors
    rows = list(csv.DictReader(result.csv.splitlines()))
    squat_notes = {r["Exercise Notes"] for r in rows if r["Exercise"] == "Squat (Barbell)"}
    assert squat_notes == {"10% lighter due to a recent leg injury"}
    assert all(r["Exercise Notes"] == "" for r in rows if r["Exercise"] != "Squat (Barbell)")


def test_unparseable_difficulty_defaults_to_neutral(strong_service, storage, stub_llm):
    _note_a_session(storage)
    stub_llm.responses = [make_llm_response("this is not JSON at all")]
    result = strong_service.generate("jnt_2")
    assert result.success, result.errors
    assert set(result.difficulty.values()) == {4}


def test_request_overrides_win_over_the_notes(strong_service, storage, stub_llm):
    _note_a_session(storage)
    stub_llm.responses = [scores(
        {"Squat (Barbell)": 1},
        requested={"Squat (Barbell)": 1},
    )]
    result = strong_service.generate("jnt_2", "skip squats")
    assert result.success, result.errors
    assert result.difficulty["Squat (Barbell)"] == 1
    assert result.request_overrides == {"Squat (Barbell)": 1}
    assert "Squat (Barbell)" in result.skipped
    assert "you asked" in result.message


def test_generated_csv_passes_the_equipment_gate(strong_service):
    from personal_trainer.equipment import load_equipment
    from personal_trainer.strong.equipment_rules import validate_equipment

    equipment = load_equipment(DATA_DIR / "config" / "equipment.yaml")
    result = strong_service.generate("jnt_2")
    assert result.success, result.errors
    assert validate_equipment(
        result.csv, equipment, schema=strong_service.schema("jnt_2")
    ) == []


def test_generate_refuses_a_csv_the_equipment_gate_rejects(strong_service, monkeypatch):
    monkeypatch.setattr(
        "personal_trainer.strong.generation.validate_equipment",
        lambda *args, **kwargs: ["Squat (Barbell): unloadable"],
    )
    result = strong_service.generate("jnt_2")
    assert not result.success
    assert result.errors == ["Squat (Barbell): unloadable"]


def test_generate_dispatches_to_the_coded_ruleset(strong_service):
    """Week 1 day 1 is a known shape: squat to a 10RM plus three drop sets."""
    result = strong_service.generate("jnt_2")
    assert result.success
    rows = [line for line in result.csv.splitlines() if "Squat (Barbell)" in line]
    # 3 warmups + RM set + 3 drop sets.
    assert len(rows) == 7
    assert "97.5" in result.csv  # 130kg TM x 30 / (30 + 10)


# ------------------------------------------------------------------ saving


def test_save_only_valid_csv(strong_service, storage):
    path = strong_service.save("jnt_2", VALID_CSV, "J&T 2.0 - 1", SESSION_DATE)
    assert path == f"generated/strong/J_T_2_0_1_{SESSION_DATE}.csv"
    assert storage.exists(path)


def test_save_rejects_invalid_csv(strong_service, storage):
    with pytest.raises(Exception):
        strong_service.save("jnt_2", BROKEN_CSV, "J&T 2.0 - 1", "2026-09-27")
    assert not storage.list_files("generated/strong")


def test_save_rejects_a_date_that_disagrees_with_the_csv(strong_service):
    result = strong_service.generate("jnt_2")
    with pytest.raises(ValueError, match="must match"):
        strong_service.save("jnt_2", result.csv, "J&T 2.0 - Week 1 Day 1", "2026-01-01")


# ------------------------------------------------------------------ position


def _jnt_state(**kwargs):
    from personal_trainer.models import ProgrammeState, TrainingState

    defaults = {"modality": "lifting"}
    defaults.update(kwargs)
    return TrainingState(programmes={"jnt_2": ProgrammeState(**defaults)})


def test_next_session_prefers_a_pending_workout(strong_service):
    from personal_trainer.models import WorkoutRef
    from personal_trainer.jnt import next_session

    state = _jnt_state(
        pending_workout=WorkoutRef(
            label="J&T 2.0 - Week 1 Day 3",
            programme_position={"week": 1, "session": "day_3"},
        ),
        latest_confirmed_workout=WorkoutRef(programme_position={"week": 1, "session": "day_1"}),
    )
    assert next_session(state.programmes["jnt_2"]) == (1, 3)


def test_next_session_follows_the_last_confirmed(strong_service):
    from personal_trainer.models import WorkoutRef
    from personal_trainer.jnt import next_session

    state = _jnt_state(
        latest_confirmed_workout=WorkoutRef(programme_position={"week": 2, "session": "day_3"})
    )
    assert next_session(state.programmes["jnt_2"]) == (2, 4)


def test_next_session_wraps_day_4_into_the_next_week(strong_service):
    from personal_trainer.models import WorkoutRef
    from personal_trainer.jnt import next_session

    state = _jnt_state(
        latest_confirmed_workout=WorkoutRef(programme_position={"week": 2, "session": "day_4"})
    )
    assert next_session(state.programmes["jnt_2"]) == (3, 1)


def test_next_session_new_programme_starts_at_week_1_day_1(strong_service):
    from personal_trainer.jnt import next_session

    assert next_session(_jnt_state().programmes["jnt_2"]) == (1, 1)


# ------------------------------------------------------------ reference guards


def test_reference_defines_the_rm_attempt_weight():
    """The J&T reference must state what an RM attempt weighs."""
    from pathlib import Path

    reference = (
        Path(__file__).resolve().parent
        / "fixtures" / "data" / "programmes" / "J&T 2.0" / "reference.md"
    ).read_text(encoding="utf-8")

    assert "RM attempt weight = TM x 30 / (30 + reps)" in reference
    assert "97.5kg" in reference
    assert '### What "TM" means' in reference
    assert "estimated one-rep max" in reference
    assert "**% of TM**" in reference
    assert "**% of RM**" in reference
    assert "for a 1RM (the max IS the TM)" in reference


def test_day_plans_match_the_day_templates(storage):
    """The engine's exercise names/order must equal the Strong day templates.

    The templates are the source of truth for the exact Strong exercise names;
    the coded ruleset is what actually generates them. Drift between the two
    would silently produce workouts Strong cannot match to history.
    """
    import csv as _csv
    from personal_trainer.jnt import rules

    for day in range(1, 5):
        text = storage.read(f"programmes/J&T 2.0/templates/day_{day}.csv")
        rows = list(_csv.reader(text.splitlines()[1:]))
        seen = []
        for values in rows:
            name = values[5]
            if name not in seen:
                seen.append(name)
        assert seen == [lift.name for lift in rules.DAY_PLANS[day]], day


def test_day_templates_are_compliant_fill_in_skeletons(storage):
    """Templates are pure Strong-CSV skeletons: fixed exercises/sets, NO weights."""
    import csv as _csv

    for day in range(1, 5):
        text = storage.read(f"programmes/J&T 2.0/templates/day_{day}.csv")
        lines = text.splitlines()
        assert lines[0].startswith("Date,"), f"day {day}: not pure CSV"
        rows = list(_csv.reader(lines[1:]))
        assert len(rows) == 24, f"day {day} expected 24 fixed rows"
        exercises = []
        for vals in rows:
            assert len(vals) == 15, vals
            assert vals[7] == "", f"day {day}: template contains a weight"
            assert vals[8] == "", f"day {day}: template contains reps"
            assert vals[2] == f"J&T 2.0 - Week {{x}} Day {day}", (
                f"day {day}: Workout not a week-only fill-in template"
            )
            if vals[6] == "W":
                assert vals[12] == "60", f"day {day}: warmup rest is not 60s"
            exercises.append(vals[5])
        assert exercises[0] == exercises[1] == exercises[2]
        assert "W" in [r[6] for r in rows[:7]]
        assert exercises[7] == exercises[8]
        assert len({exercises[i] for i in range(12, 24)}) == 4
