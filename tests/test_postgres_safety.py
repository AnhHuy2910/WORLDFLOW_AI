import sys

import pytest

from postgres_safety import validate_test_database_environment


def test_environment_validation_uses_explicit_mapping_only():
    environ = {
        "DATABASE_URL": "postgresql+psycopg://source@192.0.2.10/wordflow",
        "TEST_DATABASE_URL": "postgresql+psycopg://tester@198.51.100.20/wordflow_phase5_test",
    }
    target = validate_test_database_environment(environ)
    assert target.database == "wordflow_phase5_test"
    assert "backend.config" not in sys.modules


@pytest.mark.parametrize(
    "environ",
    [
        {},
        {"DATABASE_URL": "postgresql+psycopg://source@192.0.2.10/wordflow"},
        {"TEST_DATABASE_URL": "postgresql+psycopg://tester@198.51.100.20/wordflow_phase5_test"},
    ],
)
def test_missing_explicit_url_fails_closed(environ):
    with pytest.raises(ValueError, match="Both TEST_DATABASE_URL and DATABASE_URL"):
        validate_test_database_environment(environ)


def test_invalid_test_driver_fails_closed_without_echoing_url():
    secretish_url = "sqlite:///private-value"
    environ = {
        "DATABASE_URL": "postgresql+psycopg://source@192.0.2.10/wordflow",
        "TEST_DATABASE_URL": secretish_url,
    }
    with pytest.raises(ValueError) as error:
        validate_test_database_environment(environ)
    assert secretish_url not in str(error.value)


def test_invalid_source_driver_fails_closed_without_echoing_url():
    secretish_url = "sqlite:///private-value"
    environ = {
        "DATABASE_URL": secretish_url,
        "TEST_DATABASE_URL": "postgresql+psycopg://tester@198.51.100.20/wordflow_phase5_test",
    }
    with pytest.raises(ValueError) as error:
        validate_test_database_environment(environ)
    assert secretish_url not in str(error.value)


def test_same_database_alias_and_port_is_rejected():
    environ = {
        "DATABASE_URL": "postgresql+psycopg://source@localhost/wordflow_phase5_test",
        "TEST_DATABASE_URL": "postgresql+psycopg://tester@127.0.0.1/wordflow_phase5_test",
    }
    with pytest.raises(ValueError, match="same or an ambiguous database"):
        validate_test_database_environment(environ)


def test_non_test_database_name_is_rejected():
    environ = {
        "DATABASE_URL": "postgresql+psycopg://source@192.0.2.10/wordflow",
        "TEST_DATABASE_URL": "postgresql+psycopg://tester@198.51.100.20/wordflow",
    }
    with pytest.raises(ValueError, match="explicitly identify an isolated test database"):
        validate_test_database_environment(environ)
