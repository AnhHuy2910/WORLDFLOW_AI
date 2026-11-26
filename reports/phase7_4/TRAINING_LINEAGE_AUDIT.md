# Training Lineage Audit

**Classification: PARTIAL**. The artifact metadata records source candidate `artifacts\personalization_evaluation\window_predictions.csv` and a row count. The current candidate exists with 381 rows, matching the recorded 381, and its five feature headers are in expected order. These are partial evidence only.

- Candidate SHA-256: `1bdc0c6fa9a69e8aff11a2b4874d09b1f0f1dc970e4f573d19c7612e8cf1bb4d`.
- Artifact records matching input SHA-256: `False`.
- Related source manifest: `False`.
- Provenance columns: `False`.
- Sensitive identifier columns present: `True`. No identifier values or header names are reproduced here.
- Exact input bytes and provenance tied to this artifact: **not verified**.

Training feature distributions are **NOT EVALUATED — TRAINING LINEAGE UNVERIFIED**. The CSV was not read for feature values. Path/row-count agreement is not treated as proof of training lineage. No training/evaluation distribution-shift claim is supported.


Additional candidate metadata: format `csv`, rows `381` versus artifact rows `381`, header order match `True`, source manifest present `False`, provenance columns present `False`, candidate modified at `2026-11-18T05:36:59.080765+00:00`. Direct identifier values were not read into the report.

Row count handling: Phase 7.4 did not parse candidate CSV records. It reused the prior Phase 7.3 row-count metadata only because the current file SHA-256 matches the hash recorded by that audit; Phase 7.4 read the CSV header only.
