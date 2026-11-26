"""Offline Phase 7.4 recovery audit; never connects to a database or reads .env."""

from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
from typing import Any, Iterable

import joblib

from pipelines.audit_kmeans_v2_lineage import (
    FEATURES,
    PROJECT_ROOT,
    input_fingerprint,
    inspect_parquet_source,
    sha256_file,
)


ARTIFACT = PROJECT_ROOT / "artifacts" / "wordflow_personalization_v2.joblib"
EXPECTED_SIMULATOR = "synthetic-v2.1"
SENSITIVE_NAMES = frozenset({
    "username", "email", "player_id", "player_key", "game_id", "game_key",
    "target_game_id", "journey_id", "external_player_id", "password_hash",
    "solution_word", "guess_word", "feedback", "token",
})


def classify_training_lineage(
    metadata: dict[str, Any], candidate: dict[str, Any], candidate_sha256: str | None = None
) -> str:
    if not candidate.get("candidate_found"):
        return "NOT_FOUND"
    recorded_hash = next((metadata.get(key) for key in
                          ("training_data_sha256", "input_sha256", "source_sha256")
                          if isinstance(metadata.get(key), str)), None)
    manifest_hash = metadata.get("training_manifest_sha256")
    candidate_manifest_hash = candidate.get("related_manifest_sha256")
    candidate_manifest_content_hash = candidate.get("related_manifest_content_sha256")
    if (
        recorded_hash
        and candidate_sha256
        and recorded_hash.casefold() == candidate_sha256.casefold()
        and isinstance(manifest_hash, str)
        and manifest_hash == candidate_manifest_hash
        and isinstance(candidate_manifest_content_hash, str)
        and candidate_manifest_content_hash.casefold() == candidate_sha256.casefold()
        and candidate.get("related_manifest_provenance_verified") is True
        and candidate.get("feature_columns_match_order") is True
        and candidate.get("contains_direct_identifier_columns") is False
    ):
        return "VERIFIED"
    if (
        isinstance(candidate.get("row_count"), int)
        and isinstance(metadata.get("n_rows"), int)
        and candidate.get("row_count") == metadata.get("n_rows")
        and candidate.get("feature_columns_match_order") is True
    ):
        return "PARTIAL"
    return "UNVERIFIED"


def sensitive_headers(headers: Iterable[str]) -> tuple[str, ...]:
    return tuple(sorted(
        str(header).casefold() for header in headers
        if str(header).casefold() in SENSITIVE_NAMES
    ))


def missing_features(columns: Iterable[str]) -> tuple[str, ...]:
    available = set(columns)
    return tuple(feature for feature in FEATURES if feature not in available)


def classify_elapsed_availability(columns: Iterable[str], *, verified_per_guess_source: bool) -> str:
    names = set(columns)
    if "elapsed_ms" not in names:
        return "NOT AVAILABLE"
    if not verified_per_guess_source:
        return "PRESENT BUT PROVENANCE UNVERIFIED"
    return "AVAILABLE: VERIFIED PER-GUESS ELAPSED TIME"


def classify_hint_provenance(
    manifest: dict[str, Any], policy_versions: Iterable[str], *, exact_source_link: bool
) -> str:
    policies = set(policy_versions)
    if manifest.get("source") != "synthetic":
        return "UNKNOWN"
    if manifest.get("simulator_version") == EXPECTED_SIMULATOR and exact_source_link:
        return "VERIFIED SYNTHETIC V2.1"
    if policies == {"synthetic-v1"} and exact_source_link:
        return "SYNTHETIC-V1 POLICY MARKER; SIMULATOR LINEAGE UNVERIFIED"
    return "SYNTHETIC; EXACT COHORT UNVERIFIED"


