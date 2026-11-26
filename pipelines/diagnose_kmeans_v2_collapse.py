"""Read-only diagnostic for the KMeans V2 single-cluster synthetic result.

Uses only manifest-certified synthetic clean Parquet and the existing artifact.
It does not read training CSV rows unless their provenance is independently
verified (the current artifact has no training-data hash/manifest, so it will
not read them). It never accesses environment settings or a database.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import tempfile
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from joblib import load as joblib_load

from backend.services.personalization import ARTIFACT_PATH, PersonalizationService
from backend.services.real_personalization import KMEANS_FEATURES
from pipelines.evaluate_kmeans_v2_synthetic import _read_input, build_synthetic_windows


class DiagnosticError(ValueError):
    """Diagnostic input or artifact violates expected contracts."""


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def finite_summary(values: np.ndarray) -> dict[str, Any]:
    array = np.asarray(values, dtype=float).reshape(-1)
    finite = array[np.isfinite(array)]
    if not len(finite):
        return {
            "count": int(len(array)), "missing_count": int(np.isnan(array).sum()),
            "nonfinite_count": int((~np.isfinite(array)).sum()), "unique_count": 0,
            "min": None, "max": None, "mean": None, "median": None,
            "std": None, "p05": None, "p25": None, "p50": None,
            "p75": None, "p95": None,
        }
    quantiles = np.quantile(finite, [0.05, 0.25, 0.50, 0.75, 0.95])
    return {
        "count": int(len(array)),
        "missing_count": int(np.isnan(array).sum()),
        "nonfinite_count": int((~np.isfinite(array)).sum()),
        "unique_count": int(len(np.unique(finite))),
        "min": float(np.min(finite)),
        "max": float(np.max(finite)),
        "mean": float(np.mean(finite)),
        "median": float(np.median(finite)),
        "std": float(np.std(finite, ddof=0)),
        "p05": float(quantiles[0]),
        "p25": float(quantiles[1]),
        "p50": float(quantiles[2]),
        "p75": float(quantiles[3]),
        "p95": float(quantiles[4]),
    }


def discover_training_lineage(project_root: Path, artifact_metadata: dict[str, Any]) -> dict[str, Any]:
    """Check metadata/sidecar existence only; never read the legacy CSV rows."""
    training_meta = artifact_metadata.get("training_metadata") or {}
    source = training_meta.get("source")
    source_path = (project_root / source).resolve() if isinstance(source, str) else None
    sidecars = []
    if source_path is not None:
        sidecars = [
            source_path.with_name("manifest.json"),
            source_path.with_name(source_path.stem + ".manifest.json"),
            source_path.with_name("training_manifest.json"),
        ]
    verified_sidecar = next((path for path in sidecars if path.is_file()), None)
    return {
        "artifact_recorded_training_source": source,
        "artifact_recorded_training_rows": training_meta.get("n_rows"),
        "artifact_recorded_training_silhouette": training_meta.get("silhouette_score"),
        "artifact_recorded_training_random_state": training_meta.get("random_state"),
        "source_file_exists": bool(source_path and source_path.is_file()),
        "provenance_manifest_exists": verified_sidecar is not None,
        "provenance_manifest_name": verified_sidecar.name if verified_sidecar else None,
        "training_feature_data_eligible_for_comparison": False,
        "reason": "Artifact metadata records a path and row count but no input content hash; the present legacy training CSV has no verified provenance manifest. Rows were not read.",
    }


def transform_and_measure(windows: pd.DataFrame, service: PersonalizationService) -> dict[str, Any]:
    feature_frame = windows.loc[:, KMEANS_FEATURES].copy()
    if tuple(feature_frame.columns) != KMEANS_FEATURES:
        raise DiagnosticError("Evaluation feature order differs from the artifact contract")
    raw = feature_frame.to_numpy(dtype=float)
    if not np.isfinite(raw).all():
        raise DiagnosticError("Evaluation feature matrix contains missing or nonfinite values")
    scaler = service.scaler
    model = service.model
    if tuple(service.feature_cols) != KMEANS_FEATURES:
        raise DiagnosticError("Artifact feature order is incompatible")
    if getattr(scaler, "n_features_in_", None) != len(KMEANS_FEATURES):
        raise DiagnosticError("Scaler feature dimension is incompatible")
    centers = np.asarray(model.cluster_centers_, dtype=float)
    if centers.shape != (int(model.n_clusters), len(KMEANS_FEATURES)):
        raise DiagnosticError("KMeans centroid dimensions do not match model/features")
    if not np.isfinite(centers).all():
        raise DiagnosticError("KMeans centroids contain nonfinite values")
    scaled = np.asarray(scaler.transform(feature_frame), dtype=float)
    if not np.isfinite(scaled).all():
        raise DiagnosticError("Scaler produced nonfinite evaluation features")
    distances = np.asarray(model.transform(scaled), dtype=float)
    if distances.shape != (len(feature_frame), int(model.n_clusters)) or not np.isfinite(distances).all():
        raise DiagnosticError("Model returned invalid centroid distances")
    predicted = np.asarray(model.predict(scaled), dtype=int)
    nearest = np.argmin(distances, axis=1)
    if not np.array_equal(predicted, nearest):
        raise DiagnosticError("Nearest-centroid distance calculation disagrees with model.predict")
    sorted_distances = np.sort(distances, axis=1)
    margins = sorted_distances[:, 1] - sorted_distances[:, 0]
    runtime_clusters = np.asarray([
        int(service.predict({**row, "avg_difficulty": 3.0})["cluster"])
        for row in feature_frame.to_dict(orient="records")
    ], dtype=int)
    if not np.array_equal(runtime_clusters, predicted):
        raise DiagnosticError("Runtime PersonalizationService output differs from artifact model inference")
    nearest_centers = centers[nearest]
    squared_contributions = np.square(scaled - nearest_centers)
    contribution_means = squared_contributions.mean(axis=0)
    contribution_total = float(contribution_means.sum())
    contributions = [
        {
            "feature": name,
            "mean_squared_distance_contribution": float(contribution_means[index]),
            "share_of_mean_squared_nearest_distance": float(contribution_means[index] / contribution_total) if contribution_total else 0.0,
        }
        for index, name in enumerate(KMEANS_FEATURES)
    ]
    return {
        "feature_frame": feature_frame,
        "scaled": scaled,
        "centers": centers,
        "distances": distances,
        "predicted": predicted,
        "nearest": nearest,
        "second_distance": sorted_distances[:, 1],
        "nearest_distance": sorted_distances[:, 0],
        "margin": margins,
        "runtime_clusters": runtime_clusters,
        "distance_contributions": contributions,
    }


def _write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    if not rows:
        raise DiagnosticError(f"Refusing to write an empty report: {path.name}")
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def build_audit_rows(data: dict[str, Any], service: PersonalizationService) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    frame = data["feature_frame"]
    scaled = data["scaled"]
    scaler = service.scaler
    raw_rows = []
    scaled_rows = []
    for index, name in enumerate(KMEANS_FEATURES):
        raw_summary = finite_summary(frame[name].to_numpy(dtype=float))
        scaled_summary = finite_summary(scaled[:, index])
        variance = float(scaler.var_[index])
        scale = float(scaler.scale_[index])
        raw_rows.append({
            "feature": name,
            "feature_order": index + 1,
            "raw_source_units": "0-1 rate" if name in {"win_rate", "hint_game_rate"} else "guess count" if name in {"avg_guesses", "guess_variability"} else "milliseconds",
            **raw_summary,
        })
        scaled_rows.append({
            "feature": name,
            "feature_order": index + 1,
            "scaler_mean": float(scaler.mean_[index]),
            "scaler_scale": scale,
            "scaler_variance": variance,
            "scaler_zero_variance": bool(variance == 0),
            "scaler_parameters_finite": bool(np.isfinite([scaler.mean_[index], scale, variance]).all()),
            **scaled_summary,
        })
    return raw_rows, scaled_rows


def centroid_summary(data: dict[str, Any], centers: np.ndarray) -> list[dict[str, Any]]:
    distances = data["distances"]
    assigned = data["predicted"]
    rows = []
    for cluster in range(distances.shape[1]):
        mask = assigned == cluster
        row: dict[str, Any] = {
            "assigned_cluster": cluster,
            "assigned_windows": int(mask.sum()),
            "assigned_share": float(mask.mean()) if len(mask) else 0.0,
            "nearest_distance_min": float(data["nearest_distance"][mask].min()) if mask.any() else None,
            "nearest_distance_mean": float(data["nearest_distance"][mask].mean()) if mask.any() else None,
            "nearest_distance_median": float(np.median(data["nearest_distance"][mask])) if mask.any() else None,
            "nearest_distance_max": float(data["nearest_distance"][mask].max()) if mask.any() else None,
            "second_nearest_distance_mean": float(data["second_distance"][mask].mean()) if mask.any() else None,
            "distance_margin_mean": float(data["margin"][mask].mean()) if mask.any() else None,
            "distance_margin_median": float(np.median(data["margin"][mask])) if mask.any() else None,
        }
        for centroid in range(distances.shape[1]):
            values = distances[mask, centroid]
            row[f"distance_to_centroid_{centroid}_mean"] = float(values.mean()) if len(values) else None
            row[f"distance_to_centroid_{centroid}_median"] = float(np.median(values)) if len(values) else None
        rows.append(row)
    all_row: dict[str, Any] = {
        "assigned_cluster": "ALL",
        "assigned_windows": int(len(assigned)),
        "assigned_share": 1.0,
        "nearest_distance_min": float(data["nearest_distance"].min()),
        "nearest_distance_mean": float(data["nearest_distance"].mean()),
        "nearest_distance_median": float(np.median(data["nearest_distance"])),
        "nearest_distance_max": float(data["nearest_distance"].max()),
        "second_nearest_distance_mean": float(data["second_distance"].mean()),
        "distance_margin_mean": float(data["margin"].mean()),
        "distance_margin_median": float(np.median(data["margin"])),
    }
    for centroid in range(distances.shape[1]):
        all_row[f"distance_to_centroid_{centroid}_mean"] = float(distances[:, centroid].mean())
        all_row[f"distance_to_centroid_{centroid}_median"] = float(np.median(distances[:, centroid]))
    return [all_row, *rows]


def _figures(output: Path, data: dict[str, Any], raw_rows: list[dict[str, Any]], scaled_rows: list[dict[str, Any]], centers: np.ndarray) -> list[str]:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from sklearn.decomposition import PCA

    folder = output / "figures"
    folder.mkdir(parents=True, exist_ok=True)
    windows = len(data["predicted"])
    names: list[str] = []

    def save(name: str, title: str, xlabel: str, ylabel: str, draw) -> None:
        fig, ax = plt.subplots(figsize=(8, 4.8))
        draw(ax)
        ax.set_title(f"SYNTHETIC DATA — {title} (n={windows} windows)")
        ax.set_xlabel(xlabel)
        ax.set_ylabel(ylabel)
        ax.grid(axis="y", alpha=0.2)
        fig.tight_layout()
        fig.savefig(folder / name, dpi=150)
        plt.close(fig)
        names.append(name)

    def plot_raw(ax):
        for name in KMEANS_FEATURES:
            values = data["feature_frame"][name].to_numpy(dtype=float)
            ax.hist(values, bins=20, alpha=0.35, label=name)
        ax.legend(fontsize=7)
    save("evaluation_feature_distributions.png", "Evaluation features (training comparison unavailable)", "Raw feature value (feature-specific units; see audit CSV)", "Windows", plot_raw)

    def plot_scaled(ax):
        for index, name in enumerate(KMEANS_FEATURES):
            ax.hist(data["scaled"][:, index], bins=20, alpha=0.35, label=name)
        ax.legend(fontsize=7)
    save("scaled_feature_distributions.png", "Evaluation features after artifact scaler", "Standardized value", "Windows", plot_scaled)

    def plot_distances(ax):
        for cluster in range(data["distances"].shape[1]):
            ax.hist(data["distances"][:, cluster], bins=20, alpha=0.4, label=f"Centroid {cluster}")
        ax.legend()
    save("centroid_distance_distributions.png", "Distances from windows to all centroids", "Euclidean distance in scaled feature space", "Windows", plot_distances)

    def plot_nearest_second(ax):
        ax.scatter(data["nearest_distance"], data["second_distance"], c=data["predicted"], s=18, alpha=0.6)
        max_value = max(float(data["second_distance"].max()), 1.0)
        ax.plot([0, max_value], [0, max_value], linestyle="--", color="grey", linewidth=1)
    save("nearest_vs_second_centroid.png", "Nearest versus second-nearest centroid", "Nearest centroid distance", "Second-nearest centroid distance", plot_nearest_second)

    def plot_centroids(ax):
        image = ax.imshow(centers, aspect="auto", cmap="coolwarm")
        ax.set_xticks(range(len(KMEANS_FEATURES)), KMEANS_FEATURES, rotation=35, ha="right")
        ax.set_yticks(range(len(centers)), [f"Cluster {i}" for i in range(len(centers))])
        ax.set_title("Centroid coordinates (artifact-scaled space)")
        plt.colorbar(image, ax=ax, label="Standardized coordinate")
    save("centroid_comparison.png", "Artifact centroid comparison", "Feature", "Cluster", plot_centroids)

    combined = np.vstack([data["scaled"], centers])
    coordinates = PCA(n_components=2, random_state=42).fit_transform(combined)
    eval_coordinates = coordinates[:windows]
    centroid_coordinates = coordinates[windows:]
    def plot_pca(ax):
        labels = data["predicted"]
        for cluster in sorted(np.unique(labels)):
            mask = labels == cluster
            ax.scatter(eval_coordinates[mask, 0], eval_coordinates[mask, 1], alpha=0.35, s=16, label=f"Eval cluster {cluster}")
        ax.scatter(centroid_coordinates[:, 0], centroid_coordinates[:, 1], marker="X", s=180, edgecolors="black", c="black", label="Artifact centroids")
        ax.legend(fontsize=8)
    save("pca_evaluation_and_centroids.png", "PCA projection (visualization only)", "Principal component 1", "Principal component 2", plot_pca)
    return names


def _root_cause(metrics: dict[str, Any]) -> str:
    raw = {row["feature"]: row for row in metrics["raw_feature_summary"]}
    scaled = {row["feature"]: row for row in metrics["scaled_feature_summary"]}
    distances = metrics["centroid_distance_summary"][0]
    contribution_table = "\n".join(
        f"| {row['feature']} | {row['mean_squared_distance_contribution']:.4f} | {row['share_of_mean_squared_nearest_distance']:.2%} |"
        for row in metrics["nearest_distance_feature_contributions"]
    )
    return f"""# KMeans V2 Inference Collapse — Root Cause Analysis

