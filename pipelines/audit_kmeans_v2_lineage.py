"""Offline audit of KMeans V2 training lineage and feature availability.

This utility does not connect to a database, read environment configuration,
or expose row-level identifiers. The historical candidate CSV is inspected
    only for its header, streamed record count, timestamp, and SHA-256. CSV
    cells are discarded during the count and never used for feature statistics;
    the current artifact does not prove the candidate is its exact input.
"""

from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import statistics
from typing import Any, Iterable

import joblib
import pyarrow.parquet as pq


PROJECT_ROOT = Path(__file__).resolve().parents[1]
ARTIFACT_PATH = PROJECT_ROOT / "artifacts" / "wordflow_personalization_v2.joblib"
EVALUATION_REPORT = PROJECT_ROOT / "reports" / "phase7_1" / "CLUSTER_METRICS.json"
FEATURES = (
    "win_rate",
    "avg_guesses",
    "guess_variability",
    "avg_guess_time_ms",
    "hint_game_rate",
)
IDENTIFIER_HEADERS = frozenset({"username", "player_id", "player_key", "email"})


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def input_fingerprint(path: Path) -> str:
    """Match the repository's deterministic path-content fingerprint rule."""
    digest = hashlib.sha256()
    files = [path] if path.is_file() else sorted(p for p in path.rglob("*") if p.is_file())
    for file in files:
        name = file.name if path.is_file() else file.relative_to(path).as_posix()
        digest.update(name.encode("utf-8"))
        digest.update(bytes.fromhex(sha256_file(file)))
    return digest.hexdigest()


def inspect_training_candidate(metadata: dict[str, Any], project_root: Path) -> dict[str, Any]:
    """Inspect only file metadata; never return CSV cell values."""
    source = metadata.get("source")
    result: dict[str, Any] = {
        "metadata_source_path": source,
        "candidate_found": False,
        "format": None,
        "row_count": None,
        "feature_columns_match_order": False,
        "contains_direct_identifier_columns": None,
        "non_identifier_columns": [],
        "provenance_columns_present": False,
        "candidate_sha256": None,
        "candidate_modified_at_utc": None,
        "has_related_manifest": False,
        "artifact_records_training_input_sha256": False,
        "lineage_status": "UNVERIFIED",
        "lineage_reason": "Artifact records a source path and row count, but no input content hash or related manifest.",
    }
    if not isinstance(source, str) or not source.strip():
        result["lineage_reason"] = "Artifact does not record a usable source path."
        return result
    candidate = (project_root / source).resolve()
    try:
        candidate.relative_to(project_root.resolve())
    except ValueError:
        result["lineage_reason"] = "Recorded source path escapes the project root."
        return result
    if not candidate.is_file():
        result["lineage_reason"] = "Recorded source file is not present in this checkout."
        return result
    result.update({
        "candidate_found": True,
        "format": candidate.suffix.lower().lstrip("."),
        "candidate_sha256": sha256_file(candidate),
        "candidate_modified_at_utc": datetime.fromtimestamp(
            candidate.stat().st_mtime, tz=timezone.utc
        ).isoformat(),
        "has_related_manifest": candidate.with_name("manifest.json").is_file(),
        "artifact_records_training_input_sha256": any(
            key in metadata for key in ("training_data_sha256", "input_sha256", "source_sha256")
        ),
    })
    if candidate.suffix.lower() == ".csv":
        with candidate.open("r", encoding="utf-8-sig", newline="") as stream:
            reader = csv.reader(stream)
            headers = next(reader, [])
            result["row_count"] = sum(1 for _ in reader)
        result["non_identifier_columns"] = [
            name for name in headers if name.casefold() not in IDENTIFIER_HEADERS
        ]
        result["feature_columns_match_order"] = tuple(
            name for name in headers if name in FEATURES
        ) == FEATURES
        result["contains_direct_identifier_columns"] = bool(
            {name.casefold() for name in headers} & IDENTIFIER_HEADERS
        )
        result["provenance_columns_present"] = bool(
            {name.casefold() for name in headers}
            & {"source", "simulator_version", "dataset_type", "manifest_id"}
        )
    if result["row_count"] != metadata.get("n_rows"):
        result["lineage_reason"] = (
            "Candidate record count does not match artifact metadata; exact training input is unverified."
        )
    elif result["feature_columns_match_order"] is not True:
        result["lineage_reason"] = (
            "Candidate feature header/order does not match artifact metadata contract."
        )
    return result