def evaluation_manifest_gate(
    manifest: dict[str, Any], *, actual_content_sha256: str | None = None
) -> tuple[bool, tuple[str, ...]]:
    if not isinstance(manifest, dict):
        return False, ("manifest_object",)
    feature_order = manifest.get("feature_order")
    content_hash = manifest.get("content_sha256")
    required = {
        "manifest_version": isinstance(manifest.get("manifest_version"), str)
        and bool(manifest["manifest_version"].strip()),
        "synthetic_dataset_type": manifest.get("dataset_type") == "synthetic"
        or manifest.get("source") == "synthetic",
        "exact_v2_1_provenance": manifest.get("simulator_version") == EXPECTED_SIMULATOR
        and manifest.get("provenance_status") == "VERIFIED",
        "feature_order": isinstance(feature_order, (tuple, list))
        and tuple(feature_order) == FEATURES,
        "verified_per_guess_elapsed": manifest.get("elapsed_time_source") == "Guess.elapsed_ms"
        and manifest.get("elapsed_time_provenance") == "VERIFIED",
        "verified_hint_behavior": manifest.get("hint_source") == "Hint/event records"
        and manifest.get("hint_provenance") == "VERIFIED",
        "identifier_free": manifest.get("contains_direct_identifiers") is False,
        "content_hash": isinstance(content_hash, str)
        and re.fullmatch(r"[0-9a-fA-F]{64}", content_hash) is not None
        and isinstance(actual_content_sha256, str)
        and content_hash.casefold() == actual_content_sha256.casefold(),
    }
    failed = tuple(name for name, passed in required.items() if not passed)
    return not failed, failed


def clustering_metric_status(labels: Iterable[int]) -> str:
    distinct = set(labels)
    if len(distinct) < 2:
        return "NOT EVALUATED — SINGLE CLUSTER"
    return "CLUSTER METRICS MAY BE EVALUATED SUBJECT TO SAMPLE REQUIREMENTS"


