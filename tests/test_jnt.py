"""J&T 2.0 ruleset and engine: the deterministic half of generation.

These tests pin the arithmetic the programme reference specifies, so a future
edit to the tables cannot silently change what gets prescribed. No LLM is
involved anywhere here.
"""

import csv
from pathlib import Path

import pytest

from personal_trainer.equipment import Equipment, load_equipment
from personal_trainer.jnt import (
    DIFFICULTY_MULTIPLIER,
    active_lifts,
    estimate_mrs_weight,
    prescribe,
    render_csv,
    rm_attempt_weight,
)
from personal_trainer.strong.equipment_rules import round_to_loadable

from conftest import DATA_DIR

EQUIPMENT_PATH = DATA_DIR / "config" / "equipment.yaml"
TMS = {"squat": 130.0, "bench_press": 106.0, "romanian_deadlift": 185.0, "overhead_press": 65.0}


@pytest.fixture
def equipment() -> Equipment:
    return load_equipment(EQUIPMENT_PATH)


def build(day, week=1, difficulty=None, history=None, equipment=None, tms=None):
    return prescribe(
        programme_name="J&T 2.0",
        week=week,
        day=day,
        difficulty=difficulty or {},
        training_maxes=tms or TMS,
        equipment=equipment if equipment is not None else Equipment(),
        history=history or [],
    )


def rows_for(workout, exercise):
    return [r for r in workout.rows if r.exercise == exercise]


# --------------------------------------------------------------- formulas


def test_rm_attempt_weight_inverts_epley():
    # A 10RM at a 130kg TM is the weight whose Epley 1RM equals 130.
    assert rm_attempt_weight(130.0, 10) == pytest.approx(97.5)
    assert rm_attempt_weight(106.0, 8) == pytest.approx(106 * 30 / 38)
    # A 1RM *is* the TM; the inverted estimate does not apply.
    assert rm_attempt_weight(130.0, 1) == 130.0


def test_week_1_t1_is_the_10rm_attempt_plus_tm_drop_sets():
    workout = build(1)
    squat = rows_for(workout, "Squat (Barbell)")
    assert len(squat) == 7  # 3 warmups + RM set + 3 drop sets
    assert squat[3].reps == 10
    assert squat[3].weight == pytest.approx(97.5, abs=0.01)
    # Block 1 drop sets are a percentage of the *TM* (130 x 0.70 = 91), not of
    # the RM attempt.
    assert all(r.weight == pytest.approx(91.0, abs=0.01) for r in squat[4:])
    assert all(r.reps == 6 for r in squat[4:])
    assert squat[-1].note.endswith("optional AMRAP")


def test_week_1_t2a_is_half_the_training_max():
    workout = build(1)
    rdl = rows_for(workout, "Romanian Deadlift (Barbell)")
    working = [r for r in rdl if r.set_id != "W"]
    assert len(working) == 4
    assert all(r.reps == 10 for r in working)
    assert working[0].weight == pytest.approx(92.5, abs=0.01)  # 185 x 0.50


def test_block_2_drop_sets_are_a_percentage_of_the_rm_attempt():
    """Week 7: 6RM attempt, drops are 85% of that attempt (not of the TM)."""
    workout = build(1, week=7)
    squat = rows_for(workout, "Squat (Barbell)")
    rm = rm_attempt_weight(130.0, 6)
    assert squat[3].weight == pytest.approx(rm, abs=0.5)
    assert all(r.weight == pytest.approx(rm * 0.85, abs=0.5) for r in squat[4:])
    assert len(squat) == 9  # 3 warmups + RM + 5 drop sets


def test_rest_weeks_drop_t2a_and_mrs_but_keep_t1_and_t3():
    """Week 6 is a 1RM test: no T2a, no T2b/T2c; T3 runs on at the 10RM."""
    lifts = [lift.name for lift in active_lifts(6, 1)]
    assert lifts == ["Squat (Barbell)", "T Bar Row", "Hammer Curl (Dumbbell)"]
    workout = build(1, week=6)
    assert not rows_for(workout, "Romanian Deadlift (Barbell)")
    assert not rows_for(workout, "Chest Supported Row")
    # The 1RM attempt is the TM itself, with no drop sets.
    squat = rows_for(workout, "Squat (Barbell)")
    assert squat[-1].reps == 1
    assert squat[-1].weight == pytest.approx(130.0, abs=0.01)
    assert len(squat) == 4  # 3 warmups + the single


