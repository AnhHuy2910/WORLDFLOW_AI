"""Fail-closed source namespace registry for analytics contracts.

This module intentionally has no environment, database, filesystem, or secret
provider integration. A deployment must inject an explicitly reviewed registry.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
import re
from types import MappingProxyType
from typing import Iterable, Mapping


class SourceClass(StrEnum):
    PRODUCTION = "production"
    SYNTHETIC = "synthetic"
    TEST = "test"


class DatasetType(StrEnum):
    REAL_RESEARCH = "real_research"
    SYNTHETIC_V1 = "synthetic_v1"
    SYNTHETIC_V2_1 = "synthetic_v2_1"
    BROWSER_TEST = "browser_test"
    UNKNOWN_LEGACY_SYNTHETIC = "unknown_legacy_synthetic"


class Purpose(StrEnum):
    RESEARCH = "research"
    OPERATIONAL = "operational"
    SYNTHETIC_ANALYTICS = "synthetic_analytics"
    KMEANS_TRAINING = "kmeans_training"
    TEST_VALIDATION = "test_validation"


@dataclass(frozen=True, slots=True)
class Binding:
    dataset_type: DatasetType
    purpose: Purpose

    def __post_init__(self) -> None:
        if not isinstance(self.dataset_type, DatasetType):
            raise TypeError("dataset_type must be a DatasetType")
        if not isinstance(self.purpose, Purpose):
            raise TypeError("purpose must be a Purpose")


_SOURCE_CLASS_BINDINGS = MappingProxyType(
    {
        SourceClass.TEST: frozenset({Binding(DatasetType.BROWSER_TEST, Purpose.TEST_VALIDATION)}),
        SourceClass.SYNTHETIC: frozenset(
            {
                Binding(DatasetType.SYNTHETIC_V1, Purpose.SYNTHETIC_ANALYTICS),
                Binding(DatasetType.SYNTHETIC_V2_1, Purpose.KMEANS_TRAINING),
            }
        ),
    }
)


@dataclass(frozen=True, slots=True)
class SourceRegistration:
    namespace_alias: str
    source_class: SourceClass
    allowed_bindings: frozenset[Binding]
    quarantined_producer_ids: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        if not isinstance(self.namespace_alias, str) or not re.fullmatch(r"test_[a-z0-9_-]{1,59}", self.namespace_alias):
            raise ValueError("Phase A namespace aliases must use the test_ namespace")
        if type(self.source_class) is not SourceClass:
            raise TypeError("source_class must be a SourceClass")
        if self.source_class is SourceClass.PRODUCTION:
            raise ValueError("production registration is disabled until a reviewed trust boundary exists")
        try:
            bindings = frozenset(self.allowed_bindings)
        except TypeError as exc:
            raise TypeError("allowed_bindings must be an iterable of Binding values") from exc
        if not bindings:
            raise ValueError("a source registration must allow at least one binding")
        if any(
            type(binding) is not Binding
            or type(binding.dataset_type) is not DatasetType
            or type(binding.purpose) is not Purpose
            for binding in bindings
        ):
            raise TypeError("allowed_bindings may contain only valid exact Binding values")
        if not bindings <= _SOURCE_CLASS_BINDINGS[self.source_class]:
            raise ValueError("dataset/purpose binding is not allowed for this source class")
        object.__setattr__(self, "allowed_bindings", bindings)

        try:
            producers = frozenset(self.quarantined_producer_ids)
        except TypeError as exc:
            raise TypeError("quarantined_producer_ids must be an iterable of strings") from exc
        if any(not isinstance(value, str) or not value or value.strip() != value for value in producers):
            raise ValueError("producer identifiers must be non-empty canonical values")
        object.__setattr__(self, "quarantined_producer_ids", producers)


class UnknownNamespaceError(ValueError):
    """Raised when a namespace alias is not explicitly registered."""


class DisallowedBindingError(ValueError):
    """Raised when a caller requests an unregistered dataset/purpose pair."""


class SourceRegistry:
    """Immutable test/synthetic registry; Phase A deliberately rejects production."""

    __slots__ = ("_entries", "_sealed")

    def __init__(self, registrations: Iterable[SourceRegistration]):
        entries: dict[str, SourceRegistration] = {}
        for registration in registrations:
            # Exact type is intentional: a subclass can override __post_init__
            # and bypass SourceRegistration's production prohibition.
            if type(registration) is not SourceRegistration:
                raise TypeError("registrations must be exact SourceRegistration values")
            self._validate_registration(registration)
            if registration.namespace_alias in entries:
                raise ValueError("duplicate source namespace alias")
            entries[registration.namespace_alias] = registration
        object.__setattr__(self, "_entries", MappingProxyType(entries))
        object.__setattr__(self, "_sealed", True)

    @staticmethod
    def _validate_registration(registration: SourceRegistration) -> None:
        # Revalidate at the registry boundary rather than trusting that a
        # dataclass initializer was the only way the object could be built.
        if not isinstance(registration.namespace_alias, str) or not re.fullmatch(
            r"test_[a-z0-9_-]{1,59}", registration.namespace_alias
        ):
            raise ValueError("Phase A namespace aliases must use the test_ namespace")
        if type(registration.source_class) is not SourceClass:
            raise TypeError("source_class must be an exact SourceClass")
        if registration.source_class is SourceClass.PRODUCTION:
            raise ValueError("production registration is disabled until a reviewed trust boundary exists")
        if type(registration.allowed_bindings) is not frozenset or not registration.allowed_bindings:
            raise TypeError("allowed_bindings must be a non-empty frozenset")
        if any(type(binding) is not Binding for binding in registration.allowed_bindings):
            raise TypeError("allowed_bindings may contain only exact Binding values")
        if any(
            type(binding.dataset_type) is not DatasetType or type(binding.purpose) is not Purpose
            for binding in registration.allowed_bindings
        ):
            raise TypeError("binding fields must use exact DatasetType and Purpose enums")
        if not registration.allowed_bindings <= _SOURCE_CLASS_BINDINGS[registration.source_class]:
            raise ValueError("dataset/purpose binding is not allowed for this source class")
        if type(registration.quarantined_producer_ids) is not frozenset or any(
            not isinstance(value, str) or not value or value.strip() != value
            for value in registration.quarantined_producer_ids
        ):
            raise TypeError("quarantined_producer_ids must be a frozenset of canonical strings")

    def __setattr__(self, name: str, value: object) -> None:
        if getattr(self, "_sealed", False):
            raise AttributeError("SourceRegistry is immutable")
        object.__setattr__(self, name, value)

    def lookup(self, namespace_alias: str) -> SourceRegistration:
        try:
            return self._entries[namespace_alias]
        except (KeyError, TypeError) as exc:
            raise UnknownNamespaceError("source namespace is not registered") from exc

    def resolve(
        self,
        namespace_alias: str,
        dataset_type: DatasetType,
        purpose: Purpose,
    ) -> SourceRegistration:
        registration = self.lookup(namespace_alias)
        if Binding(dataset_type, purpose) not in registration.allowed_bindings:
            raise DisallowedBindingError("dataset type and purpose are not allowed for this namespace")
        return registration
