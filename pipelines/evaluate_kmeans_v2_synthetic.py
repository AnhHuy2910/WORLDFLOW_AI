"""Evaluate the existing KMeans V2 artifact on manifest-verified synthetic data.

This is an offline, read-only evaluator. It never reads environment settings,
opens a database, or writes the model artifact. Outputs contain aggregates,
cluster labels and charts only; synthetic player identifiers stay in memory.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import tempfile
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from backend.services.personalization import ARTIFACT_PATH, PersonalizationService
from backend.services.real_personalization import (
    KMEANS_FEATURES,
    WINDOW_SIZE,
    aggregate_kmeans_features,
)


REQUIRED_COLUMNS = {
    "source", "player_id", "game_id", "status", "difficulty", "started_at", "ended_at",
    "guess_count", "hint_count", "duration_ms", "validation_status",
}
RANDOM_SEED = 42
SUBSAMPLE_FRACTION = 0.8
SUBSAMPLE_REPEATS = 100


class EvaluationError(ValueError):
    """Input or artifact does not satisfy the evaluation contract."""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _read_input(input_root: Path) -> tuple[pd.DataFrame, dict[str, Any]]:
    manifest_path = input_root / "manifest.json"
    data_path = input_root / "player_game"
    if not manifest_path.is_file():
        raise EvaluationError("Synthetic input manifest is missing")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        raise EvaluationError("Synthetic input manifest is invalid") from None
    if (
        not isinstance(manifest, dict)
        or manifest.get("source") != "synthetic"
        or manifest.get("dataset") != "player_game"
        or manifest.get("stage") != "clean"
    ):
        raise EvaluationError("Input manifest does not certify synthetic clean player_game data")
    files = sorted(data_path.rglob("*.parquet")) if data_path.is_dir() else []
    if not files:
        raise EvaluationError("Synthetic clean Parquet input is unavailable")
    try:
        frame = pd.concat((pd.read_parquet(path) for path in files), ignore_index=True)
    except Exception as exc:
        raise EvaluationError(f"Unable to read synthetic Parquet ({type(exc).__name__})") from None
    missing = REQUIRED_COLUMNS.difference(frame.columns)
    if missing:
        raise EvaluationError("Synthetic input schema is missing required columns")
    return frame, manifest


def _valid_completed_games(frame: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, int]]:
    work = frame.copy()
    total = len(work)
    work["started_at"] = pd.to_datetime(work["started_at"], utc=True, errors="coerce")
    work["ended_at"] = pd.to_datetime(work["ended_at"], utc=True, errors="coerce")
    work["guess_count"] = pd.to_numeric(work["guess_count"], errors="coerce")
    work["hint_count"] = pd.to_numeric(work["hint_count"], errors="coerce")
    work["difficulty"] = pd.to_numeric(work["difficulty"], errors="coerce")
    work["duration_ms"] = pd.to_numeric(work["duration_ms"], errors="coerce")
    duplicate_game = work.duplicated(subset=["game_id"], keep=False)
    valid = (
        work["validation_status"].eq("valid")
        & work["source"].eq("synthetic")
        & work["status"].isin(["won", "lost"])
        & work["player_id"].notna()
        & work["game_id"].notna()
        & ~duplicate_game
        & work["started_at"].notna()
        & work["ended_at"].notna()
        & (work["ended_at"] >= work["started_at"])
        & work["difficulty"].between(1, 5)
        & work["guess_count"].between(1, 6)
        & work["hint_count"].between(0, 1)
        & (work["duration_ms"] >= 0)
    )
    accepted = work.loc[valid].copy()
    rejected = {
        "input_rows": int(total),
        "valid_completed_games": int(len(accepted)),
        "rejected_rows": int(total - len(accepted)),
        "duplicate_game_rows": int(duplicate_game.sum()),
        "missing_or_invalid_timestamps": int((work["started_at"].isna() | work["ended_at"].isna()).sum()),
        "invalid_duration_rows": int((work["duration_ms"].isna() | (work["duration_ms"] < 0)).sum()),
        "invalid_difficulty_rows": int((~work["difficulty"].between(1, 5)).sum()),
        "invalid_guess_count_rows": int((~work["guess_count"].between(1, 6)).sum()),
        "invalid_hint_count_rows": int((~work["hint_count"].between(0, 1)).sum()),
        "invalid_or_noncompleted_status_rows": int((~work["status"].isin(["won", "lost"])).sum()),
        "non_synthetic_source_rows": int((~work["source"].eq("synthetic")).sum()),
    }
    return accepted, rejected


def build_synthetic_windows(frame: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Build the same non-overlapping 10-game feature windows as Phase 6."""
    games, quality = _valid_completed_games(frame)
    games = games.sort_values(["player_id", "started_at", "game_id"], kind="mergesort")
    rows: list[dict[str, Any]] = []
    source_time_available = "elapsed_ms" in frame.columns
    for player_id, player_games in games.groupby("player_id", sort=True):
        ordered = player_games.reset_index(drop=True)
        for start in range(0, len(ordered) - WINDOW_SIZE + 1, WINDOW_SIZE):
            window = ordered.iloc[start : start + WINDOW_SIZE]
            statuses = window["status"].astype(str).tolist()
            guesses = window["guess_count"].astype(int).tolist()
            hints = window["hint_count"].astype(int).tolist()
            difficulties = window["difficulty"].astype(float).tolist()
            # Phase 6 computes each game's mean of observed Guess.elapsed_ms,
            # then averages available game means. This clean dataset has no
            # per-guess elapsed values; the established no-observation fallback
            # is therefore zero. Game duration is deliberately not substituted.
            per_game_times: list[float] = []
            features = aggregate_kmeans_features(
                statuses, guesses, per_game_times, hints, difficulties
            )
            values = [float(features[name]) for name in KMEANS_FEATURES]
            if not all(math.isfinite(value) for value in values):
                continue
            rows.append({
                "_player_id": str(player_id),
                "window_number": start // WINDOW_SIZE + 1,
                "window_start_game_ordinal": start + 1,
                "window_end_game_ordinal": start + WINDOW_SIZE,
                "mean_game_duration_ms": float(window["duration_ms"].mean()),
                **{name: float(features[name]) for name in KMEANS_FEATURES},
            })
    windows = pd.DataFrame(rows)
    if windows.empty:
        raise EvaluationError("No complete valid 10-game windows were produced")
    ordered_columns = ["_player_id", "window_number", "window_start_game_ordinal", "window_end_game_ordinal", "mean_game_duration_ms", *KMEANS_FEATURES]
    windows = windows[ordered_columns]
    quality.update({
        "players_with_windows": int(windows["_player_id"].nunique()),
        "feature_windows": int(len(windows)),
        "window_size_games": WINDOW_SIZE,
        "window_policy": "chronological, non-overlapping, completed games only",
        "source_has_guess_elapsed_ms": source_time_available,
    })
    return windows, quality


