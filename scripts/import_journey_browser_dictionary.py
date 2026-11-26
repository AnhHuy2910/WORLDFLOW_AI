"""Import the private Journey browser-test dictionary into its isolated schema.

This tool deliberately does not import ``backend.db`` or the general dictionary
importer. It requires an explicit confirmation flag and verifies both the URL
and PostgreSQL server identity before writing.
"""

from __future__ import annotations

import argparse
import re
import shlex
import sys
from collections.abc import Iterable, Sequence
from uuid import uuid4

from sqlalchemy import create_engine, func, insert, select, text
from sqlalchemy.engine import URL, make_url

from backend.config import get_settings
from backend.models import AllowedGuess, Solution
from backend.scripts._journey_browser_dictionary import ALLOWED_GUESSES, SOLUTIONS

TARGET_DATABASE = "wordflow_hint_e2e"
TARGET_SCHEMA = "journey_browser_test"
TARGET_SEARCH_PATH = f"-csearch_path={TARGET_SCHEMA}"
WORD_PATTERN = re.compile(r"[a-z]{5}", flags=re.ASCII)


class ImportSafetyError(ValueError):
    """Raised when the URL or database state is outside the approved target."""


class PostCommitVerificationError(RuntimeError):
    """Raised when a committed import fails its follow-up aggregate check."""


def _search_path_options(options: object) -> list[str]:
    if isinstance(options, str):
        values = [options]
    elif isinstance(options, (tuple, list)) and all(isinstance(item, str) for item in options):
        values = list(options)
    else:
        return []

    assignments: list[str] = []
    for value in values:
        try:
            tokens = shlex.split(value, posix=True)
        except ValueError as exc:
            raise ImportSafetyError("DATABASE_URL has invalid PostgreSQL options") from exc
        index = 0
        while index < len(tokens):
            token = tokens[index]
            assignment = None
            if token == "-c" and index + 1 < len(tokens):
                index += 1
                assignment = tokens[index]
            elif token.startswith("-c") and "=" in token[2:]:
                assignment = token[2:]
            elif token.startswith("--") and "=" in token[2:]:
                assignment = token[2:]
            if assignment:
                key, separator, setting = assignment.partition("=")
                if separator and key.strip().lower() == "search_path":
                    assignments.append(setting.strip())
            index += 1
    return assignments


def validate_database_url(database_url: str | URL) -> URL:
    """Validate the exact database and sole search_path before engine creation."""
    try:
        url = make_url(database_url)
    except Exception as exc:
        raise ImportSafetyError("DATABASE_URL is not a valid SQLAlchemy URL") from exc
    if url.drivername != "postgresql+psycopg":
        raise ImportSafetyError("DATABASE_URL must use PostgreSQL with psycopg")
    if url.database != TARGET_DATABASE:
        raise ImportSafetyError("DATABASE_URL must target the approved browser-test database")
    paths = _search_path_options(url.query.get("options"))
    if paths != [TARGET_SCHEMA]:
        raise ImportSafetyError("DATABASE_URL search_path must contain only the browser-test schema")
    return url


def validate_manifest(
    solutions: Iterable[tuple[int, str]],
    allowed_guesses: Sequence[str],
) -> tuple[tuple[tuple[int, str], ...], tuple[str, ...]]:
    """Validate and normalize a test dictionary without database access."""
    solution_rows = tuple(solutions)
    guess_rows = tuple(allowed_guesses)
    if len(solution_rows) != 5:
        raise ValueError("The test manifest must contain exactly five solutions")

    seen_words: set[str] = set()
    seen_levels: set[int] = set()
    normalized_solutions: list[tuple[int, str]] = []
    for row in solution_rows:
        if not isinstance(row, (tuple, list)) or len(row) != 2:
            raise ValueError("Each solution must contain a difficulty and word")
        difficulty, word = row
        if type(difficulty) is not int or difficulty not in range(1, 6):
            raise ValueError("Solution difficulties must be integers from 1 through 5")
        if not isinstance(word, str) or WORD_PATTERN.fullmatch(word) is None:
            raise ValueError("Solution words must be lowercase five-letter ASCII words")
        if difficulty in seen_levels:
            raise ValueError("Each difficulty level must appear exactly once")
        if word in seen_words:
            raise ValueError("Solution words must be unique")
        seen_levels.add(difficulty)
        seen_words.add(word)
        normalized_solutions.append((difficulty, word))

    if seen_levels != {1, 2, 3, 4, 5}:
        raise ValueError("The test manifest must represent all five difficulty levels")
    if not guess_rows:
        raise ValueError("AllowedGuess must contain at least one word")
    if any(not isinstance(word, str) or WORD_PATTERN.fullmatch(word) is None for word in guess_rows):
        raise ValueError("Allowed guesses must be lowercase five-letter ASCII words")
    if len(set(guess_rows)) != len(guess_rows):
        raise ValueError("AllowedGuess words must be unique")
    if not seen_words.issubset(guess_rows):
        raise ValueError("Every solution must also be an allowed guess")

    normalized_solutions.sort(key=lambda item: item[0])
    return tuple(normalized_solutions), tuple(sorted(guess_rows))


