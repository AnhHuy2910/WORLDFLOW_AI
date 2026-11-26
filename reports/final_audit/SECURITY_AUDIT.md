# Security Audit

**Result: PARTIAL — source-only review; no exploit attempts, database access, or deployment inspection.**

## Findings

| # | Severity | File | Lines | Vulnerability | Confidence |
|---|----------|------|-------|---------------|------------|
| 1 | 🟡 MEDIUM | [backend/config.py](../../backend/config.py) | 18 | `cookie_secure` defaults to `False`; if production permits plaintext HTTP, the bearer session cookie can be transmitted without the Secure attribute. | 8/10 |

### 1. Session cookie Secure flag defaults off — MEDIUM

- **Trigger:** Production uses the default or a false override and permits HTTP or downgrade paths.
- **Impact:** A network-positioned attacker could obtain the session bearer token and access the victim's account, game history, consent, and account deletion functionality.
- **Evidence:** `Settings.cookie_secure` defaults to `False`; [backend/main.py:184](../../backend/main.py) passes that value to the session cookie. Cookie flags include HttpOnly and SameSite Strict, but no Secure flag is guaranteed by the source default.
- **Remediation:** Make Secure mandatory in production, enforce HTTPS, and set HSTS at the TLS edge. Verify actual deployment behavior without exposing environment configuration.
- **Confidence:** 8/10. Deployment overrides, TLS termination, and proxy behavior were not available to this source review.

## Controls observed in source

- Argon2 password hashing and random session tokens; only SHA-256 token hashes are persisted.
- Session expiry and revocation are checked on authenticated requests.
- Password request fields are excluded from model repr; request validation errors do not echo submitted values.
- Player-scoped lookup is used for game routes; account data export/deletion use the authenticated user's ID and deletion requires password verification.
- Mutation requests require an allowed Origin; session cookies are HttpOnly and SameSite Strict.
- Inputs are constrained by Pydantic schemas; usernames and guesses are normalized and allowlisted.
- Errors returned for unexpected exceptions are generic, and game solution is returned only after terminal status.

These are source observations, not proof of deployed security posture.

## Not evaluated / not run

- Cross-account and endpoint authorization tests against PostgreSQL: NOT RUN — SAFETY.
- Runtime cookie flags, reverse-proxy headers, HTTPS redirect/HSTS, rate limits across workers, and secret/config values: NOT EVALUATED.
- Database permissions, network exposure, deployment secrets, backup access control, and production logs: NOT EVALUATED.
- Exploitation, scanning, credential use, or live data changes: NOT RUN by design.

No `.env`, credentials, password values, or secret keys were read or reported.