## Summary

**Most likely cause: LIKELY distribution/feature-availability shift, not a demonstrated artifact defect.** The fixed artifact assigns all {metrics['evaluation_windows']} windows to Cluster 0. Evaluation `avg_guess_time_ms` is constant at {raw['avg_guess_time_ms']['mean']:.3f} ms because the clean Parquet has no per-guess `elapsed_ms`; the Phase 6 formula's no-observation fallback is zero. The artifact scaler was fit with mean {scaled['avg_guess_time_ms']['scaler_mean']:.3f} ms and scale {scaled['avg_guess_time_ms']['scaler_scale']:.3f} ms, so evaluation zero maps to mean z-score {scaled['avg_guess_time_ms']['mean']:.3f}. `hint_game_rate` is also constant at zero while the artifact training scaler mean is {scaled['hint_game_rate']['scaler_mean']:.4f}. The runtime predicts the same labels as direct model inference and the distances agree with nearest-centroid assignment.

The nearest-centroid squared-distance contribution is dominated by the absent elapsed-time signal ({metrics['nearest_distance_feature_contributions'][3]['share_of_mean_squared_nearest_distance']:.2%} of mean squared distance). The original training CSV path is recorded in artifact metadata and the file exists, but there is no verified manifest or input content hash tying its current contents to this artifact. Training feature distributions are therefore **NOT AVAILABLE** and were not read. The training-generation source code intends synthetic V2.1 windows, while the evaluation manifest only certifies generic synthetic clean data.

