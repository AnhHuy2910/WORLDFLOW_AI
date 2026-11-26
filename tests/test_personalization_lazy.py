import os
import subprocess
import sys
from pathlib import Path

from backend.services.personalization import _LazyPersonalizationService


def test_importing_main_does_not_load_personalization_artifact():
    project_root = Path(__file__).resolve().parents[1]
    isolated_cwd = project_root / "tests"
    assert not (isolated_cwd / ".env").exists()
    script = """
import joblib
calls = []
joblib.load = lambda *args, **kwargs: calls.append((args, kwargs))
import backend.main
assert calls == [], 'joblib.load was called while importing backend.main'
"""
    env = os.environ.copy()
    env.pop("DATABASE_URL", None)
    env.pop("TEST_DATABASE_URL", None)
    env["DATABASE_URL"] = "postgresql+psycopg://127.0.0.1/wordflow_lazy_import_test"
    env["PYTHONPATH"] = str(project_root)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=isolated_cwd,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_lazy_service_loads_on_first_access_once_and_reuses_instance():
    class FakeService:
        def predict(self, value):
            return value

    calls = []

    def factory():
        calls.append("load")
        return FakeService()

    service = _LazyPersonalizationService(factory=factory)
    assert calls == []
    predict = service.predict
    assert calls == []
    assert predict(1) == 1
    assert predict(2) == 2
    assert calls == ["load"]
