from datetime import timedelta
from datetime import datetime, timezone
from hashlib import sha256
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from sqlalchemy.orm import Session
from types import SimpleNamespace

import backend.main as main
from backend.main import create_game, game_view, use_hint, validated_personalization_policy
from backend.models import (
    AuthSession, Base, ConsentHistoryCoverage, Event, Game, Guess, Hint, Journey,
    Player, Solution, utcnow,
)
from backend.schemas import HintInput, NewGame
from backend.services.personalization import personalization_service


HINT_STRATEGIES = (
    "proactive_optional_hint",
    "keep_hint_available",
    "do_not_push_hint",
)


def _policy_case(strategy):
    service = personalization_service._get_instance()
    return next(
        (cluster, policy)
        for cluster, policy in service.policy_config.items()
        if policy["hint_strategy"] == strategy
    )


@pytest.mark.parametrize("strategy", HINT_STRATEGIES)
def test_validated_personalization_policy_accepts_artifact_strategies(strategy):
    cluster, policy = _policy_case(strategy)
    service = personalization_service._get_instance()
    result = {
        "cluster": cluster,
        "stable_cluster": cluster,
        "behavior_role": service.cluster_mapping[cluster],
        "policy": policy["policy"],
        "hint_strategy": policy["hint_strategy"],
        "features": {},
        "window_start": 1,
        "window_end": 10,
        "model_version": service.model_version,
    }

    assert validated_personalization_policy(result) == policy


@pytest.mark.parametrize("invalid_result", [
    None,
    {},
    {"cluster": 0, "stable_cluster": 0, "hint_strategy": "invented"},
])
def test_invalid_personalization_result_is_not_accepted(invalid_result):
    assert validated_personalization_policy(invalid_result) is None


@pytest.mark.parametrize("strategy", [
    "proactive_optional_hint",
    "keep_hint_available",
    "do_not_push_hint",
])
def test_game_view_returns_snapshotted_hint_strategy(strategy):
    engine = create_engine("sqlite:///:memory:")
    _create_game_sqlite_schema(engine)
    try:
        with Session(engine) as db, db.begin():
            player = Player(username="tester", password_hash="test-hash")
            solution = Solution(word="crane", difficulty=3, frequency_score=None, enabled=True)
            db.add_all([player, solution])
            db.flush()
            game = Game(
                player_id=player.id,
                solution_id=solution.id,
                difficulty=3,
                status="active",
                started_at=utcnow(),
                policy_version="kmeans-personalization-v2",
                model_version="wordflow-personalization-test-build",
                feature_cutoff_at=utcnow() - timedelta(seconds=1),
                decision_json={"hint_strategy": strategy},
                request_id=uuid4(),
            )
            db.add(game)
            db.flush()

            view = game_view(db, game)

            assert view["hint_strategy"] == strategy
            assert view["decision"]["hint_strategy"] == strategy
            assert view["model_version"] == game.model_version
    finally:
        engine.dispose()


@pytest.mark.parametrize("strategy", HINT_STRATEGIES)
def test_create_game_snapshots_each_artifact_hint_strategy(monkeypatch, strategy):
    cluster, policy = _policy_case(strategy)
    service = personalization_service._get_instance()
    engine = create_engine("sqlite:///:memory:")
    _create_game_sqlite_schema(engine)
    try:
        with Session(engine) as db, db.begin():
            player = Player(
                username="synthetic_user",
                password_hash="test-hash",
                experiment_group="synthetic",
            )
            solutions = [
                Solution(word=word, difficulty=level, frequency_score=None, enabled=True)
                for level, word in enumerate(["civic", "abbey", "apple", "crown", "crane"], 1)
            ]
            db.add_all([player, *solutions])
            db.flush()
            now = utcnow()
            for index in range(10):
                db.add(Game(
                    player_id=player.id,
                    solution_id=solutions[2].id,
                    difficulty=3,
                    status="won",
                    started_at=now - timedelta(days=index + 2),
                    ended_at=now - timedelta(days=index + 1),
                    policy_version="fixed-v1",
                    feature_cutoff_at=now - timedelta(days=index + 2),
                    decision_json={"simulator_version": "synthetic-v2.1"},
                    request_id=uuid4(),
                ))
            db.flush()

            candidate = {
                "cluster": cluster,
                "stable_cluster": cluster,
                "behavior_role": service.cluster_mapping[cluster],
                "policy": policy["policy"],
                "hint_strategy": policy["hint_strategy"],
                "features": {},
                "window_start": 1,
                "window_end": 10,
                "model_version": service.model_version,
            }
            monkeypatch.setattr(main, "get_settings", lambda: SimpleNamespace(
                policy="fixed", cold_start_difficulty=3,
                environment="test", analytics_source_namespace="unknown",
                product_personalization_consent_policy_version="product-v1",
            ))
            monkeypatch.setattr(
                personalization_service,
                "build_feature_windows",
                lambda session, player_id: [{"window_start": 1, "window_end": 10, "features": {}}],
            )
            monkeypatch.setattr(
                personalization_service,
                "predict_stable_cluster",
                lambda windows: candidate,
            )

            view = create_game(NewGame(request_id=uuid4()), db, (player, None))

            assert view["hint_strategy"] == policy["hint_strategy"]
            assert view["decision"]["hint_strategy"] == policy["hint_strategy"]
            assert view["decision"]["stable_cluster"] == cluster
    finally:
        engine.dispose()