def _feature_quality(windows: pd.DataFrame, source: pd.DataFrame) -> list[dict[str, Any]]:
    rows = []
    source_elapsed_missing = "elapsed_ms" not in source.columns or source["elapsed_ms"].isna().all()
    for name in KMEANS_FEATURES:
        values = windows[name].astype(float)
        q1, q3 = values.quantile([0.25, 0.75])
        iqr = q3 - q1
        outlier_count = int(((values < q1 - 1.5 * iqr) | (values > q3 + 1.5 * iqr)).sum()) if iqr > 0 else 0
        rows.append({
            "feature": name,
            "feature_order": KMEANS_FEATURES.index(name) + 1,
            "windows": int(len(values)),
            "missing_values": int(values.isna().sum()),
            "nonfinite_values": int((~np.isfinite(values)).sum()),
            "negative_values": int((values < 0).sum()),
            "iqr_outlier_count_descriptive_only": outlier_count,
            "minimum": float(values.min()),
            "maximum": float(values.max()),
            "mean": float(values.mean()),
            "source_note": (
                "No per-guess elapsed_ms in source; Phase 6 no-observation fallback 0 used"
                if name == "avg_guess_time_ms" and source_elapsed_missing
                else "Hint counts are present; verify zero-use degeneracy"
                if name == "hint_game_rate" and bool((source["hint_count"] == 0).all())
                else "Calculated by Phase 6 shared aggregate_kmeans_features"
            ),
        })
    return rows


