"""PostgreSQL E2E for the real V2 predictor and Hint V1 API.

The destination is the isolated schema created by tests/conftest.py. Historical
synthetic rows are selected from DATABASE_URL inside a server-enforced
read-only transaction and copied only into that destination schema.
"""
import os
import math
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from backend.config import get_settings
from backend.main import validated_personalization_policy
from backend.models import Event, Game, Guess, Hint, Player, Solution
from backend.services.personalization import personalization_service


pytestmark = pytest.mark.postgres
PASSWORD = "kmeans-hint-e2e-password-2026"
STRATEGIES = (
    "proactive_optional_hint",
    "keep_hint_available",
    "do_not_push_hint",
)
FEATURE_REL_TOL = 1e-9
FEATURE_ABS_TOL = 1e-9


def _url_database_identity(url):
    parsed = make_url(url)
    return (
        (parsed.host or "").lower(),
        parsed.port,
        (parsed.database or "").lower(),
    )


def _snapshot_profile(db, player_id, prediction):
    games = db.execute(
        select(
            Game.id,
            Game.solution_id,
            Game.difficulty,
            Game.status,
            Game.started_at,
            Game.ended_at,
            Game.policy_version,
            Game.model_version,
            Game.feature_cutoff_at,
            Game.decision_json,
            Game.request_id,
        )
        .where(
            Game.player_id == player_id,
            Game.status.in_(["won", "lost"]),
            Game.decision_json["simulator_version"].as_string() == "synthetic-v2.1",
        )
        .order_by(Game.started_at, Game.id)
    ).all()
    game_ids = [game.id for game in games]
    solution_ids = {game.solution_id for game in games}
    solutions = db.scalars(select(Solution).where(Solution.id.in_(solution_ids))).all()
    guesses = db.scalars(select(Guess).where(Guess.game_id.in_(game_ids))).all()
    hints = db.scalars(select(Hint).where(Hint.game_id.in_(game_ids))).all()
    windows = personalization_service.build_feature_windows(db, player_id)

    def window_snapshots():
        return [{
            "window_start": window["window_start"],
            "window_end": window["window_end"],
            "game_ids": [
                game.id for game in games[window["window_start"] - 1:window["window_end"]]
            ],
            "features": dict(window["features"]),
        } for window in windows]

    return {
        "source_player_id": player_id,
        "prediction": {
            key: prediction[key]
            for key in (
                "cluster", "stable_cluster", "behavior_role", "policy",
                "hint_strategy", "features", "window_start", "window_end",
                "model_version",
            )
        },
        "windows": window_snapshots(),
        "games": [{
            "id": game.id,
            "solution_id": game.solution_id,
            "difficulty": game.difficulty,
            "status": game.status,
            "started_at": game.started_at,
            "ended_at": game.ended_at,
            "policy_version": game.policy_version,
            "model_version": game.model_version,
            "feature_cutoff_at": game.feature_cutoff_at,
            "decision_json": game.decision_json,
            "request_id": game.request_id,
        } for game in games],
        "solutions": [{
            "id": solution.id,
            "word": solution.word,
            "difficulty": solution.difficulty,
            "frequency_score": solution.frequency_score,
            "enabled": solution.enabled,
        } for solution in solutions],
        "guesses": [{
            "id": guess.id,
            "game_id": guess.game_id,
            "guess_index": guess.guess_index,
            "guess_word": guess.guess_word,
            "feedback": guess.feedback,
            "elapsed_ms": guess.elapsed_ms,
            "request_id": guess.request_id,
            "created_at": guess.created_at,
        } for guess in guesses],
        "hints": [{
            "id": hint.id,
            "game_id": hint.game_id,
            "type": hint.type,
            "cost": hint.cost,
            "result_json": hint.result_json,
            "idempotency_key": hint.idempotency_key,
            "created_at": hint.created_at,
        } for hint in hints],
    }


def _assert_numeric_feature_dict_equal(context, source, target):
    assert set(source) == set(target), (
        f"{context}: feature keys differ; source={sorted(source)}, target={sorted(target)}"
    )
    for feature in sorted(source):
        source_value = source[feature]
        target_value = target[feature]
        if (isinstance(source_value, (int, float)) and not isinstance(source_value, bool)
                and isinstance(target_value, (int, float)) and not isinstance(target_value, bool)):
            assert math.isclose(
                source_value,
                target_value,
                rel_tol=FEATURE_REL_TOL,
                abs_tol=FEATURE_ABS_TOL,
            ), (
                f"{context}: feature {feature!r} differs; "
                f"source={source_value!r}, target={target_value!r}, "
                f"rel_tol={FEATURE_REL_TOL}, abs_tol={FEATURE_ABS_TOL}"
            )
        else:
            assert source_value == target_value, (
                f"{context}: feature {feature!r} differs; "
                f"source={source_value!r}, target={target_value!r}"
            )


