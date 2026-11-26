from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
from uuid import UUID

import pytest

from pipelines.analytics.eligibility import (
    ConsentEvidence,
    EligibilityState,
    ProvenanceEvidence,
    _consent_decision,
    classify_eligibility,
)
from pipelines.analytics.manifest import (
    ManifestValidationError,
    QualityStatus,
    SourceManifest,
    validate_manifest,
)
from pipelines.analytics.pseudonym import (
    HMACPseudonymizer,
    PseudonymizationError,
    canonical_message,
    canonical_uuid_bytes,
)
from pipelines.analytics.registry import (
    Binding,
    DatasetType,
    DisallowedBindingError,
    Purpose,
    SourceClass,
    SourceRegistration,
    SourceRegistry,
    UnknownNamespaceError,
)


TEST_UUID = UUID("12345678-1234-5678-1234-567812345678")
FAKE_KEY = bytes(range(32))


@pytest.fixture
def registry() -> SourceRegistry:
    # Test-only aliases; no production namespace or connection details.
    return SourceRegistry(
        [
            SourceRegistration(
                "test_real_research",
                SourceClass.TEST,
                frozenset({Binding(DatasetType.BROWSER_TEST, Purpose.TEST_VALIDATION)}),
            ),
            SourceRegistration(
                "test_synthetic_v1",
                SourceClass.SYNTHETIC,
                frozenset({Binding(DatasetType.SYNTHETIC_V1, Purpose.SYNTHETIC_ANALYTICS)}),
            ),
            SourceRegistration(
                "test_synthetic_v2_1",
                SourceClass.SYNTHETIC,
                frozenset({Binding(DatasetType.SYNTHETIC_V2_1, Purpose.KMEANS_TRAINING)}),
                frozenset({"legacy-loader.py"}),
            ),
            SourceRegistration(
                "test_browser",
                SourceClass.TEST,
                frozenset({Binding(DatasetType.BROWSER_TEST, Purpose.TEST_VALIDATION)}),
            ),
        ]
    )


def _manifest(**changes) -> SourceManifest:
    manifest = SourceManifest(
        manifest_id="manifest_01ARZ3NDEKTSV4RRFFQ69G5FAV",
        manifest_version="1.0",
        snapshot_id="snapshot_01ARZ3NDEKTSV4RRFFQ69G5FAW",
        source_namespace_alias="test_synthetic_v2_1",
        dataset_type=DatasetType.SYNTHETIC_V2_1,
        purpose=Purpose.KMEANS_TRAINING,
        extracted_at=datetime(2026, 1, 2, tzinfo=timezone.utc),
        as_of=datetime(2026, 1, 1, tzinfo=timezone.utc),
        schema_version="analytics-v1",
        code_version="abc123",
        provenance_evidence_summary={"simulator_version": "synthetic-v2.1", "lineage_verified": True},
        consent_validation_summary={"consent_gate": "not_applicable_synthetic"},
        row_counts={"games": 0},
        quality_counts={"orphans": 0},
        content_hashes={"snapshot": "a" * 64},
        quality_status=QualityStatus.PASS,
    )
    return replace(manifest, **changes)


def _real_consent(**changes) -> ConsentEvidence:
    values = dict(
        currently_consented=True,
        consent_version="research-v1",
        required_consent_version="research-v1",
        consent_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        game_started_at=datetime(2026, 1, 2, tzinfo=timezone.utc),
        as_of=datetime(2026, 1, 3, tzinfo=timezone.utc),
        history_complete=True,
    )
    values.update(changes)
    return ConsentEvidence(**values)


def test_registry_registered_namespace_and_binding(registry):
    resolved = registry.resolve("test_synthetic_v2_1", DatasetType.SYNTHETIC_V2_1, Purpose.KMEANS_TRAINING)
    assert resolved.source_class is SourceClass.SYNTHETIC


