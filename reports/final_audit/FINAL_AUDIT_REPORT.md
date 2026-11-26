# WordFlow AI — Final Project Audit

**Audit type:** source-only, read-only audit  
**Audit date:** 2026-11-25  
**Scope root:** `WORDFLOW-AI-main/`

## Executive summary

The source shows a functioning FastAPI game with authenticated player-scoped routes, persisted Journey progression, one free Hint per game, and a fail-closed KMeans V2 Hint presentation path. The ORM and migration scripts describe a linear revision chain from `0001` through `0007`. No database connection, migration, seed, reset, browser session, or production workflow was run.

The audit found **4 issues**:

| Severity | Count |
|---|---:|
| 🔴 CRITICAL | 0 |
| 🟠 HIGH | 0 |
| 🟡 MEDIUM | 2 |
| ⚪ LOW | 2 |

| # | Severity | Location | Finding |
|---|---|---|---|
| 1 | 🟡 MEDIUM | [backend/config.py:18](../../backend/config.py) and [backend/main.py:184](../../backend/main.py) | Session cookie is not Secure by default; deployment override/TLS were not verified. |
| 2 | 🟡 MEDIUM | [backend/models.py:471](../../backend/models.py) | Wallet is a persistence model only; no wallet API, service, or UI flow was found. Wallet row integrity is also under-constrained. |
| 3 | ⚪ LOW | [frontend/index.html:38](../../frontend/index.html) | Visible copy says Hint and trained AI arrive later, despite their current source integration. |
| 4 | ⚪ LOW | [tests/conftest.py:13](../../tests/conftest.py) and [tests/test_postgres_safety.py:15](../../tests/test_postgres_safety.py) | A PostgreSQL safety test fails in the pytest suite because the shared conftest imports the module that the test asserts is not imported. |

No evidence was found that KMeans changes actual Journey difficulty. In source, Journey state determines the game level and KMeans difficulty deltas are marked unapplied. No claim is made that KMeans improves win rate: this audit did not run a product experiment or evaluate real-player outcomes.

## Scope and method

Read-only inspection covered:

- FastAPI routes, authentication, validation, transaction boundaries, game/Hint/Journey logic.
- Frontend app state, API error display, Journey controls, and Hint presentation fallback.
- KMeans V2 feature construction, artifact-loading code, and cluster-to-Hint mapping.
- SQLAlchemy models and migration scripts `0001`–`0007`.
- Pytest configuration, shared fixtures, and test files selected for offline execution.
- Available runtime/test tooling and presence of frontend test configuration.

No `.env` file or credential content was read, printed, or searched. The backup dump was not opened. PostgreSQL was not accessed. There is no Git repository at the supplied workspace root, so no Git history or working-tree status was audited.

## Results by area

| Area | Result | Evidence / limitation |
|---|---|---|
| Backend and APIs | PARTIAL | Static review found player-scoped ownership checks, request validation, transaction wrapping, row locks, and idempotency checks. PostgreSQL-backed endpoint tests were NOT RUN — SAFETY. |
| Frontend | PARTIAL | Source reviewed; API failures generally become translated status messages and invalid/missing Hint metadata falls back to neutral. Node.js is unavailable and there is no frontend `package.json`; automated frontend test is NOT AVAILABLE. |
| Business logic / Journey | PARTIAL | Source and offline SQLite tests confirm progression logic and that Journey owns applied difficulty. Full PostgreSQL concurrency and end-to-end Journey tests are NOT RUN — SAFETY. |
| KMeans V2 / Hint | PARTIAL | Offline tests loaded the existing artifact, checked inference and feature ordering, and exercised fallbacks. Frontend CJS test could not run without Node.js. No empirical treatment or win-rate effect evaluated. |
| Database / migrations | PARTIAL | Static source comparison shows a single revision chain `0001` → `0002` → … → `0007`, and model/test checks exist. Deployed database revision and live schema are NOT EVALUATED. |
| Security | PARTIAL | Source-level auth and authorization reviewed; one MEDIUM cookie-configuration finding. Deployment TLS, proxy behavior, runtime settings, and live database permissions are NOT EVALUATED. No exploitation or live-system test was performed. |
| Wallet | FAIL against stated project scope | A `WalletTransaction` ORM table exists, but no wallet route, service, or frontend interaction was found. |
| Logistic Regression / Random Forest | PARTIAL | Training/evaluation code exists under `pipelines/`; no live API serving route was identified in the FastAPI application. Model quality and runtime integration were NOT EVALUATED in this audit. |

## Findings

