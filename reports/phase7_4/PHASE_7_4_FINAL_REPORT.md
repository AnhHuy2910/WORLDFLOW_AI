# Phase 7.4 — Verified Training Recovery & Feature-Complete Evaluation

**Overall status: PARTIAL.** Safe offline audits completed. Exact training lineage and an eligible feature-complete evaluation source were not recovered. No evaluation dataset was created and no inference was run.

## Answers

1. **Exact training dataset recovered?** No. A candidate at the recorded path exists, but its current bytes are not bound to the artifact.
2. **Training lineage?** `PARTIAL`: path, row count, and feature header provide partial evidence; no matching hash or source manifest exists.
3. **Training feature distributions verified?** No. They are `NOT EVALUATED — TRAINING LINEAGE UNVERIFIED`.
4. **Where is elapsed_ms lost?** At aggregate Parquet export: Guess rows and per-Guess elapsed_ms are not projected. Total game duration is not a substitute.
5. **Valid evaluation elapsed source available locally?** No. The model/API and V2.1 generator contain valid per-Guess elapsed signals, but no verified local V2.1 snapshot preserves them.
6. **Hint recording and recovery?** The application records Hint rows/events; V2.1 simulator code produces simulated Hint rows/events. Local exports preserve aggregate counts. Raw_01's linked source has zero; raw_02 has 1,000 Hint games but lacks verified V2.1 lineage.
7. **Feature-complete evaluation dataset created?** No. The gate requires exact provenance, elapsed source, Hint provenance, feature order, content hash, and no direct identifiers; available candidates fail it.
8. **Does KMeans still collapse with full signal?** Unknown. Phase 7.1's 500/500 Cluster 0 result used incomplete generic synthetic data. No Phase 7.4 inference was run.
9. **Distribution shift proven or disproven?** Neither. The old evaluation has confirmed feature-availability mismatch, but training distribution is unverified.
10. **Enough evidence to improve/retrain?** Not yet for a defensible change. First recover an immutable, provenance-verified training matrix linked by hash to the artifact and an exact V2.1 evaluation snapshot with observed elapsed and Hint behavior. Then evaluate without refitting the existing artifact; any retrain needs separate approval/versioning.

## Artifact and safety

- Artifact metadata: version `2.0.0`; 3 clusters; 381 recorded training rows; feature contract `['win_rate', 'avg_guesses', 'guess_variability', 'avg_guess_time_ms', 'hint_game_rate']`. Stored silhouette and inertia are historical metadata, not recomputed in this phase.

- SHA-256 before/after: `143dd89bb8a82e64ec0e1688ff6c090a7350ec7b84730958478d9dc1330326ef` / `143dd89bb8a82e64ec0e1688ff6c090a7350ec7b84730958478d9dc1330326ef`; unchanged: `True`.
- Feature order unchanged: `['win_rate', 'avg_guesses', 'guess_variability', 'avg_guess_time_ms', 'hint_game_rate']`; no scaler refit or model fit occurred.
- Database accessed: **no**. `.env`/secrets read: **no**. Player row values or identifiers included: **no**.
- The checkout is not a Git repository, so Git history could not supply lineage evidence.

## Not run

- Feature-complete inference, centroid-distance evaluation, silhouette, and direct train/evaluation distribution comparison: **NOT RUN**, because there is no eligible dataset and training lineage is not verified.
- Database export, Spark pipeline, full repository test suite, and retraining: **NOT RUN**.


## Verification executed

- Phase 7.4 focused tests: **12 passed, 0 failed**, exit code 0.
- Phase 7.3 regression: **6 passed, 0 failed**, exit code 0.
- Phase 7.2 regression: **5 passed, 0 failed**, exit code 0.
- Phase 7.1 regression: **6 passed, 0 failed**, exit code 0.
- Static AST/compile: **PASS**.
- Database, application API, Spark pipeline, full suite, feature-complete evaluation, and retraining: **NOT RUN**.
