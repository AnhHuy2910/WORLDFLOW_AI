from __future__ import annotations

import csv
import hashlib
from pathlib import Path

import numpy as np
import pandas as pd

from backend.services.personalization import PersonalizationService
from backend.services.real_personalization import KMEANS_FEATURES
from pipelines.evaluate_kmeans_v2_synthetic import (
    _cluster_metrics,
    _cluster_tables,
    _stability,
    build_synthetic_windows,
    evaluate,
)


def _games(players: int = 2, games_per_player: int = 20) -> pd.DataFrame:
    rows = []
    for player in range(players):
        for index in range(games_per_player):
            won = (index + player) % 3 != 0
            rows.append({
                "source": "synthetic",
                "player_id": f"test-only-player-{player}",
                "game_id": f"test-only-game-{player}-{index}",
                "status": "won" if won else "lost",
                "difficulty": 1 + ((index + player) % 5),
                "started_at": pd.Timestamp("2026-01-01", tz="UTC") + pd.Timedelta(days=index),
                "ended_at": pd.Timestamp("2026-01-01", tz="UTC") + pd.Timedelta(days=index, minutes=4),
                "guess_count": 2 + ((index + player) % 5),
                "hint_count": 0,
                "duration_ms": 240_000 + index,
                "validation_status": "valid",
            })
    return pd.DataFrame(rows)


def test_phase6_feature_formula_order_windows_and_source_gate():
    frame = _games(players=2, games_per_player=20)
    frame.loc[0, "source"] = "unknown"
    windows, quality = build_synthetic_windows(frame)

    assert tuple(name for name in windows.columns if name in KMEANS_FEATURES) == KMEANS_FEATURES
    assert len(windows) == 3  # one rejected row leaves one player with 1 window
    assert quality["window_size_games"] == 10
    assert quality["non_synthetic_source_rows"] == 1
    assert (windows["avg_guess_time_ms"] == 0).all()
    assert (windows["hint_game_rate"] == 0).all()
    assert "test-only-player-" not in repr(windows.drop(columns="_player_id").to_dict())


def test_cluster_metrics_profiles_and_stability_keep_ids_out_of_outputs():
    frame = _games(players=10, games_per_player=30)
    windows, _ = build_synthetic_windows(frame)
    service = PersonalizationService()
    features = windows.loc[:, KMEANS_FEATURES]
    labels = np.asarray([
        service.predict({**row, "avg_difficulty": 3.0})["cluster"]
        for row in features.to_dict(orient="records")
    ])
    metrics = _cluster_metrics(service, windows, labels)
    metric_fixture = _cluster_metrics(service, windows, np.arange(len(windows)) % 2)
    distribution, profiles = _cluster_tables(windows, labels, service)
    # In-memory unit fixture labels exercise subsampling behavior only; these
    # are never written as evaluation results or reported as model predictions.
    stability_rows, stability = _stability(windows, np.arange(len(windows)) % 2)

    assert metrics["evaluation_windows"] == len(windows)
    assert metrics["scaler"] == "artifact StandardScaler; transform only, no refit"
    assert metric_fixture["metric_status"] == "EVALUATED"
    assert metric_fixture["silhouette_score"] is not None
    assert set(labels).issubset({0, 1, 2})
    assert all("_player_id" not in row for row in distribution + profiles + stability_rows)
    assert stability["status"] == "EVALUATED"
    assert stability["repeats"] == 100
    assert stability["full_players"] == 10


def test_stability_is_not_evaluated_for_single_populated_cluster():
    frame = _games(players=4, games_per_player=20)
    windows, _ = build_synthetic_windows(frame)
    rows, result = _stability(windows, np.zeros(len(windows), dtype=int))

    assert rows == []
    assert result["status"] == "NOT EVALUATED"
    assert result["total_variation_mean"] is None


def test_missing_game_input_is_rejected_without_corrupting_other_windows():
    frame = _games(players=1, games_per_player=11)
    frame.loc[0, "ended_at"] = None
    windows, quality = build_synthetic_windows(frame)

    assert len(windows) == 1
    assert quality["rejected_rows"] == 1
    assert quality["missing_or_invalid_timestamps"] == 1


def test_end_to_end_report_is_aggregate_only_and_does_not_modify_artifact(tmp_path):
    project_root = Path(__file__).resolve().parents[1]
    artifact = project_root / "artifacts" / "wordflow_personalization_v2.joblib"
    before = hashlib.sha256(artifact.read_bytes()).hexdigest()
    output = tmp_path / "phase7_1"

    result = evaluate(project_root / "data" / "synthetic_clean_01", output, artifact)

    after = hashlib.sha256(artifact.read_bytes()).hexdigest()
    assert before == after
    assert result["metrics"]["artifact_modified"] is False
    assert result["metrics"]["database_accessed"] is False
    assert result["metrics"]["real_player_data_used"] is False
    assert result["metrics"]["inference_windows"] == 500
    assert result["metrics"]["cluster_metrics"]["cluster_count_in_predictions"] == 1
    assert (output / "PHASE_7_1_FINAL_REPORT.md").is_file()
    assert len(list((output / "figures").glob("*.png"))) == 7
    assert not (output / "STABILITY_RESULTS.csv").exists()
    for filename in ("CLUSTER_DISTRIBUTION.csv", "CLUSTER_PROFILES.csv", "DATA_QUALITY.csv"):
        with (output / filename).open(encoding="utf-8", newline="") as stream:
            headers = next(csv.reader(stream))
        assert "player_id" not in headers
        assert "_player_id" not in headers


def test_real_rows_are_rejected_and_short_histories_make_no_window():
    frame = _games(players=1, games_per_player=9)
    frame["source"] = "synthetic"
    try:
        build_synthetic_windows(frame)
    except ValueError as exc:
        assert "No complete valid 10-game windows" in str(exc)
    else:
        raise AssertionError("Expected no window for fewer than ten games")

    frame = _games(players=1, games_per_player=10)
    frame["source"] = "real"
    try:
        build_synthetic_windows(frame)
    except ValueError as exc:
        assert "No complete valid 10-game windows" in str(exc)
    else:
        raise AssertionError("Real source rows must not enter synthetic evaluation")