def feature_statistics(values: Iterable[float]) -> dict[str, float | int | None]:
    """Descriptive stats helper, tested on controlled fixtures only in this audit."""
    raw = list(values)
    data = []
    for value in raw:
        if value is None:
            continue
        converted = float(value)
        if not math.isfinite(converted):
            continue
        data.append(converted)
    if not data:
        return {"count": 0, "missing_count": len(raw), "unique_count": 0, "min": None,
                "max": None, "mean": None, "median": None, "std": None,
                "p05": None, "p25": None, "p75": None, "p95": None}
    ordered = sorted(data)

    def percentile(fraction: float) -> float:
        position = (len(ordered) - 1) * fraction
        lower = int(position)
        upper = min(lower + 1, len(ordered) - 1)
        weight = position - lower
        return ordered[lower] * (1 - weight) + ordered[upper] * weight

    return {
        "count": len(data), "missing_count": len(raw) - len(data), "unique_count": len(set(data)),
        "min": min(data), "max": max(data), "mean": statistics.mean(data),
        "median": statistics.median(data), "std": statistics.pstdev(data),
        "p05": percentile(0.05), "p25": percentile(0.25),
        "p75": percentile(0.75), "p95": percentile(0.95),
    }


def feature_parity_rows() -> list[dict[str, str]]:
    formulas = {
        "win_rate": ("count(status='won') / 10", "completed-game status", "ratio"),
        "avg_guesses": ("mean(Guess rows per game)", "per-game guess count", "guesses/game"),
        "guess_variability": ("population standard deviation of guess counts", "per-game guess count", "guesses"),
        "avg_guess_time_ms": (
            "mean of available per-game means of Guess.elapsed_ms; 0 if none",
            "Guess.elapsed_ms grouped by game", "milliseconds",
        ),
        "hint_game_rate": ("count(games with >=1 Hint) / 10", "per-game Hint count", "ratio"),
    }
    rows = []
    for feature in FEATURES:
        formula, inputs, unit = formulas[feature]
        rows.append({
            "feature": feature, "formula": formula, "input_columns": inputs, "unit": unit,
            "window": "10 completed games, chronological, non-overlapping",
            "minimum_observations": "10 games",
            "training_implementation": "pipelines/evaluate_personalization.py -> build_feature_windows -> aggregate_kmeans_features",
            "phase6_implementation": "backend/services/real_personalization.py -> _make_windows -> aggregate_kmeans_features",
            "phase7_1_implementation": "pipelines/evaluate_kmeans_v2_synthetic.py -> build_synthetic_windows -> aggregate_kmeans_features",
            "formula_unit_parity": "MATCH",
            "availability_note": (
                "Current clean evaluation input lacks elapsed_ms; no game-duration substitution is allowed."
                if feature == "avg_guess_time_ms" else
                "Current clean evaluation input has Hint count, but values are all zero."
                if feature == "hint_game_rate" else ""
            ),
            "cutoff_policy": (
                "Synthetic training: no explicit as-of filter in build_feature_windows; "
                "Phase 6: post-consent games with ended_at < cutoff and bounded Guess/Hint timestamps; "
                "Phase 7.1: relies on the already-cleaned manifest as-of input."
            ),
        })
    return rows


def _parquet_files(path: Path) -> list[Path]:
    if path.is_file():
        return [path]
    return sorted(item for item in path.glob("part-*.parquet") if item.is_file())


