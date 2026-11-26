from __future__ import annotations

import ast
import hashlib
import json
import random
from datetime import datetime, timedelta, timezone

from pipelines.audit_kmeans_v2_lineage import FEATURES
from pipelines.validate_synthetic_v2_1_phase7_5 import (
    ARTIFACT_PATH,
    EXPECTED_SEED,
    EXPECTED_SIMULATOR,
    audit_exporter_source,
    audit_generator_source,
    canonical_jsonl_bytes,
    inspect_artifact,
    validate_manifest,
    validate_snapshot,
)


def _snapshot_fixture():
    player_key = "p_test_cohort_01"
    players = [{
        "player_key": player_key,
        "source": "synthetic",
        "simulator_version": EXPECTED_SIMULATOR,
    }]
    games, guesses, hints, events = [], [], [], []
    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    for index in range(10):
        game_key = f"g_test_{index:02d}"
        guess_key = f"q_test_{index:02d}"
        start = base + timedelta(days=index)
        end = start + timedelta(seconds=120)
        games.append({
            "game_key": game_key,
            "player_key": player_key,
            "source": "synthetic",
            "simulator_version": EXPECTED_SIMULATOR,
            "policy_version": EXPECTED_SIMULATOR,
            "status": "won" if index % 2 == 0 else "lost",
            "difficulty": 3,
            "started_at": start,
            "ended_at": end,
        })
        events.append({
            "event_key": f"e_start_{index:02d}",
            "game_key": game_key,
            "event_type": "game_started",
            "source": "synthetic",
            "simulator_version": EXPECTED_SIMULATOR,
            "event_at": start,
        })
        elapsed = 100_000 + index * 1_000
        guesses.append({
            "guess_key": guess_key,
            "game_key": game_key,
            "guess_index": 1,
            "elapsed_ms": elapsed,
            "created_at": start + timedelta(seconds=100),
        })
        events.append({
            "event_key": f"e_guess_{index:02d}",
            "game_key": game_key,
            "guess_key": guess_key,
            "event_type": "guess_submitted",
            "source": "synthetic",
            "simulator_version": EXPECTED_SIMULATOR,
            "elapsed_ms": elapsed,
            "event_at": start + timedelta(seconds=100),
        })
        if index in (1, 7):
            hint_key = f"h_test_{index:02d}"
            hints.append({
                "hint_key": hint_key,
                "game_key": game_key,
                "type": "reveal_letter",
                "cost": 3,
                "created_at": start + timedelta(seconds=50),
            })
            events.append({
                "event_key": f"e_hint_{index:02d}",
                "game_key": game_key,
                "hint_key": hint_key,
                "event_type": "hint_used",
                "source": "synthetic",
                "simulator_version": EXPECTED_SIMULATOR,
                "event_at": start + timedelta(seconds=50),
            })
        events.append({
            "event_key": f"e_end_{index:02d}",
            "game_key": game_key,
            "event_type": "game_won" if index % 2 == 0 else "game_lost",
            "source": "synthetic",
            "simulator_version": EXPECTED_SIMULATOR,
            "event_at": end,
        })
    normalized = [
        *({"record_type": "player", **r} for r in players),
        *({"record_type": "game", **r} for r in games),
        *({"record_type": "guess", **r} for r in guesses),
        *({"record_type": "hint", **r} for r in hints),
        *({"record_type": "event", **r} for r in events),
    ]
    digest = hashlib.sha256(canonical_jsonl_bytes(normalized)).hexdigest()
    manifest = {
        "source": "synthetic",
        "simulator_version": EXPECTED_SIMULATOR,
        "seed": EXPECTED_SEED,
        "feature_order": list(FEATURES),
        "sha256": digest,
    }
    return manifest, digest, players, games, guesses, hints, events


def test_generator_version_seed_and_database_bound_execution_are_audited_statically():
    result = audit_generator_source()
    assert result["simulator_version"] == "synthetic-v2.1"
    assert result["seed_default"] == EXPECTED_SEED
    assert result["configured_player_count"] == 100
    assert result["player_groups"] == {"strong": 25, "good": 35, "average": 25, "weak": 15}
    assert result["games_per_player_range"] == (25, 60)
    assert result["trajectory_assignment_is_balanced_by_source"] is True
    assert result["uses_random_local_seed"] is True
    assert result["database_engine_imported"] is True
    assert result["database_session_opened_in_entrypoint"] is True
    assert result["offline_execution_supported"] is False
    assert result["generator_runtime_executed"] is False


