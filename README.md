# AI Personal Trainer

A self-hosted, conversational AI personal trainer. The PT manages concurrent
training programmes (J&T 2.0 for lifting, Beginner Pete Plan for rowing),
recommends what to do today, generates Strong-compatible workout CSVs, and
records how each session actually went — a thin intelligent layer over files
that already exist.

## The session lifecycle (the core flow)

This is what the app does. Everything else in this document exists to support
these four steps.

**1. The athlete asks to train.** "I want to lift today", "what should I do
today?", or anything similar.

**2. The PT works out the next session from state, not from history.** It reads
`training_state.yaml` — the `latest_confirmed_workout.programme_position` and
the pending workout — and the programme's `reference.md`. That position is the
only thing that says where in the programme the athlete is. It picks the next
session (the pending session if there is one, otherwise the one after the last
confirmed session, wrapping week to week). History is **never** used to infer
position.

**3. The PT builds the workout deterministically.** For a lifting day, Python
reads the programme's coded ruleset (the J&T 2.0 tables in
`src/personal_trainer/jnt/`), the programme position, your Training Maxes
(`programmes.yaml`) and your equipment inventory, and builds the exact sets,
reps and loadable weights — no model arithmetic. The LLM's only job is to read
your recent session notes and score how hard to push each exercise (back off,
as programmed, or push harder). Python applies that score, then writes a
Strong-compliant CSV to Google Drive, ready to import into Strong.

**4. After training, the PT records the session.** The athlete imports the
completed Strong CSV into Google Drive and talks to the PT. The PT asks how the
session went and whether there is anything to note (some notes will already be
in the CSV). It reads the completed CSV and condenses it into a session YAML in
`sessions/`, including the athlete's own words as notes. Those session YAMLs are
the lifting history the next plan reads — and the notes the difficulty step reads
next time.

Rowing follows the same lifecycle but is simpler: there is no template and no
generated CSV, so steps 3 and 4 are advice and recording only.

Feedback lives **only** in the session YAML. It cannot be recorded outside a
post-workout conversation, and that is deliberate: a note is always tied to the
workout it is about.

## Design rule

**Python owns the programme ruleset. The LLM only reads the athlete's notes.**

The programme is encoded in Python (`src/personal_trainer/jnt/rules.py`): which
lift is in which tier on which day, the per-week RM and percentage tables,
warmup structure and rest periods. The generator applies them and rounds every
weight to loadable — there is no week-3-day-2 ambiguity for a model to resolve.

The LLM does exactly one job in generation: it reads the athlete's recent session
notes and returns a difficulty score per movement (1 skip, 2 back off, 3 as
programmed, 4 push, 5 push harder). It does no arithmetic and never writes the
CSV. That split exists because the model kept getting the arithmetic and the
programme rules wrong, while it is good at judging "the notes say my shoulder
was sore".

History is used to set accessory loads (via an Epley estimate from what you
actually lifted) and, through the notes, to set difficulty. It is never used to
infer where you are in the programme. Position lives in one place
(`latest_confirmed_workout.programme_position`) and moves only when you confirm
a session.

**The app export is never parsed in Python.** The training app is yours to
change, and a parser written against its columns today breaks silently the day
you switch. So rows leave the export verbatim as text, and the LLM reads them.
Only two schemas are derived in Python — the Strong CSV column list, which we
must emit ourselves (from the day templates we ship), and the session records we
wrote ourselves. Neither comes from ad hoc parsing of the app export.

## Architecture

```
Open WebUI  ──►  FastAPI PT service  ──►  Google Drive (or local backend)
                     │                     ├── programme references
                     ├── OpenRouter LLM    ├── day templates (Strong CSV)
                     └── tool-calling loop ├── session records (YAML)
                                           ├── Concept2 history (CSV)
                                           └── state (training_state.yaml)
```

- **Python** locates files, manages state, encodes the programme ruleset, rounds
  every weight to what you can load, validates output and controls all file
  writes. The **LLM** reads your notes to score how hard to push, understands
  Strong/Concept2 formats, and handles programme semantics in conversation.
- No universal workout schema: Strong and Concept2 stay in their native
  formats. For Strong, the day templates are the format reference for generated
  files, and the condensed session records are the history.
- No database, no Airflow, no n8n. The post-workout conversation is the
  completion trigger.

## Quick start

```bash
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/personal-trainer        # or: .venv/bin/uvicorn app.api:create_app --factory
```