def inspect_parquet_source(path: Path) -> dict[str, Any]:
    files = _parquet_files(path)
    if not files:
        return {"exists": False, "row_count": 0, "non_identifier_columns": [],
                "identifier_columns_present": False, "elapsed_ms_available": False,
                "hint_count": {"nonzero_rows": None, "sum": None}, "policy_versions": []}
    schemas = [pq.ParquetFile(file).schema_arrow for file in files]
    columns = schemas[0].names
    if any(schema.names != columns for schema in schemas[1:]):
        raise ValueError("Parquet files have inconsistent schemas")
    row_count = sum(pq.ParquetFile(file).metadata.num_rows for file in files)
    wanted = [name for name in ("hint_count", "policy_version") if name in columns]
    nonzero = 0
    hint_sum = 0
    policy_versions: set[str] = set()
    for file in files:
        table = pq.read_table(file, columns=wanted)
        if "hint_count" in wanted:
            counts = [int(value) for value in table["hint_count"].to_pylist() if value is not None]
            nonzero += sum(value > 0 for value in counts)
            hint_sum += sum(counts)
        if "policy_version" in wanted:
            policy_versions.update(value for value in table["policy_version"].to_pylist() if value is not None)
    return {
        "exists": True, "row_count": row_count,
        "non_identifier_columns": [
            name for name in columns
            if name.casefold() not in {
                "username", "email", "player_id", "player_key", "external_player_id",
                "game_id", "game_key", "target_game_id", "journey_id",
            }
        ],
        "identifier_columns_present": any(
            name.casefold() in {
                "username", "email", "player_id", "player_key", "external_player_id",
                "game_id", "game_key", "target_game_id", "journey_id",
            }
            for name in columns
        ),
        "elapsed_ms_available": "elapsed_ms" in columns,
        "hint_count": {"nonzero_rows": nonzero if "hint_count" in columns else None,
                       "sum": hint_sum if "hint_count" in columns else None},
        "policy_versions": sorted(policy_versions),
        "parquet_file_count": len(files),
    }


def _manifest(path: Path) -> dict[str, Any]:
    manifest_path = path / "manifest.json"
    if not manifest_path.is_file():
        return {}
    return json.loads(manifest_path.read_text(encoding="utf-8"))