def test_t3_continues_at_10rm_through_the_second_block():
    workout = build(1, week=11)
    curls = rows_for(workout, "Hammer Curl (Dumbbell)")
    assert len(curls) == 3
    assert all(r.reps == 10 for r in curls)


# --------------------------------------------------------------- difficulty


def test_difficulty_multiplier_matches_the_documented_scale():
    assert DIFFICULTY_MULTIPLIER == {2: 0.50, 3: 0.90, 4: 1.00, 5: 1.05}


def test_score_5_pushes_the_working_weight_harder():
    neutral = build(2, equipment=load_equipment(EQUIPMENT_PATH))
    pushed = build(2, difficulty={"Bench Press (Barbell)": 5}, equipment=load_equipment(EQUIPMENT_PATH))
    plain = rows_for(neutral, "Bench Press (Barbell)")[3].weight
    harder = rows_for(pushed, "Bench Press (Barbell)")[3].weight
    assert harder > plain


def test_score_1_drops_the_exercise_completely():
    workout = build(1, difficulty={"Squat (Barbell)": 1})
    assert rows_for(workout, "Squat (Barbell)") == []
    assert "Squat (Barbell)" in workout.skipped
    assert workout.difficulty["Squat (Barbell)"] == 1


def test_score_2_much_lighter_halves_the_weight():
    neutral = build(3, equipment=load_equipment(EQUIPMENT_PATH))
    easier = build(3, difficulty={"Romanian Deadlift (Barbell)": 2}, equipment=load_equipment(EQUIPMENT_PATH))
    plain = rows_for(neutral, "Romanian Deadlift (Barbell)")[1].weight
    lighter = rows_for(easier, "Romanian Deadlift (Barbell)")[1].weight
    # ~50% lighter then rounded UP to loadable.
    assert lighter == pytest.approx(max(plain * 0.50, 0.01), abs=2.5)


def test_score_3_lighter_backs_off_ten_percent():
    neutral = build(3, equipment=load_equipment(EQUIPMENT_PATH))
    easier = build(3, difficulty={"Romanian Deadlift (Barbell)": 3}, equipment=load_equipment(EQUIPMENT_PATH))
    plain = rows_for(neutral, "Romanian Deadlift (Barbell)")[1].weight
    lighter = rows_for(easier, "Romanian Deadlift (Barbell)")[1].weight
    # ~10% lighter then rounded UP to loadable.
    assert lighter < plain
    assert lighter >= plain * 0.90 - 2.5


# --------------------------------------------------------------- accessories


def test_accessory_weight_is_estimated_from_history():
    """A 20x20 hammer curl at a 15RM target: heavier load, estimated 1RM held."""
    history = [{"sets": {"Hammer Curl (Dumbbell)": [(20.0, 20)]}}]
    estimated = estimate_mrs_weight(history, "Hammer Curl (Dumbbell)", 15, Equipment())
    # Epley: 20 x (30 + 20) / (30 + 15) = 22.22kg.
    assert estimated == pytest.approx(22.22, abs=0.01)


def test_accessory_with_no_history_falls_back_to_the_smallest_dumbbell(equipment):
    workout = build(1, equipment=equipment)
    curls = rows_for(workout, "Hammer Curl (Dumbbell)")
    # Smallest dumbbell pair = 2 * min(dumbbells) combined weight.
    assert curls[0].weight == 2 * min(equipment.dumbbells)


def test_accessory_uses_the_most_recent_matching_reps_without_rescaling():
    history = [{"sets": {"Pullover (Dumbbell)": [(30.0, 15)]}}]
    assert estimate_mrs_weight(history, "Pullover (Dumbbell)", 15, Equipment()) == 30.0


# --------------------------------------------------------------- rounding


def test_barbell_weights_round_to_loadable_plates(equipment):
    # 97.5 = 20kg bar + 25 + 25 + 15 + 10 + 2.5.
    assert round_to_loadable(equipment, "Squat (Barbell)", 97.4) == pytest.approx(97.5)
    # Rounds UP: 97.6 isn't buildable, next buildable above it is 98.5kg.
    assert round_to_loadable(equipment, "Squat (Barbell)", 97.6) == pytest.approx(98.5)


def test_dumbbell_weights_snap_to_an_owned_dumbbell(equipment):
    # Target is combined weight of both dumbbells. Round UP to nearest
    # buildable pair (per-side target / 2, then double back).
    assert round_to_loadable(equipment, "Hammer Curl (Dumbbell)", 23.0) == pytest.approx(30.0)
    assert round_to_loadable(equipment, "Hammer Curl (Dumbbell)", 24.0) == pytest.approx(30.0)


