"""Transactional service for purpose-specific consent history.

The caller owns the SQLAlchemy transaction. In the application this is the
transaction opened by ``backend.db.get_db``; this module never commits or
starts a nested transaction.
"""

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Literal
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.config import get_settings
from backend.models import (
    ConsentHistoryCoverage,
    ConsentRequestReceipt,
    Player,
    PlayerConsentHistory,
)

ConsentPurpose = Literal["research", "product_personalization"]
_PURPOSES = frozenset({"research", "product_personalization"})


@dataclass(frozen=True, slots=True)
class ConsentResult:
    """Safe service result; intentionally contains no player or history ID."""

    purpose: ConsentPurpose
    status: Literal["granted", "withdrawn"]
    policy_version: str
    effective_at: datetime


class ConsentServiceError(Exception):
    """Base class for expected consent service failures."""


class ConsentInputError(ConsentServiceError, ValueError):
    pass


class ConsentTransactionRequired(ConsentServiceError, RuntimeError):
    pass


class ConsentPlayerNotFound(ConsentServiceError):
    pass


class ConsentCoverageUnavailable(ConsentServiceError):
    pass


class ConsentIdempotencyConflict(ConsentServiceError):
    pass


class ConsentNotGranted(ConsentServiceError):
    pass


def _validate_request(
    purpose: str,
    request_id: UUID,
    action: str,
    policy_version: str,
) -> tuple[ConsentPurpose, str]:
    if not isinstance(purpose, str) or purpose not in _PURPOSES:
        raise ConsentInputError("Unsupported consent purpose")
    if not isinstance(request_id, UUID) or request_id.int == 0:
        raise ConsentInputError("A non-nil request_id is required")
    if not isinstance(action, str) or action not in {"grant", "withdraw"}:
        raise ConsentInputError("Unsupported consent action")
    if not isinstance(policy_version, str):
        raise ConsentInputError("A valid policy_version is required")

    normalized_version = policy_version.strip()
    if not normalized_version or len(normalized_version) > 64:
        raise ConsentInputError("A valid policy_version is required")

    return purpose, normalized_version  # type: ignore[return-value]


def _validate_current_policy(
    purpose: ConsentPurpose, policy_version: str
) -> None:
    settings = get_settings()
    expected_version = (
        settings.research_consent_policy_version
        if purpose == "research"
        else settings.product_personalization_consent_policy_version
    )
    if policy_version != expected_version:
        raise ConsentInputError("policy_version does not match the configured policy")


def _require_caller_transaction(db: Session) -> None:
    if not db.in_transaction():
        raise ConsentTransactionRequired(
            "Consent operations require an active caller-owned transaction"
        )


def _lock_player(db: Session, player_id: UUID) -> None:
    player = db.scalar(
        select(Player).where(Player.id == player_id).with_for_update()
    )
    if player is None:
        raise ConsentPlayerNotFound("Player does not exist")


def _find_request(
    db: Session, player_id: UUID, purpose: ConsentPurpose, request_id: UUID
) -> PlayerConsentHistory | None:
    return db.scalar(
        select(PlayerConsentHistory).where(
            PlayerConsentHistory.player_id == player_id,
            PlayerConsentHistory.purpose == purpose,
            PlayerConsentHistory.request_id == request_id,
        )
    )


def _find_receipt(
    db: Session, player_id: UUID, purpose: ConsentPurpose, request_id: UUID
) -> ConsentRequestReceipt | None:
    return db.scalar(
        select(ConsentRequestReceipt).where(
            ConsentRequestReceipt.player_id == player_id,
            ConsentRequestReceipt.purpose == purpose,
            ConsentRequestReceipt.request_id == request_id,
        )
    )


def _result(row: PlayerConsentHistory) -> ConsentResult:
    return ConsentResult(
        purpose=row.purpose,  # type: ignore[arg-type]
        status=row.status,  # type: ignore[arg-type]
        policy_version=row.policy_version,
        effective_at=row.effective_at,
    )


def _replay_or_conflict(
    existing: PlayerConsentHistory,
    action: Literal["granted", "withdrawn"],
    policy_version: str,
) -> ConsentResult:
    if existing.status != action or existing.policy_version != policy_version:
        raise ConsentIdempotencyConflict(
            "request_id was already used with a different consent action or payload"
        )
    return _result(existing)


def _replay_receipt_or_conflict(
    receipt: ConsentRequestReceipt,
    action: Literal["grant", "withdraw"],
    policy_version: str,
) -> ConsentResult:
    if receipt.action != action or receipt.policy_version != policy_version:
        raise ConsentIdempotencyConflict(
            "request_id was already used with a different consent action or payload"
        )
    return ConsentResult(
        purpose=receipt.purpose,  # type: ignore[arg-type]
        status=receipt.result_status,  # type: ignore[arg-type]
        policy_version=receipt.result_policy_version,
        effective_at=receipt.result_effective_at,
    )


def _require_complete_coverage(
    db: Session, player_id: UUID, purpose: ConsentPurpose, now: datetime
) -> None:
    coverage = db.scalar(
        select(ConsentHistoryCoverage)
        .where(
            ConsentHistoryCoverage.player_id == player_id,
            ConsentHistoryCoverage.purpose == purpose,
        )
        .with_for_update()
    )
    if (
        coverage is None
        or coverage.coverage_status != "complete"
        or coverage.history_complete_from is None
        or coverage.history_complete_from > now
    ):
        raise ConsentCoverageUnavailable(
            "Consent history coverage is missing or incomplete"
        )


