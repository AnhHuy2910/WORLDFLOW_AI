# Phase 7.1 Test Results

Execution date: 2026-11-25 (Asia/Saigon). Python: `.venv-model-v2`.

## Tests

Command:

```powershell
& .\.venv-model-v2\Scripts\python.exe -m pytest --noconftest -p no:cacheprovider --basetemp .pytest-temp/phase7_1 tests/test_phase7_1_kmeans_synthetic.py -q
```

Result: **6 passed, 0 failed, 0 skipped**, exit code 0. The suite covers source/provenance filtering, the shared Phase 6 feature order and 10-game windows, cluster metrics, profile outputs, player-level subsampling logic, single-cluster stability handling, invalid timestamps, aggregate-only outputs, real artifact inference, and unchanged artifact checksum.

Compile check used in-memory `compile()` (no `.pyc` output) for `pipelines/evaluate_kmeans_v2_synthetic.py` and `tests/test_phase7_1_kmeans_synthetic.py`: **PASS**, exit code 0.

## Actual evaluation command

```powershell
& .\.venv-model-v2\Scripts\python.exe -m pipelines.evaluate_kmeans_v2_synthetic --input-dir data/synthetic_clean_01 --output-dir reports/phase7_1
```

Result: exit code 0; 500 synthetic feature windows from 100 players; 7 figures. The existing artifact assigned every window to Cluster 0. Because only one cluster was populated, Silhouette, Davies–Bouldin, Calinski–Harabasz, evaluation inertia, and subsampling stability are **NOT EVALUATED**. No `STABILITY_RESULTS.csv` was emitted. Artifact SHA-256 before and after matched.

No database, `.env`, credentials, or real-player data were accessed. PostgreSQL tests and migrations were not run. No warnings were reported in this six-test group.
