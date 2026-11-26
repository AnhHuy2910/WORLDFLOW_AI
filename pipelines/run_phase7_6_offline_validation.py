"""Generate and evaluate a controlled, test-only Synthetic V2.1 cohort offline.

This entrypoint never imports the application database module or opens a
SQLAlchemy Session. It reuses the V2.1 behavior generator, the approved
curated dictionary parser, the Phase 6 feature aggregator, and the existing
KMeans V2 artifact without fitting or modifying it.
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
import os
import shutil
import warnings
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import UUID, uuid5, NAMESPACE_URL

import numpy as np
from sqlalchemy import select

from backend.import_data import dictionary_rows
from backend.models import AllowedGuess, Game, Guess, Hint, Player, Solution, Event, WalletTransaction
from backend.services.real_personalization import KMEANS_FEATURES, aggregate_kmeans_features


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DICTIONARY_PATH = PROJECT_ROOT / "data" / "curated_words.csv"
EXPECTED_DICTIONARY_SHA256 = "0d1e0aae0668bab61529bf61eb7f8a620060f1d00a19b820d60e91720a885985"
ARTIFACT_PATH = PROJECT_ROOT / "artifacts" / "wordflow_personalization_v2.joblib"
EXPECTED_ARTIFACT_SHA256 = "143dd89bb8a82e64ec0e1688ff6c090a7350ec7b84730958478d9dc1330326ef"
FEATURE_ORDER = tuple(KMEANS_FEATURES)
FEATURE_RANGES = {
    "win_rate": (0.0, 1.0),
    "avg_guesses": (1.0, 6.0),
    "guess_variability": (0.0, 2.5),
    "avg_guess_time_ms": (0.0, 86_400_000.0),
    "hint_game_rate": (0.0, 1.0),
}


class OfflineGenerationError(RuntimeError):
    """Raised when an offline safety or integrity gate fails."""


class _ScalarResults:
    def __init__(self, values: list[Any]):
        self._values = values

    def all(self) -> list[Any]:
        return list(self._values)


class OfflineDictionaryAdapter:
    """Read-only in-memory stand-in for only the generator's dictionary SELECTs."""

    def __init__(self, solutions: list[Solution], allowed_words: set[str]):
        self.solutions = solutions
        self.allowed_words = sorted(allowed_words)
        self.read_count = 0

    def scalars(self, statement) -> _ScalarResults:
        self.read_count += 1
        description = statement.column_descriptions[0]
        entity = description.get("entity")
        name = description.get("name")
        if entity is Solution:
            return _ScalarResults(list(self.solutions))
        if entity is AllowedGuess and name == "word":
            return _ScalarResults(self.allowed_words)
        raise OfflineGenerationError("Unexpected query in offline dictionary adapter")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _load_offline_dictionary() -> tuple[OfflineDictionaryAdapter, dict[str, Any]]:
    if not DICTIONARY_PATH.is_file():
        raise OfflineGenerationError("Approved test-only dictionary is missing")
    dictionary_hash = sha256_file(DICTIONARY_PATH)
    if dictionary_hash != EXPECTED_DICTIONARY_SHA256:
        raise OfflineGenerationError("Approved test-only dictionary checksum mismatch")

    allowed, solution_rows, summary = dictionary_rows(DICTIONARY_PATH)
    if summary["allowed"] < 20:
        raise OfflineGenerationError("Dictionary does not meet generator allowed-guess minimum")
    levels = Counter(level for _word, _frequency, level in solution_rows)
    if set(levels) != set(range(1, 6)):
        raise OfflineGenerationError("Dictionary does not cover all five solution levels")

    solutions = [
        Solution(
            id=uuid5(NAMESPACE_URL, f"wordflow-phase7-6-solution:{word}"),
            word=word,
            difficulty=level,
            frequency_score=frequency,
            enabled=True,
        )
        for word, frequency, level in solution_rows
    ]
    return OfflineDictionaryAdapter(solutions, allowed), {
        "path": "data/curated_words.csv",
        "sha256": dictionary_hash,
        "role": "TEST_ONLY",
        "provenance": "Project-curated test dictionary; README identifies it as a small project dictionary retained for testing and early development.",
        "license": "NOT_SPECIFIED",
        "allowed_guess_count": len(allowed),
        "solution_count": len(solution_rows),
        "solutions_by_difficulty": {str(level): levels[level] for level in range(1, 6)},
        "frequency_values_present": summary["rows"] > 0 and any(
            row[1] is not None for row in solution_rows
        ),
        "distribution_limit": "Small test-only dictionary; not representative of the application's full answer/guess dictionary.",
    }


def _import_generator():
    # Importing the generator is safe because its engine import now lives only
    # inside main(), which this offline workflow never calls.
    from pipelines import seed_synthetic_v2 as generator

    if "backend.db" in __import__("sys").modules:
        raise OfflineGenerationError("Database module was loaded during offline import")
    return generator


def _run_generator(generator, adapter, seed: int):
    import contextlib
    import io

    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        records = generator.build_dataset(adapter, seed, check_existing=False)
        generator.validate_dataset(adapter, *records)
    if adapter.read_count != 4:
        raise OfflineGenerationError("Offline generation performed an unexpected dictionary read")
    return records


def _iso(value: Any) -> Any:
    if isinstance(value, (UUID,)):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(key): _iso(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_iso(item) for item in value]
    return value


