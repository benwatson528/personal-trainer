# Design rule

**Python owns the programme ruleset. The LLM only reads the athlete's notes.**

The programme is encoded in Python (`src/personal_trainer/jnt/rules.py`): which lift is in which tier on which day, the per-week RM and percentage tables, warmup structure and rest periods. The generator applies them and rounds every weight to loadable — there is no week-3-day-2 ambiguity for a model to resolve.

The LLM does exactly one job in generation: it reads the athlete's recent session notes and returns a difficulty score per movement (1 skip, 2 back off, 3 as programmed, 4 push, 5 push harder). It does no arithmetic and never writes the CSV. That split exists because the model kept getting the arithmetic and the programme rules wrong, while it is good at judging "the notes say my shoulder was sore".

History is used to set accessory loads (via an Epley estimate from what you actually lifted) and, through the notes, to set difficulty. It is never used to infer where you are in the programme. Position lives in one place (`latest_confirmed_workout.programme_position`) and moves only when you confirm a session.

**The app export is never parsed in Python.** The training app is yours to change, and a parser written against its columns today breaks silently the day you switch. So rows leave the export verbatim as text, and the LLM reads them. Only two schemas are derived in Python — the Strong CSV column list, which we must emit ourselves (from the day templates we ship), and the session records we wrote ourselves. Neither comes from ad hoc parsing of the app export.
