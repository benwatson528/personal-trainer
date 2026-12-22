# The session lifecycle (the core flow)

This is what the app does. Everything else in this document exists to support these four steps.

## 1. The athlete asks to train

"I want to lift today", "what should I do today?", or anything similar.

## 2. The PT works out the next session from state, not from history

It reads `training_state.yaml` — the `latest_confirmed_workout.programme_position` and the pending workout — and the programme's `reference.md`. That position is the only thing that says where in the programme the athlete is. It picks the next session (the pending session if there is one, otherwise the one after the last confirmed session, wrapping week to week). History is **never** used to infer position.

## 3. The PT builds the workout deterministically

For a lifting day, Python reads the programme's coded ruleset (the J&T 2.0 tables in `src/personal_trainer/jnt/`), the programme position, your Training Maxes (`programmes.yaml`) and your equipment inventory, and builds the exact sets, reps and loadable weights — no model arithmetic. The LLM's only job is to read your recent session notes and score how hard to push each exercise (back off, as programmed, or push harder). Python applies that score, then writes a Strong-compliant CSV to Google Drive, ready to import into Strong.

## 4. After training, the PT records the session

The athlete imports the completed Strong CSV into Google Drive and talks to the PT. The PT asks how the session went and whether there is anything to note (some notes will already be in the CSV). It reads the completed CSV and condenses it into a session YAML in `sessions/`, including the athlete's own words as notes. Those session YAMLs are the lifting history the next plan reads — and the notes the difficulty step reads next time.

Feedback lives **only** in the session YAML. It cannot be recorded outside a post-workout conversation, and that is deliberate: a note is always tied to the workout it is about.
