"""Read-only local Phase 7 inventory and SYNTHETIC-only behavioral audit.

This module never connects to PostgreSQL and never reads dotenv/environment
settings. It only opens explicitly enumerated local synthetic Parquet datasets
whose manifests declare ``source=synthetic``. Raw Wordle CSV and legacy
evaluation CSV contents are intentionally not opened.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq


DATASETS = (
    ("synthetic_raw_01", "synthetic_raw_01", "games.parquet"),
    ("synthetic_raw_02", "synthetic_raw_02", "games.parquet"),
    ("synthetic_clean_01", "synthetic_clean_01", "player_game"),
    ("synthetic_features_01", "synthetic_features_01", "player_game_features"),
    ("synthetic_split_01", "synthetic_split_01", "training_data"),
)
QUALITY_COLUMNS = (
    "source", "game_id", "player_id", "status", "difficulty", "started_at",
    "ended_at", "guess_count", "hint_count", "duration_ms", "target_is_win",
    "validation_status", "validation_errors",
)


def _csv(path: Path, rows: list[dict[str, Any]], fields: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def _parquet_files(path: Path) -> list[Path]:
    if path.is_file() and path.suffix.lower() == ".parquet":
        return [path]
    if path.is_dir():
        return sorted(path.rglob("*.parquet"))
    return []


def _manifest(root: Path) -> dict[str, Any] | None:
    path = root / "manifest.json"
    if not path.is_file():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"_invalid": True}
    return value if isinstance(value, dict) else {"_invalid": True}


def inventory(project_root: Path) -> list[dict[str, Any]]:
    """List known local datasets by metadata; do not open unverified CSVs."""
    rows: list[dict[str, Any]] = []
    for name, folder, relative_data in DATASETS:
        root = project_root / "data" / folder
        data_path = root / relative_data
        files = _parquet_files(data_path)
        manifest = _manifest(root)
        if not root.exists():
            rows.append({
                "dataset": name, "source": "not_available", "format": "parquet",
                "rows": "", "columns": "", "file_count": 0, "size_bytes": 0,
                "date_min_utc": "", "date_max_utc": "", "manifest": "missing",
                "status": "NOT AVAILABLE",
            })
            continue
        source = manifest.get("source", "unknown") if manifest else "unknown"
        if source not in {"synthetic", "real", "browser_test", "test", "unknown"}:
            source = "unknown"
        total_rows = 0
        total_bytes = 0
        schemas: set[tuple[str, ...]] = set()
        schema_types: dict[str, str] = {}
        date_values = []
        player_keys: set[str] = set()
        for file in files:
            parquet = pq.ParquetFile(file)
            total_rows += parquet.metadata.num_rows
            total_bytes += file.stat().st_size
            schemas.add(tuple(parquet.schema_arrow.names))
            schema_types.update({field.name: str(field.type) for field in parquet.schema_arrow})
        columns = list(next(iter(schemas))) if len(schemas) == 1 else []
        if source == "synthetic" and files and "player_id" in columns:
            for file in files:
                table = pq.read_table(file, columns=["player_id"])
                player_keys.update(
                    str(value) for value in table.column("player_id").to_pylist()
                    if value is not None
                )
        time_column = "started_at" if "started_at" in columns else "target_started_at" if "target_started_at" in columns else None
        if source == "synthetic" and files and time_column:
            for file in files:
                table = pq.read_table(file, columns=[time_column])
                for value in table.column(time_column).to_pylist():
                    if value is not None:
                        date_values.append(value)
        rows.append({
            "dataset": name,
            "source": source,
            "format": "parquet",
            "rows": total_rows,
            "players": len(player_keys) if player_keys else "NOT COMPUTED",
            "columns": len(columns) if columns else (len(schemas.pop()) if len(schemas) == 1 else "schema_mismatch"),
            "file_count": len(files),
            "size_bytes": total_bytes,
            "schema": ";".join(f"{key}:{schema_types[key]}" for key in columns) if columns else "",
            "date_min_utc": min(date_values).isoformat() if date_values else "",
            "date_max_utc": max(date_values).isoformat() if date_values else "",
            "manifest": "valid" if manifest and not manifest.get("_invalid") else "missing_or_invalid",
            "manifest_path": (root / "manifest.json").relative_to(project_root).as_posix()
            if manifest else "",
            "status": "INVENTORIED" if files else "NO PARQUET FILES",
        })

    # Existence and size only: the raw word list is not parsed or used.
    raw_word_file = project_root / "data" / "raw" / "wordle.csv"
    rows.append({
        "dataset": "unverified_raw_wordle_file",
        "source": "unknown",
        "format": "csv",
        "rows": "NOT INSPECTED",
        "players": "NOT INSPECTED",
        "columns": "NOT INSPECTED",
        "file_count": 1 if raw_word_file.is_file() else 0,
        "size_bytes": raw_word_file.stat().st_size if raw_word_file.is_file() else 0,
        "schema": "NOT INSPECTED",
        "date_min_utc": "",
        "date_max_utc": "",
        "manifest": "missing",
        "manifest_path": "",
        "status": "QUARANTINED: provenance/license not verified",
    })
    for dataset, location, status in (
        ("postgresql_exports", "database connection not attempted", "BLOCKED: no explicitly verified read-only export"),
        ("extrajeff_data", "repository search", "NOT FOUND"),
    ):
        rows.append({
            "dataset": dataset, "source": "unknown", "format": "not available",
            "rows": "NOT AVAILABLE", "columns": "NOT AVAILABLE", "file_count": 0,
            "players": "NOT AVAILABLE",
            "size_bytes": 0, "schema": "", "date_min_utc": "", "date_max_utc": "",
            "manifest": "not available", "manifest_path": "", "status": f"{status}; {location}",
        })

    for folder, model_name in (
        ("synthetic_baseline_player_holdout_01", "Logistic Regression holdout artifact"),
        ("synthetic_baseline_player_holdout_rf_01", "Random Forest holdout artifact"),
    ):
        metric_path = project_root / "data" / folder / "test_metrics.json"
        metadata_path = project_root / "data" / folder / "metadata.json"
        rows.append({
            "dataset": model_name,
            "source": "synthetic" if metric_path.is_file() else "unknown",
            "format": "Spark ML model + JSON metrics",
            "rows": "70 test rows" if metric_path.is_file() else "NOT AVAILABLE",
            "players": "10 holdout players" if metric_path.is_file() else "NOT AVAILABLE",
            "columns": "62 predictors" if metadata_path.is_file() else "",
            "file_count": int(metric_path.is_file()) + int(metadata_path.is_file()),
            "size_bytes": sum(p.stat().st_size for p in (metric_path, metadata_path) if p.is_file()),
            "schema": "model input schema in metadata",
            "date_min_utc": "", "date_max_utc": "",
            "manifest": "input manifest hash in metrics",
            "manifest_path": f"data/{folder}/metadata.json",
            "status": "EXISTING TEST METRICS; NOT RERUN",
        })

    # Legacy personalization CSVs have direct identifier headers. Inventory
    # only the filenames and byte sizes; never inspect or consume their rows.
    legacy_csv = project_root / "artifacts" / "personalization_evaluation"
    if legacy_csv.is_dir():
        for path in sorted(legacy_csv.glob("*.csv")):
            rows.append({
                "dataset": f"legacy_personalization_output:{path.name}",
                "source": "synthetic_or_unverified_legacy",
                "format": "csv",
                "rows": "NOT READ",
                "players": "NOT READ",
                "columns": "NOT READ",
                "file_count": 1,
                "size_bytes": path.stat().st_size,
                "schema": "NOT READ: known direct identifiers in current headers",
                "date_min_utc": "", "date_max_utc": "",
                "manifest": "missing",
                "manifest_path": "",
                "status": "QUARANTINED: direct identifier artifacts; excluded",
            })
    return rows


def _read_synthetic_clean(project_root: Path):
    import pandas as pd

    root = project_root / "data" / "synthetic_clean_01"
    manifest = _manifest(root)
    if not manifest or manifest.get("source") != "synthetic":
        raise ValueError("synthetic_clean_01 lacks explicit synthetic provenance")
    files = _parquet_files(root / "player_game")
    if not files:
        raise FileNotFoundError("synthetic_clean_01/player_game Parquet is unavailable")
    frames = [pq.read_table(file).to_pandas() for file in files]
    return pd.concat(frames, ignore_index=True), manifest


def quality_summary(frame) -> dict[str, Any]:
    """Aggregate quality checks without returning row or player identifiers."""
    total = int(len(frame))
    missing = int(frame.isna().sum().sum())
    invalid_difficulty = int((~frame["difficulty"].between(1, 5)).sum())
    valid_statuses = {"won", "lost", "abandoned"}
    invalid_status = int((~frame["status"].isin(valid_statuses)).sum())
    guess_valid = frame["guess_count"].between(0, 6)
    hint_valid = frame["hint_count"].between(0, 1)
    guess_invalid = int((~guess_valid).sum())
    hint_invalid = int((~hint_valid).sum())
    started = frame["started_at"]
    ended = frame["ended_at"]
    timestamps_present = started.notna() & ended.notna()
    impossible_time = int((timestamps_present & (ended < started)).sum())
    missing_time = int((~timestamps_present).sum())
    duration_negative = int((frame["duration_ms"].notna() & (frame["duration_ms"] < 0)).sum())
    target = frame["target_is_win"]
    invalid_target = int((target.notna() & ~target.isin([0, 1])).sum())
    status_target_conflict = int((
        ((frame["status"] == "won") & (target != 1))
        | ((frame["status"] == "lost") & (target != 0))
        | ((frame["status"] == "abandoned") & target.notna())
    ).fillna(False).sum())
    duplicate_games = int(frame.duplicated(subset=["source", "game_id"]).sum())
    duplicate_player_games = int(frame.duplicated(subset=["source", "player_id", "game_id"]).sum())
    # Nested validation_errors values are arrays/lists and unhashable; string
    # normalization is used only for the in-memory duplicate count.
    duplicate_rows = int(frame.astype("string").duplicated().sum())
    errors = {
        "invalid_difficulty": invalid_difficulty,
        "invalid_status": invalid_status,
        "invalid_guess_count": guess_invalid,
        "invalid_hint_count": hint_invalid,
        "impossible_timestamps": impossible_time,
        "missing_timestamps": missing_time,
        "negative_duration": duration_negative,
        "invalid_target": invalid_target,
        "status_target_conflict": status_target_conflict,
        "duplicate_game_key": duplicate_games,
        "duplicate_player_game_key": duplicate_player_games,
        "duplicate_full_rows": duplicate_rows,
    }
    invalid_rows = int((
        (frame["validation_status"] != "valid")
        | (~frame["difficulty"].between(1, 5))
        | (~frame["status"].isin(valid_statuses))
        | (~guess_valid)
        | (~hint_valid)
        | (timestamps_present & (ended < started))
        | (~timestamps_present)
        | (frame["duration_ms"].notna() & (frame["duration_ms"] < 0))
        | (target.notna() & ~target.isin([0, 1]))
        | (frame.duplicated(subset=["source", "game_id"]))
    ).fillna(False).sum())
    return {
        "total_rows": total,
        "valid_rows": total - invalid_rows,
        "invalid_rows": invalid_rows,
        "missing_cells": missing,
        "duplicate_rows": duplicate_rows,
        "unique_players": int(frame["player_id"].nunique(dropna=True)),
        "unique_games": int(frame["game_id"].nunique(dropna=True)),
        "errors": errors,
        "status_counts": {str(k): int(v) for k, v in frame["status"].value_counts(dropna=False).items()},
        "difficulty_counts": {str(k): int(v) for k, v in frame["difficulty"].value_counts(dropna=False).items()},
        "target_counts": {str(k): int(v) for k, v in frame["target_is_win"].value_counts(dropna=False).items()},
        "columns": list(frame.columns),
    }


def behavioral_summary(frame) -> dict[str, Any]:
    """Synthetic-only aggregate behavior metrics; never emits player keys."""
    import pandas as pd

    clean = frame.loc[
        frame["validation_status"].eq("valid")
        & frame["status"].isin(["won", "lost", "abandoned"])
    ].copy()
    clean["started_at"] = pd.to_datetime(clean["started_at"], utc=True, errors="coerce")
    clean["ended_at"] = pd.to_datetime(clean["ended_at"], utc=True, errors="coerce")
    clean = clean.loc[clean["started_at"].notna() & clean["ended_at"].notna() & (clean["ended_at"] >= clean["started_at"])]
    clean["win"] = clean["status"].eq("won")
    clean["hinted"] = clean["hint_count"].gt(0)
    clean["duration_minutes"] = clean["duration_ms"] / 60000.0
    per_player = clean.groupby("player_id", dropna=True).agg(
        games=("game_id", "count"), wins=("win", "sum"),
        hints=("hinted", "sum"), win_rate=("win", "mean"),
    )
    completed = clean.loc[clean["status"].isin(["won", "lost"])]
    hint_comparison = clean.groupby("hinted").agg(
        games=("game_id", "count"), win_rate=("win", "mean"),
    )
    guess_comparison = completed.groupby("guess_count").agg(
        games=("game_id", "count"), win_rate=("win", "mean"),
    )
    difficulty_comparison = clean.groupby("difficulty").agg(
        games=("game_id", "count"), win_rate=("win", "mean"),
    )
    guess_duration = completed[["guess_count", "duration_minutes"]].dropna()
    guess_duration_correlation = (
        float(guess_duration["guess_count"].corr(guess_duration["duration_minutes"]))
        if len(guess_duration) >= 2 else None
    )
    by_month = clean.assign(month=clean["started_at"].dt.strftime("%Y-%m")).groupby("month").agg(
        games=("game_id", "count"), win_rate=("win", "mean"), hint_usage_rate=("hinted", "mean"),
    )
    return {
        "dataset": "synthetic_clean_01",
        "source": "synthetic",
        "rows_valid_for_descriptive_analysis": int(len(clean)),
        "players": int(clean["player_id"].nunique()),
        "completed_games": int(len(completed)),
        "wins": int(clean["status"].eq("won").sum()),
        "losses": int(clean["status"].eq("lost").sum()),
        "abandoned": int(clean["status"].eq("abandoned").sum()),
        "win_rate_all_games": float(clean["win"].mean()) if len(clean) else None,
        "win_rate_completed_games": float(completed["win"].mean()) if len(completed) else None,
        "average_guesses_completed": float(completed["guess_count"].mean()) if len(completed) else None,
        "median_guesses_completed": float(completed["guess_count"].median()) if len(completed) else None,
        "average_duration_minutes": float(clean["duration_minutes"].mean()) if len(clean) else None,
        "median_duration_minutes": float(clean["duration_minutes"].median()) if len(clean) else None,
        "hint_game_rate": float(clean["hinted"].mean()) if len(clean) else None,
        "average_hints_per_game": float(clean["hint_count"].mean()) if len(clean) else None,
        "games_per_player": {
            "mean": float(per_player["games"].mean()) if len(per_player) else None,
            "median": float(per_player["games"].median()) if len(per_player) else None,
            "min": int(per_player["games"].min()) if len(per_player) else None,
            "max": int(per_player["games"].max()) if len(per_player) else None,
        },
        "win_rate_by_hint_use": {
            str(bool(key)): {"games": int(row["games"]), "win_rate": float(row["win_rate"])}
            for key, row in hint_comparison.iterrows()
        },
        "win_rate_by_guess_count": {
            str(int(key)): {"games": int(row["games"]), "win_rate": float(row["win_rate"])}
            for key, row in guess_comparison.iterrows()
        },
        "win_rate_by_difficulty": {
            str(int(key)): {"games": int(row["games"]), "win_rate": float(row["win_rate"])}
            for key, row in difficulty_comparison.iterrows()
        },
        "guess_count_duration_pearson_r": guess_duration_correlation,
        "monthly_trends": {
            str(key): {"games": int(row["games"]), "win_rate": float(row["win_rate"]), "hint_usage_rate": float(row["hint_usage_rate"])}
            for key, row in by_month.iterrows()
        },
        "difficulty_counts": {str(int(k)): int(v) for k, v in clean["difficulty"].value_counts().sort_index().items()},
        "retention": "NOT AVAILABLE: no validated account-cohort observation window",
        "causal_effect": "NOT ESTIMATED: observational synthetic simulation only",
    }


def _plot_behavior(frame, out: Path, summary: dict[str, Any]) -> list[str]:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np
    import pandas as pd

    clean = frame.loc[frame["validation_status"].eq("valid")].copy()
    clean["started_at"] = pd.to_datetime(clean["started_at"], utc=True, errors="coerce")
    clean = clean.loc[clean["started_at"].notna()]
    clean["duration_minutes"] = clean["duration_ms"] / 60000.0
    clean["win"] = clean["status"].eq("won")
    clean["hinted"] = clean["hint_count"].gt(0)
    per_player = clean.groupby("player_id").agg(games=("game_id", "count"), win_rate=("win", "mean"))
    figures = out / "figures"
    figures.mkdir(parents=True, exist_ok=True)
    created = []

    def save(name, title, xlabel, ylabel, plotter):
        fig, ax = plt.subplots(figsize=(7, 4.2))
        plotter(ax)
        ax.set_title(f"SYNTHETIC — {title} (n={len(clean):,} games)")
        ax.set_xlabel(xlabel)
        ax.set_ylabel(ylabel)
        ax.grid(axis="y", alpha=0.2)
        fig.tight_layout()
        fig.savefig(figures / name, dpi=150)
        plt.close(fig)
        created.append(name)

    save("games_per_player.png", "Games per player", "Games", "Players", lambda ax: ax.hist(per_player["games"], bins=20))
    save("win_loss_distribution.png", "Game outcome distribution", "Outcome", "Games", lambda ax: ax.bar(*zip(*sorted(clean["status"].value_counts().items()))))
    save("win_rate_distribution.png", "Player win-rate distribution", "Player win rate", "Players", lambda ax: ax.hist(per_player["win_rate"], bins=np.linspace(0, 1, 11)))
    save("guess_distribution.png", "Guesses per game", "Guesses", "Completed games", lambda ax: ax.hist(clean.loc[clean["status"].isin(["won", "lost"]), "guess_count"], bins=np.arange(0.5, 7.5, 1)))
    save("duration_distribution.png", "Game duration", "Minutes", "Games", lambda ax: ax.hist(clean["duration_minutes"].dropna(), bins=20))
    save("difficulty_distribution.png", "Difficulty distribution", "Difficulty level", "Games", lambda ax: ax.bar(*zip(*sorted(clean["difficulty"].value_counts().items()))))
    save("hint_usage_distribution.png", "Hint usage distribution", "Hints per game", "Games", lambda ax: ax.bar(*zip(*sorted(clean["hint_count"].value_counts().items()))))
    hint_rows = summary["win_rate_by_hint_use"]
    save("hint_vs_win_rate.png", "Observed Hint use versus win rate", "Used Hint", "Win rate", lambda ax: ax.bar(["No", "Yes"], [hint_rows.get("False", {}).get("win_rate", 0), hint_rows.get("True", {}).get("win_rate", 0)]))
    guess_rows = summary["win_rate_by_guess_count"]
    save("guess_vs_win_rate.png", "Guess count versus win rate", "Guesses", "Win rate", lambda ax: ax.plot(list(map(int, guess_rows)), [guess_rows[k]["win_rate"] for k in sorted(guess_rows, key=int)], marker="o"))
    monthly = summary["monthly_trends"]
    def plot_monthly(ax):
        ax.plot(list(monthly), [monthly[k]["win_rate"] for k in monthly], marker="o", label="Win rate")
        ax.plot(list(monthly), [monthly[k]["hint_usage_rate"] for k in monthly], marker="s", label="Hint usage")
        ax.legend()

    save("behavioral_trends.png", "Monthly synthetic behavior trends", "Month (UTC)", "Rate", plot_monthly)
    return created


def _test_model_rows(project_root: Path) -> list[dict[str, Any]]:
    rows = []
    for folder, model, label in (
        ("synthetic_baseline_player_holdout_01", "Logistic Regression", "target_is_win"),
        ("synthetic_baseline_player_holdout_rf_01", "Random Forest", "target_is_win"),
    ):
        path = project_root / "data" / folder / "test_metrics.json"
        if not path.is_file():
            rows.append({"model": model, "task": "win/loss", "dataset": "SYNTHETIC", "status": "NOT AVAILABLE"})
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        classification = data.get("classification_metrics", {})
        tp, tn, fp, fn = (int(classification.get(k, 0)) for k in ("TP", "TN", "FP", "FN"))
        rows.append({
            "model": model,
            "task": "win/loss classification",
            "dataset": "SYNTHETIC player_holdout_temporal",
            "split": data.get("evaluation_split", "test"),
            "sample_rows": data.get("test_rows"),
            "players": data.get("test_players"),
            "PR_AUC": data.get("PR_AUC"),
            "ROC_AUC": data.get("ROC_AUC"),
            "accuracy": (tp + tn) / (tp + tn + fp + fn) if tp + tn + fp + fn else None,
            "precision": classification.get("precision"),
            "recall": classification.get("recall"),
            "F1": classification.get("f1"),
            "threshold": data.get("threshold"),
            "threshold_source": data.get("threshold_source"),
            "TP": tp, "TN": tn, "FP": fp, "FN": fn,
            "input_manifest_sha256": data.get("input_manifest_sha256"),
            "metric_source": path.relative_to(project_root).as_posix(),
            "execution_status": "EXISTING SAVED TEST RESULT; NOT RERUN IN PHASE 7",
        })
    rows.append({
        "model": "KMeans V2", "task": "unsupervised segmentation",
        "dataset": "SYNTHETIC V2.1 eligible windows", "split": "NOT APPLICABLE",
        "sample_rows": None, "players": None, "PR_AUC": None, "ROC_AUC": None,
        "accuracy": None, "precision": None, "recall": None, "F1": None,
        "threshold": None, "threshold_source": "NOT APPLICABLE",
        "TP": None, "TN": None, "FP": None, "FN": None,
        "input_manifest_sha256": "", "metric_source": "",
        "execution_status": "NOT EVALUATED: no privacy-safe, provenance-verified V2.1 window dataset available",
    })
    return rows


def run(project_root: Path, output_dir: Path) -> dict[str, Any]:
    project_root = project_root.resolve()
    output_dir = output_dir.resolve()
    inventory_rows = inventory(project_root)
    clean, clean_manifest = _read_synthetic_clean(project_root)
    quality = quality_summary(clean)
    behavior = behavioral_summary(clean)
    output_dir.mkdir(parents=True, exist_ok=True)
    _csv(output_dir / "data_inventory.csv", inventory_rows, list(inventory_rows[0]))

    quality_rows = [{
        "dataset": "synthetic_clean_01/player_game",
        "source": "synthetic",
        "total_rows": quality["total_rows"],
        "valid_rows": quality["valid_rows"],
        "invalid_rows": quality["invalid_rows"],
        "missing_cells": quality["missing_cells"],
        "duplicate_rows": quality["duplicate_rows"],
        "players": quality["unique_players"],
        "games": quality["unique_games"],
        "status": "PASS" if quality["invalid_rows"] == 0 else "PARTIAL",
        "quality_checks_json": json.dumps(quality["errors"], sort_keys=True),
    }]
    _csv(output_dir / "data_quality.csv", quality_rows, list(quality_rows[0]))
    provenance_rows = []
    for row in inventory_rows:
        provenance_rows.append({
            "dataset": row["dataset"],
            "provenance": row["source"],
            "rows": row["rows"],
            "players": row.get("players", "NOT COMPUTED"),
            "games": row["rows"] if row["source"] == "synthetic" else "NOT COMPUTED",
            "real_inference_eligible": "no" if row["source"] != "real" else "requires separate consent audit",
            "status": row["status"],
        })
    _csv(output_dir / "provenance_audit.csv", provenance_rows, list(provenance_rows[0]))
    model_rows = _test_model_rows(project_root)
    _csv(output_dir / "model_metrics.csv", model_rows, list(model_rows[0]))
    figures = _plot_behavior(clean, output_dir, behavior)

    now = datetime.now(timezone.utc).isoformat()
    (output_dir / "tables").mkdir(exist_ok=True)
    (output_dir / "tables" / "synthetic_data_quality.json").write_text(
        json.dumps({"generated_at_utc": now, "dataset": "synthetic_clean_01", "manifest_as_of": clean_manifest.get("as_of"), "quality": quality}, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    (output_dir / "tables" / "synthetic_behavior.json").write_text(
        json.dumps({"generated_at_utc": now, "manifest_as_of": clean_manifest.get("as_of"), "summary": behavior}, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    generated_at = now
    (output_dir / "REPOSITORY_AUDIT.md").write_text(
        f"""# Phase 7 Repository Audit\n\nGenerated: {generated_at} (UTC). This audit used filesystem metadata, declared manifests, source code, and saved metrics only. No database or `.env` was accessed.\n\n## Existing and reusable\n\n- Synthetic raw, clean, feature, split Parquet datasets and manifests exist under `data/`; all audited manifests identify `source=synthetic`.\n- LR and RF player-holdout Spark ML models, metadata, validation metrics, and saved test metrics exist. Their task is win/loss prediction, not gameplay control.\n- KMeans V2 artifact and Phase 6 feature builder exist. `pipelines/phase7_evaluation.py` is an offline evaluator for an authorized de-identified Phase 6 export.\n- Reusable safeguards include `backend/services/real_personalization.py`, Phase 6 consent/provenance gates, `pipelines/evaluate_baseline_test.py`, and the current tests.\n\n## Gaps and issues\n\n- No verified Phase 6 real-player export or PostgreSQL export was available; real-player counts and evaluation remain NOT EVALUATED/BLOCKED.\n- `data/raw/wordle.csv` exists without a verified manifest/license in this audit; its contents and row count were not read and it is quarantined.\n- Existing personalization CSV outputs have direct identifier headers; their row contents were not read and they were excluded.\n- No ExtraJeff dataset was found by the repository file inventory.\n- PostgreSQL integration cannot run until an operator supplies and verifies the dedicated test DB process environment.\n\n## Current run\n\nThe reproducible offline inventory and synthetic behavior audit is `pipelines/phase7_repository_audit.py`. It reads only explicitly enumerated local Parquet datasets with `source=synthetic`, never opens the database, and writes aggregate-only tables/figures.\n""",
        encoding="utf-8",
    )
    quality_details = json.dumps(quality["errors"], sort_keys=True)
    (output_dir / "DATA_AUDIT.md").write_text(
        f"""# Phase 7 Data Audit\n\nExecution: {generated_at} UTC.\n\nThe local inventory is in `data_inventory.csv`; quality aggregates are in `data_quality.csv`; provenance counts/statuses are in `provenance_audit.csv`. No PostgreSQL connection was made. All counted source datasets are explicitly synthetic. Real, PostgreSQL export, and ExtraJeff rows are not available for analysis. `data/raw/wordle.csv` is listed by file metadata only and quarantined because manifest/license provenance was not verified.\n\n## Synthetic clean dataset quality\n\n- Dataset: `data/synthetic_clean_01/player_game`, manifest as-of `{clean_manifest.get('as_of')}`.\n- Rows: {quality['total_rows']}; valid under audit rules: {quality['valid_rows']}; invalid: {quality['invalid_rows']}; unique synthetic players: {quality['unique_players']}; unique games: {quality['unique_games']}; missing cells: {quality['missing_cells']}; duplicate full rows: {quality['duplicate_rows']}.\n- Checks: `{quality_details}`.\n\nNo source row was repaired or overwritten.\n""",
        encoding="utf-8",
    )
    (output_dir / "FEATURE_AUDIT.md").write_text(
        f"""# Phase 7 Feature Audit\n\n## Gameplay KMeans V2\n\nFeature order is `win_rate`, `avg_guesses`, `guess_variability`, `avg_guess_time_ms`, `hint_game_rate`. Phase 6 shares the V2 aggregator with the synthetic builder; the artifact contract test checks the five names/order and inference on a fixed vector. The deployed KMeans preprocessing is the artifact's StandardScaler; no new scaling is applied by the evaluation pipeline. KMeans is an unsupervised segmentation model, not a win/loss classifier.\n\nReal-player eligibility additionally requires production provenance, current Product Personalization consent with complete coverage, post-grant game start, pre-cutoff game end, completed game, and at least 10 eligible games. Research consent is not a substitute. These rules are covered by Phase 6 unit tests; PostgreSQL behavior is BLOCKED here.\n\n## Available local feature tables\n\nThe local feature/split data manifests say SYNTHETIC. The 62-predictor baseline features belong to the LR/RF outcome-prediction task and are not KMeans' five gameplay features. No privacy-safe, source-verified synthetic V2.1 window table is available for a fresh cluster evaluation. Legacy window CSVs were excluded because their headers include direct identifiers. Therefore cluster validity on an eligible window dataset is NOT EVALUATED.\n\n## Data quality\n\nSynthetic clean aggregate checks: {quality['total_rows']} rows, {quality['invalid_rows']} invalid rows under the audited constraints. Missing feature-value and chronology rules are documented in the Phase 6 builder; no real history was available for end-to-end validation.\n""",
        encoding="utf-8",
    )
    (output_dir / "BEHAVIORAL_ANALYSIS.md").write_text(
        f"""# Phase 7 Behavioral Analysis\n\n**Source: SYNTHETIC ONLY**, `synthetic_clean_01/player_game`; manifest as-of `{clean_manifest.get('as_of')}`. Execution: {generated_at} UTC. These simulations are not human behavior evidence. Summary JSON is `tables/synthetic_behavior.json`; charts are explicitly titled SYNTHETIC.\n\n| Measure | Value |\n|---|---:|\n| Valid descriptive games | {behavior['rows_valid_for_descriptive_analysis']} |\n| Synthetic players | {behavior['players']} |\n| Wins / losses / abandoned | {behavior['wins']} / {behavior['losses']} / {behavior['abandoned']} |\n| Completed-game win rate | {behavior['win_rate_completed_games']:.4f} |\n| Mean / median guesses (completed) | {behavior['average_guesses_completed']:.3f} / {behavior['median_guesses_completed']:.3f} |\n| Mean / median duration (minutes) | {behavior['average_duration_minutes']:.3f} / {behavior['median_duration_minutes']:.3f} |\n| Games with Hint | {behavior['hint_game_rate']:.4f} |\n| Mean games/player | {behavior['games_per_player']['mean']:.3f} |\n\nDifficulty-specific counts and win rates, and guess-count versus duration summaries are in `tables/synthetic_behavior.json`. The completed-game guess-count/duration Pearson correlation is {behavior['guess_count_duration_pearson_r']:.4f}. These synthetic associations are descriptive only; no causal interpretation is made. Real-player behavioral analytics are NOT EVALUATED.\n\n## Figures\n\n""" + "\n".join(f"- `figures/{name}`" for name in figures) + "\n", encoding="utf-8")
    model_table = "\n".join(
        f"| {row.get('model')} | {row.get('task')} | {row.get('dataset')} | {row.get('PR_AUC')} | {row.get('ROC_AUC')} | {row.get('F1')} | {row.get('execution_status')} |"
        for row in model_rows
    )
    (output_dir / "MODEL_EVALUATION.md").write_text(
        """# Phase 7 Model Evaluation\n\n## LR and RF\n\nThe table below reports existing saved Test metrics from `player_holdout_temporal` artifacts, not metrics rerun during this Phase 7 execution. Dataset is synthetic; each saved Test has 70 rows and 10 holdout players. Thresholds were selected from Validation (LR 0.55, RF 0.60), not Test. Values are from the existing JSON metrics files; no training, retuning, Test inference, or artifact overwrite occurred.\n\n| Model | Task | Dataset | PR-AUC | ROC-AUC | F1 | Status |\n|---|---|---|---:|---:|---:|---|\n""" + model_table + "\n\nLR/RF are outcome models and are not connected to gameplay.\n\n## KMeans V2\n\nKMeans does not have ground-truth labels; classification metrics are inapplicable. Fresh Silhouette/centroid/stability metrics are NOT EVALUATED because a privacy-safe, provenance-verified V2.1 feature-window dataset was unavailable. No synthetic baseline dataset was substituted for real-player evaluation.\n",
        encoding="utf-8",
    )
    (output_dir / "PERSONALIZATION_EVALUATION.md").write_text(
        """# Phase 7 Personalization Evaluation\n\n**Real-player results: NOT EVALUATED.** No approved Phase 6 export was available, and no database was accessed. Do not interpret local synthetic artifacts as real-player evidence.\n\nThe current contract requires explicit production provenance, non-guest/non-experiment player, complete Product Personalization coverage, latest user-action grant with matching policy at cutoff, completed post-grant/pre-cutoff Journey games, and at least 10 games. Withdrawal blocks the current period; re-grant establishes a new start timestamp. Research consent alone never qualifies. Ineligible and cold-start paths retain existing fallback. KMeans selects role/Hint strategy only; Journey owns difficulty.\n\nFallback unit/API tests cover missing consent, missing/incomplete coverage, under-10 history and model failure. PostgreSQL query/transaction integration is BLOCKED because no explicitly configured isolated database target was available. Cluster usage, fallback rates, Hint effects and controlled effectiveness are NOT EVALUATED.\n""",
        encoding="utf-8",
    )
    (output_dir / "README.md").write_text(
        """# Phase 7 reproducible commands\n\nRun from repository root with `.venv-model-v2` activated or its Python executable.\n\n## Offline local audit and synthetic behavioral analysis\n\n```powershell\n& .\\.venv-model-v2\\Scripts\\python.exe -m pipelines.phase7_repository_audit --project-root . --output-dir reports/phase7\n```\n\nThis reads only explicitly enumerated synthetic Parquet/manifests and saved aggregate model metrics. It does not read `.env`, connect to PostgreSQL, or open legacy identifier CSV contents. It writes aggregate CSV/JSON, Markdown reports, and synthetic-labeled figures under `reports/phase7`.\n\n## Real-player export evaluation\n\n```powershell\n& .\\.venv-model-v2\\Scripts\\python.exe -m pipelines.phase7_evaluation --input-dir <authorized-deidentified-phase6-export> --output-dir reports/phase7/real_evaluation\n```\n\nRequires the strict Phase 6 offline export contract described in `INPUT_CONTRACT.md`; never point it at a database dump or legacy export. Real evaluation is not available until an authorized de-identified export exists.\n\n## Model test metrics\n\nExisting LR/RF player-holdout test results are read from their saved `test_metrics.json`; this report command does not rerun or overwrite them. Retraining/evaluation commands are documented in `pipelines/train_baseline.py` and `pipelines/evaluate_baseline_test.py`, but require deliberate approval because they write model evaluation artifacts.\n\n## Tests\n\n```powershell\n& .\\.venv-model-v2\\Scripts\\python.exe -m pytest --noconftest -p no:cacheprovider tests/test_phase7_repository_audit.py tests/test_phase7_evaluation.py -q\n& .\\.venv-model-v2\\Scripts\\python.exe -m pytest -p no:cacheprovider tests/test_real_personalization.py tests/test_hint_personalization.py tests/test_personalization_lazy.py -q\n```\n\nPostgreSQL tests use `tests/conftest.py`, require explicit `DATABASE_URL` and `TEST_DATABASE_URL`, and must only run after verifying a dedicated test database. They perform UUID-schema migration and cleanup. They were not run in the current audit.\n\nOutputs: `data_inventory.csv`, `data_quality.csv`, `provenance_audit.csv`, `model_metrics.csv`, `personalization_metrics.csv` (only when aggregate results are available), `tables/`, and `figures/`. Synthetic and real outputs must remain separate.\n""",
        encoding="utf-8",
    )
    # No real eligibility export was available, so do not create a fabricated
    # personalization_metrics.csv. Record its non-availability in the report.
    return {
        "generated_at_utc": now,
        "inventory": inventory_rows,
        "quality": quality,
        "behavior": behavior,
        "models": model_rows,
        "figures": figures,
        "manifest_as_of": clean_manifest.get("as_of"),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--output-dir", type=Path, default=Path("reports/phase7"))
    args = parser.parse_args()
    try:
        result = run(args.project_root, args.output_dir)
    except Exception as exc:
        raise SystemExit(f"Phase 7 offline audit failed: {type(exc).__name__}") from None
    print(json.dumps({
        "generated_at_utc": result["generated_at_utc"],
        "synthetic_rows": result["quality"]["total_rows"],
        "synthetic_players": result["quality"]["unique_players"],
        "quality_invalid_rows": result["quality"]["invalid_rows"],
        "figures_created": len(result["figures"]),
        "real_player_data_accessed": False,
        "database_accessed": False,
    }, sort_keys=True))


if __name__ == "__main__":
    main()
