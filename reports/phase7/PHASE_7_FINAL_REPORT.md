# WordFlow AI — Phase 7 Final Report

**Execution date:** 2026-11-25 (Asia/Saigon)  
**Overall status:** **PARTIAL / NOT READY TO CLOSE**. Offline synthetic audit, behavioral summaries, existing model-metric review, and selected offline tests completed. Real-player and PostgreSQL evidence was not available and was not fabricated.

## 1. Executive Summary

Phase 7 deliverables were produced using local, manifest-certified synthetic Parquet data and already-saved aggregate model metrics. The offline audit processed 5,000 synthetic game rows from 100 synthetic players; its declared quality checks found 0 invalid rows. Ten source-labeled synthetic figures were generated. Existing saved Logistic Regression (LR) and Random Forest (RF) holdout metrics were documented but not rerun. The KMeans V2 artifact passed the existing artifact-contract inference test in the selected regression group, but cluster validity was not evaluated because there was no suitable privacy-safe V2.1 window dataset. No real-player export or PostgreSQL integration run was available.

No database, `.env`, credential, or player-level output was accessed. No model artifact, source dataset, or gameplay behavior was changed.

## 2. Project Overview

The evaluated architecture separates three tasks:

- LR and RF predict win/loss from the synthetic `player_holdout_temporal` experiment.
- KMeans V2 segments behavior using five KMeans features and informs Hint strategy.
- Journey remains authoritative for game difficulty.

The offline Phase 7 evaluator is `pipelines/phase7_evaluation.py`. The local inventory and synthetic descriptive analysis are reproducible with `pipelines/phase7_repository_audit.py`.

## 3. Data Sources

| Source | Classification | Use in this report |
|---|---|---|
| `synthetic_raw_01`, `synthetic_raw_02`, `synthetic_clean_01`, `synthetic_features_01`, `synthetic_split_01` | Synthetic, per local manifests | Inventory; `synthetic_clean_01` used for aggregate quality and behavior analysis |
| LR/RF holdout `test_metrics.json` | Synthetic, existing saved result | Read-only metric reporting; not rerun |
| `data/raw/wordle.csv` | Unknown/unverified | File metadata only; contents not read; quarantined pending provenance/license verification |
| Legacy personalization evaluation CSVs | Synthetic or unverified legacy, direct identifier headers | Filenames/size only; rows not read and outputs excluded |
| PostgreSQL exports | Not available | No connection attempted; blocked |
| ExtraJeff data | Not found in repository inventory | Not available |
| Approved Phase 6 de-identified real export | Not found | Real-player evaluation not run |

## 4. Dataset Inventory

The local Parquet inventory was read from file metadata/schema. Player counts were counted only for manifest-certified synthetic datasets; identifiers were not written to reports.

| Dataset | Source | Rows | Players | Columns | Files | Bytes |
|---|---|---:|---:|---:|---:|---:|
| `synthetic_raw_01` | Synthetic | 5,000 | 100 | 11 | 1 | 283,295 |
| `synthetic_raw_02` | Synthetic | 5,000 | 100 | 11 | 1 | 283,559 |
| `synthetic_clean_01/player_game` | Synthetic | 5,000 | 100 | 19 | 32 | 622,073 |
| `synthetic_features_01/player_game_features` | Synthetic | 5,000 | 100 | 76 | 29 | 1,316,227 |
| `synthetic_split_01/training_data` | Synthetic | 5,000 | 100 | 78 | 6 | 659,518 |
| LR holdout saved metrics | Synthetic | 70 test rows | 10 holdout players | 62 predictors | 2 metadata/metric files | 1,890 |
| RF holdout saved metrics | Synthetic | 70 test rows | 10 holdout players | 62 predictors | 2 metadata/metric files | 12,609 |

The 5,000-row Parquet datasets are different processing stages over the synthetic cohort; they must not be summed as independent games. Saved LR/RF test counts are also artifacts from the same synthetic experiment, not extra games.

Detailed inventory: [data_inventory.csv](./data_inventory.csv). Provenance summary: [provenance_audit.csv](./provenance_audit.csv).

## 5. Data Quality

