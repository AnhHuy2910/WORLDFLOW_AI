# Generator Audit

## Identity and configuration

- Script: `pipelines/seed_synthetic_v2.py`.
- Simulator marker: `synthetic-v2.1`. This is the V2.1 generator; `pipelines/generate_synthetic.py` and `pipelines/seed_simulated_players.py` use the V1 marker. The existing exporter labels/filters `synthetic-v2`, which is not interchangeable with V2.1.
- Default seed: `20261114`.
- Player groups: `{'strong': 25, 'good': 35, 'average': 25, 'weak': 15}` (100 configured players).
- Skill profiles: `{'strong': {'skill': 0.76, 'guess_speed': 1.0}, 'good': {'skill': 0.61, 'guess_speed': 1.08}, 'average': {'skill': 0.46, 'guess_speed': 1.16}, 'weak': {'skill': 0.32, 'guess_speed': 1.25}}`; the sampled skill is a seeded Gaussian around each group's configured mean and clamped to source bounds.
- Games per player: `(25, 60)` (theoretical total range 2,500–6,000; actual count not generated or claimed).
- Trajectories: `('improving', 'stable', 'declining', 'volatile')`; balanced 25 players per trajectory by source construction: `True`.
- Hint styles: `('rare', 'occasional', 'frequent', 'dependent', 'never')`; base probabilities `{'rare': 0.035, 'occasional': 0.13, 'frequent': 0.29, 'dependent': 0.43, 'never': 0.0}`; weighted profile assignment is coded: `True`.

## Behavior code contract

- Guess choice uses seeded `random.Random(seed)` and current candidate/allowed-word sets. A game stops on exact solution match or after at most 6 guesses; status is won/lost accordingly.
- Per-Guess `elapsed_ms` is generated as an integer using the seeded RNG, with code-derived bounds 25,000–325,000 ms; it is assigned directly to `Guess.elapsed_ms` and included in a synthetic `guess_submitted` Event payload.
- At most one reveal-letter Hint is considered per game, at the second guess; a persisted Hint record and `hint_used` Event are created when the simulation selects it. No Hint values were synthesized in this audit.
- Generated timestamps start from a fixed UTC base date and are advanced using seeded draws. No runtime output was generated to measure actual data counts.

## Offline and reproducibility assessment

`offline_execution_supported`: **False**. The module imports `backend.db.engine`; `main()` opens `Session(engine)` even without `--commit`; `build_dataset()` loads enabled Solutions and AllowedGuess rows and checks existing synthetic accounts. The dry-run is therefore database-dependent. It was not run.

The behavioral RNG is seeded, but **end-to-end deterministic output is not verified**. Dictionary query order has no explicit `ORDER BY`, so selected solution ordering can depend on database results. Player password hashes use Argon2 random salts. These facts prevent claiming byte-for-byte repeatability from the seed alone. Generator code was not changed.

No V1, V2, or unknown-cohort data was promoted to V2.1 based on a generic synthetic marker or directory name.
