# Phase 7 Data Audit

Execution: 2026-11-25T03:39:42.218685+00:00 UTC.

The local inventory is in `data_inventory.csv`; quality aggregates are in `data_quality.csv`; provenance counts/statuses are in `provenance_audit.csv`. No PostgreSQL connection was made. All counted source datasets are explicitly synthetic. Real, PostgreSQL export, and ExtraJeff rows are not available for analysis. `data/raw/wordle.csv` is listed by file metadata only and quarantined because manifest/license provenance was not verified.

## Synthetic clean dataset quality

- Dataset: `data/synthetic_clean_01/player_game`, manifest as-of `2026-11-02T16:59:59+00:00`.
- Rows: 5000; valid under audit rules: 5000; invalid: 0; unique synthetic players: 100; unique games: 5000; missing cells: 1201; duplicate full rows: 0.
- Checks: `{"duplicate_full_rows": 0, "duplicate_game_key": 0, "duplicate_player_game_key": 0, "impossible_timestamps": 0, "invalid_difficulty": 0, "invalid_guess_count": 0, "invalid_hint_count": 0, "invalid_status": 0, "invalid_target": 0, "missing_timestamps": 0, "negative_duration": 0, "status_target_conflict": 0}`.

No source row was repaired or overwritten.