def _rows_for_export(records, adapter) -> dict[str, list[dict[str, Any]]]:
    players, games, guesses, events, hints, wallet = records
    profiles = {}
    for game in games:
        details = game.decision_json or {}
        profiles.setdefault(str(game.player_id), {
            "skill_group": details.get("initial_skill_group"),
            "skill": details.get("skill"),
            "trajectory": details.get("trajectory"),
            "hint_style": details.get("hint_style"),
        })
    return {
        "players.jsonl": [
            {"id": str(row.id), "source": "synthetic", "simulator_version": "synthetic-v2.1", "profile": profiles.get(str(row.id))}
            for row in players
        ],
        "solutions.jsonl": [
            {"id": str(row.id), "word": row.word, "difficulty": row.difficulty,
             "frequency_score": row.frequency_score, "enabled": bool(row.enabled)}
            for row in adapter.solutions
        ],
        "allowed_guesses.jsonl": [{"word": word} for word in adapter.allowed_words],
        "games.jsonl": [
            {name: _iso(getattr(row, name)) for name in (
                "id", "player_id", "solution_id", "difficulty", "status", "started_at",
                "ended_at", "policy_version", "model_version", "feature_cutoff_at", "request_id", "decision_json"
            )}
            for row in games
        ],
        "guesses.jsonl": [
            {name: _iso(getattr(row, name)) for name in (
                "id", "game_id", "guess_index", "guess_word", "feedback", "elapsed_ms", "request_id", "created_at"
            )}
            for row in guesses
        ],
        "hints.jsonl": [
            {name: _iso(getattr(row, name)) for name in (
                "id", "game_id", "type", "cost", "result_json", "idempotency_key", "created_at"
            )}
            for row in hints
        ],
        "events.jsonl": [
            {name: _iso(getattr(row, name)) for name in (
                "id", "player_id", "game_id", "event_type", "event_at", "payload_json", "source"
            )}
            for row in events
        ],
        "wallet_transactions.jsonl": [
            {name: _iso(getattr(row, name)) for name in (
                "id", "player_id", "game_id", "amount", "reason", "idempotency_key", "created_at"
            )}
            for row in wallet
        ],
    }


