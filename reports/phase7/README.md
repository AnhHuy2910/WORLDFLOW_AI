# Phase 7 reproducible commands

Run from repository root with `.venv-model-v2` activated or its Python executable.

## Offline local audit and synthetic behavioral analysis

```powershell
& .\.venv-model-v2\Scripts\python.exe -m pipelines.phase7_repository_audit --project-root . --output-dir reports/phase7
```

This reads only explicitly enumerated synthetic Parquet/manifests and saved aggregate model metrics. It does not read `.env`, connect to PostgreSQL, or open legacy identifier CSV contents. It writes aggregate CSV/JSON, Markdown reports, and synthetic-labeled figures under `reports/phase7`.

## Real-player export evaluation

```powershell
& .\.venv-model-v2\Scripts\python.exe -m pipelines.phase7_evaluation --input-dir <authorized-deidentified-phase6-export> --output-dir reports/phase7/real_evaluation
```

Requires the strict Phase 6 offline export contract described in `INPUT_CONTRACT.md`; never point it at a database dump or legacy export. Real evaluation is not available until an authorized de-identified export exists.

## Model test metrics

Existing LR/RF player-holdout test results are read from their saved `test_metrics.json`; this report command does not rerun or overwrite them. Retraining/evaluation commands are documented in `pipelines/train_baseline.py` and `pipelines/evaluate_baseline_test.py`, but require deliberate approval because they write model evaluation artifacts.

## Tests

```powershell
& .\.venv-model-v2\Scripts\python.exe -m pytest --noconftest -p no:cacheprovider tests/test_phase7_repository_audit.py tests/test_phase7_evaluation.py -q
& .\.venv-model-v2\Scripts\python.exe -m pytest -p no:cacheprovider tests/test_real_personalization.py tests/test_hint_personalization.py tests/test_personalization_lazy.py -q
```

PostgreSQL tests use `tests/conftest.py`, require explicit `DATABASE_URL` and `TEST_DATABASE_URL`, and must only run after verifying a dedicated test database. They perform UUID-schema migration and cleanup. They were not run in the current audit.

Outputs: `data_inventory.csv`, `data_quality.csv`, `provenance_audit.csv`, `model_metrics.csv`, `personalization_metrics.csv` (only when aggregate results are available), `tables/`, and `figures/`. Synthetic and real outputs must remain separate.
