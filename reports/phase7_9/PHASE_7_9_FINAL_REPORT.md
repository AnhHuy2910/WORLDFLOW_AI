# Phase 7.9 ? Personalization contract and implementation design

## Overall status: PARTIAL

A UI-only personalization contract can be defined using the existing game response; API and database changes are not needed to render presentation modes. Cluster-to-behavior semantics remain weakly supported because the training lineage is partial and the observed profiles are synthetic. CTA telemetry and sticky experiment assignment are absent, so causal evaluation is not ready.

## Current architecture and cluster semantics
The existing flow is history -> provenance/consent eligibility -> five-feature ten-game windows -> frozen StandardScaler/KMeans V2 -> cluster mapping/policy -> game decision metadata -> frontend Hint presentation -> explicit Hint request. Journey chooses actual difficulty.

| Cluster | Technical role/strategy | Phase 7.6 synthetic description | Confidence and limitation |
|---|---|---|---|
| 0 | high_performance_hint_light / do_not_push_hint | highest mean win rate, fewer guesses, low hint rate | Mapping is exact; semantic interpretation low confidence, synthetic-only |
| 1 | needs_support / proactive_optional_hint | lower win rate, more guesses and higher variability | Lowest-training-win heuristic; no skill label or treatment evidence |
| 2 | high_performance_hint_heavy / keep_hint_available | highest hint rate, middle win/guess profile | Hint-rate heuristic; close to C0 in centroid distance |

No beginner/intermediate/advanced labels are supported. Inference is deterministic for fixed inputs/artifact; Phase 7.6 subsampling measured fixed-assignment cluster-share composition only, not refit stability.

## Personalization contract
See personalization_contract.md. Backend controls eligibility and strategy, frontend derives presentation from existing allowlisted hint_strategy. Null/unknown -> neutral. All players retain identical Hint permission, free cost, one-per-game limit and explicit action. No API or database change is needed for UI-only presentation; no feature values need to be added to storage.

## UI presentation modes
Proposed mapping: cluster 0 neutral; cluster 2 subtle optional; cluster 1 prominent optional. Confidence is low and this is a presentation interpretation, not evidence of better outcomes.
- Neutral: existing toolbar CTA, same location and accessibility; active and unused only.
- Subtle: same CTA/location with restrained optional helper copy; no badge, modal, or interruption.
- Prominent: visually clearer CTA plus brief optional prompt; no auto-open, repeated animation, or blocking overlay.
- Mobile: keep CTA reachable in game action area without covering board; maintain touch target and focus states.
All modes preserve the standard button and do not pressure or force Hint. Null or unsupported values use neutral.

## Fallback and gameplay invariants
New/insufficient history, synthetic/test for real-player path, unknown provenance, missing/invalid consent, invalid features/cluster/strategy, or model unavailability use neutral presentation and common Hint behavior. Existing code catches ordinary model exceptions while preserving database error propagation. See gameplay_invariants.csv for all ten invariants and evidence.

## Evaluation contract
evaluation_metrics.csv defines primary engagement/timing/completion metrics and secondary outcome metrics, formulas, grain, sources, availability, and interpretation risk. Current sources have Hint usage and game/guess timestamps but no CTA impression/click events. A/B evaluation therefore needs telemetry and approval. Personalization Product consent must not silently authorize Research measurement. Use one stable randomized player-level variant, same Hint eligibility for arms, and predefine primary endpoint, sample size, MDE and stopping rules. Analyze by assigned arm (intention-to-treat); never mix synthetic and real cohorts. No A/B results are fabricated.

## Phase 8 plan
phase8_implementation_plan.md gives one bounded implementation plan. UI-only mapping can use frontend files and existing response, without a migration. If A/B testing is included, stable assignment and consent-scoped measurement need an approved design first; current per-game metadata does not prevent a player switching arms.

## Limitations and recommendation
Artifact source lineage remains partial; clusters have heuristic labels; Phase 7.6 evidence is synthetic; UI click/exposure and experiment assignment data are absent. Runtime PostgreSQL/real-player efficacy was not evaluated. Do not claim personalization effectiveness yet.

**Phase 8 can implement the UI-only presentation contract now after normal review, but Phase 8 evaluation is not ready until consent/measurement scope, assignment, and primary metric are approved. Overall Phase 7.9 status: PARTIAL.**
