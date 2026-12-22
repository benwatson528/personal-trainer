# `cycle_summary`

Ask "how is my cycle going?" or "what should I be lifting by the end of it?" and the assistant calls `cycle_summary`. It returns:

- a **sessions table** for the cycle (absolute week, day, date, top T1 set, notes);
- a **lift table** with this cycle's best set, estimated 1RM, the programmed week 10 5RM / week 11 3RM / week 12 1RM targets, and how that estimate compares with the training max;
- a **narrative** describing progress and the end-of-cycle targets, computed from the same numbers as the tables.

Weeks 1–12 are cycle 1, 13–24 are cycle 2, and so on. The tool defaults to the current cycle; pass an optional `cycle` only when asking about a numbered past one. Nothing is estimated by the model: the narrative is built in Python from the recorded sessions, training maxes and the coded J&T ruleset, then the assistant presents it. These are programmed targets rather than promises — difficulty scores and your response decide what you actually lift.

Use the optional `cycle` argument only when the athlete asks about a numbered past cycle; otherwise let it default to the current one.
