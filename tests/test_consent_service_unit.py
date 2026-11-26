"""Database-free Consent Service contract tests."""

from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest

import backend.consent_service as service
from backend.models import ConsentRequestReceipt, PlayerConsentHistory


class MemorySession:
    def __init__(self, active=True):
        self.active = active
        self.rows = []
        self.flush_count = 0
        self.fail_receipt_flush = False

    def in_transaction(self):
        return self.active

    def add(self, row):
        self.rows.append(row)

    def flush(self):
        self.flush_count += 1
        if self.fail_receipt_flush and any(
            isinstance(row, ConsentRequestReceipt) for row in self.rows
        ):
            raise RuntimeError("simulated flush failure")


@pytest.fixture
def memory_service(monkeypatch):
    def find_receipt(db, player_id, purpose, request_id):
        return next((
            row for row in db.rows
            if isinstance(row, ConsentRequestReceipt)
            and (row.player_id, row.purpose, row.request_id)
            == (player_id, purpose, request_id)
        ), None)

    def find_event(db, player_id, purpose, request_id):
        return next((
            row for row in db.rows
            if isinstance(row, PlayerConsentHistory)
            and (row.player_id, row.purpose, row.request_id)
            == (player_id, purpose, request_id)
        ), None)

    def latest(db, player_id, purpose):
        rows = [
            row for row in db.rows
            if isinstance(row, PlayerConsentHistory)
            and row.player_id == player_id and row.purpose == purpose
        ]
        return max(rows, key=lambda row: row.event_sequence, default=None)

    monkeypatch.setattr(service, "_require_caller_transaction", lambda db: (
        None if db.in_transaction() else (_ for _ in ()).throw(
            service.ConsentTransactionRequired("active transaction required")
        )
    ))
    monkeypatch.setattr(service, "_lock_player", lambda db, player_id: None)
    monkeypatch.setattr(service, "_find_receipt", find_receipt)
    monkeypatch.setattr(service, "_find_request", find_event)
    monkeypatch.setattr(service, "_require_complete_coverage", lambda *args: None)
    monkeypatch.setattr(service, "_latest_event", latest)
    monkeypatch.setattr(
        service,
        "_next_sequence",
        lambda db, player_id, purpose: (latest(db, player_id, purpose).event_sequence + 1)
        if latest(db, player_id, purpose) else 1,
    )
    monkeypatch.setattr(service, "_validate_current_policy", lambda *args: None)


def _inputs(purpose="research", policy="research-v1"):
    return purpose, uuid4(), policy


def _rows(db, model, **filters):
    return [
        row for row in db.rows
        if isinstance(row, model)
        and all(getattr(row, key) == value for key, value in filters.items())
    ]


def test_grant_noop_withdraw_regrant_and_purpose_isolation(memory_service):
    db = MemorySession()
    player_id = uuid4()
    purpose, grant_id, policy = _inputs()

    first = service.grant_consent(db, player_id, purpose, grant_id, policy)
    assert (first.status, first.policy_version) == ("granted", policy)
    assert len(_rows(db, PlayerConsentHistory, purpose="research")) == 1

    replay = service.grant_consent(db, player_id, purpose, grant_id, policy)
    assert replay == first

    noop_id = uuid4()
    noop = service.grant_consent(db, player_id, purpose, noop_id, policy)
    assert noop == first
    assert len(_rows(db, PlayerConsentHistory, purpose="research")) == 1
    assert len(_rows(db, ConsentRequestReceipt, purpose="research")) == 2
    noop_receipt = next(r for r in _rows(db, ConsentRequestReceipt, purpose="research")
                        if r.request_id == noop_id)
    assert noop_receipt.consent_id is None
    assert noop_receipt.result_policy_version == first.policy_version

    withdraw_id = uuid4()
    withdrawn = service.withdraw_consent(db, player_id, purpose, withdraw_id, policy)
    events = _rows(db, PlayerConsentHistory, purpose="research")
    assert withdrawn.status == "withdrawn" and len(events) == 2
    assert events[-1].withdraws_consent_id == events[0].consent_id
    assert events[-1].withdraws_consent_status == "granted"

    repeated_withdrawal = service.withdraw_consent(
        db, player_id, purpose, uuid4(), policy
    )
    assert repeated_withdrawal == withdrawn
    assert len(_rows(db, PlayerConsentHistory, purpose="research")) == 2
    assert len(_rows(db, ConsentRequestReceipt, purpose="research")) == 4

    product_policy = "product-v1"
    product = service.grant_consent(
        db, player_id, "product_personalization", uuid4(), product_policy
    )
    assert product.status == "granted"
    assert len(_rows(db, PlayerConsentHistory, purpose="product_personalization")) == 1
    assert len(_rows(db, PlayerConsentHistory, purpose="research")) == 2

    next_grant = service.grant_consent(db, player_id, purpose, uuid4(), policy)
    assert next_grant.status == "granted"
    research_events = _rows(db, PlayerConsentHistory, purpose="research")
    assert research_events[-1].event_sequence == 3


