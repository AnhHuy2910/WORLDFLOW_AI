# Phase 7.8 ? KMeans V2 Hint policy audit

## Overall status: PARTIAL

The pipeline is traceable and the three artifact clusters map to supported strategy names. However, strategies currently affect only frontend emphasis. Every player can manually request the same free, user-positioned Hint once per active game. This audit does not establish that the mapping improves gameplay or reflects real-player needs.

## Decision path
See hint_pipeline.md for the Mermaid diagram and source-stage table. Game creation classifies provenance; the real path requires Product Personalization coverage/current grant and qualifying completed post-consent games before cutoff. Synthetic V2.1 uses a separate path. Ten-game windows feed the frozen scaler/KMeans; stable cluster maps through artifact policy and backend validation. The model loads lazily. Journey controls actual difficulty; KMeans difficulty recommendation remains unapplied metadata.

Hint execution is separate: POST takes a player-selected position 0?4. Backend locks the owned game, checks idempotency, active status, and prior Hint, reads one Solution letter, then inserts a zero-cost Hint and event in the request transaction. It does not use cluster strategy to decide whether, when, or what content to reveal.

## Mapping and policy
| Cluster | Current strategy | Evidence / risk |
|---|---|---|
| 0 | do_not_push_hint | Artifact labels high_performance_hint_light. Button remains available. |
| 1 | proactive_optional_hint | Training heuristic selects lowest win-rate cluster as support. No intervention benefit measured. |
| 2 | keep_hint_available | Remaining clusters ordered by training hint rate. UI presentation matches cluster 0's secondary state. |

No cluster is labeled beginner/intermediate/advanced. Semantic labels are heuristics and original training lineage remains partial.

## Timing, frequency, economics
Hint is available immediately on an active game, including before a guess, and remains available until terminal status. No turn/time threshold or cooldown exists. The sole frequency limit is one Hint per game. It is free (cost 0); no WalletTransaction is created and insufficient balance is not applicable. A fresh request for terminal game returns 409. Matching idempotency replay is checked earlier and may return the saved result after game termination.

## Scenarios and fallback
Synthetic high-win feature vector mapped to Cluster 0/do_not_push_hint; a synthetic struggling vector mapped to Cluster 1/proactive_optional_hint. These are constructed feature-vector demonstrations only. Empty history returns no prediction; missing/non-finite features raise ValueError; unknown cluster raises KeyError. Game-creation exception fallback is source-reviewed, not API-executed. Full per-scenario evidence is in offline_scenario_results.csv; fallback_audit.csv separates checked behavior from risks.

A missing Solution row would cause attribute dereference failure before Hint/Event insertion; no domain-specific response exists. Referential integrity should prevent this under normal data. PostgreSQL row-lock concurrency is source-reviewed only.

## Phase 6 consent and provenance
Static source plus pure tests support explicit real provenance, complete Product Personalization coverage/current matching grant, cutoff, completed eligible games, and complete 10-game windows. Research is not used as substitute. Unknown, guest, test, synthetic, and legacy markers do not qualify as real. This audit did not query database or verify API runtime.

## Regression
85 passed, 0 failed, 0 skipped, 0 warnings; PYTEST_EXIT_CODE=0. Selected offline Phase 7.8, Phase 7.1?7.5, Phase 7 evaluation and real-personalization pure tests. Node helper test was not run because node was unavailable. PostgreSQL/API E2E, generator E2E, migration, and full suite were not run.

## Integrity and evidence
Artifact hash before/after: 143dd89bb8a82e64ec0e1688ff6c090a7350ec7b84730958478d9dc1330326ef, matching the Phase 7.7 reference. Journey and Hint source hashes are recorded and unchanged in artifact_integrity.json. No DB, .env contents, real-player data, or existing artifact/report was modified.

Confirmed: mapping coverage, UI-only strategy behavior, one free Hint/game code path, Journey isolation, static consent gates, offline inference examples.
Likely: cluster roles are only weakly interpretable because they originate from heuristics and training lineage is incomplete.
Unverified: real-player semantic validity, causal Hint benefit, timing/frequency desirability, PostgreSQL concurrency.
Potential issue: missing Solution reference produces an unhandled internal failure; valid FK-backed behavior was not affected in this audit.

## Recommendation
No production policy change is made. Before claiming personalized Hint behavior, decide whether strategies are intended only to prioritize UI prompts or to control availability/timing. A bounded Phase 7.9 can define that contract and outcome measures, then test presentation and endpoint invariants; PostgreSQL concurrency/API testing requires a separately approved test database.