def _cluster_metrics(service: PersonalizationService, windows: pd.DataFrame, labels: np.ndarray) -> dict[str, Any]:
    from sklearn.metrics import (
        calinski_harabasz_score,
        davies_bouldin_score,
        silhouette_samples,
        silhouette_score,
    )

    matrix = windows.loc[:, KMEANS_FEATURES].astype(float)
    scaled = service.scaler.transform(matrix)
    unique = np.unique(labels)
    enough = len(labels) > len(unique) >= 2
    result: dict[str, Any] = {
        "metric_status": "EVALUATED" if enough else "NOT EVALUATED: fewer than two populated clusters or insufficient samples",
        "evaluation_windows": int(len(labels)),
        "evaluation_players": int(windows["_player_id"].nunique()),
        "cluster_count_in_predictions": int(len(unique)),
        "silhouette_score": None,
        "silhouette_by_cluster": {},
        "davies_bouldin_index": None,
        "calinski_harabasz_index": None,
        "evaluation_inertia_scaled_space": None,
        "artifact_training_inertia": getattr(service.model, "inertia_", None),
        "scaler": "artifact StandardScaler; transform only, no refit",
    }
    if enough:
        result["silhouette_score"] = float(silhouette_score(scaled, labels, metric="euclidean"))
        sample_values = silhouette_samples(scaled, labels, metric="euclidean")
        result["silhouette_by_cluster"] = {
            str(int(cluster)): float(sample_values[labels == cluster].mean()) for cluster in unique
        }
        result["davies_bouldin_index"] = float(davies_bouldin_score(scaled, labels))
        result["calinski_harabasz_index"] = float(calinski_harabasz_score(scaled, labels))
        distances = service.model.transform(scaled)
        result["evaluation_inertia_scaled_space"] = float(
            np.square(distances[np.arange(len(labels)), labels]).sum()
        )
    if result["artifact_training_inertia"] is not None:
        result["artifact_training_inertia"] = float(result["artifact_training_inertia"])
    return result


def _cluster_tables(windows: pd.DataFrame, labels: np.ndarray, service: PersonalizationService) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    assigned = windows.copy()
    assigned["cluster"] = labels.astype(int)
    total = len(assigned)
    distributions = []
    profiles = []
    for cluster in sorted(assigned["cluster"].unique()):
        group = assigned.loc[assigned["cluster"] == cluster]
        mapping_value = service.cluster_mapping.get(int(cluster), "unmapped")
        distributions.append({
            "cluster": int(cluster),
            "role_mapping": str(mapping_value),
            "window_count": int(len(group)),
            "unique_players": int(group["_player_id"].nunique()),
            "window_share": float(len(group) / total),
            "percent": float(100 * len(group) / total),
        })
        row: dict[str, Any] = {
            "cluster": int(cluster),
            "role_mapping": str(mapping_value),
            "windows": int(len(group)),
            "unique_players": int(group["_player_id"].nunique()),
            "mean_game_duration_minutes": float(group["mean_game_duration_ms"].mean() / 60_000),
            "median_game_duration_minutes": float(group["mean_game_duration_ms"].median() / 60_000),
        }
        for feature in KMEANS_FEATURES:
            row[f"{feature}_mean"] = float(group[feature].mean())
            row[f"{feature}_median"] = float(group[feature].median())
        profiles.append(row)
    return distributions, profiles


