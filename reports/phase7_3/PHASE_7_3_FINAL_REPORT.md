# Phase 7.3 — KMeans V2 Training Data Lineage & Feature Availability

**Status: PARTIAL.** The artifact and available synthetic sources were audited offline. The exact training input bytes cannot be proven from the stored metadata, so no training feature statistics or training/evaluation comparison CSVs were generated.

## Findings

- Recorded training source candidate: `artifacts\personalization_evaluation\window_predictions.csv`; present: **True**; current record count: **381**; metadata row count: **381**; feature header/order match: **True**.
- The candidate contains direct-identifier columns: **True**. No cell values or identifiers are included in this report. Treat this file as sensitive and do not distribute it.
- Candidate SHA-256: `1bdc0c6fa9a69e8aff11a2b4874d09b1f0f1dc970e4f573d19c7612e8cf1bb4d`. Artifact metadata contains no matching training-input hash or source manifest. Matching path and row count do not prove byte-for-byte lineage; training lineage is **UNVERIFIED**.
- The clean synthetic dataset's input fingerprint matches the local `synthetic_raw_01` directory fingerprint. Its policy marker is `synthetic-v1`, not V2.1. The synthetic clean set is therefore unsuitable as a training-distribution proxy for the V2 artifact.
- `synthetic_raw_01` has zero Hint-count games. `synthetic_raw_02` has nonzero Hint counts, but its metadata does not establish V2.1 lineage and its stored policy marker is `synthetic-v1`. The cleaner did not erase Hint behavior from clean_01: the matched raw_01 source already had zero Hint counts.
- Per-guess elapsed time is persisted in the application `Guess.elapsed_ms` and emitted by the synthetic-v2.1 generator, but the current Parquet game export selects only aggregate game fields and an `elapsed_capped` flag. It does not export Guess rows or `elapsed_ms`. The loss occurs at `pipelines/export_synthetic_wordflow.py`'s schema and SELECT projection; subsequent clean/evaluation inputs cannot recover it. Game `duration_ms` is not a valid substitute under this feature contract.

## Artifact facts

- SHA-256: `143dd89bb8a82e64ec0e1688ff6c090a7350ec7b84730958478d9dc1330326ef`; version `2.0.0`; 3 clusters; 5 ordered features.
- Stored training row count: 381; stored inertia: 1132.701551; stored silhouette: 0.2270300970054841. These are artifact-recorded values, not recomputed metrics.
- Phase 7.1 evaluated 500 windows from 100 generic synthetic players; all predictions were assigned to one cluster.

## Evaluation feature availability

| Feature | Count | Missing | Unique | Min | Max | Mean | Median | Std | p05 | p25 | p75 | p95 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| win_rate | 500 | 0 | 10 | 0.1 | 1 | 0.7598 | 0.8 | 0.232474 | 0.3 | 0.6 | 1 | 1 |
| avg_guesses | 500 | 0 | 34 | 2.5 | 6 | 4.689 | 4.7 | 0.923807 | 3.2 | 3.9 | 5.6 | 5.905 |
| guess_variability | 500 | 0 | 47 | 0 | 1.34536 | 0.742494 | 0.8 | 0.303254 | 0.285 | 0.538516 | 0.943398 | 1.18743 |
| avg_guess_time_ms | 500 | 0 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| hint_game_rate | 500 | 0 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |

Original training feature distributions are **NOT AVAILABLE** because lineage is unverified. Per instructions, `TRAINING_FEATURE_AUDIT.csv` and `TRAINING_EVALUATION_COMPARISON.csv` were not created.

## Explicit answers

1. **Original training dataset located?** A candidate at the artifact-recorded path exists, but the exact historical training bytes are not verified.
2. **Provenance verified?** No. Artifact metadata has a source path and row count only; no input hash or manifest.
3. **Can its SHA-256 be linked to this artifact?** No. The candidate's current hash is recorded above, but the artifact stores no corresponding hash.
4. **Original `avg_guess_time_ms` distribution?** Unknown; no feature statistics were computed from unverified candidate data. The scaler mean/scale are not a distribution.
5. **Original `hint_game_rate` distribution?** Unknown for the same reason; the scaler mean/scale are not a distribution.
6. **Where is elapsed time lost?** At Parquet game export: no per-Guess rows or `elapsed_ms` column are selected/exported. The database model, API write path, and V2.1 simulator do carry elapsed milliseconds.
7. **Why is Hint usage zero?** The exact clean input is fingerprint-linked to raw_01, whose aggregated Hint count is zero before cleaning. The repository cannot establish whether Hint generation never ran or the export preceded it. Other available synthetic raw data has Hint variation but its exact cohort lineage is unverified and it is not the clean input.
8. **Are formulas identical?** Yes at code level: training, Phase 6, and Phase 7.1 use the shared aggregator, same feature order and milliseconds. Eligibility/cutoff rules and source-signal availability differ.
9. **Cause of inference collapse?** Feature availability mismatch is confirmed for evaluation (time absent, Hint zero); distribution shift is plausible but unproven without verified training rows. Exact causal attribution remains **INCONCLUSIVE**.
10. **Minimum evidence before retraining?** Recover the exact source feature matrix or immutable snapshot, its manifest and SHA-256; link those to a recorded training run/artifact; verify exact simulator provenance and formulas; compare distributions and diagnose timing/Hint extraction; then obtain approval for a separate model version and evaluation plan.

## Safety and limitations

- No database, `.env`, environment settings, credentials, or player row values were accessed.
- The existing model artifact was read only; hash before/after: `143dd89bb8a82e64ec0e1688ff6c090a7350ec7b84730958478d9dc1330326ef` / `143dd89bb8a82e64ec0e1688ff6c090a7350ec7b84730958478d9dc1330326ef` (unchanged).
- No training/evaluation rows or player identifiers are included. Existing candidate CSV has identifier columns and should be treated as sensitive.
- No retraining, scaler fitting, feature change, gameplay change, or database operation occurred.
