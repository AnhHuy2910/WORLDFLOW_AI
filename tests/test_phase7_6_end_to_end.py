from __future__ import annotations

import csv
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from pipelines.run_phase7_6_offline_validation import (
    ARTIFACT_PATH,
    EXPECTED_ARTIFACT_SHA256,
    FEATURE_ORDER,
    _cluster_quality,
    _quality_summary,
    _subsampling_stability,
    run_phase7_6,
    sha256_file,
)


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _read_jsonl(path: Path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


@pytest.fixture(scope="module")
def generated(tmp_path_factory):
    root = tmp_path_factory.mktemp("phase7_6_outputs")
    data_dir = root / "data" / "phase7_6"
    report_dir = root / "reports" / "phase7_6"
    before_hash = sha256_file(ARTIFACT_PATH)
    result = run_phase7_6(data_dir=data_dir, report_dir=report_dir, test_root=root)
    return root, data_dir, report_dir, result, before_hash


def test_offline_import_blocks_database_and_env_access():
    script = r"""
import builtins, importlib.abc, io, sys
from pathlib import Path

class DenyDatabaseImport(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname == 'backend.db' or fullname.startswith('backend.db.'):
            raise AssertionError('backend.db import attempted')
        return None

sys.meta_path.insert(0, DenyDatabaseImport())
real_builtin_open, real_io_open = builtins.open, io.open
def deny_env_open(file, *args, **kwargs):
    if isinstance(file, (str, bytes, Path)) and Path(file).name.lower() == '.env':
        raise AssertionError('.env access attempted')
    return real_builtin_open(file, *args, **kwargs)
def deny_env_io_open(file, *args, **kwargs):
    if isinstance(file, (str, bytes, Path)) and Path(file).name.lower() == '.env':
        raise AssertionError('.env access attempted')
    return real_io_open(file, *args, **kwargs)
builtins.open, io.open = deny_env_open, deny_env_io_open

import pipelines.run_phase7_6_offline_validation as phase
phase._load_offline_dictionary()
phase._import_generator()
assert 'backend.db' not in sys.modules
"""
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONPATH"] = str(PROJECT_ROOT)
    completed = subprocess.run(
        [sys.executable, "-B", "-c", script],
        cwd=PROJECT_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr


def test_dictionary_adapter_matches_approved_dictionary_contract():
    from pipelines.run_phase7_6_offline_validation import _load_offline_dictionary

    adapter, manifest = _load_offline_dictionary()
    assert len(adapter.allowed_words) == 55
    assert len(adapter.solutions) == 50
    assert manifest["solutions_by_difficulty"] == {str(level): 10 for level in range(1, 6)}
    assert all(solution.enabled for solution in adapter.solutions)
    assert set(range(1, 6)) == {solution.difficulty for solution in adapter.solutions}


def test_generation_counts_profiles_and_relationships(generated):
    _root, data_dir, _report_dir, result, _before_hash = generated
    assert result["counts"]["players"] == 100
    for run_name in ("run_1", "run_2"):
        run_dir = data_dir / run_name
        players = _read_jsonl(run_dir / "players.jsonl")
        games = _read_jsonl(run_dir / "games.jsonl")
        guesses = _read_jsonl(run_dir / "guesses.jsonl")
        hints = _read_jsonl(run_dir / "hints.jsonl")
        events = _read_jsonl(run_dir / "events.jsonl")
        solutions = _read_jsonl(run_dir / "solutions.jsonl")
        assert len(players) == 100
        player_ids = {player["id"] for player in players}
        game_ids = {game["id"] for game in games}
        solution_ids = {solution["id"] for solution in solutions}
        assert all(game["player_id"] in player_ids for game in games)
        assert all(game["solution_id"] in solution_ids for game in games)
        assert all(guess["game_id"] in game_ids for guess in guesses)
        assert all(hint["game_id"] in game_ids for hint in hints)
        assert all(event["player_id"] in player_ids for event in events)
        assert all(event["game_id"] in game_ids for event in events)
        assert all(game["policy_version"] == "synthetic-v2.1" for game in games)
        assert all(game["decision_json"]["simulator_version"] == "synthetic-v2.1" for game in games)
        games_by_player = {}
        for game in games:
            games_by_player[game["player_id"]] = games_by_player.get(game["player_id"], 0) + 1
        assert len(games_by_player) == 100
        assert all(25 <= count <= 60 for count in games_by_player.values())
        assert all(guess["elapsed_ms"] > 0 for guess in guesses)
        assert all(hint["type"] == "reveal_letter" for hint in hints)
        assert all(hint["cost"] == 3 for hint in hints)
        assert "password_hash" not in players[0]
        assert "username" not in players[0]


def test_reproducibility_compares_semantic_records_and_feature_matrix(generated):
    _root, _data_dir, report_dir, result, _before_hash = generated
    report = json.loads((report_dir / "reproducibility_report.json").read_text(encoding="utf-8"))
    assert result["reproducibility"] is True
    assert report["semantic_entity_hashes_equal"] is True
    assert report["feature_matrix_hashes_equal"] is True
    assert report["lineage_hashes_equal"] is True
    assert report["excluded_non_deterministic_fields"]


def test_feature_order_formula_cutoff_and_identifier_separation(generated):
    _root, data_dir, report_dir, _result, _before_hash = generated
    snapshot = list(csv.DictReader((report_dir / "feature_snapshot.csv").open(encoding="utf-8", newline="")))
    lineage = _read_jsonl(data_dir / "run_1" / "feature_lineage.jsonl")
    games = {row["id"]: row for row in _read_jsonl(data_dir / "run_1" / "games.jsonl")}
    guesses = _read_jsonl(data_dir / "run_1" / "guesses.jsonl")
    hints = _read_jsonl(data_dir / "run_1" / "hints.jsonl")
    assert tuple(snapshot[0].keys()) == FEATURE_ORDER
    assert len(snapshot) == len(lineage)
    assert all("player_id" not in row and "game_id" not in row for row in snapshot)
    first_lineage = lineage[0]
    window_games = [games[game_id] for game_id in first_lineage["game_ids"]]
    cutoff = first_lineage["feature_cutoff_at"]
    assert all(game["ended_at"] <= cutoff for game in window_games)
    window_game_ids = set(first_lineage["game_ids"])
    per_game_counts, per_game_times, per_game_hints, statuses = [], [], [], []
    for game in window_games:
        gguesses = [row for row in guesses if row["game_id"] == game["id"]]
        per_game_counts.append(len(gguesses))
        per_game_times.append(sum(row["elapsed_ms"] for row in gguesses) / len(gguesses))
        per_game_hints.append(sum(row["game_id"] == game["id"] for row in hints))
        statuses.append(game["status"])
    expected = {
        "win_rate": sum(status == "won" for status in statuses) / 10,
        "avg_guesses": sum(per_game_counts) / 10,
        "guess_variability": float(np.std(per_game_counts, ddof=0)),
        "avg_guess_time_ms": sum(per_game_times) / 10,
        "hint_game_rate": sum(count > 0 for count in per_game_hints) / 10,
    }
    actual = {name: float(snapshot[0][name]) for name in FEATURE_ORDER}
    assert actual == pytest.approx(expected, rel=1e-12, abs=1e-9)
    assert all(row["elapsed_ms"] is not None for row in guesses)
    assert all(hint["game_id"] in window_game_ids or hint["game_id"] in games for hint in hints)


def test_feature_missing_policy_and_quality_gate():
    rows = [{name: float(index) for name in FEATURE_ORDER} for index in range(2)]
    rows[0]["avg_guess_time_ms"] = float("nan")
    summary = _quality_summary(rows)
    assert summary["features"]["avg_guess_time_ms"]["missing_count"] == 1
    assert summary["features"]["win_rate"]["missing_count"] == 0


def test_kmeans_inference_and_degenerate_metric_guard(generated):
    _root, _data_dir, report_dir, result, before_hash = generated
    metrics = json.loads((report_dir / "kmeans_metrics.json").read_text(encoding="utf-8"))
    assert metrics["feature_count"] == 5
    assert metrics["evaluation_windows"] > 3
    assert len(metrics["cluster_distribution"]) == 3
    assert sum(row["count"] for row in metrics["cluster_distribution"]) == metrics["evaluation_windows"]
    assert all(0 <= row["unique_players"] <= metrics["synthetic_players"] for row in metrics["cluster_distribution"])
    stability = metrics["subsampling_stability"]
    assert stability["status"] == "EVALUATED"
    assert stability["repeats"] == 100
    assert stability["method"].find("no model refit") >= 0
    assert result["kmeans"]["model_version"]
    guarded = _cluster_quality(np.zeros(5, dtype=int), np.zeros((5, 5), dtype=float))
    assert guarded["status"] == "NOT EVALUATED"
    assert guarded["silhouette_score"] is None
    integrity = json.loads((report_dir / "artifact_integrity.json").read_text(encoding="utf-8"))
    assert integrity["before_sha256"] == EXPECTED_ARTIFACT_SHA256
    assert integrity["artifact_unchanged"] is True
    assert integrity["scaler_and_centroids_unchanged"] is True
    assert integrity["components_before"] == integrity["components_after"]
    assert sha256_file(ARTIFACT_PATH) == before_hash


def test_player_subsampling_stability_is_deterministic_and_does_not_refit():
    player_ids = [f"synthetic-{player}" for player in range(25) for _ in range(3)]
    labels = np.asarray([(player + window) % 3 for player in range(25) for window in range(3)])
    first = _subsampling_stability(player_ids, labels)
    second = _subsampling_stability(player_ids, labels)
    assert first == second
    assert first["status"] == "EVALUATED"
    assert first["repeats"] == 100
    assert 0 <= first["total_variation_max"] <= 1


def test_manifest_quality_and_checksums(generated):
    _root, data_dir, report_dir, _result, _before_hash = generated
    manifest = json.loads((report_dir / "dataset_manifest.json").read_text(encoding="utf-8"))
    quality = json.loads((report_dir / "data_quality_report.json").read_text(encoding="utf-8"))
    assert manifest["generator_version"] == "synthetic-v2.1"
    assert manifest["dictionary"]["role"] == "TEST_ONLY"
    assert manifest["dictionary"]["license"] == "NOT_SPECIFIED"
    assert manifest["dictionary"]["sha256"] == "0d1e0aae0668bab61529bf61eb7f8a620060f1d00a19b820d60e91720a885985"
    assert manifest["feature_order"] == list(FEATURE_ORDER)
    assert manifest["reproducibility"]["status"] == "PASS"
    assert all(value == 0 for value in quality["duplicate_ids"].values())
    assert all(value == 0 for value in quality["broken_links"].values())
    for relative, expected_hash in manifest["sha256"].items():
        path = data_dir / relative
        assert hashlib.sha256(path.read_bytes()).hexdigest() == expected_hash
    assert len(manifest["report_charts"]) == 3
    assert all((report_dir / relative).is_file() for relative in manifest["report_charts"])


def test_runner_refuses_existing_outputs_without_overwriting(tmp_path):
    data_dir, report_dir = tmp_path / "data", tmp_path / "reports"
    data_dir.mkdir()
    marker = data_dir / "keep.txt"
    marker.write_text("untouched", encoding="utf-8")
    with pytest.raises(FileExistsError):
        run_phase7_6(data_dir=data_dir, report_dir=report_dir, test_root=tmp_path)
    assert marker.read_text(encoding="utf-8") == "untouched"