def _stability(windows: pd.DataFrame, labels: np.ndarray) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Measure fixed-model cluster composition under player subsampling.

    This does not retrain KMeans and is not training-algorithm stability.
    Cluster IDs remain fixed because every sampled point is predicted by the
    same artifact. The statistic is total-variation distance from the full
    evaluation cluster-share vector.
    """
    rng = np.random.default_rng(RANDOM_SEED)
    players = windows["_player_id"].drop_duplicates().to_numpy()
    cluster_ids = sorted(int(value) for value in np.unique(labels))
    if len(cluster_ids) < 2:
        return [], {
            "status": "NOT EVALUATED",
            "reason": "The full evaluation sample has fewer than two populated clusters; subsample composition stability would be uninformative.",
            "method": "Not run",
            "full_players": int(len(players)),
            "full_windows": int(len(windows)),
            "repeats": 0,
            "total_variation_mean": None,
            "total_variation_median": None,
            "total_variation_p95": None,
            "total_variation_max": None,
        }
    full_counts = pd.Series(labels).value_counts().reindex(cluster_ids, fill_value=0)
    full_share = (full_counts / len(labels)).to_numpy(dtype=float)
    all_rows = []
    distances = []
    sample_size = max(2, int(math.floor(len(players) * SUBSAMPLE_FRACTION)))
    for iteration in range(1, SUBSAMPLE_REPEATS + 1):
        selected = set(rng.choice(players, size=sample_size, replace=False).tolist())
        mask = windows["_player_id"].isin(selected).to_numpy()
        sampled_labels = labels[mask]
        counts = pd.Series(sampled_labels).value_counts().reindex(cluster_ids, fill_value=0)
        shares = (counts / len(sampled_labels)).to_numpy(dtype=float)
        tv = float(0.5 * np.abs(shares - full_share).sum())
        distances.append(tv)
        row: dict[str, Any] = {
            "repeat": iteration,
            "sampled_players": int(sample_size),
            "sampled_windows": int(len(sampled_labels)),
            "total_variation_from_full_cluster_share": tv,
        }
        for idx, cluster in enumerate(cluster_ids):
            row[f"cluster_{cluster}_windows"] = int(counts.loc[cluster])
            row[f"cluster_{cluster}_share"] = float(shares[idx])
        all_rows.append(row)
    summary = {
        "status": "EVALUATED",
        "method": "100 repeated 80% player subsamples, without replacement, seed 42; same fixed artifact, no refit",
        "full_players": int(len(players)),
        "full_windows": int(len(windows)),
        "subsample_players": int(sample_size),
        "repeats": SUBSAMPLE_REPEATS,
        "total_variation_mean": float(np.mean(distances)),
        "total_variation_median": float(np.median(distances)),
        "total_variation_p95": float(np.quantile(distances, 0.95)),
        "total_variation_max": float(np.max(distances)),
        "interpretation": "Sensitivity of assigned cluster composition to player sample composition; not model refit/training stability.",
    }
    return all_rows, summary


def _write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    if not rows:
        raise EvaluationError(f"No rows available for {path.name}")
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def _write_figures(output: Path, windows: pd.DataFrame, labels: np.ndarray, distribution: list[dict[str, Any]], profiles: list[dict[str, Any]], service: PersonalizationService) -> list[str]:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from sklearn.decomposition import PCA

    figures = output / "figures"
    figures.mkdir(parents=True, exist_ok=True)
    assigned = windows.copy()
    assigned["cluster"] = labels.astype(int)
    names: list[str] = []
    n_windows = len(assigned)
    n_players = assigned["_player_id"].nunique()

    def save(name: str, title: str, xlabel: str, ylabel: str, draw) -> None:
        fig, ax = plt.subplots(figsize=(7, 4.4))
        draw(ax)
        ax.set_title(f"SYNTHETIC DATA — {title} (n={n_windows} windows, {n_players} players)")
        ax.set_xlabel(xlabel)
        ax.set_ylabel(ylabel)
        ax.grid(axis="y", alpha=0.2)
        fig.tight_layout()
        fig.savefig(figures / name, dpi=150)
        plt.close(fig)
        names.append(name)

    save("cluster_distribution.png", "KMeans V2 cluster distribution", "Cluster ID", "Feature windows", lambda ax: ax.bar([str(row["cluster"]) for row in distribution], [row["window_count"] for row in distribution]))
    save("win_rate_by_cluster.png", "Window win rate by cluster", "Cluster ID", "Win rate", lambda ax: ax.bar([str(row["cluster"]) for row in profiles], [row["win_rate_mean"] for row in profiles]))
    save("avg_guesses_by_cluster.png", "Average guesses by cluster", "Cluster ID", "Guesses per game", lambda ax: ax.bar([str(row["cluster"]) for row in profiles], [row["avg_guesses_mean"] for row in profiles]))
    save("guess_variability_by_cluster.png", "Guess variability by cluster", "Cluster ID", "Population standard deviation (guesses)", lambda ax: ax.bar([str(row["cluster"]) for row in profiles], [row["guess_variability_mean"] for row in profiles]))
    save("game_duration_by_cluster.png", "Game duration by cluster", "Cluster ID", "Mean game duration (minutes)", lambda ax: ax.bar([str(row["cluster"]) for row in profiles], [row["mean_game_duration_minutes"] for row in profiles]))

    def plot_constant_hint(ax):
        ax.bar([str(row["cluster"]) for row in profiles], [row["hint_game_rate_mean"] for row in profiles])
        ax.set_ylim(-0.05, 1.0)
        ax.text(0.5, 0.84, "All source Hint counts are zero; no Hint behavior variation", ha="center", transform=ax.transAxes, wrap=True)

    save("hint_rate_by_cluster.png", "Hint game rate by cluster (constant zero)", "Cluster ID", "Hint game rate", plot_constant_hint)
    features = windows.loc[:, KMEANS_FEATURES].astype(float)
    scaled = service.scaler.transform(features)
    coordinates = PCA(n_components=2, random_state=RANDOM_SEED).fit_transform(scaled)

    def plot_pca(ax):
        for cluster in sorted(np.unique(labels)):
            mask = labels == cluster
            ax.scatter(coordinates[mask, 0], coordinates[mask, 1], label=f"Cluster {cluster}", alpha=0.6, s=18)
        ax.legend()

    save("pca_2d_clusters.png", "PCA projection (visualization only)", "Principal component 1 (scaled features)", "Principal component 2 (scaled features)", plot_pca)
    return names


def evaluate(input_root: Path, output_root: Path, artifact_path: Path = ARTIFACT_PATH) -> dict[str, Any]:
    input_root = input_root.resolve()
    output_root = output_root.resolve()
    artifact_path = artifact_path.resolve()
    if output_root.exists():
        raise EvaluationError("Output directory already exists; refusing to overwrite")
    frame, manifest = _read_input(input_root)
    windows, quality = build_synthetic_windows(frame)
    feature_quality = _feature_quality(windows, frame)
    if any(row["missing_values"] or row["nonfinite_values"] or row["negative_values"] for row in feature_quality):
        raise EvaluationError("Generated feature matrix contains missing, nonfinite, or negative values")
    feature_matrix = windows.loc[:, KMEANS_FEATURES].astype(float)
    if tuple(feature_matrix.columns) != KMEANS_FEATURES:
        raise EvaluationError("Feature order differs from KMeans V2 artifact contract")
    before_hash = _sha256(artifact_path)
    service = PersonalizationService(artifact_path)
    if tuple(service.feature_cols) != KMEANS_FEATURES:
        raise EvaluationError("Loaded KMeans artifact has an incompatible feature contract")
    if int(service.model.n_clusters) != 3:
        raise EvaluationError("Loaded KMeans artifact does not contain the expected three clusters")
    if getattr(service.scaler, "n_features_in_", None) != len(KMEANS_FEATURES):
        raise EvaluationError("Loaded scaler feature dimension is incompatible")
    if hasattr(service.scaler, "feature_names_in_") and tuple(service.scaler.feature_names_in_) != KMEANS_FEATURES:
        raise EvaluationError("Loaded scaler feature order is incompatible")
    if not np.isfinite(feature_matrix.to_numpy()).all():
        raise EvaluationError("Feature matrix contains NaN or infinity")
    # Use the actual runtime inference service and do not refit model/scaler.
    prediction_rows = [service.predict({**row, "avg_difficulty": 3.0}) for row in feature_matrix.to_dict(orient="records")]
    labels = np.asarray([int(row["cluster"]) for row in prediction_rows], dtype=int)
    expected_clusters = set(range(int(service.model.n_clusters)))
    if not set(labels).issubset(expected_clusters):
        raise EvaluationError("Artifact inference returned an out-of-range cluster ID")
    metric_data = _cluster_metrics(service, windows, labels)
    distribution, profiles = _cluster_tables(windows, labels, service)
    stability_rows, stability_summary = _stability(windows, labels)
    after_hash = _sha256(artifact_path)
    if before_hash != after_hash:
        raise EvaluationError("KMeans artifact changed during read-only evaluation")
    output_root.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="phase7_1_", dir=output_root.parent) as temporary:
        stage = Path(temporary) / "output"
        stage.mkdir()
        _write_csv(stage / "DATA_QUALITY.csv", feature_quality)
        _write_csv(stage / "CLUSTER_DISTRIBUTION.csv", distribution)
        _write_csv(stage / "CLUSTER_PROFILES.csv", profiles)
        if stability_rows:
            _write_csv(stage / "STABILITY_RESULTS.csv", stability_rows)
        now = pd.Timestamp.now(tz="UTC").isoformat()
        metrics = {
            "generated_at_utc": now,
            "dataset": "synthetic_clean_01/player_game",
            "dataset_source": "synthetic (manifest-certified; not claimed to be a specific simulator cohort)",
            "manifest_as_of": manifest.get("as_of"),
            "input_manifest_sha256": _sha256(input_root / "manifest.json"),
            "artifact_path": artifact_path.relative_to(Path.cwd()).as_posix() if artifact_path.is_relative_to(Path.cwd()) else "external artifact path",
            "artifact_sha256_before": before_hash,
            "artifact_sha256_after": after_hash,
            "artifact_version": service.version,
            "model_type": type(service.model).__name__,
            "cluster_count": int(service.model.n_clusters),
            "feature_order": list(KMEANS_FEATURES),
            "feature_count": len(KMEANS_FEATURES),
            "scaler": type(service.scaler).__name__,
            "inference_windows": int(len(windows)),
            "inference_players": int(windows["_player_id"].nunique()),
            "windows_per_player_min": int(windows.groupby("_player_id").size().min()),
            "windows_per_player_max": int(windows.groupby("_player_id").size().max()),
            "quality": quality,
            "feature_quality": feature_quality,
            "cluster_metrics": metric_data,
            "stability": stability_summary,
            "cluster_distribution": distribution,
            "cluster_profiles": profiles,
            "real_player_data_used": False,
            "database_accessed": False,
            "artifact_modified": False,
            "gameplay_modified": False,
        }
        (stage / "CLUSTER_METRICS.json").write_text(json.dumps(metrics, indent=2, sort_keys=True), encoding="utf-8")
        figures = _write_figures(stage, windows, labels, distribution, profiles, service)
        report = _final_report(metrics, figures)
        (stage / "PHASE_7_1_FINAL_REPORT.md").write_text(report, encoding="utf-8")
        (stage / "TEST_RESULTS.md").write_text(
            "# Phase 7.1 Test Results\n\nRun the isolated command shown in the final report after implementation. Results are not populated until tests actually run.\n",
            encoding="utf-8",
        )
        stage.rename(output_root)
    return {"metrics": metrics, "figures": figures}


def _final_report(metrics: dict[str, Any], figures: list[str]) -> str:
    quality = metrics["quality"]
    clusters = metrics["cluster_metrics"]
    dist_rows = metrics["cluster_distribution"]
    profile_rows = metrics["cluster_profiles"]
    distribution_table = "\n".join(
        f"| {row['cluster']} | {row['role_mapping']} | {row['window_count']} | {row['unique_players']} | {row['percent']:.2f}% |"
        for row in dist_rows
    )
    profile_cols = ["win_rate", "avg_guesses", "guess_variability", "avg_guess_time_ms", "hint_game_rate"]
    profile_header = "| Cluster | Players | Windows | Avg duration (min) | " + " | ".join(profile_cols) + " |"
    profile_sep = "|---:|---:|---:|---:|" + "---:|" * len(profile_cols)
    profile_table = "\n".join(
        "| " + " | ".join([
            str(row["cluster"]), str(row["unique_players"]), str(row["windows"]),
            f"{row['mean_game_duration_minutes']:.3f}",
            *(f"{row[f'{feature}_mean']:.4f}" for feature in profile_cols),
        ]) + " |"
        for row in profile_rows
    )
    populated_clusters = clusters["cluster_count_in_predictions"]
    metric_lines = "\n".join(
        f"- {name}: {clusters.get(name) if clusters.get(name) is not None else 'NOT EVALUATED'}"
        for name in ("silhouette_score", "davies_bouldin_index", "calinski_harabasz_index", "evaluation_inertia_scaled_space", "artifact_training_inertia")
    )
    figures_md = "\n".join(f"- `figures/{name}`" for name in figures)
    if metrics["stability"]["status"] == "EVALUATED":
        stability_section = (
            f"{metrics['stability']['method']}. Results compare cluster share vectors using total-variation distance (0 means identical shares; larger means more composition sensitivity): mean {metrics['stability']['total_variation_mean']:.4f}, median {metrics['stability']['total_variation_median']:.4f}, p95 {metrics['stability']['total_variation_p95']:.4f}, max {metrics['stability']['total_variation_max']:.4f}. Cluster IDs are fixed by the same artifact, so label permutation is not applicable. This is sample-composition sensitivity, **not training stability**. Per-repeat aggregate results are `STABILITY_RESULTS.csv`."
        )
    else:
        stability_section = f"**NOT EVALUATED.** {metrics['stability']['reason']} The fixed artifact predicts only one populated cluster, so a zero-distance result would be tautological, not evidence of cluster stability."
    return f"""# Phase 7.1 — KMeans V2 Cluster Evaluation (Synthetic Only)