def test_seeded_random_primitive_repeats_but_is_not_claimed_as_generator_reproducibility():
    first = random.Random(EXPECTED_SEED)
    second = random.Random(EXPECTED_SEED)
    assert [first.randint(0, 1_000_000) for _ in range(20)] == [
        second.randint(0, 1_000_000) for _ in range(20)
    ]
    audit = audit_generator_source()
    assert "end-to-end reproducibility is not established" in audit["determinism_assessment"]


def test_existing_exporter_is_not_misclassified_as_v2_1_export():
    result = audit_exporter_source()
    assert result["filters_game_policy_synthetic_v2"] is True
    assert result["filters_game_policy_synthetic_v2_1"] is False
    assert result["exports_per_guess_elapsed_ms"] is False
    assert result["exports_guess_rows"] is False
    assert result["exports_hint_records"] is False
    assert result["has_player_or_game_identifiers"] is True


def test_manifest_requires_exact_v21_provenance_feature_order_and_matching_sha():
    manifest, digest, *_ = _snapshot_fixture()
    assert validate_manifest(manifest, digest) == []
    assert "provenance_not_exact_synthetic_v2_1" in validate_manifest(
        {**manifest, "simulator_version": "synthetic-v1"}, digest
    )
    assert "feature_order_mismatch" in validate_manifest(
        {**manifest, "feature_order": list(reversed(FEATURES))}, digest
    )
    assert "content_sha256_missing_or_mismatch" in validate_manifest(manifest, "0" * 64)


def test_canonical_jsonl_is_repeatable_and_row_order_independent():
    rows = [{"kind": "game", "game_key": "g_test_2"}, {"kind": "game", "game_key": "g_test_1"}]
    assert canonical_jsonl_bytes(rows) == canonical_jsonl_bytes(list(reversed(rows)))
    assert hashlib.sha256(canonical_jsonl_bytes(rows)).hexdigest() == hashlib.sha256(
        canonical_jsonl_bytes(list(reversed(rows)))
    ).hexdigest()


def test_valid_v21_snapshot_preserves_elapsed_hint_linkage_and_phase6_feature_order():
    manifest, digest, players, games, guesses, hints, events = _snapshot_fixture()
    result = validate_snapshot(manifest, players, games, guesses, hints, events, actual_sha256=digest)
    assert result["eligible"] is True
    assert result["issues"] == []
    assert result["counts"] == {"players": 1, "games": 10, "guesses": 10, "hints": 2, "events": 32, "windows": 1}
    assert tuple(result["features"]) == FEATURES
    assert result["windows"][0]["features"]["win_rate"] == 0.5
    assert result["windows"][0]["features"]["avg_guess_time_ms"] == 104_500.0
    assert result["windows"][0]["features"]["hint_game_rate"] == 0.2
    assert result["raw_identifiers_returned"] is False


def test_v1_unknown_or_mixed_provenance_is_rejected():
    manifest, digest, players, games, guesses, hints, events = _snapshot_fixture()
    games[0]["simulator_version"] = "synthetic-v1"
    result = validate_snapshot(manifest, players, games, guesses, hints, events, actual_sha256=digest)
    assert result["eligible"] is False
    assert "game_provenance_mismatch" in result["issues"]
    assert result["windows"] == []


def test_elapsed_null_zero_negative_and_out_of_range_are_rejected():
    for elapsed, expected in (
        (None, "elapsed_ms_missing_or_not_integer"),
        (0, "elapsed_ms_zero"),
        (-1, "elapsed_ms_negative"),
        (400_000, "elapsed_ms_outside_generator_range"),
    ):
        manifest, digest, players, games, guesses, hints, events = _snapshot_fixture()
        guesses[0]["elapsed_ms"] = elapsed
        matching_event = next(e for e in events if e.get("guess_key") == guesses[0]["guess_key"])
        matching_event["elapsed_ms"] = elapsed
        result = validate_snapshot(manifest, players, games, guesses, hints, events, actual_sha256=digest)
        assert result["eligible"] is False
        assert expected in result["issues"]


