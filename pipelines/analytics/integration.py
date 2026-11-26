
"""Orchestration layer for quality-validated snapshot publication.

Coordinates:
- Phase A manifest validation
- Phase B immutable snapshot storage
- Phase B catalog registration
- Phase C pre-publication data-quality validation

This module does not connect to source databases.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Mapping

from .catalog import (
    CatalogEntry,
    CatalogEntryNotFoundError,
    CatalogError,
    SnapshotCatalog,
)
from .manifest import SourceManifest, validate_manifest
from .quality import (
    QualityReport,
    QualitySchema,
    validate_snapshot,
)
from .registry import SourceRegistry
from .snapshot import (
    SnapshotStore,
    StoredSnapshot,
    serialize_jsonl,
)


class SnapshotPublicationError(RuntimeError):
    """Raised when snapshot publication cannot be completed."""


class SnapshotQualityRejectedError(SnapshotPublicationError):
    """Raised when a snapshot fails pre-publication quality validation."""

    def __init__(self, report: QualityReport) -> None:
        super().__init__(
            f"Snapshot rejected by quality validation: "
            f"{report.error_count} issue(s)"
        )
        self.report = report


@dataclass(frozen=True, slots=True)
class PublishedSnapshot:
    stored_snapshot: StoredSnapshot
    catalog_entry: CatalogEntry
    quality_report: QualityReport


class SnapshotPublisher:
    """Coordinates validation, immutable storage, and catalog registration.

    Designed for a single writer at a time.
    """

    def __init__(
        self,
        store: SnapshotStore,
        catalog: SnapshotCatalog,
        registry: SourceRegistry,
    ) -> None:
        if type(store) is not SnapshotStore:
            raise TypeError("store must be an exact SnapshotStore")

        if type(catalog) is not SnapshotCatalog:
            raise TypeError("catalog must be an exact SnapshotCatalog")

        if type(registry) is not SourceRegistry:
            raise TypeError("registry must be an exact SourceRegistry")

        self.store = store
        self.catalog = catalog
        self.registry = registry

    def publish(
        self,
        manifest: SourceManifest,
        records: Iterable[Mapping[str, object]],
        *,
        schema: Mapping[str, type],
        quality_schema: QualitySchema,
    ) -> PublishedSnapshot:
        """Validate quality before writing or registering a snapshot."""

        # 1. Validate the Phase A manifest.
        validated = validate_manifest(manifest, self.registry)

        # 2. Reject an already registered snapshot.
        try:
            self.catalog.get(validated.snapshot_id)
        except CatalogEntryNotFoundError:
            pass
        else:
            raise SnapshotPublicationError(
                "Snapshot is already registered"
            )

        # 3. Require the storage and quality schemas to describe
        #    exactly the same fields and types.
        if type(quality_schema) is not QualitySchema:
            raise TypeError(
                "quality_schema must be an exact QualitySchema"
            )

        if dict(quality_schema.field_types) != dict(schema):
            raise SnapshotPublicationError(
                "Storage schema and quality schema do not match"
            )

        # 4. Materialize records once. This supports generators and
        #    ensures preflight validation and storage see identical rows.
        try:
            materialized_records = tuple(records)
        except Exception as exc:
            raise SnapshotPublicationError(
                "Unable to read snapshot records"
            ) from exc

        # 5. Serialize using the exact Phase B serialization rules.
        payload = serialize_jsonl(
            materialized_records,
            schema=schema,
        )

        # 6. Validate checksum and row count before writing anything.
        declared_count = validated.row_counts.get("snapshot")

        expected_count = (
            declared_count
            if declared_count is not None
            else payload.count(b"\n")
        )

        report = validate_snapshot(
            payload,
            quality_schema,
            expected_checksum=validated.content_hashes["snapshot"],
            expected_row_count=expected_count,
        )

        if not report.passed:
            raise SnapshotQualityRejectedError(report)

        # 7. Only quality-approved records can reach immutable storage.
        stored = self.store.create(
            validated,
            self.registry,
            materialized_records,
            schema=schema,
        )

        # 8. Verify the bytes after writing.
        if not self.store.verify(
            stored.snapshot_id,
            validated.content_hashes["snapshot"],
        ):
            raise SnapshotPublicationError(
                "Stored snapshot verification failed"
            )

        # 9. Register the verified snapshot in the catalog.
        try:
            entry = self.catalog.register(
                stored,
                validated,
                self.registry,
            )
        except CatalogError as exc:
            raise SnapshotPublicationError(
                "Snapshot was stored but catalog registration failed"
            ) from exc

        return PublishedSnapshot(
            stored_snapshot=stored,
            catalog_entry=entry,
            quality_report=report,
        )
