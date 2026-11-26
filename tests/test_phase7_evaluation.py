import csv
import json
from datetime import datetime, timedelta, timezone

import pytest

from pipelines.phase7_evaluation import (
    ExportValidationError,
    _assign_clusters,
    audit_export,
    calculate_model_metrics,
    evaluate_export,
    load_phase6_export,
)
from backend.services.real_personalization import KMEANS_FEATURES


CUTOFF = datetime(2026, 2, 1, tzinfo=timezone.utc)


def _player(**overrides):
    row = {
        "player_key": "0" * 64,
        "source_namespace": "production",
        "is_guest": "false",
        "experiment_group": "",
        "consent_purpose": "product_personalization",
        "consent_coverage_status": "complete",
        "consent_history_complete_from": "2025-12-01T00:00:00+00:00",
        "consent_latest_status": "granted",
        "consent_latest_origin": "user_action",
        "consent_policy_version": "product-v1",
        "consent_grant_effective_at": "2025-12-15T00:00:00+00:00",
        "consent_grant_recorded_at": "2025-12-15T00:00:01+00:00",
        "consent_is_current_at_cutoff": "true",
    }
    return {**row, **overrides}


def _game(index, **overrides):
    started = datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(minutes=index * 3)
    row = {
        "player_key": "0" * 64,
        "game_key": f"{index:064x}",
        "data_provenance": "real",
        "simulator_version": "",
        "mode": "journey",
        "policy_version": "journey-v1",
        "status": "won" if index % 2 == 0 else "lost",
        "difficulty": "3",
        "started_at": started.isoformat(),
        "ended_at": (started + timedelta(minutes=1)).isoformat(),
        "guess_count": "2" if index % 2 == 0 else "4",
        "avg_guess_time_ms": "150",
        "hint_count": "1" if index % 2 == 0 else "0",
    }
    return {**row, **overrides}


def _manifest(**overrides):
    return {
        "schema_version": "wordflow-phase7-real-export-v1",
        "source_namespace": "production",
        "dataset_type": "real",
        "purpose": "product_personalization",
        "processing_cutoff": CUTOFF.isoformat(),
        "product_consent_policy_version": "product-v1",
        "phase6_eligibility_version": "phase6-real-v1",
        **overrides,
    }


def _write_export(path, players, games, manifest=None, player_fields=None):
    path.mkdir()
    (path / "manifest.json").write_text(
        json.dumps(manifest or _manifest()), encoding="utf-8"
    )
    player_columns = list(player_fields or _player().keys())
    game_columns = list(_game(0).keys())
    for filename, rows, columns in (
        ("players.csv", players, player_columns),
        ("games.csv", games, game_columns),
    ):
        with (path / filename).open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=columns)
            writer.writeheader()
            writer.writerows(rows)


class FakeService:
    cluster_mapping = {0: "support", 1: "challenge"}
    policy_config = {
        0: {"hint_strategy": "proactive_optional_hint"},
        1: {"hint_strategy": "do_not_push_hint"},
    }

    def __init__(self):
        self.observed_feature_orders = []

    def predict(self, features):
        self.observed_feature_orders.append(tuple(features[name] for name in KMEANS_FEATURES))
        return {"cluster": int(features["win_rate"] > 0.5)}


def test_phase6_export_applies_product_consent_provenance_and_strict_time_gates(tmp_path):
    players = [
        _player(),
        _player(
            player_key="2" * 64,
            consent_purpose="research",
        ),
        _player(
            player_key="3" * 64,
            consent_latest_status="withdrawn",
            consent_is_current_at_cutoff="false",
        ),
    ]
    games = [
        _game(0),
        _game(1, data_provenance="synthetic", simulator_version="synthetic-v2.1"),
        _game(2, started_at="2025-12-15T00:00:00+00:00"),
        _game(3, ended_at=CUTOFF.isoformat()),
        _game(4, player_key="2" * 64),
        _game(5, player_key="3" * 64),
    ]
    audit, eligible = audit_export(_manifest(), players, games)
    assert audit["players_total"] == 3
    assert audit["players_product_consent_valid"] == 1
    assert audit["games_eligible"] == 1
    assert audit["games_excluded_by_reason"]["synthetic_excluded"] == 1
    assert audit["games_excluded_by_reason"]["game_not_after_current_grant"] == 1
    assert audit["games_excluded_by_reason"]["game_not_ended_before_cutoff"] == 1
    assert audit["games_excluded_by_reason"]["player_not_eligible"] == 2
    assert eligible[0]["game_key"] == "0" * 64


def test_feature_order_and_prediction_use_phase6_aggregator():
    service = FakeService()
    games = [_game(i) for i in range(10)]
    converted = []
    for row in games:
        converted.append({
            "player_key": row["player_key"],
            "game_key": row["game_key"],
            "status": row["status"],
            "difficulty": int(row["difficulty"]),
            "started_at": datetime.fromisoformat(row["started_at"]),
            "guess_count": int(row["guess_count"]),
            "avg_guess_time_ms": float(row["avg_guess_time_ms"]),
            "hint_count": int(row["hint_count"]),
        })
    windows, assigned = _assign_clusters(converted, service)
    assert len(windows) == 1
    assert len(assigned) == 10
    assert service.observed_feature_orders
    assert tuple(name for name in windows[0] if name in KMEANS_FEATURES) == KMEANS_FEATURES
    assert windows[0]["avg_guess_time_ms"] == pytest.approx(150)