def test_hint_missing_event_or_orphan_hint_is_rejected():
    manifest, digest, players, games, guesses, hints, events = _snapshot_fixture()
    events[:] = [e for e in events if e.get("hint_key") != hints[0]["hint_key"]]
    result = validate_snapshot(manifest, players, games, guesses, hints, events, actual_sha256=digest)
    assert "hint_event_count_mismatch" in result["issues"]

    manifest, digest, players, games, guesses, hints, events = _snapshot_fixture()
    hints[0]["game_key"] = "g_test_orphan"
    result = validate_snapshot(manifest, players, games, guesses, hints, events, actual_sha256=digest)
    assert "hint_game_link_missing" in result["issues"]


def test_duplicate_keys_missing_guesses_and_split_leakage_are_rejected():
    manifest, digest, players, games, guesses, hints, events = _snapshot_fixture()
    guesses.append(dict(guesses[0]))
    result = validate_snapshot(manifest, players, games, guesses, hints, events, actual_sha256=digest)
    assert "duplicate_guess_key" in result["issues"]
    assert "duplicate_game_guess_index" in result["issues"]

    manifest, digest, players, games, guesses, hints, events = _snapshot_fixture()
    guesses[:] = [g for g in guesses if g["game_key"] != games[0]["game_key"]]
    events[:] = [e for e in events if e.get("guess_key") != "q_test_00"]
    result = validate_snapshot(manifest, players, games, guesses, hints, events, actual_sha256=digest)
    assert "game_guess_count_invalid" in result["issues"]

    manifest, digest, players, games, guesses, hints, events = _snapshot_fixture()
    games[0]["split"] = "train"
    games[1]["split"] = "test"
    result = validate_snapshot(manifest, players, games, guesses, hints, events, actual_sha256=digest)
    assert "player_split_leakage" in result["issues"]


def test_sensitive_fields_raw_uuid_keys_and_elapsed_event_mismatch_are_rejected():
    manifest, digest, players, games, guesses, hints, events = _snapshot_fixture()
    players[0]["email"] = "never-export-this@example.invalid"
    result = validate_snapshot(manifest, players, games, guesses, hints, events, actual_sha256=digest)
    assert "records_contain_forbidden_field" in result["issues"]
    assert "never-export-this@example.invalid" not in json.dumps(result)

    manifest, digest, players, games, guesses, hints, events = _snapshot_fixture()
    players[0]["player_key"] = "p_123e4567-e89b-42d3-a456-426614174000"
    result = validate_snapshot(manifest, players, games, guesses, hints, events, actual_sha256=digest)
    assert "player_key_invalid" in result["issues"]

    manifest, digest, players, games, guesses, hints, events = _snapshot_fixture()
    guess_event = next(e for e in events if e.get("event_type") == "guess_submitted")
    guess_event["elapsed_ms"] += 1
    result = validate_snapshot(manifest, players, games, guesses, hints, events, actual_sha256=digest)
    assert "guess_elapsed_event_mismatch" in result["issues"]


def test_artifact_integrity_and_no_database_env_imports():
    before = hashlib.sha256(ARTIFACT_PATH.read_bytes()).hexdigest()
    result = inspect_artifact()
    after = hashlib.sha256(ARTIFACT_PATH.read_bytes()).hexdigest()
    assert before == after == result["sha256_before"] == result["sha256_after"]
    assert result["unchanged"] is True
    assert result["feature_order_matches_contract"] is True
    assert result["scaler_parameters_unchanged"] is True
    assert result["centroids_unchanged"] is True
    source = (ARTIFACT_PATH.parents[1] / "pipelines" / "validate_synthetic_v2_1_phase7_5.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    assert not any(name.startswith(("backend.db", "dotenv", "sqlalchemy", "psycopg")) for name in imported)
    assert "os.environ" not in source
    assert "DATABASE_URL" not in source
    assert "from pipelines.seed_synthetic_v2 import" not in source

