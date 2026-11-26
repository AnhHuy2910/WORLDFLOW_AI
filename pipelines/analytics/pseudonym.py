"""Canonical HMAC pseudonymization interface; no environment or KMS access."""

from __future__ import annotations

import hashlib
import hmac
import re
import unicodedata
from dataclasses import dataclass, field
from uuid import UUID


ALGORITHM_VERSION = "hmac-sha256-uuid-v1"
_KEY_VERSION = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_CANONICAL_UUID = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
_DOMAIN = "wordflow-analytics-pseudonym-v1"
_MAX_SEGMENT_BYTES = (1 << 32) - 1


class PseudonymizationError(ValueError):
    """Raised when metadata, key, or source identifier cannot be canonicalized."""


@dataclass(frozen=True, slots=True)
class PseudonymousIdentifier:
    value: str
    key_version: str
    algorithm_version: str = ALGORITHM_VERSION


def canonical_uuid_bytes(source_identifier: UUID | str) -> bytes:
    """Accept only UUID objects or canonical dashed UUID strings."""
    if isinstance(source_identifier, UUID):
        return source_identifier.bytes
    if not isinstance(source_identifier, str) or not _CANONICAL_UUID.fullmatch(source_identifier):
        raise PseudonymizationError("source identifier must be a canonical UUID")
    try:
        return UUID(source_identifier).bytes
    except ValueError as exc:
        raise PseudonymizationError("source identifier is not a valid UUID") from exc


def _canonical_metadata(value: str, label: str) -> bytes:
    if not isinstance(value, str) or not value:
        raise PseudonymizationError(f"{label} must be a non-empty string")
    normalized = unicodedata.normalize("NFC", value)
    if normalized != value or normalized.strip() != normalized:
        raise PseudonymizationError(f"{label} must be NFC-normalized without surrounding whitespace")
    if any(unicodedata.category(ch).startswith("C") for ch in normalized):
        raise PseudonymizationError(f"{label} must not contain control characters")
    encoded = normalized.encode("utf-8", errors="strict")
    if len(encoded) > _MAX_SEGMENT_BYTES:
        raise PseudonymizationError(f"{label} is too long")
    return encoded


def _length_prefix(value: bytes) -> bytes:
    if len(value) > _MAX_SEGMENT_BYTES:
        raise PseudonymizationError("canonical segment is too long")
    return len(value).to_bytes(4, byteorder="big", signed=False) + value


def canonical_message(
    *,
    source_namespace: str,
    purpose: str,
    entity_type: str,
    source_identifier: UUID | str,
    key_version: str,
) -> bytes:
    """Encode all metadata unambiguously with domain and purpose separation."""
    if not isinstance(key_version, str) or not _KEY_VERSION.fullmatch(key_version):
        raise PseudonymizationError("key_version is invalid")
    segments = (
        _canonical_metadata(_DOMAIN, "domain"),
        _canonical_metadata(source_namespace, "source_namespace"),
        _canonical_metadata(purpose, "purpose"),
        _canonical_metadata(entity_type, "entity_type"),
        _canonical_metadata(key_version, "key_version"),
        b"\x01" + canonical_uuid_bytes(source_identifier),
    )
    return b"".join(_length_prefix(segment) for segment in segments)


@dataclass(frozen=True, slots=True)
class HMACPseudonymizer:
    """Pseudonymizer accepting an explicit key; it never reads environment/KMS."""

    key: bytes = field(repr=False)
    key_version: str

    def __post_init__(self) -> None:
        if not isinstance(self.key, bytes) or len(self.key) < 32:
            raise PseudonymizationError("an explicit key of at least 32 bytes is required")
        if not isinstance(self.key_version, str) or not _KEY_VERSION.fullmatch(self.key_version):
            raise PseudonymizationError("key_version is invalid")

    def pseudonymize(
        self,
        *,
        source_namespace: str,
        purpose: str,
        entity_type: str,
        source_identifier: UUID | str,
    ) -> PseudonymousIdentifier:
        message = canonical_message(
            source_namespace=source_namespace,
            purpose=purpose,
            entity_type=entity_type,
            source_identifier=source_identifier,
            key_version=self.key_version,
        )
        digest = hmac.new(self.key, message, hashlib.sha256).hexdigest()
        return PseudonymousIdentifier(digest, self.key_version)

    def __repr__(self) -> str:
        return f"HMACPseudonymizer(key=<redacted>, key_version={self.key_version!r})"
