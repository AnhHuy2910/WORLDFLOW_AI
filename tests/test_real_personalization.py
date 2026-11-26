from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest

from backend.services.personalization import PersonalizationService
from backend.services.real_personalization import (
    KMEANS_FEATURES,
    build_real_player_feature_windows,
    _make_windows,
    classify_player_provenance,
    product_personalization_consent_start,
)


class _ScalarDB:
    def __init__(self, *values):
        self.values = iter(values)
        self.statements = []

    def scalar(self, statement):
        self.statements.append(statement)
        return next(self.values)


class _Rows:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return self._rows


class _FeatureDB:
    def __init__(self, game_rows, guess_rows, hint_rows):
        self.results = iter((game_rows, guess_rows, hint_rows))
        self.statements = []

    def execute(self, statement):
        self.statements.append(statement)
        return _Rows(next(self.results))


def _settings(environment="production", namespace="production"):
    return SimpleNamespace(
        environment=environment,
        analytics_source_namespace=namespace,
    )


@pytest.mark.parametrize(
    ("settings", "player", "expected"),
    [
        (_settings(), SimpleNamespace(is_guest=False, experiment_group=None), "real"),
        (_settings("test", "production"), SimpleNamespace(is_guest=False, experiment_group=None), "browser_test"),
        (_settings("production", "synthetic"), SimpleNamespace(is_guest=False, experiment_group=None), "synthetic"),
        (_settings(), SimpleNamespace(is_guest=False, experiment_group="synthetic"), "synthetic"),
        (_settings(), SimpleNamespace(is_guest=True, experiment_group=None), "unknown"),
        (_settings(), SimpleNamespace(is_guest=False, experiment_group="legacy"), "unknown"),
        (_settings("development", "unknown"), SimpleNamespace(is_guest=False, experiment_group=None), "unknown"),
    ],
)
def test_provenance_requires_explicit_production_namespace(settings, player, expected):
    assert classify_player_provenance(settings, player) == expected


def test_product_consent_requires_complete_coverage_current_policy_and_latest_grant():
    cutoff = datetime(2026, 11, 21, 12, tzinfo=timezone.utc)
    grant_at = cutoff - timedelta(days=2)
    coverage = SimpleNamespace(
        coverage_status="complete",
        history_complete_from=cutoff - timedelta(days=10),
    )
    latest = SimpleNamespace(
        status="granted",
        record_origin="user_action",
        policy_version="product-v2",
        effective_at=grant_at,
    )
    db = _ScalarDB(coverage, latest)

    assert product_personalization_consent_start(
        db,
        uuid4(),
        cutoff=cutoff,
        expected_policy_version="product-v2",
    ) == grant_at
    event_query_values = tuple(db.statements[1].compile().params.values())
    assert "product_personalization" in event_query_values
    assert "research" not in event_query_values


def test_reconsent_uses_new_grant_timestamp_after_withdrawal():
    cutoff = datetime(2026, 11, 21, 12, tzinfo=timezone.utc)
    old_grant_at = cutoff - timedelta(days=20)
    new_grant_at = cutoff - timedelta(days=2)
    coverage = SimpleNamespace(
        coverage_status="complete",
        history_complete_from=cutoff - timedelta(days=30),
    )
    latest_grant = SimpleNamespace(
        status="granted",
        record_origin="user_action",
        policy_version="product-v2",
        effective_at=new_grant_at,
    )

    start = product_personalization_consent_start(
        _ScalarDB(coverage, latest_grant),
        uuid4(),
        cutoff=cutoff,
        expected_policy_version="product-v2",
    )

    assert old_grant_at < new_grant_at == start