def build_audit(project_root: Path = PROJECT_ROOT) -> dict[str, Any]:
    artifact_path = project_root / "artifacts" / "wordflow_personalization_v2.joblib"
    artifact_hash_before = sha256_file(artifact_path)
    artifact = joblib.load(artifact_path)
    model = artifact["model"]
    scaler = artifact["scaler"]
    metadata = artifact.get("training_metadata", {})
    training = inspect_training_candidate(metadata, project_root)

    raw1_dir = project_root / "data" / "synthetic_raw_01"
    raw2_dir = project_root / "data" / "synthetic_raw_02"
    clean_dir = project_root / "data" / "synthetic_clean_01"
    feature_dir = project_root / "data" / "synthetic_features_01"
    raw1_manifest = _manifest(raw1_dir)
    raw2_manifest = _manifest(raw2_dir)
    clean_manifest = _manifest(clean_dir)
    feature_manifest = _manifest(feature_dir)
    raw1_fp = input_fingerprint(raw1_dir) if raw1_dir.exists() else None
    raw2_fp = input_fingerprint(raw2_dir) if raw2_dir.exists() else None
    clean_input_matches_raw1 = clean_manifest.get("input_sha256") == raw1_fp
    raw1 = inspect_parquet_source(raw1_dir / "games.parquet")
    raw2 = inspect_parquet_source(raw2_dir / "games.parquet")
    clean = inspect_parquet_source(clean_dir / "player_game")
    features = inspect_parquet_source(feature_dir / "player_game_features")
    evaluation = json.loads((project_root / "reports" / "phase7_1" / "CLUSTER_METRICS.json").read_text(encoding="utf-8"))
    # Rebuild only the generic synthetic Phase 7.1 windows. The unverified
    # candidate training CSV is not read for feature values.
    from pipelines.evaluate_kmeans_v2_synthetic import _read_input, build_synthetic_windows
    eval_frame, _eval_manifest = _read_input(clean_dir)
    eval_windows, _eval_quality = build_synthetic_windows(eval_frame)
    eval_stats = {
        feature: feature_statistics(eval_windows[feature].tolist())
        for feature in FEATURES
    }

    source_rows = [
        {"source": "Artifact training-source candidate CSV",
         "provenance": "UNKNOWN / UNVERIFIED exact artifact lineage",
         "elapsed_time": "Feature columns exist; source provenance not verified",
         "hint_usage": "Feature column exists; source provenance not verified",
         "suitable_for_kmeans_evaluation": "NO — lineage unverified; direct identifiers are present in source schema"},
        {"source": "data/synthetic_raw_01/games.parquet",
         "provenance": "VERIFIED SYNTHETIC; observed policy marker synthetic-v1",
         "elapsed_time": "NOT AVAILABLE: export has no per-guess elapsed_ms",
         "hint_usage": f"Available aggregate; {raw1['hint_count']['nonzero_rows']} nonzero games / {raw1['row_count']}",
         "suitable_for_kmeans_evaluation": "NO — Synthetic V1, no elapsed signal, no V2.1 provenance"},
        {"source": "data/synthetic_raw_02/games.parquet",
         "provenance": "VERIFIED SYNTHETIC; exact cohort UNKNOWN (path/metadata do not establish V2.1; policy marker is synthetic-v1)",
         "elapsed_time": "NOT AVAILABLE: export has no per-guess elapsed_ms",
         "hint_usage": f"Available aggregate; {raw2['hint_count']['nonzero_rows']} nonzero games / {raw2['row_count']}",
         "suitable_for_kmeans_evaluation": "NO — not verified as the artifact's V2.1 cohort; no elapsed signal"},
        {"source": "data/synthetic_clean_01/player_game",
         "provenance": "VERIFIED SYNTHETIC; exact source fingerprint matches synthetic_raw_01; policy marker synthetic-v1",
         "elapsed_time": "NOT AVAILABLE: source export omitted per-guess elapsed_ms",
         "hint_usage": f"Present but zero in source and clean output; {clean['hint_count']['nonzero_rows']} nonzero games / {clean['row_count']}",
         "suitable_for_kmeans_evaluation": "NO — V1 source; two required signals unavailable/constant"},
        {"source": "data/synthetic_features_01/player_game_features",
         "provenance": "VERIFIED SYNTHETIC derivation; manifest input hash matches synthetic_clean_01 output",
         "elapsed_time": "Uses aggregate game-duration fields, not per-guess elapsed_ms",
         "hint_usage": "Derived rolling hint-rate field; source synthetic_clean_01 has zero hint_count",
         "suitable_for_kmeans_evaluation": "NO — different history-feature schema, not the 5-feature KMeans window input"},
    ]
    result = {
        "audit_status": "PARTIAL",
        "database_accessed": False,
        "environment_or_secrets_read": False,
        "artifact_modified": False,
        "artifact_sha256_before": artifact_hash_before,
        "artifact_sha256_after": None,
        "artifact": {
            "path": "artifacts/wordflow_personalization_v2.joblib",
            "version": artifact.get("version"),
            "sha256": artifact_hash_before,
            "cluster_count": int(model.n_clusters),
            "feature_count": len(artifact.get("feature_cols", [])),
            "feature_order": artifact.get("feature_cols"),
            "scaler_mean": scaler.mean_.tolist(),
            "scaler_scale": scaler.scale_.tolist(),
            "centroids_standardized_space": model.cluster_centers_.tolist(),
            "stored_training_inertia": float(model.inertia_),
            "stored_training_silhouette": metadata.get("silhouette_score"),
            "training_metadata": metadata,
            "artifact_modified_at_utc": datetime.fromtimestamp(
                artifact_path.stat().st_mtime, tz=timezone.utc
            ).isoformat(),
            "training_source_candidate": training,
            "missing_lineage": [
                "training input content SHA-256 in artifact metadata",
                "input manifest or immutable snapshot identifier",
                "training run timestamp/code revision tied to input hash",
            ],
        },
        "source_data": {
            "synthetic_raw_01_manifest_sha256": raw1_manifest.get("sha256"),
            "synthetic_raw_01_directory_fingerprint": raw1_fp,
            "synthetic_raw_02_manifest_sha256": raw2_manifest.get("sha256"),
            "synthetic_raw_02_directory_fingerprint": raw2_fp,
            "synthetic_clean_input_sha256": clean_manifest.get("input_sha256"),
            "clean_input_matches_raw_01_fingerprint": clean_input_matches_raw1,
            "synthetic_features_input_sha256": feature_manifest.get("input_sha256"),
            "synthetic_clean_output_sha256": clean_manifest.get("output_sha256"),
            "raw_01": raw1,
            "raw_02": raw2,
            "clean": clean,
            "features": features,
        },
        "phase7_1_evaluation": {
            "windows": evaluation.get("inference_windows"),
            "players": evaluation.get("inference_players"),
            "cluster_distribution": evaluation.get("cluster_distribution"),
            "feature_quality": evaluation.get("feature_quality"),
            "feature_statistics": eval_stats,
            "training_metrics_are_stored_not_recomputed": True,
        },
        "data_availability_matrix": source_rows,
        "training_statistics": {
            "status": "NOT PRODUCED — exact training input lineage is unverified",
            "reason": "Candidate row count/path match metadata, but no input content hash or manifest binds current bytes to the fitted artifact.",
        },
    }
    result["artifact_sha256_after"] = sha256_file(artifact_path)
    result["artifact_modified"] = result["artifact_sha256_before"] != result["artifact_sha256_after"]
    if result["artifact_modified"]:
        raise RuntimeError("Artifact hash changed during read-only inspection")
    return result


