# Off-plan training and programme position

## Choosing the modality

"I want to do a workout" is a **state** question, not a history question. The programme pointer in `training_state.yaml` already says which programme is active, its modality, and where it sits — that is enough, and the persona tells the model not to reach for `read_history` to decide.

That matters because raw history is a bad signal for modality: it invites planning the wrong session. `recommend_session` is a required `recommended_modality` argument, and it returns history **only** for a lifting request.

The reference and history are pulled in once a specific session is being planned — not before.

## Progression rule

If every core session in a week is done, the reference's own progression rule applies: recommend an optional session that week, or the first core session of the next week.

## Training outside the PT

Training outside the PT does **not** advance programme position. After a gap, say so and the assistant calls `set_programme_position` — it returns the reference so your words ("I'm at week 3") map to a real week and session. Pass `out_of_cycle=true` to leave position untouched.

Use `set_programme_position` whenever the user tells you they have done sessions you have not seen ('I did last week's sessions at the gym', 'I finished week 6', 'I've been off for a fortnight'). Read the programme reference returned by this tool to map what the user described onto the correct week and session id, then call it. Also clears any stale pending prescription, since sessions done outside the PT invalidate the workout this PT was waiting for.

If what they did was NOT part of the programme (an off-plan easy row after illness, some unrelated gym work), call it with `out_of_cycle=true` so their programme position does not move.
