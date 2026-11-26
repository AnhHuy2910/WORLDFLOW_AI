# Test Execution Report

## Safety review before execution

- Pytest configuration in `pyproject.toml` sets `testpaths = ["tests"]`.
- `tests/conftest.py` defines a `database` fixture. It reads only process environment values for `DATABASE_URL` and `TEST_DATABASE_URL`, validates the test target before connecting, creates a UUID-named schema, applies Alembic migrations, and drops that schema afterward.
- The `client` fixture depends on `database`. API, migration, consent, restart, and PostgreSQL personalization tests using `client`/`database` can create schemas and write rows. They were classified as unsafe for this audit and NOT RUN — SAFETY.
- The test fixture changes the test process's Pydantic settings source to disable `.env` loading. This audit did not open or print `.env`.
- Offline unit tests use mocks, in-memory SQLite, pure logic, or the local model artifact; these were selected only after inspecting their setup.

## Executed commands

The first system-Python attempt failed before test collection because the system interpreter lacked Alembic:

```powershell
python -m pytest -p no:cacheprovider -q tests\test_rules.py ...
```

Result: **NOT RUN** — `ModuleNotFoundError: No module named 'alembic'`.

Using the project virtual environment, the selected safe test set was run:

```powershell
.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider -q `
  tests\test_rules.py `
  tests\test_postgres_safety.py `
  tests\test_personalization_lazy.py `
  tests\test_consent_service_unit.py `
  tests\test_evidence_service_unit.py `
  tests\test_real_personalization.py `
  tests\test_hint_personalization.py
```

Result: **85 passed, 1 failed, 3 warnings**. No PostgreSQL fixture was requested. The single failure was `test_postgres_safety.py::test_environment_validation_uses_explicit_mapping_only`: it asserts that `backend.config` is absent from `sys.modules`, but the shared `tests/conftest.py` imports `backend.config` before test execution.

The same safe set was rerun excluding that specific test:

```powershell
.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider -q `
  tests\test_rules.py `
  tests\test_postgres_safety.py `
  tests\test_personalization_lazy.py `
  tests\test_consent_service_unit.py `
  tests\test_evidence_service_unit.py `
  tests\test_real_personalization.py `
  tests\test_hint_personalization.py `
  -k "not test_environment_validation_uses_explicit_mapping_only"
```

Result: **85 passed, 1 deselected, 3 warnings**.

Warnings observed: Starlette `BlockingPortal` deprecation and FastAPI `@app.on_event` deprecation. These warnings were not modified in this audit.

## Tests and checks not run

| Check | Result | Reason |
|---|---|---|
| Full pytest suite | NOT RUN — SAFETY | Includes PostgreSQL fixtures that create/drop schemas, run migrations, and write test records. |
| `test_api.py`, consent/PostgreSQL integration, `test_restart.py`, PostgreSQL KMeans tests | NOT RUN — SAFETY | Use `database`/`client` fixture or PostgreSQL-specific behavior. |
| `tests/test_frontend_hint_strategy.cjs` | NOT AVAILABLE | Node.js is not installed/available in this environment. |
| Frontend package-manager tests | NOT AVAILABLE | No frontend `package.json` was found. |
| Browser automation / live website | NOT RUN — SAFETY | Could hit an application backed by the prohibited live database; no isolated browser deployment was supplied. |
| Production DB revision/schema comparison | NOT RUN — SAFETY | User explicitly prohibited database access. |
| Migration apply/downgrade and backup restore | NOT RUN — SAFETY | Would change or connect to a database. |
| LR/RF training/evaluation jobs | NOT RUN | Not needed for source audit; could be expensive and may access datasets/output paths. |

## Interpretation

The 85 passing cases provide offline evidence for rules, consent/evidence service contracts, model inference/feature contract, KMeans fallback, Hint limits, and some Journey behavior. They do **not** establish that the full suite passes, that PostgreSQL integration is correct in the deployed database, or that browser interactions work in the current deployment.
