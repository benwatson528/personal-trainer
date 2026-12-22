# Repository layout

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
