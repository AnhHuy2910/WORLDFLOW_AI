
"""Local, privacy-minimizing JSONL snapshot storage prototype.

This module is intentionally not connected to source systems.
Callers must provide an explicit sandbox directory, an already validated
Phase A manifest, and an explicit row schema.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import tempfile
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

from .manifest import SourceManifest, validate_manifest
from .registry import SourceRegistry


_SNAPSHOT_ID = re.compile(r"^snapshot_[0-7][0-9A-HJKMNP-TV-Z]{25}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_ROW_KEY = re.compile(r"^[a-z][a-z0-9_.-]{0,63}$")
_TEST_PSEUDONYM = re.compile(r"^test_[0-9a-f]{64}$")
_UUID_TEXT = re.compile(
    r"(?i)(?<![0-9a-f])[0-9a-f]{8}-[0-9a-f]{4}-"
    r"[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}(?![0-9a-f])"
)
_EMAIL = re.compile(r"(?i)\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b")

_FORBIDDEN_ROW_KEYS = frozenset(
    {
        "username", "password", "passwordhash", "passwd", "token",
        "authtoken", "authorization", "email", "phone", "ipaddress",
        "rawid", "rawuuid", "sourceid", "playerid", "gameid",
        "journeyid", "eventid", "guessid", "hintid", "solutionid",
        "solution", "solutionword", "guess", "guessword", "feedback",
        "positionalfeedback", "payload", "event", "eventpayload",
        "rawjson", "payloadjson", "resultjson", "decisionjson",
        "deletionmapping",

        # Additional credential and personal-data field names.
        "apikey", "secret", "secretkey", "clientsecret",
        "emailaddress", "phonenumber", "ip",
        "accesskey", "privatekey", "credential", "credentials",
        "sessionid", "cookie", "refreshtoken",
    }
)

_ALLOWED_TYPES = frozenset({str, int, float, bool})


class SnapshotError(ValueError):
    """Base error for invalid or unsafe snapshot operations."""


class SnapshotPathError(SnapshotError):
    """Raised when a snapshot identifier or path is unsafe."""


class SnapshotAlreadyExistsError(SnapshotError):
    """Raised rather than replacing an immutable snapshot file."""


class SnapshotChecksumError(SnapshotError):
    """Raised when serialized rows do not match the manifest checksum."""


class SnapshotWriteError(SnapshotError):
    """Raised when an atomic snapshot write fails."""


@dataclass(frozen=True, slots=True)
class StoredSnapshot:
    snapshot_id: str
    checksum_sha256: str
    size_bytes: int
    row_count: int


def _safe_row_key(key: object) -> str:
    if not isinstance(key, str) or not _ROW_KEY.fullmatch(key):
        raise SnapshotError("row keys must be lowercase canonical field names")

    normalized = "".join(
        character for character in key.casefold() if character.isalnum()
    )
    if normalized in _FORBIDDEN_ROW_KEYS:
        raise SnapshotError("snapshot row contains a prohibited field")

    return key


def _freeze_schema(schema: Mapping[str, type]) -> Mapping[str, type]:
    """Copy and validate the caller schema before processing any rows."""
    if not isinstance(schema, Mapping) or not schema:
        raise SnapshotError("schema must be a non-empty field-to-type mapping")

    frozen: dict[str, type] = {}

    for key, expected_type in schema.items():
        safe_key = _safe_row_key(key)

        if expected_type not in _ALLOWED_TYPES:
            raise SnapshotError("schema contains an unsupported field type")

        if expected_type is str and not safe_key.endswith("_key"):
            raise SnapshotError(
                "string fields are restricted to pseudonymous *_key fields"
            )

        frozen[safe_key] = expected_type

    return MappingProxyType(frozen)


def _validate_row(
    row: object,
    schema: Mapping[str, type],
) -> dict[str, object]:
    if not isinstance(row, Mapping) or not row:
        raise SnapshotError("each JSONL row must be a non-empty mapping")

    if set(row.keys()) != set(schema.keys()):
        raise SnapshotError("row fields do not exactly match the declared schema")

    clean: dict[str, object] = {}

    for key, expected_type in schema.items():
        value = row[key]

        # Exact type checking prevents bool from being accepted as int.
        if type(value) is not expected_type:
            raise SnapshotError("row value does not match its declared field type")

        if expected_type is float and not math.isfinite(value):
            raise SnapshotError("non-finite numbers are not allowed")

        if expected_type is str:
            if (
                not _TEST_PSEUDONYM.fullmatch(value)
                or _UUID_TEXT.search(value)
                or _EMAIL.search(value)
            ):
                raise SnapshotError(
                    "string values must be pseudonymous test keys"
                )

        clean[key] = value

    return clean


def serialize_jsonl(
    records: Iterable[Mapping[str, object]],
    *,
    schema: Mapping[str, type],
) -> bytes:
    """Serialize non-empty rows deterministically under an explicit schema."""
    if isinstance(records, (str, bytes, Mapping)):
        raise SnapshotError("records must be an iterable of row mappings")

    frozen_schema = _freeze_schema(schema)
    chunks: list[bytes] = []

    try:
        for row in records:
            clean = _validate_row(row, frozen_schema)

            encoded = json.dumps(
                clean,
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=False,
                allow_nan=False,
            ).encode("utf-8")

            chunks.append(encoded + b"\n")

    except SnapshotError:
        raise
    except (TypeError, ValueError, UnicodeError) as exc:
        raise SnapshotError("records could not be serialized safely") from exc

    if not chunks:
        raise SnapshotError("empty snapshots are not allowed")

    return b"".join(chunks)


class SnapshotStore:
    """Write-once JSONL snapshots beneath an explicitly supplied sandbox."""

    def __init__(self, sandbox_root: str | os.PathLike[str]):
        self.root = Path(sandbox_root).expanduser().resolve()

    def path_for(self, snapshot_id: str) -> Path:
        if not isinstance(snapshot_id, str) or not _SNAPSHOT_ID.fullmatch(
            snapshot_id
        ):
            raise SnapshotPathError("snapshot_id is not a canonical snapshot ULID")

        candidate = self.root / f"{snapshot_id}.jsonl"
        resolved = candidate.resolve(strict=False)

        try:
            resolved.relative_to(self.root)
        except ValueError as exc:
            raise SnapshotPathError("snapshot path escapes the sandbox") from exc

        if resolved != candidate:
            raise SnapshotPathError("snapshot path must not resolve through a symlink")

        if candidate.is_symlink():
            raise SnapshotPathError("snapshot destination cannot be a symlink")

        return candidate

    def create(
        self,
        manifest: SourceManifest,
        registry: SourceRegistry,
        records: Iterable[Mapping[str, object]],
        *,
        schema: Mapping[str, type],
    ) -> StoredSnapshot:
        validated = validate_manifest(manifest, registry)

        # Serialization freezes and validates the schema before file creation.
        payload = serialize_jsonl(records, schema=schema)
        row_count = payload.count(b"\n")
        checksum = hashlib.sha256(payload).hexdigest()

        expected = validated.content_hashes.get("snapshot")
        if expected is None or expected != checksum:
            raise SnapshotChecksumError(
                "serialized snapshot checksum does not match the manifest"
            )

        declared_count = validated.row_counts.get("snapshot")
        if declared_count is not None and declared_count != row_count:
            raise SnapshotError(
                "serialized row count does not match manifest row_counts['snapshot']"
            )

        self.root.mkdir(parents=True, exist_ok=True)
        final_path = self.path_for(validated.snapshot_id)

        if final_path.exists() or final_path.is_symlink():
            raise SnapshotAlreadyExistsError(
                "snapshot files are immutable and cannot be overwritten"
            )

        temporary_path: Path | None = None
        descriptor: int | None = None

        try:
            descriptor, temporary_name = tempfile.mkstemp(
                prefix=".snapshot-",
                suffix=".tmp",
                dir=self.root,
            )
            temporary_path = Path(temporary_name)

            with os.fdopen(descriptor, "wb") as output:
                descriptor = None
                output.write(payload)
                output.flush()
                os.fsync(output.fileno())

            # Same-directory hard link publishes the completed file atomically
            # and fails if the destination already exists.
            os.link(temporary_path, final_path)

        except FileExistsError as exc:
            raise SnapshotAlreadyExistsError(
                "snapshot files are immutable and cannot be overwritten"
            ) from exc
        except Exception as exc:
            raise SnapshotWriteError(
                "snapshot write failed; no catalog entry was created"
            ) from exc
        finally:
            if descriptor is not None:
                try:
                    os.close(descriptor)
                except OSError:
                    pass

            if temporary_path is not None:
                try:
                    temporary_path.unlink(missing_ok=True)
                except OSError:
                    pass

        return StoredSnapshot(
            snapshot_id=validated.snapshot_id,
            checksum_sha256=checksum,
            size_bytes=len(payload),
            row_count=row_count,
        )

    def verify(self, snapshot_id: str, expected_checksum: str) -> bool:
        if (
            not isinstance(expected_checksum, str)
            or not _SHA256.fullmatch(expected_checksum)
        ):
            return False

        try:
            path = self.path_for(snapshot_id)
            data = path.read_bytes()
        except (OSError, SnapshotPathError):
            return False

        return hashlib.sha256(data).hexdigest() == expected_checksum

    def read_bytes(self, snapshot_id: str) -> bytes:
        """Read a snapshot after revalidating its sandbox path."""
        return self.path_for(snapshot_id).read_bytes()
