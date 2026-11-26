# Feature Pipeline Audit

## Existing path

`seed_synthetic_v2.py` → ORM Guess rows with `elapsed_ms` and Hint/Event rows → `export_synthetic_wordflow.py` → game-level Parquet → clean/features pipelines.

The offline exporter `pipelines/export_synthetic_wordflow.py` uses policy filter `synthetic-v2`, not `synthetic-v2.1`; its manifest also labels the simulator `synthetic-v2`. It is not a verified V2.1 export. Its schema contains player/game identifiers and aggregate game fields; it does not include Guess rows, per-Guess elapsed, or individual Hint records. `pipelines/export_wordflow.py` is a broader source export and is not used here because it can include production rows and identifiers.

## Feature contract

The validator reuses `backend.services.real_personalization.aggregate_kmeans_features` and `KMEANS_FEATURES` without changing formulas or order:

| Order | Feature | Formula | Required source signal |
|---:|---|---|---|
| 1 | `win_rate` | won games / 10 | Completed game status |
| 2 | `avg_guesses` | mean guesses per game | Guess-to-game linkage |
| 3 | `guess_variability` | population standard deviation of guesses/game | Ten completed games |
| 4 | `avg_guess_time_ms` | mean of each game's mean Guess.elapsed_ms | Every Guess elapsed preserved and valid |
| 5 | `hint_game_rate` | games with at least one linked Hint / 10 | Hint record to game and one matching hint_used event |

Windows are 10 completed games, chronological and non-overlapping. The offline validator requires exact source/simulator/policy markers, checksum match, pseudonymous linkage keys, valid timestamps, 1–6 guesses/game, valid elapsed values and no split leakage. It emits no raw UUIDs or row payloads in diagnostics.

## Recovery result

No local source snapshot passes the exact V2.1 provenance plus elapsed/Hint linkage requirements. The Phase 7.4 sources are incomplete or unverified; therefore no feature-complete dataset or feature distribution table was created. Total game duration is never substituted for per-Guess elapsed time.