@pytest.mark.parametrize(
    ("coverage", "event", "expected"),
    [
        (None, None, None),
        (SimpleNamespace(coverage_status="legacy_incomplete", history_complete_from=None), None, None),
        (SimpleNamespace(coverage_status="complete", history_complete_from=None), None, None),
        (
            SimpleNamespace(coverage_status="complete", history_complete_from=datetime(2026, 11, 22, tzinfo=timezone.utc)),
            None,
            None,
        ),
        (
            SimpleNamespace(coverage_status="complete", history_complete_from=datetime(2026, 11, 1, tzinfo=timezone.utc)),
            SimpleNamespace(status="withdrawn", policy_version="product-v2", effective_at=datetime(2026, 11, 20, tzinfo=timezone.utc)),
            None,
        ),
        (
            SimpleNamespace(coverage_status="complete", history_complete_from=datetime(2026, 11, 1, tzinfo=timezone.utc)),
            SimpleNamespace(status="granted", record_origin="user_action", policy_version="old-policy", effective_at=datetime(2026, 11, 20, tzinfo=timezone.utc)),
            None,
        ),
        (
            SimpleNamespace(coverage_status="complete", history_complete_from=datetime(2026, 11, 1, tzinfo=timezone.utc)),
            SimpleNamespace(status="granted", record_origin="legacy_snapshot", policy_version="product-v2", effective_at=datetime(2026, 11, 20, tzinfo=timezone.utc)),
            None,
        ),
        (
            SimpleNamespace(coverage_status="complete", history_complete_from=datetime(2026, 11, 1, tzinfo=timezone.utc)),
            None,
            None,
        ),
    ],
)
def test_product_consent_fails_closed(coverage, event, expected):
    cutoff = datetime(2026, 11, 21, tzinfo=timezone.utc)
    values = (coverage,) if coverage is None or coverage.coverage_status != "complete" or coverage.history_complete_from is None or coverage.history_complete_from > cutoff else (coverage, event)
    result = product_personalization_consent_start(
        _ScalarDB(*values),
        uuid4(),
        cutoff=cutoff,
        expected_policy_version="product-v2",
    )
    assert result == expected


def _window_fixture(consent_at, cutoff, count=10):
    games = []
    guesses = {}
    hints = {}
    for index in range(count):
        game_id = uuid4()
        started = consent_at + timedelta(minutes=(index + 1) * 3)
        ended = started + timedelta(minutes=1)
        games.append({
            "id": game_id,
            "difficulty": (index % 5) + 1,
            "status": "won" if index < 6 else "lost",
            "started_at": started,
            "ended_at": ended,
        })
        guesses[game_id] = [(100, ended), (200, ended)]
        hints[game_id] = [("reveal_letter", 0, ended)] if index % 2 == 0 else []
    return games, guesses, hints


def test_kmeans_feature_window_contract_and_order():
    consent_at = datetime(2026, 11, 1, tzinfo=timezone.utc)
    cutoff = datetime(2026, 11, 21, tzinfo=timezone.utc)
    games, guesses, hints = _window_fixture(consent_at, cutoff)

    windows = _make_windows(
        games, guesses, hints,
        consent_at=consent_at,
        cutoff=cutoff,
        window_size=10,
    )

    assert len(windows) == 1
    features = windows[0]["features"]
    assert tuple(name for name in features if name in KMEANS_FEATURES) == KMEANS_FEATURES
    assert [features[name] for name in KMEANS_FEATURES] == [0.6, 2.0, 0.0, 150.0, 0.5]
    assert windows[0]["window_start"] == 1
    assert windows[0]["window_end"] == 10


def test_feature_builder_excludes_preconsent_future_incomplete_and_corrupt_games():
    consent_at = datetime(2026, 11, 1, tzinfo=timezone.utc)
    cutoff = datetime(2026, 11, 21, tzinfo=timezone.utc)
    games, guesses, hints = _window_fixture(consent_at, cutoff, count=9)
    future_id = uuid4()
    games.append({
        "id": future_id,
        "difficulty": 3,
        "status": "won",
        "started_at": cutoff + timedelta(minutes=1),
        "ended_at": cutoff + timedelta(minutes=2),
    })
    guesses[future_id] = [(100, cutoff + timedelta(minutes=2))]
    hints[future_id] = []
    preconsent_id = uuid4()
    games.append({
        "id": preconsent_id,
        "difficulty": 3,
        "status": "won",
        "started_at": consent_at - timedelta(seconds=1),
        "ended_at": consent_at,
    })
    guesses[preconsent_id] = [(100, consent_at)]
    hints[preconsent_id] = []

    assert _make_windows(
        games, guesses, hints,
        consent_at=consent_at,
        cutoff=cutoff,
        window_size=10,
    ) == []


