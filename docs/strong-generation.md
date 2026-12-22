# The Strong generation loop

When the next session is lifting, the generator:

1. works out the next `(week, day)` from the programme position;
2. reads your Training Maxes (from `programmes.yaml`), the equipment inventory, the coded J&T 2.0 tables and the recent condensed session records;
3. asks the LLM for **one thing** — a difficulty score (1–5) per movement, read from your recent notes;
4. reads a small, fixed vocabulary of directives from your own request ("skip squats", "light day", "go easy on deadlifts") and applies them on top of the notes — never loads, reps or new exercises;
5. computes every set, rep and weight in Python, applying the difficulty as a multiplier and rounding each weight to something you can load;
6. renders the Strong CSV, validates it against the day template's schema and re-checks every working weight against your equipment;
7. saves it to `generated/strong/` for import into Strong.

There is no retry loop, because the LLM never writes the CSV. If the difficulty call fails or returns junk, every movement defaults to score 3 (as programmed) and generation still succeeds.

## Difficulty

The LLM's only contribution is one score per movement:

| Score | Meaning | Effect |
|---|---|---|
| 1 | skip the movement | the exercise is dropped from the session |
| 2 | back off | working weights ×0.975 |
| 3 | as programmed (default) | ×1.0 |
| 4 | push a little | working weights ×1.025 |
| 5 | push | working weights ×1.05 |

Scores come from the athlete's own words in the session notes — niggles, pain, form cues, energy. The model is told explicitly not to do arithmetic or pick loads. The multiplier applies to every working weight (including accessory loads estimated from history); warmups ramp to the modified working weight.

### Explicit requests

You can also say what you want in the request itself. Python parses a small vocabulary before generation — no model arithmetic, no new exercises:

| Request | Effect |
|---|---|
| `skip squats`, `leave out deadlifts` | score 1 for that movement |
| `go easy on bench`, `light day` | score 2 |
| `push squats`, `hard day` | score 4 |
| `make squats 102.5kg for 5 sets` | ignored — no loads or set counts are accepted |

Only movements programmed that day can be changed. A named movement that is not in the session is reported as `unmatched_requests` rather than applied to a similar lift, and an explicit request always wins over a score inferred from the notes. The assistant is told which scores came from `request_overrides` so it can say "you asked to skip squats" instead of blaming the notes.

To check whether the notes-based scores are worth trusting, replay them over your own history:

```bash
PYTHONPATH=src .venv/bin/python scripts/backtest_difficulty.py --pairs 5
```

It prints the score the model would have given each movement in the next session, alongside the notes it used. It reads storage and calls the configured LLM but never writes. Use `--show-notes` to see the notes behind each score, or `--no-llm` to print the exercise lists without an API call.

## Two deterministic validation gates

| Gate | Owner | Checks |
|---|---|---|
| Structural | Python | column count, types, required fields, against a schema taken from the day template; the date must match the supplied timestamp exactly |
| Equipment | Python | every working weight is loadable with your own kit |

Both are deterministic. Because Python writes the weights and rounds them against the same inventory the equipment gate checks, these are a bug-catcher rather than a repair loop. The old prescription-fidelity gate is gone: there is no separate "prescription" the CSV could drift from — Python builds exactly one object and renders it.

## Equipment rounding

Python, not the LLM. Semantic judgement belongs to the model; feasibility is arithmetic. A dumbbell weight is either in your inventory or it is not. `strong.equipment_rules.round_to_loadable` is what the generator calls on every target weight, and `validate_equipment` re-checks the finished working sets.

- **Barbell** loads are rounded by bounded subset-sum over your plates, in exact rational arithmetic. The unit is the **GCD** of your plate sizes, not the smallest plate — with both 0.5kg and 1.25kg plates the smallest is not a divisor of the other, and using it silently misses buildable loads.
- **Dumbbell** weights snap to a dumbbell you own.
- **Unknown implements are rounded to 0.5kg, never guessed.** Strong encodes the implement in the name (`Hammer Curl (Dumbbell)`) but not reliably (`T Bar Row` has no suffix).
- **Warmups are exempt from the gate** — they are ramp-up weights, not prescribed loads.

When the gate rejects a hand-supplied CSV it names the available alternative:

```
Squat (Barbell): 110.5kg cannot be loaded on a 20kg bar from the plates the user owns. Plates available per side: 25kg x2, 20kg x6, ...  Use 110kg instead.
```

Training Maxes live in `programmes.yaml` (`training_maxes`), keyed by lift, and fall back to the documented defaults if absent.

## The date is supplied, never invented

Python stamps every generated row with the session timestamp (it is not the LLM's to choose), and the validator requires it to match exactly.

## Condensed session records

Recent history has to reach the model, and the raw export is expensive to send. One Strong row is a 15-column CSV line, mostly empty cells, and a session averages ~17 rows — about **430 tokens**. Sending the last 24 rows is only **1.4 sessions** of context, and rendering rows as a markdown table costs nearly three times the raw CSV again in padding.

So after each workout `summarise_session` has the model condense that session into a few lines, and generation reads these instead. The export itself is no longer kept: these records are the lifting history.

```yaml
date: 2026-06-23
workout: 'J&T 2.0 - 4'
workout_notes: 'bar speed slow on the last set'
Squat (Barbell): ['60x5', '80x3', '97.5x10', '91x6', '91x6']
Romanian Deadlift (Barbell): ['60x3', '92.5x10', '92.5x10', '92.5x10', '92.5x10']
notes:
  Squat (Barbell): 'knees caved, brace harder'
```

A session costs ~74 tokens instead of ~430, so the same budget buys ~20 sessions of history instead of 1.4. Two things read them: the LLM uses the **notes** to score difficulty, and Python parses the **sets** to estimate a starting load for accessory movements (Epley, rescaled to the week's target reps).

Three details matter:

- **Sets are ordered and unlabelled.** The reader infers the ramp, top set and backoff from the order, so the extractor never has to guess which of those a set was and cannot label it wrongly.
- **Notes are carried verbatim.** Strong records a note on the workout and on individual exercises — cues, grip, pain, what to fix. A condensed record that dropped them would be worse than the raw rows it replaces, so `workout_notes` and a per-exercise `notes` mapping are part of the format, and the generation prompt tells the reader to act on them.
- **Sets are quoted strings.** Unquoted, YAML reads `0x8` as the hex integer `8`, which would silently destroy every bodyweight set — and bodyweight is exactly what Strong records for pull-ups and push-ups.

Two properties are load-bearing:

- **Python does not parse the export.** The raw rows go out to the model as verbatim text and the summary comes back as text. A missing or renamed column changes nothing about what the model receives — see [The app export is never parsed in Python](#design-rule).
- **These records are the history, not a cache.** Once a session is summarised the app export is not retained. `src/personal_trainer/sessions.py` validates only that the shape is right and that every set is a `weight x reps` pair, then passes the text through untouched.
- **The Strong format comes from the day template.** The condensed records deliberately drop the 15-column layout, so the generator renders each workout against the current day's fill-in template: its header defines the column order and its schema is what the finished CSV is validated against. A workout is only importable if it matches the athlete's file, so the template wins over the token saving.