def _assert_windows_equal(strategy, source_windows, target_windows):
    assert len(source_windows) == len(target_windows), (
        f"{strategy}: source has {len(source_windows)} windows, "
        f"target has {len(target_windows)}"
    )
    for index, (source, target) in enumerate(zip(source_windows, target_windows), start=1):
        assert source["window_start"] == target["window_start"], (
            f"{strategy}: window {index} start differs; "
            f"source={source['window_start']}, target={target['window_start']}"
        )
        assert source["window_end"] == target["window_end"], (
            f"{strategy}: window {index} end differs; "
            f"source={source['window_end']}, target={target['window_end']}"
        )
        assert source["game_ids"] == target["game_ids"], (
            f"{strategy}: window {index} game order/range differs; "
            f"source={source['game_ids']}, target={target['game_ids']}"
        )
        _assert_numeric_feature_dict_equal(
            f"{strategy} window {index} ({source['window_start']}-{source['window_end']})",
            source["features"],
            target["features"],
        )


def _assert_frontend_contract(client):
    page = client.get("/")
    assert page.status_code == 200
    assert "/static/hint-strategy.js" in page.text
    assert "/static/app.js" in page.text
    assert page.text.index("hint-strategy.js") < page.text.index("app.js")

    app_response = client.get("/static/app.js")
    helper_response = client.get("/static/hint-strategy.js")
    assert app_response.status_code == 200
    assert helper_response.status_code == 200
    app_source = app_response.text
    helper_source = helper_response.text

    assert "const hintPresentation = getHintPresentation(game);" in app_source
    assert "hintPresentation.available" in app_source
    assert "hintPresentation.promoted" in app_source
    assert "hintPresentation.promptVisible" in app_source
    assert "game?.hint_strategy === 'proactive_optional_hint'" in helper_source

    new_game_handler = app_source.split("$('new').onclick", 1)[1].split("$('hint')", 1)[0]
    assert "game = await api('/games','POST'" in new_game_handler
    assert "render()" in new_game_handler
    assert "game = await api('/games/' + row.id)" in app_source


@pytest.fixture
def source_strategy_histories(database):
    """Find one minimal real-model profile per strategy, without source writes."""
    test_url = os.environ.get("TEST_DATABASE_URL")
    if not test_url:
        pytest.skip("Set TEST_DATABASE_URL to an explicitly named test database")
    source_url = get_settings().database_url
    test_identity = _url_database_identity(test_url)
    source_identity = _url_database_identity(source_url)
    if test_identity[2] == "wordflow" or not any(
        marker in test_identity[2] for marker in ("test", "e2e", "ci")
    ):
        pytest.fail("Refusing to use a database not explicitly named for test/e2e/ci")
    if test_identity[2] == source_identity[2] or test_identity == source_identity:
        pytest.fail("Source and test database must be separate databases")

    # This engine is used only for SELECTs. PostgreSQL enforces read-only mode
    # for the complete source transaction, not just by test convention.
    from sqlalchemy import create_engine

    source_engine = create_engine(source_url, pool_pre_ping=True, hide_parameters=True)
    best_profiles = {}
    try:
        with source_engine.connect().execution_options(isolation_level="REPEATABLE READ") as conn:
            with conn.begin():
                conn.exec_driver_sql("SET TRANSACTION READ ONLY")
                source_database = conn.exec_driver_sql("SELECT current_database()").scalar_one()
                if source_database.lower() == test_identity[2]:
                    pytest.fail("Read-only source resolved to the test database")
                with Session(bind=conn) as source_db:
                    player_ids = source_db.scalars(
                        select(Player.id).where(Player.experiment_group == "synthetic")
                    ).all()
                    for player_id in player_ids:
                        windows = personalization_service.build_feature_windows(source_db, player_id)
                        if not windows:
                            continue
                        prediction = personalization_service.predict_stable_cluster(windows)
                        strategy = prediction["hint_strategy"]
                        if (strategy not in STRATEGIES
                                or validated_personalization_policy(prediction) is None):
                            continue
                        completed_count = source_db.scalar(
                            select(func.count(Game.id)).where(
                                Game.player_id == player_id,
                                Game.status.in_(["won", "lost"]),
                                Game.decision_json["simulator_version"].as_string() == "synthetic-v2.1",
                            )
                        ) or 0
                        if completed_count < len(windows) * 10:
                            continue
                        current = best_profiles.get(strategy)
                        if current is None or completed_count < current[0]:
                            best_profiles[strategy] = (
                                completed_count,
                                _snapshot_profile(source_db, player_id, prediction),
                            )
    finally:
        source_engine.dispose()

    missing = set(STRATEGIES) - set(best_profiles)
    if missing:
        pytest.fail("Source database lacks eligible real-model profiles for: " + ", ".join(sorted(missing)))
    return {strategy: best_profiles[strategy][1] for strategy in STRATEGIES}