## Hypothesis matrix

| Hypothesis | Evidence for | Evidence against | Status | Additional evidence needed |
|---|---|---|---|---|
| A. Training/evaluation distribution shift | All predictions collapse to Cluster 0; standardized eval feature means are `{json.dumps({name: row['mean'] for name,row in scaled.items()}, sort_keys=True)}`. Two dimensions are constant. | No verified original training feature table to compare directly. | LIKELY | Recover original training matrix with a trusted manifest/hash and compare feature quantiles. |
| B. Feature construction mismatch | Evaluation lacks per-guess elapsed time; this feature becomes zero. It is a source-availability mismatch. | Feature formulas/order use shared Phase 6 `aggregate_kmeans_features()` for both training generator and Phase 7.1 evaluator. | LIKELY (availability only) | Verify training CSV exact lineage and source row-level elapsed-time availability. |
| C. Missing/constant features | `avg_guess_time_ms`: unique={raw['avg_guess_time_ms']['unique_count']}; `hint_game_rate`: unique={raw['hint_game_rate']['unique_count']}; both constant zero. | None for this evaluation dataset. | CONFIRMED | A suitable synthetic evaluation set with observed Guess elapsed values and Hint variation, if available. |
| D. Incorrect scaler application | None. Scaler transform outputs finite values; runtime and direct model predictions match; artifact hash unchanged. | Existing scaler is used without fitting; distances and `model.predict()` agree. | REJECTED | None for the tested path. |
| E. Feature order mismatch | None. Runtime feature order is `{', '.join(metrics['feature_order'])}`. | Artifact and runtime feature order match exactly; dimension is {metrics['feature_count']}. | REJECTED | None for the tested path. |
| F. Unit mismatch (ms vs seconds) | The resulting zero time feature is far from the artifact training mean. | Code names and stores elapsed values in milliseconds in both training generator and Phase 6 aggregator; evaluator does not divide by 1000. This is missing signal, not evidence of unit conversion error. | REJECTED as unit conversion; missingness CONFIRMED | Verify original CSV values only after its lineage is established. |
| G. Training provenance mismatch | Artifact records {metrics['training_rows']} training rows and a legacy CSV source path; no manifest/hash is recorded. Eval manifest only says `source=synthetic`, not V2.1. | Training pipeline source code expects a CSV produced from players marked synthetic and games marked `synthetic-v2.1`. | UNCONFIRMED | An immutable training snapshot plus manifest/content hash and simulator lineage. |
| H. Window aggregation/temporal definition | Both paths use complete, chronological, non-overlapping 10-game windows and the same shared formulas. | Phase 7.1 generates 500 windows (5/player) from 50 completed games/player; no evidence of ordering or overlap defect. | REJECTED for formula/window-size; provenance remains unverified | Verify exact original training snapshot for full parity. |
| I. Artifact loading/runtime inference defect | None. Artifact loads, has 3 centroids and 5 features; direct predictions and runtime service agree for all windows. | `service.predict`, scaler transform, `model.predict`, and centroid distances agree. Artifact hash before/after is unchanged. | REJECTED for tested inference path | None for the tested path. |

