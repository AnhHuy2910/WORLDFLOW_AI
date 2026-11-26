"""Strict, database-free source manifest schema and validator."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from types import MappingProxyType
from typing import Mapping
from urllib.parse import urlsplit

from .registry import DatasetType, Purpose, SourceRegistry


SUPPORTED_MANIFEST_VERSION = "1.0"
_ALIAS = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")
_SAFE_NAME = re.compile(r"^[a-z][a-z0-9_.-]{0,127}$")
_SAFE_SUMMARY_TOKEN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:/+-]{0,127}$")
_ULID = re.compile(r"^[0-9A-HJKMNP-TV-Z]{26}$")
_MANIFEST_ID_PREFIX = "manifest_"
_SNAPSHOT_ID_PREFIX = "snapshot_"
_SCHEMA_VERSION = re.compile(r"^analytics-v[0-9]+(?:\.[0-9]+)*$")
# WordFlow code-version profile: a lowercase commit hash, or a SemVer core
# (optionally tagged with `v`), with only numeric alpha/beta/rc prereleases and
# numeric-build or commit-hash build metadata. This is a deliberate subset of
# SemVer: arbitrary identifiers are excluded so this metadata cannot carry prose.
_CODE_VERSION = re.compile(
    r"^(?:[0-9a-f]{6,40}|v?(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)"
    r"(?:-(?:alpha|beta|rc)\.(?:0|[1-9][0-9]*))?"
    r"(?:\+(?:build\.[0-9]+|sha\.[0-9a-f]{6,40}))?)$"
)
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_UUID_TEXT = re.compile(
    r"(?i)(?<![0-9a-f])[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}(?![0-9a-f])"
)
_EMAIL = re.compile(r"(?i)\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b")
_PHONE = re.compile(r"(?<!\w)\+?[0-9][0-9 ().-]{7,}[0-9](?!\w)")
_CREDENTIAL = re.compile(r"(?i)\b(password|passwd|secret|token|api[_-]?key)\s*[:=]")
_FORBIDDEN_KEYS = frozenset(
    {
        "username", "password", "passwordhash", "passwd", "secret", "token",
        "authtoken", "authorization", "connectionstring", "databaseurl", "dsn",
        "rawid", "rawuuid", "sourceid", "playerid", "gameid", "journeyid",
        "eventid", "guessid", "hintid", "solutionid", "guessword", "solution",
        "solutionword", "feedback", "resultjson", "payloadjson", "deletionmapping",
        "email", "phone", "phone number", "ipaddress", "apikey", "cookie",
    }
)
_SUMMARY_ENUMS = {
    "provenance_evidence_summary": {
        "simulator_version": frozenset({"synthetic-v1", "synthetic-v2.1"}),
        "game_policy_version": frozenset({"synthetic-v1", "synthetic-v2.1"}),
        "source_class": frozenset({"production", "synthetic", "test"}),
        "lineage_status": frozenset({"verified", "unverified", "unknown"}),
    },
    "consent_validation_summary": {
        "consent_gate": frozenset({
            "validated", "not_applicable_synthetic", "excluded_no_consent",
            "excluded_withdrawn", "excluded_history_unknown",
        }),
        "consent_version_status": frozenset({"matched", "mismatched", "unknown", "not_applicable"}),
    },
}


class ManifestValidationError(ValueError):
    """Raised when a manifest is incomplete, unsafe, or not registry-approved."""


class QualityStatus(StrEnum):
    PASS = "PASS"
    WARN = "WARN"
    FAIL = "FAIL"
    QUARANTINE = "QUARANTINE"


@dataclass(frozen=True, slots=True)
class SourceManifest:
    manifest_id: str
    manifest_version: str
    snapshot_id: str
    source_namespace_alias: str
    dataset_type: DatasetType
    purpose: Purpose
    extracted_at: datetime
    as_of: datetime
    schema_version: str
    code_version: str
    provenance_evidence_summary: Mapping[str, str | int | bool]
    consent_validation_summary: Mapping[str, str | int | bool]
    row_counts: Mapping[str, int]
    quality_counts: Mapping[str, int]
    content_hashes: Mapping[str, str]
    quality_status: QualityStatus


def _normalize_key(value: str) -> str:
    return "".join(ch for ch in value.casefold() if ch.isalnum())


def _check_key_name(key: object) -> None:
    if not isinstance(key, str) or not _SAFE_NAME.fullmatch(key):
        raise ManifestValidationError("summary/count keys must be safe canonical names")
    if _normalize_key(key) in _FORBIDDEN_KEYS:
        raise ManifestValidationError("manifest contains a forbidden field name")


def _check_safe_text(value: object, field: str) -> None:
    if not isinstance(value, str) or not value or value.strip() != value:
        raise ManifestValidationError(f"{field} must be a non-empty canonical string")
    if any(unicodedata.category(ch).startswith("C") for ch in value):
        raise ManifestValidationError(f"{field} contains control characters")
    lowered = value.casefold()
    if "postgresql://" in lowered or "postgresql+" in lowered or "postgres://" in lowered:
        raise ManifestValidationError("manifest must not contain a database URL")
    if "password=" in lowered or "token=" in lowered or "secret=" in lowered:
        raise ManifestValidationError("manifest must not contain credentials or secrets")
    if _CREDENTIAL.search(value) or _EMAIL.search(value) or _PHONE.search(value):
        raise ManifestValidationError(f"{field} appears to contain PII or a secret")
    if _UUID_TEXT.search(value):
        raise ManifestValidationError(f"{field} must not contain a raw UUID")
    if "@" in value:
        # Reject URI userinfo even when the scheme is not PostgreSQL.
        parsed = urlsplit(value)
        if parsed.scheme and parsed.netloc and "@" in parsed.netloc:
            raise ManifestValidationError(f"{field} must not contain URI credentials")


def _validate_summary(value: Mapping[str, object], field: str) -> Mapping[str, str | int | bool]:
    if not isinstance(value, Mapping):
        raise ManifestValidationError(f"{field} must be an aggregate mapping")
    result: dict[str, str | int | bool] = {}
    for key, item in value.items():
        _check_key_name(key)
        if isinstance(item, bool):
            result[key] = item
        elif isinstance(item, int) and item >= 0:
            result[key] = item
        elif isinstance(item, str):
            _check_safe_text(item, f"{field}.{key}")
            # Summary text is metadata, never free-form prose. A token-only
            # contract prevents arbitrary names/identifiers from entering a
            # manifest where heuristic PII detection would be incomplete.
            allowed_values = _SUMMARY_ENUMS.get(field, {}).get(key)
            if not _SAFE_SUMMARY_TOKEN.fullmatch(item) or allowed_values is None or item not in allowed_values:
                raise ManifestValidationError(f"{field}.{key} must be a safe summary token")
            result[key] = item
        else:
            raise ManifestValidationError(f"{field} values must be safe scalar summaries")
    return MappingProxyType(result)


def _validate_counts(value: Mapping[str, int], field: str) -> Mapping[str, int]:
    if not isinstance(value, Mapping):
        raise ManifestValidationError(f"{field} must be a mapping")
    result: dict[str, int] = {}
    for key, count in value.items():
        _check_key_name(key)
        if type(count) is not int or count < 0:
            raise ManifestValidationError(f"{field} counts must be non-negative integers")
        result[key] = count
    return MappingProxyType(result)


def validate_manifest(manifest: SourceManifest, registry: SourceRegistry) -> SourceManifest:
    """Validate a caller-provided manifest; this function never creates one."""
    if not isinstance(manifest, SourceManifest):
        raise ManifestValidationError("manifest must be a SourceManifest")
    if type(registry) is not SourceRegistry:
        raise ManifestValidationError("registry must be an exact SourceRegistry")
    if not isinstance(manifest.manifest_id, str) or not manifest.manifest_id.startswith(_MANIFEST_ID_PREFIX):
        raise ManifestValidationError("manifest_id must use the manifest_ prefix")
    manifest_ulid = manifest.manifest_id.removeprefix(_MANIFEST_ID_PREFIX)
    if not _ULID.fullmatch(manifest_ulid) or manifest_ulid[0] not in "01234567":
        raise ManifestValidationError("manifest_id must contain a valid 26-character ULID")
    if not isinstance(manifest.snapshot_id, str) or not manifest.snapshot_id.startswith(_SNAPSHOT_ID_PREFIX):
        raise ManifestValidationError("snapshot_id must use the snapshot_ prefix")
    snapshot_ulid = manifest.snapshot_id.removeprefix(_SNAPSHOT_ID_PREFIX)
    if not _ULID.fullmatch(snapshot_ulid) or snapshot_ulid[0] not in "01234567":
        raise ManifestValidationError("snapshot_id must contain a valid 26-character ULID")
    if manifest.manifest_version != SUPPORTED_MANIFEST_VERSION:
        raise ManifestValidationError("unsupported manifest version")
    _check_safe_text(manifest.manifest_id, "manifest_id")
    _check_safe_text(manifest.snapshot_id, "snapshot_id")
    if not isinstance(manifest.source_namespace_alias, str) or not _ALIAS.fullmatch(manifest.source_namespace_alias):
        raise ManifestValidationError("source namespace must be a registered-style alias")
    if not isinstance(manifest.dataset_type, DatasetType):
        raise ManifestValidationError("dataset_type must be a DatasetType")
    if not isinstance(manifest.purpose, Purpose):
        raise ManifestValidationError("purpose must be a Purpose")
    try:
        registry.resolve(manifest.source_namespace_alias, manifest.dataset_type, manifest.purpose)
    except (ValueError, TypeError) as exc:
        raise ManifestValidationError("source namespace/dataset/purpose is not registered") from exc

    for name in ("schema_version", "code_version"):
        value = getattr(manifest, name)
        _check_safe_text(value, name)
        pattern = _SCHEMA_VERSION if name == "schema_version" else _CODE_VERSION
        if not isinstance(value, str) or not pattern.fullmatch(value):
            raise ManifestValidationError(f"{name} must use its documented version format")
    for name in ("extracted_at", "as_of"):
        value = getattr(manifest, name)
        if not isinstance(value, datetime):
            raise ManifestValidationError(f"{name} must be timezone-aware")
        try:
            if value.tzinfo is None or value.utcoffset() is None:
                raise ManifestValidationError(f"{name} must be timezone-aware")
        except ManifestValidationError:
            raise
        except Exception as exc:
            raise ManifestValidationError(f"{name} has invalid timezone information") from exc
    try:
        if manifest.as_of > manifest.extracted_at:
            raise ManifestValidationError("as_of cannot be later than extracted_at")
    except ManifestValidationError:
        raise
    except Exception as exc:
        raise ManifestValidationError("manifest timestamps cannot be compared") from exc

    if not isinstance(manifest.quality_status, QualityStatus):
        raise ManifestValidationError("quality_status is invalid")

    if not isinstance(manifest.content_hashes, Mapping) or not manifest.content_hashes:
        raise ManifestValidationError("content_hashes must contain at least one digest")
    hashes: dict[str, str] = {}
    for name, digest in manifest.content_hashes.items():
        _check_key_name(name)
        if not isinstance(digest, str) or not _SHA256.fullmatch(digest):
            raise ManifestValidationError("content hash must be 64 lowercase SHA-256 hex characters")
        hashes[name] = digest

    # Validate all free-text summaries so URLs, credentials, raw UUIDs and PII
    # cannot be smuggled into evidence fields. These are aggregate summaries only.
    provenance = _validate_summary(manifest.provenance_evidence_summary, "provenance_evidence_summary")
    consent = _validate_summary(manifest.consent_validation_summary, "consent_validation_summary")
    rows = _validate_counts(manifest.row_counts, "row_counts")
    quality = _validate_counts(manifest.quality_counts, "quality_counts")

    return SourceManifest(
        manifest_id=manifest.manifest_id,
        manifest_version=manifest.manifest_version,
        snapshot_id=manifest.snapshot_id,
        source_namespace_alias=manifest.source_namespace_alias,
        dataset_type=manifest.dataset_type,
        purpose=manifest.purpose,
        extracted_at=manifest.extracted_at,
        as_of=manifest.as_of,
        schema_version=manifest.schema_version,
        code_version=manifest.code_version,
        provenance_evidence_summary=provenance,
        consent_validation_summary=consent,
        row_counts=rows,
        quality_counts=quality,
        content_hashes=MappingProxyType(hashes),
        quality_status=manifest.quality_status,
    )