def test_source_class_binding_allowlist_accepts_test_and_synthetic_bindings():
    test_binding = Binding(DatasetType.BROWSER_TEST, Purpose.TEST_VALIDATION)
    test_registration = SourceRegistration("test_browser_allowed", SourceClass.TEST, {test_binding})
    assert SourceRegistry([test_registration]).resolve(
        "test_browser_allowed", DatasetType.BROWSER_TEST, Purpose.TEST_VALIDATION
    ) is test_registration

    synthetic_binding = Binding(DatasetType.SYNTHETIC_V1, Purpose.SYNTHETIC_ANALYTICS)
    synthetic_registration = SourceRegistration("test_synthetic_allowed", SourceClass.SYNTHETIC, {synthetic_binding})
    assert SourceRegistry([synthetic_registration]).resolve(
        "test_synthetic_allowed", DatasetType.SYNTHETIC_V1, Purpose.SYNTHETIC_ANALYTICS
    ) is synthetic_registration


@pytest.mark.parametrize(
    "source_class, binding",
    [
        (SourceClass.TEST, Binding(DatasetType.REAL_RESEARCH, Purpose.RESEARCH)),
        (SourceClass.SYNTHETIC, Binding(DatasetType.REAL_RESEARCH, Purpose.RESEARCH)),
        (SourceClass.SYNTHETIC, Binding(DatasetType.SYNTHETIC_V1, Purpose.KMEANS_TRAINING)),
    ],
)
def test_source_class_rejects_real_and_unknown_bindings(source_class, binding):
    with pytest.raises(ValueError, match="not allowed for this source class"):
        SourceRegistration("test_bad_binding", source_class, {binding})


def test_registry_fails_closed_for_unknown_namespace(registry):
    with pytest.raises(UnknownNamespaceError):
        registry.lookup("production")


def test_registry_rejects_invalid_purpose_and_dataset_override(registry):
    with pytest.raises(DisallowedBindingError):
        registry.resolve("test_synthetic_v2_1", DatasetType.REAL_RESEARCH, Purpose.RESEARCH)


def test_registration_freezes_mutable_bindings_and_registry_is_immutable():
    original = {Binding(DatasetType.SYNTHETIC_V2_1, Purpose.KMEANS_TRAINING)}
    registration = SourceRegistration("test_mutable", SourceClass.SYNTHETIC, original)
    registry = SourceRegistry([registration])
    original.add(Binding(DatasetType.REAL_RESEARCH, Purpose.RESEARCH))
    with pytest.raises(DisallowedBindingError):
        registry.resolve("test_mutable", DatasetType.REAL_RESEARCH, Purpose.RESEARCH)
    with pytest.raises(AttributeError):
        registry._entries = {}  # type: ignore[misc]


@pytest.mark.parametrize(
    "registration_args",
    [
        ("test_imposter", SourceClass.PRODUCTION, {Binding(DatasetType.REAL_RESEARCH, Purpose.RESEARCH)}),
        ("test_real_research", SourceClass.PRODUCTION, {Binding(DatasetType.REAL_RESEARCH, Purpose.RESEARCH)}),
    ],
)
def test_phase_a_rejects_all_caller_declared_production(registration_args):
    with pytest.raises(ValueError, match="production registration is disabled"):
        SourceRegistration(*registration_args)


def test_registry_rejects_registration_subclass_bypassing_post_init():
    class ProductionBypass(SourceRegistration):
        def __post_init__(self):
            pass

    bypass = ProductionBypass(
        "test_bypass",
        SourceClass.PRODUCTION,
        frozenset({Binding(DatasetType.REAL_RESEARCH, Purpose.RESEARCH)}),
    )
    with pytest.raises(TypeError, match="exact SourceRegistration"):
        SourceRegistry([bypass])


def test_eligibility_rejects_source_registry_subclasses():
    class ForgedRegistry(SourceRegistry):
        def lookup(self, namespace_alias):
            return object()

    with pytest.raises(TypeError, match="exact SourceRegistry"):
        classify_eligibility(
            registry=ForgedRegistry([]),
            source_namespace_alias="test_synthetic_v2_1",
            dataset_type=DatasetType.SYNTHETIC_V2_1,
            purpose=Purpose.KMEANS_TRAINING,
            evidence=ProvenanceEvidence(),
        )


