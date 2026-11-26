# Phase 7 Model Evaluation

## LR and RF

The table below reports existing saved Test metrics from `player_holdout_temporal` artifacts, not metrics rerun during this Phase 7 execution. Dataset is synthetic; each saved Test has 70 rows and 10 holdout players. Thresholds were selected from Validation (LR 0.55, RF 0.60), not Test. Values are from the existing JSON metrics files; no training, retuning, Test inference, or artifact overwrite occurred.

| Model | Task | Dataset | PR-AUC | ROC-AUC | F1 | Status |
|---|---|---|---:|---:|---:|---|
| Logistic Regression | win/loss classification | SYNTHETIC player_holdout_temporal | 0.9567622451311909 | 0.8611111111111113 | 0.8727272727272727 | EXISTING SAVED TEST RESULT; NOT RERUN IN PHASE 7 |
| Random Forest | win/loss classification | SYNTHETIC player_holdout_temporal | 0.9505490926821736 | 0.8483796296296297 | 0.8703703703703703 | EXISTING SAVED TEST RESULT; NOT RERUN IN PHASE 7 |
| KMeans V2 | unsupervised segmentation | SYNTHETIC V2.1 eligible windows | None | None | None | NOT EVALUATED: no privacy-safe, provenance-verified V2.1 window dataset available |

LR/RF are outcome models and are not connected to gameplay.

## KMeans V2

KMeans does not have ground-truth labels; classification metrics are inapplicable. Fresh Silhouette/centroid/stability metrics are NOT EVALUATED because a privacy-safe, provenance-verified V2.1 feature-window dataset was unavailable. No synthetic baseline dataset was substituted for real-player evaluation.