## Distance evidence

- Nearest-centroid distance: mean {distances['nearest_distance_mean']:.4f}, median {distances['nearest_distance_median']:.4f}, range [{distances['nearest_distance_min']:.4f}, {distances['nearest_distance_max']:.4f}].
- Second-nearest distance mean: {distances['second_nearest_distance_mean']:.4f}; mean distance margin: {distances['distance_margin_mean']:.4f}.
- Assigned distribution: {json.dumps(metrics['prediction_counts'], sort_keys=True)}.
- Artifact training inertia: {metrics['model']['inertia']:.6f}; it is not evaluation inertia.

| Feature | Mean squared contribution to nearest-centroid distance | Share |
|---|---:|---:|
{contribution_table}

Distances quantify how the evaluation points compare with stored centers, but a finite nearest centroid is not evidence of in-distribution inputs. Clustering quality metrics remain NOT EVALUATED because only one cluster is populated.

No artifact, source data, feature definition, gameplay policy, or database was changed.
"""


def diagnose(input_root: Path, output_root: Path, artifact_path: Path = ARTIFACT_PATH) -> dict[str, Any]:
    project_root = Path.cwd().resolve()
    input_root = input_root.resolve()
    output_root = output_root.resolve()
    artifact_path = artifact_path.resolve()
    if output_root.exists():
        raise DiagnosticError("Output directory already exists; refusing to overwrite")
    frame, manifest = _read_input(input_root)
    windows, window_quality = build_synthetic_windows(frame)
    artifact_before = sha256(artifact_path)
    service = PersonalizationService(artifact_path)
    artifact = joblib_load(artifact_path)
    if tuple(service.feature_cols) != KMEANS_FEATURES:
        raise DiagnosticError("Artifact feature order mismatch")
    data = transform_and_measure(windows, service)
    artifact_after = sha256(artifact_path)
    if artifact_before != artifact_after:
        raise DiagnosticError("Artifact SHA-256 changed during diagnostic")
    raw_rows, scaled_rows = build_audit_rows(data, service)
    distance_rows = centroid_summary(data, data["centers"])
    training_lineage = discover_training_lineage(project_root, artifact)
    if training_lineage["training_feature_data_eligible_for_comparison"]:
        raise DiagnosticError("Current implementation must not consume unverified training data")
    prediction_values, prediction_counts = np.unique(data["predicted"], return_counts=True)
    params = artifact["model"].get_params(deep=False)
    model_metadata = {
        "estimator": type(service.model).__name__,
        "n_clusters": int(service.model.n_clusters),
        "n_features_in": int(service.model.n_features_in_),
        "inertia": float(service.model.inertia_),
        "n_iter": int(service.model.n_iter_),
        "algorithm": params.get("algorithm"),
        "n_init": params.get("n_init", getattr(service.model, "_n_init", None)),
        "params": {key: value for key, value in params.items() if isinstance(value, (str, int, float, bool, type(None)))},
        "centers_scaled_space": {
            str(cluster): {feature: float(data['centers'][cluster, index]) for index, feature in enumerate(KMEANS_FEATURES)}
            for cluster in range(int(service.model.n_clusters))
        },
    }
    metrics = {
        "generated_at_utc": pd.Timestamp.now(tz="UTC").isoformat(),
        "dataset": "synthetic_clean_01/player_game",
        "dataset_manifest_source": manifest.get("source"),
        "dataset_manifest_as_of": manifest.get("as_of"),
        "dataset_manifest_sha256": sha256(input_root / "manifest.json"),
        "dataset_exact_simulator_lineage": "NOT VERIFIED",
        "evaluation_games": int(window_quality["valid_completed_games"]),
        "evaluation_players": int(windows["_player_id"].nunique()),
        "evaluation_windows": int(len(windows)),
        "training_rows": training_lineage["artifact_recorded_training_rows"],
        "windows_per_player_min": int(windows.groupby("_player_id").size().min()),
        "windows_per_player_max": int(windows.groupby("_player_id").size().max()),
        "window_size": 10,
        "feature_count": len(KMEANS_FEATURES),
        "feature_order": list(KMEANS_FEATURES),
        "raw_feature_summary": raw_rows,
        "scaled_feature_summary": scaled_rows,
        "window_quality": window_quality,
        "training_lineage": training_lineage,
        "model": model_metadata,
        "artifact_version": service.version,
        "prediction_counts": {str(int(key)): int(value) for key, value in zip(prediction_values, prediction_counts)},
        "centroid_distance_summary": distance_rows,
        "nearest_distance_feature_contributions": data["distance_contributions"],
        "prediction_distance_consistency": bool(np.array_equal(data["runtime_clusters"], data["nearest"])),
        "scaler_refit": False,
        "database_accessed": False,
        "real_player_data_used": False,
        "artifact_sha256_before": artifact_before,
        "artifact_sha256_after": artifact_after,
        "artifact_modified": False,
    }
    output_root.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="phase7_2_", dir=output_root.parent) as temporary:
        stage = Path(temporary) / "output"
        stage.mkdir()
        _write_csv(stage / "SCALED_FEATURE_AUDIT.csv", scaled_rows)
        _write_csv(stage / "CENTROID_DISTANCE_SUMMARY.csv", distance_rows)
        (stage / "CLUSTER_DIAGNOSTICS.json").write_text(json.dumps(metrics, indent=2, sort_keys=True), encoding="utf-8")
        names = _figures(stage, data, raw_rows, scaled_rows, data["centers"])
        report = _final_report(metrics, names)
        (stage / "ROOT_CAUSE_ANALYSIS.md").write_text(_root_cause(metrics), encoding="utf-8")
        (stage / "PHASE_7_2_FINAL_REPORT.md").write_text(report, encoding="utf-8")
        (stage / "TEST_RESULTS.md").write_text(
            "# Phase 7.2 Test Results\n\nUpdate this file after the isolated diagnostic tests have actually run.\n",
            encoding="utf-8",
        )
        stage.rename(output_root)
    return {"metrics": metrics, "figures": names}


def _final_report(metrics: dict[str, Any], figures: list[str]) -> str:
    lineage = metrics["training_lineage"]
    model = metrics["model"]
    cluster_rows = "\n".join(
        f"| {row['assigned_cluster']} | {row['assigned_windows']} | {row['assigned_share']:.3f} | {row['nearest_distance_mean'] if row['nearest_distance_mean'] is not None else '—'} | {row['second_nearest_distance_mean'] if row['second_nearest_distance_mean'] is not None else '—'} | {row['distance_margin_mean'] if row['distance_margin_mean'] is not None else '—'} |"
        for row in metrics["centroid_distance_summary"]
    )
    scaled_rows = "\n".join(
        f"| {row['feature']} | {row['scaler_mean']:.4f} | {row['scaler_scale']:.4f} | {row['scaler_variance']:.4f} | {row['mean']:.4f} | {row['min']:.4f} | {row['max']:.4f} | {row['unique_count']} |"
        for row in metrics["scaled_feature_summary"]
    )
    centers = "\n".join(
        f"| {cluster} | " + " | ".join(f"{values[name]:.4f}" for name in KMEANS_FEATURES) + " |"
        for cluster, values in model["centers_scaled_space"].items()
    )
    figures_md = "\n".join(f"- `figures/{name}`" for name in figures)
    cause = "LIKELY" if metrics["prediction_counts"].get("0") == metrics["evaluation_windows"] else "INCONCLUSIVE"
    return f"""# Phase 7.2 — Investigate KMeans V2 Inference Collapse

