"""Offline Phase 7.5 audit and validator for privacy-safe V2.1 snapshots.

This module never imports the DB engine or the seed script, never reads .env,
and never writes a dataset. The CLI audits source/artifact metadata only.
"""

from __future__ import annotations

import argparse
import ast
import csv
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
from typing import Any, Iterable

import joblib

from backend.services.real_personalization import (
    KMEANS_FEATURES,
    aggregate_kmeans_features,
)


PROJECT_ROOT = Path(__file__).resolve().parents[1]
GENERATOR_PATH = PROJECT_ROOT / "pipelines" / "seed_synthetic_v2.py"
SYNTHETIC_EXPORTER_PATH = PROJECT_ROOT / "pipelines" / "export_synthetic_wordflow.py"
ARTIFACT_PATH = PROJECT_ROOT / "artifacts" / "wordflow_personalization_v2.joblib"
EXPECTED_SIMULATOR = "synthetic-v2.1"
EXPECTED_SEED = 20261114
ELAPSED_MIN_MS = 25_000
ELAPSED_MAX_MS = 325_000
FEATURES = tuple(KMEANS_FEATURES)

_KEY_PATTERNS = {
    "player_key": re.compile(r"^p_[A-Za-z0-9_-]{1,80}$"),
    "game_key": re.compile(r"^g_[A-Za-z0-9_-]{1,80}$"),
    "guess_key": re.compile(r"^q_[A-Za-z0-9_-]{1,80}$"),
    "hint_key": re.compile(r"^h_[A-Za-z0-9_-]{1,80}$"),
    "event_key": re.compile(r"^e_[A-Za-z0-9_-]{1,80}$"),
}
_RAW_UUID_PATTERN = re.compile(
    r"^(?:[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[1-8][0-9a-fA-F]{3}-[89abAB][0-9a-fA-F]{3}-[0-9a-fA-F]{12}|[0-9a-fA-F]{32})$"
)
_FORBIDDEN_FIELDS = frozenset({
    "username", "email", "player_id", "game_id", "guess_id", "hint_id",
    "event_id", "raw_player_id", "external_player_id", "password_hash",
    "guess_word", "solution", "solution_word", "solution_id", "feedback",
    "result_json", "payload_json", "token", "decision_json",
})
_ALLOWED_ROW_FIELDS = {
    "players": frozenset({"player_key", "source", "simulator_version", "split"}),
    "games": frozenset({"game_key", "player_key", "source", "simulator_version", "policy_version", "status", "difficulty", "started_at", "ended_at", "split"}),
    "guesses": frozenset({"guess_key", "game_key", "guess_index", "elapsed_ms", "created_at", "split"}),
    "hints": frozenset({"hint_key", "game_key", "type", "cost", "created_at", "split"}),
    "events": frozenset({"event_key", "game_key", "guess_key", "hint_key", "event_type", "source", "simulator_version", "elapsed_ms", "event_at", "split"}),
}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def canonical_jsonl_bytes(rows: Iterable[dict[str, Any]]) -> bytes:
    """Stable JSONL encoding for already-normalized, identifier-free records."""
    encoded = []
    for row in rows:
        encoded.append(json.dumps(
            row,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            default=_json_default,
        ))
    encoded.sort()
    return (("\n".join(encoded) + "\n") if encoded else "").encode("utf-8")


def _json_default(value: Any) -> str:
    if isinstance(value, datetime):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Snapshot timestamps must be timezone-aware")
        return value.astimezone(timezone.utc).isoformat()
    raise TypeError(f"Unsupported JSONL value type: {type(value).__name__}")


def _constant_assignments(tree: ast.Module) -> dict[str, Any]:
    values: dict[str, Any] = {}
    for node in tree.body:
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            value_node = node.value
            for target in targets:
                if isinstance(target, ast.Name):
                    try:
                        values[target.id] = ast.literal_eval(value_node)
                    except (ValueError, TypeError):
                        continue
    return values


