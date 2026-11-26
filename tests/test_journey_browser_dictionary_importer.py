import pytest
from unittest.mock import Mock
from sqlalchemy.engine import URL

import scripts.import_journey_browser_dictionary as importer
from scripts.import_journey_browser_dictionary import (
    ImportSafetyError,
    TARGET_DATABASE,
    TARGET_SCHEMA,
    _verify_alembic_version,
    _verify_connection_target,
    _verify_empty_dictionary,
    validate_database_url,
    validate_manifest,
)
from backend.scripts._journey_browser_dictionary import ALLOWED_GUESSES, SOLUTIONS


def database_url(database=TARGET_DATABASE, options="-csearch_path=journey_browser_test", driver="postgresql+psycopg"):
    query = {} if options is None else {"options": options}
    return URL.create(
        driver,
        username="browser_test",
        host="localhost",
        port=5432,
        database=database,
        query=query,
    )


def test_private_manifest_is_valid_and_complete():
    solutions, guesses = validate_manifest(SOLUTIONS, ALLOWED_GUESSES)
    assert solutions == SOLUTIONS
    assert len(solutions) == 5
    assert {level for level, _ in solutions} == {1, 2, 3, 4, 5}
    assert set(word for _, word in solutions).issubset(guesses)
    assert len(guesses) == len(set(guesses))


@pytest.mark.parametrize(
    "solutions",
    [
        SOLUTIONS[:-1],
        ((1, "apple"), (1, "crane"), (3, "spoon"), (4, "pride"), (5, "world")),
        ((1, "apple"), (2, "apple"), (3, "spoon"), (4, "pride"), (5, "world")),
        ((1, "Apple"), (2, "crane"), (3, "spoon"), (4, "pride"), (5, "world")),
        ((1, "applé"), (2, "crane"), (3, "spoon"), (4, "pride"), (5, "world")),
        ((1, "apples"), (2, "crane"), (3, "spoon"), (4, "pride"), (5, "world")),
    ],
)
def test_invalid_solution_records_are_rejected(solutions):
    with pytest.raises(ValueError):
        validate_manifest(solutions, ALLOWED_GUESSES)


def test_solution_must_be_in_allowed_guess_dictionary():
    guesses = tuple(word for word in ALLOWED_GUESSES if word != "world")
    with pytest.raises(ValueError, match="also be an allowed guess"):
        validate_manifest(SOLUTIONS, guesses)


@pytest.mark.parametrize(
    "guesses",
    [
        ALLOWED_GUESSES + (ALLOWED_GUESSES[0],),
        ALLOWED_GUESSES + ("Apple",),
        ALLOWED_GUESSES + ("abc1d",),
        ALLOWED_GUESSES + ("four",),
    ],
)
def test_invalid_allowed_guess_records_are_rejected(guesses):
    with pytest.raises(ValueError):
        validate_manifest(SOLUTIONS, guesses)


def test_url_must_target_exact_database_and_isolated_search_path():
    parsed = validate_database_url(database_url())
    assert parsed.database == TARGET_DATABASE


def test_direct_import_revalidates_engine_url_before_connecting():
    engine = Mock()
    engine.url = database_url(database="wordflow")
    with pytest.raises(ImportSafetyError):
        importer.import_dictionary(engine)
    engine.begin.assert_not_called()


@pytest.mark.parametrize(
    "url",
    [
        database_url(database="wordflow"),
        database_url(options=None),
        database_url(options="-csearch_path=public"),
        database_url(options="-csearch_path=journey_browser_test,public"),
        database_url(driver="postgresql"),
    ],
)
def test_unsafe_database_urls_are_rejected(url):
    with pytest.raises(ImportSafetyError):
        validate_database_url(url)


def test_conflicting_search_path_options_are_rejected():
    with pytest.raises(ImportSafetyError):
        validate_database_url(database_url(options="-csearch_path=journey_browser_test -csearch_path=public"))


def test_confirmation_flag_is_required_before_engine_creation(monkeypatch):
    def unexpected_engine(*args, **kwargs):
        pytest.fail("The importer must reject missing confirmation before creating an engine")

    monkeypatch.setattr(importer, "create_engine", unexpected_engine)
    with pytest.raises(SystemExit) as error:
        importer.main([])
    assert error.value.code == 2


def test_connection_identity_check_rejects_non_target_context():
    connection = Mock()
    connection.execute.return_value.one.return_value = (
        "wordflow_hint_e2e", "public", ["public"],
    )
    with pytest.raises(ImportSafetyError):
        _verify_connection_target(connection)


@pytest.mark.parametrize("versions", [["0001"], [], ["0002", "0002"]])
def test_alembic_version_check_rejects_non_head_state(versions):
    connection = Mock()
    connection.execute.return_value.scalars.return_value.all.return_value = versions
    with pytest.raises(ImportSafetyError):
        _verify_alembic_version(connection)


@pytest.mark.parametrize("counts", [[1, 0], [0, 1], [1, 1]])
def test_import_refuses_preexisting_dictionary_rows(counts):
    connection = Mock()
    connection.execute.return_value.scalar_one.side_effect = counts
    with pytest.raises(ImportSafetyError):
        _verify_empty_dictionary(connection)