The service listens on `http://localhost:8000` and exposes an OpenAI-compatible
endpoint:

```
POST /v1/chat/completions
GET  /v1/models
GET  /health
```

`src/` is on the path via the editable install, so `app.api` resolves without
setting `PYTHONPATH`. For an unmanaged run:

```bash
PYTHONPATH=src .venv/bin/uvicorn "app.api:create_app" --factory --port 8000
```

Logs go to stdout and to `pt.log`, including per-call token usage and cost.

### Exposure and authentication

The service has **no authentication** and, by default, binds `0.0.0.0:8000`.
Anyone who can reach the port can spend your `OPENROUTER_API_KEY` and, through
the tool loop, read and write your entire Google Drive (the OAuth token carries
full Drive scope). Bind it to localhost with `PT_HOST=127.0.0.1` when nothing
else needs to reach it, and put it behind an authenticating reverse proxy before
exposing it on a network. The default stays open because the bundled
`start-services.sh` runs Open WebUI in Docker, which reaches the host over the
Docker bridge.

### Open WebUI

Start the stack with `./start-services.sh` (Docker Desktop must be running). It
starts the `open-webui` container on port 3000 and the PT API on port 8000.

In Open WebUI, add an OpenAI-compatible API connection with model
`personal-trainer`. Because Open WebUI itself runs in Docker, the URL is:

```
http://host.docker.internal:8000/v1
```

Use `http://localhost:8000/v1` instead only if your Open WebUI container is
configured to share the host network. Check with `curl http://localhost:8000/health`.

### OpenRouter

```bash
export OPENROUTER_API_KEY=sk-or-...
```

The model is configurable via `config/config.yaml` (`llm.model`) — currently
`anthropic/claude-haiku-4.5`. `price_in`/`price_out` are used only to log cost,
never to route.

### Storage backends

`config/config.yaml` selects the backend:

- `local`: filesystem under `data/`, mirroring the Drive folder structure. Only
  for local development and the one-off seeding step below; the committed repo
  ships no `data/` (it is gitignored), so nothing here is public.
- `drive`: Google Drive, authenticated as your own account. Set
  `storage.root_folder_id` and either `storage.oauth_token_file`
  (recommended) or `storage.credentials_file`.

Set up Drive once:

1. Create an OAuth client (Desktop app) in the Google Cloud Console and
   download its JSON — exact steps are in the `scripts/gdrive_auth.py`
   docstring. Never commit the JSON.
2. Run the one-time login to write a token:
   ```bash
   PYTHONPATH=src .venv/bin/python scripts/gdrive_auth.py \
     --client-secrets config/gdrive_client_secret.json \
     --token config/gdrive_token.json
   ```
3. In Drive, create a folder named `Personal Trainer` and copy its ID from
   the address bar (`.../folders/<FOLDER_ID>`) into `storage.root_folder_id`.
