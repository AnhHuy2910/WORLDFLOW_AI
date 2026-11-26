import os
from uuid import uuid4

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

# Ensure test imports use process environment only. Pydantic's normal Settings
# configuration points at .env; disable that source before backend.db/main load.
import backend.config as backend_config
backend_config.Settings.model_config = {
    **backend_config.Settings.model_config,
    "env_file": None,
}
backend_config.get_settings.cache_clear()

from backend.db import get_db
from backend.main import app, limiter
from backend.models import AllowedGuess, Solution
from postgres_safety import validate_test_database_environment


@pytest.fixture
def database():
    test_url = os.environ.get("TEST_DATABASE_URL")
    try:
        # Both values come only from the process environment. This guard runs
        # before any test engine, connection, schema, or migration is created.
        validate_test_database_environment(os.environ)
    except ValueError:
        pytest.fail(
            "Refusing database connection: explicitly set DATABASE_URL and "
            "a distinct PostgreSQL TEST_DATABASE_URL for an isolated test database"
        )

    admin = None
    engine = None
    migration_connection = None
    schema = 'wf_test_' + uuid4().hex
    schema_created = False
    previous_overrides = app.dependency_overrides.copy()
    try:
        admin = create_engine(test_url, hide_parameters=True)
        with admin.begin() as conn:
            conn.execute(text(f'CREATE SCHEMA "{schema}"'))
        schema_created = True

        engine = create_engine(
            test_url,
            connect_args={'options': f'-csearch_path={schema}'},
            hide_parameters=True,
        )
        # Apply the actual migration only on the validated TEST_DATABASE_URL.
        config = Config('alembic.ini')
        migration_connection = engine.connect()
        config.attributes['connection'] = migration_connection
        command.upgrade(config, 'head')
        migration_connection.close()
        migration_connection = None

        def session_override():
            with Session(engine, expire_on_commit=False) as db, db.begin():
                yield db
        app.dependency_overrides[get_db] = session_override
        limiter.entries.clear()
        yield engine
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous_overrides)
        try:
            if migration_connection is not None:
                migration_connection.close()
        finally:
            try:
                if engine is not None:
                    engine.dispose()
            finally:
                try:
                    # Drop only the UUID schema this fixture successfully created.
                    if schema_created and admin is not None:
                        with admin.begin() as conn:
                            conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
                finally:
                    if admin is not None:
                        admin.dispose()


@pytest.fixture
def client(database):
    seed_dictionary(database)
    with TestClient(app, headers={'Origin': 'http://localhost:8000'}) as client:
        yield client


def seed_dictionary(engine):
    with Session(engine) as db, db.begin():
        for word in ['apple','alley','allee','civic','abbey','crown','crane']:
            db.add(AllowedGuess(word=word))
        # Deterministic fixtures are isolated test data, never research records.
        for level, word in enumerate(['civic','abbey','apple','crown','crane'], 1):
            db.add(Solution(word=word, difficulty=level))
