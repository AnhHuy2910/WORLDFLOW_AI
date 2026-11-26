# Phase 7.6 ? Generation report

Controlled test-only synthetic cohort using `data/curated_words.csv`; not representative of the production dictionary or observed human play.

- Generator: `synthetic-v2.1`; seed `20261114`.
- Players: 100; games: 4205; guesses: 13578; hints: 755; events: 22743; wallet transactions: 1510.
- Game outcomes: `{'lost': 342, 'won': 3863}`.
- Difficulty counts: `{'1': 73, '2': 57, '3': 903, '4': 452, '5': 2720}`.
- Player groups: `{'average': 25, 'good': 35, 'strong': 25, 'weak': 15}`; trajectories: `{'declining': 25, 'improving': 25, 'stable': 25, 'volatile': 25}`; Hint styles: `{'dependent': 10, 'frequent': 23, 'never': 23, 'occasional': 21, 'rare': 23}`.
- Games/player: min 25, median 40, max 60.
- Guess elapsed_ms: n=13578, null=0, min=47000, mean=160511.71, median=160000.00, p95=238000.00, max=274000.
- Hint usage: 755 records across 755 games; game Hint rate 17.95%; one-hint/game integrity passed.
- Export omits synthetic usernames and password hashes; all linked UUIDs are generated synthetic IDs.
- Charts: `figures/synthetic_behavior_distributions.png`.
