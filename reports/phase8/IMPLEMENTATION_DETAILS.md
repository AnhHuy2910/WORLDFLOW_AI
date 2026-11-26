# Phase 8 Implementation Details

## Files changed

- `frontend/hint-strategy.js`: centralized the stable-cluster/strategy allowlist and neutral fallback.
- `frontend/app.js`: applies a mode class and localized optional prompt while retaining the existing explicit Hint action.
- `frontend/i18n.js`: added non-pressuring prompt copy in English and Vietnamese.
- `frontend/style.css`: added distinct neutral, prominent, and subtle button presentation; retained existing focus styles and responsive rules.
- `frontend/index.html`: associated the optional prompt with the Hint button and placed it beside the game toolbar.
- `tests/test_frontend_hint_strategy.cjs`: expanded mapping, fallback, availability, and no-auto-request wiring checks.
- `reports/phase8/PHASE_8_FINAL_REPORT.md`, `reports/phase8/IMPLEMENTATION_DETAILS.md`, `reports/phase8/TEST_RESULTS.md`: Phase 8 reports.

## Component and contract

`getHintPresentation(game)` reads `game.decision.stable_cluster`, the matching top-level `game.hint_strategy`, `game.status`, and `game.hint_used`. A missing, unsupported, or mismatched cluster/strategy pair returns neutral presentation. The Hint CTA is shown only when status is exactly `active` and the API explicitly reports `hint_used: false`. The stable cluster is the cluster for which backend chooses the snapshotted policy; a raw current-window cluster may differ.

`app.js:render()` applies one CSS mode class and controls prompt visibility. The existing click handler opens the position picker; only the confirmation handler sends `POST /api/v1/games/{game_id}/hints` with the player-selected position and existing request ID behavior.

## Architecture decisions

- Reuse the existing API fields. No endpoint or response schema changes.
- Keep cluster-to-mode mapping in one frontend utility.
- Keep Journey difficulty and all authorization/economic Hint rules in the backend.
- Keep unknown metadata neutral and avoid an independent frontend prediction or fallback strategy.
- Do not add exposure/click telemetry or experiment assignment without separate consent/governance approval.
