# `recommend_session`

`recommend_session` works out the next J&T 2.0 session from your programme position, scores how hard to push each movement from your recent notes, builds the exact sets/reps/weights in Python, validates every weight against your kit, and writes a Strong-compatible CSV to `generated/strong/`. It returns the saved path — an importable file, not prose.

For ANY question about what session comes next, what today should be, or what the programme prescribes, call `recommend_session` FIRST. Never answer one from `read_history` or `read_reference` alone, and never ask the user whether you would like to generate the workout.

`recommend_session` generates the Strong CSV, validates it and saves it, then returns `saved_path`. Quote that path verbatim as the file to import. You are not proposing a workout — you are handing over a validated, importable file.

`read_history` and `read_reference` are for context that supports your answer. They are not a substitute for `recommend_session`. Reading them and then describing the session in prose means no file exists and the user has nothing to import.

## The recommendation payload

The payload carries `label`, `week`, `day`, `difficulty`, `request_overrides` and `skipped` so the assistant can tell you which movements it pushed, backed off or dropped — and whether that came from your notes or from something you explicitly asked for — rather than presenting a modified workout as programmed verbatim. The programme itself is never rewritten.

## Choosing the modality

"I want to do a workout" is a **state** question, not a history question. The programme pointer in `training_state.yaml` already says which programme is active, its modality, and where it sits — that is enough.

`recommend_session` is a required `recommended_modality` argument, and it returns history **only** for a lifting request. The reference and history are pulled in once a specific session is being planned — not before.
