# KMeans V2 and Hint Personalization Audit

**Result: PARTIAL — code and artifact inference were checked offline; live deployment and behavioral effects were not evaluated.**

## Artifact and feature contract

- `PersonalizationService` resolves `artifacts/wordflow_personalization_v2.joblib` relative to the project root and loads model, scaler, feature names, cluster mapping, policy config, and version on first use.
- Importing the API does not eagerly load the artifact. The lazy service caches one instance.
- Constructor validation requires the artifact's feature tuple to equal:
  1. `win_rate`
  2. `avg_guesses`
  3. `guess_variability`
  4. `avg_guess_time_ms`
  5. `hint_game_rate`
- Offline tests loaded the existing artifact and successfully ran inference against the exact V2 feature contract. No training, replacement, or overwrite was performed.
- Numeric, missing, NaN and infinite input checks exist before scaling. The real-player feature builder returns no window for incomplete/invalid data and requires a complete non-overlapping 10-game window.

## Eligibility, features, and consent

- Real-player analysis requires explicit production namespace/player markers and current `product_personalization` consent with complete coverage and matching policy version.
- Feature collection is restricted to eligible completed Journey games after the current grant and before cutoff. The builder excludes synthetic/unmarked games and does not return raw guesses, solutions, or player IDs.
- `avg_guess_time_ms` is the mean of per-game means for available elapsed values; if no usable time exists in a window, the defined fallback is `0.0`. Missing/invalid records are screened before aggregation.
- The KMeans artifact feature order is exact; derived `avg_difficulty` and `difficulty_variability` are present in aggregate feature objects but are not in the artifact's five-feature input tuple.

## Cluster mapping and frontend presentation

- Code validates clusters against the loaded artifact policy and allowlists supported Hint strategies.
- Presentation mapping is 0 → `do_not_push_hint`/neutral, 1 → `proactive_optional_hint`/prominent optional, and 2 → `keep_hint_available`/subtle optional in the current frontend contract. These are policy identifiers, not skill tiers. This audit does not describe any cluster as beginner, intermediate, or advanced.
- Missing, unknown, or mismatched cluster/strategy values fall back to neutral presentation. Hint availability remains controlled by active-game and one-use state, and a player explicitly selects and confirms a letter.
- Source retains KMeans difficulty-change/recommendation fields as unapplied diagnostic metadata. Journey remains authoritative for actual level; the offline regression test asserts the created game level does not change due to the model.
- The fallback boundary catches general non-SQLAlchemy exceptions and continues with a non-personalized game. That protects gameplay availability, but no sanitized aggregate failure metric is emitted; detection of repeated model failures is therefore PARTIAL.

## Test evidence and limitations

- The selected offline pytest batch passed tests covering feature order, temporal/provenance filtering, missing elapsed values, artifact inference, invalid features, cluster policy, model fallback, Hint limits, and Journey difficulty authority.
- Frontend JS assertions in `tests/test_frontend_hint_strategy.cjs` were NOT RUN — NOT AVAILABLE because Node.js is unavailable.
- PostgreSQL-backed end-to-end KMeans/consent tests were NOT RUN — SAFETY.
- No real-player controlled experiment, counterfactual evaluation, or win-rate uplift test was run. No claim that personalization improves winning or player outcomes is supported by this audit.
- Active deployed artifact bytes/checksum, dependency compatibility in production, and runtime model load behavior are not independently evaluated beyond the offline inference test.

## Recommendation

Keep Journey authoritative and preserve neutral fallback. Before release, monitor model initialization/inference failure rates using privacy-safe aggregate diagnostics; do not log player identifiers, raw feature values, or credential-bearing exception strings. Treat any efficacy claim as NOT EVALUATED until supported by a suitably governed experiment.
