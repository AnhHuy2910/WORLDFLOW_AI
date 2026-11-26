"""Database-free checks for retained-evidence crypto and authorization gates."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest

import backend.evidence_service as evidence
from backend.models import RetainedConsentEvidence, RetainedEvidencePurgeAudit


def test_hmac_subject_reference_fixed_vector_and_purpose_scope():
    provider = evidence.HmacSubjectReferenceProvider(
        bytes(range(32)), "test-key-v1", "test-wordflow"
    )
    player_id = UUID("00112233-4455-6677-8899-aabbccddeeff")
    expected = UUID("bd01c6e3-efb3-d994-2309-5c6fc0d12aa5")
    expected_message_hex = (
        "00000008776f7264666c6f77"
        "0000001b72657461696e65642d636f6e73656e742d7375626a6563742d7631"
        "0000000d746573742d776f7264666c6f77"
        "0000000b746573742d6b65792d7631"
        "000000126f7065726174696f6e616c2d706c61796572"
        "000000087265736561726368"
        "0000000f636f6e73656e745f686973746f7279"
        "0000001000112233445566778899aabbccddeeff"
    )
    assert evidence.canonical_subject_message(
        "test-wordflow", "test-key-v1", "research", "consent_history", player_id
    ).hex() == expected_message_hex
    assert provider.create_reference(player_id, "research", "consent_history") == expected
    assert provider.create_reference(player_id, "research", "consent_history") == expected
    assert provider.create_reference(player_id, "product_personalization", "consent_history") != expected
    assert provider.create_reference(player_id, "research", "legacy_snapshot") != expected
    other_namespace = evidence.HmacSubjectReferenceProvider(
        bytes(range(32)), "test-key-v1", "another-test-source"
    )
    assert other_namespace.create_reference(
        player_id, "research", "consent_history"
    ) != expected
    assert "bytes(range" not in repr(provider)
    assert "key=<redacted>" in repr(provider)


def test_hmac_provider_rejects_missing_or_weak_key():
    with pytest.raises(evidence.EvidenceConfigurationUnavailable):
        evidence.HmacSubjectReferenceProvider(b"short", "v1", "test-wordflow")
    with pytest.raises(evidence.EvidenceConfigurationUnavailable):
        evidence.HmacSubjectReferenceProvider(
            bytes(range(32)), "user@example.invalid", "test-wordflow"
        )
    with pytest.raises(evidence.EvidenceConfigurationUnavailable):
        evidence.HmacSubjectReferenceProvider(bytes(range(32)), "v1", "bad namespace")


def test_ephemeral_provider_requires_explicit_nonproduction_opt_in():
    assert evidence.create_ephemeral_nonproduction_provider(
        environment="development", explicitly_enabled=False
    ) is None
    with pytest.raises(evidence.EvidenceConfigurationUnavailable):
        evidence.create_ephemeral_nonproduction_provider(
            environment="production", explicitly_enabled=True
        )
    provider = evidence.create_ephemeral_nonproduction_provider(
        environment="test", explicitly_enabled=True
    )
    assert provider is not None
    assert provider.source_namespace == "test-ephemeral"
    assert provider.key_version.startswith("ephemeral-")
    assert "key=<redacted>" in repr(provider)


def test_retained_models_have_no_player_foreign_key_or_direct_identifier_column():
    evidence_columns = set(RetainedConsentEvidence.__table__.columns.keys())
    audit_columns = set(RetainedEvidencePurgeAudit.__table__.columns.keys())
    assert not {"player_id", "username", "email"} & evidence_columns
    assert not {"player_id", "username", "email"} & audit_columns
    assert all(
        key.column.table.name != "players"
        for key in RetainedConsentEvidence.__table__.foreign_keys
    )
    assert not list(RetainedEvidencePurgeAudit.__table__.foreign_keys)


def test_retention_policy_is_disabled_without_approved_duration():
    policy = evidence.EvidenceRetentionPolicy()
    assert policy.expiry_cutoff(datetime.now(timezone.utc)) is None
    with pytest.raises(ValueError):
        evidence.EvidenceRetentionPolicy(automatic_expiry_enabled=True)
    enabled = evidence.EvidenceRetentionPolicy(
        automatic_expiry_enabled=True,
        retention_period=timedelta(days=30),
    )
    assert enabled.expiry_cutoff(datetime(2026, 1, 31, tzinfo=timezone.utc)) == datetime(
        2026, 1, 1, tzinfo=timezone.utc
    )


class _Authorizer:
    def __init__(self, allowed=True):
        self.allowed = allowed

    def authorize_read(self, subject_token, purpose):
        return UUID("12345678-1234-5678-1234-567812345678") if self.allowed else None

    def authorize_purge(self, subject_token, purpose, request_id):
        return UUID("12345678-1234-5678-1234-567812345678") if self.allowed else None


class _FakeResult:
    def __init__(self, rowcount):
        self.rowcount = rowcount


class _FakeEvidenceSession:
    def __init__(self, rows=()):
        self.rows = list(rows)
        self.audit = None
        self.execute_rowcounts = [0, 0]
        self.executed = []
        self.added = []
        self.active = True

    def in_transaction(self):
        return self.active

    def scalar(self, statement):
        return self.audit

    def scalars(self, statement):
        return SimpleNamespace(all=lambda: list(self.rows))

    def execute(self, statement, params=None):
        self.executed.append(statement)
        index = len(self.executed) - 1
        rowcount = self.execute_rowcounts[index] if index < len(self.execute_rowcounts) else 0
        return _FakeResult(rowcount)

    def add(self, row):
        self.added.append(row)
        self.audit = row

    def flush(self):
        pass


def test_purge_requires_explicit_authorization_and_transaction():
    token, request_id = uuid4(), uuid4()
    session = _FakeEvidenceSession()
    with pytest.raises(evidence.EvidenceAuthorizationDenied):
        evidence.purge_evidence(
            session, token, "research", request_id, authorizer=None
        )
    with pytest.raises(evidence.EvidenceAuthorizationDenied):
        evidence.purge_evidence(
            session, token, "research", request_id, authorizer=_Authorizer(False)
        )
    session.active = False
    with pytest.raises(evidence.EvidenceTransactionRequired):
        evidence.purge_evidence(
            session, token, "research", request_id, authorizer=_Authorizer()
        )
    assert not session.executed and not session.added


def test_purge_is_purpose_scoped_and_request_idempotent():
    token, request_id = uuid4(), uuid4()
    session = _FakeEvidenceSession()
    session.execute_rowcounts = [0, 2, 1]
    count = evidence.purge_evidence(
        session, token, "research", request_id, authorizer=_Authorizer()
    )
    assert count == 3
    assert len(session.executed) == 3
    assert "pg_advisory_xact_lock" in str(session.executed[0])
    sql = [str(statement.compile(compile_kwargs={"literal_binds": True}))
           for statement in session.executed[1:]]
    assert all("research" in statement for statement in sql)
    audit = session.audit
    assert audit.records_purged == 3 and audit.purpose == "research"

    replay = evidence.purge_evidence(
        session, token, "research", request_id, authorizer=_Authorizer()
    )
    assert replay == 3
    assert len(session.executed) == 4
    with pytest.raises(evidence.EvidenceRequestConflict):
        evidence.purge_evidence(
            session, token, "product_personalization", request_id,
            authorizer=_Authorizer(),
        )
    assert len(session.executed) == 5


def test_retrieval_is_internal_and_authorized():
    token = uuid4()
    session = _FakeEvidenceSession()
    with pytest.raises(evidence.EvidenceAuthorizationDenied):
        evidence.retrieve_evidence(
            session, token, "research", authorizer=None
        )
    row = SimpleNamespace(event_sequence=1)
    session.rows = [row]
    assert evidence.retrieve_evidence(
        session, token, "research", authorizer=_Authorizer()
    ) == [row]

