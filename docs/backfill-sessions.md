# Backfilling missed sessions

`summarise_session` only records the newest workout in an upload. If several workouts never made it into `sessions/`, ask the assistant to import them all, or run:

```bash
# List missing sessions first (no LLM calls, no writes):
PYTHONPATH=src .venv/bin/python scripts/import_sessions.py --dry-run

# Then import them:
PYTHONPATH=src .venv/bin/python scripts/import_sessions.py
```

The importer finds each distinct `(date, workout)` block in the programme's configured `completed_workouts_folder`, sends that block's rows to the LLM to condense, and skips any exact date + workout already recorded. It is safe to re-run. It does **not** change programme position or pending prescriptions.

If your exports are not in Drive yet, point the same script at a local folder:

```bash
PYTHONPATH=src .venv/bin/python scripts/import_sessions.py \
  --csv-dir ~/Downloads/Strong --dry-run
```

Note: the live Drive registry currently points at `uploads/strong`, while the folder that actually exists is `completed/strong`. Upload new exports to the configured folder (or update the registry) so both the chatbot and this script can see them; older uploads in `completed/strong` can be imported with `--csv-dir` after downloading them.

## When to use which

- Single session where you want to give feedback: use `summarise_session`.
- Several completed workouts never imported: use `import_sessions`.

`import_sessions` only writes session records. It does not move programme position or clear pending prescriptions; if the athlete was actually training the programmed sessions, ask what week/session they reached and use `set_programme_position` afterwards.
