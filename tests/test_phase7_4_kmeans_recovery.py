from __future__ import annotations

import ast
import hashlib
import json
from pathlib import Path

from pipelines.audit_kmeans_v2_lineage import FEATURES, PROJECT_ROOT, feature_parity_rows
from pipelines.audit_kmeans_v2_phase7_4 import (
    ARTIFACT,
    build_phase74_audit,
    classify_elapsed_availability,
    classify_hint_provenance,
    classify_training_lineage,
    clustering_metric_status,
    evaluation_manifest_gate,
    missing_features,
    sensitive_headers,
    sha256_file,
    _candidate_summary,
)


def test_training_lineage_requires_hash_manifest_and_identifier_free_candidate():
    metadata = {
        "n_rows": 1,
        "training_data_sha256": "a" * 64,
        "training_manifest_sha256": "b" * 64,
    }
    partial = {
        "candidate_found": True,
        "row_count": 1,
        "feature_columns_match_order": True,
        "contains_direct_identifier_columns": True,
    }
    assert classify_training_lineage(metadata, partial, "a" * 64) == "PARTIAL"

    verified = {
        **partial,
        "contains_direct_identifier_columns": False,
        "related_manifest_sha256": "b" * 64,
        "related_manifest_content_sha256": "a" * 64,
        "related_manifest_provenance_verified": True,
    }
    assert classify_training_lineage(metadata, verified, "a" * 64) == "VERIFIED"
    assert classify_training_lineage(metadata, {"candidate_found": False}) == "NOT_FOUND"


def test_sha256_verification_uses_file_bytes(tmp_path):
    candidate = tmp_path / "candidate.bin"
    candidate.write_bytes(b"phase-7.4-integrity-fixture")
    assert sha256_file(candidate) == hashlib.sha256(candidate.read_bytes()).hexdigest()


def test_sensitive_headers_are_detected_without_returning_values():
    detected = sensitive_headers(("win_rate", "Player_ID", "username"))
    assert detected == ("player_id", "username")
    assert "PRIVATE_PLAYER_VALUE" not in json.dumps(detected)


def test_candidate_inspection_reads_header_only_and_never_parses_rows(tmp_path):
    candidate = tmp_path / "training.csv"
    candidate.write_bytes(
        b"username,player_id,win_rate,avg_guesses,guess_variability,avg_guess_time_ms,hint_game_rate\n"
        b"PRIVATE_NAME,PRIVATE_ID,invalid-row-bytes:\xff\n"
    )
    result = _candidate_summary(tmp_path, {"source": "training.csv", "n_rows": 1})
    assert result["candidate_found"] is True
    assert result["contains_direct_identifier_columns"] is True
    assert result["row_count"] is None
    assert result["lineage"] == "UNVERIFIED"
    assert "PRIVATE_NAME" not in json.dumps(result)
    assert "PRIVATE_ID" not in json.dumps(result)


def test_elapsed_time_availability_requires_verified_per_guess_source():
    assert classify_elapsed_availability(("game_id",), verified_per_guess_source=True) == "NOT AVAILABLE"
    assert classify_elapsed_availability(("elapsed_ms",), verified_per_guess_source=False) == "PRESENT BUT PROVENANCE UNVERIFIED"
    assert classify_elapsed_availability(("elapsed_ms",), verified_per_guess_source=True) == "AVAILABLE: VERIFIED PER-GUESS ELAPSED TIME"


def test_hint_provenance_does_not_promote_unknown_cohort():
    assert classify_hint_provenance(
        {"source": "synthetic", "simulator_version": "synthetic-v2.1"},
        ("synthetic-v2.1",), exact_source_link=True,
    ) == "VERIFIED SYNTHETIC V2.1"
    assert classify_hint_provenance(
        {"source": "synthetic"}, ("synthetic-v1",), exact_source_link=False,
    ) == "SYNTHETIC; EXACT COHORT UNVERIFIED"
    assert classify_hint_provenance(
        {"source": "synthetic"}, ("synthetic-v1",), exact_source_link=True,
    ) == "SYNTHETIC-V1 POLICY MARKER; SIMULATOR LINEAGE UNVERIFIED"


def test_feature_contract_order_and_missing_feature_detection():
    rows = feature_parity_rows()
    assert tuple(row["feature"] for row in rows) == FEATURES
    assert all(row["formula_unit_parity"] == "MATCH" for row in rows)
    assert missing_features((FEATURES[0], FEATURES[2])) == (FEATURES[1], FEATURES[3], FEATURES[4])


def test_evaluation_manifest_gate_requires_complete_verified_contract():
    manifest = {
        "manifest_version": "1",
        "dataset_type": "synthetic",
        "simulator_version": "synthetic-v2.1",
        "provenance_status": "VERIFIED",
        "feature_order": list(FEATURES),
        "elapsed_time_source": "Guess.elapsed_ms",
        "elapsed_time_provenance": "VERIFIED",
        "hint_source": "Hint/event records",
        "hint_provenance": "VERIFIED",
        "contains_direct_identifiers": False,
        "content_sha256": "f" * 64,
    }
    assert evaluation_manifest_gate(manifest, actual_content_sha256="f" * 64) == (True, ())
    assert evaluation_manifest_gate(manifest, actual_content_sha256="e" * 64)[0] is False
    assert evaluation_manifest_gate(
        {**manifest, "dataset_type": "real"}, actual_content_sha256="f" * 64
    )[0] is False
    assert evaluation_manifest_gate({"feature_order": "not-a-feature-list"})[0] is False
    assert "content_hash" in evaluation_manifest_gate({**manifest, "content_sha256": "g" * 64})[1]


def test_single_cluster_metrics_are_not_reported_as_valid():
    assert clustering_metric_status((0, 0, 0)).startswith("NOT EVALUATED")
    assert "MAY BE EVALUATED" in clustering_metric_status((0, 1, 1))


def test_real_artifact_hash_and_parameters_remain_unchanged():
    before = sha256_file(ARTIFACT)
    audit = build_phase74_audit(PROJECT_ROOT)
    after = sha256_file(ARTIFACT)
    assert before == after == audit["artifact"]["sha256_before"] == audit["artifact"]["sha256_after"]
    assert audit["artifact"]["unchanged"] is True
    assert audit["artifact"]["feature_order_unchanged"] is True
    assert audit["artifact"]["scaler_parameters_unchanged"] is True
    assert audit["artifact"]["centroids_unchanged"] is True
    assert audit["artifact"]["model_training_performed"] is False
    assert audit["evaluation_gate"]["status"].startswith("NOT RUN")
    assert audit["database_accessed"] is False
    assert audit["environment_or_secrets_read"] is False


def test_audit_module_has_no_database_or_environment_access_imports():
    source = (PROJECT_ROOT / "pipelines" / "audit_kmeans_v2_phase7_4.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert not imported.intersection({"sqlalchemy", "psycopg", "dotenv", "backend"})
    assert "os" not in imported
    assert "DATABASE_URL" not in source
    assert ".env" in source  # Mentioned only in the safety docstring, not read.
    assert source.count(".env") == 2  # Safety statements only: module docstring and generated report text.


def test_report_source_does_not_emit_sensitive_header_names_or_ids():
    source = (PROJECT_ROOT / "pipelines" / "audit_kmeans_v2_phase7_4.py").read_text(encoding="utf-8")
    assert "candidate['sensitive_columns_present']" in source
    assert "No identifier values or header names are reproduced" in source
    assert "for header in headers" in source