def test_small_sample_does_not_emit_clustering_metrics():
    service = FakeService()
    rows = [
        {
            "cluster": 0,
            "win_rate": 0.5,
            "avg_guesses": 3,
            "guess_variability": 1,
            "avg_guess_time_ms": 150,
            "hint_game_rate": 0.2,
        },
        {
            "cluster": 1,
            "win_rate": 0.7,
            "avg_guesses": 2,
            "guess_variability": 0,
            "avg_guess_time_ms": 120,
            "hint_game_rate": 0.1,
        },
    ]
    metrics = calculate_model_metrics(rows, service)
    assert metrics["metric_status"] == "NOT ENOUGH REAL DATA"
    assert metrics["silhouette_score"] is None


def test_valid_cluster_metrics_run_only_for_a_non_degenerate_sample():
    class Scaler:
        def transform(self, frame):
            return frame.to_numpy(dtype=float)

    class Model:
        def transform(self, values):
            import numpy as np

            centers = np.array([[0, 0, 0, 0, 0], [1, 1, 1, 1, 1]])
            return np.linalg.norm(values[:, None, :] - centers[None, :, :], axis=2)

    service = type("MetricService", (), {"scaler": Scaler(), "model": Model()})()
    rows = [
        {
            "cluster": cluster,
            "win_rate": value,
            "avg_guesses": value,
            "guess_variability": value,
            "avg_guess_time_ms": value,
            "hint_game_rate": value,
        }
        for cluster, value in ((0, 0.0), (0, 0.1), (1, 1.0))
    ]
    metrics = calculate_model_metrics(rows, service)
    assert metrics["metric_status"] == "EVALUATED"
    assert metrics["silhouette_score"] is not None
    assert metrics["mean_centroid_distance"] is not None


def test_empty_eligible_dataset_is_not_evaluated_and_does_not_load_model(tmp_path):
    source = tmp_path / "input"
    output = tmp_path / "output"
    _write_export(source, [_player(consent_latest_status="withdrawn")], [_game(0)])
    result = evaluate_export(source, output, service=None)
    assert result["audit"]["players_evaluated"] == 0
    assert result["audit"]["games_eligible"] == 0
    assert result["model_metrics"]["status"] == "NOT EVALUATED"
    assert (output / "tables" / "data_audit.json").exists()
    assert list((output / "figures").iterdir()) == []


def test_missing_guess_time_is_counted_and_aggregated_with_phase6_zero_rule():
    player = _player()
    games = [_game(i, avg_guess_time_ms="") for i in range(10)]
    audit, eligible = audit_export(_manifest(), [player], games)
    assert len(eligible) == 10
    assert audit["missing_eligible_game_values"]["avg_guess_time_ms"] == 10
    service = FakeService()
    converted = [
        {
            **game,
            "avg_guess_time_ms": None,
        }
        for game in eligible
    ]
    windows, _ = _assign_clusters(converted, service)
    assert windows[0]["avg_guess_time_ms"] == 0


def test_export_rejects_bad_manifest_or_personal_identifiers(tmp_path):
    source = tmp_path / "bad-manifest"
    _write_export(source, [_player()], [_game(0)], manifest=_manifest(dataset_type="synthetic"))
    with pytest.raises(ExportValidationError, match="not a Phase 6"):
        load_phase6_export(source)

    source = tmp_path / "identifiable"
    _write_export(
        source,
        [_player()],
        [_game(0)],
        player_fields=[*_player().keys(), "username"],
    )
    with pytest.raises(ExportValidationError, match="forbidden"):
        load_phase6_export(source)


def test_no_synthetic_or_browser_test_provenance_enters_metrics():
    player = _player()
    games = [
        _game(0, data_provenance="synthetic", simulator_version="synthetic-v2.1"),
        _game(1, data_provenance="unknown"),
        _game(2, mode="browser_test"),
    ]
    audit, eligible = audit_export(_manifest(), [player], games)
    assert not eligible
    assert audit["games_eligible"] == 0
    assert audit["games_excluded"] == 3
    assert audit["games_excluded_by_reason"]["synthetic_excluded"] == 1
    assert audit["games_excluded_by_reason"]["browser_test_excluded"] == 1
    assert audit["games_excluded_by_reason"]["unknown_or_nonproduction_provenance"] == 1


def test_abandonment_is_descriptive_only_and_does_not_form_model_windows():
    games = [
        _game(0, status="abandoned", guess_count="0", hint_count="0"),
        _game(2),
    ]
    audit, eligible = audit_export(_manifest(), [_player()], games)
    assert audit["games_abandoned_eligible"] == 1
    assert audit["games_completed_eligible"] == 1
    assert audit["abandonment_rate"] == pytest.approx(0.5)
    assert {row["status"] for row in eligible} == {"abandoned", "won"}
