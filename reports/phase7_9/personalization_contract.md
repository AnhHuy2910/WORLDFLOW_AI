# WordFlow Hint personalization contract (design)

## Responsibility
Backend is authoritative for eligibility, feature building, KMeans prediction, artifact policy validation, and Journey/game state. Frontend only translates an allowlisted Hint strategy into presentation. KMeans never grants/revokes Hint permission, changes cost/limit, chooses the revealed position, or changes Journey difficulty.

## Input
- Provenance class and current product_personalization eligibility.
- Completed eligible game history after the current grant and before cutoff.
- At least one complete non-overlapping window of 10 games.
- Five ordered artifact features: win_rate, avg_guesses, guess_variability, avg_guess_time_ms, hint_game_rate.
- Valid KMeans cluster 0, 1, or 2 resolved through artifact mapping/policy.
- Existing Hint/game state: active status and hint_used.

## Current cluster mapping and proposed presentation
- 0 / do_not_push_hint -> neutral optional presentation.
- 1 / proactive_optional_hint -> prominent optional presentation.
- 2 / keep_hint_available -> subtle optional presentation.
These are UI interpretations of existing strings, not validated treatment rules. If cluster or strategy is missing/unknown, neutral presentation. All modes preserve the same Hint button, free cost, one-per-game rule, and explicit player action.

## Existing API output
POST/GET game response already exposes top-level hint_strategy (allowlisted or null), decision cluster/stable_cluster/behavior_role/policy, model_version, status, hint_used, Journey state and difficulty. Frontend can derive presentation from hint_strategy; no new endpoint/response field is necessary for the UI-only contract. The API does not currently expose a fallback_reason or CTA exposure/click telemetry. Do not add those without a measurement/governance need.

## Persistence
No new database field is needed for presentation: game decision metadata already stores strategy and cluster for a predicted game, and game_view provides the strategy. Do not store raw features for real players; current code avoids persisting them. No new personal identifiers should be introduced. For stable A/B assignment, decision_json per game is insufficient because the same player could switch arms; a dedicated assignment mechanism would need separate approval/design.

## Fallback
No result, null/unknown strategy, invalid cluster, no consent/coverage, unknown provenance, fewer than 10 eligible games, missing/invalid features, or artifact/model error => neutral UI. Hint remains accessible under the common gameplay rules. Ordinary model errors fall back in create_game; database errors are not treated as model fallback. Avoid user-facing internal error details. Technical counters should be aggregate and identifier-free; do not add telemetry before purpose/consent approval.
