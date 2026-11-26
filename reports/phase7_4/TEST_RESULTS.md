# Phase 7.4 Test Results

Commands used `.venv-model-v2\Scripts\python.exe -B -m pytest --noconftest -p no:cacheprovider`, with plugin autoload disabled, bytecode disabled, and a fresh project-local basetemp per group.

| Group | Result | Exit code |
|---|---:|---:|
| Phase 7.4 recovery audit | 12 passed, 0 failed | 0 |
| Phase 7.3 lineage regression | 6 passed, 0 failed | 0 |
| Phase 7.2 diagnostic regression | 5 passed, 0 failed | 0 |
| Phase 7.1 synthetic regression | 6 passed, 0 failed | 0 |

Total: **29 passed, 0 failed**. No warnings were reported in the final focused test runs.

AST parse and in-memory compile passed for the Phase 7.4 audit module and test module. No full repository suite, database integration, migration, seed, Spark pipeline, or feature-complete inference was run.

Implementation note: early focused runs exposed two audit-script defects (buffered CSV decoding beyond the header and a missing candidate `exists` alias). Both were corrected; the final Phase 7.4 run passed all 12 tests. The final regression results above are from the isolated Phase 7.3, 7.2, and 7.1 groups.
An intermediate test run also caught one overly strict static assertion about documentation-only `.env` mentions; that assertion was corrected and the final 12-test Phase 7.4 run passed.

Data-access note: the new Phase 7.4 audit reads only candidate CSV header bytes (plus its hash) and does not parse feature/player rows. The requested existing Phase 7.3 regression includes its prior audit helper, which streams CSV records to count rows without retaining or emitting cell values; that legacy behavior was not modified in this phase.