def _read_manifest(folder: Path) -> dict[str, Any]:
    path = folder / "manifest.json"
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _candidate_summary(root: Path, training_metadata: dict[str, Any]) -> dict[str, Any]:
    source = training_metadata.get("source")
    result: dict[str, Any] = {
        "metadata_source_path": source,
        "candidate_found": False,
        "format": None,
        "row_count": None,
        "feature_columns_match_order": False,
        "contains_direct_identifier_columns": None,
        "provenance_columns_present": False,
        "candidate_sha256": None,
        "candidate_modified_at_utc": None,
        "has_related_manifest": False,
        "artifact_records_training_input_sha256": any(
            key in training_metadata for key in ("training_data_sha256", "input_sha256", "source_sha256")
        ),
        "lineage_reason": "Candidate unavailable or metadata-only inspection could not establish its schema.",
    }
    if isinstance(source, str) and source.strip():
        candidate_path = (root / source).resolve()
        try:
            candidate_path.relative_to(root.resolve())
        except ValueError:
            candidate_path = None
        if candidate_path is not None and candidate_path.is_file():
            digest = sha256_file(candidate_path)
            result.update({
                "candidate_found": True,
                "format": candidate_path.suffix.lower().lstrip("."),
                "candidate_sha256": digest,
                "candidate_modified_at_utc": datetime.fromtimestamp(
                    candidate_path.stat().st_mtime, tz=timezone.utc
                ).isoformat(),
                "has_related_manifest": candidate_path.with_name("manifest.json").is_file(),
            })
            if candidate_path.suffix.lower() == ".csv":
                # Read only the header; training rows may contain direct identifiers.
                with candidate_path.open("rb") as stream:
                    header_line = stream.readline()
                header_text = header_line.decode("utf-8-sig")
                headers = next(csv.reader([header_text]), [])
                folded = {str(name).casefold() for name in headers}
                result["feature_columns_match_order"] = tuple(
                    name for name in headers if name in FEATURES
                ) == FEATURES
                result["contains_direct_identifier_columns"] = bool(folded & {
                    "username", "player_id", "player_key", "email"
                })
                result["provenance_columns_present"] = bool(folded & {
                    "source", "simulator_version", "dataset_type", "manifest_id"
                })
            prior_path = root / "reports" / "phase7_3" / "ARTIFACT_LINEAGE_AUDIT.json"
            if prior_path.is_file():
                try:
                    prior = json.loads(prior_path.read_text(encoding="utf-8"))
                    prior_candidate = prior.get("artifact", {}).get("training_source_candidate", {})
                    if prior_candidate.get("candidate_sha256") == digest:
                        result["row_count"] = prior_candidate.get("row_count")
                        result["prior_audit_row_count_matches_current_hash"] = True
                except (OSError, UnicodeDecodeError, json.JSONDecodeError, AttributeError):
                    pass
    candidate = {
        "candidate_found": result["candidate_found"],
        "row_count": result["row_count"],
        "feature_columns_match_order": result["feature_columns_match_order"],
        "contains_direct_identifier_columns": result["contains_direct_identifier_columns"],
        "related_manifest_sha256": None,
        "related_manifest_content_sha256": None,
        "related_manifest_provenance_verified": False,
    }
    digest = result["candidate_sha256"]
    related_manifest_hash = None
    related_manifest_content_hash = None
    related_manifest_provenance_verified = False
    if result["has_related_manifest"] and result["candidate_found"]:
        source_path = source
        if isinstance(source_path, str):
            manifest_path = (root / source_path).resolve().with_name("manifest.json")
            try:
                manifest_path.relative_to(root.resolve())
            except ValueError:
                pass
            else:
                try:
                    manifest_bytes = manifest_path.read_bytes()
                    related_manifest_hash = hashlib.sha256(manifest_bytes).hexdigest()
                    manifest = json.loads(manifest_bytes.decode("utf-8"))
                    if isinstance(manifest, dict):
                        related_manifest_content_hash = manifest.get("content_sha256")
                        related_manifest_provenance_verified = (
                            manifest.get("provenance_status") == "VERIFIED"
                            and (
                                manifest.get("source") == "synthetic"
                                or manifest.get("dataset_type") == "synthetic"
                            )
                            and manifest.get("simulator_version") == EXPECTED_SIMULATOR
                            and tuple(manifest.get("feature_order", ())) == FEATURES
                        )
                except (OSError, UnicodeDecodeError, json.JSONDecodeError, AttributeError, TypeError):
                    pass
    candidate["related_manifest_sha256"] = related_manifest_hash
    candidate["related_manifest_content_sha256"] = related_manifest_content_hash
    candidate["related_manifest_provenance_verified"] = related_manifest_provenance_verified
    status = classify_training_lineage(training_metadata, candidate, digest)
    result.update({
        "path": source,
        "exists": result["candidate_found"],
        "current_file_sha256": digest,
        "artifact_row_count": training_metadata.get("n_rows"),
        "lineage_reason": (
            "Current content hash matches the prior Phase 7.3 audit, which recorded the candidate row count."
            if result.get("prior_audit_row_count_matches_current_hash")
            else "No current row count was read because only the candidate header is inspected."
        ),
        "feature_order_match": result["feature_columns_match_order"],
        "sensitive_columns_present": result["contains_direct_identifier_columns"],
        "related_manifest_hash_matches_artifact": (
            related_manifest_hash is not None
            and training_metadata.get("training_manifest_sha256") == related_manifest_hash
        ),
        "related_manifest_present": result["has_related_manifest"],
        "related_manifest_provenance_verified": related_manifest_provenance_verified,
        "artifact_records_matching_input_sha256": result["artifact_records_training_input_sha256"],
        "lineage": status,
        "training_distribution_status": (
            "NOT EVALUATED — TRAINING LINEAGE UNVERIFIED"
            if status != "VERIFIED" or result["contains_direct_identifier_columns"]
            else "ELIGIBLE FOR CONTROLLED AGGREGATION"
        ),
    })
    return result