@pytest.mark.parametrize("strategy", HINT_STRATEGIES)
def test_journey_difficulty_keeps_kmeans_hint_strategy_but_ignores_level_change(
    monkeypatch, strategy
):
    cluster, policy = _policy_case(strategy)
    service = personalization_service._get_instance()
    engine = create_engine("sqlite:///:memory:")
    _create_game_sqlite_schema(engine)
    try:
        with Session(engine) as db, db.begin():
            player = Player(
                username="synthetic_manual_user",
                password_hash="test-hash",
                experiment_group="synthetic",
            )
            solutions = [
                Solution(word=word, difficulty=level, frequency_score=None, enabled=True)
                for level, word in enumerate(["civic", "abbey", "apple", "crown", "crane"], 1)
            ]
            db.add_all([player, *solutions])
            db.flush()
            now = utcnow()
            for index in range(10):
                db.add(Game(
                    player_id=player.id,
                    solution_id=solutions[2].id,
                    difficulty=3,
                    status="won",
                    started_at=now - timedelta(days=index + 2),
                    ended_at=now - timedelta(days=index + 1),
                    policy_version="fixed-v1",
                    feature_cutoff_at=now - timedelta(days=index + 2),
                    decision_json={"simulator_version": "synthetic-v2.1"},
                    request_id=uuid4(),
                ))
            db.flush()

            candidate = {
                "cluster": cluster,
                "stable_cluster": cluster,
                "behavior_role": service.cluster_mapping[cluster],
                "policy": policy["policy"],
                "hint_strategy": policy["hint_strategy"],
                "features": {"win_rate": 0.8},
                "window_start": 1,
                "window_end": 10,
                "model_version": service.model_version,
            }
            monkeypatch.setattr(main, "get_settings", lambda: SimpleNamespace(
                policy="fixed", cold_start_difficulty=3,
                environment="test", analytics_source_namespace="unknown",
                product_personalization_consent_policy_version="product-v1",
            ))
            monkeypatch.setattr(
                personalization_service,
                "build_feature_windows",
                lambda session, player_id: [{"window_start": 1, "window_end": 10, "features": {}}],
            )
            monkeypatch.setattr(
                personalization_service,
                "predict_stable_cluster",
                lambda windows: candidate,
            )

            requested = 2
            view = create_game(NewGame(request_id=uuid4(), difficulty=requested), db, (player, None))

            expected_change = policy["difficulty_change"]
            expected_recommendation = max(1, min(5, 3 + expected_change))
            assert view["difficulty"] == 1
            assert view["hint_strategy"] == policy["hint_strategy"]
            assert view["model_version"] == service.model_version
            assert view["policy_version"] == "kmeans-personalization-v2"
            assert view["decision"]["stable_cluster"] == cluster
            assert view["decision"]["behavior_role"] == candidate["behavior_role"]
            assert view["decision"]["difficulty_change"] == expected_change
            assert view["decision"]["kmeans_difficulty_recommendation"] == expected_recommendation
            assert view["decision"]["kmeans_difficulty_change_applied"] is False
            assert view["decision"]["kmeans_difficulty_change_ignored"] is True
            assert view["decision"]["journey_requested_level_ignored"] is True
    finally:
        engine.dispose()


