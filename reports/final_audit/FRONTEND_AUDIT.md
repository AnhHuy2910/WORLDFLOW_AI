# Frontend Audit

**Result: PARTIAL — static source review completed; automated browser/Node tests unavailable.**

## Flows reviewed

- Account form has login/register modes, client-side username/password bounds, and optional research consent.
- `app.js` calls the versioned API with same-origin credentials; request failures are displayed through translated status messages. A network failure is distinguished from API errors.
- UI refreshes Journey, history, profile, and active game on sign-in. It supports active-game resume, history detail, pagination, abandon, logout, data export and account deletion.
- Game tiles and keyboard are rendered from server feedback, with DOM text APIs used for user-visible content.
- Buttons are guarded by a shared `busy` state. Journey selectors are controlled by server Journey state and disabled during active games.
- Hint button visibility depends on active-game state and `hint_used`. Missing/invalid strategy/cluster values resolve to neutral presentation in [frontend/hint-strategy.js](../../frontend/hint-strategy.js). Hint remains an explicit player action; the server call occurs only after selecting a position and confirming.

## Findings

### LOW — outdated Hint/AI status copy

At [frontend/index.html:38](../../frontend/index.html), the visible paragraph says “Hints and trained AI arrive in later weeks.” This is inconsistent with the current Hint UI and KMeans Hint presentation source. See finding 3 in the [final report](./FINAL_AUDIT_REPORT.md). No source copy was changed.

## Error, loading, and empty states

- API exceptions are caught by `work()` and shown through `showMessage()`. The visible message is based on server error code or a generic translated key; internal exception details are not injected into the DOM.
- `api()` assumes non-204 responses contain JSON. A proxy-generated non-JSON error would fall through to a generic request error rather than a specific status message; this is a minor resilience limitation, not demonstrated as a current production failure.
- History has an explicit empty row; profile and game panels show blank/empty-state copy when no data exists.
- There is no explicit in-progress spinner; controls are disabled while `busy`.

## Integration/fallback

- UI calls `/api/v1/games/{id}/hints`, `/api/v1/me/journey`, `/api/v1/me/history`, profile, data-export and deletion endpoints; static source route names match.
- Hint presentation validates the stable cluster and expected strategy pair. Unknown cluster/strategy or absent metadata gives the neutral optional mode; no beginner/intermediate/advanced label is used.
- On a 401, the UI resets to signed-out state. An API server response that is not JSON is a generic UI error as noted above.
- No Wallet controls or wallet API call are present.

## Automated UI validation

- `tests/test_frontend_hint_strategy.cjs` exists and checks presentation combinations and app wiring.
- Node.js is NOT AVAILABLE in this environment, and no frontend `package.json` was found. The CJS frontend test is NOT RUN — NOT AVAILABLE.
- Browser automation was NOT RUN — NOT AVAILABLE. No browser application was opened because runtime interaction could reach the prohibited live database.
