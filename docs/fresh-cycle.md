# Starting a fresh cycle

If you explicitly ask to reset, restart or start again from Week 1 Day 1, the assistant calls `start_cycle` first, then `recommend_session`. The reset tool clears the cached pointer and pending prescription, so the next generated workout is Week 1 Day 1. Session history, Training Maxes and preferences are kept — prior notes still inform difficulty scores.

Never use `set_programme_position` for a reset — it records a completed workout and would make the next session Week 1 Day 2.

## Finishing a cycle is NOT a reset

If they completed the current cycle and ask what is next, just call `recommend_session`: normal progression already rolls into the next cycle. No reset is needed there.
