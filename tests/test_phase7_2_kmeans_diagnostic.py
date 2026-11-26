from __future__ import annotations

import hashlib
import csv
from pathlib import Path

import numpy as np
import pytest

from backend.services.personalization import ARTIFACT_PATH, PersonalizationService
from backend.services.real_personalization import KMEANS_FEATURES
from pipelines.diagnose_kmeans_v2_collapse import (
    DiagnosticError,
    diagnose,
    transform_and_measure,
)
from pipelines.evaluate_kmeans_v2_synthetic import _read_input, build_synthetic_windows


@pytest.fixture(scope="module")
def evaluation_context():
    project_root = Path(__file__).resolve().parents[1]
    frame, manifest = _read_input(project_root / "data" / "synthetic_clean_01")
    windows, quality = build_synthetic_windows(frame)
    service = PersonalizationService()
    return project_root, frame, manifest, windows, quality, service


def test_existing_artifact_and_feature_contract_load(evaluation_context):
    _root, _frame, manifest, windows, _quality, service = evaluation_context

    assert manifest["source"] == "synthetic"
    assert tuple(service.feature_cols) == KMEANS_FEATURES
    assert service.model.n_clusters == 3
    assert service.scaler.n_features_in_ == len(KMEANS_FEATURES)
    assert tuple(name for name in windows.columns if name in KMEANS_FEATURES) == KMEANS_FEATURES


def test_scaler_is_transform_only_and_output_is_finite(monkeypatch, evaluation_context):
    _root, _frame, _manifest, windows, _quality, service = evaluation_context
    mean_before = service.scaler.mean_.copy()
    scale_before = service.scaler.scale_.copy()
    var_before = service.scaler.var_.copy()
    monkeypatch.setattr(service.scaler, "fit", lambda *_args, **_kwargs: pytest.fail("scaler.fit must not run"))
    result = transform_and_measure(windows, service)

    assert np.isfinite(result["scaled"]).all()
    assert np.array_equal(service.scaler.mean_, mean_before)
    assert np.array_equal(service.scaler.scale_, scale_before)
    assert np.array_equal(service.scaler.var_, var_before)


def test_centroid_dimensions_and_distance_assignments_match_inference(evaluation_context):
    _root, _frame, _manifest, windows, _quality, service = evaluation_context
    result = transform_and_measure(windows, service)

    assert result["centers"].shape == (3, len(KMEANS_FEATURES))
    assert result["distances"].shape == (len(windows), 3)
    assert np.array_equal(result["predicted"], np.argmin(result["distances"], axis=1))
    assert np.array_equal(result["runtime_clusters"], result["predicted"])
    assert np.isfinite(result["distance_contributions"][0]["mean_squared_distance_contribution"])


def test_nonfinite_feature_matrix_is_rejected(evaluation_context):
    _root, _frame, _manifest, windows, _quality, service = evaluation_context
    invalid = windows.copy()
    invalid.loc[0, KMEANS_FEATURES[0]] = np.nan

    with pytest.raises(DiagnosticError, match="missing or nonfinite"):
        transform_and_measure(invalid, service)


def test_artifact_hash_is_unchanged_by_diagnostic(tmp_path, evaluation_context):
    project_root, _frame, _manifest, _windows, _quality, _service = evaluation_context
    artifact = project_root / ARTIFACT_PATH.relative_to(project_root)
    digest = hashlib.sha256(artifact.read_bytes()).hexdigest()
    output = tmp_path / "phase7_2"

    result = diagnose(project_root / "data" / "synthetic_clean_01", output, artifact)

    assert hashlib.sha256(artifact.read_bytes()).hexdigest() == digest
    assert result["metrics"]["artifact_sha256_before"] == result["metrics"]["artifact_sha256_after"]
    assert result["metrics"]["artifact_modified"] is False
    assert result["metrics"]["scaler_refit"] is False
    assert result["metrics"]["database_accessed"] is False
    assert (output / "SCALED_FEATURE_AUDIT.csv").is_file()
    assert (output / "CENTROID_DISTANCE_SUMMARY.csv").is_file()
    assert not (output / "FEATURE_DISTRIBUTION_COMPARISON.csv").exists()
    for path in output.rglob("*.csv"):
        with path.open(encoding="utf-8", newline="") as stream:
            headers = next(csv.reader(stream))
        assert "player_id" not in headers
        assert "player_key" not in headers
        assert "username" not in headers
    for path in output.rglob("*.md"):
        content = path.read_text(encoding="utf-8")
        assert "player_id" not in content
        assert "player_key" not in content
        assert "username" not in content