def test_game_view_uses_default_when_strategy_is_missing_or_invalid():
    engine = create_engine("sqlite:///:memory:")
    _create_game_sqlite_schema(engine)
    try:
        with Session(engine) as db, db.begin():
            player = Player(username="tester", password_hash="test-hash")
            solution = Solution(word="crane", difficulty=3, frequency_score=None, enabled=True)
            db.add_all([player, solution])
            db.flush()
            game = Game(
                player_id=player.id,
                solution_id=solution.id,
                difficulty=3,
                status="active",
                policy_version="fixed-v1",
                feature_cutoff_at=utcnow(),
                decision_json={"hint_strategy": "invented"},
                request_id=uuid4(),
            )
            db.add(game)
            db.flush()

            assert game_view(db, game)["hint_strategy"] is None
            assert game_view(db, game)["model_version"] is None
    finally:
        engine.dispose()


def _real_personalization_settings():
    return SimpleNamespace(
        environment="production",
        analytics_source_namespace="production",
        policy="fixed",
        cold_start_difficulty=3,
        product_personalization_consent_policy_version="product-v1",
        enable_ephemeral_evidence_key=False,
        allowed_origins=["http://localhost:8000"],
    )


def _create_game_sqlite_schema(engine):
    # Exclude retained-evidence tables whose PostgreSQL-only regex CHECK
    # constraints are intentionally not SQLite-compatible.
    Base.metadata.create_all(engine, tables=[
        Player.__table__, Solution.__table__, Journey.__table__, Game.__table__,
        Guess.__table__, Hint.__table__, Event.__table__, AuthSession.__table__,
        ConsentHistoryCoverage.__table__,
    ])


def test_real_player_without_product_consent_uses_fallback_without_reading_features(monkeypatch):
    engine = create_engine("sqlite:///:memory:")
    _create_game_sqlite_schema(engine)
    try:
        with Session(engine) as db, db.begin():
            player = Player(
                username="real-consent-fallback-test",
                password_hash="test-hash",
                is_guest=False,
            )
            solution = Solution(word="crane", difficulty=1, frequency_score=None, enabled=True)
            db.add_all([player, solution])
            db.flush()
            monkeypatch.setattr(main, "get_settings", _real_personalization_settings)

            def unexpected_feature_read(*_args, **_kwargs):
                raise AssertionError("Feature builder must not run without product consent")

            monkeypatch.setattr(main, "build_real_player_feature_windows", unexpected_feature_read)
            monkeypatch.setattr(
                main.personalization_service,
                "_get_instance",
                unexpected_feature_read,
            )
            view = create_game(NewGame(request_id=uuid4()), db, (player, None))

            assert view["difficulty"] == 1
            assert view["model_version"] is None
            assert view["hint_strategy"] is None
            assert "data_provenance" not in view["decision"]
            saved = db.get(Game, UUID(view["id"]))
            assert saved.decision_json["data_provenance"] == "real"
    finally:
        engine.dispose()


def test_games_http_endpoint_fails_closed_without_product_consent(monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    _create_game_sqlite_schema(engine)
    token = "phase6-isolated-test-session"
    with Session(engine) as db, db.begin():
        player = Player(
            username="http-consent-gate-test",
            password_hash="test-hash",
            is_guest=False,
        )
        solution = Solution(word="crane", difficulty=1, frequency_score=None, enabled=True)
        db.add_all([player, solution])
        db.flush()
        db.add(AuthSession(
            player_id=player.id,
            token_hash=sha256(token.encode()).hexdigest(),
            expires_at=datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=1),
        ))

    previous_overrides = main.app.dependency_overrides.copy()

    def sqlite_db():
        with Session(engine, expire_on_commit=False) as db, db.begin():
            yield db

    monkeypatch.setattr(main, "get_settings", _real_personalization_settings)
    monkeypatch.setattr(
        main,
        "utcnow",
        lambda: datetime.now(timezone.utc).replace(tzinfo=None),
    )

    def unexpected_feature_read(*_args, **_kwargs):
        raise AssertionError("Feature builder/model must not run without product consent")

    monkeypatch.setattr(main, "build_real_player_feature_windows", unexpected_feature_read)
    monkeypatch.setattr(main.personalization_service, "_get_instance", unexpected_feature_read)
    main.app.dependency_overrides[main.get_db] = sqlite_db
    try:
        with TestClient(main.app) as client:
            client.cookies.set(main.COOKIE, token)
            response = client.post(
                "/api/v1/games",
                json={"request_id": str(uuid4())},
                headers={"Origin": "http://localhost:8000"},
            )
        assert response.status_code == 201, response.text
        assert response.json()["difficulty"] == 1
        assert response.json()["model_version"] is None
        assert response.json()["hint_strategy"] is None
        assert "data_provenance" not in response.json()["decision"]
    finally:
        main.app.dependency_overrides.clear()
        main.app.dependency_overrides.update(previous_overrides)
        engine.dispose()


