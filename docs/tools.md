# Tools

Fifteen, all defined in `src/personal_trainer/pt/tools.py`. The conversation loop is capped at **6** tool rounds; a normal turn needs 2–4.

| Tool | Required args | Purpose |
|---|---|---|
| `read_state` | — | current programme position and pending workout |
| `read_programme` | `programme_id` | registry entry (incl. Training Maxes) |
| `read_history` | `programme_id` | recent sessions as a markdown table |
| `cycle_summary` | — | cycle tables, progress narrative and end-of-cycle lift targets |
| `read_reference` | `programme_id` | raw programme reference document |
| `recommend_session` | `recommended_modality` | **the main entry point** |
| `generate_strong_workout` | `programme_id` | build the next workout (Python) |
| `validate_strong_csv` | `csv` | structural check on candidate text |
| `save_strong_workout` | `programme_id`, `csv`, `label`, `date` | write to `generated/strong/` |
| `reconcile_workout` | `programme_id` | post-session state update |
| `summarise_session` | `programme_id`, `date` | record a finished session, incl. `feedback` |
| `import_sessions` | — | backfill every missing workout from uploaded CSVs |
| `start_cycle` | — | reset to a fresh Week 1 Day 1 (keeps history) |
| `set_programme_position` | `programme_id` | correct a stale pointer |
| `update_state` | `programme_id` | low-level state write |

## `recommend_session` generates and saves

`recommend_session` is not just advice. It runs the generation pipeline and **writes the CSV to disk itself**, returning `saved_path`. The model does not have to remember to call a second tool, which was a real gap — it previously answered from history and never generated anything.

The payload carries `label`, `week`, `day`, `difficulty`, `request_overrides` and `skipped` so the assistant can tell you which movements it pushed, backed off or dropped — and whether that came from your notes or from something you explicitly asked for — rather than presenting a modified workout as programmed verbatim. The programme itself is never rewritten.

## `cycle_summary` answers cycle questions

Ask "how is my cycle going?" or "what should I be lifting by the end of it?" and the assistant calls `cycle_summary`. It returns:

- a **sessions table** for the cycle (absolute week, day, date, top T1 set, notes);
- a **lift table** with this cycle's best set, estimated 1RM, the programmed week 10 5RM / week 11 3RM / week 12 1RM targets, and how that estimate compares with the training max;
- a **narrative** describing progress and the end-of-cycle targets, computed from the same numbers as the tables.

Weeks 1–12 are cycle 1, 13–24 are cycle 2, and so on. The tool defaults to the current cycle; pass an optional `cycle` only when asking about a numbered past one. Nothing is estimated by the model: the narrative is built in Python from the recorded sessions, training maxes and the coded J&T ruleset, then the assistant presents it. These are programmed targets rather than promises — difficulty scores and your response decide what you actually lift.

## Starting a fresh cycle

If you explicitly ask to reset, restart or start again from Week 1 Day 1, the assistant calls `start_cycle` first, then `recommend_session`. The reset tool clears only the cached programme pointer and pending prescription, so the next generated workout is Week 1 Day 1. Session history, Training Maxes and preferences are kept — prior notes still inform difficulty scores.

This is different from finishing a cycle: normal progression already rolls from Week 12 into Week 13 (the same rules as Week 1), so no reset is needed there. `set_programme_position` is also not a reset — it records a workout as completed, so using it for Week 1 Day 1 would generate Week 1 Day 2 next.

## Backfilling missed sessions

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

## Choosing the modality

"I want to do a workout" is a **state** question, not a history question. The programme pointer in `training_state.yaml` already says which programme is active, its modality, and where it sits — that is enough, and the persona tells the model not to reach for `read_history` to decide.

That matters because raw history is a bad signal for modality: it invites planning the wrong session. `recommend_session` is a required `recommended_modality` argument, and it returns history **only** for a lifting request.

The reference and history are pulled in once a specific session is being planned — not before.

## Progression and off-plan training

If every core session in a week is done, the reference's own progression rule applies: recommend an optional session that week, or the first core session of the next week.

Training outside the PT does **not** advance programme position. After a gap, say so and the assistant calls `set_programme_position` — it returns the reference so your words ("I'm at week 3") map to a real week and session. Pass `out_of_cycle=true` to leave position untouched.
