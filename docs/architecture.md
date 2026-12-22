# Architecture

```
Open WebUI  ──►  FastAPI PT service  ──►  Google Drive (or local backend)
                      │                     ├── programme references
                      ├── OpenRouter LLM    ├── day templates (Strong CSV)
                      └── tool-calling loop ├── session records (YAML)
                                            ├── Concept2 history (CSV)
                                            └── state (training_state.yaml)
```

- **Python** locates files, manages state, encodes the programme ruleset, rounds every weight to what you can load, validates output and controls all file writes. The **LLM** reads your notes to score how hard to push, understands Strong/Concept2 formats, and handles programme semantics in conversation.
- No universal workout schema: Strong and Concept2 stay in their native formats. For Strong, the day templates are the format reference for generated files, and the condensed session records are the history.
- No database, no Airflow, no n8n. The post-workout conversation is the completion trigger.
