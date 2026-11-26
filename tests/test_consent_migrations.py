"""PostgreSQL-only migration tests; the shared fixture owns a disposable schema."""

import importlib.util
from pathlib import Path
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import inspect, text


pytestmark = pytest.mark.postgres


def _migration(revision):
    path = Path(__file__).parents[1] / "migrations" / "versions" / f"{revision}_*.py"
    matches = list(path.parent.glob(path.name))
    assert len(matches) == 1
    spec = importlib.util.spec_from_file_location(f"migration_{revision}_test", matches[0])
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_migration_head_and_evidence_objects_exist(database):
    with database.connect() as conn:
        version = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
        assert version == "0007"
        tables = set(inspect(conn).get_table_names())
        assert {"retained_consent_evidence", "retained_evidence_purge_audit"} <= tables
        evidence_columns = {column["name"] for column in inspect(conn).get_columns("retained_consent_evidence")}
        assert {"subject_key_version", "subject_namespace", "subject_scope"} <= evidence_columns
        inspector = inspect(conn)
        foreign_keys = inspector.get_foreign_keys("retained_consent_evidence")
        assert len(foreign_keys) == 1
        assert foreign_keys[0]["name"] == "fk_retained_consent_evidence_withdraws_grant"
        assert foreign_keys[0]["constrained_columns"] == [
            "withdraws_evidence_id", "subject_token", "purpose", "withdraws_evidence_status"
        ]
        assert foreign_keys[0]["referred_columns"] == [
            "evidence_id", "subject_token", "purpose", "status"
        ]
        unique_names = {item["name"] for item in inspector.get_unique_constraints(
            "retained_consent_evidence"
        )}
        assert {
            "uq_retained_consent_evidence_target_status",
            "uq_retained_consent_evidence_sequence",
        } <= unique_names
        assert "ix_retained_consent_evidence_subject_purpose_time_sequence" in {
            item["name"] for item in inspector.get_indexes("retained_consent_evidence")
        }
        assert inspector.get_foreign_keys("retained_evidence_purge_audit") == []
        evidence_checks = {item["name"] for item in inspector.get_check_constraints(
            "retained_consent_evidence"
        )}
        assert {
            "ck_retained_consent_evidence_key_version_nonempty",
            "ck_retained_consent_evidence_namespace_format",
            "ck_retained_consent_evidence_scope",
        } <= evidence_checks


def test_downgrade_refuses_key_version_or_audit_data_before_dropping(database):
    with database.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO retained_consent_evidence "
                "(evidence_id, subject_token, purpose, status, policy_version, "
                "effective_at, recorded_at, event_sequence, record_origin, "
                "subject_key_version, retained_at) VALUES "
                "(:id, :token, 'research', 'granted', 'research-v1', "
                "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, 1, 'user_action', 'key-v1', CURRENT_TIMESTAMP)"
            ),
            {"id": uuid4(), "token": uuid4()},
        )

    with pytest.raises(RuntimeError, match="HMAC derivation metadata"):
        with database.begin() as conn:
            with Operations.context(MigrationContext.configure(conn)):
                _migration("0007").downgrade()

    with database.connect() as conn:
        tables = set(inspect(conn).get_table_names())
        assert "retained_consent_evidence" in tables
        assert "retained_evidence_purge_audit" in tables
        assert conn.execute(
            text("SELECT count(*) FROM retained_consent_evidence")
        ).scalar_one() == 1


def test_downgrade_refuses_purge_audit_rows(database):
    with database.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO retained_evidence_purge_audit "
                "(audit_id, request_id, subject_token, purpose, actor_reference, "
                "records_purged, requested_at) VALUES "
                "(:audit, :request, :token, 'research', :actor, 0, CURRENT_TIMESTAMP)"
            ),
            {"audit": uuid4(), "request": uuid4(), "token": uuid4(), "actor": uuid4()},
        )

    with pytest.raises(RuntimeError, match="purge audit or evidence key-version data"):
        with database.begin() as conn:
            with Operations.context(MigrationContext.configure(conn)):
                _migration("0007").downgrade()
                _migration("0006").downgrade()

    with database.connect() as conn:
        assert "retained_evidence_purge_audit" in inspect(conn).get_table_names()
        assert conn.execute(
            text("SELECT count(*) FROM retained_evidence_purge_audit")
        ).scalar_one() == 1


