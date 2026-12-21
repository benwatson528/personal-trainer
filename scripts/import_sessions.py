#!/usr/bin/env python3
"""Backfill condensed session records from Strong CSV exports.

The chatbot's ``summarise_session`` tool only records the newest workout in an
upload. This script (and the ``import_sessions`` tool it shares code with) walks
every CSV export, finds each distinct (date, workout) block and condenses the
ones not already in ``sessions/``. Re-running it is safe: existing sessions are
skipped by exact date + workout name.

Sources are either the configured programme upload folder in Drive/storage
(default) or a local folder of Strong exports via ``--csv-dir``. In both cases
the condensed YAML is written through the configured storage backend.

Examples:

    # See what is missing, without spending LLM calls or writing anything:
    PYTHONPATH=src .venv/bin/python scripts/import_sessions.py --dry-run

    # Import everything from the configured upload folder:
    PYTHONPATH=src .venv/bin/python scripts/import_sessions.py

    # Import exports sitting in a local folder:
    PYTHONPATH=src .venv/bin/python scripts/import_sessions.py \\
        --csv-dir ~/Downloads/Strong --dry-run
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from personal_trainer.config import load_settings
from personal_trainer.integrations.llm import OpenRouterClient
from personal_trainer.programmes.manager import ProgrammeManager
from personal_trainer.pt.tools import ToolExecutor
from personal_trainer.state.manager import StateManager
from personal_trainer.storage.drive import GoogleDriveStorageBackend
from personal_trainer.storage.local import LocalStorageBackend
from personal_trainer.strong.generation import StrongGenerationService


def _storage(settings):
    if settings.storage.backend in ("gdrive", "drive"):
        return GoogleDriveStorageBackend(settings.storage)
    return LocalStorageBackend(settings.storage.root)


def _print_result(result: dict) -> None:
    verb = "would import" if result["dry_run"] else "imported"
    print(
        f"{result['programme_id']}: found {result['found']} workout(s), "
        f"{verb} {len(result['imported'])}, skipped {len(result['skipped'])}, "
        f"errors {len(result['errors'])}"
    )
    for item in result["imported"]:
        path = item.get("saved_path") or item.get("source") or "-"
        print(f"  + {item['date']}  {item['workout']}  [{path}]")
    for item in result["skipped"]:
        print(f"  = {item['date']}  {item['workout']}  already recorded")
    for item in result["errors"]:
        print(f"  ! {item['date']}  {item['workout']}: {item['error']}", file=sys.stderr)
    if result["errors"]:
        print("\nRe-run after fixing the errors; successful imports are not repeated.",
              file=sys.stderr)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default=None, help="config path (default: config/config.yaml)")
    parser.add_argument("--programme", default="jnt_2", help="programme id whose exports to scan")
    parser.add_argument(
        "--csv-dir", default=None,
        help="local folder of Strong CSV exports instead of the configured upload folder",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="list missing workouts without calling the LLM or writing session YAMLs",
    )
    parser.add_argument(
        "--limit", type=int, default=0,
        help="maximum number of missing workouts to import (0 = all)",
    )
    args = parser.parse_args()

    settings = load_settings(args.config)
    if not args.dry_run and not settings.llm.api_key:
        sys.exit(f"No LLM key: set {settings.llm.api_key_env} (or use --dry-run).")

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
    state = StateManager(storage, settings.folders.state)
    llm = OpenRouterClient(settings.llm)
    generation = StrongGenerationService(llm, storage, state, programmes, settings)
    tools = ToolExecutor(storage, state, programmes, generation, settings, llm)

    if args.csv_dir:
        folder = Path(args.csv_dir).expanduser()
        if not folder.is_dir():
            sys.exit(f"Not a folder: {folder}")
        files = sorted((p for p in folder.iterdir() if p.suffix.lower() == ".csv"),
                       key=lambda p: p.name, reverse=True)
        sources = [(str(p), p.read_text(encoding="utf-8-sig")) for p in files]
    else:
        programme = programmes.get(args.programme)
        if programme is None:
            sys.exit(f"Unknown programme {args.programme!r} in the configured registry.")
        upload_folder = programme.completed_workouts_folder
        if not upload_folder:
            sys.exit(f"No completed_workouts_folder configured for {args.programme}.")
        try:
            files = storage.list_files(upload_folder)
        except (FileNotFoundError, NotADirectoryError):
            files = []
        sources = [
            (path, storage.read(path))
            for path in sorted((f for f in files if f.lower().endswith(".csv")), reverse=True)
        ]

    result = tools.import_from_csv_texts(
        sources,
        programme_id=args.programme,
        dry_run=args.dry_run,
        limit=args.limit,
    )
    _print_result(result)
    if result["errors"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
