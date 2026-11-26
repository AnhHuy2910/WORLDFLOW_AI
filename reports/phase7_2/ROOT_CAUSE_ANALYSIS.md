# KMeans V2 Inference Collapse — Root Cause Analysis

## Summary

**Most likely cause: LIKELY distribution/feature-availability shift, not a demonstrated artifact defect.** The fixed artifact assigns all 500 windows to Cluster 0. Evaluation `avg_guess_time_ms` is constant at 0.000 ms because the clean Parquet has no per-guess `elapsed_ms`; the Phase 6 formula's no-observation fallback is zero. The artifact scaler was fit with mean 157298.644 ms and scale 20792.260 ms, so evaluation zero maps to mean z-score -7.565. `hint_game_rate` is also constant at zero while the artifact training scaler mean is 0.2055. The runtime predicts the same labels as direct model inference and the distances agree with nearest-centroid assignment.

The nearest-centroid squared-distance contribution is dominated by the absent elapsed-time signal (79.29% of mean squared distance). The original training CSV path is recorded in artifact metadata and the file exists, but there is no verified manifest or input content hash tying its current contents to this artifact. Training feature distributions are therefore **NOT AVAILABLE** and were not read. The training-generation source code intends synthetic V2.1 windows, while the evaluation manifest only certifies generic synthetic clean data.

## Hypothesis matrix

| Hypothesis | Evidence for | Evidence against | Status | Additional evidence needed |
|---|---|---|---|---|
| A. Training/evaluation distribution shift | All predictions collapse to Cluster 0; standardized eval feature means are `{"avg_guess_time_ms": -7.565249874935755, "avg_guesses": 0.6757322218982706, "guess_variability": -2.0566351560747864, "hint_game_rate": -1.0846290305960997, "win_rate": -0.4603764989862719}`. Two dimensions are constant. | No verified original training feature table to compare directly. | LIKELY | Recover original training matrix with a trusted manifest/hash and compare feature quantiles. |
| B. Feature construction mismatch | Evaluation lacks per-guess elapsed time; this feature becomes zero. It is a source-availability mismatch. | Feature formulas/order use shared Phase 6 `aggregate_kmeans_features()` for both training generator and Phase 7.1 evaluator. | LIKELY (availability only) | Verify training CSV exact lineage and source row-level elapsed-time availability. |
| C. Missing/constant features | `avg_guess_time_ms`: unique=1; `hint_game_rate`: unique=1; both constant zero. | None for this evaluation dataset. | CONFIRMED | A suitable synthetic evaluation set with observed Guess elapsed values and Hint variation, if available. |
| D. Incorrect scaler application | None. Scaler transform outputs finite values; runtime and direct model predictions match; artifact hash unchanged. | Existing scaler is used without fitting; distances and `model.predict()` agree. | REJECTED | None for the tested path. |
| E. Feature order mismatch | None. Runtime feature order is `win_rate, avg_guesses, guess_variability, avg_guess_time_ms, hint_game_rate`. | Artifact and runtime feature order match exactly; dimension is 5. | REJECTED | None for the tested path. |
| F. Unit mismatch (ms vs seconds) | The resulting zero time feature is far from the artifact training mean. | Code names and stores elapsed values in milliseconds in both training generator and Phase 6 aggregator; evaluator does not divide by 1000. This is missing signal, not evidence of unit conversion error. | REJECTED as unit conversion; missingness CONFIRMED | Verify original CSV values only after its lineage is established. |
| G. Training provenance mismatch | Artifact records 381 training rows and a legacy CSV source path; no manifest/hash is recorded. Eval manifest only says `source=synthetic`, not V2.1. | Training pipeline source code expects a CSV produced from players marked synthetic and games marked `synthetic-v2.1`. | UNCONFIRMED | An immutable training snapshot plus manifest/content hash and simulator lineage. |
| H. Window aggregation/temporal definition | Both paths use complete, chronological, non-overlapping 10-game windows and the same shared formulas. | Phase 7.1 generates 500 windows (5/player) from 50 completed games/player; no evidence of ordering or overlap defect. | REJECTED for formula/window-size; provenance remains unverified | Verify exact original training snapshot for full parity. |
| I. Artifact loading/runtime inference defect | None. Artifact loads, has 3 centroids and 5 features; direct predictions and runtime service agree for all windows. | `service.predict`, scaler transform, `model.predict`, and centroid distances agree. Artifact hash before/after is unchanged. | REJECTED for tested inference path | None for the tested path. |

## Distance evidence

- Nearest-centroid distance: mean 7.7801, median 7.4300, range [6.9943, 10.7140].
- Second-nearest distance mean: 8.6854; mean distance margin: 0.9053.
- Assigned distribution: {"0": 500}.
- Artifact training inertia: 1132.701551; it is not evaluation inertia.

| Feature | Mean squared contribution to nearest-centroid distance | Share |
|---|---:|---:|
| win_rate | 3.3140 | 5.41% |
| avg_guesses | 4.4916 | 7.33% |
| guess_variability | 4.5757 | 7.47% |
| avg_guess_time_ms | 48.5785 | 79.29% |
| hint_game_rate | 0.3081 | 0.50% |

Distances quantify how the evaluation points compare with stored centers, but a finite nearest centroid is not evidence of in-distribution inputs. Clustering quality metrics remain NOT EVALUATED because only one cluster is populated.

No artifact, source data, feature definition, gameplay policy, or database was changed.
