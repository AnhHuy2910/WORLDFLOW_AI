"""PostgreSQL integration tests for Consent Governance (isolated schema only)."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from fastapi.testclient import TestClient

from backend.config import get_settings
from backend.main import COOKIE, app
from backend.models import (
    ConsentHistoryCoverage,
    ConsentRequestReceipt,
    Player,
    PlayerConsentHistory,
    RetainedConsentEvidence,
    RetainedEvidencePurgeAudit,
    utcnow,
)
from backend.evidence_service import HmacSubjectReferenceProvider
from backend.evidence_service import (
    EvidenceAuthorizationDenied,
    EvidenceRequestConflict,
    purge_evidence,
    retrieve_evidence,
)
from test_api import PASSWORD, register

pytestmark = pytest.mark.postgres


def _post_grant(client, purpose="research", request_id=None, policy_version="research-v1"):
    return client.post(
        f"/api/v1/me/consents/{purpose}/grant",
        json={"request_id": str(request_id or uuid4()), "policy_version": policy_version},
    )


def _post_withdraw(client, purpose="research", request_id=None, policy_version="research-v1"):
    return client.post(
        f"/api/v1/me/consents/{purpose}/withdraw",
        json={"request_id": str(request_id or uuid4()), "policy_version": policy_version},
    )


def _safe_consent_response(response):
    """Return response diagnostics without IDs, credentials, or arbitrary fields."""
    try:
        body = response.json()
    except ValueError:
        body = None
    safe_fields = {
        "purpose", "status", "policy_version", "effective_at", "effective_access"
    }
    if isinstance(body, dict):
        safe_body = {key: body[key] for key in safe_fields if key in body}
        error = body.get("error")
        if isinstance(error, dict) and isinstance(error.get("code"), str):
            safe_body["error_code"] = error["code"]
        extra_fields = sorted(set(body) - safe_fields - {"error"})
        if extra_fields:
            safe_body["unreported_field_names"] = extra_fields
    else:
        safe_body = "<non-object or non-JSON response>"
    return {"status_code": response.status_code, "body": safe_body}


def _utc_datetime(value):
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        return None
    return value.astimezone(timezone.utc)


def _assert_same_consent_response(actual, expected, label):
    actual_body = actual.json()
    expected_body = expected.json()
    expected_fields = {"purpose", "status", "policy_version", "effective_at"}
    assert set(actual_body) == expected_fields, (
        f"{label} response contract mismatch: actual={_safe_consent_response(actual)}; "
        f"expected fields={sorted(expected_fields)}"
    )
    assert set(expected_body) == expected_fields, (
        f"{label} comparison response contract mismatch: "
        f"expected={_safe_consent_response(expected)}"
    )
    for field in ("purpose", "status", "policy_version"):
        assert actual_body[field] == expected_body[field], (
            f"{label} {field} mismatch: actual={_safe_consent_response(actual)}; "
            f"expected={_safe_consent_response(expected)}"
        )

    actual_effective_at = _utc_datetime(actual_body["effective_at"])
    expected_effective_at = _utc_datetime(expected_body["effective_at"])
    assert actual_effective_at is not None and expected_effective_at is not None, (
        f"{label} effective_at must be timezone-aware: "
        f"actual={_safe_consent_response(actual)}; "
        f"expected={_safe_consent_response(expected)}"
    )
    assert actual_effective_at == expected_effective_at, (
        f"{label} effective_at instant mismatch after UTC normalization: "
        f"actual={_safe_consent_response(actual)}; "
        f"expected={_safe_consent_response(expected)}; "
        f"normalized_actual={actual_effective_at}; normalized_expected={expected_effective_at}"
    )


def _safe_receipt_summary(receipt):
    return {
        "action": receipt.action,
        "policy_version": receipt.policy_version,
        "result_status": receipt.result_status,
        "result_policy_version": receipt.result_policy_version,
        "result_effective_at": _utc_datetime(receipt.result_effective_at),
        "has_consent_reference": receipt.consent_id is not None,
    }


def _use_fake_evidence_key(monkeypatch):
    import backend.privacy as privacy
    monkeypatch.setattr(
        privacy,
        "get_subject_reference_provider",
        lambda: HmacSubjectReferenceProvider(
            b"test-only-key-".ljust(32, b"!"), "test-key-v1", "test-wordflow"
        ),
    )


def test_signup_coverage_auth_and_purpose_separation(client, database):
    unauthenticated = TestClient(app, headers={"Origin": "http://localhost:8000"})
    assert _post_grant(unauthenticated).status_code == 401
    assert _post_withdraw(unauthenticated).status_code == 401

    account = register(client)
    player_id = UUID(account["player_id"])
    with Session(database) as db:
        coverage = db.scalars(
            select(ConsentHistoryCoverage).where(
                ConsentHistoryCoverage.player_id == player_id
            )
        ).all()
        assert {(row.purpose, row.coverage_status) for row in coverage} == {
            ("research", "complete"),
            ("product_personalization", "complete"),
        }
        assert all(row.history_complete_from.tzinfo is not None for row in coverage)
        assert db.scalar(select(func.count()).select_from(PlayerConsentHistory)) == 0
        assert db.scalar(select(func.count()).select_from(ConsentRequestReceipt)) == 0

    research = _post_grant(client)
    assert research.status_code == 200
    assert set(research.json()) == {"purpose", "status", "policy_version", "effective_at"}
    assert research.json()["purpose"] == "research"
    assert all(identifier not in research.text for identifier in (account["player_id"], "consent_id", "receipt_id"))

    with Session(database) as db:
        assert db.scalar(select(func.count()).select_from(PlayerConsentHistory).where(
            PlayerConsentHistory.purpose == "research"
        )) == 1
        assert db.scalar(select(func.count()).select_from(PlayerConsentHistory).where(
            PlayerConsentHistory.purpose == "product_personalization"
        )) == 0

    product = _post_grant(
        client,
        purpose="product_personalization",
        policy_version=get_settings().product_personalization_consent_policy_version,
    )
    assert product.status_code == 200
    with Session(database) as db:
        purposes = set(db.scalars(select(PlayerConsentHistory.purpose)).all())
        assert purposes == {"research", "product_personalization"}


def test_request_receipts_cover_event_noop_replay_conflict_and_policy_rotation(
    client, database, monkeypatch
):
    register(client)
    policy = get_settings().research_consent_policy_version
    grant_id = uuid4()
    first = _post_grant(client, request_id=grant_id, policy_version=policy)
    assert first.status_code == 200, f"initial grant: {_safe_consent_response(first)}"
    first_body = first.json()
    expected_response_fields = {"purpose", "status", "policy_version", "effective_at"}
    assert set(first_body) == expected_response_fields, (
        f"initial grant response contract: {_safe_consent_response(first)}; "
        f"expected fields={sorted(expected_response_fields)}"
    )
    assert (first_body["purpose"], first_body["status"], first_body["policy_version"]) == (
        "research", "granted", policy
    ), f"initial grant response: {_safe_consent_response(first)}"
    first_effective_at = _utc_datetime(first_body["effective_at"])
    assert first_effective_at is not None, f"initial grant effective_at is not timezone-aware: {_safe_consent_response(first)}"

    same_request = _post_grant(client, request_id=grant_id, policy_version=policy)
    assert same_request.status_code == 200, (
        f"same-request replay: {_safe_consent_response(same_request)}; "
        f"expected={_safe_consent_response(first)}"
    )
    _assert_same_consent_response(same_request, first, "same-request replay")

    noop_id = uuid4()
    noop = _post_grant(client, request_id=noop_id, policy_version=policy)
    assert noop.status_code == 200, f"no-op grant: {_safe_consent_response(noop)}"
    _assert_same_consent_response(noop, first, "no-op grant")

    withdrawal = _post_withdraw(client, request_id=uuid4(), policy_version=policy)
    assert withdrawal.status_code == 200, f"withdrawal: {_safe_consent_response(withdrawal)}"
    withdrawal_body = withdrawal.json()
    assert set(withdrawal_body) == expected_response_fields, (
        f"withdrawal response contract: {_safe_consent_response(withdrawal)}"
    )
    assert (withdrawal_body["purpose"], withdrawal_body["status"], withdrawal_body["policy_version"]) == (
        "research", "withdrawn", policy
    ), f"withdrawal response: {_safe_consent_response(withdrawal)}"
    assert _utc_datetime(withdrawal_body["effective_at"]) is not None, (
        f"withdrawal effective_at is not timezone-aware: {_safe_consent_response(withdrawal)}"
    )

    # A saved no-op response remains replayable even after current state changes
    # and the configured policy validator would reject new requests.
    import backend.consent_service as consent_service
    monkeypatch.setattr(
        consent_service,
        "get_settings",
        lambda: SimpleNamespace(
            research_consent_policy_version="rotated-policy",
            product_personalization_consent_policy_version="rotated-product-policy",
        ),
    )
    replay = _post_grant(client, request_id=noop_id, policy_version=policy)
    assert replay.status_code == 200, f"policy-rotation replay: {_safe_consent_response(replay)}"
    _assert_same_consent_response(replay, noop, "policy-rotation replay")

    conflict_action = _post_withdraw(client, request_id=grant_id, policy_version=policy)
    assert conflict_action.status_code == 409, (
        f"action conflict: {_safe_consent_response(conflict_action)}; expected status_code=409"
    )
    conflict_policy = _post_grant(client, request_id=grant_id, policy_version="other-policy")
    assert conflict_policy.status_code == 409, (
        f"policy conflict: {_safe_consent_response(conflict_policy)}; expected status_code=409"
    )

    with Session(database) as db:
        events = db.scalars(select(PlayerConsentHistory)).all()
        receipts = db.scalars(select(ConsentRequestReceipt)).all()
        assert len(events) == 2
        assert len(receipts) == 3
        receipt_by_action = {
            (row.action, row.request_id): row for row in receipts
        }
        saved_first = receipt_by_action[("grant", grant_id)]
        saved_noop = next(row for row in receipts if row.request_id == noop_id)
        saved_withdrawal = next(row for row in receipts if row.action == "withdraw")
        assert saved_first.result_status == "granted", _safe_receipt_summary(saved_first)
        assert saved_first.consent_id is not None, _safe_receipt_summary(saved_first)
        assert _utc_datetime(saved_first.result_effective_at) == first_effective_at, (
            f"initial grant receipt mismatch: {_safe_receipt_summary(saved_first)}; "
            f"expected status=granted, effective_at={first_effective_at}"
        )
        assert saved_noop.consent_id is None
        assert saved_noop.action == "grant"
        assert saved_noop.result_status == "granted"
        assert saved_noop.result_policy_version == first_body["policy_version"]
        assert _utc_datetime(saved_noop.result_effective_at) == first_effective_at, (
            f"no-op receipt mismatch: {_safe_receipt_summary(saved_noop)}; "
            f"expected status=granted, effective_at={first_effective_at}"
        )
        assert saved_withdrawal.result_status == "withdrawn"
        assert saved_withdrawal.result_policy_version == policy
        assert _utc_datetime(saved_withdrawal.result_effective_at) == _utc_datetime(
            withdrawal_body["effective_at"]
        ), f"withdrawal receipt mismatch: {_safe_receipt_summary(saved_withdrawal)}"


def test_historical_event_replay_and_coverage_fail_closed(client, database):
    account = register(client)
    player_id = UUID(account["player_id"])
    policy = get_settings().research_consent_policy_version
    historical_request = uuid4()
    with Session(database) as db, db.begin():
        db.add(PlayerConsentHistory(
            player_id=player_id,
            purpose="research",
            status="granted",
            policy_version=policy,
            effective_at=utcnow(),
            request_id=historical_request,
            record_origin="user_action",
            event_sequence=1,
        ))
    historical = _post_grant(client, request_id=historical_request, policy_version=policy)
    assert historical.status_code == 200
    with Session(database) as db:
        assert db.scalar(select(func.count()).select_from(ConsentRequestReceipt)) == 0

    with Session(database) as db, db.begin():
        coverage = db.get(ConsentHistoryCoverage, (player_id, "product_personalization"))
        coverage.coverage_status = "legacy_incomplete"
        coverage.history_complete_from = None
    denied = _post_grant(
        client,
        purpose="product_personalization",
        policy_version=get_settings().product_personalization_consent_policy_version,
    )
    assert denied.status_code == 503
    with Session(database) as db:
        assert db.scalar(select(func.count()).select_from(ConsentRequestReceipt).where(
            ConsentRequestReceipt.purpose == "product_personalization"
        )) == 0

    with Session(database) as db, db.begin():
        coverage = db.get(ConsentHistoryCoverage, (player_id, "product_personalization"))
        coverage.coverage_status = "complete"
        coverage.history_complete_from = utcnow().replace(year=2099)
    future = _post_grant(
        client,
        purpose="product_personalization",
        policy_version=get_settings().product_personalization_consent_policy_version,
    )
    assert future.status_code == 503

    with Session(database) as db, db.begin():
        coverage = db.get(ConsentHistoryCoverage, (player_id, "research"))
        db.delete(coverage)
    missing = _post_grant(client, request_id=uuid4(), policy_version=policy)
    assert missing.status_code == 503
    with Session(database) as db:
        assert db.scalar(select(func.count()).select_from(ConsentRequestReceipt).where(
            ConsentRequestReceipt.purpose == "research"
        )) == 0


def test_export_includes_only_owners_minimized_consent_history(client, database):
    owner = register(client)
    policy = get_settings().research_consent_policy_version
    assert _post_grant(client, policy_version=policy).status_code == 200
    assert _post_withdraw(client, policy_version=policy).status_code == 200

    with TestClient(app, headers={"Origin": "http://localhost:8000"}) as other:
        another = register(other, "other_player")
        assert _post_grant(other, policy_version=policy).status_code == 200
        exported = client.get("/api/v1/me/data")
        assert exported.status_code == 200
        data = exported.json()
        assert [entry["action"] for entry in data["consent_history"]] == ["grant", "withdraw"]
        assert all(entry["purpose"] == "research" for entry in data["consent_history"])
        assert all("policy_version" in entry and "effective_at" in entry for entry in data["consent_history"])
        serialized = exported.text
        assert another["player_id"] not in serialized
        assert "consent_request_receipts" not in serialized
        assert '"receipt_id"' not in serialized
        assert '"request_id"' not in serialized
        assert '"consent_id"' not in serialized


def test_account_deletion_transfers_minimal_evidence_then_removes_operational_rows(
    client, database, monkeypatch
):
    _use_fake_evidence_key(monkeypatch)
    account = register(client)
    player_id = UUID(account["player_id"])
    research = get_settings().research_consent_policy_version
    product = get_settings().product_personalization_consent_policy_version
    grant_id = uuid4()
    assert _post_grant(client, request_id=grant_id, policy_version=research).status_code == 200
    assert _post_grant(client, request_id=uuid4(), policy_version=research).status_code == 200
    assert _post_withdraw(client, request_id=uuid4(), policy_version=research).status_code == 200
    assert _post_grant(
        client, purpose="product_personalization", policy_version=product
    ).status_code == 200

    response = client.request("DELETE", "/api/v1/me/account", json={"password": PASSWORD})
    assert response.status_code == 204
    with Session(database) as db:
        assert db.get(Player, player_id) is None
        for model in (PlayerConsentHistory, ConsentHistoryCoverage, ConsentRequestReceipt):
            assert db.scalar(select(func.count()).select_from(model)) == 0
        evidence = db.scalars(select(RetainedConsentEvidence)).all()
        assert len(evidence) == 3
        assert all(not hasattr(row, "player_id") for row in evidence)
        assert all(row.subject_key_version == "test-key-v1" for row in evidence)
        assert all(row.subject_namespace == "test-wordflow" for row in evidence)
        assert all(row.subject_scope == "consent_history" for row in evidence)
        assert all(row.subject_token != player_id for row in evidence)
        by_purpose = {}
        for row in evidence:
            by_purpose.setdefault(row.purpose, set()).add(row.subject_token)
        assert all(len(tokens) == 1 for tokens in by_purpose.values())
        assert len({next(iter(tokens)) for tokens in by_purpose.values()}) == len(by_purpose)
        research_rows = sorted(
            (row for row in evidence if row.purpose == "research"),
            key=lambda row: row.event_sequence,
        )
        withdrawal = next(row for row in research_rows if row.status == "withdrawn")
        assert withdrawal.withdraws_evidence_id == research_rows[0].evidence_id
        assert withdrawal.withdraws_evidence_status == "granted"
    repeated = client.request("DELETE", "/api/v1/me/account", json={"password": PASSWORD})
    assert repeated.status_code == 401
    with Session(database) as db:
        assert db.scalar(select(func.count()).select_from(RetainedConsentEvidence)) == 3


def test_evidence_transfer_failure_rolls_back_account_deletion(client, database, monkeypatch):
    _use_fake_evidence_key(monkeypatch)
    account = register(client)
    player_id = UUID(account["player_id"])
    assert _post_grant(client).status_code == 200

    import backend.privacy as privacy
    original = privacy._retain_consent_history

    def fail_after_transfer(db, target_player_id):
        original(db, target_player_id)
        raise RuntimeError("simulated retained evidence failure")

    monkeypatch.setattr(privacy, "_retain_consent_history", fail_after_transfer)
    failing_client = TestClient(
        app,
        headers={"Origin": "http://localhost:8000"},
        raise_server_exceptions=False,
    )
    failing_client.cookies.set(COOKIE, client.cookies.get(COOKIE))
    response = failing_client.request(
        "DELETE", "/api/v1/me/account", json={"password": PASSWORD}
    )
    failing_client.close()
    assert response.status_code == 500
    with Session(database) as db:
        assert db.get(Player, player_id) is not None
        assert db.scalar(select(func.count()).select_from(PlayerConsentHistory)) == 1
        assert db.scalar(select(func.count()).select_from(RetainedConsentEvidence)) == 0


def test_account_deletion_fails_closed_when_hmac_provider_is_unconfigured(client, database):
    account = register(client)
    player_id = UUID(account["player_id"])
    assert _post_grant(client).status_code == 200
    failing_client = TestClient(
        app,
        headers={"Origin": "http://localhost:8000"},
        raise_server_exceptions=False,
    )
    failing_client.cookies.set(COOKIE, client.cookies.get(COOKIE))
    response = failing_client.request(
        "DELETE", "/api/v1/me/account", json={"password": PASSWORD}
    )
    failing_client.close()
    assert response.status_code == 503
    with Session(database) as db:
        assert db.get(Player, player_id) is not None
        assert db.scalar(select(func.count()).select_from(PlayerConsentHistory).where(
            PlayerConsentHistory.player_id == player_id
        )) == 1
        assert db.scalar(select(func.count()).select_from(RetainedConsentEvidence)) == 0


def test_operational_delete_failure_rolls_back_evidence_transfer(client, database, monkeypatch):
    _use_fake_evidence_key(monkeypatch)
    account = register(client)
    player_id = UUID(account["player_id"])
    assert _post_grant(client).status_code == 200
    import backend.privacy as privacy
    original = privacy.erase_player

    def fail_after_deleting_operational_data(db, target_player_id, **kwargs):
        original(db, target_player_id, **kwargs)
        raise RuntimeError("simulated operational delete failure")

    import backend.main as main
    monkeypatch.setattr(main, "erase_player", fail_after_deleting_operational_data)
    failing_client = TestClient(
        app,
        headers={"Origin": "http://localhost:8000"},
        raise_server_exceptions=False,
    )
    failing_client.cookies.set(COOKIE, client.cookies.get(COOKIE))
    response = failing_client.request(
        "DELETE", "/api/v1/me/account", json={"password": PASSWORD}
    )
    failing_client.close()
    assert response.status_code == 500
    with Session(database) as db:
        assert db.get(Player, player_id) is not None
        assert db.scalar(select(func.count()).select_from(PlayerConsentHistory).where(
            PlayerConsentHistory.player_id == player_id
        )) == 1
        assert db.scalar(select(func.count()).select_from(RetainedConsentEvidence)) == 0


def test_account_deletion_with_coverage_only_leaves_no_evidence(client, database):
    account = register(client)
    player_id = UUID(account["player_id"])
    with Session(database) as db:
        assert db.scalar(select(func.count()).select_from(ConsentHistoryCoverage).where(
            ConsentHistoryCoverage.player_id == player_id
        )) == 2
        assert db.scalar(select(func.count()).select_from(PlayerConsentHistory)) == 0
        assert db.scalar(select(func.count()).select_from(ConsentRequestReceipt)) == 0

    response = client.request("DELETE", "/api/v1/me/account", json={"password": PASSWORD})
    assert response.status_code == 204
    with Session(database) as db:
        assert db.get(Player, player_id) is None
        assert db.scalar(select(func.count()).select_from(ConsentHistoryCoverage)) == 0
        assert db.scalar(select(func.count()).select_from(RetainedConsentEvidence)) == 0


def test_account_deletion_retains_legacy_research_as_snapshot_only(client, database, monkeypatch):
    _use_fake_evidence_key(monkeypatch)
    account = register(client, research_consent=True)
    player_id = UUID(account["player_id"])
    with Session(database) as db:
        assert db.scalar(select(func.count()).select_from(PlayerConsentHistory).where(
            PlayerConsentHistory.player_id == player_id
        )) == 0
        assert db.scalar(select(func.count()).select_from(ConsentRequestReceipt).where(
            ConsentRequestReceipt.player_id == player_id
        )) == 0

    response = client.request("DELETE", "/api/v1/me/account", json={"password": PASSWORD})
    assert response.status_code == 204
    with Session(database) as db:
        evidence = db.scalars(select(RetainedConsentEvidence)).all()
        assert len(evidence) == 1
        assert evidence[0].purpose == "research"
        assert evidence[0].status == "granted"
        assert evidence[0].record_origin == "legacy_snapshot"
        assert not hasattr(evidence[0], "player_id")
        assert evidence[0].subject_scope == "legacy_snapshot"


def test_legacy_snapshot_is_separate_from_purpose_event_history(client, database, monkeypatch):
    _use_fake_evidence_key(monkeypatch)
    register(client, research_consent=True)
    policy = get_settings().research_consent_policy_version
    assert _post_grant(client, policy_version=policy).status_code == 200
    response = client.request("DELETE", "/api/v1/me/account", json={"password": PASSWORD})
    assert response.status_code == 204

    with Session(database) as db:
        evidence = db.scalars(select(RetainedConsentEvidence)).all()
        assert {row.record_origin for row in evidence} == {"legacy_snapshot", "user_action"}
        assert len(evidence) == 2
        assert len({row.subject_token for row in evidence}) == 2
        assert all(row.subject_key_version == "test-key-v1" for row in evidence)
        assert all(row.subject_namespace == "test-wordflow" for row in evidence)


class _TestEvidenceAuthorizer:
    def __init__(self, allowed=True):
        self.allowed = allowed

    def authorize_read(self, subject_token, purpose):
        return UUID("12345678-1234-5678-1234-567812345678") if self.allowed else None

    def authorize_purge(self, subject_token, purpose, request_id):
        return UUID("12345678-1234-5678-1234-567812345678") if self.allowed else None


def test_evidence_retrieval_and_purge_are_authorized_idempotent_and_scoped(database):
    research_token = uuid4()
    product_token = uuid4()
    grant_id, withdrawal_id = uuid4(), uuid4()
    now = utcnow()
    with Session(database) as db, db.begin():
        db.add_all([
            RetainedConsentEvidence(
                evidence_id=grant_id, subject_token=research_token,
                purpose="research", status="granted", policy_version="research-v1",
                effective_at=now, recorded_at=now, event_sequence=1,
                record_origin="user_action", subject_key_version="test-key-v1",
            ),
            RetainedConsentEvidence(
                evidence_id=withdrawal_id, subject_token=research_token,
                purpose="research", status="withdrawn", policy_version="research-v1",
                effective_at=now, recorded_at=now, event_sequence=2,
                record_origin="user_action", subject_key_version="test-key-v1",
                withdraws_evidence_id=grant_id,
                withdraws_evidence_status="granted",
            ),
            RetainedConsentEvidence(
                evidence_id=uuid4(), subject_token=product_token,
                purpose="product_personalization", status="granted",
                policy_version="product-v1", effective_at=now, recorded_at=now,
                event_sequence=1, record_origin="user_action",
                subject_key_version="test-key-v1",
            ),
        ])

    with Session(database) as db, db.begin():
        with pytest.raises(EvidenceAuthorizationDenied):
            retrieve_evidence(db, research_token, "research", authorizer=None)
        research_rows = retrieve_evidence(
            db, research_token, "research", authorizer=_TestEvidenceAuthorizer()
        )
        assert {row.status for row in research_rows} == {"granted", "withdrawn"}

    request_id = uuid4()
    with Session(database) as db, db.begin():
        with pytest.raises(EvidenceAuthorizationDenied):
            purge_evidence(
                db, research_token, "research", request_id,
                authorizer=_TestEvidenceAuthorizer(False),
            )

    with Session(database) as db, db.begin():
        purged = purge_evidence(
            db, research_token, "research", request_id,
            authorizer=_TestEvidenceAuthorizer(),
        )
        assert purged == 2
        assert db.scalar(select(func.count()).select_from(RetainedConsentEvidence).where(
            RetainedConsentEvidence.subject_token == research_token
        )) == 0
        assert db.scalar(select(func.count()).select_from(RetainedConsentEvidence).where(
            RetainedConsentEvidence.subject_token == product_token
        )) == 1

    with Session(database) as db, db.begin():
        assert purge_evidence(
            db, research_token, "research", request_id,
            authorizer=_TestEvidenceAuthorizer(),
        ) == 2
        with pytest.raises(EvidenceRequestConflict):
            purge_evidence(
                db, research_token, "product_personalization", request_id,
                authorizer=_TestEvidenceAuthorizer(),
            )
        assert db.scalar(select(func.count()).select_from(RetainedEvidencePurgeAudit)) == 1
        remaining_evidence = db.scalars(select(RetainedConsentEvidence)).all()
        assert len(remaining_evidence) == 1
        assert remaining_evidence[0].purpose == "product_personalization"
        assert all(not hasattr(row, "player_id") for row in remaining_evidence)


def test_concurrent_same_request_creates_one_event_and_receipt(client, database):
    account = register(client, "concurrent_consent")
    # Each request uses an independently authenticated client/session.
    clients = []
    for _ in range(2):
        other = TestClient(app, headers={"Origin": "http://localhost:8000"})
        login = other.post(
            "/api/v1/auth/login",
            json={"username": "concurrent_consent", "password": PASSWORD},
        )
        assert login.status_code == 200
        clients.append(other)
    request_id = uuid4()
    policy = get_settings().research_consent_policy_version

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(
                lambda other: _post_grant(other, request_id=request_id, policy_version=policy),
                clients,
            ))
    finally:
        for other in clients:
            other.close()

    response_diagnostics = [_safe_consent_response(response) for response in responses]
    assert [response.status_code for response in responses] == [200, 200], (
        f"concurrent grant status mismatch: actual={response_diagnostics}; expected=[200, 200]"
    )
    response_bodies = [response.json() for response in responses]
    expected_response_fields = {"purpose", "status", "policy_version", "effective_at"}
    assert all(set(body) == expected_response_fields for body in response_bodies), (
        f"concurrent response contract mismatch: actual={response_diagnostics}; "
        f"expected fields={sorted(expected_response_fields)}"
    )
    assert response_bodies[0]["purpose"] == response_bodies[1]["purpose"], (
        f"concurrent purpose mismatch: actual={response_diagnostics}"
    )
    assert response_bodies[0]["status"] == response_bodies[1]["status"], (
        f"concurrent status mismatch: actual={response_diagnostics}"
    )
    assert response_bodies[0]["policy_version"] == response_bodies[1]["policy_version"], (
        f"concurrent policy_version mismatch: actual={response_diagnostics}"
    )
    effective_at_values = [
        _utc_datetime(body["effective_at"]) for body in response_bodies
    ]
    assert all(value is not None for value in effective_at_values), (
        f"concurrent effective_at must be timezone-aware: actual={response_diagnostics}"
    )
    assert effective_at_values[0] == effective_at_values[1], (
        f"concurrent effective_at instant mismatch after UTC normalization: "
        f"actual={response_diagnostics}; normalized={effective_at_values}"
    )
    assert all(
        body["purpose"] == "research"
        and body["status"] == "granted"
        and body["policy_version"] == policy
        for body in response_bodies
    ), f"concurrent grant response values mismatch: actual={response_diagnostics}"
    player_id = UUID(account["player_id"])
    with Session(database) as db:
        events = db.scalars(select(PlayerConsentHistory).where(
            PlayerConsentHistory.player_id == player_id,
            PlayerConsentHistory.purpose == "research",
        )).all()
        receipts = db.scalars(select(ConsentRequestReceipt).where(
            ConsentRequestReceipt.player_id == player_id,
            ConsentRequestReceipt.purpose == "research",
        )).all()
        assert len(events) == 1, f"expected one consent event; count={len(events)}"
        assert len(receipts) == 1, f"expected one request receipt; count={len(receipts)}"
        receipt = receipts[0]
        response_effective_at = effective_at_values[0]
        assert receipt.action == "grant"
        assert receipt.policy_version == policy
        assert receipt.result_status == "granted"
        assert receipt.result_policy_version == policy
        assert _utc_datetime(receipt.result_effective_at) == response_effective_at, (
            f"concurrent receipt mismatch: {_safe_receipt_summary(receipt)}; "
            f"expected status=granted, effective_at={response_effective_at}"
        )
        assert receipt.consent_id == events[0].consent_id
