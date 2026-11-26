# Feature Recovery Audit

## Elapsed time

The API computes elapsed milliseconds server-side between the game start or preceding Guess timestamp and the current Guess submission, persists `Guess.elapsed_ms`, and adds it to the guess event payload. The frontend does not send a game timer. The Synthetic V2.1 generator also creates per-Guess milliseconds and persists them to Guess/event records.

The local game Parquet exports contain game aggregates, not Guess rows. Their schema has no `elapsed_ms`; the exporter projects `guess_count`, `hint_count`, and `elapsed_capped`, but never exports the per-Guess duration. The clean pipeline can derive `duration_ms` from game start/end, but this is total game duration and cannot replace per-Guess elapsed time.

**Result:** elapsed time is captured in application/simulator source code but unavailable in the local aggregate snapshots. No database was accessed and no elapsed values were fabricated.

## Hint usage

Application Hint API writes a Hint row and `hint_used` event. Synthetic V2.1 source code simulates Hint decisions and creates corresponding Hint/event records. Export snapshots preserve only aggregate `hint_count`.

`synthetic_raw_01` has zero aggregate Hint counts, and the clean manifest fingerprint matches that raw source; cleaning did not remove nonzero Hint values. `synthetic_raw_02` has nonzero Hint aggregates, but its manifest lacks exact simulator lineage and its rows carry a `synthetic-v1` policy marker. It is not accepted as V2.1. Whether raw_01 was exported before a separate Hint-seeding step or simply had no Hint records cannot be resolved offline.

## Evaluation readiness

No local dataset passes the gate for verified exact V2.1 provenance, per-Guess elapsed time, recorded Hint behavior, exact five-feature order, content hash and identifier-free rows. Feature-complete evaluation and inference were therefore not run.


## Source trace references

- Guess storage and timing: `backend/models.py` (`Guess.elapsed_ms`).
- Real guess timing write and event payload: `backend/main.py` guess submission path.
- Synthetic V2.1 elapsed/Hint generation: `pipelines/seed_synthetic_v2.py`.
- Aggregate export omission: `pipelines/export_synthetic_wordflow.py` and `pipelines/export_wordflow.py` schemas/projections.
- Aggregate feature derivation: `pipelines/build_features.py`; game duration remains distinct from per-Guess elapsed time.
- Hint persistence: Hint endpoint in `backend/main.py`; Hint aggregation is reduced to `hint_count` in exports.

The raw_01 policy marker is `synthetic-v1`; its manifest does not record an exact simulator version. Therefore this identifies a V1 policy marker but does not independently prove an exact simulator build.