def _verify_connection_target(connection) -> None:
    database, schema, schemas = connection.execute(
        text("SELECT current_database(), current_schema(), current_schemas(false)")
    ).one()
    if database != TARGET_DATABASE or schema != TARGET_SCHEMA or schemas != [TARGET_SCHEMA]:
        raise ImportSafetyError("Connected PostgreSQL database or schema does not match the approved target")


def _verify_empty_dictionary(connection) -> None:
    solution_count = connection.execute(select(func.count()).select_from(Solution)).scalar_one()
    guess_count = connection.execute(select(func.count()).select_from(AllowedGuess)).scalar_one()
    if solution_count or guess_count:
        raise ImportSafetyError("Refusing import because a dictionary table already contains rows")


def _verify_alembic_version(connection) -> None:
    try:
        versions = connection.execute(
            text(f"SELECT version_num FROM {TARGET_SCHEMA}.alembic_version")
        ).scalars().all()
    except Exception as exc:
        raise ImportSafetyError("Could not verify Alembic version in the approved schema") from exc
    if versions != ["0002"]:
        raise ImportSafetyError("The approved schema must be at Alembic version 0002")


def _aggregate_counts(connection) -> tuple[dict[tuple[int, bool], int], int]:
    grouped = connection.execute(
        select(Solution.difficulty, Solution.enabled, func.count())
        .group_by(Solution.difficulty, Solution.enabled)
    ).all()
    solution_counts = {(difficulty, enabled): count for difficulty, enabled, count in grouped}
    allowed_count = connection.execute(
        select(func.count()).select_from(AllowedGuess)
    ).scalar_one()
    return solution_counts, allowed_count


def verify_import(engine, expected_allowed_count: int) -> dict:
    """Check committed aggregate counts using a fresh connection; reveal no words."""
    with engine.connect() as connection:
        _verify_connection_target(connection)
        _verify_alembic_version(connection)
        solution_counts, allowed_count = _aggregate_counts(connection)
    expected_solutions = {(level, True): 1 for level in range(1, 6)}
    if solution_counts != expected_solutions or allowed_count != expected_allowed_count:
        raise PostCommitVerificationError(
            "Post-commit aggregate verification failed; no automatic deletion was attempted"
        )
    return {"solutions_by_difficulty_enabled": solution_counts, "allowed_guesses": allowed_count}


def import_dictionary(engine) -> dict:
    """Atomically insert the private test manifest and verify committed counts."""
    # Keep the write path safe even when called directly instead of through CLI.
    # URL validation is local and happens before opening a connection.
    validate_database_url(engine.url)
    solutions, allowed_guesses = validate_manifest(SOLUTIONS, ALLOWED_GUESSES)
    committed = False
    with engine.begin() as connection:
        _verify_connection_target(connection)
        _verify_alembic_version(connection)
        _verify_empty_dictionary(connection)
        connection.execute(
            insert(Solution),
            [
                {
                    "id": uuid4(),
                    "word": word,
                    "difficulty": difficulty,
                    "frequency_score": None,
                    "enabled": True,
                }
                for difficulty, word in solutions
            ],
        )
        connection.execute(
            insert(AllowedGuess),
            [{"word": word} for word in allowed_guesses],
        )
    committed = True
    try:
        return verify_import(engine, len(allowed_guesses))
    except Exception as exc:
        if committed:
            raise PostCommitVerificationError(
                "Import committed, but follow-up verification failed; no rows were deleted"
            ) from exc
        raise


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--confirm-test-database",
        action="store_true",
        help="Confirm that this import is intended only for wordflow_hint_e2e.journey_browser_test",
    )
    args = parser.parse_args(argv)
    if not args.confirm_test_database:
        parser.error("pass --confirm-test-database to enable this test-only import")

    try:
        url = validate_database_url(get_settings().database_url)
        validate_manifest(SOLUTIONS, ALLOWED_GUESSES)
    except Exception as exc:
        print(f"Import safety validation failed ({type(exc).__name__}); no connection was opened.", file=sys.stderr)
        return 2

    engine = None
    try:
        engine = create_engine(url, pool_pre_ping=True, hide_parameters=True)
        result = import_dictionary(engine)
        print("Test dictionary import verified.")
        print("Solutions by difficulty/enabled: " + str(result["solutions_by_difficulty_enabled"]))
        print("AllowedGuess count: " + str(result["allowed_guesses"]))
        return 0
    except PostCommitVerificationError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except Exception as exc:
        print(
            f"Import failed ({type(exc).__name__}); the active transaction was rolled back and no cleanup deletion was attempted.",
            file=sys.stderr,
        )
        return 1
    finally:
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