def test_registry_rejects_invalid_runtime_types():
    with pytest.raises(TypeError, match="DatasetType"):
        Binding("synthetic_v2_1", Purpose.KMEANS_TRAINING)  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="Binding"):
        SourceRegistration("test_bad_binding", SourceClass.SYNTHETIC, {"not-a-binding"})
    with pytest.raises(TypeError, match="SourceRegistration"):
        SourceRegistry([object()])  # type: ignore[list-item]


def test_browser_namespace_cannot_enter_real_research(registry):
    with pytest.raises(DisallowedBindingError):
        registry.resolve("test_browser", DatasetType.REAL_RESEARCH, Purpose.RESEARCH)
    with pytest.raises(ManifestValidationError):
        validate_manifest(
            _manifest(
                source_namespace_alias="test_browser",
                dataset_type=DatasetType.REAL_RESEARCH,
                purpose=Purpose.RESEARCH,
            ),
            registry,
        )
    result = classify_eligibility(
        registry=registry,
        source_namespace_alias="test_browser",
        dataset_type=DatasetType.REAL_RESEARCH,
        purpose=Purpose.RESEARCH,
        evidence=ProvenanceEvidence(),
        consent=_real_consent(),
    )
    assert result.state is EligibilityState.EXCLUDED_BROWSER_TEST


def test_manifest_valid(registry):
    validated = validate_manifest(_manifest(), registry)
    assert validated.quality_status == "PASS"
    assert validated.row_counts["games"] == 0
    with pytest.raises(TypeError):
        validated.row_counts["games"] = 1


def test_manifest_missing_required_field(registry):
    with pytest.raises(TypeError):
        SourceManifest()  # type: ignore[call-arg]


def test_manifest_rejects_naive_timestamp(registry):
    with pytest.raises(ManifestValidationError, match="timezone-aware"):
        validate_manifest(_manifest(extracted_at=datetime(2026, 1, 2)), registry)


def test_manifest_rejects_invalid_hash(registry):
    with pytest.raises(ManifestValidationError, match="SHA-256"):
        validate_manifest(_manifest(content_hashes={"snapshot": "not-a-hash"}), registry)


def test_manifest_rejects_unsupported_version(registry):
    with pytest.raises(ManifestValidationError, match="version"):
        validate_manifest(_manifest(manifest_version="2.0"), registry)


@pytest.mark.parametrize(
    "changes",
    [
        {"manifest_id": "12345678-1234-5678-1234-567812345678"},
        {"manifest_id": "manifest_81ARZ3NDEKTSV4RRFFQ69G5FAV"},
        {"manifest_id": "manifest_Z1ARZ3NDEKTSV4RRFFQ69G5FAV"},
        {"snapshot_id": "snapshot_01ARZ3NDEKTSV4RRFFQ69G5FAL"},
        {"snapshot_id": "Jane Doe"},
        {"manifest_id": "manifest_Jane"},
    ],
)
def test_manifest_ids_reject_raw_uuid_and_person_name(changes, registry):
    with pytest.raises(ManifestValidationError):
        validate_manifest(_manifest(**changes), registry)


@pytest.mark.parametrize(
    "changes",
    [
        {"dataset_type": "synthetic_v2_1"},
        {"purpose": "kmeans_training"},
        {"quality_status": "PASS"},
        {"quality_status": []},
        {"source_namespace_alias": None},
    ],
)
def test_manifest_rejects_invalid_enum_and_runtime_types(changes, registry):
    with pytest.raises(ManifestValidationError):
        validate_manifest(_manifest(**changes), registry)


@pytest.mark.parametrize("key", ["player_id", "deletion_mapping", "password", "guess_word"])
def test_manifest_rejects_forbidden_fields(registry, key):
    with pytest.raises(ManifestValidationError):
        validate_manifest(_manifest(provenance_evidence_summary={key: "safe"}), registry)


@pytest.mark.parametrize(
    "value",
    ["person@example.test", "password=hidden", "postgresql://private", "12345678-1234-5678-1234-567812345678", "Jane Doe"],
)
def test_manifest_rejects_credentials_pii_and_raw_ids(registry, value):
    with pytest.raises(ManifestValidationError):
        validate_manifest(_manifest(provenance_evidence_summary={"evidence": value}), registry)