@pytest.mark.parametrize("model_fails", [False, True])
def test_real_consent_kmeans_policy_changes_hint_only_and_model_failure_falls_back(
    monkeypatch, model_fails
):
    engine = create_engine("sqlite:///:memory:")
    _create_game_sqlite_schema(engine)
    consent_at = utcnow() - timedelta(days=1)
    candidate = {
        "cluster": 0,
        "stable_cluster": 0,
        "behavior_role": "needs_support",
        "policy": "support",
        "hint_strategy": "proactive_optional_hint",
        "features": {"win_rate": 0.4},
        "window_start": 1,
        "window_end": 10,
        "model_version": "wordflow-personalization-2.0.0",
    }

    class FakePersonalization:
        cluster_mapping = {0: "needs_support"}
        policy_config = {
            0: {
                "policy": "support",
                "difficulty_change": -1,
                "hint_strategy": "proactive_optional_hint",
            }
        }

        def predict_stable_cluster(self, _windows):
            if model_fails:
                raise FileNotFoundError("test artifact unavailable")
            return candidate

    try:
        with Session(engine) as db, db.begin():
            player = Player(
                username=f"real-consent-model-{model_fails}",
                password_hash="test-hash",
                is_guest=False,
            )
            solution = Solution(word="crane", difficulty=1, frequency_score=None, enabled=True)
            db.add_all([player, solution])
            db.flush()
            monkeypatch.setattr(main, "get_settings", _real_personalization_settings)
            monkeypatch.setattr(main, "product_personalization_consent_start", lambda *_a, **_k: consent_at)
            observed = {}

            def feature_windows(_db, _player_id, *, consent_at, cutoff):
                observed["consent_at"] = consent_at
                observed["cutoff"] = cutoff
                return [{"window_start": 1, "window_end": 10, "features": {"win_rate": 0.4}}]

            monkeypatch.setattr(main, "build_real_player_feature_windows", feature_windows)
            monkeypatch.setattr(main, "personalization_service", FakePersonalization())
            view = create_game(NewGame(request_id=uuid4()), db, (player, None))

            assert observed["consent_at"] == consent_at
            assert observed["cutoff"] <= view["started_at"]
            assert view["difficulty"] == 1  # Journey remains authoritative.
            saved = db.get(Game, UUID(view["id"]))
            assert saved.decision_json["data_provenance"] == "real"
            if model_fails:
                assert view["model_version"] is None
                assert view["hint_strategy"] is None
                assert view["policy_version"] == "journey-v1"
            else:
                assert view["model_version"] == candidate["model_version"]
                assert view["hint_strategy"] == candidate["hint_strategy"]
                assert view["policy_version"] == "kmeans-personalization-v2"
                assert view["decision"]["personalization_predicted_at"]
                assert "features" not in view["decision"]
            assert "data_provenance" not in view["decision"]
    finally:
        engine.dispose()


def test_hint_v1_remains_free_and_limited_to_one_use():
    engine = create_engine("sqlite:///:memory:")
    _create_game_sqlite_schema(engine)
    try:
        with Session(engine) as db, db.begin():
            player = Player(username="hintuser", password_hash="test-hash")
            solution = Solution(word="crane", difficulty=3, frequency_score=None, enabled=True)
            db.add_all([player, solution])
            db.flush()
            game = Game(
                player_id=player.id,
                solution_id=solution.id,
                difficulty=3,
                status="active",
                policy_version="fixed-v1",
                feature_cutoff_at=utcnow(),
                decision_json={},
                request_id=uuid4(),
            )
            db.add(game)
            db.flush()

            first_id = uuid4()
            body = HintInput(position=1, request_id=first_id)
            assert use_hint(game.id, body, db, (player, None)) == {"position": 1, "letter": "r"}
            assert use_hint(game.id, body, db, (player, None)) == {"position": 1, "letter": "r"}
            with pytest.raises(HTTPException) as error:
                use_hint(game.id, HintInput(position=2, request_id=uuid4()), db, (player, None))
            assert error.value.status_code == 409

            saved = db.query(Hint).filter_by(game_id=game.id).one()
            event = db.query(Event).filter_by(game_id=game.id, event_type="hint_used").one()
            assert saved.type == "reveal_letter" and saved.cost == 0
            assert saved.result_json == {"position": 1, "letter": "r"}
            assert saved.idempotency_key == first_id
            assert event.source == "real"
    finally:
        engine.dispose()
