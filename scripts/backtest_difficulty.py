#!/usr/bin/env python3
"""Replay the LLM's difficulty scoring over real session notes, for review.

The generator's only judgement call is the 1-5 difficulty score it reads from
the athlete's notes. The unit tests prove the plumbing (including the safe
fallback to score 3), but they cannot tell you whether the scores are any good.
This script prints what the model *would* have scored for each movement in the
next real session, using only the notes available at the time. It is a manual
check, not a test: eyeball the scores against what you would have chosen.

It reads the configured storage and calls the configured LLM. It never writes
to storage, state or Drive.

    PYTHONPATH=src .venv/bin/python scripts/backtest_difficulty.py --pairs 5
    PYTHONPATH=src .venv/bin/python scripts/backtest_difficulty.py --no-llm --show-notes
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from personal_trainer.config import load_settings
from personal_trainer.integrations.llm import OpenRouterClient
from personal_trainer.jnt import NEUTRAL_SCORE, active_lifts, score_difficulty
from personal_trainer.programmes.manager import ProgrammeManager
from personal_trainer.sessions import SessionSummaries
from personal_trainer.storage.drive import GoogleDriveStorageBackend
from personal_trainer.storage.local import LocalStorageBackend


def _position(workout: str) -> tuple[int, int] | None:
    """(week, day) from a session name like 'J&T 2.0 - Week 6 Day 1' or '- 4'."""
    week_match = re.search(r"week[_\s-]*(\d+)", workout, re.IGNORECASE)
    day_match = re.search(r"day[_\s-]*(\d+)", workout, re.IGNORECASE)
    if day_match is None:
        trailing = re.search(r"(?:^|\s[-–]\s*)(\d{1,2})\s*$", workout)
        if trailing is None:
            return None
        day = int(trailing.group(1))
    else:
        day = int(day_match.group(1))
    return (int(week_match.group(1)) if week_match else 1), day


def _storage(settings):
    if settings.storage.backend in ("gdrive", "drive"):
        return GoogleDriveStorageBackend(settings.storage)
    return LocalStorageBackend(settings.storage.root)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default=None, help="config path (default: config/config.yaml)")
    parser.add_argument("--programme", default="jnt_2", help="programme id to score")
    parser.add_argument("--pairs", type=int, default=5, help="most recent session pairs to replay")
    parser.add_argument("--no-llm", action="store_true", help="print exercise lists without an API call")
    parser.add_argument("--show-notes", action="store_true", help="print the notes used for each pair")
    args = parser.parse_args()

    settings = load_settings(args.config)
    if not args.no_llm and not settings.llm.api_key:
        sys.exit(
            f"No LLM key: set {settings.llm.api_key_env} (or use --no-llm)."
        )

    try:
        storage = _storage(settings)
    except Exception as exc:
        sys.exit(
            f"Could not open the configured storage: {exc}\n"
            "For Google Drive this usually means the OAuth token has expired — "
            "re-run PYTHONPATH=src .venv/bin/python scripts/gdrive_auth.py."
        )
    override = os.environ.get("PT_PROGRAMMES_CONFIG")
    programmes = (
        ProgrammeManager.from_file(override)
        if override
        else ProgrammeManager.from_storage(storage, settings.folders.programmes_config)
    )
    programme = programmes.get(args.programme)
    if programme is None:
        sys.exit(f"Unknown programme {args.programme!r} in the configured registry.")

    summaries = SessionSummaries(storage, settings.folders.sessions)
    paths = summaries.paths()
    if len(paths) < 2:
        sys.exit("Need at least two condensed session records to replay a pair.")

    pairs = max(0, min(args.pairs, len(paths) - 1))
    llm = None if args.no_llm else OpenRouterClient(settings.llm)
    print(
        f"{programme.name}: replaying {pairs} session pair(s) with "
        f"{'neutral scores (no LLM)' if llm is None else settings.llm.model}"
    )

    start = len(paths) - 1 - pairs
    for i in range(start, len(paths) - 1):
        prior_paths = paths[: i + 1]
        next_body = storage.read(paths[i + 1])
        workout = summaries.workout_name(next_body) or ""
        position = _position(workout)
        if position is None:
            print(f"\n{paths[i + 1]}: cannot read a week/day from {workout!r}; skipped")
            continue
        week, day = position
        exercises = [lift.name for lift in active_lifts(week, day)]
        if not exercises:
            continue

        history_text = "\n\n".join(storage.read(path).strip() for path in prior_paths)
        scores = (
            {exercise: NEUTRAL_SCORE for exercise in exercises}
            if llm is None
            else score_difficulty(
                llm,
                programme_name=programme.name,
                week=week,
                day=day,
                exercises=exercises,
                history_text=history_text,
            )
        )

        unusual = [
            f"{exercise}={scores.get(exercise, NEUTRAL_SCORE)}"
            for exercise in exercises
            if scores.get(exercise, NEUTRAL_SCORE) != NEUTRAL_SCORE
        ]
        print(f"\n{paths[i + 1]}  {workout}  -> Week {week} Day {day}")
        print(f"  notes from {len(prior_paths)} earlier session(s); unusual: "
              f"{', '.join(unusual) if unusual else 'none'}")
        for exercise in exercises:
            print(f"    {scores.get(exercise, NEUTRAL_SCORE)}  {exercise}")
        if args.show_notes:
            print("  --- notes used ---")
            print("\n".join("  " + line for line in history_text.splitlines()))

    print("\nScores are for manual review — the script does not grade them.")


if __name__ == "__main__":
    main()