def _register_test_player(client, database, username, *, copy_profile=None):
    response = client.post("/api/v1/auth/register", json={
        "username": username,
        "password": PASSWORD,
    })
    assert response.status_code == 201, response.text
    player_id = UUID(response.json()["player_id"])

    # All mutations below bind to the per-test schema created from TEST_DATABASE_URL.
    with Session(database) as db, db.begin():
        player = db.get(Player, player_id)
        player.experiment_group = "synthetic"
        if copy_profile is not None:
            solutions_by_source_id = {}
            existing_by_word = {
                solution.word: solution
                for solution in db.scalars(select(Solution)).all()
            }
            for source_solution in copy_profile["solutions"]:
                target_solution = existing_by_word.get(source_solution["word"])
                if target_solution is None:
                    target_solution = Solution(
                        word=source_solution["word"],
                        difficulty=source_solution["difficulty"],
                        frequency_score=source_solution["frequency_score"],
                        enabled=source_solution["enabled"],
                    )
                    db.add(target_solution)
                    db.flush()
                    existing_by_word[target_solution.word] = target_solution
                solutions_by_source_id[source_solution["id"]] = target_solution.id

            for source_game in copy_profile["games"]:
                db.add(Game(
                    id=source_game["id"],
                    player_id=player_id,
                    solution_id=solutions_by_source_id[source_game["solution_id"]],
                    difficulty=source_game["difficulty"],
                    status=source_game["status"],
                    started_at=source_game["started_at"],
                    ended_at=source_game["ended_at"],
                    policy_version=source_game["policy_version"],
                    model_version=source_game["model_version"],
                    feature_cutoff_at=source_game["feature_cutoff_at"],
                    decision_json=source_game["decision_json"],
                    request_id=source_game["request_id"],
                ))
            for source_guess in copy_profile["guesses"]:
                db.add(Guess(**source_guess))
            for source_hint in copy_profile["hints"]:
                db.add(Hint(**source_hint))
    return player_id


