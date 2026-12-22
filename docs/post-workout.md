# Post-workout reconciliation

You always talk to the PT after training ("Finished. It was fine."). Two things happen:

- `summarise_session` condenses the completed export into a session YAML, carrying the athlete's spoken feedback and any notes the export already had. This is the history future sessions are planned from.
- `reconcile_workout` reads the newest workout, compares it against the expected one, and moves programme position in the state YAML only on supported evidence. If the expected workout is missing, it says so and does **not** advance position.

## Feedback

Feedback lives in the session records — nowhere else. It is never written into the Strong or Concept2 CSVs, and there is no separate feedback store.

In step 4 the athlete talks to the PT about the session. Whatever they say (and whatever notes the Strong export already carried) is passed to `summarise_session` as `feedback` and folded verbatim into the session YAML's `workout_notes` / per-exercise `notes`. Generation reads those notes back out of the recent sessions and scores a difficulty from them, so telling the PT how a session went is what lets it push or back off the next one.

Because feedback is part of the session record, it can only be recorded in a post-workout interaction. There is deliberately no way to log feedback outside a workout: it would have no session to attach to.

The file name is taken from the Strong export's own `Workout` column — that column is the record. (If an entry was named "Rowing A" in the app but contains lifting exercises, the session file reflects the app's name, not its contents.)