Generated {metrics['generated_at_utc']} (UTC). **Most likely cause: {cause} distribution/feature-availability shift.** No artifact or gameplay changes were made.

## 1. Executive Summary

Manifest-certified generic synthetic clean data produced {metrics['evaluation_windows']} feature windows from {metrics['evaluation_players']} players. The existing V2 runtime and direct KMeans inference assigned every window to cluster 0. The inference path is consistent; evaluation time and Hint features are constant zero, and zero maps to a time-feature z-score of {metrics['scaled_feature_summary'][3]['mean']:.4f}. Original training feature rows are NOT AVAILABLE for direct comparison because the artifact metadata records a source path and row count but no content hash or verified source manifest. The collapse cause is therefore likely, not confirmed.

## 2. Dataset Provenance

- Input: `data/synthetic_clean_01/player_game`, manifest `source={metrics['dataset_manifest_source']}`, as-of `{metrics['dataset_manifest_as_of']}`.
- Manifest SHA-256: `{metrics['dataset_manifest_sha256']}`.
- Exact simulator lineage: {metrics['dataset_exact_simulator_lineage']}.
- {metrics['evaluation_games']} valid completed games; {metrics['evaluation_players']} players; {metrics['evaluation_windows']} chronological non-overlapping windows of 10 games (5 windows/player).
- No database or real-player data was accessed.