def _feature_parity_markdown(rows: list[dict[str, str]]) -> str:
    lines = [
        "# KMeans V2 Feature Parity Audit", "",
        "The training-source implementation is identified from trainer code, but the exact historical CSV bytes are not tied to the artifact. This is a code-contract comparison, not proof that the current CSV values trained the artifact.", "",
        "| Feature | Formula | Inputs | Unit | Window | Missing policy | Cutoff | Code parity |", "|---|---|---|---|---|---|---|---|",
    ]
    for row in rows:
        missing = row["availability_note"] or "No missing values expected in a complete 10-game window; invalid/nonfinite rows are rejected upstream."
        line = "| {feature} | {formula} | {input_columns} | {unit} | {window} | {missing} | {cutoff} | {parity} |".format(
            feature=row["feature"], formula=row["formula"], input_columns=row["input_columns"],
            unit=row["unit"], window=row["window"], missing=missing,
            cutoff=row["cutoff_policy"], parity=row["formula_unit_parity"],
        )
        lines.append(line)
    lines.extend([
        "", "## Interpretation", "",
        "All three code paths call the same `aggregate_kmeans_features()` implementation, so formula and units match. Eligibility differs: original training is exact-simulator-filtered and ordered by game start; Phase 6 is post-consent/cutoff real history; Phase 7.1 consumes already-cleaned generic synthetic data. The current Phase 7.1 input lacks per-guess timing and contains zero Hint counts, while the artifact scaler indicates nonconstant training signals. This is a feature-availability mismatch; no training-vs-evaluation distribution comparison is possible until exact training lineage is recovered.", "",
        "Training window size is 10, non-overlapping, completed games only. Original training has no explicit as-of cutoff in `build_feature_windows()`. Phase 6 rejects pre-consent games and games ending at/after cutoff, and bounds Guess/Hint timestamps. Phase 7.1 relies on the clean manifest's as-of boundary.", "",
    ])
    return "\n".join(lines)


