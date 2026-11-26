from __future__ import annotations

import json
import re

from pipelines.audit_kmeans_v2_lineage import (
    FEATURES,
    PROJECT_ROOT,
    _feature_parity_markdown,
    build_audit,
    feature_parity_rows,
    feature_statistics,
    inspect_training_candidate,
)


def test_missing_training_candidate_is_unverified(tmp_path):
    result = inspect_training_candidate(
        {"source": "missing/training.csv", "n_rows": 381}, tmp_path
    )

    assert result["candidate_found"] is False
    assert result["lineage_status"] == "UNVERIFIED"
    assert result["row_count"] is None


def test_candidate_provenance_and_identifier_values_are_not_returned(tmp_path):
    source = tmp_path / "training.csv"
    source.write_text(
        "username,player_id,win_rate,avg_guesses,guess_variability,avg_guess_time_ms,hint_game_rate\n"
        "PRIVATE_NAME,PRIVATE_PLAYER_ID,0.5,4,1.2,120000,0.2\n",
        encoding="utf-8",
    )
    result = inspect_training_candidate(
        {"source": "training.csv", "n_rows": 1}, tmp_path
    )

    assert result["candidate_found"] is True
    assert result["row_count"] == 1
    assert result["feature_columns_match_order"] is True
    assert result["contains_direct_identifier_columns"] is True
    assert result["provenance_columns_present"] is False
    assert result["lineage_status"] == "UNVERIFIED"
    assert "PRIVATE_NAME" not in json.dumps(result)
    assert "PRIVATE_PLAYER_ID" not in json.dumps(result)


def test_feature_statistics_include_missingness_and_percentiles():
    result = feature_statistics([0, 1, 2, 3, 4, None, float("nan")])

    assert result["count"] == 5
    assert result["missing_count"] == 2
    assert result["unique_count"] == 5
    assert result["mean"] == 2
    assert result["median"] == 2
    assert result["std"] == 2**0.5
    assert result["p05"] == 0.2
    assert result["p25"] == 1
    assert result["p75"] == 3
    assert result["p95"] == 3.8


def test_feature_contract_units_and_parity_report():
    rows = feature_parity_rows()

    assert tuple(row["feature"] for row in rows) == FEATURES
    assert all(row["formula_unit_parity"] == "MATCH" for row in rows)
    assert rows[3]["unit"] == "milliseconds"
    assert "Guess.elapsed_ms" in rows[3]["formula"]
    assert "duration" not in rows[3]["formula"].lower()
    assert rows[4]["unit"] == "ratio"
    assert all("cutoff" in row["cutoff_policy"].lower() for row in rows)
    rendered = _feature_parity_markdown(rows)
    assert "| avg_guess_time_ms |" in rendered
    assert rendered.count("| MATCH |") == 5
    assert "not proof that the current CSV values trained the artifact" in rendered


def test_actual_artifact_hash_and_reports_have_no_row_identifiers():
    before = __import__("hashlib").sha256(
        (PROJECT_ROOT / "artifacts" / "wordflow_personalization_v2.joblib").read_bytes()
    ).hexdigest()
    audit = build_audit(PROJECT_ROOT)
    serialized = json.dumps(audit, sort_keys=True)
    after = __import__("hashlib").sha256(
        (PROJECT_ROOT / "artifacts" / "wordflow_personalization_v2.joblib").read_bytes()
    ).hexdigest()

    assert audit["artifact_sha256_before"] == before
    assert audit["artifact_sha256_after"] == after
    assert audit["artifact_modified"] is False
    assert audit["database_accessed"] is False
    assert audit["artifact"]["training_source_candidate"]["lineage_status"] == "UNVERIFIED"
    assert audit["source_data"]["clean_input_matches_raw_01_fingerprint"] is True
    assert audit["source_data"]["raw_01"]["hint_count"]["nonzero_rows"] == 0
    assert audit["source_data"]["raw_02"]["hint_count"]["nonzero_rows"] == 1000
    assert "PRIVATE_PLAYER_ID" not in serialized
    assert "PRIVATE_NAME" not in serialized
    assert '"player_id"' not in serialized
    assert '"username"' not in serialized
    assert '"game_id"' not in serialized


def test_generated_reports_do_not_contain_identifiers():
    output = PROJECT_ROOT / "reports" / "phase7_3"
    files = [
        output / "PHASE_7_3_FINAL_REPORT.md",
        output / "FEATURE_PARITY_AUDIT.md",
        output / "DATA_AVAILABILITY_MATRIX.csv",
        output / "ARTIFACT_LINEAGE_AUDIT.json",
    ]
    uuid_pattern = re.compile(
        r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
    )
    for file in files:
        content = file.read_text(encoding="utf-8")
        assert not uuid_pattern.search(content)
        assert '"player_id"' not in content
        assert '"username"' not in content
        assert '"game_id"' not in content

