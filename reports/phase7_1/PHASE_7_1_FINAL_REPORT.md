# Phase 7.1 — KMeans V2 Cluster Evaluation (Synthetic Only)

Generated at 2026-11-25T04:28:43.117459+00:00 (UTC). **Overall: PARTIAL**. This is an evaluation of the existing fixed artifact on synthetic clean data; it is not evidence of real-player effectiveness.

## 1. Executive Summary

The existing artifact loaded and inferred 500 non-overlapping feature windows from 100 synthetic players. 1 of its 3 clusters received predictions. Cluster validity metrics are **NOT EVALUATED: fewer than two populated clusters or insufficient samples** because at least two clusters were not populated. The source has no per-guess elapsed times and no Hint usage; Phase 6's no-observation time fallback of zero was preserved, making both `avg_guess_time_ms` and `hint_game_rate` constant. This input collapse may reflect a distribution mismatch with the artifact training population; this audit alone cannot determine the cause. No conclusion that KMeans V2 is behaviorally good or useful is supported by this sample.

## 2. Dataset Provenance

- Dataset: `data/synthetic_clean_01/player_game`; manifest declares `source=synthetic`, `stage=clean`, dataset `player_game`.
- Manifest as-of: `2026-11-02T16:59:59+00:00`; input manifest SHA-256: `5d933236dbb34f0747733ccaba6d254343a2e559b47ab067b0e0495897092793`.
- Provenance scope is generic synthetic clean data; this report does not claim exact Synthetic V2.1 simulator lineage.
- Rows: 5000; players with eligible windows: 100.
- No real, browser/test, unknown-provenance or database rows were used.

## 3. Data Quality

| Check | Count |
|---|---:|
| Input rows | 5000 |
| Valid completed games used | 5000 |
| Rejected rows | 0 |
| Duplicate game rows | 0 |
| Missing/invalid timestamps | 0 |
| Invalid duration | 0 |
| Invalid difficulty | 0 |
| Invalid guess count | 0 |
| Invalid Hint count | 0 |

No source records were changed. Feature-level missingness, finiteness, negative values, ranges, and descriptive IQR outliers are in `DATA_QUALITY.csv`.

## 4. Feature Engineering

Windows use 10 completed (`won`/`lost`) games per player, sorted chronologically by start time and game ID, non-overlapping. The shared Phase 6 `aggregate_kmeans_features()` computes the feature vector and the exact artifact order is win_rate, avg_guesses, guess_variability, avg_guess_time_ms, hint_game_rate. No scaler was fit: the existing artifact StandardScaler transforms the evaluation matrix.

The source does not contain per-guess `elapsed_ms`; therefore game duration was not substituted. The Phase 6 no-observation rule produces `avg_guess_time_ms=0`. Every source Hint count is zero, so `hint_game_rate=0` for all windows. These dimensions provide no separation signal in this sample. Feature minima/maxima and missingness are listed in `DATA_QUALITY.csv`.

## 5. Artifact Information

- Path: `artifacts/wordflow_personalization_v2.joblib`
- Version: `2.0.0`
- Estimator: `KMeans`, 3 clusters.
- Preprocessor: `StandardScaler`; transform only.
- Feature count/order: 5 / `win_rate, avg_guesses, guess_variability, avg_guess_time_ms, hint_game_rate`.
- SHA-256 before and after: `143dd89bb8a82e64ec0e1688ff6c090a7350ec7b84730958478d9dc1330326ef` / `143dd89bb8a82e64ec0e1688ff6c090a7350ec7b84730958478d9dc1330326ef`; identical.
- Artifact modified: no. Gameplay modified: no.

## 6. Inference Results

The real runtime `PersonalizationService.predict()` was used for all 500 windows. There are 5 to 5 windows per player, all complete. 500 windows were assigned to the single populated Cluster 0 in this run. Output IDs are technical cluster labels; no invented skill names are assigned. No player identifier is emitted.

## 7. Clustering Metrics

Metric status: **NOT EVALUATED: fewer than two populated clusters or insufficient samples**. If calculable, metrics use features transformed by the saved scaler; no scaler/model is fitted on this evaluation sample.