def test_every_generated_weight_is_loadable(equipment):
    from personal_trainer.strong.equipment_rules import implement_of

    workout = build(1, equipment=equipment)
    for row in workout.rows:
        kind = implement_of(row.exercise)
        if kind == "Dumbbell":
            # Recorded weight is combined (both dumbbells); per-side must be owned.
            assert row.weight / 2.0 in equipment.dumbbells, row
        # Barbell work must be an exact multiple the plate set can build; the
        # rounder only returns loadable values, so re-rounding is a no-op.
        if kind == "Barbell":
            assert round_to_loadable(equipment, row.exercise, row.weight) == pytest.approx(row.weight)


# --------------------------------------------------------------- rendering


def test_render_csv_emits_the_strong_header_and_15_columns():
    import csv as _csv

    workout = build(1)
    text = render_csv(workout, "2026-01-01 10:00:00")
    rows = list(_csv.reader(text.splitlines()))
    assert rows[0][0] == "Date"
    assert rows[0][6] == "Set"
    assert rows[0][7] == "Weight (kg)"
    assert all(len(r) == 15 for r in rows)
    assert rows[1][12] == "60"  # warmup rest


def test_render_csv_uses_the_template_column_order(strong_service):
    schema = strong_service.schema("jnt_2")
    text = render_csv(build(1), "2026-01-01 10:00:00", headers=schema.headers)
    assert text.splitlines()[0] == ",".join(schema.headers)


def test_short_note_strips_request_meta_phrasings():
    from personal_trainer.jnt.difficulty import _short_note

    note = _short_note("Backed off about 10% at the athlete's request because their knees have been acting up.")
    assert "per request" not in note and "at the athlete's request" not in note
    assert note.startswith("Backed off about 10%")
    assert _short_note("10% easier per request, knees acting up") == "10% easier knees acting up"
    assert _short_note("5% harder than programmed") == "5% harder than programmed"
    assert len(_short_note("x" * 200)) <= 61  # hard cap + ellipsis


def test_render_csv_leaves_exercise_notes_empty_when_programmed_as_written():
    workout = build(1)
    text = render_csv(workout, "2026-01-01 10:00:00")
    rows = list(csv.DictReader(text.splitlines()))
    assert all(r["Exercise Notes"] == "" for r in rows)


def test_render_csv_puts_the_human_adjustment_note_per_exercise():
    workout = build(1, difficulty={"Squat (Barbell)": 3})
    workout.notes["Squat (Barbell)"] = "10% lighter due to a recent leg injury"
    text = render_csv(workout, "2026-01-01 10:00:00")
    rows = list(csv.DictReader(text.splitlines()))
    squat_notes = {r["Exercise Notes"] for r in rows if r["Exercise"] == "Squat (Barbell)"}
    assert squat_notes == {"10% lighter due to a recent leg injury"}, squat_notes
    # Other movements stay clean.
    assert all(
        r["Exercise Notes"] == ""
        for r in rows
        if r["Exercise"] != "Squat (Barbell)"
    )


# --------------------------------------------------------------- requests

# The LLM now figures out explicit intent; these stub its response to test how
# generation consumes scores/requested/unmatched (see test_strong_generation.py
# for the end-to-end path through the LLM).
import json

from personal_trainer.integrations.llm import StubLLMClient
from personal_trainer.jnt import score_difficulty

DAY_1 = [lift.name for lift in active_lifts(1, 1)]
DAY_2 = [lift.name for lift in active_lifts(1, 2)]


def _llm(scores: dict, requested: dict | None = None, unmatched: list | None = None) -> StubLLMClient:
    payload = {"scores": scores}
    if requested is not None:
        payload["requested"] = requested
    if unmatched is not None:
        payload["unmatched"] = unmatched
    return StubLLMClient([__import__("personal_trainer.integrations.llm", fromlist=["LLMResponse"]).LLMResponse(content=json.dumps(payload))])


def test_request_directives_map_onto_the_difficulty_scale():
    exercises = list(dict.fromkeys(DAY_1 + DAY_2))
    # The LLM returns final scores plus the explicit overrides and unmatched.
    llm = _llm(
        scores={"Squat (Barbell)": 3, "Bench Press (Barbell)": 5},
        requested={"Squat (Barbell)": 3, "Bench Press (Barbell)": 5},
    )
    plan = score_difficulty(
        llm, programme_name="J&T 2.0", week=1, day=1,
        exercises=exercises, history_text="notes", user_request="go easy on squats, push bench",
    )
    assert plan.scores["Squat (Barbell)"] == 3
    assert plan.scores["Bench Press (Barbell)"] == 5
    assert plan.requested == {"Squat (Barbell)": 3, "Bench Press (Barbell)": 5}