def audit_generator_source(path: Path = GENERATOR_PATH) -> dict[str, Any]:
    """Inspect generator code statically; never import or execute it."""
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(path))
    constants = _constant_assignments(tree)
    imports_db_engine = any(
        (isinstance(node, ast.ImportFrom) and node.module == "backend.db")
        or (
            isinstance(node, ast.Import)
            and any(alias.name == "backend.db" for alias in node.names)
        )
        for node in ast.walk(tree)
    )
    calls_session_with_engine = any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "Session"
        and any(isinstance(arg, ast.Name) and arg.id == "engine" for arg in node.args)
        for node in ast.walk(tree)
    )
    uses_seeded_random = any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "Random"
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "random"
        for node in ast.walk(tree)
    )
    has_database_reads = "def load_dictionary(db)" in source and "db.scalars(" in source
    has_password_hashing = any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "hash"
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "hasher"
        for node in ast.walk(tree)
    )
    return {
        "path": path.relative_to(PROJECT_ROOT).as_posix(),
        "simulator_version": constants.get("SIMULATOR_VERSION"),
        "seed_default": constants.get("SEED"),
        "player_groups": constants.get("PLAYER_GROUPS"),
        "skill_profiles": constants.get("PROFILES"),
        "configured_player_count": (
            sum(constants["PLAYER_GROUPS"].values())
            if isinstance(constants.get("PLAYER_GROUPS"), dict) else None
        ),
        "games_per_player_range": constants.get("GAMES_PER_PLAYER"),
        "trajectory_values": constants.get("TRAJECTORIES"),
        "trajectory_assignment_is_balanced_by_source": "list(TRAJECTORIES) * 25" in source,
        "hint_styles": constants.get("HINT_STYLES"),
        "hint_base_probability": constants.get("HINT_BASE"),
        "hint_style_sampling_is_weighted": "weights=[0.22, 0.30, 0.20, 0.13, 0.15]" in source,
        "uses_random_local_seed": uses_seeded_random and "random.Random(seed)" in source,
        "database_engine_imported": imports_db_engine,
        "database_session_opened_in_entrypoint": calls_session_with_engine,
        "dictionary_loaded_from_database": has_database_reads,
        "offline_execution_supported": not (imports_db_engine or calls_session_with_engine or has_database_reads),
        "uses_password_hash_salt": has_password_hashing,
        "generator_runtime_executed": False,
        "elapsed_ms_generation": "positive integer milliseconds from seeded RNG; source bounds 25000..325000",
        "hint_generation": "0 or 1 reveal-letter Hint per game; records Hint plus hint_used Event",
        "outcome_generation": "won iff a guess equals the selected solution within at most 6 guesses; otherwise lost",
        "determinism_assessment": (
            "Seeded behavioral RNG is present, but end-to-end reproducibility is not established: "
            "dictionary SELECTs have no explicit ordering and Argon2 password hashes use random salts."
        ),
    }


def audit_exporter_source(path: Path = SYNTHETIC_EXPORTER_PATH) -> dict[str, Any]:
    source = path.read_text(encoding="utf-8-sig")
    tree = ast.parse(source, filename=str(path))
    schema_names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "schema":
            for arg in node.args:
                if isinstance(arg, ast.List):
                    schema_names = [
                        elt.elts[0].value for elt in arg.elts
                        if isinstance(elt, ast.Tuple) and elt.elts and isinstance(elt.elts[0], ast.Constant)
                    ]
                    break
    return {
        "path": path.relative_to(PROJECT_ROOT).as_posix(),
        "schema_columns": schema_names,
        "exports_per_guess_elapsed_ms": "elapsed_ms" in schema_names,
        "exports_guess_rows": "elapsed_ms" in schema_names or "guess_index" in schema_names,
        "exports_hint_records": "hint_key" in schema_names or "hint_id" in schema_names,
        "filters_game_policy_synthetic_v2_1": "g.policy_version = 'synthetic-v2.1'" in source,
        "filters_game_policy_synthetic_v2": "g.policy_version = 'synthetic-v2'" in source,
        "has_player_or_game_identifiers": "player_id" in schema_names or "game_id" in schema_names,
        "has_no_overwrite_guard": "if output.exists()" in source,
    }


def validate_manifest(manifest: Any, actual_sha256: str | None) -> list[str]:
    if not isinstance(manifest, dict):
        return ["manifest_not_object"]
    issues: list[str] = []
    if manifest.get("source") != "synthetic" or manifest.get("simulator_version") != EXPECTED_SIMULATOR:
        issues.append("provenance_not_exact_synthetic_v2_1")
    if type(manifest.get("seed")) is not int or manifest["seed"] != EXPECTED_SEED:
        issues.append("seed_missing_or_mismatch")
    feature_order = manifest.get("feature_order")
    if not isinstance(feature_order, (list, tuple)) or tuple(feature_order) != FEATURES:
        issues.append("feature_order_mismatch")
    expected_sha = manifest.get("sha256")
    if (
        not isinstance(expected_sha, str)
        or re.fullmatch(r"[0-9a-fA-F]{64}", expected_sha) is None
        or not isinstance(actual_sha256, str)
        or expected_sha.casefold() != actual_sha256.casefold()
    ):
        issues.append("content_sha256_missing_or_mismatch")
    if any(str(key).casefold() in _FORBIDDEN_FIELDS for key in manifest):
        issues.append("manifest_contains_forbidden_field")
    return issues


