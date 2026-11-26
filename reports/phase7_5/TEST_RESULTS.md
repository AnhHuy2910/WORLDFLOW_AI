# Phase 7.5 Test Results

All runs used `.venv-model-v2\Scripts\python.exe -B -m pytest --noconftest -p no:cacheprovider`, plugin autoload disabled, bytecode disabled, and isolated project-local basetemp directories.

| Test group | Result | Exit code |
|---|---:|---:|
| Phase 7.5 validator/reproducibility | 12 passed, 0 failed | 0 |
| Phase 7.4 regression | 12 passed, 0 failed | 0 |
| Phase 7.3 regression | 6 passed, 0 failed | 0 |
| Phase 7.2 regression | 5 passed, 0 failed | 0 |
| Phase 7.1 regression | 6 passed, 0 failed | 0 |

Total: **41 passed, 0 failed**. No warnings in the final focused runs.

AST parse and in-memory compile passed for the Phase 7.5 audit and test modules. The V2.1 DB-backed generator, PostgreSQL, export pipeline, Spark, KMeans evaluation, retraining, and full repository suite were **NOT RUN**.

Validator tests use small in-memory pseudonymous fixtures only. They do not prove runtime generator reproducibility or the quality of a generated full cohort.

Test development note: initial Phase 7.5 runs found fixture/validator issues involving split-leakage checking, event-link fixture selection, and the static no-generator-import assertion; these were corrected and the final Phase 7.5 run passed 12/12.