def _jsonl_bytes(rows: list[dict[str, Any]]) -> bytes:
    return b"".join(
        (json.dumps(row, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n").encode("utf-8")
        for row in rows
    )


def _feature_snapshot(records, window_size: int = 10):
    players, games, guesses, _events, hints, _wallet = records
    games_by_player: dict[UUID, list[Game]] = defaultdict(list)
    guesses_by_game: dict[UUID, list[Guess]] = defaultdict(list)
    hints_by_game: dict[UUID, list[Hint]] = defaultdict(list)
    for game in games:
        games_by_player[game.player_id].append(game)
    for guess in guesses:
        guesses_by_game[guess.game_id].append(guess)
    for hint in hints:
        hints_by_game[hint.game_id].append(hint)

    rows, lineage = [], []
    for player in players:
        history = sorted(games_by_player[player.id], key=lambda item: (item.started_at, str(item.id)))
        for start in range(0, len(history) - window_size + 1, window_size):
            window = history[start:start + window_size]
            if any(game.status not in {"won", "lost"} or game.ended_at is None for game in window):
                continue
            per_game_times, guess_counts, hint_counts = [], [], []
            for game in window:
                game_guesses = sorted(guesses_by_game[game.id], key=lambda item: item.guess_index)
                if not game_guesses:
                    raise OfflineGenerationError("Completed synthetic game has no guesses")
                elapsed = [float(item.elapsed_ms) for item in game_guesses if item.elapsed_ms is not None]
                if elapsed:
                    per_game_times.append(sum(elapsed) / len(elapsed))
                guess_counts.append(len(game_guesses))
                hint_counts.append(len(hints_by_game.get(game.id, [])))
            values = aggregate_kmeans_features(
                [game.status for game in window], guess_counts, per_game_times, hint_counts,
                [float(game.difficulty) for game in window],
            )
            feature_values = {name: float(values[name]) for name in FEATURE_ORDER}
            if not all(math.isfinite(value) for value in feature_values.values()):
                raise OfflineGenerationError("Feature window contains a non-finite value")
            rows.append(feature_values)
            lineage.append({
                "synthetic_player_id": str(player.id),
                "window_index": start // window_size + 1,
                "game_start_index": start + 1,
                "game_end_index": start + window_size,
                "feature_cutoff_at": max(game.ended_at for game in window).isoformat(),
                "avg_difficulty_auxiliary": float(values["avg_difficulty"]),
                "game_ids": [str(game.id) for game in window],
            })
    return rows, lineage


def _feature_csv(rows: list[dict[str, Any]]) -> bytes:
    import io

    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=list(FEATURE_ORDER), lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({name: format(float(row[name]), ".17g") for name in FEATURE_ORDER})
    return output.getvalue().encode("utf-8")


def _quality_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    result = {}
    for name in FEATURE_ORDER:
        values = np.asarray([row.get(name, np.nan) for row in rows], dtype=float)
        finite = values[np.isfinite(values)]
        low, high = FEATURE_RANGES[name]
        result[name] = {
            "count": int(values.size),
            "missing_count": int(values.size - finite.size),
            "mean": float(np.mean(finite)) if finite.size else None,
            "std_population": float(np.std(finite, ddof=0)) if finite.size else None,
            "min": float(np.min(finite)) if finite.size else None,
            "max": float(np.max(finite)) if finite.size else None,
            "median": float(np.median(finite)) if finite.size else None,
            "percentiles": {str(p): float(np.percentile(finite, p)) for p in (5, 25, 75, 95)} if finite.size else {},
            "zero_count": int(np.count_nonzero(finite == 0.0)),
            "out_of_expected_range_count": int(np.count_nonzero((finite < low) | (finite > high))),
        }
    return {"rows": len(rows), "feature_order": list(FEATURE_ORDER), "features": result}


def _cluster_quality(labels: np.ndarray, scaled: np.ndarray) -> dict[str, Any]:
    from sklearn.metrics import calinski_harabasz_score, davies_bouldin_score, silhouette_score

    unique = np.unique(labels)
    result = {"silhouette_score": None, "davies_bouldin_index": None, "calinski_harabasz_index": None,
              "status": "NOT EVALUATED"}
    if len(unique) >= 2 and len(unique) < len(labels):
        result.update({
            "silhouette_score": float(silhouette_score(scaled, labels)),
            "davies_bouldin_index": float(davies_bouldin_score(scaled, labels)),
            "calinski_harabasz_index": float(calinski_harabasz_score(scaled, labels)),
            "status": "EVALUATED",
        })
    return result


def _subsampling_stability(
    player_ids: list[str],
    labels: np.ndarray,
    *,
    n_clusters: int = 3,
    repeats: int = 100,
    sample_fraction: float = 0.8,
    seed: int = 20261114,
) -> dict[str, Any]:
    """Measure cluster-share variation under player subsampling; never refits."""
    players = list(dict.fromkeys(player_ids))
    if len(players) < 20 or len(labels) != len(player_ids):
        return {"status": "NOT EVALUATED", "reason": "Insufficient aligned player/window rows."}
    player_windows: dict[str, list[int]] = defaultdict(list)
    for index, player_id in enumerate(player_ids):
        player_windows[player_id].append(index)
    full_share = np.bincount(labels, minlength=n_clusters) / len(labels)
    sample_size = max(2, min(len(players), int(round(len(players) * sample_fraction))))
    rng = np.random.default_rng(seed)
    distances = []
    for _ in range(repeats):
        selected = rng.choice(players, size=sample_size, replace=False)
        indices = [index for player_id in selected for index in player_windows[str(player_id)]]
        share = np.bincount(labels[indices], minlength=n_clusters) / len(indices)
        distances.append(float(0.5 * np.abs(share - full_share).sum()))
    return {
        "status": "EVALUATED",
        "method": "100 deterministic 80%-player subsamples; fixed artifact assignments; total variation distance of window cluster proportions versus full cohort; no model refit.",
        "seed": seed,
        "repeats": repeats,
        "sample_fraction": sample_fraction,
        "players": len(players),
        "full_cohort_cluster_share": full_share.tolist(),
        "total_variation_mean": float(np.mean(distances)),
        "total_variation_median": float(np.median(distances)),
        "total_variation_p95": float(np.percentile(distances, 95)),
        "total_variation_max": float(np.max(distances)),
    }


def _evaluate_kmeans(
    rows: list[dict[str, Any]],
    auxiliary: list[dict[str, Any]] | None = None,
    artifact_path: Path = ARTIFACT_PATH,
):
    import pandas as pd
    from backend.services.personalization import PersonalizationService

    artifact_hash = sha256_file(artifact_path)
    if artifact_hash != EXPECTED_ARTIFACT_SHA256:
        raise OfflineGenerationError("KMeans artifact checksum differs from approved reference")
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        service = PersonalizationService(artifact_path=artifact_path)
    if tuple(service.feature_cols) != FEATURE_ORDER:
        raise OfflineGenerationError("KMeans artifact feature order mismatch")
    if int(service.model.n_clusters) != 3 or int(service.scaler.n_features_in_) != 5:
        raise OfflineGenerationError("KMeans artifact dimensions do not match the V2 contract")

    matrix = pd.DataFrame([[row[name] for name in FEATURE_ORDER] for row in rows], columns=FEATURE_ORDER)
    values = matrix.to_numpy(dtype=float)
    if values.ndim != 2 or values.shape[1] != 5 or not np.isfinite(values).all():
        raise OfflineGenerationError("Invalid feature matrix for KMeans evaluation")
    scaled = service.scaler.transform(matrix)
    labels = np.asarray(service.model.predict(scaled), dtype=int)
    distances = np.asarray(service.model.transform(scaled), dtype=float)
    if not np.array_equal(labels, distances.argmin(axis=1)):
        raise OfflineGenerationError("KMeans prediction and nearest centroid disagree")
    auxiliary = auxiliary or [{"avg_difficulty": 3.0} for _ in rows]
    if len(auxiliary) != len(rows):
        raise OfflineGenerationError("Feature auxiliary rows do not align with windows")
    prediction_results = [
        service.predict({**row, "avg_difficulty": item["avg_difficulty_auxiliary"]})
        for row, item in zip(rows, auxiliary, strict=True)
    ]
    if [int(row["cluster"]) for row in prediction_results] != labels.tolist():
        raise OfflineGenerationError("Service inference differs from artifact inference")

    counts = Counter(labels.tolist())
    player_ids = [item.get("synthetic_player_id") for item in auxiliary]
    count_rows = [{
        "cluster": cluster,
        "count": counts.get(cluster, 0),
        "proportion": counts.get(cluster, 0) / len(labels),
        "unique_players": len({player_ids[index] for index, label in enumerate(labels) if label == cluster and player_ids[index] is not None}),
    } for cluster in range(3)]
    nearest = distances.min(axis=1)
    ordered = np.sort(distances, axis=1)
    margins = ordered[:, 1] - ordered[:, 0]
    centers = np.asarray(service.model.cluster_centers_)
    per_row_contrib = (scaled - centers[labels]) ** 2
    contrib_mean = np.mean(per_row_contrib, axis=0)
    contrib_total = float(contrib_mean.sum())
    contribution_rows = {
        name: {"mean_squared_distance_contribution": float(contrib_mean[index]),
              "proportion": float(contrib_mean[index] / contrib_total) if contrib_total else 0.0}
        for index, name in enumerate(FEATURE_ORDER)
    }
    profiles = []
    for cluster in range(3):
        selected = values[labels == cluster]
        profiles.append({"cluster": cluster, "count": int(len(selected)),
                         "unique_players": count_rows[cluster]["unique_players"], **(
            {name: float(selected[:, index].mean()) for index, name in enumerate(FEATURE_ORDER)} if len(selected) else {}
        )})
    metrics = {
        "model_version": service.version,
        "feature_order": list(FEATURE_ORDER),
        "feature_count": 5,
        "evaluation_windows": int(len(rows)),
        "synthetic_players": None,
        "cluster_distribution": count_rows,
        "clusters_used": int(len(counts)),
        "nearest_centroid_distance": {"mean": float(nearest.mean()), "median": float(np.median(nearest)), "p95": float(np.percentile(nearest, 95)), "max": float(nearest.max())},
        "second_nearest_centroid_distance": {"mean": float(ordered[:, 1].mean()), "median": float(np.median(ordered[:, 1]))},
        "distance_margin": {"mean": float(margins.mean()), "median": float(np.median(margins)), "p95": float(np.percentile(margins, 95))},
        "feature_distance_contribution": contribution_rows,
        "cluster_quality": _cluster_quality(labels, scaled),
        "subsampling_stability": _subsampling_stability(
            [str(item.get("synthetic_player_id", "")) for item in auxiliary],
            labels,
        ),
        "warnings": [str(item.message) for item in caught],
    }
    return metrics, count_rows, profiles, labels.tolist(), artifact_hash


def _quality_counts(records, adapter) -> dict[str, Any]:
    players, games, guesses, events, hints, wallet = records
    player_ids = {row.id for row in players}
    game_ids = {row.id for row in games}
    solution_ids = {row.id for row in adapter.solutions}
    guess_ids = {row.id for row in guesses}
    guesses_by_game: dict[UUID, set[str]] = defaultdict(set)
    for guess in guesses:
        guesses_by_game[guess.game_id].add(str(guess.id))
    hint_counts = Counter(hint.game_id for hint in hints)
    unmatched_guess_events = sum(
        event.event_type == "guess_submitted"
        and str((event.payload_json or {}).get("guess_id"))
        not in guesses_by_game.get(event.game_id, set())
        for event in events
    )
    return {
        "duplicate_ids": {
            name: len(rows) - len({row.id for row in rows})
            for name, rows in (("players", players), ("games", games), ("guesses", guesses), ("events", events), ("hints", hints), ("wallet_transactions", wallet))
        },
        "broken_links": {
            "games_player": sum(row.player_id not in player_ids for row in games),
            "games_solution": sum(row.solution_id not in solution_ids for row in games),
            "guesses_game": sum(row.game_id not in game_ids for row in guesses),
            "hints_game": sum(row.game_id not in game_ids for row in hints),
            "events_player": sum(row.player_id not in player_ids for row in events),
            "events_game": sum(row.game_id is not None and row.game_id not in game_ids for row in events),
            "wallet_player": sum(row.player_id not in player_ids for row in wallet),
            "wallet_game": sum(row.game_id not in game_ids for row in wallet),
        },
        "guess_elapsed_ms": {
            "null": sum(row.elapsed_ms is None for row in guesses),
            "negative": sum(row.elapsed_ms is not None and row.elapsed_ms < 0 for row in guesses),
            "zero": sum(row.elapsed_ms == 0 for row in guesses),
        },
        "games_without_guesses": sum(game.id not in guesses_by_game for game in games),
        "games_with_multiple_hints": sum(count > 1 for count in hint_counts.values()),
        "unmatched_guess_events": unmatched_guess_events,
        "all_guess_ids_present": len(guess_ids) == len(guesses),
    }


def _semantic_hashes(rows_by_file: dict[str, list[dict[str, Any]]]) -> dict[str, str]:
    return {name: hashlib.sha256(_jsonl_bytes(rows)).hexdigest() for name, rows in sorted(rows_by_file.items())}


def _write_run(directory: Path, rows_by_file: dict[str, list[dict[str, Any]]], features: list[dict[str, Any]], lineage: list[dict[str, Any]]):
    directory.mkdir(parents=True, exist_ok=False)
    for name, rows in rows_by_file.items():
        (directory / name).write_bytes(_jsonl_bytes(rows))
    (directory / "feature_snapshot.csv").write_bytes(_feature_csv(features))
    (directory / "feature_lineage.jsonl").write_bytes(_jsonl_bytes(lineage))


def _safe_write_json(path: Path, payload: Any):
    path.write_text(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")


def _is_within(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def run_phase7_6(
    data_dir: Path | None = None,
    report_dir: Path | None = None,
    *,
    test_root: Path | None = None,
) -> dict[str, Any]:
    data_dir = Path(data_dir) if data_dir else PROJECT_ROOT / "data" / "phase7_6"
    report_dir = Path(report_dir) if report_dir else PROJECT_ROOT / "reports" / "phase7_6"
    if test_root is None:
        if not _is_within(data_dir, PROJECT_ROOT / "data") or not _is_within(report_dir, PROJECT_ROOT / "reports"):
            raise OfflineGenerationError("Outputs must remain in the dedicated project data/reports directories")
    elif (
        not _is_within(data_dir, Path(test_root))
        or not _is_within(report_dir, Path(test_root))
        or data_dir == Path(test_root)
        or report_dir == Path(test_root)
    ):
        raise OfflineGenerationError("Test outputs must remain below the isolated test temporary directory")
    if data_dir.exists() or report_dir.exists():
        raise FileExistsError("Phase 7.6 output path already exists; refusing to overwrite")

    before_artifact_hash = sha256_file(ARTIFACT_PATH)
    if before_artifact_hash != EXPECTED_ARTIFACT_SHA256:
        raise OfflineGenerationError("KMeans artifact checksum differs from approved reference")
    dictionary_adapter, dictionary_manifest = _load_offline_dictionary()
    generator = _import_generator()
    seed = int(generator.SEED)
    if seed != 20261114:
        raise OfflineGenerationError("Generator seed differs from the approved Phase 7.6 seed")

    records_a = _run_generator(generator, dictionary_adapter, seed)
    rows_a = _rows_for_export(records_a, dictionary_adapter)
    feature_rows_a, lineage_a = _feature_snapshot(records_a)
    quality_a = _quality_counts(records_a, dictionary_adapter)
    if any(quality_a["duplicate_ids"].values()) or any(quality_a["broken_links"].values()):
        raise OfflineGenerationError("Generated synthetic records failed integrity checks")

    # Recreate the adapter so the second run has the same read-only dictionary.
    adapter_b, _ = _load_offline_dictionary()
    records_b = _run_generator(generator, adapter_b, seed)
    rows_b = _rows_for_export(records_b, adapter_b)
    feature_rows_b, lineage_b = _feature_snapshot(records_b)
    semantic_a = _semantic_hashes(rows_a)
    semantic_b = _semantic_hashes(rows_b)
    features_hash_a = hashlib.sha256(_feature_csv(feature_rows_a)).hexdigest()
    features_hash_b = hashlib.sha256(_feature_csv(feature_rows_b)).hexdigest()
    lineage_hash_a = hashlib.sha256(_jsonl_bytes(lineage_a)).hexdigest()
    lineage_hash_b = hashlib.sha256(_jsonl_bytes(lineage_b)).hexdigest()
    reproducible = semantic_a == semantic_b and features_hash_a == features_hash_b and lineage_hash_a == lineage_hash_b
    if not reproducible:
        raise OfflineGenerationError("Fixed-seed semantic reproducibility check failed")

    if tuple(dictionary_adapter.allowed_words) != tuple(sorted(dictionary_adapter.allowed_words)):
        raise OfflineGenerationError("Allowed-guess dictionary order is not canonical")
    if tuple(generator.SIMULATOR_VERSION for _ in (0,)) != ("synthetic-v2.1",):
        raise OfflineGenerationError("Generator version is not synthetic-v2.1")

    feature_quality = _quality_summary(feature_rows_a)
    artifact_components_before = _artifact_component_hashes(ARTIFACT_PATH)
    kmeans_metrics, cluster_rows, cluster_profiles, labels, evaluated_artifact_hash = _evaluate_kmeans(
        feature_rows_a, lineage_a
    )
    artifact_components_after = _artifact_component_hashes(ARTIFACT_PATH)
    kmeans_metrics["synthetic_players"] = len(records_a[0])
    kmeans_metrics["phase7_1_comparison"] = {
        "phase7_1_windows": 500,
        "phase7_1_cluster_0_proportion": 1.0,
        "current_cluster_0_proportion": next(row["proportion"] for row in cluster_rows if row["cluster"] == 0),
        "current_clusters_used": sum(row["count"] > 0 for row in cluster_rows),
        "phase7_1_avg_guess_time_ms_mean": 0.0,
        "current_avg_guess_time_ms_mean": feature_quality["features"]["avg_guess_time_ms"]["mean"],
        "phase7_1_hint_game_rate_mean": 0.0,
        "current_hint_game_rate_mean": feature_quality["features"]["hint_game_rate"]["mean"],
        "training_lineage_status": "UNVERIFIED; this is controlled test-only dictionary data and does not establish training-distribution shift.",
    }

    import io
    import tempfile as tempfile_module

    staging_root = Path(tempfile_module.mkdtemp(prefix="phase7_6_staging_", dir=PROJECT_ROOT))
    stage_data, stage_reports = staging_root / "data" / "phase7_6", staging_root / "reports" / "phase7_6"
    try:
        stage_data.mkdir(parents=True)
        _write_run(stage_data / "run_1", rows_a, feature_rows_a, lineage_a)
        _write_run(stage_data / "run_2", rows_b, feature_rows_b, lineage_b)
        stage_reports.mkdir(parents=True)
        (stage_reports / "feature_snapshot.csv").write_bytes(_feature_csv(feature_rows_a))
        (stage_reports / "cluster_distribution.csv").write_bytes(_csv_bytes(cluster_rows, ["cluster", "count", "proportion", "unique_players"]))
        profile_columns = ["cluster", "count", "unique_players", *FEATURE_ORDER]
        (stage_reports / "cluster_profiles.csv").write_bytes(_csv_bytes(cluster_profiles, profile_columns))
        chart_files = _write_charts(stage_reports, records_a, feature_rows_a, cluster_rows, kmeans_metrics)

        counts = {"players": len(records_a[0]), "games": len(records_a[1]), "guesses": len(records_a[2]),
                  "events": len(records_a[3]), "hints": len(records_a[4]), "wallet_transactions": len(records_a[5]),
                  "feature_windows": len(feature_rows_a)}
        file_hashes = {str(path.relative_to(stage_data)).replace("\\", "/"): sha256_file(path)
                       for path in sorted(stage_data.rglob("*")) if path.is_file()}
        manifest = {
            "dataset_version": "phase7.6-controlled-synthetic-v2.1-test-only",
            "generator_version": generator.SIMULATOR_VERSION,
            "seed": seed,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "dictionary": dictionary_manifest,
            "counts": counts,
            "feature_order": list(FEATURE_ORDER),
            "feature_formula_version": "Phase 6 aggregate_kmeans_features; window_size=10; non_overlapping; population_std",
            "source_files": {
                "generator": {"path": "pipelines/seed_synthetic_v2.py", "sha256": sha256_file(PROJECT_ROOT / "pipelines" / "seed_synthetic_v2.py")},
                "offline_runner": {"path": "pipelines/run_phase7_6_offline_validation.py", "sha256": sha256_file(Path(__file__))},
                "dictionary_parser": {"path": "backend/import_data.py::dictionary_rows", "sha256": sha256_file(PROJECT_ROOT / "backend" / "import_data.py")},
                "feature_aggregator": {"path": "backend/services/real_personalization.py::aggregate_kmeans_features", "sha256": sha256_file(PROJECT_ROOT / "backend" / "services" / "real_personalization.py")},
            },
            "sha256": file_hashes,
            "report_charts": chart_files,
            "reproducibility": {"status": "PASS", "semantic_entity_hashes_run_1": semantic_a,
                                "semantic_entity_hashes_run_2": semantic_b, "feature_matrix_sha256_run_1": features_hash_a,
                                "feature_matrix_sha256_run_2": features_hash_b, "password_hashes_excluded": True,
                                "non_behavioral_player_created_at_not_exported": True},
            "quality": {"status": "PASS", "generator_integrity_validator": "PASS", "offline_link_checks": quality_a},
            "limitations": ["Test-only dictionary; not representative of the application's full dictionary.",
                            "Synthetic results are not evidence of human behavior or real-player model performance.",
                            "KMeans training lineage remains unverified."],
        }
        _safe_write_json(stage_reports / "dataset_manifest.json", manifest)
        _safe_write_json(stage_reports / "data_quality_report.json", quality_a)
        _safe_write_json(stage_reports / "feature_quality_report.json", feature_quality)
        _safe_write_json(stage_reports / "reproducibility_report.json", {
            "status": "PASS", "seed": seed, "semantic_entity_hashes_equal": semantic_a == semantic_b,
            "feature_matrix_hashes_equal": features_hash_a == features_hash_b,
            "lineage_hashes_equal": lineage_hash_a == lineage_hash_b,
            "run_1_entity_hashes": semantic_a, "run_2_entity_hashes": semantic_b,
            "feature_matrix_sha256": features_hash_a, "lineage_sha256": lineage_hash_a,
            "excluded_non_deterministic_fields": ["Player.password_hash (Argon2 random salt)", "Player.created_at (ORM default at persistence)"],
        })
        _safe_write_json(stage_reports / "kmeans_metrics.json", kmeans_metrics)
        _safe_write_json(stage_reports / "artifact_integrity.json", {
            "expected_sha256": EXPECTED_ARTIFACT_SHA256, "before_sha256": before_artifact_hash,
            "after_inference_sha256": sha256_file(ARTIFACT_PATH), "post_run_sha256": sha256_file(ARTIFACT_PATH),
            "artifact_unchanged": sha256_file(ARTIFACT_PATH) == before_artifact_hash,
            "components_before": artifact_components_before,
            "components_after": artifact_components_after,
            "scaler_and_centroids_unchanged": artifact_components_before == artifact_components_after,
            "feature_order": list(FEATURE_ORDER), "scaler_n_features_in": int(5),
            "cluster_centers_shape": list(np.asarray(_evaluate_model_centers_for_integrity(ARTIFACT_PATH)).shape),
            "training_or_refit_performed": False,
        })
        _safe_write_text(stage_reports / "GENERATION_REPORT.md", _generation_markdown(counts, records_a, generator))
        _safe_write_text(stage_reports / "REPRODUCIBILITY_REPORT.md", _repro_markdown(semantic_a, features_hash_a, lineage_hash_a))
        _safe_write_text(stage_reports / "FEATURE_QUALITY_REPORT.md", _feature_markdown(feature_quality))
        _safe_write_text(stage_reports / "KMEANS_EVALUATION_REPORT.md", _kmeans_markdown(kmeans_metrics))
        _safe_write_text(stage_reports / "PHASE_7_6_FINAL_REPORT.md", _final_markdown(counts, kmeans_metrics, before_artifact_hash))

        data_dir.parent.mkdir(parents=True, exist_ok=True)
        report_dir.parent.mkdir(parents=True, exist_ok=True)
        if data_dir.exists() or report_dir.exists():
            raise FileExistsError("Phase 7.6 output path appeared during execution; refusing to overwrite")
        os.replace(stage_data, data_dir)
        try:
            os.replace(stage_reports, report_dir)
        except Exception:
            shutil.rmtree(data_dir)
            raise
    finally:
        shutil.rmtree(staging_root, ignore_errors=True)

    return {"counts": counts, "reproducibility": reproducible, "kmeans": kmeans_metrics,
            "artifact_sha256_before": before_artifact_hash, "artifact_sha256_after": sha256_file(ARTIFACT_PATH)}


def _csv_bytes(rows, columns):
    import io
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=columns, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue().encode("utf-8")


def _safe_write_text(path: Path, content: str):
    path.write_text(content, encoding="utf-8", newline="\n")


def _write_charts(report_dir: Path, records, feature_rows, cluster_rows, metrics) -> list[str]:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    players, games, guesses, _events, hints, _wallet = records
    figure_dir = report_dir / "figures"
    figure_dir.mkdir(exist_ok=True)
    files = []

    player_first_games = {}
    games_per_player = Counter()
    for game in games:
        games_per_player[game.player_id] += 1
        player_first_games.setdefault(game.player_id, game)
    outcomes = Counter(game.status for game in games)
    difficulties = Counter(game.difficulty for game in games)
    profiles = Counter((game.decision_json or {}).get("initial_skill_group") for game in player_first_games.values())
    hinted_game_ids = {hint.game_id for hint in hints}
    hint_usage = Counter({"with_hint": len(hinted_game_ids), "without_hint": len(games) - len(hinted_game_ids)})
    elapsed = [guess.elapsed_ms for guess in guesses if guess.elapsed_ms is not None]

    fig, axes = plt.subplots(2, 3, figsize=(13, 8))
    for ax, series, title, xlabel in (
        (axes[0, 0], outcomes, "Game outcomes", "status"),
        (axes[0, 1], difficulties, "Difficulty distribution", "level"),
        (axes[0, 2], profiles, "Player profile distribution", "profile"),
    ):
        labels = [str(key) for key in series]
        ax.bar(labels, [series[key] for key in series])
        ax.set_title(title)
        ax.set_xlabel(xlabel)
        ax.set_ylabel("count")
    axes[1, 0].hist(list(games_per_player.values()), bins=12, edgecolor="black")
    axes[1, 0].set_title("Games per player")
    axes[1, 0].set_xlabel("games")
    axes[1, 0].set_ylabel("players")
    axes[1, 1].bar(list(hint_usage.keys()), list(hint_usage.values()))
    axes[1, 1].set_title("Games with/without Hint")
    axes[1, 1].set_ylabel("games")
    axes[1, 2].hist(elapsed, bins=20, edgecolor="black")
    axes[1, 2].set_title("Guess elapsed time")
    axes[1, 2].set_xlabel("milliseconds")
    axes[1, 2].set_ylabel("guesses")
    fig.suptitle("Controlled Synthetic V2.1 test cohort")
    fig.tight_layout()
    path = figure_dir / "synthetic_behavior_distributions.png"
    fig.savefig(path, dpi=150)
    plt.close(fig)
    files.append("figures/synthetic_behavior_distributions.png")

    fig, axes = plt.subplots(1, 5, figsize=(17, 3.6))
    for index, name in enumerate(FEATURE_ORDER):
        values = [row[name] for row in feature_rows]
        axes[index].hist(values, bins=16, edgecolor="black")
        axes[index].set_title(name)
        axes[index].tick_params(axis="x", labelrotation=35)
    fig.suptitle("Phase 6 five-feature window distributions")
    fig.tight_layout()
    path = figure_dir / "feature_distributions.png"
    fig.savefig(path, dpi=150)
    plt.close(fig)
    files.append("figures/feature_distributions.png")

    distances = metrics["nearest_centroid_distance"]
    margins = metrics["distance_margin"]
    fig, axes = plt.subplots(1, 3, figsize=(12, 3.8))
    axes[0].bar([str(row["cluster"]) for row in cluster_rows], [row["count"] for row in cluster_rows])
    axes[0].set_title("Predicted cluster counts")
    axes[1].bar(["mean", "median", "p95", "max"], [distances[key] for key in ("mean", "median", "p95", "max")])
    axes[1].set_title("Nearest centroid distance")
    axes[2].bar(["mean", "median", "p95"], [margins[key] for key in ("mean", "median", "p95")])
    axes[2].set_title("Distance margin")
    fig.tight_layout()
    path = figure_dir / "kmeans_cluster_diagnostics.png"
    fig.savefig(path, dpi=150)
    plt.close(fig)
    files.append("figures/kmeans_cluster_diagnostics.png")
    return files


def _evaluate_model_centers_for_integrity(artifact_path):
    import joblib
    artifact = joblib.load(artifact_path)
    return np.asarray(artifact["model"].cluster_centers_)


def _artifact_component_hashes(artifact_path):
    import joblib
    artifact = joblib.load(artifact_path)
    arrays = {
        "scaler_mean": np.asarray(artifact["scaler"].mean_),
        "scaler_scale": np.asarray(artifact["scaler"].scale_),
        "centroids": np.asarray(artifact["model"].cluster_centers_),
    }
    return {
        name: hashlib.sha256(np.ascontiguousarray(value).tobytes()).hexdigest()
        for name, value in arrays.items()
    }


def _generation_markdown(counts, records, generator):
    games = records[1]
    guesses = records[2]
    players = records[0]
    hints = records[4]
    player_first_games = {}
    games_per_player = Counter()
    for game in games:
        games_per_player[game.player_id] += 1
        player_first_games.setdefault(game.player_id, game)
    hinted_game_count = len({hint.game_id for hint in hints})
    elapsed = [guess.elapsed_ms for guess in guesses if guess.elapsed_ms is not None]
    profiles = Counter((game.decision_json or {}).get("initial_skill_group") for game in player_first_games.values())
    trajectories = Counter((game.decision_json or {}).get("trajectory") for game in player_first_games.values())
    hint_styles = Counter((game.decision_json or {}).get("hint_style") for game in player_first_games.values())
    return ("# Phase 7.6 — Generation report\n\n"
            "Controlled test-only synthetic cohort using `data/curated_words.csv`; not representative of the production dictionary or human play.\n\n"
            f"- Generator: `{generator.SIMULATOR_VERSION}`; seed `{generator.SEED}`.\n"
            f"- Players: {counts['players']}; games: {counts['games']}; guesses: {counts['guesses']}; hints: {counts['hints']}; events: {counts['events']}; wallet transactions: {counts['wallet_transactions']}.\n"
            f"- Game statuses: `{dict(Counter(game.status for game in games))}`.\n"
            f"- Difficulties: `{dict(sorted(Counter(game.difficulty for game in games).items()))}`.\n"
            f"- Player profile groups: `{dict(sorted(profiles.items()))}`; trajectories: `{dict(sorted(trajectories.items()))}`; Hint styles: `{dict(sorted(hint_styles.items()))}`.\n"
            f"- Games/player: min {min(games_per_player.values())}, median {float(np.median(list(games_per_player.values()))):g}, max {max(games_per_player.values())}.\n"
            f"- Guess elapsed_ms: {len(elapsed)} non-null, min {min(elapsed)}, mean {float(np.mean(elapsed)):.2f}, median {float(np.median(elapsed)):.2f}, p95 {float(np.percentile(elapsed, 95)):.2f}, max {max(elapsed)}.\n"
            f"- Hint usage: {counts['hints']} records across {hinted_game_count} games ({hinted_game_count / len(games):.2%}); one-hint/game integrity passed.\n"
            f"- Player records exported without username/password hash: {len(players)}.\n")


def _repro_markdown(entity_hashes, feature_hash, lineage_hash):
    return ("# Phase 7.6 — Reproducibility report\n\n"
            "Two independent executions used seed `20261114` and the same checksum-verified dictionary. Semantic record hashes exclude password hashes and non-behavioral ORM creation timestamps.\n\n"
            f"- Semantic entity hashes equal: **yes**.\n- Feature matrix SHA-256 (both runs): `{feature_hash}`.\n"
            f"- Feature lineage SHA-256 (both runs): `{lineage_hash}`.\n- Entity hashes: `{json.dumps(entity_hashes, sort_keys=True)}`.\n")


def _feature_markdown(summary):
    return "# Phase 7.6 — Feature quality report\n\n" + json.dumps(summary, indent=2, sort_keys=True) + "\n"


def _kmeans_markdown(metrics):
    return ("# Phase 7.6 — KMeans V2 evaluation\n\n"
            "Inference used the existing artifact and its existing scaler; no fit/refit was performed. The cohort is controlled test-only synthetic data.\n\n"
            + json.dumps(metrics, indent=2, sort_keys=True) + "\n")


def _final_markdown(counts, metrics, artifact_hash):
    clusters = metrics["clusters_used"]
    comparison = metrics["phase7_1_comparison"]
    quality = metrics["cluster_quality"]
    decision = "INCONCLUSIVE"
    return ("# Phase 7.6 — Final report\n\n"
            "## Scope and evidence\n\n"
            "This is a controlled test-only synthetic cohort generated from the approved `data/curated_words.csv`; it does not represent the production dictionary or observed players. No database, `.env`, real-player data, or consent data was used. Journey/gameplay logic, KMeans model, scaler, and centroids were not changed.\n\n"
            f"- Offline generation: PASS; {counts['players']} players, {counts['games']} games, {counts['guesses']} guesses, {counts['hints']} hints.\n"
            "- Two-run semantic reproducibility: PASS (see reproducibility report).\n"
            "- Guess elapsed time and Hint rows: preserved from generator records.\n"
            f"- Five-feature snapshot and Phase 6 aggregation: PASS; {counts['feature_windows']} windows, order `{', '.join(FEATURE_ORDER)}`.\n"
            f"- KMeans inference: completed; {clusters}/3 clusters used. This alone does not establish clustering quality.\n"
            f"- Phase 7.1 comparison: Cluster 0 moved from 100% to {comparison['current_cluster_0_proportion']:.1%}; recovered mean elapsed time is {comparison['current_avg_guess_time_ms_mean']:.0f} ms (Phase 7.1: 0), and Hint game rate is {comparison['current_hint_game_rate_mean']:.1%} (Phase 7.1: 0).\n"
            f"- Cluster quality diagnostics: status {quality['status']}; silhouette {quality['silhouette_score']}, Davies–Bouldin {quality['davies_bouldin_index']}, Calinski–Harabasz {quality['calinski_harabasz_index']}. These synthetic-only metrics do not establish real-player utility.\n"
            f"- Artifact SHA-256 before and after: `{artifact_hash}`.\n"
            f"- Decision: **{decision}**. Training lineage remains unverified; this test-only dictionary is small and not representative. Cluster utilization improved on this controlled input, but there is not enough evidence to recommend retaining or retraining the model.\n\n"
            "See `data_quality_report.json`, `feature_quality_report.json`, `kmeans_metrics.json`, and `artifact_integrity.json` for detailed evidence.\n")


def main():
    result = run_phase7_6()
    print("Phase 7.6 offline validation completed.")
    print(json.dumps({"counts": result["counts"], "reproducibility": result["reproducibility"],
                      "clusters_used": result["kmeans"]["clusters_used"],
                      "artifact_unchanged": result["artifact_sha256_before"] == result["artifact_sha256_after"]}, sort_keys=True))


if __name__ == "__main__":
    main()