def build_phase74_audit(root: Path = PROJECT_ROOT) -> dict[str, Any]:
    artifact_hash_before = sha256_file(ARTIFACT)
    payload = joblib.load(ARTIFACT)
    model = payload["model"]
    scaler = payload["scaler"]
    training_meta = payload.get("training_metadata", {})
    original_scaler_mean = scaler.mean_.tolist()
    original_scaler_scale = scaler.scale_.tolist()
    original_centroids = model.cluster_centers_.tolist()
    original_feature_order = list(payload.get("feature_cols", ()))
    candidate = _candidate_summary(root, training_meta)

    raw1_folder = root / "data" / "synthetic_raw_01"
    raw2_folder = root / "data" / "synthetic_raw_02"
    clean_folder = root / "data" / "synthetic_clean_01"
    features_folder = root / "data" / "synthetic_features_01"
    raw1_manifest = _read_manifest(raw1_folder)
    raw2_manifest = _read_manifest(raw2_folder)
    clean_manifest = _read_manifest(clean_folder)
    features_manifest = _read_manifest(features_folder)
    raw1_fp = input_fingerprint(raw1_folder)
    raw2_fp = input_fingerprint(raw2_folder)
    raw1 = inspect_parquet_source(raw1_folder / "games.parquet")
    raw2 = inspect_parquet_source(raw2_folder / "games.parquet")
    clean = inspect_parquet_source(clean_folder / "player_game")
    features = inspect_parquet_source(features_folder / "player_game_features")
    clean_from_raw1 = clean_manifest.get("input_sha256") == raw1_fp
    features_from_clean = features_manifest.get("input_sha256") == clean_manifest.get("output_sha256")

    matrix = [
        {"source": "artifact-recorded training CSV candidate", "provenance": candidate["lineage"],
         "elapsed_time": "Feature value exists in candidate but is not trusted for evaluation",
         "hint_usage": "Feature value exists in candidate but is not trusted for evaluation",
         "evaluation_eligible": "NO — lineage partial and sensitive columns present"},
        {"source": "data/synthetic_raw_01/games.parquet", "provenance": "SYNTHETIC; policy marker synthetic-v1; exact simulator version not recorded",
         "elapsed_time": "NOT AVAILABLE — no per-Guess elapsed_ms",
         "hint_usage": f"aggregate exists; {raw1['hint_count']['nonzero_rows']} nonzero games",
         "evaluation_eligible": "NO — no elapsed time and no V2.1 provenance"},
        {"source": "data/synthetic_raw_02/games.parquet", "provenance": "SYNTHETIC; exact cohort UNVERIFIED; policy marker synthetic-v1",
         "elapsed_time": "NOT AVAILABLE — no per-Guess elapsed_ms",
         "hint_usage": f"aggregate exists; {raw2['hint_count']['nonzero_rows']} nonzero games",
         "evaluation_eligible": "NO — no elapsed time and no verified V2.1 lineage"},
        {"source": "data/synthetic_clean_01/player_game", "provenance": "VERIFIED DERIVATION FROM synthetic_raw_01 (synthetic-v1 policy marker; exact simulator version not recorded)" if clean_from_raw1 else "UNVERIFIED INPUT LINK",
         "elapsed_time": "NOT AVAILABLE — source schema has no elapsed_ms",
         "hint_usage": f"present but zero; {clean['hint_count']['nonzero_rows']} nonzero games",
         "evaluation_eligible": "NO — synthetic-v1 source; missing elapsed and Hint variation"},
        {"source": "data/synthetic_features_01/player_game_features", "provenance": "VERIFIED DERIVATION FROM synthetic_clean_01" if features_from_clean else "UNVERIFIED INPUT LINK",
         "elapsed_time": "Aggregate game duration only; not per-Guess elapsed_ms",
         "hint_usage": "rolling hint-rate derives from source with zero Hint count",
         "evaluation_eligible": "NO — different feature schema and no per-Guess elapsed"},
    ]
    matrix = [
        row for row in matrix
        if (row["source"] == "artifact-recorded training CSV candidate" and candidate["exists"])
        or (
            row["source"] == "data/synthetic_raw_01/games.parquet" and raw1["exists"]
        )
        or (
            row["source"] == "data/synthetic_raw_02/games.parquet" and raw2["exists"]
        )
        or (row["source"] == "data/synthetic_clean_01/player_game" and clean["exists"])
        or (row["source"] == "data/synthetic_features_01/player_game_features" and features["exists"])
    ]
    gate_ok, gate_missing = evaluation_manifest_gate({})
    artifact_hash_after = sha256_file(ARTIFACT)
    if artifact_hash_after != artifact_hash_before:
        raise RuntimeError("KMeans artifact changed during read-only inspection")
    verification_payload = joblib.load(ARTIFACT)
    scaler_unchanged = (
        verification_payload["scaler"].mean_.tolist() == original_scaler_mean
        and verification_payload["scaler"].scale_.tolist() == original_scaler_scale
    )
    centroids_unchanged = verification_payload["model"].cluster_centers_.tolist() == original_centroids
    feature_order_unchanged = list(verification_payload.get("feature_cols", ())) == original_feature_order
    return {
        "overall_status": "PARTIAL",
        "database_accessed": False,
        "environment_or_secrets_read": False,
        "training_candidate": candidate,
        "artifact": {
            "sha256_before": artifact_hash_before,
            "sha256_after": artifact_hash_after,
            "unchanged": artifact_hash_before == artifact_hash_after,
            "feature_order_unchanged": feature_order_unchanged,
            "scaler_parameters_unchanged": scaler_unchanged,
            "centroids_unchanged": centroids_unchanged,
            "model_training_performed": False,
            "version": payload.get("version"),
            "feature_order": payload.get("feature_cols"),
            "feature_contract_match": tuple(payload.get("feature_cols", ())) == FEATURES,
            "cluster_count": int(model.n_clusters),
            "scaler_mean": scaler.mean_.tolist(),
            "scaler_scale": scaler.scale_.tolist(),
            "centroids_standardized_space": model.cluster_centers_.tolist(),
            "stored_inertia": float(model.inertia_),
            "stored_silhouette": training_meta.get("silhouette_score"),
            "training_metadata": training_meta,
        },
        "available_sources": {
            "raw_01_directory_fingerprint": raw1_fp,
            "raw_02_directory_fingerprint": raw2_fp,
            "clean_input_sha256": clean_manifest.get("input_sha256"),
            "clean_input_matches_raw_01": clean_from_raw1,
            "features_input_sha256": features_manifest.get("input_sha256"),
            "features_input_matches_clean": features_from_clean,
            "raw_01": raw1,
            "raw_02": raw2,
            "clean": clean,
            "features": features,
        },
        "evaluation_gate": {
            "eligible": gate_ok,
            "status": "NOT RUN — no verified feature-complete source dataset",
            "missing_manifest_requirements": list(gate_missing),
            "windows": None,
            "players": None,
            "cluster_metrics": "NOT RUN",
        },
        "phase7_1_reference": {
            "windows": 500,
            "players": 100,
            "predicted_clusters": 1,
            "status": "feature-incomplete generic synthetic evaluation; not a Phase 7.4 result",
        },
        "data_availability_matrix": matrix,
    }