def _latest_event(
    db: Session, player_id: UUID, purpose: ConsentPurpose
) -> PlayerConsentHistory | None:
    return db.scalar(
        select(PlayerConsentHistory)
        .where(
            PlayerConsentHistory.player_id == player_id,
            PlayerConsentHistory.purpose == purpose,
        )
        .order_by(PlayerConsentHistory.event_sequence.desc())
        .limit(1)
    )


def _next_sequence(
    db: Session, player_id: UUID, purpose: ConsentPurpose
) -> int:
    current = db.scalar(
        select(func.max(PlayerConsentHistory.event_sequence)).where(
            PlayerConsentHistory.player_id == player_id,
            PlayerConsentHistory.purpose == purpose,
        )
    )
    return (current or 0) + 1


def _record_event(
    db: Session,
    *,
    player_id: UUID,
    purpose: ConsentPurpose,
    status: Literal["granted", "withdrawn"],
    request_id: UUID,
    policy_version: str,
    sequence: int,
    effective_at: datetime,
    grant: PlayerConsentHistory | None = None,
) -> PlayerConsentHistory:
    row = PlayerConsentHistory(
        consent_id=uuid4(),
        player_id=player_id,
        purpose=purpose,
        status=status,
        policy_version=policy_version,
        effective_at=effective_at,
        request_id=request_id,
        record_origin="user_action",
        event_sequence=sequence,
        withdraws_consent_id=grant.consent_id if grant is not None else None,
        withdraws_consent_status="granted" if grant is not None else None,
    )
    db.add(row)
    # Flush surfaces constraint violations inside the caller's transaction;
    # commit/rollback remains the caller's responsibility.
    db.flush()
    return row


def _record_receipt(
    db: Session,
    *,
    player_id: UUID,
    purpose: ConsentPurpose,
    request_id: UUID,
    action: Literal["grant", "withdraw"],
    policy_version: str,
    result: ConsentResult,
    consent_id: UUID | None,
) -> ConsentResult:
    db.add(
        ConsentRequestReceipt(
            player_id=player_id,
            purpose=purpose,
            request_id=request_id,
            action=action,
            policy_version=policy_version,
            result_status=result.status,
            result_policy_version=result.policy_version,
            result_effective_at=result.effective_at,
            consent_id=consent_id,
        )
    )
    db.flush()
    return result


def grant_consent(
    db: Session,
    player_id: UUID,
    purpose: ConsentPurpose,
    request_id: UUID,
    policy_version: str,
) -> ConsentResult:
    """Grant consent, or return the existing state without a duplicate event."""
    _require_caller_transaction(db)
    purpose, policy_version = _validate_request(
        purpose, request_id, "grant", policy_version
    )
    _lock_player(db, player_id)

    existing_receipt = _find_receipt(db, player_id, purpose, request_id)
    if existing_receipt is not None:
        return _replay_receipt_or_conflict(
            existing_receipt, "grant", policy_version
        )

    existing_request = _find_request(db, player_id, purpose, request_id)
    if existing_request is not None:
        return _replay_or_conflict(existing_request, "granted", policy_version)

    _validate_current_policy(purpose, policy_version)
    now = datetime.now(timezone.utc)
    _require_complete_coverage(db, player_id, purpose, now)
    latest = _latest_event(db, player_id, purpose)
    if latest is not None and latest.status == "granted":
        return _record_receipt(
            db,
            player_id=player_id,
            purpose=purpose,
            request_id=request_id,
            action="grant",
            policy_version=policy_version,
            result=_result(latest),
            consent_id=None,
        )

    event_row = _record_event(
        db,
        player_id=player_id,
        purpose=purpose,
        status="granted",
        request_id=request_id,
        policy_version=policy_version,
        sequence=_next_sequence(db, player_id, purpose),
        effective_at=now,
    )
    return _record_receipt(
        db,
        player_id=player_id,
        purpose=purpose,
        request_id=request_id,
        action="grant",
        policy_version=policy_version,
        result=_result(event_row),
        consent_id=event_row.consent_id,
    )


def withdraw_consent(
    db: Session,
    player_id: UUID,
    purpose: ConsentPurpose,
    request_id: UUID,
    policy_version: str,
) -> ConsentResult:
    """Withdraw current consent, or return the withdrawn state without an event."""
    _require_caller_transaction(db)
    purpose, policy_version = _validate_request(
        purpose, request_id, "withdraw", policy_version
    )
    _lock_player(db, player_id)

    existing_receipt = _find_receipt(db, player_id, purpose, request_id)
    if existing_receipt is not None:
        return _replay_receipt_or_conflict(
            existing_receipt, "withdraw", policy_version
        )

    existing_request = _find_request(db, player_id, purpose, request_id)
    if existing_request is not None:
        return _replay_or_conflict(existing_request, "withdrawn", policy_version)

    _validate_current_policy(purpose, policy_version)
    now = datetime.now(timezone.utc)
    _require_complete_coverage(db, player_id, purpose, now)
    latest = _latest_event(db, player_id, purpose)
    if latest is None:
        raise ConsentNotGranted("Consent has never been granted for this purpose")
    if latest.status == "withdrawn":
        return _record_receipt(
            db,
            player_id=player_id,
            purpose=purpose,
            request_id=request_id,
            action="withdraw",
            policy_version=policy_version,
            result=_result(latest),
            consent_id=None,
        )

    event_row = _record_event(
        db,
        player_id=player_id,
        purpose=purpose,
        status="withdrawn",
        request_id=request_id,
        policy_version=policy_version,
        sequence=_next_sequence(db, player_id, purpose),
        effective_at=now,
        grant=latest,
    )
    return _record_receipt(
        db,
        player_id=player_id,
        purpose=purpose,
        request_id=request_id,
        action="withdraw",
        policy_version=policy_version,
        result=_result(event_row),
        consent_id=event_row.consent_id,
    )
