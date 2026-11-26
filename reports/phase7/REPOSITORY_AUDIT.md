# Phase 7 Repository Audit

Generated: 2026-11-25T03:39:42.218685+00:00 (UTC). This audit used filesystem metadata, declared manifests, source code, and saved metrics only. No database or `.env` was accessed.

## Existing and reusable

- Synthetic raw, clean, feature, split Parquet datasets and manifests exist under `data/`; all audited manifests identify `source=synthetic`.
- LR and RF player-holdout Spark ML models, metadata, validation metrics, and saved test metrics exist. Their task is win/loss prediction, not gameplay control.
- KMeans V2 artifact and Phase 6 feature builder exist. `pipelines/phase7_evaluation.py` is an offline evaluator for an authorized de-identified Phase 6 export.
- Reusable safeguards include `backend/services/real_personalization.py`, Phase 6 consent/provenance gates, `pipelines/evaluate_baseline_test.py`, and the current tests.

## Gaps and issues

- No verified Phase 6 real-player export or PostgreSQL export was available; real-player counts and evaluation remain NOT EVALUATED/BLOCKED.
- `data/raw/wordle.csv` exists without a verified manifest/license in this audit; its contents and row count were not read and it is quarantined.
- Existing personalization CSV outputs have direct identifier headers; their row contents were not read and they were excluded.
- No ExtraJeff dataset was found by the repository file inventory.
- PostgreSQL integration cannot run until an operator supplies and verifies the dedicated test DB process environment.

## Current run

The reproducible offline inventory and synthetic behavior audit is `pipelines/phase7_repository_audit.py`. It reads only explicitly enumerated local Parquet datasets with `source=synthetic`, never opens the database, and writes aggregate-only tables/figures.
