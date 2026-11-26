# Hint decision pipeline trace

~~~mermaid
flowchart TD
 A[POST create game] --> B{Provenance}
 B -->|synthetic v2.1| C[Read completed synthetic games]
 B -->|explicit real + product consent| D[Read eligible real games]
 B -->|unknown/test/no consent| Z[Skip personalized inference]
 C --> E[Aggregate non-overlap 10-game features]
 D --> E
 E --> F{Complete window?}
 F -->|no| Z
 F -->|yes| G[Lazy-load scaler and KMeans]
 G --> H[Predict and smooth cluster]
 H --> I[Map role and hint strategy]
 I --> J{Validate result}
 J -->|invalid/error| Z
 J -->|valid| K[Persist game policy metadata]
 Z --> L[Journey/default difficulty]
 K --> M[game_view allowlists strategy]
 M --> N[Frontend changes prompt emphasis]
 N --> O[Player manually requests position]
 O --> P[POST Hint API]
 P --> Q[Lock owned game]
 Q --> R{Matching idempotency replay?}
 R -->|yes| S[Return saved result]
 R -->|no| T{Active and no existing Hint?}
 T -->|no| U[409]
 T -->|yes| V[Read selected Solution letter]
 V --> W[Insert cost-0 Hint and event]
 W --> X[Flush in request transaction]
~~~

| Stage | File/function | Input/output and condition | Side effect/fallback |
|---|---|---|---|
| History | personalization.py build_feature_windows; real_personalization.py build_real_player_feature_windows | Synthetic V2.1 filter or explicit real + consent + game eligibility | Read only; fewer than 10 -> no window |
| Features | real_personalization.py aggregate_kmeans_features/_make_windows | Five ordered features per non-overlapping ten games | In-memory; invalid game/window skipped |
| Eligibility | classify_player_provenance/product_personalization_consent_start; main.py create_game | Explicit provenance, complete purpose coverage/current matching grant, cutoff | Missing/unknown -> no real history inference |
| Inference | PersonalizationService.predict/predict_stable_cluster; lazy proxy | Existing scaler and KMeans artifact | Lazy load; create_game catches model exceptions |
| Mapping | main.py validated_personalization_policy and artifact mappings | Cluster -> role/policy/strategy, validates cluster and allowlist | Invalid result -> default path |
| Game | main.py create_game/game_view | Journey owns actual difficulty; policy metadata saved | Game and events written in request transaction |
| UI | frontend/hint-strategy.js and app.js | Active, unused Hint; proactive only promotes prompt | No Hint API call yet |
| Hint | main.py use_hint; HintInput | Authenticated owner, position 0-4, active state, one/game | Saves selected letter, Hint cost 0, hint_used event |
| Transaction | backend/db.py get_db | Session transaction wraps request | Normal completion commits; exception rolls back |

Cluster assignment, heuristic interpretation, UI strategy, and Hint execution are separate layers. The strategy never autonomously issues a Hint or changes Journey difficulty.
