# Data Quality Report

## Dataset status

No Phase 7.5 dataset was created, so empirical duplicate, missingness, elapsed, Hint-link, feature-domain, window-overlap, and player-split counts are **NOT RUN**. No zero-row/empty evaluation dataset is represented as a successful result.

## Validator checks implemented and exercised with isolated in-memory test fixtures

- Duplicate player/game/Guess/Hint/Event keys and duplicate game/guess-index pairs.
- Games without 1–6 Guess rows; orphan Guess, Hint, Event, or player links.
- Null, zero, negative, non-integer, and generator-out-of-range elapsed values.
- Missing/duplicate guess_submitted and hint_used Event links.
- More than one Hint per game, invalid Hint type/cost, invalid timestamps/status/difficulty.
- Forbidden direct identifiers, words/feedback, raw JSON payload fields, and non-pseudonymous key formats.
- Exact manifest source/version/seed/feature-order/content checksum.
- Complete ten-game non-overlapping windows and player split leakage.
- Feature domains for all five KMeans inputs.

These tests verify validator behavior only. They do not establish quality of a generated V2.1 cohort or prove generator runtime reproducibility.
