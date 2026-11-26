# Phase 7.6 ? Final report

## Conclusion

**INCONCLUSIVE** for retaining, improving, or retraining KMeans. This phase demonstrates an offline, reproducible, controlled synthetic pipeline and improved cluster utilization on its test-only input; training lineage remains unverified and the curated dictionary is not representative. No claim is made about real-player outcomes.

## Verified results

- Offline generation: PASS ? 100 players, 4205 games, 13578 guesses, 755 hints, 370 feature windows.
- Generator behavior rules, profile ratios, 25?60 games/player, elapsed_ms generation, Hint decisions, Journey, and game rules were not changed.
- Reproducibility: PASS ? two independent fixed-seed runs matched semantic entity hashes, feature matrix, and lineage; randomized password hashes were excluded.
- Feature recovery/parity: PASS ? exact Phase 6 shared aggregator, five features in required order, non-overlapping windows of 10 completed games, no identifier in model matrix.
- KMeans V2: 3/3 clusters used; fixed-assignment 80% player-subsampling composition check: mean TV 0.0197, p95 0.0413 across 100 deterministic samples; this is not model-refit stability; unique players represented by clusters are {'0': 65, '1': 16, '2': 73}; silhouette=0.17538868391914722; Davies?Bouldin=1.4219165341668194; Calinski?Harabasz=107.9646680789503. This does not establish clustering quality.
- Phase 7.1 comparison: Cluster 0 100% ? 42.4%; elapsed-time mean 0 ? 157973 ms; Hint rate 0 ? 17.9%.
- Artifact SHA-256 before/after: `143dd89bb8a82e64ec0e1688ff6c090a7350ec7b84730958478d9dc1330326ef`; see `artifact_integrity.json` for verified reference and component hashes.
- Tests: 86 passed, 0 failed, 0 skipped, 0 warnings, exit code 0; details in `test_results.txt`.
- Safety: no PostgreSQL/database, `.env`, real-player data, or secrets accessed; no model fitting, artifact overwrite, seed, migration, or gameplay change.

## Quality and output integrity

- Duplicate entity IDs, broken player/game/solution/guess/hint/event/wallet links, games without guesses, multiple hints per game, unmatched guess events, and null/zero/negative elapsed_ms: all 0.
- Output JSONL, feature snapshot, lineage, and chart checksums are recorded in `dataset_manifest.json`.
- Scaler and centroid array hashes match before/after inference; exact details are in `artifact_integrity.json`.

## Tests not run

- Full test suite and PostgreSQL tests: NOT RUN; this phase forbids database use.
- `tests/test_hint_personalization.py` and `tests/test_personalization_lazy.py`: NOT RUN because their paths import the API/database configuration or SQLite-backed fixtures; avoiding them maintained the no-database/no-.env boundary.
- `tests/test_real_personalization_postgres.py`: NOT RUN (PostgreSQL integration).

## Remaining limits

- The `curated_words.csv` dictionary is test-only with unspecified license metadata and a small answer pool.
- Existing KMeans training lineage is still UNVERIFIED.
- Synthetic evaluation is not an evaluation of real-player effectiveness.
- No conclusion that KMeans should be retained or retrained; decision remains INCONCLUSIVE.
