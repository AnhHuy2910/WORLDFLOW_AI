# Phase 7.2 — Investigate KMeans V2 Inference Collapse

Generated 2026-11-25T04:43:11.194842+00:00 (UTC). **Most likely cause: LIKELY distribution/feature-availability shift.** No artifact or gameplay changes were made.

## 1. Executive Summary

Manifest-certified generic synthetic clean data produced 500 feature windows from 100 players. The existing V2 runtime and direct KMeans inference assigned every window to cluster 0. The inference path is consistent; evaluation time and Hint features are constant zero, and zero maps to a time-feature z-score of -7.5652. Original training feature rows are NOT AVAILABLE for direct comparison because the artifact metadata records a source path and row count but no content hash or verified source manifest. The collapse cause is therefore likely, not confirmed.

## 2. Dataset Provenance

- Input: `data/synthetic_clean_01/player_game`, manifest `source=synthetic`, as-of `2026-11-02T16:59:59+00:00`.
- Manifest SHA-256: `5d933236dbb34f0747733ccaba6d254343a2e559b47ab067b0e0495897092793`.
- Exact simulator lineage: NOT VERIFIED.
- 5000 valid completed games; 100 players; 500 chronological non-overlapping windows of 10 games (5 windows/player).
- No database or real-player data was accessed.

## 3. Training Data Availability

Artifact metadata records `artifacts\personalization_evaluation\window_predictions.csv`, 381 rows, and silhouette `0.2270300970054841`. The legacy source file exists, but a verified provenance manifest/input checksum is absent. Its rows were not read. Full training feature distributions and `FEATURE_DISTRIBUTION_COMPARISON.csv` are therefore NOT AVAILABLE and intentionally not produced. Artifact-stored `scaler.mean_`, `scale_`, and `var_` are available below but are not substitutes for training quantiles.

## 4. Feature Definitions and Construction

Training and Phase 6 both use the shared `aggregate_kmeans_features()` function over chronological, non-overlapping groups of 10 completed games:

- `win_rate` = count of `won` games / 10.
- `avg_guesses` = arithmetic mean of per-game Guess counts.
- `guess_variability` = population standard deviation (`pstdev`) of per-game Guess counts.
- `avg_guess_time_ms` = mean of available per-game means of observed `Guess.elapsed_ms`, in milliseconds; games without observed elapsed values do not contribute, and if no game has a value the feature is 0.
- `hint_game_rate` = count of games with one or more Hint / 10.

Both training and runtime feature order is `win_rate, avg_guesses, guess_variability, avg_guess_time_ms, hint_game_rate`.

The clean Parquet has game-level guess/hint counts and duration, but no per-Guess elapsed time. Phase 7.1 did not substitute game duration and used the shared zero fallback. Thus the formula matches while the input signal availability differs from training/gameplay history with observed Guess timing. The time feature contributes 79.29% of mean squared distance to the nearest centroid in this evaluation.

## 5. Artifact and Scaler

- SHA-256 before/after: `143dd89bb8a82e64ec0e1688ff6c090a7350ec7b84730958478d9dc1330326ef` / `143dd89bb8a82e64ec0e1688ff6c090a7350ec7b84730958478d9dc1330326ef` (identical).
- Artifact version: `2.0.0`; estimator: KMeans; clusters: 3; feature count: 5.
- KMeans inertia: 1132.701551; iterations: 12; algorithm: `lloyd`; n_init: `20`.
- Scaler: artifact `StandardScaler`, `transform()` only; refit: no.
- Non-finite scaler parameters: False; zero-variance scaler features: [].

| Feature | Scaler mean | Scale | Variance | Evaluation scaled mean | Scaled min | Scaled max | Scaled unique |
|---|---:|---:|---:|---:|---:|---:|---:|
| win_rate | 0.8299 | 0.1523 | 0.0232 | -0.4604 | -4.7922 | 1.1166 | 10 |
| avg_guesses | 4.3609 | 0.4856 | 0.2358 | 0.6757 | -3.8325 | 3.3757 | 34 |
| guess_variability | 1.2107 | 0.2277 | 0.0518 | -2.0566 | -5.3179 | 0.5913 | 47 |
| avg_guess_time_ms | 157298.6439 | 20792.2602 | 432318084.4544 | -7.5652 | -7.5652 | -7.5652 | 1 |
| hint_game_rate | 0.2055 | 0.1895 | 0.0359 | -1.0846 | -1.0846 | -1.0846 | 1 |