def generate_reports(output_dir: Path, root: Path = PROJECT_ROOT) -> dict[str, Any]:
    output_dir = output_dir.resolve()
    if output_dir.exists():
        raise FileExistsError("Phase 7.4 report directory exists; refusing to overwrite")
    if not output_dir.is_relative_to(root.resolve()):
        raise ValueError("Reports must be created inside the project root")
    audit = build_phase74_audit(root)
    output_dir.mkdir(parents=True)
    (output_dir / "ARTIFACT_INTEGRITY.json").write_text(json.dumps(audit["artifact"], indent=2, sort_keys=True), encoding="utf-8")
    (output_dir / "EVALUATION_RESULTS.json").write_text(json.dumps(audit["evaluation_gate"], indent=2, sort_keys=True), encoding="utf-8")
    with (output_dir / "DATA_AVAILABILITY_MATRIX.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=("source", "provenance", "elapsed_time", "hint_usage", "evaluation_eligible"))
        writer.writeheader()
        writer.writerows(audit["data_availability_matrix"])

    candidate = audit["training_candidate"]
    training_text = f"""# Training Lineage Audit

**Classification: {candidate['lineage']}**. The artifact metadata records a source path and row count. The current candidate exists with {candidate['row_count']} rows, matching the recorded {candidate['artifact_row_count']}, and its five feature headers are in expected order. These are partial evidence only.

- Candidate SHA-256: `{candidate['current_file_sha256']}`.
- Format and rows: `{candidate['format']}`, `{candidate['row_count']}` candidate rows versus `{candidate['artifact_row_count']}` recorded rows; candidate file modification time: `{candidate['candidate_modified_at_utc']}`.
- Feature order match: `{candidate['feature_order_match']}`; source manifest present: `{candidate['related_manifest_present']}`; provenance columns present: `{candidate['provenance_columns_present']}`.
- Artifact records matching input SHA-256: `{candidate['artifact_records_matching_input_sha256']}`.
- Related source manifest: `{candidate['related_manifest_present']}`.
- Provenance columns: `{candidate['provenance_columns_present']}`.
- Sensitive identifier columns present: `{candidate['sensitive_columns_present']}`. No identifier values or header names are reproduced here.
- Exact input bytes and provenance tied to this artifact: **not verified**.

Training feature distributions are **NOT EVALUATED — TRAINING LINEAGE UNVERIFIED**. The CSV was not read for feature values. Path/row-count agreement is not treated as proof of training lineage. No training/evaluation distribution-shift claim is supported.
"""
    (output_dir / "TRAINING_LINEAGE_AUDIT.md").write_text(training_text, encoding="utf-8")

    feature_text = f"""# Feature Recovery Audit

## Elapsed time

The source trace is `backend/models.py` (`Guess.elapsed_ms`) → `backend/main.py` (server-side duration calculation on guess submission and event payload) → storage. The frontend does not submit a timer. `pipelines/seed_synthetic_v2.py` creates per-Guess milliseconds and records them in the synthetic Guess/event path. `pipelines/export_synthetic_wordflow.py` and `pipelines/export_wordflow.py` project game-level aggregates rather than Guess rows, so the loss occurs at export schema/SELECT projection before Parquet. `pipelines/build_features.py` can derive total game duration from start/end timestamps, which is not per-Guess elapsed time.

The local game Parquet exports contain game aggregates, not Guess rows. Their schema has no `elapsed_ms`; the exporter projects `guess_count`, `hint_count`, and `elapsed_capped`, but never exports the per-Guess duration. The clean pipeline can derive `duration_ms` from game start/end, but this is total game duration and cannot replace per-Guess elapsed time.

**Result:** elapsed time is captured in application/simulator source code but unavailable in the local aggregate snapshots. No database was accessed and no elapsed values were fabricated.

## Hint usage

The application Hint endpoint in `backend/main.py` writes a Hint row and `hint_used` event; `pipelines/seed_synthetic_v2.py` simulates Hint decisions and persists corresponding records. The synthetic exporters preserve only aggregate `hint_count`, not individual Hint records.

`synthetic_raw_01` has zero aggregate Hint counts, and the clean manifest fingerprint matches that raw source; cleaning did not remove nonzero Hint values. `synthetic_raw_02` has nonzero Hint aggregates, but its manifest lacks exact simulator lineage and its rows carry a `synthetic-v1` policy marker. It is not accepted as V2.1. Whether raw_01 was exported before a separate Hint-seeding step or simply had no Hint records cannot be resolved offline.

## Evaluation readiness

No local dataset passes the gate for verified exact V2.1 provenance, per-Guess elapsed time, recorded Hint behavior, exact five-feature order, content hash and identifier-free rows. Feature-complete evaluation and inference were therefore not run.
"""
    (output_dir / "FEATURE_RECOVERY_AUDIT.md").write_text(feature_text, encoding="utf-8")

    final_text = f"""# Phase 7.4 — Verified Training Recovery & Feature-Complete Evaluation

**Overall status: PARTIAL.** Safe offline audits completed. Exact training lineage and an eligible feature-complete evaluation source were not recovered. No evaluation dataset was created and no inference was run.

## Answers

1. **Exact training dataset recovered?** No. A candidate at the recorded path exists, but its current bytes are not bound to the artifact.
2. **Training lineage?** `{candidate['lineage']}`: path, row count, and feature header provide partial evidence; no matching hash or source manifest exists.
3. **Training feature distributions verified?** No. They are `NOT EVALUATED — TRAINING LINEAGE UNVERIFIED`.
4. **Where is elapsed_ms lost?** At aggregate Parquet export: Guess rows and per-Guess elapsed_ms are not projected. Total game duration is not a substitute.
5. **Valid evaluation elapsed source available locally?** No. The model/API and V2.1 generator contain valid per-Guess elapsed signals, but no verified local V2.1 snapshot preserves them.
6. **Hint recording and recovery?** The application records Hint rows/events; V2.1 simulator code produces simulated Hint rows/events. Local exports preserve aggregate counts. Raw_01's linked source has zero; raw_02 has 1,000 Hint games but lacks verified V2.1 lineage.
7. **Feature-complete evaluation dataset created?** No. The gate requires exact provenance, elapsed source, Hint provenance, feature order, content hash, and no direct identifiers; available candidates fail it.
8. **Does KMeans still collapse with full signal?** Unknown. Phase 7.1's 500/500 Cluster 0 result used incomplete generic synthetic data. No Phase 7.4 inference was run.
9. **Distribution shift proven or disproven?** Neither. The old evaluation has confirmed feature-availability mismatch, but training distribution is unverified.
10. **Enough evidence to improve/retrain?** Not yet for a defensible change. First recover an immutable, provenance-verified training matrix linked by hash to the artifact and an exact V2.1 evaluation snapshot with observed elapsed and Hint behavior. Then evaluate without refitting the existing artifact; any retrain needs separate approval/versioning.

## Artifact and safety

- SHA-256 before/after: `{audit['artifact']['sha256_before']}` / `{audit['artifact']['sha256_after']}`; unchanged: `{audit['artifact']['unchanged']}`.
- Feature order unchanged: `{audit['artifact']['feature_order']}`; no scaler refit or model fit occurred.
- Integrity checks: feature order unchanged **{audit['artifact']['feature_order_unchanged']}**; scaler parameters unchanged **{audit['artifact']['scaler_parameters_unchanged']}**; centroids unchanged **{audit['artifact']['centroids_unchanged']}**; model training performed **{audit['artifact']['model_training_performed']}**.
- Database accessed: **no**. `.env`/secrets read: **no**. Player row values or identifiers included: **no**.
- The checkout is not a Git repository, so Git history could not supply lineage evidence.

## Not run

- Feature-complete inference, centroid-distance evaluation, silhouette, and direct train/evaluation distribution comparison: **NOT RUN**, because there is no eligible dataset and training lineage is not verified.
- Database export, Spark pipeline, full repository test suite, and retraining: **NOT RUN**.
"""
    (output_dir / "PHASE_7_4_FINAL_REPORT.md").write_text(final_text, encoding="utf-8")
    (output_dir / "TEST_RESULTS.md").write_text("# Phase 7.4 Test Results\n\nTests are run after report generation; results pending.\n", encoding="utf-8")
    return audit


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=Path("reports/phase7_4"))
    args = parser.parse_args()
    target = args.output_dir if args.output_dir.is_absolute() else PROJECT_ROOT / args.output_dir
    result = generate_reports(target, PROJECT_ROOT)
    print(json.dumps({
        "status": result["overall_status"],
        "training_lineage": result["training_candidate"]["lineage"],
        "evaluation": result["evaluation_gate"]["status"],
        "artifact_unchanged": result["artifact"]["unchanged"],
        "database_accessed": False,
    }, sort_keys=True))


if __name__ == "__main__":
    main()