@pytest.mark.parametrize("boundary", ["grant", "cutoff", "before_start"])
def test_feature_windows_exclude_non_strict_temporal_boundaries(boundary):
    consent_at = datetime(2026, 11, 1, tzinfo=timezone.utc)
    cutoff = datetime(2026, 11, 21, tzinfo=timezone.utc)
    games, guesses, hints = _window_fixture(consent_at, cutoff, count=9)
    game_id = uuid4()
    started_at = consent_at + timedelta(minutes=1)
    ended_at = started_at + timedelta(minutes=1)
    if boundary == "grant":
        started_at = consent_at
        ended_at = started_at + timedelta(minutes=1)
    elif boundary == "cutoff":
        ended_at = cutoff
    games.append({
        "id": game_id,
        "difficulty": 3,
        "status": "won",
        "started_at": started_at,
        "ended_at": ended_at,
    })
    guess_time = ended_at
    if boundary == "before_start":
        guess_time = started_at - timedelta(microseconds=1)
    guesses[game_id] = [(100, guess_time)]
    hints[game_id] = []

    assert _make_windows(
        games,
        guesses,
        hints,
        consent_at=consent_at,
        cutoff=cutoff,
        window_size=10,
    ) == []


def test_real_builder_requires_explicit_provenance_and_returns_only_feature_windows():
    consent_at = datetime(2026, 11, 1, tzinfo=timezone.utc)
    cutoff = datetime(2026, 11, 21, tzinfo=timezone.utc)
    games, guesses, hints = _window_fixture(consent_at, cutoff)
    game_rows = [
        SimpleNamespace(**game)
        for game in games
    ]
    guess_rows = [
        SimpleNamespace(game_id=game_id, elapsed_ms=elapsed, created_at=created)
        for game_id, values in guesses.items()
        for elapsed, created in values
    ]
    hint_rows = [
        SimpleNamespace(game_id=game_id, type=kind, cost=cost, created_at=created)
        for game_id, values in hints.items()
        for kind, cost, created in values
    ]
    db = _FeatureDB(game_rows, guess_rows, hint_rows)

    windows = build_real_player_feature_windows(
        db,
        uuid4(),
        consent_at=consent_at,
        cutoff=cutoff,
    )

    assert len(windows) == 1
    assert tuple(name for name in windows[0]["features"] if name in KMEANS_FEATURES) == KMEANS_FEATURES
    assert len(db.statements) == 3
    game_statement = db.statements[0]
    game_query = str(game_statement)
    for required_marker in (
        "experiment_group", "policy_version", "started_at", "ended_at",
        "started_at >", "ended_at <",
    ):
        assert required_marker in game_query
    bound_values = tuple(game_statement.compile().params.values())
    for marker_value in ("mode", "journey", "data_provenance", "real", "simulator_version"):
        assert marker_value in bound_values
    assert not any("id" in key.lower() for key in windows[0]["features"])


def test_missing_elapsed_values_follow_v2_average_rule():
    consent_at = datetime(2026, 11, 1, tzinfo=timezone.utc)
    cutoff = datetime(2026, 11, 21, tzinfo=timezone.utc)
    games, guesses, hints = _window_fixture(consent_at, cutoff)
    first_id = games[0]["id"]
    guesses[first_id] = [(None, games[0]["ended_at"]), (200, games[0]["ended_at"])]

    windows = _make_windows(
        games, guesses, hints,
        consent_at=consent_at,
        cutoff=cutoff,
        window_size=10,
    )

    assert windows[0]["features"]["avg_guess_time_ms"] == pytest.approx(155.0)


def test_model_artifact_inference_accepts_exact_kmeans_v2_feature_contract():
    try:
        service = PersonalizationService()
    except ImportError as exc:
        if "Application Control policy has blocked this file" in str(exc):
            pytest.skip("Windows Application Control blocked a scikit-learn inference DLL")
        raise
    features = {
        "win_rate": 0.6,
        "avg_guesses": 3.0,
        "guess_variability": 0.5,
        "avg_guess_time_ms": 1200.0,
        "hint_game_rate": 0.2,
        "avg_difficulty": 3.0,
        "difficulty_variability": 0.4,
    }
    result = service.predict(features)

    assert tuple(service.feature_cols) == KMEANS_FEATURES
    assert result["behavior_role"] in service.cluster_mapping.values()
    assert result["hint_strategy"] in {
        "proactive_optional_hint", "keep_hint_available", "do_not_push_hint"
    }
    assert result["model_version"] == service.model_version


def test_model_rejects_artifact_with_feature_order_mismatch(monkeypatch):
    from backend.services import personalization as personalization_module

    monkeypatch.setattr(
        personalization_module.joblib,
        "load",
        lambda _path: {
            "model": object(),
            "scaler": object(),
            "feature_cols": tuple(reversed(KMEANS_FEATURES)),
            "cluster_mapping": {},
            "policy_config": {},
            "version": "test",
        },
    )

    with pytest.raises(ValueError, match="feature contract is incompatible"):
        PersonalizationService()
