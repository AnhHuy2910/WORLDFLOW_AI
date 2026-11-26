# Phase 8 ? single implementation and evaluation plan

## Preconditions
1. Approve the UI-only meaning of the three presentations; confirm neutral fallback is always visible.
2. Select one primary experiment endpoint, baseline rate, minimum detectable effect, alpha/power, sample size and stopping rules before any real-player comparison.
3. Approve the purpose and consent basis for impression/click/outcome telemetry. Product Personalization consent must not be assumed to authorize Research evaluation; the approved governance contract keeps these purposes separate.
4. Decide whether Phase 8 includes a real A/B test. Without sticky player-level assignment and approved measurement, implement the UI contract only and mark efficacy NOT EVALUATED.

## Minimal code plan
- frontend/hint-strategy.js: map supported strategy to neutral/subtle/prominent modes; unknown/null maps neutral.
- frontend/app.js: render presentation from current game response; retain active/unused visibility and explicit position-picker flow.
- frontend/i18n.js: add localized, non-pressuring optional copy for modes and fallback.
- frontend/style.css: responsive visual distinction with sufficient contrast and visible keyboard focus.
- frontend/index.html: modify only if existing Hint prompt/CTA structure cannot express accessible copy.
- backend/main.py: no change for UI-only behavior; existing game_view contract supplies hint_strategy and Journey fields. Change only if an approved telemetry/assignment design proves it necessary.
- tests/test_frontend_hint_strategy.cjs: cover all three modes, null/unknown strategy, active/terminal state, already-used Hint, and no permission difference.
- Add pure backend contract tests only if backend validation logic changes. Keep existing API, Hint V1, consent, and Journey regression tests.

## API/database
UI-only implementation requires no new API response field and no migration. The current hint_strategy can be mapped client-side. No database field is required to render.
For A/B evaluation, the current source has no exposure/click events or sticky randomized UI assignment. Do not misuse synthetic experiment_group. If an A/B test is approved, design stable assignment and consent-scoped telemetry first; existing Event table may hold events but requires explicit schema/payload validation and consent/privacy review. A dedicated assignment table may be needed; migration need is not yet established.

## Test and UI verification
- Pure tests: mapping; unsupported values; fallback; same Hint permission in every mode.
- API regression: same free cost, one Hint/game, idempotent replay, terminal rejection, no Hint mutation to Journey/difficulty.
- Browser checks at desktop/mobile: layout, prompt visibility, screen reader labels, keyboard navigation, contrast/focus, localization, no auto-open/modal, Hint remains reachable in neutral mode.
- Integration checks in isolated approved test DB: create personalized and fallback games, verify response strategy, request Hint, inspect Hint/Event and confirm Journey/difficulty/wallet unchanged. No source DB.
- Re-run consent/provenance pure tests, KMeans lazy-loading tests when safe, Journey/API/Hint tests in isolated test environment.

## PASS criteria
- Unknown/null result always neutral; no missing Hint access.
- All modes use same backend endpoint, price, one-per-game and authorization.
- No automatic Hint; no strategy-driven wallet or Journey changes.
- Invalid model/cluster never leaks exception or invalid strategy to user.
- Consent/provenance rules unchanged and real features are not persisted unnecessarily.
- Responsive/accessibility/localization checks pass.
- If claiming efficacy: pre-registered eligible-only comparison meets the selected primary metric/sample-size protocol and separate governance approval; otherwise report efficacy NOT EVALUATED.

## Limitations
No real-player results exist. Cluster semantics are heuristic, training lineage is partial, and Phase 7.6 synthetic metrics are not human-behavior validation. Click/exposure telemetry and stable treatment assignment are absent. Phase 8 must not claim causal benefit without a governed experiment.