@pytest.mark.parametrize("strategy", STRATEGIES)
def test_real_kmeans_game_and_hint_flow(client, database, source_strategy_histories, strategy):
    profile = source_strategy_histories[strategy]
    username = "e2e_" + strategy[:12] + "_" + uuid4().hex[:8]
    player_id = _register_test_player(client, database, username, copy_profile=profile)

    # Confirm the copied PostgreSQL rows reproduce source windows and a real
    # artifact prediction. No model method or prediction is mocked.
    with Session(database) as db:
        target_games = db.scalars(
            select(Game)
            .where(
                Game.player_id == player_id,
                Game.status.in_(["won", "lost"]),
                Game.decision_json["simulator_version"].as_string() == "synthetic-v2.1",
            )
            .order_by(Game.started_at, Game.id)
        ).all()
        windows = personalization_service.build_feature_windows(db, player_id)
        prediction = personalization_service.predict_stable_cluster(windows)
        target_window_snapshots = [{
            "window_start": window["window_start"],
            "window_end": window["window_end"],
            "game_ids": [
                game.id for game in target_games[
                    window["window_start"] - 1:window["window_end"]
                ]
            ],
            "features": dict(window["features"]),
        } for window in windows]

    _assert_windows_equal(strategy, profile["windows"], target_window_snapshots)
    assert prediction["hint_strategy"] == strategy
    for key, source_value in profile["prediction"].items():
        if key == "features":
            _assert_numeric_feature_dict_equal(
                f"{strategy} stable prediction features",
                source_value,
                prediction[key],
            )
        else:
            assert prediction[key] == source_value, (
                f"{strategy}: prediction field {key!r} changed; "
                f"source={source_value!r}, target={prediction[key]!r}"
            )
    assert validated_personalization_policy(prediction) is not None

    create = client.post("/api/v1/games", json={"request_id": str(uuid4())})
    assert create.status_code == 201, create.text
    created_game = create.json()
    decision = created_game["decision"]
    stable_cluster = prediction["stable_cluster"]
    artifact_policy = personalization_service.policy_config[stable_cluster]

    assert created_game["policy_version"] == "kmeans-personalization-v2"
    assert created_game["model_version"] == personalization_service.model_version
    assert created_game["difficulty"] == 1
    assert created_game["journey_status"] == "active"
    assert created_game["decision"]["kmeans_difficulty_change_applied"] is False
    with Session(database) as db:
        persisted_game = db.get(Game, UUID(created_game["id"]))
        assert persisted_game is not None
        assert persisted_game.model_version == personalization_service.model_version
        assert created_game["model_version"] == persisted_game.model_version
    assert decision["cluster"] == prediction["cluster"]
    assert decision["stable_cluster"] == stable_cluster
    assert decision["behavior_role"] == personalization_service.cluster_mapping[stable_cluster]
    assert decision["behavior_role"] == prediction["behavior_role"]
    assert prediction["policy"] == artifact_policy["policy"]
    assert decision["difficulty_change"] == artifact_policy["difficulty_change"]
    assert decision["hint_strategy"] == artifact_policy["hint_strategy"] == strategy
    assert created_game["hint_strategy"] == strategy
    assert decision["features"] == prediction["features"]

    # The actual game GET is the persistence/reload check used by the frontend.
    reloaded = client.get("/api/v1/games/" + created_game["id"])
    assert reloaded.status_code == 200
    assert reloaded.json()["hint_strategy"] == strategy
    assert reloaded.json()["decision"] == decision
    _assert_frontend_contract(client)

    position = 2
    request_id = uuid4()
    hint_response = client.post(
        f"/api/v1/games/{created_game['id']}/hints",
        json={"request_id": str(request_id), "position": position},
    )
    assert hint_response.status_code == 200, hint_response.text
    hint_result = hint_response.json()
    assert set(hint_result) == {"position", "letter"}
    assert hint_result["position"] == position

    with Session(database) as db:
        game_row = db.get(Game, UUID(created_game["id"]))
        solution_word = db.get(Solution, game_row.solution_id).word
        assert hint_result["letter"] == solution_word[position]
        saved_hints = db.scalars(select(Hint).where(Hint.game_id == game_row.id)).all()
        saved_events = db.scalars(select(Event).where(
            Event.game_id == game_row.id,
            Event.event_type == "hint_used",
        )).all()
        assert len(saved_hints) == 1
        assert saved_hints[0].type == "reveal_letter"
        assert saved_hints[0].cost == 0
        assert saved_hints[0].result_json == hint_result
        assert saved_hints[0].idempotency_key == request_id
        assert len(saved_events) == 1
        assert saved_events[0].player_id == player_id
        # A user-started game has no simulator_version; its event is real even
        # though its player's historical cohort is synthetic.
        assert saved_events[0].source == "real"

    second_hint = client.post(
        f"/api/v1/games/{created_game['id']}/hints",
        json={"request_id": str(uuid4()), "position": 1},
    )
    assert second_hint.status_code == 409
    assert second_hint.json()["error"]["code"] == "hint_already_used"

    after_hint = client.get("/api/v1/games/" + created_game["id"])
    assert after_hint.status_code == 200
    assert after_hint.json()["hint_used"] is True
    assert after_hint.json()["hint"] == hint_result
    assert after_hint.json()["hint_strategy"] == strategy
    with Session(database) as db:
        assert db.scalar(select(func.count(Hint.id)).where(
            Hint.game_id == UUID(created_game["id"]))) == 1
        assert db.scalar(select(func.count(Event.id)).where(
            Event.game_id == UUID(created_game["id"]),
            Event.event_type == "hint_used")) == 1


def test_ineligible_synthetic_player_uses_default_without_model_claim(client, database):
    username = "e2e_fallback_" + uuid4().hex[:8]
    _register_test_player(client, database, username)

    response = client.post("/api/v1/games", json={"request_id": str(uuid4())})
    assert response.status_code == 201, response.text
    game = response.json()
    assert game["hint_strategy"] is None
    assert game["model_version"] is None
    with Session(database) as db:
        persisted_game = db.get(Game, UUID(game["id"]))
        assert persisted_game is not None
        assert persisted_game.model_version is None
        assert game["model_version"] == persisted_game.model_version
    assert game["decision"].get("cluster") is None
    assert game["decision"].get("stable_cluster") is None
    assert game["decision"].get("hint_strategy") is None
    assert game["policy_version"] == "journey-v1"
    assert game["difficulty"] == 1
    assert game["status"] == "active"