def test_withdraw_without_prior_grant_is_rejected_without_receipt(memory_service):
    db = MemorySession()
    with pytest.raises(service.ConsentNotGranted):
        service.withdraw_consent(db, uuid4(), "research", uuid4(), "research-v1")
    assert not _rows(db, ConsentRequestReceipt)
    assert not _rows(db, PlayerConsentHistory)


def test_receipt_replay_precedes_policy_configuration_and_conflicts(memory_service, monkeypatch):
    db = MemorySession()
    player_id = uuid4()
    request_id = uuid4()
    initial = service.grant_consent(
        db, player_id, "research", request_id, "research-v1"
    )
    monkeypatch.setattr(
        service,
        "_validate_current_policy",
        lambda *args: (_ for _ in ()).throw(AssertionError("policy check must not run on replay")),
    )
    replay = service.grant_consent(
        db, player_id, "research", request_id, "research-v1"
    )
    assert replay == initial
    with pytest.raises(service.ConsentIdempotencyConflict):
        service.withdraw_consent(
            db, player_id, "research", request_id, "research-v1"
        )
    with pytest.raises(service.ConsentIdempotencyConflict):
        service.grant_consent(
            db, player_id, "research", request_id, "other-policy"
        )
    assert len(_rows(db, PlayerConsentHistory)) == 1
    assert len(_rows(db, ConsentRequestReceipt)) == 1


def test_historical_event_replay_precedes_current_policy(memory_service, monkeypatch):
    db = MemorySession()
    player_id, request_id, consent_id = uuid4(), uuid4(), uuid4()
    event = PlayerConsentHistory(
        consent_id=consent_id,
        player_id=player_id,
        purpose="research",
        status="granted",
        policy_version="old-research-policy",
        effective_at=datetime.now(timezone.utc),
        request_id=request_id,
        record_origin="user_action",
        event_sequence=1,
    )
    db.rows.append(event)
    monkeypatch.setattr(
        service,
        "_validate_current_policy",
        lambda *args: (_ for _ in ()).throw(AssertionError("historical replay must precede policy check")),
    )
    replay = service.grant_consent(
        db, player_id, "research", request_id, "old-research-policy"
    )
    assert replay.policy_version == "old-research-policy"
    assert replay.status == "granted"
    assert not _rows(db, ConsentRequestReceipt)


@pytest.mark.parametrize("coverage_error", [
    service.ConsentCoverageUnavailable("missing"),
    service.ConsentCoverageUnavailable("incomplete"),
    service.ConsentCoverageUnavailable("future cutoff"),
])
def test_coverage_failure_is_fail_closed_and_creates_no_receipt(
    memory_service, monkeypatch, coverage_error
):
    db = MemorySession()
    monkeypatch.setattr(
        service,
        "_require_complete_coverage",
        lambda *args: (_ for _ in ()).throw(coverage_error),
    )
    with pytest.raises(service.ConsentCoverageUnavailable):
        service.grant_consent(db, uuid4(), "research", uuid4(), "research-v1")
    assert not _rows(db, ConsentRequestReceipt)
    assert not _rows(db, PlayerConsentHistory)


def test_flush_error_propagates_without_service_commit_or_rollback(memory_service):
    db = MemorySession()
    db.fail_receipt_flush = True
    with pytest.raises(RuntimeError, match="simulated flush failure"):
        service.grant_consent(db, uuid4(), "research", uuid4(), "research-v1")
    assert db.in_transaction()
    assert not hasattr(db, "commit") or not callable(getattr(db, "commit", None))
    assert not hasattr(db, "rollback") or not callable(getattr(db, "rollback", None))


@pytest.mark.parametrize(
    "purpose,request_id,policy",
    [
        ("unknown", uuid4(), "research-v1"),
        ("research", UUID(int=0), "research-v1"),
        ("research", uuid4(), "   "),
        ("research", uuid4(), "x" * 65),
    ],
)
def test_invalid_service_inputs_fail_before_writes(
    memory_service, purpose, request_id, policy
):
    db = MemorySession()
    with pytest.raises(service.ConsentInputError):
        service.grant_consent(db, uuid4(), purpose, request_id, policy)
    assert not db.rows


def test_service_requires_caller_owned_transaction(memory_service, monkeypatch):
    db = MemorySession(active=False)
    with pytest.raises(service.ConsentTransactionRequired):
        service.grant_consent(db, uuid4(), "research", uuid4(), "research-v1")
    assert not db.rows
