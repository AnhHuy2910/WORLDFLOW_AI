# Phase 7.3 Test Results

All runs used `.venv-model-v2\Scripts\python.exe`, `-B`, `--noconftest`, `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`, `PYTHONDONTWRITEBYTECODE=1`, disabled cache provider, and separate project-local basetemp directories. The two environment variables were restored after each process. No database fixture or backend conftest was loaded.

| Group | Command | Result | Exit code |
|---|---|---:|---:|
| Phase 7.3 | `& .\.venv-model-v2\Scripts\python.exe -B -m pytest --noconftest -p no:cacheprovider --basetemp .pytest-temp\phase7_3_audit_final2 tests\test_phase7_3_kmeans_lineage.py -q` | 6 passed | 0 |
| Phase 7.2 regression | `& .\.venv-model-v2\Scripts\python.exe -B -m pytest --noconftest -p no:cacheprovider --basetemp .pytest-temp\phase7_2_regression_final tests\test_phase7_2_kmeans_diagnostic.py -q` | 5 passed | 0 |
| Phase 7.1 regression | `& .\.venv-model-v2\Scripts\python.exe -B -m pytest --noconftest -p no:cacheprovider --basetemp .pytest-temp\phase7_1_regression_final tests\test_phase7_1_kmeans_synthetic.py -q` | 6 passed | 0 |

Test-run history: the first Phase 7.3 invocation using the operating-system default pytest temp directory stopped during fixture setup: Windows returned `PermissionError` while pytest scanned the user's temp root (3 passed, 2 setup errors, exit 1; no assertion failures). The first project-local rerun passed the then-existing 5 tests. After adding the generated-report leakage check, one rerun found a misspelled audit JSON key in the test assertion (5 passed, 1 failed, exit 1); the test was corrected and the final run above passed all six tests.

No warnings were reported in the three successful runs. The audit CLI exited 0 and reported `PARTIAL`, unverified training lineage, no database access, and unchanged artifact hash. These tests validate the offline audit implementation; they do not verify the historical training CSV's lineage or KMeans effectiveness.
