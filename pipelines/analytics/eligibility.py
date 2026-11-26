"""Pure provenance, consent, deletion, and eligibility decisions."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from .registry import DatasetType, Purpose, SourceClass, SourceRegistry


class EligibilityState(StrEnum):
    ELIGIBLE_REAL = "eligible_real"
    ELIGIBLE_SYNTHETIC_V1 = "eligible_synthetic_v1"
    ELIGIBLE_SYNTHETIC_V2_1 = "eligible_synthetic_v2_1"
    EXCLUDED_BROWSER_TEST = "excluded_browser_test"
    EXCLUDED_NO_CONSENT = "excluded_no_consent"
    EXCLUDED_WITHDRAWN = "excluded_withdrawn"
    EXCLUDED_DELETED = "excluded_deleted"
    EXCLUDED_SYNTHETIC_FOR_REAL = "excluded_synthetic_for_real"
    EXCLUDED_CONSENT_HISTORY_UNKNOWN = "excluded_consent_history_unknown"
    QUARANTINED_UNKNOWN_PROVENANCE = "quarantined_unknown_provenance"
    BLOCKED_DELETION_PENDING = "blocked_deletion_pending"


@dataclass(frozen=True, slots=True)
class ProvenanceEvidence:
    simulator_version: str | None = None
    game_policy_version: str | None = None
    event_source: str | None = None
    experiment_group: str | None = None
    producer_id: str | None = None
    lineage_verified: bool = False


@dataclass(frozen=True, slots=True)
class ConsentEvidence:
    currently_consented: bool | None
    consent_version: str | None
    required_consent_version: str | None
    consent_at: datetime | None
    game_started_at: datetime | None
    as_of: datetime | None
    withdrawal_evidence: bool = False
    history_complete: bool = False
    historical_reconstruction_requested: bool = False


@dataclass(frozen=True, slots=True)
class EligibilityDecision:
    state: EligibilityState
    reason: str
    dataset_type: DatasetType | None = None
    purpose: Purpose | None = None
    publish_blocked: bool = True


_SYNTHETIC_MARKERS = {
    "synthetic-v1": DatasetType.SYNTHETIC_V1,
    "synthetic-v2.1": DatasetType.SYNTHETIC_V2_1,
}
_LEGACY_PRODUCERS = frozenset({"seed_simulated_players.py"})


def _decision(state: EligibilityState, reason: str, dataset=None, purpose=None) -> EligibilityDecision:
    return EligibilityDecision(state, reason, dataset, purpose, publish_blocked=True)


def _quarantine(reason: str, dataset=None, purpose=None) -> EligibilityDecision:
    return _decision(EligibilityState.QUARANTINED_UNKNOWN_PROVENANCE, reason, dataset, purpose)


def _normalize_producer_id(producer_id: str | None) -> str | None:
    if producer_id is None:
        return None
    return producer_id.replace("\\", "/").rsplit("/", 1)[-1].casefold()


def _aware(value: datetime | None) -> bool:
    return isinstance(value, datetime) and value.tzinfo is not None and value.utcoffset() is not None


def _consent_decision(consent: ConsentEvidence | None) -> EligibilityDecision | None:
    if consent is None:
        return _decision(EligibilityState.EXCLUDED_NO_CONSENT, "consent_evidence_missing")
    if not isinstance(consent, ConsentEvidence):
        raise TypeError("consent must be ConsentEvidence or None")
    if type(consent.withdrawal_evidence) is not bool:
        raise TypeError("withdrawal_evidence must be a bool")
    if type(consent.history_complete) is not bool or type(consent.historical_reconstruction_requested) is not bool:
        raise TypeError("consent history flags must be bool values")
    if consent.currently_consented is not None and type(consent.currently_consented) is not bool:
        raise TypeError("currently_consented must be bool or None")
    for field_name in ("consent_version", "required_consent_version"):
        field_value = getattr(consent, field_name)
        if field_value is not None and not isinstance(field_value, str):
            raise TypeError(f"{field_name} must be str or None")
    if consent.withdrawal_evidence:
        return _decision(EligibilityState.EXCLUDED_WITHDRAWN, "withdrawal_evidence_present")
    if consent.history_complete is not True:
        return _decision(
            EligibilityState.EXCLUDED_CONSENT_HISTORY_UNKNOWN,
            "consent_history_incomplete",
        )
    if consent.currently_consented is not True:
        return _decision(EligibilityState.EXCLUDED_NO_CONSENT, "current_consent_not_enabled")
    if not consent.required_consent_version or consent.consent_version != consent.required_consent_version:
        return _decision(EligibilityState.EXCLUDED_NO_CONSENT, "consent_version_not_accepted")
    if not _aware(consent.consent_at) or not _aware(consent.game_started_at) or not _aware(consent.as_of):
        return _decision(
            EligibilityState.EXCLUDED_CONSENT_HISTORY_UNKNOWN,
            "consent_or_game_time_missing_or_timezone_naive",
        )
    if consent.game_started_at < consent.consent_at:
        return _decision(EligibilityState.EXCLUDED_NO_CONSENT, "game_started_before_current_grant")
    if consent.game_started_at > consent.as_of or consent.consent_at > consent.as_of:
        return _decision(EligibilityState.EXCLUDED_NO_CONSENT, "game_or_grant_after_as_of")
    return None


def classify_eligibility(
    *,
    registry: SourceRegistry,
    source_namespace_alias: str,
    dataset_type: DatasetType,
    purpose: Purpose,
    evidence: ProvenanceEvidence,
    consent: ConsentEvidence | None = None,
    deletion_pending: bool = False,
    deleted: bool = False,
) -> EligibilityDecision:
    """Classify one record without I/O; unknowns and conflicts fail closed."""
    if type(registry) is not SourceRegistry:
        raise TypeError("registry must be an exact SourceRegistry")
    if not isinstance(evidence, ProvenanceEvidence):
        raise TypeError("evidence must be ProvenanceEvidence")
    if type(evidence.lineage_verified) is not bool:
        raise TypeError("lineage_verified must be a bool")
    try:
        registration = registry.lookup(source_namespace_alias)
    except ValueError:
        return _quarantine("source_namespace_not_registered", dataset_type, purpose)

    if deleted:
        return _decision(EligibilityState.EXCLUDED_DELETED, "deletion_verified", dataset_type, purpose)
    if deletion_pending:
        return _decision(EligibilityState.BLOCKED_DELETION_PENDING, "deletion_pending", dataset_type, purpose)
    # Deletion gates take precedence so test/browser rows cannot hide pending work.
    if registration.source_class is SourceClass.TEST or dataset_type is DatasetType.BROWSER_TEST:
        return _decision(EligibilityState.EXCLUDED_BROWSER_TEST, "test_namespace_or_dataset", dataset_type, purpose)

    quarantined_producers = _LEGACY_PRODUCERS | frozenset(
        _normalize_producer_id(value) for value in registration.quarantined_producer_ids
    )
    if _normalize_producer_id(evidence.producer_id) in quarantined_producers:
        return _quarantine("unknown_legacy_synthetic_lineage", dataset_type, purpose)

    if evidence.event_source not in {None, "real", "synthetic"}:
        return _quarantine("invalid_event_source_marker", dataset_type, purpose)

    sim = evidence.simulator_version
    policy = evidence.game_policy_version
    has_synthetic_marker = sim is not None or policy is not None
    if has_synthetic_marker:
        if sim != policy or sim not in _SYNTHETIC_MARKERS:
            return _quarantine("missing_conflicting_or_unknown_synthetic_version", dataset_type, purpose)
        actual_type = _SYNTHETIC_MARKERS[sim]
        if evidence.event_source == "real":
            return _quarantine("synthetic_game_with_real_event_marker", dataset_type, purpose)
        if evidence.experiment_group not in {None, "synthetic"}:
            return _quarantine("synthetic_version_conflicts_with_experiment_group", dataset_type, purpose)
        if not evidence.lineage_verified:
            return _quarantine("synthetic_lineage_not_verified", dataset_type, purpose)
        if dataset_type is DatasetType.REAL_RESEARCH:
            return _decision(
                EligibilityState.EXCLUDED_SYNTHETIC_FOR_REAL,
                "synthetic_marker_in_real_research_request",
                actual_type,
                purpose,
            )
        if dataset_type is not actual_type:
            return _quarantine("requested_dataset_type_conflicts_with_exact_marker", dataset_type, purpose)
        try:
            registry.resolve(source_namespace_alias, dataset_type, purpose)
        except ValueError:
            return _quarantine("synthetic_dataset_purpose_not_allowlisted", dataset_type, purpose)
        if actual_type is DatasetType.SYNTHETIC_V1:
            return _decision(EligibilityState.ELIGIBLE_SYNTHETIC_V1, "exact_v1_markers_and_lineage_verified", dataset_type, purpose)
        return _decision(EligibilityState.ELIGIBLE_SYNTHETIC_V2_1, "exact_v2_1_markers_and_lineage_verified", dataset_type, purpose)

    # Experiment groups are supporting markers only. With no exact simulator
    # lineage, every non-null value is unknown and therefore quarantined.
    if evidence.experiment_group is not None:
        return _quarantine("experiment_group_without_exact_provenance", dataset_type, purpose)
    if evidence.event_source == "synthetic":
        return _quarantine("synthetic_support_marker_without_exact_version", dataset_type, purpose)
    if registration.source_class is not SourceClass.PRODUCTION:
        return _quarantine("nonproduction_source_without_exact_synthetic_version", dataset_type, purpose)
    if dataset_type is not DatasetType.REAL_RESEARCH or purpose is not Purpose.RESEARCH:
        return _quarantine("unmarked_production_record_not_allowed_for_requested_dataset", dataset_type, purpose)
    try:
        registry.resolve(source_namespace_alias, dataset_type, purpose)
    except ValueError:
        return _quarantine("real_research_binding_not_allowlisted", dataset_type, purpose)

    consent_result = _consent_decision(consent)
    if consent_result is not None:
        return EligibilityDecision(
            consent_result.state,
            consent_result.reason,
            dataset_type,
            purpose,
            publish_blocked=True,
        )
    return _decision(EligibilityState.ELIGIBLE_REAL, "production_provenance_and_consent_valid", dataset_type, purpose)