def test_manifest_rejects_credentials_and_pii_in_identity_fields(registry):
    with pytest.raises(ManifestValidationError):
        validate_manifest(_manifest(code_version="person@example.test"), registry)


@pytest.mark.parametrize("field_value", ["Jane", "alice", "person@example.test"])
@pytest.mark.parametrize("field_name", ["schema_version", "code_version"])
def test_manifest_versions_reject_names_and_email(field_name, field_value, registry):
    with pytest.raises(ManifestValidationError):
        validate_manifest(_manifest(**{field_name: field_value}), registry)


@pytest.mark.parametrize(
    "field_name, field_value",
    [
        ("schema_version", "analytics-v2"),
        ("schema_version", "analytics-v1.1"),
        ("code_version", "abcdef123456"),
        ("code_version", "1.2.3"),
        ("code_version", "v2.4.0-rc.1"),
        ("code_version", "1.2.3+build.42"),
        ("code_version", "1.2.3-rc.1+sha.abcdef123456"),
    ],
)
def test_manifest_accepts_documented_version_formats(field_name, field_value, registry):
    assert validate_manifest(_manifest(**{field_name: field_value}), registry)


@pytest.mark.parametrize(
    "code_version",
    [
        "v1.2.3-Jane",
        "1.2.3+alice",
        "1.2.3+person@example.test",
        "alice",
        "Jane Doe",
        "1.2.3-",
        "1.2.3+",
        "1.2.3-rc.",
        "1.2.3+build.",
        "1.2.3-beta.name",
        "1.2.3+build.hello",
    ],
)
def test_manifest_rejects_unstructured_code_version_suffixes(code_version, registry):
    with pytest.raises(ManifestValidationError):
        validate_manifest(_manifest(code_version=code_version), registry)


def test_manifest_rejects_tzinfo_that_raises(registry):
    from datetime import tzinfo

    class ExplodingTimezone(tzinfo):
        def utcoffset(self, dt):
            raise RuntimeError("invalid timezone")

        def dst(self, dt):
            return None

        def tzname(self, dt):
            return "invalid"

    with pytest.raises(ManifestValidationError, match="invalid timezone"):
        validate_manifest(_manifest(extracted_at=datetime(2026, 1, 2, tzinfo=ExplodingTimezone())), registry)


def test_manifest_wraps_datetime_comparison_timezone_errors(registry):
    from datetime import timedelta, tzinfo

    class RaisesDuringComparison(tzinfo):
        def __init__(self):
            self.calls = 0

        def utcoffset(self, dt):
            self.calls += 1
            if self.calls > 1:
                raise RuntimeError("timezone comparison failed")
            return timedelta(0)

        def dst(self, dt):
            return timedelta(0)

        def tzname(self, dt):
            return "test"

    manifest = _manifest(
        extracted_at=datetime(2026, 1, 2, tzinfo=RaisesDuringComparison()),
        as_of=datetime(2026, 1, 1, tzinfo=RaisesDuringComparison()),
    )
    with pytest.raises(ManifestValidationError, match="timestamps cannot be compared"):
        validate_manifest(manifest, registry)


def test_exact_synthetic_v1_and_v2_1_markers(registry):
    cases = [
        ("test_synthetic_v1", DatasetType.SYNTHETIC_V1, Purpose.SYNTHETIC_ANALYTICS, "synthetic-v1", EligibilityState.ELIGIBLE_SYNTHETIC_V1),
        ("test_synthetic_v2_1", DatasetType.SYNTHETIC_V2_1, Purpose.KMEANS_TRAINING, "synthetic-v2.1", EligibilityState.ELIGIBLE_SYNTHETIC_V2_1),
    ]
    for alias, dataset, purpose, marker, expected in cases:
        decision = classify_eligibility(
            registry=registry,
            source_namespace_alias=alias,
            dataset_type=dataset,
            purpose=purpose,
            evidence=ProvenanceEvidence(
                simulator_version=marker,
                game_policy_version=marker,
                experiment_group="synthetic",
                lineage_verified=True,
            ),
        )
        assert decision.state is expected