def test_request_skip_removes_a_movement():
    llm = _llm(
        scores={"Romanian Deadlift (Barbell)": 1},
        requested={"Romanian Deadlift (Barbell)": 1},
    )
    plan = score_difficulty(
        llm, programme_name="J&T 2.0", week=1, day=1,
        exercises=DAY_1, history_text="notes", user_request="skip deadlifts",
    )
    assert plan.scores["Romanian Deadlift (Barbell)"] == 1
    assert plan.requested == {"Romanian Deadlift (Barbell)": 1}


def test_request_light_day_applies_to_every_programmed_lift():
    scores = {name: 3 for name in DAY_1}
    requested = dict(scores)
    llm = _llm(scores=scores, requested=requested)
    plan = score_difficulty(
        llm, programme_name="J&T 2.0", week=1, day=1,
        exercises=DAY_1, history_text="notes", user_request="light day please",
    )
    assert plan.scores == scores
    assert plan.requested == requested


def test_request_much_lighter_applies_to_every_programmed_lift():
    scores = {name: 2 for name in DAY_1}
    requested = dict(scores)
    llm = _llm(scores=scores, requested=requested)
    plan = score_difficulty(
        llm, programme_name="J&T 2.0", week=1, day=1,
        exercises=DAY_1, history_text="notes", user_request="go much lighter",
    )
    assert plan.scores == scores
    assert plan.requested == requested


def test_request_hard_day_pushes_every_programmed_lift():
    scores = {name: 5 for name in DAY_1}
    requested = dict(scores)
    llm = _llm(scores=scores, requested=requested)
    plan = score_difficulty(
        llm, programme_name="J&T 2.0", week=1, day=1,
        exercises=DAY_1, history_text="notes", user_request="hard day",
    )
    assert plan.scores == scores
    assert plan.requested == requested


def test_request_never_takes_a_load_or_set_count():
    # A load/set-count instruction is not a difficulty change: LLM returns neutral.
    scores = {name: 4 for name in DAY_1}
    llm = _llm(scores=scores)
    plan = score_difficulty(
        llm, programme_name="J&T 2.0", week=1, day=1,
        exercises=DAY_1, history_text="notes", user_request="make squats 102.5kg for 5 sets",
    )
    assert plan.requested == {}
    assert all(v == 4 for v in plan.scores.values())


def test_request_only_affects_lifts_programmed_that_day():
    llm = _llm(
        scores={"Bench Press - Close Grip (Barbell)": 5},
        requested={"Bench Press - Close Grip (Barbell)": 5},
        unmatched=["deadlifts"],
    )
    plan = score_difficulty(
        llm, programme_name="J&T 2.0", week=1, day=2,
        exercises=DAY_2, history_text="notes", user_request="skip deadlifts and push close grip bench",
    )
    assert plan.unmatched == ["deadlifts"]
    assert plan.requested == {"Bench Press - Close Grip (Barbell)": 5}


def test_request_can_override_an_llm_score_in_a_workout():
    neutral = build(1)
    pushed = build(1, difficulty={"Squat (Barbell)": 5})
    requested = build(1, difficulty={"Squat (Barbell)": 1})
    assert rows_for(pushed, "Squat (Barbell)")[3].weight > rows_for(neutral, "Squat (Barbell)")[3].weight
    assert rows_for(requested, "Squat (Barbell)") == []


def test_unsure_defaults_to_neutral():
    # A request with no clear difficulty signal, and no note signal -> 4.
    exercises = DAY_1
    llm = _llm(scores={name: 4 for name in exercises})
    plan = score_difficulty(
        llm, programme_name="J&T 2.0", week=1, day=1,
        exercises=exercises, history_text="felt fine", user_request="what should I do",
    )
    assert plan.requested == {}
    assert all(v == 4 for v in plan.scores.values())


def test_notes_can_deduce_a_back_off_to_three():
    # Notes suggest tiredness -> score 3, not an explicit request.
    exercises = DAY_1
    scores = {name: 3 for name in exercises}
    llm = _llm(scores=scores)
    plan = score_difficulty(
        llm, programme_name="J&T 2.0", week=1, day=1,
        exercises=exercises, history_text="very tired, legs heavy", user_request="",
    )
    assert plan.requested == {}
    assert all(v == 3 for v in plan.scores.values())