For `synthetic_clean_01/player_game` only: 5,000 total rows, 5,000 valid under the implemented audit rules, 0 invalid, 1,201 missing cells, 0 duplicate full rows, 100 players, and 5,000 unique games. Checks include difficulty range, status, guess/hint bounds, timestamp presence/order, nonnegative duration, target labels, and duplicate keys. These are aggregate checks; no row-level correction was made.

The quality rules are implemented in `quality_summary()` in `pipelines/phase7_repository_audit.py`. Invalid/missing counts for real data are NOT AVAILABLE. This audit does not establish that all source columns are semantically valid beyond the listed rules.

See [data_quality.csv](./data_quality.csv) and [synthetic_data_quality.json](./tables/synthetic_data_quality.json).

## 6. Provenance Audit

All five audited Parquet stages carry manifests declaring `source=synthetic`. No missing marker was reclassified as real. Browser/test and PostgreSQL source data were not analyzed. The raw word list has no verified provenance/license in this audit and remains quarantined. Legacy personalization CSVs were excluded because their headers contain direct identifiers; no rows were read. Real-player eligibility is not established by `Event.source` or absence of a simulator marker; it requires the approved Phase 6 export contract and evidence.

See [provenance_audit.csv](./provenance_audit.csv).

## 7. Data Processing Pipeline

The audit script enumerates known local Parquet datasets, reads manifests and Parquet metadata, and processes only `synthetic_clean_01` after verifying its synthetic manifest. It emits aggregate-only CSV/JSON, Markdown, and charts under this directory. It does not connect to a database, read `.env`, consume legacy identifier CSV rows, or overwrite source data.

The real evaluator accepts only the strict offline export contract in [INPUT_CONTRACT.md](./INPUT_CONTRACT.md). It does not connect to PostgreSQL. No real export was available, so it was not run on real data.

## 8. Feature Engineering

KMeans V2 expects, in order: `win_rate`, `avg_guesses`, `guess_variability`, `avg_guess_time_ms`, `hint_game_rate`. Phase 6 reuses the established aggregation logic and applies the artifact's `StandardScaler`; no new scaler or feature formula was introduced. Real eligibility requires explicit real provenance, current Product Personalization consent and complete coverage, completed post-grant games ending before cutoff, and at least 10 eligible games. Research consent does not qualify.

The KMeans artifact-contract test passed in the selected regression group and checks the exact feature order and returned policy fields. A fresh feature-window parity audit on real history and a cluster-validity evaluation were NOT RUN because no approved real export or eligible privacy-safe V2.1 windows were available. Legacy prediction CSVs were excluded.

See [FEATURE_AUDIT.md](./FEATURE_AUDIT.md).

## 9. Technology Stack

The repository implementation uses Python, PyArrow/Pandas for offline Parquet analysis, Matplotlib for figures, pytest for tests, Spark ML for saved LR/RF modeling, and the existing scikit-learn/joblib KMeans artifact for gameplay segmentation. This task did not install packages or change dependencies.

## 10. Logistic Regression

Existing saved synthetic `player_holdout_temporal` Test result; 70 rows and 10 held-out players. Threshold 0.55 was selected from Validation. Metrics were read from `data/synthetic_baseline_player_holdout_01/test_metrics.json`; evaluator was not rerun.

| PR-AUC | ROC-AUC | Accuracy | Precision | Recall | F1 | TP/TN/FP/FN |
|---:|---:|---:|---:|---:|---:|---|
| 0.956762 | 0.861111 | 0.800000 | 0.857143 | 0.888889 | 0.872727 | 48 / 8 / 8 / 6 |

## 11. Random Forest

Existing saved synthetic `player_holdout_temporal` Test result; 70 rows and 10 held-out players. Threshold 0.60 was selected from Validation. Metrics were read from `data/synthetic_baseline_player_holdout_rf_01/test_metrics.json`; evaluator was not rerun.

| PR-AUC | ROC-AUC | Accuracy | Precision | Recall | F1 | TP/TN/FP/FN |
|---:|---:|---:|---:|---:|---:|---|
| 0.950549 | 0.848380 | 0.800000 | 0.870370 | 0.870370 | 0.870370 | 47 / 9 / 7 / 7 |

