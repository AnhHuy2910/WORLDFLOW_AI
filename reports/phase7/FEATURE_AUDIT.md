# Phase 7 Feature Audit

## Gameplay KMeans V2

Feature order is `win_rate`, `avg_guesses`, `guess_variability`, `avg_guess_time_ms`, `hint_game_rate`. Phase 6 shares the V2 aggregator with the synthetic builder; the artifact contract test checks the five names/order and inference on a fixed vector. The deployed KMeans preprocessing is the artifact's StandardScaler; no new scaling is applied by the evaluation pipeline. KMeans is an unsupervised segmentation model, not a win/loss classifier.

Real-player eligibility additionally requires production provenance, current Product Personalization consent with complete coverage, post-grant game start, pre-cutoff game end, completed game, and at least 10 eligible games. Research consent is not a substitute. These rules are covered by Phase 6 unit tests; PostgreSQL behavior is BLOCKED here.

## Available local feature tables

The local feature/split data manifests say SYNTHETIC. The 62-predictor baseline features belong to the LR/RF outcome-prediction task and are not KMeans' five gameplay features. No privacy-safe, source-verified synthetic V2.1 window table is available for a fresh cluster evaluation. Legacy window CSVs were excluded because their headers include direct identifiers. Therefore cluster validity on an eligible window dataset is NOT EVALUATED.

## Data quality

Synthetic clean aggregate checks: 5000 rows, 0 invalid rows under the audited constraints. Missing feature-value and chronology rules are documented in the Phase 6 builder; no real history was available for end-to-end validation.