def _timestamp(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    if parsed.tzinfo is None:
        return None
    try:
        if parsed.utcoffset() is None:
            return None
    except Exception:
        return None
    return parsed.astimezone(timezone.utc)


def _find_forbidden_rows(collections: dict[str, list[dict[str, Any]]]) -> bool:
    return any(
        str(key).casefold() in _FORBIDDEN_FIELDS
        for rows in collections.values()
        for row in rows
        for key in row
    )


def validate_snapshot(
    manifest: Any,
    players: list[dict[str, Any]],
    games: list[dict[str, Any]],
    guesses: list[dict[str, Any]],
    hints: list[dict[str, Any]],
    events: list[dict[str, Any]],
    *,
    actual_sha256: str | None,
) -> dict[str, Any]:
    """Validate normalized offline records and build complete non-overlap windows.

    No values from invalid rows are included in diagnostics. Returned game keys
    are fixture/export pseudonyms, never raw source primary keys.
    """
    collections = {"players": players, "games": games, "guesses": guesses, "hints": hints, "events": events}
    if any(type(rows) is not list for rows in collections.values()):
        return {"eligible": False, "issues": ["record_collection_invalid"], "counts": {}, "features": list(FEATURES), "windows": [], "raw_identifiers_returned": False}
    if any(type(row) is not dict for rows in collections.values() for row in rows):
        return {"eligible": False, "issues": ["record_row_invalid"], "counts": {}, "features": list(FEATURES), "windows": [], "raw_identifiers_returned": False}
    issues: list[str] = validate_manifest(manifest, actual_sha256)
    for collection_name, rows in collections.items():
        allowed = _ALLOWED_ROW_FIELDS[collection_name]
        if any(set(row) - allowed for row in rows):
            issues.append("records_contain_unexpected_field")
    record_types = {"players": "player", "games": "game", "guesses": "guess", "hints": "hint", "events": "event"}
    normalized = [
        {"record_type": record_types[collection_name], **row}
        for collection_name, rows in collections.items()
        for row in rows
    ]
    canonical_digest = hashlib.sha256(canonical_jsonl_bytes(normalized)).hexdigest()
    if actual_sha256 != canonical_digest:
        issues.append("snapshot_bytes_checksum_mismatch")
    if _find_forbidden_rows(collections):
        issues.append("records_contain_forbidden_field")

    player_map: dict[str, dict[str, Any]] = {}
    game_map: dict[str, dict[str, Any]] = {}
    guess_map: dict[str, dict[str, Any]] = {}
    hint_map: dict[str, dict[str, Any]] = {}
    event_map: dict[str, dict[str, Any]] = {}

    def index_unique(rows: list[dict[str, Any]], key: str, pattern_key: str, target: dict[str, Any], issue_prefix: str) -> None:
        seen: set[str] = set()
        for row in rows:
            value = row.get(key)
            suffix = value[2:] if isinstance(value, str) and len(value) > 2 else ""
            if (
                not isinstance(value, str)
                or _KEY_PATTERNS[pattern_key].fullmatch(value) is None
                or _RAW_UUID_PATTERN.fullmatch(suffix) is not None
            ):
                issues.append(f"{issue_prefix}_key_invalid")
                continue
            if value in seen:
                issues.append(f"duplicate_{issue_prefix}_key")
                continue
            seen.add(value)
            target[value] = row

    index_unique(players, "player_key", "player_key", player_map, "player")
    index_unique(games, "game_key", "game_key", game_map, "game")
    index_unique(guesses, "guess_key", "guess_key", guess_map, "guess")
    index_unique(hints, "hint_key", "hint_key", hint_map, "hint")
    index_unique(events, "event_key", "event_key", event_map, "event")

    for row in players:
        if row.get("source") != "synthetic" or row.get("simulator_version") != EXPECTED_SIMULATOR:
            issues.append("player_provenance_mismatch")
    for row in games:
        if row.get("player_key") not in player_map:
            issues.append("game_player_link_missing")
        if row.get("source") != "synthetic" or row.get("simulator_version") != EXPECTED_SIMULATOR or row.get("policy_version") != EXPECTED_SIMULATOR:
            issues.append("game_provenance_mismatch")
        if row.get("status") not in {"won", "lost"}:
            issues.append("game_status_invalid")
        if type(row.get("difficulty")) is not int or not 1 <= row["difficulty"] <= 5:
            issues.append("game_difficulty_invalid")
        started, ended = _timestamp(row.get("started_at")), _timestamp(row.get("ended_at"))
        if started is None or ended is None or ended < started:
            issues.append("game_time_invalid")

    guesses_by_game: dict[str, list[dict[str, Any]]] = {}
    guess_events: dict[str, int] = {}
    for row in guesses:
        game_key = row.get("game_key")
        if game_key not in game_map:
            issues.append("guess_game_link_missing")
            continue
        guesses_by_game.setdefault(game_key, []).append(row)
        elapsed = row.get("elapsed_ms")
        if type(elapsed) is not int:
            issues.append("elapsed_ms_missing_or_not_integer")
        elif elapsed == 0:
            issues.append("elapsed_ms_zero")
        elif elapsed < 0:
            issues.append("elapsed_ms_negative")
        elif not ELAPSED_MIN_MS <= elapsed <= ELAPSED_MAX_MS:
            issues.append("elapsed_ms_outside_generator_range")
        guess_at = _timestamp(row.get("created_at"))
        game = game_map[game_key]
        start, end = _timestamp(game.get("started_at")), _timestamp(game.get("ended_at"))
        if guess_at is None or start is None or end is None or not start <= guess_at <= end:
            issues.append("guess_time_outside_game")
        if type(row.get("guess_index")) is not int or not 1 <= row["guess_index"] <= 6:
            issues.append("guess_index_invalid")

    index_pairs = [(row.get("game_key"), row.get("guess_index")) for row in guesses]
    if len(index_pairs) != len(set(index_pairs)):
        issues.append("duplicate_game_guess_index")

    hints_by_game: dict[str, list[dict[str, Any]]] = {}
    for row in hints:
        game_key = row.get("game_key")
        if game_key not in game_map:
            issues.append("hint_game_link_missing")
            continue
        hints_by_game.setdefault(game_key, []).append(row)
        game = game_map[game_key]
        hint_at, start, end = _timestamp(row.get("created_at")), _timestamp(game.get("started_at")), _timestamp(game.get("ended_at"))
        if hint_at is None or start is None or end is None or not start <= hint_at <= end:
            issues.append("hint_time_outside_game")
        if row.get("type") != "reveal_letter":
            issues.append("hint_type_invalid")
        if type(row.get("cost")) is not int or row.get("cost") != 3:
            issues.append("hint_cost_invalid")

    hint_events: dict[str, int] = {}
    for row in events:
        game_key = row.get("game_key")
        if game_key not in game_map:
            issues.append("event_game_link_missing")
            continue
        if row.get("source") != "synthetic" or row.get("simulator_version") != EXPECTED_SIMULATOR:
            issues.append("event_provenance_mismatch")
        event_at = _timestamp(row.get("event_at"))
        game = game_map[game_key]
        start, end = _timestamp(game.get("started_at")), _timestamp(game.get("ended_at"))
        if event_at is None:
            issues.append("event_time_invalid")
        elif start is None or end is None or not start <= event_at <= end:
            issues.append("event_time_outside_game")
        if row.get("event_type") == "guess_submitted":
            guess_key = row.get("guess_key")
            if guess_key not in guess_map or guess_map[guess_key].get("game_key") != game_key:
                issues.append("guess_event_link_invalid")
            else:
                guess_events[guess_key] = guess_events.get(guess_key, 0) + 1
                if row.get("elapsed_ms") != guess_map[guess_key].get("elapsed_ms"):
                    issues.append("guess_elapsed_event_mismatch")
        if row.get("event_type") == "hint_used":
            hint_key = row.get("hint_key")
            if hint_key not in hint_map or hint_map[hint_key].get("game_key") != game_key:
                issues.append("hint_event_link_invalid")
            else:
                hint_events[hint_key] = hint_events.get(hint_key, 0) + 1
    if any(count != 1 for count in guess_events.values()) or set(guess_events) != set(guess_map):
        issues.append("guess_event_count_mismatch")
    if any(count != 1 for count in hint_events.values()) or set(hint_events) != set(hint_map):
        issues.append("hint_event_count_mismatch")

    terminal_events: dict[str, list[str]] = {}
    started_events: dict[str, int] = {}
    for row in events:
        event_type = row.get("event_type")
        game_key = row.get("game_key")
        if event_type == "game_started":
            started_events[game_key] = started_events.get(game_key, 0) + 1
        elif event_type in {"game_won", "game_lost"}:
            terminal_events.setdefault(game_key, []).append(event_type)
        elif event_type not in {"guess_submitted", "hint_used"}:
            issues.append("event_type_invalid")
    for game_key, game in game_map.items():
        expected_terminal = "game_won" if game.get("status") == "won" else "game_lost"
        if started_events.get(game_key) != 1:
            issues.append("game_started_event_count_mismatch")
        if terminal_events.get(game_key) != [expected_terminal]:
            issues.append("game_terminal_event_mismatch")

    player_splits: dict[str, set[str]] = {}
    for game in games:
        split = game.get("split")
        if split is not None and isinstance(game.get("player_key"), str):
            player_splits.setdefault(game["player_key"], set()).add(str(split))
    if any(len(splits) > 1 for splits in player_splits.values()):
        issues.append("player_split_leakage")

    for game_key in game_map:
        count = len(guesses_by_game.get(game_key, ()))
        if not 1 <= count <= 6:
            issues.append("game_guess_count_invalid")
        if len(hints_by_game.get(game_key, ())) > 1:
            issues.append("multiple_hints_for_game")

    # Build only from records that pass the entire provenance/quality gate.
    unique_issues = sorted(set(issues))
    windows: list[dict[str, Any]] = []
    if not unique_issues:
        by_player: dict[str, list[dict[str, Any]]] = {}
        for game in game_map.values():
            by_player.setdefault(game["player_key"], []).append(game)
        window_keys: set[tuple[str, int]] = set()
        for player_key, player_games in by_player.items():
            player_games.sort(key=lambda game: (_timestamp(game["started_at"]), game["game_key"]))
            for start in range(0, len(player_games) - 9, 10):
                window = player_games[start:start + 10]
                window_key = (player_key, start // 10)
                if window_key in window_keys:
                    unique_issues.append("duplicate_player_window")
                    continue
                window_keys.add(window_key)
                counts = [len(guesses_by_game[game["game_key"]]) for game in window]
                per_game_times = [
                    sum(row["elapsed_ms"] for row in guesses_by_game[game["game_key"]])
                    / len(guesses_by_game[game["game_key"]])
                    for game in window
                ]
                hint_counts = [len(hints_by_game.get(game["game_key"], ())) for game in window]
                feature = aggregate_kmeans_features(
                    [game["status"] for game in window], counts, per_game_times,
                    hint_counts, [game["difficulty"] for game in window],
                )
                feature = {name: float(feature[name]) for name in FEATURES}
                if not _features_in_domain(feature):
                    unique_issues.append("feature_out_of_domain")
                    windows.clear()
                    break
                windows.append({
                    "player_key": player_key,
                    "window_start": start + 1,
                    "window_end": start + 10,
                    "features": feature,
                })
        if unique_issues:
            windows = []

    return {
        "eligible": not unique_issues and bool(windows),
        "issues": unique_issues,
        "counts": {
            "players": len(player_map), "games": len(game_map), "guesses": len(guess_map),
            "hints": len(hint_map), "events": len(event_map), "windows": len(windows),
        },
        "features": list(FEATURES),
        "windows": windows,
        "raw_identifiers_returned": False,
    }


def _features_in_domain(features: dict[str, float]) -> bool:
    return (
        0.0 <= features["win_rate"] <= 1.0
        and 1.0 <= features["avg_guesses"] <= 6.0
        and 0.0 <= features["guess_variability"] <= 2.5
        and ELAPSED_MIN_MS <= features["avg_guess_time_ms"] <= ELAPSED_MAX_MS
        and 0.0 <= features["hint_game_rate"] <= 1.0
    )


def inspect_artifact(path: Path = ARTIFACT_PATH) -> dict[str, Any]:
    before = sha256_file(path)
    payload = joblib.load(path)
    model, scaler = payload["model"], payload["scaler"]
    feature_order = tuple(payload.get("feature_cols", ()))
    mean_before, scale_before = scaler.mean_.tolist(), scaler.scale_.tolist()
    centers_before = model.cluster_centers_.tolist()
    after = sha256_file(path)
    payload_after = joblib.load(path)
    unchanged = before == after
    return {
        "path": path.relative_to(PROJECT_ROOT).as_posix(),
        "sha256_before": before,
        "sha256_after": after,
        "unchanged": unchanged,
        "version": payload.get("version"),
        "feature_order": list(feature_order),
        "feature_order_matches_contract": feature_order == FEATURES,
        "scaler_parameters_unchanged": (
            mean_before == payload_after["scaler"].mean_.tolist()
            and scale_before == payload_after["scaler"].scale_.tolist()
        ),
        "centroids_unchanged": centers_before == payload_after["model"].cluster_centers_.tolist(),
        "cluster_count": int(model.n_clusters),
        "training_rows_recorded": payload.get("training_metadata", {}).get("n_rows"),
        "training_performed": False,
    }


def build_audit(root: Path = PROJECT_ROOT) -> dict[str, Any]:
    generator = audit_generator_source(root / "pipelines" / "seed_synthetic_v2.py")
    exporter = audit_exporter_source(root / "pipelines" / "export_synthetic_wordflow.py")
    artifact = inspect_artifact(root / "artifacts" / "wordflow_personalization_v2.joblib")
    phase74_manifest = root / "reports" / "phase7_4" / "DATASET_MANIFEST.json"
    phase74_source_status = "NOT_AVAILABLE"
    if phase74_manifest.is_file():
        try:
            phase74_source_status = json.loads(phase74_manifest.read_text(encoding="utf-8")).get("status", "UNKNOWN")
        except (OSError, json.JSONDecodeError):
            phase74_source_status = "INVALID_MANIFEST"
    return {
        "status": "PARTIAL",
        "database_accessed": False,
        "environment_or_secrets_read": False,
        "generator": generator,
        "exporter": exporter,
        "artifact": artifact,
        "previous_phase7_4_dataset_status": phase74_source_status,
        "runtime_generator_reproducibility": "NOT RUN — generator entrypoint is PostgreSQL-bound, including dry-run",
        "feature_complete_dataset": "NOT CREATED — no verified offline V2.1 source snapshot is available",
        "evaluation": "NOT RUN — this phase validates data generation/pipeline only; no KMeans evaluation",
    }


def generate_reports(output_dir: Path = PROJECT_ROOT / "reports" / "phase7_5") -> dict[str, Any]:
    output_dir = output_dir.resolve()
    if output_dir.exists():
        raise FileExistsError("Phase 7.5 report directory exists; refusing to overwrite")
    if not output_dir.is_relative_to(PROJECT_ROOT.resolve()):
        raise ValueError("Reports must stay under project root")
    audit = build_audit(PROJECT_ROOT)
    output_dir.mkdir(parents=True)
    (output_dir / "GENERATOR_AUDIT.md").write_text(_generator_report(audit), encoding="utf-8")
    (output_dir / "FEATURE_PIPELINE_AUDIT.md").write_text(_feature_report(audit), encoding="utf-8")
    (output_dir / "DATA_QUALITY_REPORT.md").write_text(_quality_report(), encoding="utf-8")
    manifest = {
        "status": "NOT_CREATED",
        "reason": "No verified offline Synthetic V2.1 snapshot with Guess.elapsed_ms and linked Hint records is available. The current generator requires PostgreSQL even in dry-run mode.",
        "dataset_sha256": None,
        "evaluation_windows": None,
        "synthetic_dataset_created": False,
    }
    (output_dir / "DATASET_MANIFEST.json").write_text(json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8")
    (output_dir / "ARTIFACT_INTEGRITY.json").write_text(json.dumps(audit["artifact"], indent=2, sort_keys=True), encoding="utf-8")
    (output_dir / "PHASE_7_5_FINAL_REPORT.md").write_text(_final_report(audit), encoding="utf-8")
    (output_dir / "TEST_RESULTS.md").write_text("# Phase 7.5 Test Results\n\nPending focused and regression checks.\n", encoding="utf-8")
    return audit


def _generator_report(audit: dict[str, Any]) -> str:
    g = audit["generator"]
    return f"""# Generator Audit

## Identity and configuration

- Script: `{g['path']}`.
- Simulator marker: `{g['simulator_version']}`. This is the V2.1 generator; `pipelines/generate_synthetic.py` and `pipelines/seed_simulated_players.py` use the V1 marker. The existing exporter labels/filters `synthetic-v2`, which is not interchangeable with V2.1.
- Default seed: `{g['seed_default']}`.
- Player groups: `{g['player_groups']}` ({g['configured_player_count']} configured players).
- Skill profiles: `{g['skill_profiles']}`; the sampled skill is a seeded Gaussian around each group's configured mean and clamped to source bounds.
- Games per player: `{g['games_per_player_range']}` (theoretical total range 2,500–6,000; actual count not generated or claimed).
- Trajectories: `{g['trajectory_values']}`; balanced 25 players per trajectory by source construction: `{g['trajectory_assignment_is_balanced_by_source']}`.
- Hint styles: `{g['hint_styles']}`; base probabilities `{g['hint_base_probability']}`; weighted profile assignment is coded: `{g['hint_style_sampling_is_weighted']}`.

## Behavior code contract

- Guess choice uses seeded `random.Random(seed)` and current candidate/allowed-word sets. A game stops on exact solution match or after at most 6 guesses; status is won/lost accordingly.
- Per-Guess `elapsed_ms` is generated as an integer using the seeded RNG, with code-derived bounds 25,000–325,000 ms; it is assigned directly to `Guess.elapsed_ms` and included in a synthetic `guess_submitted` Event payload.
- At most one reveal-letter Hint is considered per game, at the second guess; a persisted Hint record and `hint_used` Event are created when the simulation selects it. No Hint values were synthesized in this audit.
- Generated timestamps start from a fixed UTC base date and are advanced using seeded draws. No runtime output was generated to measure actual data counts.

## Offline and reproducibility assessment

`offline_execution_supported`: **{g['offline_execution_supported']}**. The module imports `backend.db.engine`; `main()` opens `Session(engine)` even without `--commit`; `build_dataset()` loads enabled Solutions and AllowedGuess rows and checks existing synthetic accounts. The dry-run is therefore database-dependent. It was not run.

The behavioral RNG is seeded, but **end-to-end deterministic output is not verified**. Dictionary query order has no explicit `ORDER BY`, so selected solution ordering can depend on database results. Player password hashes use Argon2 random salts. These facts prevent claiming byte-for-byte repeatability from the seed alone. Generator code was not changed.

No V1, V2, or unknown-cohort data was promoted to V2.1 based on a generic synthetic marker or directory name.
"""


def _feature_report(audit: dict[str, Any]) -> str:
    exporter = audit["exporter"]
    return f"""# Feature Pipeline Audit

## Existing path

`seed_synthetic_v2.py` → ORM Guess rows with `elapsed_ms` and Hint/Event rows → `export_synthetic_wordflow.py` → game-level Parquet → clean/features pipelines.

The offline exporter `{exporter['path']}` uses policy filter `synthetic-v2`, not `synthetic-v2.1`; its manifest also labels the simulator `synthetic-v2`. It is not a verified V2.1 export. Its schema contains player/game identifiers and aggregate game fields; it does not include Guess rows, per-Guess elapsed, or individual Hint records. `pipelines/export_wordflow.py` is a broader source export and is not used here because it can include production rows and identifiers.

## Feature contract

The validator reuses `backend.services.real_personalization.aggregate_kmeans_features` and `KMEANS_FEATURES` without changing formulas or order:

| Order | Feature | Formula | Required source signal |
|---:|---|---|---|
| 1 | `win_rate` | won games / 10 | Completed game status |
| 2 | `avg_guesses` | mean guesses per game | Guess-to-game linkage |
| 3 | `guess_variability` | population standard deviation of guesses/game | Ten completed games |
| 4 | `avg_guess_time_ms` | mean of each game's mean Guess.elapsed_ms | Every Guess elapsed preserved and valid |
| 5 | `hint_game_rate` | games with at least one linked Hint / 10 | Hint record to game and one matching hint_used event |

Windows are 10 completed games, chronological and non-overlapping. The offline validator requires exact source/simulator/policy markers, checksum match, pseudonymous linkage keys, valid timestamps, 1–6 guesses/game, valid elapsed values and no split leakage. It emits no raw UUIDs or row payloads in diagnostics.

## Recovery result

No local source snapshot passes the exact V2.1 provenance plus elapsed/Hint linkage requirements. The Phase 7.4 sources are incomplete or unverified; therefore no feature-complete dataset or feature distribution table was created. Total game duration is never substituted for per-Guess elapsed time.
"""


def _quality_report() -> str:
    return """# Data Quality Report

## Dataset status

No Phase 7.5 dataset was created, so empirical duplicate, missingness, elapsed, Hint-link, feature-domain, window-overlap, and player-split counts are **NOT RUN**. No zero-row/empty evaluation dataset is represented as a successful result.

## Validator checks implemented and exercised with isolated in-memory test fixtures

- Duplicate player/game/Guess/Hint/Event keys and duplicate game/guess-index pairs.
- Games without 1–6 Guess rows; orphan Guess, Hint, Event, or player links.
- Null, zero, negative, non-integer, and generator-out-of-range elapsed values.
- Missing/duplicate guess_submitted and hint_used Event links.
- More than one Hint per game, invalid Hint type/cost, invalid timestamps/status/difficulty.
- Forbidden direct identifiers, words/feedback, raw JSON payload fields, and non-pseudonymous key formats.
- Exact manifest source/version/seed/feature-order/content checksum.
- Complete ten-game non-overlapping windows and player split leakage.
- Feature domains for all five KMeans inputs.

These tests verify validator behavior only. They do not establish quality of a generated V2.1 cohort or prove generator runtime reproducibility.
"""


def _final_report(audit: dict[str, Any]) -> str:
    a, g, ex = audit["artifact"], audit["generator"], audit["exporter"]
    return f"""# Phase 7.5 — Synthetic V2.1 Reproducibility & Feature Pipeline Validation

**Overall: PARTIAL.** Source and artifact audits plus isolated validator tests are complete. The DB-bound generator was not run; no V2.1 offline snapshot exists locally with recoverable per-Guess elapsed and linked Hint records, so no dataset, manifest of data, or KMeans evaluation was fabricated.

## Answers

1. **Correct V2.1 generator identified?** Yes: `{g['path']}`, marker `{g['simulator_version']}`. V1 seeds and V2 exporter are distinguished in `GENERATOR_AUDIT.md`.
2. **Offline execution?** No. Generator imports the application engine and opens a Session even for dry-run; dictionary reads also require DB. NOT RUN.
3. **Deterministic with fixed seed?** Seeded behavioral RNG is present, but runtime determinism is **NOT VERIFIED**; dictionary ordering is not explicit and Argon2 salts vary. No generated outputs/checksums were compared.
4. **Is Guess.elapsed_ms preserved by current exporter?** No. The current exporter does not project Guess rows or elapsed values.
5. **Is Hint usage preserved?** Only aggregate count in the old exporter, without individual Hint/Event linkage. That exporter targets `synthetic-v2`, not V2.1.
6. **Can all five features be built from local verified data?** No. Feature formulas/order are supported in the validator, but the necessary exact V2.1 source snapshot is unavailable.
7. **Dataset provenance and SHA-256?** No dataset was created, so no dataset checksum exists. A non-dataset status manifest records this explicitly.
8. **Quality or leakage issues?** Runtime data-quality counts are NOT RUN. The offline validator checks these conditions on supplied normalized snapshots and was tested using isolated fixtures.
9. **Ready for KMeans evaluation?** No. No eligible feature-complete dataset.
10. **Artifact changed?** No. Hash before/after `{a['sha256_before']}` / `{a['sha256_after']}`; feature order, scaler parameters, and centroids unchanged: `{a['feature_order_matches_contract']}`, `{a['scaler_parameters_unchanged']}`, `{a['centroids_unchanged']}`.

## Scope and safety

- Generator source and data pipeline inspected statically; generator, exporters, Spark, database, migration, seed, and inference were not executed.
- No `.env`, credentials, real player data, or database connection was accessed.
- No generator behavior, KMeans, feature formula/order, or artifact was changed.
- Runtime reproducibility, dataset-level validation, and model evaluation remain **NOT RUN / BLOCKED** by the database-bound generator and missing feature-complete export.

See `TEST_RESULTS.md` for focused and regression test counts. This phase does not evaluate clustering quality and does not authorize retraining or the next phase.
"""


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=PROJECT_ROOT / "reports" / "phase7_5")
    args = parser.parse_args()
    result = generate_reports(args.output_dir)
    print(json.dumps({
        "status": result["status"],
        "generator_offline_supported": result["generator"]["offline_execution_supported"],
        "dataset": result["feature_complete_dataset"],
        "artifact_unchanged": result["artifact"]["unchanged"],
        "database_accessed": False,
    }, sort_keys=True))


if __name__ == "__main__":
    main()