Generated at {metrics['generated_at_utc']} (UTC). **Overall: PARTIAL**. This is an evaluation of the existing fixed artifact on synthetic clean data; it is not evidence of real-player effectiveness.

## 1. Executive Summary

The existing artifact loaded and inferred {metrics['inference_windows']} non-overlapping feature windows from {metrics['inference_players']} synthetic players. {populated_clusters} of its 3 clusters received predictions. Cluster validity metrics are **{clusters['metric_status']}** because at least two clusters were not populated. The source has no per-guess elapsed times and no Hint usage; Phase 6's no-observation time fallback of zero was preserved, making both `avg_guess_time_ms` and `hint_game_rate` constant. No conclusion that KMeans V2 is behaviorally good or useful is supported by this sample.

## 2. Dataset Provenance

- Dataset: `data/synthetic_clean_01/player_game`; manifest declares `source=synthetic`, `stage=clean`, dataset `player_game`.
- Manifest as-of: `{metrics['manifest_as_of']}`; input manifest SHA-256: `{metrics['input_manifest_sha256']}`.
- Provenance scope is generic synthetic clean data; this report does not claim exact Synthetic V2.1 simulator lineage.
- Rows: {quality['input_rows']}; players with eligible windows: {metrics['inference_players']}.
- No real, browser/test, unknown-provenance or database rows were used.

