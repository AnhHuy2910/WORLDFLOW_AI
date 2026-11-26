"""Offline, read-only evaluation of a Phase 6-approved real-player export.

The evaluator never connects to a database. The input must be an anonymized
export produced by a trusted Phase 6 read-only extraction process; consent
history resolution remains the responsibility of the Phase 6 service.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from statistics import mean, pstdev
from typing import Any

from backend.services.personalization import PersonalizationService
from backend.services.real_personalization import (
    KMEANS_FEATURES,
    WINDOW_SIZE,
    aggregate_kmeans_features,
)

SCHEMA_VERSION = "wordflow-phase7-real-export-v1"
SUPPORTED_POLICIES = frozenset({"journey-v1", "kmeans-personalization-v2"})
REQUIRED_MANIFEST = {
    "schema_version",
    "source_namespace",
    "dataset_type",
    "purpose",
    "processing_cutoff",
    "product_consent_policy_version",
    "phase6_eligibility_version",
}
PLAYER_FIELDS = {
    "player_key",
    "source_namespace",
    "is_guest",
    "experiment_group",
    "consent_purpose",
    "consent_coverage_status",
    "consent_history_complete_from",
    "consent_latest_status",
    "consent_latest_origin",
    "consent_policy_version",
    "consent_grant_effective_at",
    "consent_grant_recorded_at",
    "consent_is_current_at_cutoff",
}
GAME_FIELDS = {
    "player_key",
    "game_key",
    "data_provenance",
    "simulator_version",
    "mode",
    "policy_version",
    "status",
    "difficulty",
    "started_at",
    "ended_at",
    "guess_count",
    "avg_guess_time_ms",
    "hint_count",
}
FORBIDDEN_FIELDS = frozenset(
    {
        "username",
        "password",
        "password_hash",
        "email",
        "player_id",
        "game_id",
        "solution_id",
        "solution_word",
        "guess_word",
        "feedback",
        "token",
        "database_url",
    }
)
_FORBIDDEN_NORMALIZED = frozenset(
    "".join(character for character in name.casefold() if character.isalnum())
    for name in FORBIDDEN_FIELDS
)
_PSEUDONYM = re.compile(r"^[0-9a-f]{64}$")


class ExportValidationError(ValueError):
    """Raised when an export is incomplete, identifiable, or not Phase 6 gated."""


def _parse_time(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed


def _read_csv(path: Path, required: set[str]) -> list[dict[str, str]]:
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            fields = set(reader.fieldnames or ())
            if any(
                "".join(character for character in name.casefold() if character.isalnum())
                in _FORBIDDEN_NORMALIZED
                for name in fields
            ):
                raise ExportValidationError(
                    f"{path.name} contains a forbidden identifier or sensitive field"
                )
            if fields != required:
                raise ExportValidationError(
                    f"{path.name} contains missing or unsupported fields"
                )
            missing = required - fields
            if missing:
                raise ExportValidationError(
                    f"{path.name} is missing required fields: {sorted(missing)}"
                )
            rows = list(reader)
            if any(None in row or any(value is None for value in row.values()) for row in rows):
                raise ExportValidationError(f"{path.name} contains a malformed CSV row")
            return rows
    except OSError as exc:
        raise ExportValidationError(f"Unable to read {path.name}") from exc


def load_phase6_export(export_dir: Path) -> tuple[dict[str, Any], list[dict[str, str]], list[dict[str, str]]]:
    """Load and validate only the documented de-identified Phase 6 export."""
    try:
        manifest = json.loads((export_dir / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ExportValidationError("A readable manifest.json is required") from exc
    if not isinstance(manifest, dict) or set(manifest) != REQUIRED_MANIFEST:
        raise ExportValidationError("manifest.json is missing required metadata")
    if (
        manifest["schema_version"] != SCHEMA_VERSION
        or manifest["source_namespace"] != "production"
        or manifest["dataset_type"] != "real"
        or manifest["purpose"] != "product_personalization"
        or manifest["phase6_eligibility_version"] != "phase6-real-v1"
    ):
        raise ExportValidationError("Export is not a Phase 6 real-player Product Personalization export")
    if not isinstance(manifest["product_consent_policy_version"], str) or not manifest[
        "product_consent_policy_version"
    ].strip():
        raise ExportValidationError("Manifest must name the expected Product Personalization policy")
    if _parse_time(manifest["processing_cutoff"]) is None:
        raise ExportValidationError("processing_cutoff must be timezone-aware")

    players = _read_csv(export_dir / "players.csv", PLAYER_FIELDS)
    games = _read_csv(export_dir / "games.csv", GAME_FIELDS)
    player_keys = [row["player_key"] for row in players]
    if any(not _PSEUDONYM.fullmatch(key) for key in player_keys) or len(set(player_keys)) != len(player_keys):
        raise ExportValidationError("player_key values must be unique HMAC-SHA256 pseudonyms")
    game_keys = [row["game_key"] for row in games]
    if any(not _PSEUDONYM.fullmatch(key) for key in game_keys) or len(set(game_keys)) != len(game_keys):
        raise ExportValidationError("game_key values must be unique HMAC-SHA256 pseudonyms")
    if any(row["player_key"] not in set(player_keys) for row in games):
        raise ExportValidationError("games.csv contains a player_key absent from players.csv")
    return manifest, players, games


def _player_provenance_reason(row: dict[str, str]) -> str | None:
    if row["source_namespace"] != "production":
        return "non_production_namespace"
    if row["is_guest"].casefold() not in {"false", "0"}:
        return "guest_or_invalid_player"
    if row["experiment_group"].strip():
        return "experiment_group"
    return None


def _player_consent_reason(
    row: dict[str, str], expected_policy: str, cutoff: datetime
) -> str | None:
    if row["consent_purpose"] != "product_personalization":
        return "not_product_personalization_consent"
    if row["consent_coverage_status"] != "complete":
        return "consent_history_incomplete"
    if row["consent_latest_status"] != "granted" or row[
        "consent_is_current_at_cutoff"
    ].casefold() not in {"true", "1"}:
        return "no_current_product_grant"
    if row["consent_latest_origin"] != "user_action":
        return "consent_not_user_action"
    if row["consent_policy_version"] != expected_policy:
        return "consent_policy_mismatch"

    complete_from = _parse_time(row["consent_history_complete_from"])
    grant_effective = _parse_time(row["consent_grant_effective_at"])
    grant_recorded = _parse_time(row["consent_grant_recorded_at"])
    if (
        complete_from is None
        or grant_effective is None
        or grant_recorded is None
        or complete_from > cutoff
        or grant_effective > cutoff
        or grant_recorded > cutoff
    ):
        return "invalid_consent_timestamps"
    if grant_effective < complete_from:
        return "grant_before_complete_history"
    return None


def _player_exclusion_reason(
    row: dict[str, str], expected_policy: str, cutoff: datetime
) -> str | None:
    return _player_provenance_reason(row) or _player_consent_reason(
        row, expected_policy, cutoff
    )


def _game_exclusion_reason(
    row: dict[str, str], player: dict[str, str], cutoff: datetime
) -> str | None:
    if row["data_provenance"] == "synthetic" or row["simulator_version"].strip().startswith("synthetic"):
        return "synthetic_excluded"
    if row["data_provenance"] == "browser_test" or row["mode"] == "browser_test":
        return "browser_test_excluded"
    if row["data_provenance"] != "real" or player["source_namespace"] != "production":
        return "unknown_or_nonproduction_provenance"
    if player["is_guest"].casefold() not in {"false", "0"} or player["experiment_group"].strip():
        return "guest_or_experiment_player"
    if row["simulator_version"].strip():
        return "real_provenance_conflicts_with_simulator_marker"
    if row["mode"] != "journey" or row["policy_version"] not in SUPPORTED_POLICIES:
        return "unsupported_game_mode_or_policy"

    started = _parse_time(row["started_at"])
    grant = _parse_time(player["consent_grant_effective_at"])
    if started is None or grant is None:
        return "missing_or_invalid_game_time"
    if started <= grant:
        return "game_not_after_current_grant"
    if started >= cutoff:
        return "game_started_after_cutoff"
    if row["status"] not in {"won", "lost", "abandoned"}:
        return "not_completed"
    ended = _parse_time(row["ended_at"])
    if ended is None:
        return "missing_or_invalid_game_time"
    if ended < started:
        return "invalid_game_chronology"
    if ended >= cutoff:
        return "game_not_ended_before_cutoff"
    try:
        difficulty = int(row["difficulty"])
        guess_count = int(row["guess_count"])
        hint_count = int(row["hint_count"])
        guess_time = (
            None if row["avg_guess_time_ms"].strip() == ""
            else float(row["avg_guess_time_ms"])
        )
    except (TypeError, ValueError):
        return "invalid_game_metrics"
    minimum_guesses = 0 if row["status"] == "abandoned" else 1
    if (
        not 1 <= difficulty <= 5
        or not minimum_guesses <= guess_count <= 6
        or not 0 <= hint_count <= 1
    ):
        return "invalid_game_metrics"
    if guess_time is not None and (
        not math.isfinite(guess_time) or not 0 <= guess_time <= 86_400_000
    ):
        return "invalid_game_metrics"
    return None


def audit_export(
    manifest: dict[str, Any],
    players: list[dict[str, str]],
    games: list[dict[str, str]],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Return aggregate eligibility counts and eligible game records."""
    cutoff = _parse_time(manifest["processing_cutoff"])
    if cutoff is None:
        raise ExportValidationError("processing_cutoff must be timezone-aware")
    expected_policy = manifest["product_consent_policy_version"]
    players_by_key = {row["player_key"]: row for row in players}
    player_reasons = Counter()
    consent_valid_keys: set[str] = set()
    eligible_player_keys: set[str] = set()
    for player in players:
        if _player_consent_reason(player, expected_policy, cutoff) is None:
            consent_valid_keys.add(player["player_key"])
        reason = _player_exclusion_reason(player, expected_policy, cutoff)
        if reason is None:
            eligible_player_keys.add(player["player_key"])
        else:
            player_reasons[reason] += 1

    game_reasons = Counter()
    eligible_games = []
    started_dates = []
    missing_values = Counter()
    games_by_month = Counter()
    invalid_game_reasons = {
        "missing_or_invalid_game_time",
        "invalid_game_metrics",
        "invalid_game_chronology",
    }
    for row in games:
        player = players_by_key[row["player_key"]]
        reason = None
        if row["player_key"] not in eligible_player_keys:
            reason = "player_not_eligible"
        else:
            reason = _game_exclusion_reason(row, player, cutoff)
        if reason is not None:
            game_reasons[reason] += 1
            continue
        started = _parse_time(row["started_at"])
        if started is None:
            raise ExportValidationError("Eligible game lost its validated start timestamp")
        started_dates.append(started.date().isoformat())
        games_by_month[started.strftime("%Y-%m")] += 1
        if not row["avg_guess_time_ms"].strip():
            missing_values["avg_guess_time_ms"] += 1
        eligible_games.append(
            {
                "player_key": row["player_key"],
                "game_key": row["game_key"],
                "status": row["status"],
                "difficulty": int(row["difficulty"]),
                "started_at": started,
                "guess_count": int(row["guess_count"]),
                "avg_guess_time_ms": (
                    None if not row["avg_guess_time_ms"].strip()
                    else float(row["avg_guess_time_ms"])
                ),
                "hint_count": int(row["hint_count"]),
            }
        )

    counts_by_player = Counter(game["player_key"] for game in eligible_games)
    completed_games = [game for game in eligible_games if game["status"] in {"won", "lost"}]
    completed_counts = Counter(game["player_key"] for game in completed_games)
    eval_player_keys = {
        key for key, count in completed_counts.items() if count >= WINDOW_SIZE
    }
    invalid_game_count = sum(
        count for reason, count in game_reasons.items() if reason in invalid_game_reasons
    )
    return (
        {
            "players_total": len(players),
            "players_product_consent_valid": len(consent_valid_keys),
            "players_real_product_eligible": len(eligible_player_keys),
            "players_with_eligible_games": len(counts_by_player),
            "players_evaluated": len(eval_player_keys),
            "players_cold_start": len(eligible_player_keys - eval_player_keys),
            "games_total": len(games),
            "games_eligible": len(eligible_games),
            "games_completed_eligible": len(completed_games),
            "games_abandoned_eligible": sum(
                game["status"] == "abandoned" for game in eligible_games
            ),
            "abandonment_rate": (
                sum(game["status"] == "abandoned" for game in eligible_games)
                / len(eligible_games)
                if eligible_games
                else None
            ),
            "completion_rate": (
                len(completed_games) / len(eligible_games) if eligible_games else None
            ),
            "games_excluded": len(games) - len(eligible_games),
            "game_eligibility_rate": len(eligible_games) / len(games) if games else None,
            "invalid_game_records": invalid_game_count,
            "invalid_game_rate": invalid_game_count / len(games) if games else None,
            "eligible_games_by_month": dict(sorted(games_by_month.items())),
            "eligible_games_per_player": dict(sorted(Counter(counts_by_player.values()).items())),
            "players_excluded_by_reason": dict(sorted(player_reasons.items())),
            "games_excluded_by_reason": dict(sorted(game_reasons.items())),
            "eligible_game_start_date_min": min(started_dates) if started_dates else None,
            "eligible_game_start_date_max": max(started_dates) if started_dates else None,
            "missing_eligible_game_values": dict(sorted(missing_values.items())),
            "missing_eligible_game_rates": {
                name: count / len(eligible_games) if eligible_games else None
                for name, count in sorted(missing_values.items())
            },
        },
        eligible_games,
    )