4. Confirm `storage.backend: drive` and point `storage.oauth_token_file` at
   the token file. (The `root_folder_id` committed in `config/config.yaml` is
   the maintainer's — replace it with your own from step 3.)
5. If you have an existing local `data/` mirror to upload, seed Drive from it
   (idempotent — safe to re-run). A fresh clone has no local `data/`: the live
   files already live in Drive, and the test suite uses `tests/fixtures/`.
   ```bash
   PYTHONPATH=src .venv/bin/python scripts/gdrive_migrate.py
   ```
6. Restart the server.

Why OAuth rather than a service account? Service accounts have **no Drive
storage quota and cannot own files**, so they only work on Workspace shared
drives. On a personal Gmail (read: your Drive) uploads fail with
`storageQuotaExceeded` — noted in Google's own Drive API docs. Running OAuth
as yourself means files are yours and count against your normal quota.

## Configuration

| File | Purpose |
|---|---|
| `config/config.yaml` | storage, LLM, generation and folder settings |
| `config/programmes.yaml` | programme registry — reference document per programme |
| `config/equipment.yaml` | **the kit you own** — bars, plates, dumbbells |

Environment overrides: `PT_CONFIG`, `PT_PROGRAMMES_CONFIG`,
`PT_EQUIPMENT_CONFIG`.

`config/equipment.yaml` is the one to get right. It is not advisory — Python
rounds every prescribed weight to something buildable from it, and a missing or
malformed file means **no equipment awareness at all**, so weights that are not
loadable can reach Strong. See [Equipment rounding](#equipment-rounding).

## Tools

Fifteen, all defined in `src/personal_trainer/pt/tools.py`. The conversation
loop is capped at **6** tool rounds; a normal turn needs 2–4.

| Tool | Required args | Purpose |
|---|---|---|
| `read_state` | — | current programme position and pending workout |
| `read_programme` | `programme_id` | registry entry (incl. Training Maxes) |
| `read_history` | `programme_id` | recent sessions as a markdown table |
| `cycle_summary` | — | cycle tables, progress narrative and end-of-cycle lift targets |
| `read_reference` | `programme_id` | raw programme reference document |
| `recommend_session` | `recommended_modality` | **the main entry point** (below) |
| `generate_strong_workout` | `programme_id` | build the next workout (Python) |
| `validate_strong_csv` | `csv` | structural check on candidate text |
| `save_strong_workout` | `programme_id`, `csv`, `label`, `date` | write to `generated/strong/` |
| `reconcile_workout` | `programme_id` | post-session state update |
| `summarise_session` | `programme_id`, `date` | record a finished session, incl. `feedback` (below) |
| `import_sessions` | — | backfill every missing workout from uploaded CSVs (below) |
| `start_cycle` | — | reset to a fresh Week 1 Day 1 (keeps history) |
| `set_programme_position` | `programme_id` | correct a stale pointer |
| `update_state` | `programme_id` | low-level state write |

### `recommend_session` generates and saves

`recommend_session` is not just advice. It runs the generation pipeline and
**writes the CSV to disk itself**, returning `saved_path`. The model does not
have to remember to call a second tool, which was a real gap — it previously
answered from history and never generated anything.

The payload carries `label`, `week`, `day`, `difficulty`, `request_overrides`
and `skipped` so the assistant can tell you which movements it pushed, backed
off or dropped — and whether that came from your notes or from something you
explicitly asked for — rather than presenting a modified workout as programmed
verbatim. The programme itself is never rewritten.

### `cycle_summary` answers cycle questions

Ask "how is my cycle going?" or "what should I be lifting by the end of it?"
and the assistant calls `cycle_summary`. It returns:

- a **sessions table** for the cycle (absolute week, day, date, top T1 set, notes);
- a **lift table** with this cycle's best set, estimated 1RM, the programmed
  week 10 5RM / week 11 3RM / week 12 1RM targets, and how that estimate compares
  with the training max;
- a **narrative** describing progress and the end-of-cycle targets, computed
  from the same numbers as the tables.

Weeks 1–12 are cycle 1, 13–24 are cycle 2, and so on. The tool defaults to the
current cycle; pass an optional `cycle` only when asking about a numbered past
one. Nothing is estimated by the model: the narrative is built in Python from
the recorded sessions, training maxes and the coded J&T ruleset, then the
assistant presents it. These are programmed targets rather than promises —
difficulty scores and your response decide what you actually lift.

### Starting a fresh cycle

If you explicitly ask to reset, restart or start again from Week 1 Day 1, the
assistant calls `start_cycle` first, then `recommend_session`. The reset tool
clears only the cached programme pointer and pending prescription, so the next
generated workout is Week 1 Day 1. Session history, Training Maxes and
preferences are kept — prior notes still inform difficulty scores.

This is different from finishing a cycle: normal progression already rolls from
Week 12 into Week 13 (the same rules as Week 1), so no reset is needed there.
`set_programme_position` is also not a reset — it records a workout as
completed, so using it for Week 1 Day 1 would generate Week 1 Day 2 next.

### Backfilling missed sessions

`summarise_session` only records the newest workout in an upload. If several
workouts never made it into `sessions/`, ask the assistant to import them all,
or run:

```bash
# List missing sessions first (no LLM calls, no writes):
PYTHONPATH=src .venv/bin/python scripts/import_sessions.py --dry-run

# Then import them:
PYTHONPATH=src .venv/bin/python scripts/import_sessions.py
```

The importer finds each distinct `(date, workout)` block in the programme's
configured `completed_workouts_folder`, sends that block's rows to the LLM to
condense, and skips any exact date + workout already recorded. It is safe to
re-run. It does **not** change programme position or pending prescriptions.

If your exports are not in Drive yet, point the same script at a local folder:

```bash
PYTHONPATH=src .venv/bin/python scripts/import_sessions.py \
  --csv-dir ~/Downloads/Strong --dry-run
```

Note: the live Drive registry currently points at `uploads/strong`, while the
folder that actually exists is `completed/strong`. Upload new exports to the
configured folder (or update the registry) so both the chatbot and this script
can see them; older uploads in `completed/strong` can be imported with
`--csv-dir` after downloading them.

### Choosing the modality

"I want to do a workout" is a **state** question, not a history question. The
programme pointer in `training_state.yaml` already says which programme is
active, its modality, and where it sits — that is enough, and the persona tells
the model not to reach for `read_history` to decide.

That matters because the source export mixes rowing sessions in with the
lifting ones, so raw history is a genuinely bad signal for modality: it invites
planning the wrong session. `recommend_session` is a required `recommended_modality`
argument, and it returns history **only** for a lifting request. A rowing turn
therefore sends no lifting history and spends no LLM calls generating anything.

The reference and history are pulled in once a specific session is being planned
— not before.

### Progression and off-plan training

If every core session in a week is done, the reference's own progression rule
applies: recommend an optional session that week, or the first core session of
the next week.

Training outside the PT does **not** advance programme position. After a gap,
say so and the assistant calls `set_programme_position` — it returns the
reference so your words ("I'm at week 3") map to a real week and session. Pass
`out_of_cycle=true` to leave position untouched.

## The Strong generation loop

When the next session is lifting, the generator:

1. works out the next `(week, day)` from the programme position;
2. reads your Training Maxes (from `programmes.yaml`), the equipment inventory,
   the coded J&T 2.0 tables and the recent condensed session records;
3. asks the LLM for **one thing** — a difficulty score (1–5) per movement, read
   from your recent notes;
4. reads a small, fixed vocabulary of directives from your own request ("skip
   squats", "light day", "go easy on deadlifts") and applies them on top of the
   notes — never loads, reps or new exercises;
5. computes every set, rep and weight in Python, applying the difficulty as a
   multiplier and rounding each weight to something you can load;
6. renders the Strong CSV, validates it against the day template's schema and
   re-checks every working weight against your equipment;
7. saves it to `generated/strong/` for import into Strong.

There is no retry loop, because the LLM never writes the CSV. If the difficulty
call fails or returns junk, every movement defaults to score 3 (as programmed)
and generation still succeeds.

### Difficulty

The LLM's only contribution is one score per movement:

| Score | Meaning | Effect |
|---|---|---|
| 1 | skip the movement | the exercise is dropped from the session |
| 2 | back off | working weights ×0.975 |
| 3 | as programmed (default) | ×1.0 |
| 4 | push a little | working weights ×1.025 |
| 5 | push | working weights ×1.05 |

Scores come from the athlete's own words in the session notes — niggles, pain,
form cues, energy. The model is told explicitly not to do arithmetic or pick
loads. The multiplier applies to every working weight (including accessory loads
estimated from history); warmups ramp to the modified working weight.

#### Explicit requests

You can also say what you want in the request itself. Python parses a small
vocabulary before generation — no model arithmetic, no new exercises:

| Request | Effect |
|---|---|
| `skip squats`, `leave out deadlifts` | score 1 for that movement |
| `go easy on bench`, `light day` | score 2 |
| `push squats`, `hard day` | score 4 |
| `make squats 102.5kg for 5 sets` | ignored — no loads or set counts are accepted |

Only movements programmed that day can be changed. A named movement that is not
in the session is reported as `unmatched_requests` rather than applied to a
similar lift, and an explicit request always wins over a score inferred from the
notes. The assistant is told which scores came from `request_overrides` so it can
say "you asked to skip squats" instead of blaming the notes.

To check whether the notes-based scores are worth trusting, replay them over your
own history:

```bash
PYTHONPATH=src .venv/bin/python scripts/backtest_difficulty.py --pairs 5
```

It prints the score the model would have given each movement in the next session,
alongside the notes it used. It reads storage and calls the configured LLM but
never writes. Use `--show-notes` to see the notes behind each score, or
`--no-llm` to print the exercise lists without an API call.

### Two deterministic validation gates

| Gate | Owner | Checks |
|---|---|---|
| Structural | Python | column count, types, required fields, against a schema taken from the day template; the date must match the supplied timestamp exactly |
| Equipment | Python | every working weight is loadable with your own kit |

Both are deterministic. Because Python writes the weights and rounds them
against the same inventory the equipment gate checks, these are a bug-catcher
rather than a repair loop. The old prescription-fidelity gate is gone: there is
no separate "prescription" the CSV could drift from — Python builds exactly one
object and renders it.

### Equipment rounding

Every prescribed working weight is rounded to something buildable:

- **Barbell** work snaps to a weight buildable from the owned plates, computed
  with exact fractions. The usable step is the GCD of the plate sizes, not the
  smallest plate — with 2.5kg and 1.25kg pairs, using the smallest would differ.
- **Dumbbell** work snaps to a dumbbell you own.
- **Unknown implements are rounded to the nearest 0.5kg**, never guessed at a
  plate combination that may not exist. Strong encodes the implement in the name
  (`Hammer Curl (Dumbbell)`) but not reliably (`T Bar Row` has no suffix).
- **Training Maxes** live in `programmes.yaml` (`training_maxes`), keyed by lift,
  and fall back to the documented defaults if absent.

### The date is supplied, never invented

Python stamps every generated row with the session timestamp (it is not the
LLM's to choose), and the validator requires it to match exactly.

### Condensed session records

Recent history has to reach the model, and the raw export is expensive to send.
One Strong row is a 15-column CSV line, mostly empty cells, and a session averages
~17 rows — about **430 tokens**. Sending the last 24 rows is only **1.4 sessions**
of context, and rendering rows as a markdown table costs nearly three times the
raw CSV again in padding.

So after each workout `summarise_session` has the model condense that session
into a few lines, and generation reads these instead. The export itself is no
longer kept: these records are the lifting history.

```yaml
date: 2026-06-23
workout: 'J&T 2.0 - 4'
workout_notes: 'bar speed slow on the last set'
Squat (Barbell): ['60x5', '80x3', '97.5x10', '91x6', '91x6']
Romanian Deadlift (Barbell): ['60x3', '92.5x10', '92.5x10', '92.5x10', '92.5x10']
notes:
  Squat (Barbell): 'knees caved, brace harder'
```

A session costs ~74 tokens instead of ~430, so the same budget buys ~20 sessions
of history instead of 1.4. Two things read them: the LLM uses the **notes** to
score difficulty, and Python parses the **sets** to estimate a starting load for
accessory movements (Epley, rescaled to the week's target reps).

Three details matter:

- **Sets are ordered and unlabelled.** The reader infers the ramp, top set and
  backoff from the order, so the extractor never has to guess which of those a
  set was and cannot label it wrongly.
- **Notes are carried verbatim.** Strong records a note on the workout and on
  individual exercises — cues, grip, pain, what to fix. A condensed record that
  dropped them would be worse than the raw rows it replaces, so `workout_notes`
  and a per-exercise `notes` mapping are part of the format, and the generation
  prompt tells the reader to act on them.
- **Sets are quoted strings.** Unquoted, YAML reads `0x8` as the hex integer `8`,
  which would silently destroy every bodyweight set — and bodyweight is exactly
  what Strong records for pull-ups and push-ups.

Two properties are load-bearing:

- **Python does not parse the export.** The raw rows go out to the model as
  verbatim text and the summary comes back as text. A missing or renamed column
  changes nothing about what the model receives — see
  [The app export is never parsed in Python](#design-rule).
- **These records are the history, not a cache.** Once a session is summarised the
  app export is not retained. `src/personal_trainer/sessions.py` validates only
  that the shape is right and that every set is a `weight x reps` pair, then
  passes the text through untouched.
- **The Strong format comes from the day template.** The condensed records
  deliberately drop the 15-column layout, so the generator renders each workout
  against the current day's fill-in template: its header defines the column
  order and its schema is what the finished CSV is validated against. A workout
  is only importable if it matches the athlete's file, so the template wins over
  the token saving.

## Equipment rounding

Python, not the LLM. Semantic judgement belongs to the model; feasibility is
arithmetic. A dumbbell weight is either in your inventory or it is not.
`strong.equipment_rules.round_to_loadable` is what the generator calls on every
target weight, and `validate_equipment` re-checks the finished working sets.

- **Barbell** loads are rounded by bounded subset-sum over your plates, in
  exact rational arithmetic. The unit is the **GCD** of your plate sizes, not
  the smallest plate — with both 0.5kg and 1.25kg plates the smallest is not a
  divisor of the other, and using it silently misses buildable loads.
- **Dumbbell** weights snap to a dumbbell you own.
- **Unknown implements are rounded to 0.5kg, never guessed.** Strong encodes the
  implement in the name (`Hammer Curl (Dumbbell)`) but not reliably (`T Bar
  Row` has no suffix).
- **Warmups are exempt from the gate** — they are ramp-up weights, not
  prescribed loads.

When the gate rejects a hand-supplied CSV it names the available alternative:

```
Squat (Barbell): 110.5kg cannot be loaded on a 20kg bar from the plates the
user owns. Plates available per side: 25kg x2, 20kg x6, ...  Use 110kg instead.
```

## Post-workout reconciliation

You always talk to the PT after training ("Finished. It was fine."). Two things
happen:

- `summarise_session` condenses the completed export into a session YAML,
  carrying the athlete's spoken feedback and any notes the export already had.
  This is the history future sessions are planned from.
- `reconcile_workout` reads the newest workout, compares it against the expected
  one, and moves programme position in the state YAML only on supported evidence.
  If the expected workout is missing, it says so and does **not** advance
  position.

## Feedback

Feedback lives in the session records — nowhere else. It is never written into
the Strong or Concept2 CSVs, and there is no separate feedback store.

In step 4 the athlete talks to the PT about the session. Whatever they say (and
whatever notes the Strong export already carried) is passed to
`summarise_session` as `feedback` and folded verbatim into the session YAML's
`workout_notes` / per-exercise `notes`. Generation reads those notes back out of
the recent sessions and scores a difficulty from them, so telling the PT how a
session went is what lets it push or back off the next one.

Because feedback is part of the session record, it can only be recorded in a
post-workout interaction. There is deliberately no way to log feedback outside a
workout: it would have no session to attach to.

The file name is taken from the Strong export's own `Workout` column — that
column is the record. (If an entry was named "Rowing A" in the app but contains
lifting exercises, the session file reflects the app's name, not its contents.)

## Tests

```bash
.venv/bin/python -m pytest tests/ -q
```

The suite runs entirely against committed fixtures under `tests/fixtures/`:
the `data_dir` fixture copies `tests/fixtures/data` per test, giving a synthetic
Concept2 export, the J&T reference document, the day templates and a fixed
baseline training state. No test reads the repo-root `data/` mirror or Google
Drive, so a fresh clone runs green with no personal data present.

Worth knowing about two of them:

- `test_barbell_math_matches_brute_force` exhaustively enumerates every valid
  plate combination and asserts the validator agrees at all 200 weights in
  0.25kg steps. It exists because an in-place knapsack silently over-used a
  plate size, making unbuildable weights look reachable.
- The `data_dir` fixture copies `tests/fixtures/data` (never the repo-root
  `data/` or Drive), and the session timestamp is pinned globally. Without those
  the wall clock would leak into the suite and cause spurious failures.

Some tests read the committed fixture configuration under
`tests/fixtures/data/config/` (`programmes.yaml`, `equipment.yaml`): the programme
registry and the athlete's kit are application configuration, not personal
training data, so they belong in the suite.

## Repository layout

```
config/
  config.yaml              storage, LLM, generation, folders
  programmes.yaml          programme registry
  equipment.yaml           the kit you own
data/                      local scratch mirror of the live Drive root (gitignored)
  programmes/<name>/reference.md
  programmes/<name>/templates/day_N.csv   per-day fill-in CSV skeletons (J&T 2.0)
  history/strong/          landing folder for a completed export to be summarised
  history/concept2/*.csv
  sessions/*.yaml          condensed session records, written by the LLM (the history)
  state/training_state.yaml
  generated/strong/*.csv   validated output, ready to import
logs/
src/
  app/
    api.py                 FastAPI app factory, logging setup
    chat.py                OpenAI-compatible endpoint, tool loop
  personal_trainer/
    config.py              settings from YAML + env
    equipment.py           inventory loading and prompt rendering
    models.py              pydantic models
    pt/                    coaching persona, context, decisions, memory, tools
    jnt/                   coded J&T 2.0 ruleset, prescription engine, difficulty
    state/                 training_state.yaml manager
    sessions.py            condensed session records
    programmes/            programme registry
    strong/                schema (from templates), structural + equipment
                           validation, generation pipeline
    integrations/          OpenRouter LLM client
    validation/            action guardrails
    storage/               local + Google Drive backends
tests/                     pytest suite
  fixtures/data/           self-contained example tree the tests run against
```