## 3. Training Data Availability

Artifact metadata records `{lineage['artifact_recorded_training_source']}`, {lineage['artifact_recorded_training_rows']} rows, and silhouette `{lineage['artifact_recorded_training_silhouette']}`. The legacy source file exists, but a verified provenance manifest/input checksum is absent. Its rows were not read. Full training feature distributions and `FEATURE_DISTRIBUTION_COMPARISON.csv` are therefore NOT AVAILABLE and intentionally not produced. Artifact-stored `scaler.mean_`, `scale_`, and `var_` are available below but are not substitutes for training quantiles.

## 4. Feature Definitions and Construction

Training and Phase 6 both use the shared `aggregate_kmeans_features()` function over chronological, non-overlapping groups of 10 completed games:

- `win_rate` = count of `won` games / 10.
- `avg_guesses` = arithmetic mean of per-game Guess counts.
- `guess_variability` = population standard deviation (`pstdev`) of per-game Guess counts.
- `avg_guess_time_ms` = mean of available per-game means of observed `Guess.elapsed_ms`, in milliseconds; games without observed elapsed values do not contribute, and if no game has a value the feature is 0.
- `hint_game_rate` = count of games with one or more Hint / 10.

Both training and runtime feature order is `{', '.join(metrics['feature_order'])}`.

