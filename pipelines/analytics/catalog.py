
"""Local immutable JSON catalog for analytics snapshots.

This module stores snapshot metadata only.
It does not connect to source databases or read environment variables.
"""
from __future__ import annotations

import json
import os
import re
import tempfile

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path


_SNAPSHOT_ID = re.compile(r"^snapshot_[0-7][0-9A-HJKMNP-TV-Z]{25}$")
_MANIFEST_ID = re.compile(r"^manifest_[0-7][0-9A-HJKMNP-TV-Z]{25}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_ALIAS = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")
_SAFE_TOKEN = re.compile(r"^[a-z][a-z0-9_]{0,63}$")


class CatalogError(ValueError):
    """Base exception for catalog errors."""


class CatalogEntryExistsError(CatalogError):
    """Raised when a snapshot is already registered."""


class CatalogEntryNotFoundError(CatalogError):
    """Raised when a snapshot is not found."""


class CatalogIntegrityError(CatalogError):
    """Raised when catalog metadata is invalid or inconsistent."""


class CatalogWriteError(CatalogError):
    """Raised when catalog persistence fails."""


def _reject_duplicate_keys(pairs):
    """Reject duplicate keys in every JSON object."""
    result = {}

    for key, value in pairs:
        if key in result:
            raise CatalogIntegrityError(
                "Duplicate JSON object key detected"
            )
        result[key] = value

    return result


@dataclass(frozen=True, slots=True)
class CatalogEntry:
    snapshot_id: str
    manifest_id: str
    source_namespace_alias: str
    dataset_type: str
    purpose: str
    checksum_sha256: str
    size_bytes: int
    row_count: int
    created_at: str


def _validate_entry(entry: CatalogEntry) -> CatalogEntry:
    if type(entry) is not CatalogEntry:
        raise CatalogIntegrityError("entry must be a CatalogEntry")

    if not _SNAPSHOT_ID.fullmatch(entry.snapshot_id):
        raise CatalogIntegrityError("Invalid snapshot_id")

    if not _MANIFEST_ID.fullmatch(entry.manifest_id):
        raise CatalogIntegrityError("Invalid manifest_id")

    if not _ALIAS.fullmatch(entry.source_namespace_alias):
        raise CatalogIntegrityError("Invalid source_namespace_alias")

    if not _SAFE_TOKEN.fullmatch(entry.dataset_type):
        raise CatalogIntegrityError("Invalid dataset_type")

    if not _SAFE_TOKEN.fullmatch(entry.purpose):
        raise CatalogIntegrityError("Invalid purpose")

    if not _SHA256.fullmatch(entry.checksum_sha256):
        raise CatalogIntegrityError("Invalid checksum_sha256")

    if type(entry.size_bytes) is not int or entry.size_bytes < 0:
        raise CatalogIntegrityError("Invalid size_bytes")

    if type(entry.row_count) is not int or entry.row_count <= 0:
        raise CatalogIntegrityError("Invalid row_count")

    if type(entry.created_at) is not str:
        raise CatalogIntegrityError("Invalid created_at")

    try:
        created_at = datetime.fromisoformat(entry.created_at)
    except ValueError as exc:
        raise CatalogIntegrityError("Invalid created_at") from exc

    if created_at.tzinfo is None or created_at.utcoffset() is None:
        raise CatalogIntegrityError("created_at must be timezone-aware")

    return entry


