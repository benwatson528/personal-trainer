"""Deterministic Strong workout generation for J&T 2.0.

    programme state            -> next (week, day)
    recent session notes       -> LLM difficulty score per movement (1-5)
    ruleset + TMs + difficulty -> exact exercises, sets, reps, loads
    loadable weights           -> Strong CSV -> validated -> saved to Drive

The LLM does exactly one thing here: read the athlete's recent notes and score
how hard to push each movement. Exercise selection, set/rep schemes, weight
arithmetic, rounding to the athlete's own kit and serialisation are all Python,
driven by the coded J&T 2.0 ruleset in :mod:`personal_trainer.jnt`. That split
exists because the model kept getting the arithmetic and the programme rules
wrong; there is no validation-retry loop any more because nothing is left to
re-decide or repair.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import PurePosixPath

logger = logging.getLogger("personal_trainer.strong.generation")

from ..config import Settings
from ..equipment import load_equipment_from_storage
from ..integrations.llm import LLMClient
from ..jnt import active_lifts, next_session, parse_request, prescribe, render_csv, score_difficulty
from ..jnt.rules import DEFAULT_TRAINING_MAXES
from ..programmes.manager import ProgrammeManager
from ..sessions import SessionSummaries
from ..state.manager import StateManager
from ..storage.base import StorageBackend
from .equipment_rules import validate_equipment
from .schema import StrongSchema, derive_schema, schema_from_template
from .validation import validate_strong_csv


def _session_timestamp() -> str:
    """Timestamp for the generated workout, in Strong's exact Date format.

    Strong writes `YYYY-MM-DD HH:MM:SS`, so the generated rows must match.
    Local time, consistent with the timezone strings in the user's history.
    Evaluated once per generation so the rows and the validator agree even if a
    run crosses midnight.
    """
    from datetime import datetime

    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


@dataclass
class GenerationResult:
    success: bool
    csv: str | None = None
    label: str | None = None
    week: int | None = None
    day: int | None = None
    difficulty: dict[str, int] = field(default_factory=dict)
    skipped: list[str] = field(default_factory=list)
    # Directives taken from the athlete's own request, applied on top of the
    # notes-based difficulty scores. Kept separate so the coach can explain why.
    request_overrides: dict[str, int] = field(default_factory=dict)
    unmatched_requests: list[str] = field(default_factory=list)
    # (exercise, original_target_kg, rounded_kg) for any weight rounded up
    # because it wasn't loadable from the athlete's equipment.
    adjustments: list[tuple[str, float, float]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    message: str = ""


class StrongGenerationService:
    def __init__(
        self,
        llm: LLMClient,
        storage: StorageBackend,
        state_manager: StateManager,
        programme_manager: ProgrammeManager,
        settings: Settings,
    ):
        self._llm = llm
        self._storage = storage
        self._state = state_manager
        self._programmes = programme_manager
        self._settings = settings
        self._sessions = SessionSummaries(storage, settings.folders.sessions)

    # ------------------------------------------------------------------ public

    def generate(self, programme_id: str, user_request: str = "") -> GenerationResult:
        logger.info("generate: programme=%s request=%r", programme_id, user_request)
        programme = self._programmes.get(programme_id)
        if programme is None:
            return GenerationResult(success=False, errors=[f"Unknown programme: {programme_id}"])

        state = self._state.load()
        week, day = next_session(state.programmes.get(programme_id))
        lifts = active_lifts(week, day)
        if not lifts:
            return GenerationResult(
                success=False,
                errors=[f"No movements are programmed for week {week} day {day}."],
                message="Nothing to generate for that programme position.",
            )

        equipment = load_equipment_from_storage(
            self._storage, self._settings.folders.equipment_config
        )
        training_maxes = {**DEFAULT_TRAINING_MAXES, **(programme.training_maxes or {})}
        limit = self._settings.strong_generation.history_sample_sessions
        history_records = self._sessions.records(limit)

        exercise_names = [lift.name for lift in lifts]
        intents = parse_request(user_request, exercise_names)
        difficulty = score_difficulty(
            self._llm,
            programme_name=programme.name,
            week=week,
            day=day,
            exercises=exercise_names,
            history_text=self._sessions.render(limit),
        )
        # An explicit request wins over an inference from the notes: "skip
        # squats" is not something the model should be free to overrule.
        difficulty.update(intents.overrides)

        try:
            workout = prescribe(
                programme_name=programme.name,
                week=week,
                day=day,
                difficulty=difficulty,
                training_maxes=training_maxes,
                equipment=equipment,
                history=history_records,
            )
        except ValueError as exc:
            return GenerationResult(success=False, errors=[str(exc)])

        schema = self._schema(programme)
        timestamp = _session_timestamp()
        csv_content = render_csv(workout, timestamp, headers=schema.headers or None)
        errors = validate_strong_csv(csv_content, schema, expected_timestamp=timestamp)
        # Belt and braces: the engine rounds every working weight against this
        # same inventory, so a failure here is a bug — but a generated file must
        # pass the same gate a hand-supplied CSV passes before it is saved.
        errors += validate_equipment(csv_content, equipment, schema=schema)
        if errors:
            # A generated CSV failing our own schema is a bug, not user input.
            logger.error("generate: generated CSV failed validation: %s", errors)
            return GenerationResult(
                success=False, errors=errors, label=workout.label,
                week=week, day=day, difficulty=workout.difficulty,
                skipped=workout.skipped,
                request_overrides=intents.overrides,
                unmatched_requests=intents.unmatched,
                adjustments=workout.adjustments,
                message="Generation produced an invalid Strong CSV; no file was saved.",
            )

        logger.info(
            "generate: %s (%d rows, skipped=%s)", workout.label, len(workout.rows),
            workout.skipped or "none",
        )
        return GenerationResult(
            success=True,
            csv=csv_content,
            label=workout.label,
            week=week,
            day=day,
            difficulty=workout.difficulty,
            skipped=workout.skipped,
            request_overrides=intents.overrides,
            unmatched_requests=intents.unmatched,
            adjustments=workout.adjustments,
            message=self._summary_message(workout, intents),
        )

    def save(self, programme_id: str, csv_content: str, label: str, date: str) -> str:
        """Save a validated CSV to the programme's generated folder.

        Final output control: re-validates against the derived Strong schema and
        refuses to write a malformed file.
        """
        programme = self._programmes.get(programme_id)
        if programme is None or not programme.generated_folder:
            raise ValueError(f"No generated folder configured for programme {programme_id}")
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date or ""):
            raise ValueError(
                f"Refusing to save with a malformed date {date!r}: expected YYYY-MM-DD."
            )
        errors = validate_strong_csv(
            csv_content, self._schema(programme), expected_date=date
        )
        if errors:
            raise ValueError(
                "Refusing to save an invalid Strong CSV: " + "; ".join(errors)
            )
        safe_label = re.sub(r"[^A-Za-z0-9]+", "_", label).strip("_")
        path = f"{programme.generated_folder}/{safe_label}_{date}.csv"
        self._storage.write(path, csv_content)
        return path

    def target_path(self, programme_id: str, label: str, date: str) -> str:
        """Where save() would write this workout. Shared so callers can check
        for an existing file without duplicating the naming convention."""
        programme = self._programmes.get(programme_id)
        if programme is None or not programme.generated_folder:
            raise ValueError(f"No generated folder configured for programme {programme_id}")
        safe_label = re.sub(r"[^A-Za-z0-9]+", "_", label).strip("_")
        return f"{programme.generated_folder}/{safe_label}_{date}.csv"

    def schema(self, programme_id: str) -> StrongSchema:
        """The Strong schema for a programme, from its day templates."""
        programme = self._programmes.get(programme_id)
        if programme is None:
            return StrongSchema()
        return self._schema(programme)

    # ----------------------------------------------------------------- private

    def _summary_message(self, workout, intents) -> str:
        bits = []
        overridden = intents.overrides
        pushed = [
            f"{name} {score}"
            for name, score in workout.difficulty.items()
            if score != 3 and name not in overridden
        ]
        if pushed:
            bits.append("difficulty: " + ", ".join(pushed))
        if overridden:
            bits.append("you asked: " + ", ".join(
                f"{name} {score}" for name, score in overridden.items()
            ))
        if intents.unmatched:
            bits.append("not programmed today: " + ", ".join(intents.unmatched))
        if workout.skipped:
            bits.append("skipped: " + ", ".join(workout.skipped))
        if workout.adjustments:
            bits.append("rounded up for equipment: " + ", ".join(
                f"{name} {orig:g}kg→{adj:g}kg" for name, orig, adj in workout.adjustments
            ))
        suffix = f" ({'; '.join(bits)})" if bits else ""
        return f"Generated {workout.label}{suffix}."

    def _sample_history(self) -> str:
        """The athlete's condensed session records, newest first."""
        summaries = self._sessions.render(
            self._settings.strong_generation.history_sample_sessions
        )
        if not summaries.strip():
            return "(No condensed session records yet.)"
        return (
            "## Training history (condensed session records, newest first)\n"
            f"{summaries}"
        )

    def _any_template(self, programme) -> str:
        """Any one of the programme's day templates (they share one header)."""
        if not programme.templates_folder:
            return ""
        try:
            found = sorted(
                p for p in self._storage.list_files(programme.templates_folder)
                if PurePosixPath(p).name.startswith("day_") and p.endswith(".csv")
            )
        except (FileNotFoundError, NotADirectoryError):
            return ""
        return self._storage.read(found[0]) if found else ""

    def _schema(self, programme) -> StrongSchema:
        """The Strong format, taken from a day template.

        Falls back to a real exported CSV if one is present (e.g. a fresh
        upload), then to an empty schema so validation fails loudly rather than
        silently passing malformed output.
        """
        template = self._any_template(programme)
        if template:
            return schema_from_template(template)
        if programme.completed_workouts_folder:
            from ..pt.decisions import _newest_csv_in_folder

            csv_content = _newest_csv_in_folder(self._storage, programme.completed_workouts_folder)
            if csv_content:
                return derive_schema(csv_content)
        return StrongSchema()