def test_downgrade_refuses_prior_revision_evidence_rows(database):
    with database.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO retained_consent_evidence "
                "(evidence_id, subject_token, purpose, status, policy_version, "
                "effective_at, recorded_at, event_sequence, record_origin, retained_at) "
                "VALUES (:id, :token, 'research', 'granted', 'research-v1', "
                "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, 1, 'user_action', CURRENT_TIMESTAMP)"
            ),
            {"id": uuid4(), "token": uuid4()},
        )

    with pytest.raises(RuntimeError, match="retained consent evidence contains data"):
        with database.begin() as conn:
            with Operations.context(MigrationContext.configure(conn)):
                _migration("0007").downgrade()
                _migration("0006").downgrade()
                _migration("0005").downgrade()

    with database.connect() as conn:
        assert "retained_consent_evidence" in inspect(conn).get_table_names()
        assert "retained_evidence_purge_audit" in inspect(conn).get_table_names()


def test_empty_downgrade_chain_removes_only_new_evidence_objects(database):
    with database.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):
            _migration("0007").downgrade()
            _migration("0006").downgrade()
            _migration("0005").downgrade()
    with database.connect() as conn:
        tables = set(inspect(conn).get_table_names())
        assert "retained_consent_evidence" not in tables
        assert "retained_evidence_purge_audit" not in tables
        assert "player_consent_history" in tables


def test_0003_downgrade_refuses_coverage_data(database):
    player_id = uuid4()
    with database.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO players (id, created_at, username, password_hash, is_guest) "
                "VALUES (:id, CURRENT_TIMESTAMP, :username, 'test-hash', false)"
            ),
            {"id": player_id, "username": f"migration_{player_id.hex[:12]}"},
        )
        conn.execute(
            text(
                "INSERT INTO consent_history_coverage "
                "(player_id, purpose, history_complete_from, coverage_status) "
                "VALUES (:id, 'research', NULL, 'legacy_incomplete')"
            ),
            {"id": player_id},
        )
    with pytest.raises(RuntimeError, match="consent history or coverage contains data"):
        with database.begin() as conn:
            with Operations.context(MigrationContext.configure(conn)):
                _migration("0003").downgrade()
    with database.connect() as conn:
        assert conn.execute(
            text("SELECT count(*) FROM consent_history_coverage")
        ).scalar_one() == 1


def test_0004_downgrade_refuses_receipt_data(database):
    player_id = uuid4()
    with database.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO players (id, created_at, username, password_hash, is_guest) "
                "VALUES (:id, CURRENT_TIMESTAMP, :username, 'test-hash', false)"
            ),
            {"id": player_id, "username": f"migration_{player_id.hex[:12]}"},
        )
        conn.execute(
            text(
                "INSERT INTO consent_request_receipts "
                "(receipt_id, player_id, purpose, request_id, action, policy_version, "
                "result_status, result_policy_version, result_effective_at, consent_id, created_at) "
                "VALUES (:receipt, :player, 'research', :request, 'grant', 'research-v1', "
                "'granted', 'research-v1', CURRENT_TIMESTAMP, NULL, CURRENT_TIMESTAMP)"
            ),
            {"receipt": uuid4(), "player": player_id, "request": uuid4()},
        )
    with pytest.raises(RuntimeError, match="consent request receipts contain data"):
        with database.begin() as conn:
            with Operations.context(MigrationContext.configure(conn)):
                _migration("0004").downgrade()
    with database.connect() as conn:
        assert conn.execute(
            text("SELECT count(*) FROM consent_request_receipts")
        ).scalar_one() == 1