class SnapshotCatalog:
    """Persistent JSON catalog for snapshot metadata.

    Intended for a single writer at a time.
    Snapshot payloads are stored separately by SnapshotStore.
    """

    def __init__(self, catalog_path: str | Path):
        supplied_path = Path(catalog_path).expanduser().absolute()

        if supplied_path.is_symlink():
            raise CatalogIntegrityError(
                "Catalog path must not be a symbolic link"
            )

        self.path = supplied_path

    def _load(self) -> dict[str, CatalogEntry]:
        if not self.path.exists():
            return {}

        if self.path.is_symlink():
            raise CatalogIntegrityError(
                "Catalog file must not be a symbolic link"
            )

        try:
            raw = json.loads(
                self.path.read_text(encoding="utf-8"),
                object_pairs_hook=_reject_duplicate_keys,
            )
        except (
            OSError,
            UnicodeError,
            json.JSONDecodeError,
            CatalogIntegrityError,
        ) as exc:
            raise CatalogIntegrityError(
                "Unable to read or validate catalog"
            ) from exc

        if type(raw) is not dict:
            raise CatalogIntegrityError("Invalid catalog root")

        if set(raw) != {"version", "entries"}:
            raise CatalogIntegrityError("Invalid catalog structure")

        if type(raw["version"]) is not int or raw["version"] != 1:
            raise CatalogIntegrityError("Unsupported catalog version")

        if type(raw["entries"]) is not list:
            raise CatalogIntegrityError("Invalid catalog entries")

        entries: dict[str, CatalogEntry] = {}

        for item in raw["entries"]:
            if type(item) is not dict:
                raise CatalogIntegrityError("Invalid catalog entry")

            try:
                entry = CatalogEntry(**item)
                _validate_entry(entry)
            except (TypeError, CatalogError) as exc:
                raise CatalogIntegrityError(
                    "Invalid catalog entry"
                ) from exc

            if entry.snapshot_id in entries:
                raise CatalogIntegrityError(
                    "Duplicate snapshot_id in catalog"
                )

            entries[entry.snapshot_id] = entry

        return entries

    def _write(self, entries: dict[str, CatalogEntry]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)

        if self.path.is_symlink():
            raise CatalogIntegrityError(
                "Catalog file must not be a symbolic link"
            )

        payload = {
            "version": 1,
            "entries": [
                asdict(entries[key])
                for key in sorted(entries)
            ],
        }

        encoded = json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )

        temp_path: str | None = None

        try:
            fd, temp_path = tempfile.mkstemp(
                prefix=f".{self.path.name}.",
                suffix=".tmp",
                dir=self.path.parent,
            )

            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(encoded)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())

            os.replace(temp_path, self.path)
            temp_path = None

        except OSError as exc:
            raise CatalogWriteError(
                "Unable to persist catalog"
            ) from exc

        finally:
            if temp_path is not None:
                try:
                    os.unlink(temp_path)
                except FileNotFoundError:
                    pass

    def register(
        self,
        stored_snapshot,
        manifest,
        registry,
    ) -> CatalogEntry:
        """Validate and register a stored snapshot."""

        from .manifest import SourceManifest, validate_manifest
        from .snapshot import StoredSnapshot

        if type(stored_snapshot) is not StoredSnapshot:
            raise CatalogIntegrityError(
                "stored_snapshot must be an exact StoredSnapshot instance"
            )

        if type(manifest) is not SourceManifest:
            raise CatalogIntegrityError(
                "manifest must be an exact SourceManifest instance"
            )

        try:
            validated_manifest = validate_manifest(
                manifest,
                registry,
            )
        except Exception as exc:
            raise CatalogIntegrityError(
                "Manifest validation failed"
            ) from exc

        if stored_snapshot.snapshot_id != validated_manifest.snapshot_id:
            raise CatalogIntegrityError("Snapshot ID mismatch")

        if (
            stored_snapshot.checksum_sha256
            != validated_manifest.content_hashes["snapshot"]
        ):
            raise CatalogIntegrityError("Snapshot checksum mismatch")

        if type(stored_snapshot.size_bytes) is not int:
            raise CatalogIntegrityError("Invalid snapshot size")

        if type(stored_snapshot.row_count) is not int:
            raise CatalogIntegrityError("Invalid snapshot row count")

        if stored_snapshot.size_bytes < 0:
            raise CatalogIntegrityError("Invalid snapshot size")

        if stored_snapshot.row_count <= 0:
            raise CatalogIntegrityError("Invalid snapshot row count")

        entry = CatalogEntry(
            snapshot_id=validated_manifest.snapshot_id,
            manifest_id=validated_manifest.manifest_id,
            source_namespace_alias=(
                validated_manifest.source_namespace_alias
            ),
            dataset_type=validated_manifest.dataset_type.value,
            purpose=validated_manifest.purpose.value,
            checksum_sha256=stored_snapshot.checksum_sha256,
            size_bytes=stored_snapshot.size_bytes,
            row_count=stored_snapshot.row_count,
            created_at=datetime.now(timezone.utc).isoformat(),
        )

        _validate_entry(entry)

        entries = self._load()

        if entry.snapshot_id in entries:
            raise CatalogEntryExistsError(
                f"Snapshot already registered: {entry.snapshot_id}"
            )

        entries[entry.snapshot_id] = entry
        self._write(entries)

        return entry

    def get(self, snapshot_id: str) -> CatalogEntry:
        if type(snapshot_id) is not str:
            raise CatalogIntegrityError("Invalid snapshot_id")

        entries = self._load()

        try:
            return entries[snapshot_id]
        except KeyError as exc:
            raise CatalogEntryNotFoundError(
                f"Snapshot not found: {snapshot_id}"
            ) from exc

    def list(
        self,
        *,
        source_namespace_alias: str | None = None,
        purpose: str | None = None,
    ) -> tuple[CatalogEntry, ...]:

        if (
            source_namespace_alias is not None
            and (
                type(source_namespace_alias) is not str
                or not _ALIAS.fullmatch(source_namespace_alias)
            )
        ):
            raise CatalogIntegrityError(
                "Invalid source_namespace_alias filter"
            )

        if (
            purpose is not None
            and (
                type(purpose) is not str
                or not _SAFE_TOKEN.fullmatch(purpose)
            )
        ):
            raise CatalogIntegrityError("Invalid purpose filter")

        entries = self._load()

        result = [
            entry
            for entry in entries.values()
            if (
                source_namespace_alias is None
                or entry.source_namespace_alias == source_namespace_alias
            )
            and (
                purpose is None
                or entry.purpose == purpose
            )
        ]

        return tuple(
            sorted(result, key=lambda item: item.snapshot_id)
        )
