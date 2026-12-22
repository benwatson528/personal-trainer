# Tests

```bash
.venv/bin/python -m pytest tests/ -q
```

The suite runs entirely against committed fixtures under `tests/fixtures/`: the `data_dir` fixture copies `tests/fixtures/data` per test, giving a synthetic Concept2 export, the J&T reference document, the day templates and a fixed baseline training state. No test reads the repo-root `data/` mirror or Google Drive, so a fresh clone runs green with no personal data present.

## Worth knowing about two of them

- `test_barbell_math_matches_brute_force` exhaustively enumerates every valid plate combination and asserts the validator agrees at all 200 weights in 0.25kg steps. It exists because an in-place knapsack silently over-used a plate size, making unbuildable weights look reachable.
- The `data_dir` fixture copies `tests/fixtures/data` (never the repo-root `data/` or Drive), and the session timestamp is pinned globally. Without those the wall clock would leak into the suite and cause spurious failures.

Some tests read the committed fixture configuration under `tests/fixtures/data/config/` (`programmes.yaml`, `equipment.yaml`): the programme registry and the athlete's kit are application configuration, not personal training data, so they belong in the suite.
