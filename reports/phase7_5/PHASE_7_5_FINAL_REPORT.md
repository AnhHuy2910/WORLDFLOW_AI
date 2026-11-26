# Phase 7.5 — Synthetic V2.1 Reproducibility & Feature Pipeline Validation

**Overall: PARTIAL.** Source and artifact audits plus isolated validator tests are complete. The DB-bound generator was not run; no V2.1 offline snapshot exists locally with recoverable per-Guess elapsed and linked Hint records, so no dataset, manifest of data, or KMeans evaluation was fabricated.

## Answers

1. **Correct V2.1 generator identified?** Yes: `pipelines/seed_synthetic_v2.py`, marker `synthetic-v2.1`. V1 seeds and V2 exporter are distinguished in `GENERATOR_AUDIT.md`.
2. **Offline execution?** No. Generator imports the application engine and opens a Session even for dry-run; dictionary reads also require DB. NOT RUN.
3. **Deterministic with fixed seed?** Seeded behavioral RNG is present, but runtime determinism is **NOT VERIFIED**; dictionary ordering is not explicit and Argon2 salts vary. No generated outputs/checksums were compared.
4. **Is Guess.elapsed_ms preserved by current exporter?** No. The current exporter does not project Guess rows or elapsed values.
5. **Is Hint usage preserved?** Only aggregate count in the old exporter, without individual Hint/Event linkage. That exporter targets `synthetic-v2`, not V2.1.
6. **Can all five features be built from local verified data?** No. Feature formulas/order are supported in the validator, but the necessary exact V2.1 source snapshot is unavailable.
7. **Dataset provenance and SHA-256?** No dataset was created, so no dataset checksum exists. A non-dataset status manifest records this explicitly.
8. **Quality or leakage issues?** Runtime data-quality counts are NOT RUN. The offline validator checks these conditions on supplied normalized snapshots and was tested using isolated fixtures.
9. **Ready for KMeans evaluation?** No. No eligible feature-complete dataset.
10. **Artifact changed?** No. Hash before/after `143dd89bb8a82e64ec0e1688ff6c090a7350ec7b84730958478d9dc1330326ef` / `143dd89bb8a82e64ec0e1688ff6c090a7350ec7b84730958478d9dc1330326ef`; feature order, scaler parameters, and centroids unchanged: `True`, `True`, `True`.

## Scope and safety

- Generator source and data pipeline inspected statically; generator, exporters, Spark, database, migration, seed, and inference were not executed.
- No `.env`, credentials, real player data, or database connection was accessed.
- No generator behavior, KMeans, feature formula/order, or artifact was changed.
- Runtime reproducibility, dataset-level validation, and model evaluation remain **NOT RUN / BLOCKED** by the database-bound generator and missing feature-complete export.

See `TEST_RESULTS.md` for focused and regression test counts. This phase does not evaluate clustering quality and does not authorize retraining or the next phase.

## Verification results

- Phase 7.5: **12 passed**; Phase 7.4: **12 passed**; Phase 7.3: **6 passed**; Phase 7.2: **5 passed**; Phase 7.1: **6 passed**. Total **41 passed, 0 failed**, all group exit codes 0.
- AST/compile: **PASS**. Database, generator runtime, export, Spark, KMeans evaluation, and full suite: **NOT RUN**.
