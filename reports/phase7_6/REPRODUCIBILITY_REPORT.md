# Phase 7.6 — Reproducibility report

Two independent executions used seed `20261114` and the same checksum-verified dictionary. Semantic record hashes exclude password hashes and non-behavioral ORM creation timestamps.

- Semantic entity hashes equal: **yes**.
- Feature matrix SHA-256 (both runs): `4fc646055c0f0d14d0a10dd77136dd14cb09fe8c996508f55a0726dd349e2193`.
- Feature lineage SHA-256 (both runs): `7df30c83831578d35b5b801c82082354aa8ea4c2c7ad1b1de1d43923926cb24d`.
- Entity hashes: `{"allowed_guesses.jsonl": "e5c4bf3dc23fbe2d27637a91a4ae0a8ee4fb1b3786e241b561194cfc132c9841", "events.jsonl": "783d2445ab184d5a7f9d1303c8ad127198f0f6aa9556a9ade02899cd4478461d", "games.jsonl": "9ba36d9f523b74f991db6bf8731b7c569472a69d6a96a574ce15c0d944cfd55c", "guesses.jsonl": "19b12e32ae54b325392f4d6cdb326c421c37dec7fbed20b7d8de8be15bf5060e", "hints.jsonl": "a04fbe713e610b04c7048696ee473684a2367298ae7cce247b466e30b0e31495", "players.jsonl": "2b5077ff3c9e5bcb37dbe5d2b5e94bbf918bbce20e476c668ed83ba6ca2b4c5c", "solutions.jsonl": "6437b98c4508f9c77b44c893b4f00262648fcb1b3da968b63a5a020ea4636f73", "wallet_transactions.jsonl": "ad857ded03c3db6d3a0b1b0a7096ef61d3dc7275fc7ff06c3f1c894cc6e20524"}`.