These are synthetic holdout metrics. They do not demonstrate performance on real players and neither model is used to control gameplay.

## 12. KMeans V2

The existing artifact is `artifacts/wordflow_personalization_v2.joblib`. It is a three-cluster KMeans model with StandardScaler and the five-feature contract above. Existing artifact inference/contract testing passed in the selected regression suite. No artifact was modified or retrained.

No silhouette, inertia, centroid profile, cluster stability, or cluster-size report was computed in this Phase 7 audit: there was no safe, provenance-verified eligible window dataset. Status: **NOT EVALUATED — INSUFFICIENT ELIGIBLE DATA**.

## 13. Model Evaluation

LR/RF use classification metrics on their saved synthetic holdout results. KMeans is unsupervised and has no classification labels; classification metrics are inapplicable. The saved LR/RF results were not recalculated, and the KMeans model was not evaluated on substitute data.

See [model_metrics.csv](./model_metrics.csv) and [MODEL_EVALUATION.md](./MODEL_EVALUATION.md).

## 14. Behavioral Analytics

Source: `synthetic_clean_01/player_game`, manifest as-of 2026-11-02T16:59:59Z. Descriptive valid sample: 5,000 games and 100 synthetic players. Outcomes: 3,799 wins, 1,201 losses, 0 abandoned. Completed-game win rate: 0.7598. Mean/median guesses: 4.689 / 5.000. Mean/median duration: 10.569 / 10.565 minutes. Games with Hint: 0.0000; mean hints/game: 0.0000. Games/player: mean 50, median 50, min 50, max 50. Difficulty counts: Level 1 988; Level 2 1,059; Level 3 1,002; Level 4 988; Level 5 963.

The synthetic source contains no Hint usage, so Hint/outcome comparison is unavailable for a used-Hint group. Retention is unavailable without validated cohort observation. Difficulty/outcome and guess-count/duration summaries are descriptive, non-causal synthetic associations; Pearson r for guess count and duration is 0.7827. None is evidence of human behavior.

See [BEHAVIORAL_ANALYSIS.md](./BEHAVIORAL_ANALYSIS.md) and [synthetic_behavior.json](./tables/synthetic_behavior.json).

## 15. Personalization Evaluation

Real-player personalization results, eligibility funnel, cluster distribution, strategy distribution, fallback rate, and Hint effect: **NOT EVALUATED**. No consent-gated, provenance-verified real export was present. PostgreSQL integration behavior is BLOCKED/NOT RUN because safe process environment variables for the dedicated test database were absent. The existing evaluator preserves the Phase 6 gates and uses KMeans only for role/Hint strategy; Journey controls difficulty.

No `personalization_metrics.csv` was fabricated because there are no valid real-player aggregate metrics. See [PERSONALIZATION_EVALUATION.md](./PERSONALIZATION_EVALUATION.md).

## 16. Consent and Privacy

Research and Product Personalization consent remain separate. Product Personalization requires its own current grant and complete coverage; missing/incomplete coverage, withdrawal, unknown provenance, synthetic/test source, or fewer than 10 completed eligible games must use the existing fallback. Re-grant resets the eligible period. Reports contain aggregate synthetic statistics only. Direct-identifier legacy CSVs were excluded without reading their rows. No player-level predictions or mappings were emitted.

## 17. Visualizations

Ten PNG files were generated from synthetic data. Every chart title is labeled SYNTHETIC and includes sample size. Charts are not real-player evidence:

- [Games per player](./figures/games_per_player.png)
- [Game outcomes](./figures/win_loss_distribution.png)
- [Player win-rate distribution](./figures/win_rate_distribution.png)
- [Guess count](./figures/guess_distribution.png)
- [Game duration](./figures/duration_distribution.png)
- [Difficulty](./figures/difficulty_distribution.png)
- [Hint usage](./figures/hint_usage_distribution.png)
- [Hint use vs win rate](./figures/hint_vs_win_rate.png)
- [Guess count vs win rate](./figures/guess_vs_win_rate.png)
- [Behavior trends](./figures/behavioral_trends.png)