- silhouette_score: NOT EVALUATED
- davies_bouldin_index: NOT EVALUATED
- calinski_harabasz_index: NOT EVALUATED
- evaluation_inertia_scaled_space: NOT EVALUATED
- artifact_training_inertia: 1132.701551132489

Silhouette ranges from -1 to 1: values nearer 1 indicate better separation, near 0 indicate overlapping/boundary samples, and negative values suggest some points may be closer to another cluster. Davies–Bouldin is generally lower-is-better; Calinski–Harabasz is generally higher-is-better for comparable data/cluster settings. Neither is a standalone acceptance criterion. `artifact_training_inertia` is the estimator's stored training value; `evaluation_inertia_scaled_space` is separately computed for this sample using the artifact scaler and centers.

## 8. Cluster Distribution

| Cluster | Existing role mapping | Windows | Players represented* | Share |
|---:|---|---:|---:|---:|
| 0 | high_performance_hint_light | 500 | 100 | 100.00% |

*Player counts across clusters are non-additive: one synthetic player may have windows assigned to more than one cluster. The largest/smallest cluster shares are descriptive and do not prove quality.

## 9. Cluster Profiles

| Cluster | Players | Windows | Avg duration (min) | win_rate | avg_guesses | guess_variability | avg_guess_time_ms | hint_game_rate |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 0 | 100 | 500 | 10.569 | 0.7598 | 4.6890 | 0.7425 | 0.0000 | 0.0000 |

Values are window-level means. `avg_guess_time_ms` and `hint_game_rate` are constant zero due to the source limitations above. Game duration is descriptive only and is not a KMeans input feature. Cluster role mapping is the existing artifact metadata, not a newly inferred ability label.

## 10. Cluster Stability

**NOT EVALUATED.** The full evaluation sample has fewer than two populated clusters; subsample composition stability would be uninformative. The fixed artifact predicts only one populated cluster, so a zero-distance result would be tautological, not evidence of cluster stability.

## 11. Visualizations

All charts are synthetic-labeled, show sample size, and contain no player IDs:

- `figures/cluster_distribution.png`
- `figures/win_rate_by_cluster.png`
- `figures/avg_guesses_by_cluster.png`
- `figures/guess_variability_by_cluster.png`
- `figures/game_duration_by_cluster.png`
- `figures/hint_rate_by_cluster.png`
- `figures/pca_2d_clusters.png`

The Hint-rate plot explicitly marks that all observed Hint counts are zero. PCA is only a two-dimensional visualization of artifact-scaled features and does not replace the five-dimensional model input.

## 12. Automated Tests

**6 passed, 0 failed, 0 skipped; exit code 0.** The isolated group includes in-memory fixtures, actual artifact inference, aggregate-only report generation, and artifact checksum preservation. Exact command: `& .\.venv-model-v2\Scripts\python.exe -m pytest --noconftest -p no:cacheprovider --basetemp .pytest-temp/phase7_1 tests/test_phase7_1_kmeans_synthetic.py -q`. See `TEST_RESULTS.md` for compile and evaluator command results.

## 13. Limitations

- This clean dataset's manifest certifies synthetic provenance but not a specific simulator cohort lineage.
- No `Guess.elapsed_ms` values are available, and no game used a Hint; two of five features are constant.
- Repeated windows from the same player are correlated. Subsampling stability was not evaluated because the full-sample predictions contained only one populated cluster.
- Synthetic behavior does not validate real-player segment quality, consent integration, or Hint effectiveness.
- No retraining, threshold changes, model replacement, or gameplay change occurred.

## 14. Recommendations

1. Treat the result as a synthetic diagnostic only.
2. For a later artifact-level evaluation, use a provenance-verified window dataset with observed per-Guess elapsed times and actual Hint variation, while preserving the exact five-feature contract.
3. Evaluate real-player windows only through the approved consent/provenance export path, with sufficient independent players and privacy review.
4. Do not change model or gameplay policy based on this analysis alone.

## 15. Final Status

**PARTIAL — synthetic artifact evaluation completed; evidence is insufficient to conclude KMeans V2 is fit for real-player personalization.**

Safety: real-player data used = False; database accessed = False; artifact modified = False; gameplay modified = False.