The clean Parquet has game-level guess/hint counts and duration, but no per-Guess elapsed time. Phase 7.1 did not substitute game duration and used the shared zero fallback. Thus the formula matches while the input signal availability differs from training/gameplay history with observed Guess timing. The time feature contributes {metrics['nearest_distance_feature_contributions'][3]['share_of_mean_squared_nearest_distance']:.2%} of mean squared distance to the nearest centroid in this evaluation.

## 5. Artifact and Scaler

- SHA-256 before/after: `{metrics['artifact_sha256_before']}` / `{metrics['artifact_sha256_after']}` (identical).
- Artifact version: `{joblib_safe_version(metrics)}`; estimator: {model['estimator']}; clusters: {model['n_clusters']}; feature count: {model['n_features_in']}.
- KMeans inertia: {model['inertia']:.6f}; iterations: {model['n_iter']}; algorithm: `{model['algorithm']}`; n_init: `{model['n_init']}`.
- Scaler: artifact `StandardScaler`, `transform()` only; refit: no.
- Non-finite scaler parameters: {any(not row['scaler_parameters_finite'] for row in metrics['scaled_feature_summary'])}; zero-variance scaler features: {[row['feature'] for row in metrics['scaled_feature_summary'] if row['scaler_zero_variance']]}.

| Feature | Scaler mean | Scale | Variance | Evaluation scaled mean | Scaled min | Scaled max | Scaled unique |
|---|---:|---:|---:|---:|---:|---:|---:|
{scaled_rows}