### 1. Session cookie Secure flag defaults off — MEDIUM

- **Location:** [backend/config.py:18](../../backend/config.py), applied at [backend/main.py:184](../../backend/main.py).
- **Condition:** A deployment uses the default or otherwise false `cookie_secure` setting while serving or permitting plaintext HTTP.
- **Impact:** The browser may send the bearer session cookie over an unencrypted connection, exposing the account session to a network observer.
- **Evidence:** `Settings.cookie_secure` defaults to `False`; `issue_session` passes this value to `set_cookie`. The cookie is HttpOnly and SameSite Strict, but those attributes do not replace Secure/TLS.
- **Recommendation:** Require a true Secure-cookie setting in production, enforce HTTPS at the edge/application, and configure HSTS at the TLS-terminating layer. Confirm the actual deployment overrides without exposing environment values.
- **Confidence:** 8/10. Deployment behavior is not visible from source.

### 2. Wallet workflow is absent and transaction schema is under-constrained — MEDIUM

- **Location:** [backend/models.py:471](../../backend/models.py); application route inventory ends at the health/root endpoints in [backend/main.py:1042](../../backend/main.py). No `/wallet` route or Wallet UI flow was found in the backend/frontend source.
- **Condition:** Wallet functionality is part of the promised product scope, or a writer inserts wallet transactions.
- **Impact:** Users cannot inspect or operate a wallet through the application. In addition, `wallet_transactions` stores `player_id` and optional `game_id` as separate foreign keys, with no composite owner/game constraint or amount check; a future or external writer could persist a transaction assigned to one player but linked to another player's game, or an invalid amount.
- **Evidence:** The ORM defines `WalletTransaction` and the privacy export/erasure code includes its rows, but application routes and frontend controls do not implement wallet behavior. Wallet-specific transactional behavior has no application tests in the inspected source.
- **Recommendation:** Clarify whether Wallet is in the accepted release scope. If it is, implement a transactional wallet service/API/UI and enforce ownership, amount, and idempotency invariants at the database/service boundary. Do not treat the current table as a completed wallet feature.
- **Confidence:** 9/10 for absence of an application workflow; no runtime database was inspected.

### 3. User-facing game copy contradicts current features — LOW

- **Location:** [frontend/index.html:38](../../frontend/index.html).
- **Condition:** The current game page renders the static baseline paragraph.
- **Impact:** It tells players that Hints and trained AI arrive later even though the same interface includes Hint controls and source-integrated KMeans V2 Hint presentation. This is misleading product copy, not a gameplay defect.
- **Evidence:** The text states “Hints and trained AI arrive in later weeks”; the same page includes a Hint control and the audited code wires Hint presentation and API calls.
- **Recommendation:** Update the text to describe the current Journey/Hint behavior without making unsupported claims about model benefit.
- **Confidence:** 10/10.

### 4. A pure safety test conflicts with shared pytest setup — LOW

- **Location:** [tests/conftest.py:13](../../tests/conftest.py) and [tests/test_postgres_safety.py:15](../../tests/test_postgres_safety.py).
- **Condition:** Run `test_postgres_safety.py` under the repository pytest configuration.
- **Impact:** The shared conftest imports `backend.config` before test collection; `test_environment_validation_uses_explicit_mapping_only` then asserts that `backend.config` is absent from `sys.modules` and fails. This makes the selected suite report a failure unrelated to database connectivity.
- **Evidence:** The test run produced `85 passed, 1 failed`; the failing assertion was exactly the module-presence assertion. Excluding that single test produced `85 passed, 1 deselected`.
- **Recommendation:** Isolate this import-boundary test from the application conftest or redesign the assertion so the suite can test the helper without relying on process-global import state.
- **Confidence:** 10/10.

## Readiness assessment

**Conclusion: NOT READY for final acceptance based on this audit evidence.**

This is not a statement that the website is currently down. It reflects the stated acceptance scope and audit limitations:

1. Wallet is a stated project capability but is not implemented as an application workflow in the inspected source.
2. The default session-cookie configuration is unsafe for plaintext production traffic; the deployment override and HTTPS enforcement were not independently verified.
3. Full PostgreSQL-backed API/Journey/consent tests and browser/frontend automation were not run for safety/tooling reasons.
4. The test suite contains a known failing import-isolation assertion.
5. The live database's revision, schema, data integrity, and backup restorability were deliberately not checked.

Manual user testing and this audit answer different questions; prior manual success is not treated as proof that the skipped automated or production checks pass. No source, database, model, or Git history changes were made.