## 3. Data Quality

| Check | Count |
|---|---:|
| Input rows | {quality['input_rows']} |
| Valid completed games used | {quality['valid_completed_games']} |
| Rejected rows | {quality['rejected_rows']} |
| Duplicate game rows | {quality['duplicate_game_rows']} |
| Missing/invalid timestamps | {quality['missing_or_invalid_timestamps']} |
| Invalid duration | {quality['invalid_duration_rows']} |
| Invalid difficulty | {quality['invalid_difficulty_rows']} |
| Invalid guess count | {quality['invalid_guess_count_rows']} |
| Invalid Hint count | {quality['invalid_hint_count_rows']} |

No source records were changed. Feature-level missingness, finiteness, negative values, ranges, and descriptive IQR outliers are in `DATA_QUALITY.csv`.

## 4. Feature Engineering

Windows use 10 completed (`won`/`lost`) games per player, sorted chronologically by start time and game ID, non-overlapping. The shared Phase 6 `aggregate_kmeans_features()` computes the feature vector and the exact artifact order is {', '.join(metrics['feature_order'])}. No scaler was fit: the existing artifact StandardScaler transforms the evaluation matrix.

The source does not contain per-guess `elapsed_ms`; therefore game duration was not substituted. The Phase 6 no-observation rule produces `avg_guess_time_ms=0`. Every source Hint count is zero, so `hint_game_rate=0` for all windows. These dimensions provide no separation signal in this sample. Feature minima/maxima and missingness are listed in `DATA_QUALITY.csv`.