@pytest.mark.parametrize("lineage_verified", [False])
def test_false_lineage_flag_quarantines(lineage_verified, registry):
    decision = classify_eligibility(
        registry=registry,
        source_namespace_alias="test_synthetic_v2_1",
        dataset_type=DatasetType.SYNTHETIC_V2_1,
        purpose=Purpose.KMEANS_TRAINING,
        evidence=ProvenanceEvidence(
            simulator_version="synthetic-v2.1",
            game_policy_version="synthetic-v2.1",
            lineage_verified=lineage_verified,
        ),
    )
    assert decision.state is EligibilityState.QUARANTINED_UNKNOWN_PROVENANCE


@pytest.mark.parametrize("lineage_verified", ["false", "true", 1, 0, None, object()])
def test_invalid_lineage_flag_type_is_rejected(lineage_verified, registry):
    with pytest.raises(TypeError, match="lineage_verified must be a bool"):
        classify_eligibility(
            registry=registry,
            source_namespace_alias="test_synthetic_v2_1",
            dataset_type=DatasetType.SYNTHETIC_V2_1,
            purpose=Purpose.KMEANS_TRAINING,
            evidence=ProvenanceEvidence(lineage_verified=lineage_verified),  # type: ignore[arg-type]
        )


def test_legacy_unknown_synthetic_is_quarantined(registry):
    decision = classify_eligibility(
        registry=registry,
        source_namespace_alias="test_synthetic_v1",
        dataset_type=DatasetType.SYNTHETIC_V1,
        purpose=Purpose.SYNTHETIC_ANALYTICS,
        evidence=ProvenanceEvidence(producer_id="pipelines/seed_simulated_players.py"),
    )
    assert decision.state is EligibilityState.QUARANTINED_UNKNOWN_PROVENANCE


def test_conflicting_markers_are_quarantined(registry):
    decision = classify_eligibility(
        registry=registry,
        source_namespace_alias="test_synthetic_v2_1",
        dataset_type=DatasetType.SYNTHETIC_V2_1,
        purpose=Purpose.KMEANS_TRAINING,
        evidence=ProvenanceEvidence(
            simulator_version="synthetic-v2.1",
            game_policy_version="synthetic-v1",
            lineage_verified=True,
        ),
    )
    assert decision.state is EligibilityState.QUARANTINED_UNKNOWN_PROVENANCE


@pytest.mark.parametrize("experiment_group", ["browser_test", "synthetic-v2.1", "unreviewed-group"])
def test_unrecognized_experiment_group_is_quarantined(registry, experiment_group):
    decision = classify_eligibility(
        registry=registry,
        source_namespace_alias="test_synthetic_v2_1",
        dataset_type=DatasetType.SYNTHETIC_V2_1,
        purpose=Purpose.KMEANS_TRAINING,
        evidence=ProvenanceEvidence(experiment_group=experiment_group),
    )
    assert decision.state is EligibilityState.QUARANTINED_UNKNOWN_PROVENANCE


@pytest.mark.parametrize("experiment_group", ["browser_test", "synthetic-v2.1"])
def test_experiment_group_conflicting_with_exact_synthetic_markers_is_quarantined(registry, experiment_group):
    decision = classify_eligibility(
        registry=registry,
        source_namespace_alias="test_synthetic_v2_1",
        dataset_type=DatasetType.SYNTHETIC_V2_1,
        purpose=Purpose.KMEANS_TRAINING,
        evidence=ProvenanceEvidence(
            simulator_version="synthetic-v2.1",
            game_policy_version="synthetic-v2.1",
            experiment_group=experiment_group,
            lineage_verified=True,
        ),
    )
    assert decision.state is EligibilityState.QUARANTINED_UNKNOWN_PROVENANCE