Because this synthetic dataset has zero Hint use, the Hint comparison has no exposed-Hint cohort and must not be interpreted as an effect estimate.

## 18. Testing Results

| Test group | Result |
|---|---|
| Phase 7 offline audit/evaluator tests | 12 passed, 0 failed, 0 skipped; exit 0 |
| Phase 6 personalization/consent/evidence unit regression | 78 passed, 0 failed, 0 skipped, 3 deprecation warnings; exit 0 |
| PostgreSQL safety pure-unit tests | 8 passed, 0 failed, 0 skipped; exit 0 |
| Offline audit/behavior run | 5,000 synthetic rows, 100 synthetic players, 0 invalid rows, 10 figures; exit 0 |
| PostgreSQL integration / Alembic migration tests | BLOCKED / NOT RUN |
| Full repository suite / Spark pipelines | NOT RUN |
| Real-player inference | NOT RUN |

Exact commands, warnings, initial temporary-directory issue, and reason PostgreSQL was blocked are in [TEST_RESULTS.md](./TEST_RESULTS.md). The test correction in `tests/test_phase7_evaluation.py` fixes an inconsistent fixture (a loss was asserted as a win); it does not alter product behavior.

## 19. Limitations

- No approved de-identified real-player export.
- No safe PostgreSQL test connection supplied; DB integration and migration behavior remain unverified here.
- KMeans cluster validity and real feature parity remain unmeasured on eligible real data.
- Synthetic clean data has zero Hint usage and no abandoned games.
- Retention and causal effectiveness are not measurable from this dataset.
- LR/RF metrics are persisted earlier results, not fresh Phase 7 runs.
- `data/raw/wordle.csv` provenance/license was not verified and the file remains quarantined.

## 20. Risks

Treating synthetic results as real-player evidence, using legacy ID-bearing CSVs, bypassing consent/provenance gates, or interpreting observational associations as causal would invalidate conclusions and could expose personal data. Do not run PostgreSQL tests until an operator verifies the dedicated test target and supplies process-scoped credentials securely. Do not use `wordflow` or `wordflow_hint_e2e`.

## 21. Recommendations

1. Produce an authorized de-identified Phase 6 export through the consent/provenance-gated path and validate its manifest before analysis.
2. Securely configure and independently verify a dedicated PostgreSQL test target before integration tests; never reuse a source database.
3. Re-run the offline Phase 7 suite and PostgreSQL integration suite after the target is verified.
4. Obtain enough eligible players/windows for cluster stability analysis; do not substitute LR/RF data or unverified legacy CSVs for KMeans windows.
5. Design controlled evaluation before making claims about personalization effectiveness.
6. Verify license/provenance of the quarantined raw word list before any future use.

## 22. Phase 7 Completion Status

| Workstream | Status | Evidence |
|---|---|---|
| Repository/data inventory | PARTIAL | Local synthetic Parquet and saved artifacts inventoried; PostgreSQL exports absent |
| Synthetic data quality | PASS for implemented checks | 5,000 rows, 0 invalid under stated rules |
| Real provenance/quality | BLOCKED | No approved real export and no database connection |
| Synthetic behavioral analysis and figures | PASS, synthetic-only | 5,000 games, 100 players, 10 labeled charts |
| LR/RF metrics | PARTIAL | Existing saved synthetic Test results documented; not rerun |
| KMeans artifact contract | PASS for selected unit inference test | Exact feature order and prediction contract test passed |
| KMeans cluster evaluation | NOT EVALUATED | No suitable privacy-safe V2.1 windows |
| Personalization evaluation on real players | NOT EVALUATED | No eligible export; DB integration blocked |
| Offline tests | PASS | 12 + 78 + 8 passed in selected groups |
| PostgreSQL regression / full suite | BLOCKED / NOT RUN | `DATABASE_URL` and `TEST_DATABASE_URL` absent from process environment; full suite not run |

**Conclusion: Phase 7 is not ready to close as a real-player evaluation phase.** The offline synthetic deliverables and selected code tests are complete, but real-player evaluation and PostgreSQL verification remain blocked. No effectiveness claim is made.