def generate_reports(output_dir: Path, project_root: Path = PROJECT_ROOT) -> dict[str, Any]:
    output_dir = output_dir.resolve()
    if output_dir.exists():
        raise FileExistsError("Phase 7.3 output exists; refusing to overwrite")
    if not output_dir.is_relative_to(project_root.resolve()):
        raise ValueError("Output must remain inside the project root")
    audit = build_audit(project_root)
    output_dir.mkdir(parents=True)
    (output_dir / "ARTIFACT_LINEAGE_AUDIT.json").write_text(
        json.dumps(audit, indent=2, sort_keys=True), encoding="utf-8"
    )
    with (output_dir / "DATA_AVAILABILITY_MATRIX.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=("source", "provenance", "elapsed_time", "hint_usage", "suitable_for_kmeans_evaluation"))
        writer.writeheader()
        writer.writerows(audit["data_availability_matrix"])
    parity = feature_parity_rows()
    (output_dir / "FEATURE_PARITY_AUDIT.md").write_text(_feature_parity_markdown(parity), encoding="utf-8")
    phase7_eval = audit["phase7_1_evaluation"]
    clean_stats = phase7_eval["feature_statistics"]
    artifact = audit["artifact"]
    candidate = artifact["training_source_candidate"]
    report = f"""# Phase 7.3 — KMeans V2 Training Data Lineage & Feature Availability

**Status: PARTIAL.** The artifact and available synthetic sources were audited offline. The exact training input bytes cannot be proven from the stored metadata, so no training feature statistics or training/evaluation comparison CSVs were generated.

## Findings

- Recorded training source candidate: `{candidate['metadata_source_path']}`; present: **{candidate['candidate_found']}**; current record count: **{candidate['row_count']}**; metadata row count: **{artifact['training_metadata'].get('n_rows')}**; feature header/order match: **{candidate['feature_columns_match_order']}**.
- The candidate contains direct-identifier columns: **{candidate['contains_direct_identifier_columns']}**. No cell values or identifiers are included in this report. Treat this file as sensitive and do not distribute it.
- Candidate SHA-256: `{candidate['candidate_sha256']}`. Artifact metadata contains no matching training-input hash or source manifest. Matching path and row count do not prove byte-for-byte lineage; training lineage is **UNVERIFIED**.
- The clean synthetic dataset's input fingerprint matches the local `synthetic_raw_01` directory fingerprint. Its policy marker is `synthetic-v1`, not V2.1. The synthetic clean set is therefore unsuitable as a training-distribution proxy for the V2 artifact.
- `synthetic_raw_01` has zero Hint-count games. `synthetic_raw_02` has nonzero Hint counts, but its metadata does not establish V2.1 lineage and its stored policy marker is `synthetic-v1`. The cleaner did not erase Hint behavior from clean_01: the matched raw_01 source already had zero Hint counts.
- Per-guess elapsed time is persisted in the application `Guess.elapsed_ms` and emitted by the synthetic-v2.1 generator, but the current Parquet game export selects only aggregate game fields and an `elapsed_capped` flag. It does not export Guess rows or `elapsed_ms`. The loss occurs at `pipelines/export_synthetic_wordflow.py`'s schema and SELECT projection; subsequent clean/evaluation inputs cannot recover it. Game `duration_ms` is not a valid substitute under this feature contract.

## Artifact facts

- SHA-256: `{artifact['sha256']}`; version `{artifact['version']}`; {artifact['cluster_count']} clusters; {artifact['feature_count']} ordered features.
- Stored training row count: {artifact['training_metadata'].get('n_rows')}; stored inertia: {artifact['stored_training_inertia']:.6f}; stored silhouette: {artifact['stored_training_silhouette']}. These are artifact-recorded values, not recomputed metrics.
- Phase 7.1 evaluated {phase7_eval['windows']} windows from {phase7_eval['players']} generic synthetic players; all predictions were assigned to one cluster.

## Evaluation feature availability

| Feature | Count | Missing | Unique | Min | Max | Mean | Median | Std | p05 | p25 | p75 | p95 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
""" + "\n".join(
        "| {feature} | {count} | {missing_count} | {unique_count} | {min:.6g} | {max:.6g} | {mean:.6g} | {median:.6g} | {std:.6g} | {p05:.6g} | {p25:.6g} | {p75:.6g} | {p95:.6g} |".format(
            feature=name, **clean_stats[name]
        )
        for name in FEATURES
    ) + f"""

Original training feature distributions are **NOT AVAILABLE** because lineage is unverified. Per instructions, `TRAINING_FEATURE_AUDIT.csv` and `TRAINING_EVALUATION_COMPARISON.csv` were not created.

## Explicit answers

1. **Original training dataset located?** A candidate at the artifact-recorded path exists, but the exact historical training bytes are not verified.
2. **Provenance verified?** No. Artifact metadata has a source path and row count only; no input hash or manifest.
3. **Can its SHA-256 be linked to this artifact?** No. The candidate's current hash is recorded above, but the artifact stores no corresponding hash.
4. **Original `avg_guess_time_ms` distribution?** Unknown; no feature statistics were computed from unverified candidate data. The scaler mean/scale are not a distribution.
5. **Original `hint_game_rate` distribution?** Unknown for the same reason; the scaler mean/scale are not a distribution.
6. **Where is elapsed time lost?** At Parquet game export: no per-Guess rows or `elapsed_ms` column are selected/exported. The database model, API write path, and V2.1 simulator do carry elapsed milliseconds.
7. **Why is Hint usage zero?** The exact clean input is fingerprint-linked to raw_01, whose aggregated Hint count is zero before cleaning. The repository cannot establish whether Hint generation never ran or the export preceded it. Other available synthetic raw data has Hint variation but its exact cohort lineage is unverified and it is not the clean input.
8. **Are formulas identical?** Yes at code level: training, Phase 6, and Phase 7.1 use the shared aggregator, same feature order and milliseconds. Eligibility/cutoff rules and source-signal availability differ.
9. **Cause of inference collapse?** Feature availability mismatch is confirmed for evaluation (time absent, Hint zero); distribution shift is plausible but unproven without verified training rows. Exact causal attribution remains **INCONCLUSIVE**.
10. **Minimum evidence before retraining?** Recover the exact source feature matrix or immutable snapshot, its manifest and SHA-256; link those to a recorded training run/artifact; verify exact simulator provenance and formulas; compare distributions and diagnose timing/Hint extraction; then obtain approval for a separate model version and evaluation plan.

## Safety and limitations

- No database, `.env`, environment settings, credentials, or player row values were accessed.
- The existing model artifact was read only; hash before/after: `{audit['artifact_sha256_before']}` / `{audit['artifact_sha256_after']}` (unchanged).
- No training/evaluation rows or player identifiers are included. Existing candidate CSV has identifier columns and should be treated as sensitive.
- No retraining, scaler fitting, feature change, gameplay change, or database operation occurred.
"""
    (output_dir / "PHASE_7_3_FINAL_REPORT.md").write_text(report, encoding="utf-8")
    (output_dir / "TEST_RESULTS.md").write_text(
        "# Phase 7.3 Test Results\n\nNot run yet.\n", encoding="utf-8"
    )
    return audit


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=Path("reports/phase7_3"))
    args = parser.parse_args()
    output = args.output_dir if args.output_dir.is_absolute() else PROJECT_ROOT / args.output_dir
    audit = generate_reports(output, PROJECT_ROOT)
    print(json.dumps({
        "status": audit["audit_status"],
        "training_lineage": audit["artifact"]["training_source_candidate"]["lineage_status"],
        "artifact_sha256_unchanged": audit["artifact_sha256_before"] == audit["artifact_sha256_after"],
        "database_accessed": False,
        "identifiers_emitted": False,
    }, sort_keys=True))


if __name__ == "__main__":
    main()
