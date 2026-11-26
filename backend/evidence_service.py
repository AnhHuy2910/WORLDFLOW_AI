"""Internal access and lifecycle service for retained consent evidence.

This module deliberately has no default key provider or purge authorizer. The
application must receive both from deployment-controlled composition code;
until then evidence transfer/purge fails closed. It never reads environment
variables, files, or database configuration.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import re
import secrets
import struct
from typing import Protocol
from uuid import UUID, uuid4

from sqlalchemy import delete, select, text
from sqlalchemy.orm import Session

from backend.models import RetainedConsentEvidence, RetainedEvidencePurgeAudit

_PURPOSES = frozenset({"research", "product_personalization"})


class EvidenceError(Exception):
    """Base class for safe evidence-service failures."""


class EvidenceConfigurationUnavailable(EvidenceError):
    pass


class EvidenceAuthorizationDenied(EvidenceError):
    pass


class EvidenceRequestConflict(EvidenceError):
    pass


class EvidenceTransactionRequired(EvidenceError):
    pass


class SubjectReferenceProvider(Protocol):
    """Injectable key boundary; implementations must keep key material private."""

    @property
    def key_version(self) -> str: ...

    @property
    def source_namespace(self) -> str: ...

    def create_reference(self, player_id: UUID, purpose: str, scope: str) -> UUID: ...


class EvidenceAuthorizer(Protocol):
    """Deployment-owned boundary returning a pseudonymous operator UUID."""

    def authorize_read(self, subject_token: UUID, purpose: str) -> UUID | None: ...

    def authorize_purge(
        self, subject_token: UUID, purpose: str, request_id: UUID
    ) -> UUID | None: ...


_subject_reference_provider: SubjectReferenceProvider | None = None


class HmacSubjectReferenceProvider:
    """Purpose/scope-separated HMAC-SHA-256 pseudonym provider.

    Key bytes are supplied by an external secret manager at composition time;
    this class does not retrieve or persist them. Only the key version is
    returned or stored with evidence.
    """

    __slots__ = ("_key", "_key_version", "_source_namespace")

    def __init__(self, key: bytes, key_version: str, source_namespace: str):
        if not isinstance(key, bytes) or len(key) < 32:
            raise EvidenceConfigurationUnavailable(
                "Evidence HMAC key must be injected and contain at least 32 bytes"
            )
        if (
            not isinstance(key_version, str)
            or not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", key_version)
        ):
            raise EvidenceConfigurationUnavailable("Evidence key version is invalid")
        if (
            not isinstance(source_namespace, str)
            or not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", source_namespace)
        ):
            raise EvidenceConfigurationUnavailable("Evidence source namespace is invalid")
        self._key = bytes(key)
        self._key_version = key_version
        self._source_namespace = source_namespace

    @property
    def key_version(self) -> str:
        return self._key_version

    @property
    def source_namespace(self) -> str:
        return self._source_namespace

    def __repr__(self) -> str:
        return (
            f"HmacSubjectReferenceProvider(source_namespace={self._source_namespace!r}, "
            f"key_version={self._key_version!r}, key=<redacted>)"
        )

    def create_reference(self, player_id: UUID, purpose: str, scope: str) -> UUID:
        if not isinstance(player_id, UUID) or player_id.int == 0:
            raise EvidenceError("A valid internal subject identifier is required")
        if not isinstance(purpose, str) or purpose not in _PURPOSES:
            raise EvidenceError("Unsupported evidence purpose")
        if not isinstance(scope, str) or scope not in {"consent_history", "legacy_snapshot"}:
            raise EvidenceError("Unsupported evidence scope")
        message = canonical_subject_message(
            self._source_namespace, self._key_version, purpose, scope, player_id
        )
        digest = hmac.new(self._key, message, hashlib.sha256).digest()
        reference = UUID(bytes=digest[:16])
        if reference.int == 0:
            raise EvidenceError("Could not create a valid evidence subject reference")
        return reference


def canonical_subject_message(
    source_namespace: str,
    key_version: str,
    purpose: str,
    scope: str,
    player_id: UUID,
) -> bytes:
    """Length-prefixed canonical input for the versioned HMAC construction."""
    parts = (
        b"wordflow",
        b"retained-consent-subject-v1",
        source_namespace.encode("utf-8"),
        key_version.encode("utf-8"),
        b"operational-player",
        purpose.encode("ascii"),
        scope.encode("ascii"),
        player_id.bytes,
    )
    return b"".join(struct.pack(">I", len(part)) + part for part in parts)


def get_subject_reference_provider() -> SubjectReferenceProvider | None:
    """Return provider installed by trusted application startup, if any."""
    return _subject_reference_provider


def configure_subject_reference_provider(
    provider: SubjectReferenceProvider | None,
) -> None:
    """Install a vault/KMS-backed provider during trusted process startup.

    Passing ``None`` disables retained-evidence transfer. This is not exposed
    through an API and must not be called with request-controlled key material.
    """
    global _subject_reference_provider
    if provider is not None:
        version = getattr(provider, "key_version", None)
        if (
            not callable(getattr(provider, "create_reference", None))
            or not isinstance(version, str)
            or not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", version)
            or not isinstance(getattr(provider, "source_namespace", None), str)
            or not re.fullmatch(
                r"[A-Za-z0-9._-]{1,64}", getattr(provider, "source_namespace", "")
            )
        ):
            raise EvidenceConfigurationUnavailable("Evidence key provider is invalid")
    _subject_reference_provider = provider


def create_ephemeral_nonproduction_provider(
    *, environment: str, explicitly_enabled: bool
) -> HmacSubjectReferenceProvider | None:
    """Create an in-memory-only key for an explicitly opted-in demo/test run.

    This provider is intentionally unusable when the environment is production.
    Its key rotates on each process start, so it is for disposable development
    and test data only; deployments must use an injected vault/KMS provider.
    """
    if type(explicitly_enabled) is not bool:
        raise EvidenceConfigurationUnavailable("Ephemeral evidence flag must be boolean")
    if not explicitly_enabled:
        return None
    if not isinstance(environment, str) or environment not in {"development", "test"}:
        raise EvidenceConfigurationUnavailable(
            "Ephemeral evidence keys are prohibited outside development/test"
        )
    return HmacSubjectReferenceProvider(
        secrets.token_bytes(32),
        f"ephemeral-{uuid4().hex}",
        f"{environment}-ephemeral",
    )


@dataclass(frozen=True, slots=True)
class EvidenceRetentionPolicy:
    """Policy holder; automatic expiry is disabled unless explicitly approved."""

    automatic_expiry_enabled: bool = False
    retention_period: timedelta | None = None

    def __post_init__(self) -> None:
        if type(self.automatic_expiry_enabled) is not bool:
            raise ValueError("automatic_expiry_enabled must be a boolean")
        if self.retention_period is not None:
            if not isinstance(self.retention_period, timedelta) or self.retention_period <= timedelta(0):
                raise ValueError("retention_period must be a positive duration")
        if self.automatic_expiry_enabled and self.retention_period is None:
            raise ValueError("Automatic expiry requires an approved retention period")

    def expiry_cutoff(self, now: datetime) -> datetime | None:
        if not self.automatic_expiry_enabled:
            return None
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("now must be timezone-aware")
        assert self.retention_period is not None
        return now.astimezone(timezone.utc) - self.retention_period


def _validate_scope(subject_token: UUID, purpose: str) -> None:
    if not isinstance(subject_token, UUID) or subject_token.int == 0:
        raise EvidenceError("A valid evidence subject reference is required")
    if not isinstance(purpose, str) or purpose not in _PURPOSES:
        raise EvidenceError("Unsupported evidence purpose")


def _require_transaction(db: Session) -> None:
    if not db.in_transaction():
        raise EvidenceTransactionRequired("Evidence operations require a caller-owned transaction")


def retrieve_evidence(
    db: Session,
    subject_token: UUID,
    purpose: str,
    *,
    authorizer: EvidenceAuthorizer | None,
) -> list[RetainedConsentEvidence]:
    """Internal retrieval; no public route exposes this operation."""
    _require_transaction(db)
    _validate_scope(subject_token, purpose)
    try:
        actor_reference = (
            authorizer.authorize_read(subject_token, purpose)
            if authorizer is not None else None
        )
    except Exception:
        raise EvidenceAuthorizationDenied("Evidence read is not authorized") from None
    if not isinstance(actor_reference, UUID) or actor_reference.int == 0:
        raise EvidenceAuthorizationDenied("Evidence read is not authorized")
    return list(db.scalars(
        select(RetainedConsentEvidence)
        .where(
            RetainedConsentEvidence.subject_token == subject_token,
            RetainedConsentEvidence.purpose == purpose,
        )
        .order_by(
            RetainedConsentEvidence.event_sequence,
            RetainedConsentEvidence.effective_at,
        )
    ).all())


def purge_evidence(
    db: Session,
    subject_token: UUID,
    purpose: str,
    request_id: UUID,
    *,
    authorizer: EvidenceAuthorizer | None,
) -> int:
    """Authorized, purpose-scoped, idempotent purge inside caller transaction."""
    _require_transaction(db)
    _validate_scope(subject_token, purpose)
    if not isinstance(request_id, UUID) or request_id.int == 0:
        raise EvidenceError("A non-nil purge request ID is required")
    if authorizer is None:
        raise EvidenceAuthorizationDenied("Evidence purge authorization is unavailable")
    try:
        actor_reference = authorizer.authorize_purge(subject_token, purpose, request_id)
    except Exception:
        raise EvidenceAuthorizationDenied("Evidence purge is not authorized") from None
    if not isinstance(actor_reference, UUID) or actor_reference.int == 0:
        raise EvidenceAuthorizationDenied("Evidence purge is not authorized")

    advisory_key = int.from_bytes(
        hashlib.blake2b(
            b"wordflow-retained-evidence-purge-v1" + request_id.bytes,
            digest_size=8,
        ).digest(),
        byteorder="big",
        signed=True,
    )
    db.execute(
        text("SELECT pg_advisory_xact_lock(:lock_key)"),
        {"lock_key": advisory_key},
    )

    previous = db.scalar(
        select(RetainedEvidencePurgeAudit)
        .where(RetainedEvidencePurgeAudit.request_id == request_id)
        .with_for_update()
    )
    if previous is not None:
        if previous.subject_token != subject_token or previous.purpose != purpose:
            raise EvidenceRequestConflict("Purge request ID was already used for another scope")
        return previous.records_purged

    # Lock the full scope so retrieval or concurrent purge cannot observe a
    # partially removed withdrawal/grant chain.
    rows = list(db.scalars(
        select(RetainedConsentEvidence)
        .where(
            RetainedConsentEvidence.subject_token == subject_token,
            RetainedConsentEvidence.purpose == purpose,
        )
        .with_for_update()
    ).all())
    withdrawals = db.execute(
        delete(RetainedConsentEvidence).where(
            RetainedConsentEvidence.subject_token == subject_token,
            RetainedConsentEvidence.purpose == purpose,
            RetainedConsentEvidence.status == "withdrawn",
        )
    )
    grants = db.execute(
        delete(RetainedConsentEvidence).where(
            RetainedConsentEvidence.subject_token == subject_token,
            RetainedConsentEvidence.purpose == purpose,
            RetainedConsentEvidence.status == "granted",
        )
    )
    count = int(withdrawals.rowcount or 0) + int(grants.rowcount or 0)
    db.add(RetainedEvidencePurgeAudit(
        request_id=request_id,
        subject_token=subject_token,
        purpose=purpose,
        actor_reference=actor_reference,
        records_purged=count,
        requested_at=datetime.now(timezone.utc),
    ))
    db.flush()
    return count


__all__ = [
    "EvidenceAuthorizationDenied", "EvidenceConfigurationUnavailable",
    "EvidenceError", "EvidenceRequestConflict", "EvidenceRetentionPolicy",
    "EvidenceTransactionRequired", "HmacSubjectReferenceProvider",
    "SubjectReferenceProvider", "EvidenceAuthorizer", "configure_subject_reference_provider",
    "get_subject_reference_provider", "create_ephemeral_nonproduction_provider",
    "canonical_subject_message",
    "purge_evidence", "retrieve_evidence",
]