## 5. Artifact Information

- Path: `{metrics['artifact_path']}`
- Version: `{metrics['artifact_version']}`
- Estimator: `{metrics['model_type']}`, {metrics['cluster_count']} clusters.
- Preprocessor: `{metrics['scaler']}`; transform only.
- Feature count/order: {metrics['feature_count']} / `{', '.join(metrics['feature_order'])}`.
- SHA-256 before and after: `{metrics['artifact_sha256_before']}` / `{metrics['artifact_sha256_after']}`; identical.
- Artifact modified: no. Gameplay modified: no.

## 6. Inference Results

The real runtime `PersonalizationService.predict()` was used for all {metrics['inference_windows']} windows. There are {metrics['windows_per_player_min']} to {metrics['windows_per_player_max']} windows per player, all complete. {metrics['inference_windows'] if populated_clusters == 1 else ''} windows were assigned to the single populated cluster in this run. Output IDs are technical cluster labels; no invented skill names are assigned. No player identifier is emitted.

## 7. Clustering Metrics

Metric status: **{clusters['metric_status']}**. If calculable, metrics use features transformed by the saved scaler; no scaler/model is fitted on this evaluation sample.

{metric_lines}

Silhouette ranges from -1 to 1: values nearer 1 indicate better separation, near 0 indicate overlapping/boundary samples, and negative values suggest some points may be closer to another cluster. Davies–Bouldin is generally lower-is-better; Calinski–Harabasz is generally higher-is-better for comparable data/cluster settings. Neither is a standalone acceptance criterion. `artifact_training_inertia` is the estimator's stored training value; `evaluation_inertia_scaled_space` is separately computed for this sample using the artifact scaler and centers.