## 6. Centroids (Artifact-Scaled Space)

| Cluster | win_rate | avg_guesses | guess_variability | avg_guess_time_ms | hint_game_rate |
|---:|---:|---:|---:|---:|---:|
| 0 | 0.5318 | -0.2580 | -0.3828 | -0.5954 | -0.5296 |
| 1 | -1.1073 | 0.9841 | 0.0347 | 1.0418 | -0.1147 |
| 2 | 0.3165 | -0.6703 | 0.6538 | -0.1253 | 1.0924 |

## 7. Inference and Distance Results

Direct `model.predict()` matched nearest-centroid distance for all windows, and `PersonalizationService.predict()` matched the same labels. Model dimensions are 5 features by 3 centroids. No player IDs are emitted.

| Assigned cluster | Windows | Share | Mean nearest distance | Mean second-nearest distance | Mean margin |
|---|---:|---:|---:|---:|---:|
| ALL | 500 | 1.000 | 7.780067929934708 | 8.685407188909787 | 0.9053392589750795 |
| 0 | 500 | 1.000 | 7.780067929934708 | 8.685407188909787 | 0.9053392589750795 |
| 1 | 0 | 0.000 | — | — | — |
| 2 | 0 | 0.000 | — | — | — |

Distances are Euclidean in the transformed feature space expected by KMeans. The second-nearest distance exceeds the nearest distance by a mean margin of 0.9053. These distances diagnose the geometric assignment; they do not establish that input data is in-distribution.

## 8. Root Cause Hypotheses

See [ROOT_CAUSE_ANALYSIS.md](./ROOT_CAUSE_ANALYSIS.md) for the evidence matrix and additional evidence needed. Main findings:

- **CONFIRMED:** `avg_guess_time_ms` and `hint_game_rate` are constant zero in evaluation. Training scaler means are 157298.644 ms and 0.2055, respectively.
- **REJECTED for tested path:** scaler misuse, feature order mismatch, and runtime-vs-direct inference disagreement.
- **LIKELY:** distribution/feature-availability shift, especially elapsed-time signal; exact cause remains unconfirmed without verified training input.
- **UNCONFIRMED:** actual training cohort lineage, because model metadata lacks a training content hash/manifest.

## 9. Visualizations

All figures are labeled SYNTHETIC DATA and show sample size. No training-vs-evaluation overlay was created because the training feature rows are not provenance-verified.

- `figures/evaluation_feature_distributions.png`
- `figures/scaled_feature_distributions.png`
- `figures/centroid_distance_distributions.png`
- `figures/nearest_vs_second_centroid.png`
- `figures/centroid_comparison.png`
- `figures/pca_evaluation_and_centroids.png`

## 10. Tests

See `TEST_RESULTS.md` for actual command, counts and exit codes. Tests verify artifact loading, feature order, finite transforms, centroid dimensions, nearest-distance/model agreement, scaler non-refit, and artifact hash preservation.

## 11. Limitations and Conclusion

Evaluation is synthetic-only and generic synthetic provenance, not verified Synthetic V2.1 lineage. Two of five features are constant. The original training data cannot be compared safely, so training/evaluation quantiles and proven data shift are unavailable. No real-player conclusion is made.

**Conclusion: LIKELY distribution/feature-availability shift; not confirmed.** Evidence does not establish an artifact defect. No retraining is recommended from this diagnostic alone. Obtain a verified immutable training snapshot and a suitable synthetic evaluation set with observed Guess elapsed times and Hint variation before deciding whether an artifact change is warranted.

Safety: database accessed = false; real-player data used = false; scaler refit = false; artifact modified = false; gameplay modified = false.