def test_registration_quarantined_producer_ids_are_honored(registry):
    decision = classify_eligibility(
        registry=registry,
        source_namespace_alias="test_synthetic_v2_1",
        dataset_type=DatasetType.SYNTHETIC_V2_1,
        purpose=Purpose.KMEANS_TRAINING,
        evidence=ProvenanceEvidence(
            simulator_version="synthetic-v2.1",
            game_policy_version="synthetic-v2.1",
            lineage_verified=True,
            producer_id="pipelines/legacy-loader.py",
        ),
    )
    assert decision.state is EligibilityState.QUARANTINED_UNKNOWN_PROVENANCE


def test_real_event_source_alone_does_not_prove_production(registry):
    decision = classify_eligibility(
        registry=registry,
        source_namespace_alias="test_synthetic_v1",
        dataset_type=DatasetType.REAL_RESEARCH,
        purpose=Purpose.RESEARCH,
        evidence=ProvenanceEvidence(event_source="real"),
        consent=_real_consent(),
    )
    assert decision.state is EligibilityState.QUARANTINED_UNKNOWN_PROVENANCE


def test_real_research_requires_consent(registry):
    assert _consent_decision(None).state is EligibilityState.EXCLUDED_NO_CONSENT
    assert _consent_decision(_real_consent(currently_consented=False)).state is EligibilityState.EXCLUDED_NO_CONSENT


@pytest.mark.parametrize("reconstruction_requested", [False, True])
def test_incomplete_consent_history_is_always_excluded(reconstruction_requested):
    consent = _real_consent(
        currently_consented=True,
        consent_version="research-v1",
        required_consent_version="research-v1",
        consent_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        game_started_at=datetime(2026, 1, 2, tzinfo=timezone.utc),
        history_complete=False,
        historical_reconstruction_requested=reconstruction_requested,
    )
    decision = _consent_decision(consent)
    assert decision.state is EligibilityState.EXCLUDED_CONSENT_HISTORY_UNKNOWN
    assert decision.state is not EligibilityState.EXCLUDED_WITHDRAWN


def test_unknown_consent_history_is_not_inferred_as_withdrawal(registry):
    decision = _consent_decision(_real_consent(currently_consented=None, consent_at=None, history_complete=False))
    assert decision.state is EligibilityState.EXCLUDED_CONSENT_HISTORY_UNKNOWN
    assert decision.state is not EligibilityState.EXCLUDED_WITHDRAWN


def test_current_consent_with_missing_consent_at_is_unknown_not_withdrawal():
    decision = _consent_decision(_real_consent(currently_consented=True, consent_at=None))
    assert decision.state is EligibilityState.EXCLUDED_CONSENT_HISTORY_UNKNOWN
    assert decision.state is not EligibilityState.EXCLUDED_WITHDRAWN


def test_withdrawal_requires_explicit_evidence(registry):
    decision = _consent_decision(_real_consent(withdrawal_evidence=True))
    assert decision.state is EligibilityState.EXCLUDED_WITHDRAWN


def test_incomplete_requested_consent_history_is_excluded(registry):
    decision = _consent_decision(_real_consent(historical_reconstruction_requested=True, history_complete=False))
    assert decision.state is EligibilityState.EXCLUDED_CONSENT_HISTORY_UNKNOWN


@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [(dict(deleted=True), EligibilityState.EXCLUDED_DELETED), (dict(deletion_pending=True), EligibilityState.BLOCKED_DELETION_PENDING)],
)
def test_deletion_state_blocks_eligibility(registry, kwargs, expected):
    decision = classify_eligibility(
        registry=registry,
        source_namespace_alias="test_synthetic_v2_1",
        dataset_type=DatasetType.SYNTHETIC_V2_1,
        purpose=Purpose.KMEANS_TRAINING,
        evidence=ProvenanceEvidence(),
        **kwargs,
    )
    assert decision.state is expected


def test_uuid_canonical_encoding_is_exact_16_bytes():
    assert canonical_uuid_bytes(TEST_UUID) == bytes.fromhex("12345678123456781234567812345678")
    assert canonical_uuid_bytes(str(TEST_UUID)) == canonical_uuid_bytes(TEST_UUID)