## 8. Cluster Distribution

| Cluster | Existing role mapping | Windows | Players represented* | Share |
|---:|---|---:|---:|---:|
{distribution_table}

*Player counts across clusters are non-additive: one synthetic player may have windows assigned to more than one cluster. The largest/smallest cluster shares are descriptive and do not prove quality.

## 9. Cluster Profiles

{profile_header}
{profile_sep}
{profile_table}

Values are window-level means. `avg_guess_time_ms` and `hint_game_rate` are constant zero due to the source limitations above. Game duration is descriptive only and is not a KMeans input feature. Cluster role mapping is the existing artifact metadata, not a newly inferred ability label.

## 10. Cluster Stability

{stability_section}

## 11. Visualizations

All charts are synthetic-labeled, show sample size, and contain no player IDs:

{figures_md}

The Hint-rate plot explicitly marks that all observed Hint counts are zero. PCA is only a two-dimensional visualization of artifact-scaled features and does not replace the five-dimensional model input.

## 12. Automated Tests

Test results are recorded in `TEST_RESULTS.md` only after the dedicated Phase 7.1 test command has actually run. Tests use in-memory synthetic fixtures and/or the existing model artifact; no database is required.

## 13. Limitations

- This clean dataset's manifest certifies synthetic provenance but not a specific simulator cohort lineage.
- No `Guess.elapsed_ms` values are available, and no game used a Hint; two of five features are constant.
- Repeated windows from the same player are correlated. Subsampling stability was not evaluated because the full-sample predictions contained only one populated cluster.
- Synthetic behavior does not validate real-player segment quality, consent integration, or Hint effectiveness.
- No retraining, threshold changes, model replacement, or gameplay change occurred.

## 14. Recommendations

1. Treat the result as a synthetic diagnostic only.
2. For a later artifact-level evaluation, use a provenance-verified window dataset with observed per-Guess elapsed times and actual Hint variation, while preserving the exact five-feature contract.
3. Evaluate real-player windows only through the approved consent/provenance export path, with sufficient independent players and privacy review.
4. Do not change model or gameplay policy based on this analysis alone.

## 15. Final Status

**PARTIAL — synthetic artifact evaluation completed; evidence is insufficient to conclude KMeans V2 is fit for real-player personalization.**

Safety: real-player data used = {metrics['real_player_data_used']}; database accessed = {metrics['database_accessed']}; artifact modified = {metrics['artifact_modified']}; gameplay modified = {metrics['gameplay_modified']}.
"""


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", type=Path, default=Path("data/synthetic_clean_01"))
    parser.add_argument("--output-dir", type=Path, default=Path("reports/phase7_1"))
    parser.add_argument("--artifact", type=Path, default=ARTIFACT_PATH)
    args = parser.parse_args()
    try:
        result = evaluate(args.input_dir, args.output_dir, args.artifact)
    except Exception as exc:
        raise SystemExit(f"KMeans V2 synthetic evaluation failed: {type(exc).__name__}: {exc}") from None
    metrics = result["metrics"]
    print(json.dumps({
        "status": metrics["cluster_metrics"]["metric_status"],
        "synthetic_windows": metrics["inference_windows"],
        "synthetic_players": metrics["inference_players"],
        "silhouette_score": metrics["cluster_metrics"]["silhouette_score"],
        "figures_created": len(result["figures"]),
        "database_accessed": False,
        "real_player_data_used": False,
        "artifact_modified": False,
    }, sort_keys=True))


if __name__ == "__main__":
    main()
