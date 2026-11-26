# Offline Phase 7 input contract

The evaluator is deliberately offline: it never opens a database or reads environment configuration. A trusted operator must provide a de-identified export produced through a verified read-only Phase 6 path. Do not use the legacy `pipelines/export_wordflow.py` output for this contract.

The input directory contains exactly:

- `manifest.json`
- `players.csv`
- `games.csv`

## `manifest.json`

The manifest has exactly these keys:

| Key | Required value / meaning |
|---|---|
| `schema_version` | `wordflow-phase7-real-export-v1` |
| `source_namespace` | `production` |
| `dataset_type` | `real` |
| `purpose` | `product_personalization` |
| `processing_cutoff` | ISO-8601 timestamp with timezone |
| `product_consent_policy_version` | Exact active Product Personalization policy version |
| `phase6_eligibility_version` | `phase6-real-v1`; exporter uses the current Phase 6 consent/provenance and time gates |

## `players.csv`

Exactly the following columns are accepted. `player_key` is a purpose-scoped, keyed HMAC-SHA-256 pseudonym (64 lowercase hex characters), not a username, UUID, or plain hash. The current consent fields must represent the latest applicable history event at the manifest cutoff after withdrawal/re-grant resolution by the Phase 6 source logic.

`player_key`, `source_namespace`, `is_guest`, `experiment_group`, `consent_purpose`, `consent_coverage_status`, `consent_history_complete_from`, `consent_latest_status`, `consent_latest_origin`, `consent_policy_version`, `consent_grant_effective_at`, `consent_grant_recorded_at`, `consent_is_current_at_cutoff`

Required real-player values are production namespace, non-guest, empty experiment group, Product Personalization purpose, complete coverage, latest `granted` event with `user_action` origin, matching policy version, and timezone-aware effective/recorded times no later than cutoff. The coverage start and grant must be consistent. These fields are not a replacement for source-side history resolution.

## `games.csv`

Exactly these columns are accepted:

`player_key`, `game_key`, `data_provenance`, `simulator_version`, `mode`, `policy_version`, `status`, `difficulty`, `started_at`, `ended_at`, `guess_count`, `avg_guess_time_ms`, `hint_count`

Both keys must be distinct purpose-scoped HMAC-SHA-256 pseudonyms, never raw database identifiers. Real feature games must have explicit `data_provenance=real`, blank simulator marker, `mode=journey`, supported Phase 6 policy version, start strictly after the player's current consent grant, and finish strictly before the processing cutoff. Only `won`/`lost` games with valid metrics contribute to 10-game KMeans windows. Eligible `abandoned` games can contribute to descriptive completion/abandonment counts but not to model windows. `avg_guess_time_ms` may be blank only when the game had no observed guess elapsed values; its formula must match Phase 6.

The exporter must use Phase 6 to validate per-game provenance, consent, and event-time validity before writing aggregate game metrics. Synthetic, browser-test, legacy, unknown, and conflicting provenance rows can appear only in the audit input for exclusion counts; none may contribute to metrics, cluster predictions, or figures.

## Outputs and privacy

`pipelines.phase7_evaluation` writes aggregate JSON/CSV and figures only. It never writes pseudonymous keys or per-player predictions. If no eligible 10-game windows exist, no model is loaded and no charts are generated.

Example (after an authorized export exists):

```powershell
python -m pipelines.phase7_evaluation --input-dir C:\secure\phase6-export --output-dir reports\phase7
```
