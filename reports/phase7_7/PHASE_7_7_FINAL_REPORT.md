# Phase 7.7 ? KMeans V2 audit

## Executive summary
**Overall decision: INCONCLUSIVE.** Artifact integrity and Phase 7.6 feature/metric reproduction pass. The 381-row training source cannot be authenticated to artifact bytes. The evaluation set is controlled synthetic data; modest separation and heuristic roles do not prove real-player behavior or Hint benefit. This was offline/read-only except new reports under this directory.

## Training lineage
**PARTIAL.** Artifact metadata names artifacts\personalization_evaluation\window_predictions.csv, claims 381 rows, seed 42, silhouette 0.2270300970054841. Trainer specifies the five features, StandardScaler, KMeans(3), random_state 42, n_init 20. Candidate CSV header contains username and player_id; only header was read. No rows/aggregates were read. Artifact has no input digest or manifest link. Original distribution, duplicate/missingness checks, and exact bytes are NOT AVAILABLE. No training comparison CSV created.

## Artifact and scaler
KMeans 2.0.0, 3 clusters, 5 features; centers finite, scaler means/scales finite and scales positive. Runtime sklearn 1.9.1; load warnings 0. SHA before/after 143dd89bb8a82e64ec0e1688ff6c090a7350ec7b84730958478d9dc1330326ef; expected match True. No refit/save.

## Centroids
Original feature units; IDs are not skill ranks.

| Feature | C0 | C1 | C2 |
|---|---:|---:|---:|
| win_rate | 0.91092 | 0.661261 | 0.878125 |\n| avg_guesses | 4.23563 | 4.83874 | 4.03542 |\n| guess_variability | 1.12357 | 1.21863 | 1.35959 |\n| avg_guess_time_ms | 144918 | 178959 | 154693 |\n| hint_game_rate | 0.105172 | 0.183784 | 0.4125 |

Artifact maps C1 to support, C2 to hint-heavy, C0 to hint-light. Training code assigns support by lowest training win rate and other roles by hint rate: an explicit heuristic, not external semantic validation. In Phase 7.6 synthetic profiles, C1 had lower win rate/more guesses and variability, C2 the highest hint rate, C0 the highest win rate/lowest hint rate.

Standardized centroid distances:
| Cluster | C0 | C1 | C2 |
|---|---:|---:|---:|
| C0 | 0.0000 | 2.6938 | 2.0354 |\n| C1 | 2.6938 | 0.0000 | 2.8226 |\n| C2 | 2.0354 | 2.8226 | 0.0000 |

C0/C2 are closest (2.035); C1 is farther from both. C1 has nearest-distance mean 2.434, below C0 3.156; it is not simply a farther-away outlier in this cohort. Cause/generalization remain unknown.

## Phase 7.6 profile and train comparison
Manifest-verified test-only snapshot has 370 feature rows; cluster counts: C0 157 (42.4%), C1 32 (8.6%), C2 181 (48.9%). Training-vs-evaluation distribution comparison is NOT AVAILABLE: source rows are identifier-bearing and exact linkage is absent. Scaler values alone are not authenticated source distribution evidence.

## Feature contribution and metrics
Mean squared nearest-centroid residual shares: avg_guesses 59.19%, variability 17.20%, elapsed time 9.90%, hint rate 9.80%, win rate 3.91%. Phase 7.2 time contribution was 79.29%; now time 9.90% and hint 9.80%. Descriptive distance decomposition, not causal importance.
Recomputed metrics exactly match stored values: silhouette 0.1754, Davies-Bouldin 1.4219, Calinski-Harabasz 107.96. Modest cohesion/separation; metrics do not measure gameplay benefit. Phase 7.6 fixed-assignment subsampling TV mean .0197/P95 .0413 is not refit stability.

## Hint and Phase 6
All clusters have supported strategy mappings; backend validates mapping/strategy and frontend promotes proactive hints. Journey owns actual difficulty; KMeans recommendation is not applied. Static Phase 6 path checks explicit production provenance, complete current Product Personalization consent, cutoff, completed qualifying games and ten-game windows; Research consent is not substituted. No DB/runtime integration was verified. Semantic suitability and real-player effects remain PARTIAL/unproven.

## Tests
76 passed, 0 failed, 0 skipped, 0 warnings; exit 0. Offline tests: Phase 7.1?7.5, Phase 7 evaluation and real-personalization unit tests. Not run: PostgreSQL/API integration, Phase 7.6 generator E2E, lazy-loading subprocess, full suite.

## Evidence boundaries
Confirmed: artifact/snapshot hashes, feature order, recomputed counts/metrics, finite parameters, offline tests. Likely: restored time/hint variation explains changed distance contributions. Unverified: human cluster meaning, causal Hint benefit, dictionary/generator cause. Missing: immutable training-data link, behavior labels/outcome evaluation, eligible real runtime evidence.

| Audit item | Status |
|---|---|
| Training data lineage | PARTIAL |
| Artifact integrity | PASS |
| Feature contract | PASS |
| Centroid interpretation | PARTIAL |
| Training/evaluation distribution comparison | NOT AVAILABLE |
| Cluster separation | PARTIAL |
| Cluster stability interpretation | PARTIAL |
| Hint strategy compatibility | PARTIAL |
| Phase 6 eligibility compliance | PARTIAL |
| Regression tests | PASS |

**Final decision: INCONCLUSIVE.** Evidence supports controlled offline follow-up, not real-player efficacy or production readiness. No retraining is proposed.

Charts: Six charts created; no original-training comparison chart.