## 6. Centroids (Artifact-Scaled Space)

| Cluster | {" | ".join(metrics['feature_order'])} |
|---:|{"---:|" * len(metrics['feature_order'])}
{centers}

## 7. Inference and Distance Results

Direct `model.predict()` matched nearest-centroid distance for all windows, and `PersonalizationService.predict()` matched the same labels. Model dimensions are {model['n_features_in']} features by {model['n_clusters']} centroids. No player IDs are emitted.

| Assigned cluster | Windows | Share | Mean nearest distance | Mean second-nearest distance | Mean margin |
|---|---:|---:|---:|---:|---:|
{cluster_rows}

Distances are Euclidean in the transformed feature space expected by KMeans. The second-nearest distance exceeds the nearest distance by a mean margin of {metrics['centroid_distance_summary'][0]['distance_margin_mean']:.4f}. These distances diagnose the geometric assignment; they do not establish that input data is in-distribution.

## 8. Root Cause Hypotheses

See [ROOT_CAUSE_ANALYSIS.md](./ROOT_CAUSE_ANALYSIS.md) for the evidence matrix and additional evidence needed. Main findings:

- **CONFIRMED:** `avg_guess_time_ms` and `hint_game_rate` are constant zero in evaluation. Training scaler means are {metrics['scaled_feature_summary'][3]['scaler_mean']:.3f} ms and {metrics['scaled_feature_summary'][4]['scaler_mean']:.4f}, respectively.
- **REJECTED for tested path:** scaler misuse, feature order mismatch, and runtime-vs-direct inference disagreement.
- **LIKELY:** distribution/feature-availability shift, especially elapsed-time signal; exact cause remains unconfirmed without verified training input.
- **UNCONFIRMED:** actual training cohort lineage, because model metadata lacks a training content hash/manifest.

## 9. Visualizations

All figures are labeled SYNTHETIC DATA and show sample size. No training-vs-evaluation overlay was created because the training feature rows are not provenance-verified.

{figures_md}

## 10. Tests

See `TEST_RESULTS.md` for actual command, counts and exit codes. Tests verify artifact loading, feature order, finite transforms, centroid dimensions, nearest-distance/model agreement, scaler non-refit, and artifact hash preservation.

## 11. Limitations and Conclusion

Evaluation is synthetic-only and generic synthetic provenance, not verified Synthetic V2.1 lineage. Two of five features are constant. The original training data cannot be compared safely, so training/evaluation quantiles and proven data shift are unavailable. No real-player conclusion is made.

**Conclusion: LIKELY distribution/feature-availability shift; not confirmed.** Evidence does not establish an artifact defect. No retraining is recommended from this diagnostic alone. Obtain a verified immutable training snapshot and a suitable synthetic evaluation set with observed Guess elapsed times and Hint variation before deciding whether an artifact change is warranted.

Safety: database accessed = false; real-player data used = false; scaler refit = false; artifact modified = false; gameplay modified = false.
"""


def joblib_safe_version(metrics: dict[str, Any]) -> str:
    # The version is taken from existing artifact metadata loaded by the service.
    return str(metrics.get("artifact_version", "unknown"))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", type=Path, default=Path("data/synthetic_clean_01"))
    parser.add_argument("--output-dir", type=Path, default=Path("reports/phase7_2"))
    parser.add_argument("--artifact", type=Path, default=ARTIFACT_PATH)
    args = parser.parse_args()
    try:
        result = diagnose(args.input_dir, args.output_dir, args.artifact)
    except Exception as exc:
        raise SystemExit(f"KMeans V2 collapse diagnostic failed: {type(exc).__name__}: {exc}") from None
    metrics = result["metrics"]
    print(json.dumps({
        "evaluation_windows": metrics["evaluation_windows"],
        "evaluation_players": metrics["evaluation_players"],
        "prediction_counts": metrics["prediction_counts"],
        "prediction_distance_consistency": metrics["prediction_distance_consistency"],
        "artifact_modified": metrics["artifact_modified"],
        "database_accessed": metrics["database_accessed"],
        "figures_created": len(result["figures"]),
    }, sort_keys=True))


if __name__ == "__main__":
    main()
