# AI Personal Trainer

A self-hosted, conversational AI personal trainer. The PT manages concurrent training programmes (J&T 2.0 for lifting), recommends what to do today, generates Strong-compatible workout CSVs, and records how each session actually went — a thin intelligent layer over files that already exist.

## What you can ask the PT

Talk to it through Open WebUI (OpenAI-compatible chat endpoint `POST /v1/chat/completions`). Anything you'd tell a human coach:

| What you say | What happens |
|---|---|
| "give me a workout", "what should I do today?" | `recommend_session` works out the next J&T 2.0 session from your programme position, scores how hard to push each movement from your recent notes, builds the exact sets/reps/weights in Python, validates every weight against your kit, and writes a Strong-compatible CSV to `generated/strong/`. Returns the saved path — an importable file, not prose. |
| "skip squats", "go easy on bench", "push deadlifts", "light day", "hard day" | Explicit requests parsed by Python before generation (score 1/2/4 per movement). Only movements programmed that day can be changed; no loads or set counts accepted. |
| "summarise my workouts", "record today's session", "finished, it was fine" | `summarise_session` condenses your newest uploaded Strong CSV into a compact session YAML in `sessions/`, keeping your feedback and per-exercise notes verbatim. Safe to repeat for the same date. |
| "import all my workouts", "I've done several I never logged" | `import_sessions` backfills every missing (date, workout) block from uploaded Strong CSVs, skipping anything already recorded. Dry-run first: `scripts/import_sessions.py --dry-run`. |
| "how is my cycle going?", "summarise my cycle", "what should I be lifting by the end of it?" | `cycle_summary` returns sessions and lift tables plus a narrative computed in Python from your recorded sessions, training maxes and the coded J&T ruleset — current cycle by default, pass a cycle number for a past one. |
| "start again from Week 1 Day 1", "restart", "reset" | `start_cycle` clears the cached pointer and pending prescription, then generates Week 1 Day 1. Session history, Training Maxes and preferences are kept. |
| "I did last week's sessions at the gym", "I finished week 6", "I've been off for a fortnight" | `set_programme_position` maps what you did onto the real week/session using the programme reference. Use `out_of_cycle=true` for off-plan training so your position does not move. |
| "validate this CSV" | `validate_strong_csv` runs structural and equipment checks against the day template's schema (every working weight must be loadable from your kit). |
| "where am I in the programme?", "what's my state?" | `read_state` shows the current programme position and pending workout. |

A workout is only generated or recorded through the post-workout conversation, and programme position advances only on confirmed sessions — history never infers where you are in the programme.

## Quick start

```bash
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/personal-trainer        # or: .venv/bin/uvicorn app.api:create_app --factory
```

The service listens on `http://localhost:8000` (`GET /health`, `POST /v1/chat/completions`, `GET /v1/models`). See [docs/quick-start.md](docs/quick-start.md) for Open WebUI setup.

## Security

The PT API has **no authentication** and binds `0.0.0.0:8000` by default. Anyone who can reach it can spend your OpenRouter key and read/write your Google Drive. Bind to `PT_HOST=127.0.0.1` and put it behind an authenticating reverse proxy (or keep it on a private Tailscale network) before exposing it.

## Documentation

Detailed docs live in `/docs/`:

- [session-lifecycle.md](docs/session-lifecycle.md) — the four-step core flow
- [design-rule.md](docs/design-rule.md) — Python owns the ruleset; the LLM only reads your notes
- [architecture.md](docs/architecture.md) — system diagram and split of responsibilities
- [quick-start.md](docs/quick-start.md) — install, Open WebUI, OpenRouter setup
- [storage-backends.md](docs/storage-backends.md) — local vs Google Drive setup
- [configuration.md](docs/configuration.md) — config files and env overrides
- [tools.md](docs/tools.md) — all fifteen tools, plus cycle summary, fresh cycle, backfill, modality, off-plan training
- [recommend-session.md](docs/recommend-session.md) — the main entry point in depth
- [cycle-summary.md](docs/cycle-summary.md) — cycle tables and narrative
- [fresh-cycle.md](docs/fresh-cycle.md) — resetting to Week 1 Day 1
- [backfill-sessions.md](docs/backfill-sessions.md) — importing missing workouts
- [off-plan-training.md](docs/off-plan-training.md) — modality, progression, set_programme_position
- [strong-generation.md](docs/strong-generation.md) — generation loop, difficulty, explicit requests, validation gates, equipment rounding, date stamping, condensed session records
- [post-workout.md](docs/post-workout.md) — reconciliation and feedback
- [tests.md](docs/tests.md) — running the pytest suite
- [repository-layout.md](docs/repository-layout.md) — file and directory map
- [deployment.md](docs/deployment.md) — deploy to an always-on VPS with Caddy HTTPS + GitHub Actions CI/CD

## Running tests

```bash
.venv/bin/python -m pytest tests/ -q
```

The suite runs entirely against committed fixtures under `tests/fixtures/` — no personal data or Google Drive access required.