def test_pseudonym_is_deterministic_and_lowercase_hex():
    pseudonymizer = HMACPseudonymizer(FAKE_KEY, "test-key-v1")
    first = pseudonymizer.pseudonymize(
        source_namespace="test_synthetic_v2_1",
        purpose="kmeans_training",
        entity_type="player",
        source_identifier=TEST_UUID,
    )
    second = pseudonymizer.pseudonymize(
        source_namespace="test_synthetic_v2_1",
        purpose="kmeans_training",
        entity_type="player",
        source_identifier=str(TEST_UUID),
    )
    assert first == second
    assert len(first.value) == 64
    assert first.value == first.value.lower()
    assert first.key_version == "test-key-v1"


@pytest.mark.parametrize(
    "field, first, second",
    [
        ("source_namespace", "test_synthetic_v2_1", "test_synthetic_v1"),
        ("purpose", "research", "operational"),
        ("entity_type", "player", "game"),
    ],
)
def test_pseudonym_domain_separation(field, first, second):
    pseudonymizer = HMACPseudonymizer(FAKE_KEY, "test-key-v1")
    common = dict(source_namespace="test_synthetic_v2_1", purpose="research", entity_type="player", source_identifier=TEST_UUID)
    common[field] = first
    one = pseudonymizer.pseudonymize(**common)
    common[field] = second
    two = pseudonymizer.pseudonymize(**common)
    assert one.value != two.value


def test_pseudonym_changes_with_key_version():
    args = dict(source_namespace="test_synthetic_v2_1", purpose="research", entity_type="player", source_identifier=TEST_UUID)
    one = HMACPseudonymizer(FAKE_KEY, "test-key-v1").pseudonymize(**args)
    two = HMACPseudonymizer(FAKE_KEY, "test-key-v2").pseudonymize(**args)
    assert one.value != two.value


def test_length_prefix_prevents_metadata_boundary_ambiguity():
    args = dict(entity_type="player", source_identifier=TEST_UUID, key_version="test-key-v1")
    one = canonical_message(source_namespace="ab", purpose="c", **args)
    two = canonical_message(source_namespace="a", purpose="bc", **args)
    # Different field boundaries must not produce the same byte stream.
    assert one != two


def test_non_uuid_identifier_and_noncanonical_metadata_fail_closed():
    with pytest.raises(PseudonymizationError):
        canonical_uuid_bytes("player-123")
    with pytest.raises(PseudonymizationError):
        canonical_message(
            source_namespace=" test_namespace",
            purpose="research",
            entity_type="player",
            source_identifier=TEST_UUID,
            key_version="test-key-v1",
        )
    with pytest.raises(PseudonymizationError):
        canonical_message(
            source_namespace="te\u0301st",
            purpose="research",
            entity_type="player",
            source_identifier=TEST_UUID,
            key_version="test-key-v1",
        )


def test_pseudonymizer_repr_does_not_expose_fake_key():
    rendered = repr(HMACPseudonymizer(FAKE_KEY, "test-key-v1"))
    assert "redacted" in rendered
    assert FAKE_KEY.hex() not in rendered


def test_pinned_hmac_test_vector():
    # Fixed independently from the contract: four-byte big-endian lengths,
    # UTF-8 metadata segments, then 0x01 + the 16-byte network-order UUID.
    expected_message = bytes.fromhex(
        "0000001f776f7264666c6f772d616e616c79746963732d70736575646f6e796d2d7631"
        "00000013746573745f73796e7468657469635f76325f31"
        "0000000f6b6d65616e735f747261696e696e67"
        "00000006706c61796572"
        "0000000b746573742d6b65792d7631"
        "000000110112345678123456781234567812345678"
    )
    message = canonical_message(
        source_namespace="test_synthetic_v2_1",
        purpose="kmeans_training",
        entity_type="player",
        source_identifier=TEST_UUID,
        key_version="test-key-v1",
    )
    assert message == expected_message

    result = HMACPseudonymizer(FAKE_KEY, "test-key-v1").pseudonymize(
        source_namespace="test_synthetic_v2_1",
        purpose="kmeans_training",
        entity_type="player",
        source_identifier=TEST_UUID,
    )
    assert result.value == "3dcbfac8294debbb5d08ca816645591e9708552a1223eaf4c9e5143c5f2c4a9c"