def _assign_clusters(
    games: list[dict[str, Any]], service: Any
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    by_player: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for game in games:
        by_player[game["player_key"]].append(game)

    window_rows = []
    assigned_games = []
    for player_key in sorted(by_player):
        player_games = sorted(
            by_player[player_key], key=lambda item: (item["started_at"], item["game_key"])
        )
        current_cluster = None
        previous_cluster = None
        for start in range(0, len(player_games) - WINDOW_SIZE + 1, WINDOW_SIZE):
            window = player_games[start : start + WINDOW_SIZE]
            times = [
                game["avg_guess_time_ms"]
                for game in window
                if game["avg_guess_time_ms"] is not None
            ]
            features = aggregate_kmeans_features(
                [game["status"] for game in window],
                [game["guess_count"] for game in window],
                times,
                [game["hint_count"] for game in window],
                [game["difficulty"] for game in window],
            )
            prediction = service.predict(features)
            cluster = prediction["cluster"]
            if cluster not in service.policy_config or cluster not in service.cluster_mapping:
                raise ValueError("KMeans returned a cluster without a configured policy")
            if current_cluster is None or cluster == previous_cluster:
                current_cluster = cluster
            previous_cluster = cluster
            strategy = service.policy_config[current_cluster]["hint_strategy"]
            row = {
                "player_key": player_key,
                "window_start": start + 1,
                "window_end": start + WINDOW_SIZE,
                "cluster": cluster,
                "stable_cluster": current_cluster,
                "hint_strategy": strategy,
                **features,
            }
            window_rows.append(row)
            for game in window:
                assigned_games.append({**game, "stable_cluster": current_cluster})
    return window_rows, assigned_games


def _cluster_summary(
    window_rows: list[dict[str, Any]], assigned_games: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    grouped: dict[int, list[dict[str, Any]]] = defaultdict(list)
    games_by_cluster: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for row in window_rows:
        grouped[row["stable_cluster"]].append(row)
    for game in assigned_games:
        games_by_cluster[game["stable_cluster"]].append(game)
    latest_by_player = {}
    for row in window_rows:
        latest_by_player[row["player_key"]] = row["stable_cluster"]
    summaries = []
    for cluster, rows in sorted(grouped.items()):
        player_counts = {row["player_key"] for row in rows}
        cluster_games = games_by_cluster[cluster]
        hinted = [game for game in cluster_games if game["hint_count"] > 0]
        no_hint = [game for game in cluster_games if game["hint_count"] == 0]
        summaries.append(
            {
                "cluster": cluster,
                "hint_strategy": rows[-1]["hint_strategy"],
                "players": len(player_counts),
                "players_latest": sum(value == cluster for value in latest_by_player.values()),
                "windows": len(rows),
                "games": len(cluster_games),
                "win_rate": (
                    sum(game["status"] == "won" for game in cluster_games)
                    / len(cluster_games)
                    if cluster_games
                    else None
                ),
                "window_win_rate": mean(row["win_rate"] for row in rows),
                "avg_guesses": mean(row["avg_guesses"] for row in rows),
                "guess_variability": mean(row["guess_variability"] for row in rows),
                "hint_usage_rate": (
                    len(hinted) / len(cluster_games) if cluster_games else None
                ),
                "hinted_games": len(hinted),
                "hinted_game_win_rate": (
                    sum(game["status"] == "won" for game in hinted) / len(hinted)
                    if hinted
                    else None
                ),
                "no_hint_games": len(no_hint),
                "no_hint_game_win_rate": (
                    sum(game["status"] == "won" for game in no_hint) / len(no_hint)
                    if no_hint
                    else None
                ),
                "avg_guess_time_ms": mean(row["avg_guess_time_ms"] for row in rows),
            }
        )
    return summaries


def calculate_model_metrics(window_rows: list[dict[str, Any]], service: Any) -> dict[str, Any]:
    """Calculate clustering validity only when its mathematical preconditions hold."""
    if not window_rows:
        return {"status": "NOT EVALUATED", "reason": "no eligible feature windows"}
    from sklearn.metrics import (
        calinski_harabasz_score,
        davies_bouldin_score,
        silhouette_score,
    )
    import pandas as pd

    frame = pd.DataFrame(
        [[row[name] for name in KMEANS_FEATURES] for row in window_rows],
        columns=KMEANS_FEATURES,
    )
    labels = [row["cluster"] for row in window_rows]
    unique_labels = set(labels)
    scaled = (
        service.scaler.transform(frame)
        if hasattr(service, "scaler") and hasattr(service, "model")
        else None
    )
    metrics: dict[str, Any] = {
        "status": "EVALUATED",
        "n_windows": len(window_rows),
        "n_clusters_predicted": len(unique_labels),
        "mean_centroid_distance": (
            float(service.model.transform(scaled).min(axis=1).mean())
            if scaled is not None
            else None
        ),
    }
    if len(window_rows) < 3 or len(unique_labels) < 2 or len(unique_labels) >= len(window_rows):
        metrics.update(
            silhouette_score=None,
            davies_bouldin_index=None,
            calinski_harabasz_index=None,
            metric_status="NOT ENOUGH REAL DATA",
        )
        return metrics
    if scaled is None:
        metrics.update(
            silhouette_score=None,
            davies_bouldin_index=None,
            calinski_harabasz_index=None,
            metric_status="NOT ENOUGH REAL DATA",
        )
    else:
        metrics.update(
            silhouette_score=float(silhouette_score(scaled, labels)),
            davies_bouldin_index=float(davies_bouldin_score(scaled, labels)),
            calinski_harabasz_index=float(calinski_harabasz_score(scaled, labels)),
            metric_status="EVALUATED",
        )
    return metrics


def _write_csv(path: Path, rows: list[dict[str, Any]], columns: list[str]) -> None:
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def _write_figures(
    figure_dir: Path,
    audit: dict[str, Any],
    summaries: list[dict[str, Any]],
    games: list[dict[str, Any]],
    metrics: dict[str, Any],
) -> None:
    if not summaries:
        return
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    labels = [str(row["cluster"]) for row in summaries]
    series = [
        ("win_rate_by_cluster.png", "Win rate by cluster", "win_rate", "Win rate"),
        ("average_guesses_by_cluster.png", "Average guesses by cluster", "avg_guesses", "Guesses"),
        ("hint_usage_by_cluster.png", "Hint usage by cluster", "hint_usage_rate", "Hint game rate"),
        ("guess_time_by_cluster.png", "Average guess time by cluster", "avg_guess_time_ms", "Milliseconds"),
    ]
    for filename, title, field, ylabel in series:
        fig, ax = plt.subplots(figsize=(7, 4))
        ax.bar(labels, [row[field] for row in summaries])
        ax.set(title=title, xlabel="Stable cluster", ylabel=ylabel)
        fig.tight_layout()
        fig.savefig(figure_dir / filename, dpi=160)
        plt.close(fig)

    player_counts = audit.get("evaluated_players_by_latest_cluster", {})
    player_labels = sorted(player_counts, key=int)
    fig, ax = plt.subplots(figsize=(7, 4))
    ax.bar(player_labels, [player_counts[label] for label in player_labels])
    ax.set(title="Cluster distribution", xlabel="Latest stable cluster", ylabel="Players")
    fig.tight_layout()
    fig.savefig(figure_dir / "cluster_distribution.png", dpi=160)
    plt.close(fig)

    behavior_fields = ["win_rate", "avg_guesses", "guess_variability", "hint_usage_rate"]
    matrix = np.array([[row[field] for field in behavior_fields] for row in summaries], dtype=float)
    scales = np.nanmax(np.abs(matrix), axis=0)
    scales[scales == 0] = 1
    fig, ax = plt.subplots(figsize=(8, 4))
    image = ax.imshow(matrix / scales, aspect="auto", cmap="viridis")
    ax.set_yticks(range(len(labels)), labels=labels)
    ax.set_xticks(range(len(behavior_fields)), labels=behavior_fields, rotation=25, ha="right")
    ax.set_title("Player behavior comparison (column-normalized)")
    fig.colorbar(image, ax=ax, label="Relative value")
    fig.tight_layout()
    fig.savefig(figure_dir / "behavior_comparison.png", dpi=160)
    plt.close(fig)

    funnel = [
        audit["players_total"],
        audit["players_product_consent_valid"],
        audit["players_real_product_eligible"],
        audit["players_with_eligible_games"],
        audit["players_evaluated"],
    ]
    fig, ax = plt.subplots(figsize=(8, 4))
    ax.bar(
        ["All players", "Valid consent", "Real + consent", "Eligible games", "Evaluated"],
        funnel,
    )
    ax.set(title="Data eligibility funnel", ylabel="Players")
    fig.tight_layout()
    fig.savefig(figure_dir / "eligibility_funnel.png", dpi=160)
    plt.close(fig)

    metric_names = [
        "silhouette_score",
        "davies_bouldin_index",
        "calinski_harabasz_index",
    ]
    available = [(name, metrics.get(name)) for name in metric_names if metrics.get(name) is not None]
    if available:
        fig, ax = plt.subplots(figsize=(8, 4))
        ax.bar([name for name, _ in available], [value for _, value in available])
        ax.set(title="KMeans evaluation metrics", ylabel="Metric value")
        ax.tick_params(axis="x", rotation=20)
        fig.tight_layout()
        fig.savefig(figure_dir / "model_evaluation_metrics.png", dpi=160)
        plt.close(fig)

    if games:
        grouped: dict[int, list[dict[str, Any]]] = defaultdict(list)
        for game in games:
            grouped[game["stable_cluster"]].append(game)
        win_rates = [
            sum(game["status"] == "won" for game in grouped[cluster]) / len(grouped[cluster])
            for cluster in sorted(grouped)
        ]
        fig, ax = plt.subplots(figsize=(7, 4))
        ax.bar([str(cluster) for cluster in sorted(grouped)], win_rates)
        ax.set(title="Game win rate by cluster", xlabel="Stable cluster", ylabel="Win rate")
        fig.tight_layout()
        fig.savefig(figure_dir / "game_win_rate_by_cluster.png", dpi=160)
        plt.close(fig)


def evaluate_export(export_dir: Path, output_dir: Path, service: Any = None) -> dict[str, Any]:
    """Evaluate a vetted offline export and write aggregate-only outputs."""
    manifest, players, games = load_phase6_export(export_dir)
    audit, eligible_games = audit_export(manifest, players, games)
    completed_counts = Counter(
        game["player_key"] for game in eligible_games if game["status"] in {"won", "lost"}
    )
    evaluation_games = [
        game for game in eligible_games
        if game["status"] in {"won", "lost"}
        and completed_counts[game["player_key"]] >= WINDOW_SIZE
    ]
    service = service or (PersonalizationService() if evaluation_games else None)
    if service is not None and evaluation_games:
        if tuple(getattr(service, "feature_cols", KMEANS_FEATURES)) != KMEANS_FEATURES:
            raise ValueError("KMeans V2 artifact feature order does not match Phase 6")
        scaler_features = tuple(getattr(service.scaler, "feature_names_in_", ()))
        if scaler_features and scaler_features != KMEANS_FEATURES:
            raise ValueError("KMeans V2 scaler feature order does not match Phase 6")
    window_rows, assigned_games = (
        _assign_clusters(evaluation_games, service)
        if evaluation_games and service is not None
        else ([], [])
    )
    summaries = _cluster_summary(window_rows, assigned_games)
    metrics = calculate_model_metrics(window_rows, service) if window_rows else {
        "status": "NOT EVALUATED",
        "reason": "no eligible real-player feature windows",
    }
    audit["games_in_evaluated_windows"] = len(assigned_games)
    audit["windows_evaluated"] = len(window_rows)
    latest_by_player = {}
    for row in window_rows:
        latest_by_player[row["player_key"]] = row["stable_cluster"]
    audit["evaluated_players_by_latest_cluster"] = dict(
        sorted(Counter(str(cluster) for cluster in latest_by_player.values()).items())
    )
    player_windows: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in window_rows:
        player_windows[row["player_key"]].append(row)
    adjacent_pairs = [
        (left, right)
        for rows in player_windows.values()
        for left, right in zip(rows, rows[1:])
    ]
    audit["temporal_prediction_agreement"] = {
        "players_with_multiple_windows": sum(len(rows) > 1 for rows in player_windows.values()),
        "adjacent_window_pairs": len(adjacent_pairs),
        "raw_cluster_agreement_rate": (
            sum(left["cluster"] == right["cluster"] for left, right in adjacent_pairs)
            / len(adjacent_pairs)
            if adjacent_pairs
            else None
        ),
    }

    output_dir.mkdir(parents=True, exist_ok=True)
    tables_dir = output_dir / "tables"
    figures_dir = output_dir / "figures"
    tables_dir.mkdir(exist_ok=True)
    figures_dir.mkdir(exist_ok=True)
    (tables_dir / "data_audit.json").write_text(
        json.dumps(audit, indent=2, sort_keys=True), encoding="utf-8"
    )
    (tables_dir / "model_metrics.json").write_text(
        json.dumps(metrics, indent=2, sort_keys=True), encoding="utf-8"
    )
    _write_csv(
        tables_dir / "cluster_summary.csv",
        summaries,
        [
            "cluster", "hint_strategy", "players", "windows", "win_rate",
            "players_latest", "games", "window_win_rate", "avg_guesses",
            "guess_variability", "hint_usage_rate", "hinted_games",
            "hinted_game_win_rate", "no_hint_games", "no_hint_game_win_rate",
            "avg_guess_time_ms",
        ],
    )
    _write_figures(figures_dir, audit, summaries, assigned_games, metrics)
    return {"audit": audit, "cluster_summary": summaries, "model_metrics": metrics}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, default=Path("reports/phase7"))
    args = parser.parse_args()
    result = evaluate_export(args.input_dir, args.output_dir)
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
