# Phase 7 Test Results

Execution date: 2026-11-25 (Asia/Saigon). Python: `.venv-model-v2`.

## Commands and results

| Group | Command | Result | Exit code |
|---|---|---:|---:|
| Phase 7 offline audit/evaluator tests | `& .\.venv-model-v2\Scripts\python.exe -m pytest --noconftest -p no:cacheprovider --basetemp .pytest-temp/phase7-stabilization tests/test_phase7_repository_audit.py tests/test_phase7_evaluation.py -q` | 12 passed, 0 failed, 0 skipped | 0 |
| Phase 6 personalization/consent/evidence unit regressions | `& .\.venv-model-v2\Scripts\python.exe -m pytest -p no:cacheprovider tests/test_real_personalization.py tests/test_hint_personalization.py tests/test_personalization_lazy.py tests/test_rules.py tests/test_consent_service_unit.py tests/test_evidence_service_unit.py -q` | 78 passed, 0 failed, 0 skipped; 3 deprecation warnings | 0 |
| PostgreSQL safety pure-unit tests | `& .\.venv-model-v2\Scripts\python.exe -m pytest --noconftest -p no:cacheprovider tests/test_postgres_safety.py -q` | 8 passed, 0 failed, 0 skipped | 0 |
| Offline repository audit and synthetic analysis | `& .\.venv-model-v2\Scripts\python.exe -m pipelines.phase7_repository_audit --project-root . --output-dir reports/phase7` | 5,000 synthetic games, 100 synthetic players, 0 invalid rows under audit rules, 10 PNG figures generated; database/real-player data not accessed | 0 |

Commands are shown without credentials. `DATABASE_URL` and `TEST_DATABASE_URL` were absent from the process environment; no `.env` was read. Therefore PostgreSQL integration tests and migration tests were **BLOCKED / NOT RUN**. Databases `wordflow`, `wordflow_hint_e2e`, and `wordflow_phase5_test` were not contacted.

The first Phase 7 pytest attempt used the host temporary directory and encountered three filesystem access errors creating pytest temporary directories. It also exposed a stale abandonment test fixture whose second game was a loss while the assertion expected a win. The test fixture was corrected to use a winning game, and the group was rerun with a project-local `--basetemp`; the final result is 12 passed.

Warnings in the 78-test group:

- Starlette/AnyIO deprecated `BlockingPortal` alias.
- FastAPI `on_event` deprecation at `backend/main.py` startup hook (reported at both application and framework layers).

These are deprecation notices, not test failures. Full repository suite, PostgreSQL integration, Alembic upgrade/downgrade, Spark data pipeline reruns, and real-player inference were not run.
