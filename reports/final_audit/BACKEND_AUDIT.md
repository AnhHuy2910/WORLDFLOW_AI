# Backend Audit

**Result: PARTIAL — source reviewed; production/PostgreSQL runtime not tested.**

## API structure and validation

- FastAPI application and routes are centralized in [backend/main.py](../../backend/main.py); docs endpoints are disabled in the application constructor.
- Request models in [backend/schemas.py](../../backend/schemas.py) reject extra fields. Username and guess normalization/validation are explicit; Journey difficulty and Hint position are bounded.
- Authentication is cookie/session based. Session tokens are random and only their SHA-256 hashes are persisted. Passwords are hashed with Argon2. Most game and profile routes depend on `auth`.
- Game access uses `owned_game(db, game_id, player_id)` and returns 404 for games not owned by the caller. Game, guess, Hint and create-game requests implement request IDs/idempotency checks.
- Mutation requests require a trusted Origin. The middleware also sets no-store, nosniff, frame, and CSP response headers.

## Transactions, concurrency, and error handling

- [backend/db.py](../../backend/db.py) places each request session in a SQLAlchemy transaction. Static review found player/game locks used around competing Journey/game actions, uniqueness constraints for active games/journeys, and conflict handling for integrity errors.
- Endpoint database behavior, lock serialization, and rollback behavior have PostgreSQL integration tests, but these were NOT RUN — SAFETY because the shared `database`/`client` fixture creates a schema and runs Alembic migrations.
- Model-inference exceptions are caught in the game-creation path and result in fallback metadata; SQLAlchemy errors are re-raised. The broad fallback catches at [backend/main.py:709](../../backend/main.py) and [backend/main.py:741](../../backend/main.py) do not emit a sanitized operational metric/log. This is a residual observability risk: a broken artifact or programming error can look like a successful non-personalized game. It does not by itself change the game outcome.

## Gameplay and Journey

Journey rules observed in [backend/main.py](../../backend/main.py):

- A new/restarted Journey starts at level 1.
- A win advances `current_level` by one; a win at level 5 marks the Journey completed.
- A loss retains the just-played level and enables level selection. Abandoning does the same.
- When level selection is available, the request may choose any level from 1 through 5; otherwise the backend ignores a client-requested level and uses the stored Journey level.
- An active game blocks starting another. Journey and active game records have per-player uniqueness protections in the ORM.
- Actual game difficulty is set from Journey state. KMeans difficulty recommendations are marked unapplied in decision metadata; source and offline regression tests do not show KMeans overriding Journey.

The offline SQLite tests in `tests/test_hint_personalization.py` passed, including a test that asserts Journey difficulty remains authoritative. PostgreSQL concurrency, level progression and all-player state tests remain NOT RUN — SAFETY.

## Hint and Wallet

- Hint is free (`cost=0`), limited to one per active game, and idempotent by request ID. The endpoint checks game ownership and terminal state before recording the Hint.
- Wallet has only a `WalletTransaction` ORM/migration model and export/erasure handling. No wallet route, balance calculation/service, UI, or wallet-specific application tests were found. See finding 2 in the [final report](./FINAL_AUDIT_REPORT.md).
- The Wallet table does not constrain transaction amount or enforce that the optional game belongs to the same player as the transaction. This is a latent integrity gap if another writer exists; no such application writer was found.

## Database model and migration review

- Static revision links are linear: `0001` → `0002` → `0003` → `0004` → `0005` → `0006` → `0007`.
- The migrations add foundation/game tables, Journeys, consent history/coverage, request receipts, retained evidence, key-version/purge audit, and evidence namespace/scope. Models contain matching fields/constraints at source level.
- `tests/test_api.py` contains a model-vs-migration test, but it uses the PostgreSQL fixture and was not executed.
- The deployed database's actual revision, schema drift, indexes, foreign keys, and data consistency are NOT EVALUATED. No live database or backup file was accessed. The backup restore path and recoverability are NOT RUN — SAFETY.

## Other model services

Logistic Regression and Random Forest code was located under `pipelines/` for offline training/evaluation. No route in the FastAPI application was found that serves those model predictions. Whether they are expected to be user-facing online functionality is NOT EVALUATED; their metrics were not re-computed.

## Risks and recommendations

1. Resolve the Wallet scope gap before final acceptance if Wallet is a release requirement.
2. Configure and verify Secure cookies and HTTPS/HSTS at deployment.
3. Add sanitized aggregate diagnostics for personalization fallback without logging player IDs, raw feature vectors, or exception secrets.
4. After explicit approval and with an isolated test database, run the PostgreSQL-backed test group and compare the live Alembic revision/schema. This audit did not perform those actions.
