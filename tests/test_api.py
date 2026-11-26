from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from threading import Barrier
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

import backend.db as db_module
from backend.config import get_settings
from backend.main import app, COOKIE, limiter
from backend.models import (
    AuthSession,
    Event,
    Game,
    Guess,
    Hint,
    Journey,
    Player,
    Solution,
    utcnow,
)

pytestmark = pytest.mark.postgres
PASSWORD = 'test-only-password-123'


# ============================================================
# Helpers
# ============================================================

def register(client, name='alice', **extra):
    response = client.post(
        '/api/v1/auth/register',
        json={'username': name, 'password': PASSWORD, **extra},
    )
    assert response.status_code == 201, response.text
    return response.json()


def start(client, request_id=None, difficulty=None):
    body = {'request_id': request_id or str(uuid4())}
    if difficulty is not None:
        body['difficulty'] = difficulty

    response = client.post('/api/v1/games', json=body)
    assert response.status_code == 201, response.text
    return response.json()


def guess(client, game_id, word='apple', request_id=None):
    return client.post(
        f'/api/v1/games/{game_id}/guesses',
        json={
            'word': word,
            'request_id': request_id or str(uuid4()),
        },
    )


def win_game(client, database, game):
    with Session(database) as db:
        saved = db.get(Game, UUID(game['id']))
        assert saved is not None
        solution = db.get(Solution, saved.solution_id)
        assert solution is not None
        word = solution.word

    return guess(client, game['id'], word)


def win_three_fast_games(client, database, first_game):
    """
    Thắng 3 trận liên tiếp, mỗi trận bằng 1 lượt đoán.

    Hai trận tiếp theo phải được tạo ở cùng level với trận đầu.
    Sau trận thắng thứ ba, Journey mới được tăng level.
    """
    game = first_game

    for index in range(3):
        result = win_game(client, database, game)

        assert result.status_code == 200, result.text
        assert result.json()['status'] == 'won'

        if index < 2:
            game = start(client)
            assert game['difficulty'] == first_game['difficulty']

    return result


def lose_game(client, game):
    result = None

    for _ in range(6):
        result = guess(client, game['id'], 'alley')
        assert result.status_code == 200, result.text

    assert result.json()['status'] == 'lost'
    return result


def reach_level(client, database, first_game, target_level):
    """
    Bắt đầu từ first_game và tiến đến target_level bằng
    3 trận thắng nhanh liên tiếp ở mỗi level.
    """
    game = first_game

    while game['difficulty'] < target_level:
        current_level = game['difficulty']

        result = win_three_fast_games(client, database, game)
        assert result.status_code == 200, result.text
        assert result.json()['current_level'] == current_level + 1

        game = start(client)
        assert game['difficulty'] == current_level + 1

    return game



def lose_twice_at_current_level(client, game):
    """
    Thua 2 trận liên tiếp:
    - Trận 1: giữ nguyên cấp độ.
    - Trận 2: giảm 1 cấp độ và mở quyền chọn lại.
    """
    original_level = game['difficulty']

    first_loss = lose_game(client, game)
    first_body = first_loss.json()

    assert first_body['current_level'] == original_level
    assert first_body['can_select_level'] is False

    second_game = start(client)

    assert second_game['difficulty'] == original_level

    second_loss = lose_game(client, second_game)
    second_body = second_loss.json()

    expected_level = max(1, original_level - 1)

    assert second_body['current_level'] == expected_level
    assert second_body['can_select_level'] is True

    return second_game, second_loss



def test_credentials_expiry_consent(client, database):
    register(client)

    assert client.post(
        '/api/v1/auth/register',
        json={'username': 'ALICE', 'password': PASSWORD},
    ).status_code == 409

    assert client.post(
        '/api/v1/auth/login',
        json={'username': 'alice', 'password': 'wrong-password-123'},
    ).status_code == 401

    assert client.post(
        '/api/v1/auth/login',
        json={'username': 'nobody', 'password': 'wrong-password-123'},
    ).json() == {
        'error': {
            'code': 'invalid_credentials',
            'message': 'Invalid username or password',
        }
    }

    assert client.post(
        '/api/v1/me/consent',
        json={'research_consent': True},
    ).json()['research_consent']

    assert not client.post(
        '/api/v1/me/consent',
        json={'research_consent': False},
    ).json()['research_consent']

    with Session(database) as db, db.begin():
        session = db.scalar(select(AuthSession))
        session.expires_at = utcnow() - timedelta(seconds=1)

    assert client.get('/api/v1/auth/me').status_code == 401


def test_ownership_and_untrusted_fields(client):
    register(client)
    game = start(client)

    with TestClient(app, headers={'Origin': 'http://localhost:8000'}) as other:
        register(other, 'bob')

        assert other.get('/api/v1/games/' + game['id']).status_code == 404
        assert guess(other, game['id']).status_code == 404

        assert other.post(
            f"/api/v1/games/{game['id']}/abandon"
        ).status_code == 404

        assert other.get('/api/v1/me/history').json()['games'] == []

        assert other.post(
            '/api/v1/games',
            json={
                'request_id': str(uuid4()),
                'player_id': 'forged',
            },
        ).status_code == 422


def test_new_player_starts_level_one_and_old_history_is_not_backfilled(
    client,
    database,
):
    register(client)

    with Session(database) as db, db.begin():
        player = db.scalar(select(Player))
        solution = db.scalar(
            select(Solution).where(Solution.difficulty == 4)
        )

        old_game = Game(
            player_id=player.id,
            solution_id=solution.id,
            difficulty=4,
            status='won',
            started_at=utcnow() - timedelta(days=2),
            ended_at=utcnow() - timedelta(days=2),
            policy_version='fixed-v1',
            feature_cutoff_at=utcnow() - timedelta(days=2),
            decision_json={},
            request_id=uuid4(),
        )

        db.add(old_game)
        db.flush()
        old_id = old_game.id

    game = start(client, difficulty=4)

    assert game['difficulty'] == 1
    assert game['journey_status'] == 'active'
    assert game['current_level'] == 1
    assert game['transition_reason'] == 'journey_started'
    assert game['decision']['journey_requested_level_ignored'] is True

    with Session(database) as db:
        saved_old = db.get(Game, old_id)

        assert saved_old.difficulty == 4
        assert saved_old.journey_id is None

        new_game = db.get(Game, UUID(game['id']))

        assert new_game.difficulty == 1
        assert new_game.journey_id == UUID(game['journey_id'])

        journey = db.get(Journey, UUID(game['journey_id']))

        assert journey.status == 'active'
        assert journey.current_level == 1


# ============================================================
# Journey progression: 3 consecutive fast wins
# ============================================================


# ============================================================
# Journey progression
# ============================================================

def test_wins_progress_level_one_through_five_and_complete_journey(
    client,
    database,
):
    register(client)

    game = start(client)
    journey_id = game['journey_id']

    for level in range(1, 6):
        assert game['difficulty'] == level

        if level < 5:
            result = win_three_fast_games(client, database, game)
        else:
            result = win_game(client, database, game)

        assert result.status_code == 200, result.text

        body = result.json()

        if level < 5:
            assert body['journey_status'] == 'active'
            assert body['current_level'] == level + 1
            assert body['can_select_level'] is False

            game = start(client)

            assert game['difficulty'] == level + 1
            assert game['journey_id'] == journey_id
            assert game['transition_reason'] == 'win_progression'
        else:
            assert body['journey_status'] == 'completed'
            assert body['journey_completed'] is True
            assert body['can_start_new_journey'] is True
            assert body['current_level'] == 5

    with Session(database) as db:
        journey = db.get(Journey, UUID(journey_id))

        assert journey.status == 'completed'
        assert journey.current_level == 5
        assert journey.can_select_level is False
        assert journey.completed_at is not None


# ------------------------------------------------------------
# Two consecutive losses decrease the level and unlock reselection
# ------------------------------------------------------------

@pytest.mark.parametrize("selected_level", [1, 2, 3, 4, 5])
def test_loss_at_level_three_allows_player_reselection(
    client,
    db_session,
    selected_level,
):
    player = register(client)
    reach_level(client, db_session, target_level=3)

    second_game, second_loss = lose_twice_at_current_level(
        client,
        db_session,
    )

    lost = second_loss.json()

    assert lost["can_select_level"] is True
    assert lost["current_level"] == 2

    selected = start(client, difficulty=selected_level)

    assert selected["difficulty"] == selected_level
    assert selected["transition_reason"] == "player_reselection"
    assert selected["can_select_level"] is False

    with db_session() as session:
        journey = session.scalar(
            select(Journey).where(Journey.player_id == player["id"])
        )

        assert journey.current_level == selected_level
        assert journey.can_select_level is False

        journey_event = session.scalar(
            select(Event)
            .where(
                Event.player_id == player["id"],
                Event.event_type == "journey_level_reselected",
            )
            .order_by(Event.created_at.desc())
        )

        assert journey_event is not None
        assert journey_event.payload_json["previous_level"] == 2
        assert journey_event.payload_json["selected_level"] == selected_level


# ------------------------------------------------------------
# Reselection at Level 1: progression still requires 3 fast wins
# ------------------------------------------------------------

def test_reselected_level_one_win_advances_to_level_two(
    client,
    database,
):
    register(client)

    first = start(client)
    win_three_fast_games(client, database, first)

    second = start(client)
    win_three_fast_games(client, database, second)

    third = start(client)
    assert third['difficulty'] == 3

    # Two losses decrease the Journey to Level 2.
    lose_twice_at_current_level(client, third)

    # Player chooses Level 1.
    chosen = start(client, difficulty=1)

    assert chosen['difficulty'] == 1
    assert chosen['transition_reason'] == 'player_reselection'

    # First fast win: stay at Level 1.
    first_win = win_game(client, database, chosen)

    assert first_win.status_code == 200
    assert first_win.json()['current_level'] == 1

    second_game = start(client)

    assert second_game['difficulty'] == 1

    # Second fast win: still stay at Level 1.
    second_win = win_game(client, database, second_game)

    assert second_win.status_code == 200
    assert second_win.json()['current_level'] == 1

    third_game = start(client)

    assert third_game['difficulty'] == 1

    # Third consecutive fast win: advance to Level 2.
    third_win = win_game(client, database, third_game)

    assert third_win.status_code == 200
    assert third_win.json()['current_level'] == 2

    next_game = start(client)

    assert next_game['difficulty'] == 2
    assert next_game['transition_reason'] == 'win_progression'


@pytest.mark.parametrize('difficulty', [0, 6])
def test_level_selection_outside_one_to_five_is_rejected(
    client,
    difficulty,
):
    register(client)

    response = client.post(
        '/api/v1/games',
        json={
            'request_id': str(uuid4()),
            'difficulty': difficulty,
        },
    )

    assert response.status_code == 422


# ------------------------------------------------------------
# Player cannot bypass normal progression
# ------------------------------------------------------------

def test_player_cannot_override_win_progression(client, database):
    register(client)

    first = start(client)

    first_win = win_game(client, database, first)

    assert first_win.json()['current_level'] == 1

    second = start(client)

    assert second['difficulty'] == 1

    second_win = win_game(client, database, second)

    assert second_win.json()['current_level'] == 1

    third = start(client)

    assert third['difficulty'] == 1

    third_win = win_game(client, database, third)

    assert third_win.json()['current_level'] == 2

    # Request Level 5 without permission.
    next_game = start(client, difficulty=5)

    assert next_game['difficulty'] == 2
    assert next_game['decision']['journey_requested_level_accepted'] is False
    assert next_game['decision']['journey_requested_level_ignored'] is True


# ------------------------------------------------------------
# Abandon does not decrease the current level
# ------------------------------------------------------------

def test_abandon_allows_reselection_and_records_event(
    client,
    database,
):
    register(client)

    first = start(client)
    win_three_fast_games(client, database, first)

    second = start(client)
    win_three_fast_games(client, database, second)

    third = start(client)

    assert third['difficulty'] == 3

    abandoned = client.post(
        f"/api/v1/games/{third['id']}/abandon"
    )

    assert abandoned.status_code == 200
    assert abandoned.json()['can_select_level'] is True
    assert abandoned.json()['current_level'] == 3

    selected = start(client, difficulty=4)

    assert selected['difficulty'] == 4
    assert selected['transition_reason'] == 'player_reselection'

    with Session(database) as db:
        journey = db.get(
            Journey,
            UUID(third['journey_id']),
        )

        assert journey.current_level == 4
        assert journey.can_select_level is False

        record = db.scalar(
            select(Event).where(
                Event.game_id == UUID(selected['id']),
                Event.event_type == 'journey_level_reselected',
            )
        )

        assert record is not None
        assert record.payload_json['previous_level'] == 3
        assert record.payload_json['selected_level'] == 4
        assert record.payload_json['available_after'] == (
            'abandon_reselection_available'
        )


# ------------------------------------------------------------
# Completed Journey can restart from Level 1
# ------------------------------------------------------------

def test_completed_journey_restart_creates_new_level_one_journey(
    client,
    database,
):
    register(client)

    game = start(client)
    old_journey_id = game['journey_id']

    for level in range(1, 6):
        assert game['difficulty'] == level

        if level < 5:
            win_three_fast_games(client, database, game)
            game = start(client)
        else:
            final_win = win_game(client, database, game)

            assert final_win.status_code == 200
            assert final_win.json()['journey_status'] == 'completed'

    completed = client.get('/api/v1/me/journey').json()

    assert completed['journey_status'] == 'completed'
    assert completed['can_start_new_journey'] is True

    restarted = start(client, difficulty=4)

    assert restarted['difficulty'] == 1
    assert restarted['journey_id'] != old_journey_id
    assert restarted['transition_reason'] == 'journey_restart'
    assert restarted['decision']['journey_requested_level_ignored'] is True

    with Session(database) as db:
        assert db.scalar(
            select(func.count()).select_from(Journey)
        ) == 2

        event_row = db.scalar(
            select(Event).where(
                Event.game_id == UUID(restarted['id']),
                Event.event_type == 'journey_restarted',
            )
        )

        assert event_row is not None
        assert event_row.payload_json['selected_level'] == 1


# ------------------------------------------------------------
# Resume and idempotency
# ------------------------------------------------------------

def test_resume_and_retry_preserve_journey_and_difficulty(
    client,
    database,
):
    register(client)

    request_id = str(uuid4())

    game = start(
        client,
        request_id=request_id,
        difficulty=4,
    )

    assert game['difficulty'] == 1

    resumed = client.get(
        '/api/v1/games/' + game['id']
    ).json()

    assert resumed['difficulty'] == 1
    assert resumed['journey_id'] == game['journey_id']

    retry = start(
        client,
        request_id=request_id,
        difficulty=4,
    )

    assert retry['id'] == game['id']
    assert retry['difficulty'] == 1

    conflict = client.post(
        '/api/v1/games',
        json={
            'request_id': request_id,
            'difficulty': 2,
        },
    )

    assert conflict.status_code == 409
    assert conflict.json()['error']['code'] == (
        'game_idempotency_conflict'
    )

    next_request = client.post(
        '/api/v1/games',
        json={
            'request_id': str(uuid4()),
            'difficulty': 5,
        },
    )

    assert next_request.status_code == 409
    assert next_request.json()['error']['code'] == (
        'active_game_exists'
    )


# ------------------------------------------------------------
# Reselect Level 5 and complete Journey
# ------------------------------------------------------------

def test_reselected_level_five_win_completes_journey_without_another_level_five_game(
    client,
    database,
):
    register(client)

    first = start(client)
    win_three_fast_games(client, database, first)

    second = start(client)
    win_three_fast_games(client, database, second)

    third = start(client)

    assert third['difficulty'] == 3

    lose_twice_at_current_level(client, third)

    # After two losses, current level is 2.
    selected_five = start(client, difficulty=5)

    assert selected_five['difficulty'] == 5
    assert selected_five['journey_id'] == third['journey_id']

    completed = win_game(
        client,
        database,
        selected_five,
    )

    assert completed.status_code == 200
    assert completed.json()['journey_status'] == 'completed'
    assert completed.json()['journey_completed'] is True
    assert completed.json()['can_start_new_journey'] is True

    with Session(database) as db:
        journey = db.get(
            Journey,
            UUID(third['journey_id']),
        )

        level_five_games = db.scalar(
            select(func.count())
            .select_from(Game)
            .where(
                Game.journey_id == UUID(third['journey_id']),
                Game.difficulty == 5,
            )
        )

        assert journey.status == 'completed'
        assert journey.current_level == 5
        assert journey.can_select_level is False
        assert level_five_games == 1


# ------------------------------------------------------------
# Completed Level 5 cannot accept another guess
# ------------------------------------------------------------

def test_completed_level_five_game_rejects_later_guess_without_changing_journey(
    client,
    database,
):
    register(client)

    game = start(client)

    for level in range(1, 5):
        assert game['difficulty'] == level

        win_three_fast_games(client, database, game)

        game = start(client)

    assert game['difficulty'] == 5

    final_game = game

    won = win_game(
        client,
        database,
        final_game,
    )

    assert won.status_code == 200
    assert won.json()['journey_status'] == 'completed'

    journey_before = client.get(
        '/api/v1/me/journey'
    ).json()

    with Session(database) as db:
        guess_count_before = db.scalar(
            select(func.count())
            .select_from(Guess)
            .where(Guess.game_id == UUID(final_game['id']))
        )

        events_before = db.scalar(
            select(func.count())
            .select_from(Event)
            .where(Event.game_id == UUID(final_game['id']))
        )

    rejected = guess(
        client,
        final_game['id'],
        'alley',
    )

    assert rejected.status_code == 409
    assert rejected.json()['error']['code'] == 'game_finished'

    assert client.get('/api/v1/me/journey').json() == journey_before

    with Session(database) as db:
        assert db.scalar(
            select(func.count())
            .select_from(Guess)
            .where(Guess.game_id == UUID(final_game['id']))
        ) == guess_count_before

        assert db.scalar(
            select(func.count())
            .select_from(Event)
            .where(Event.game_id == UUID(final_game['id']))
        ) == events_before

        journey = db.get(
            Journey,
            UUID(final_game['journey_id']),
        )

        assert journey.status == 'completed'
        assert journey.current_level == 5
        assert journey.can_select_level is False


# ------------------------------------------------------------
# Failed reselection must rollback completely
# ------------------------------------------------------------

def test_missing_reselected_level_solution_rolls_back_journey_selection(
    client,
    db_session,
):
    player = register(client)
    reach_level(client, db_session, target_level=3)

    lose_twice_at_current_level(client, db_session)

    with db_session() as session:
        journey = session.scalar(
            select(Journey).where(Journey.player_id == player["id"])
        )

        assert journey.current_level == 2
        assert journey.can_select_level is True

        transition_before = journey.transition_reason

        # Tạm vô hiệu hóa toàn bộ solution của level 4.
        solutions = session.scalars(
            select(Solution).where(
                Solution.difficulty == 4,
                Solution.is_active.is_(True),
            )
        ).all()

        assert solutions

        for solution in solutions:
            solution.is_active = False

        session.flush()

    response = client.post(
        "/api/games",
        json={"difficulty": 4},
    )

    assert response.status_code == 503

    with db_session() as session:
        journey = session.scalar(
            select(Journey).where(Journey.player_id == player["id"])
        )

        assert journey.current_level == 2
        assert journey.can_select_level is True
        assert journey.transition_reason == transition_before

        # Khôi phục solution.
        solutions = session.scalars(
            select(Solution).where(
                Solution.difficulty == 4,
            )
        ).all()

        for solution in solutions:
            solution.is_active = True


# ------------------------------------------------------------
# Hint must not bypass Journey progression
# ------------------------------------------------------------

@pytest.mark.parametrize('difficulty', range(1, 6))
def test_hint_v1_at_every_journey_level_preserves_progression(
    client,
    database,
    difficulty,
):
    register(client)

    game = start(client)

    for level in range(1, difficulty):
        assert game['difficulty'] == level

        win_three_fast_games(client, database, game)

        game = start(client)

    assert game['difficulty'] == difficulty

    journey_before = client.get(
        '/api/v1/me/journey'
    ).json()

    path = f"/api/v1/games/{game['id']}/hints"
    request_id = str(uuid4())

    first_hint = client.post(
        path,
        json={
            'position': 2,
            'request_id': request_id,
        },
    )

    assert first_hint.status_code == 200, first_hint.text
    assert set(first_hint.json()) == {'position', 'letter'}
    assert first_hint.json()['position'] == 2

    with Session(database) as db:
        saved_game = db.get(
            Game,
            UUID(game['id']),
        )

        solution = db.get(
            Solution,
            saved_game.solution_id,
        )

        hint_rows = db.scalars(
            select(Hint).where(
                Hint.game_id == saved_game.id
            )
        ).all()

        assert len(hint_rows) == 1
        assert hint_rows[0].type == 'reveal_letter'
        assert hint_rows[0].cost == 0
        assert hint_rows[0].result_json == first_hint.json()
        assert first_hint.json()['letter'] == solution.word[2]

        hint_events = db.scalars(
            select(Event).where(
                Event.game_id == saved_game.id,
                Event.event_type == 'hint_used',
            )
        ).all()

        assert len(hint_events) == 1
        assert saved_game.difficulty == difficulty
        assert saved_game.status == 'active'

    second_hint = client.post(
        path,
        json={
            'position': 3,
            'request_id': str(uuid4()),
        },
    )

    assert second_hint.status_code == 409
    assert second_hint.json()['error']['code'] == (
        'hint_already_used'
    )

    assert client.get('/api/v1/me/journey').json() == journey_before

    with Session(database) as db:
        assert db.scalar(
            select(func.count())
            .select_from(Hint)
            .where(Hint.game_id == UUID(game['id']))
        ) == 1

        assert db.scalar(
            select(func.count())
            .select_from(Event)
            .where(
                Event.game_id == UUID(game['id']),
                Event.event_type == 'hint_used',
            )
        ) == 1

    won = win_game(client, database, game)

    assert won.status_code == 200

    if difficulty == 5:
        assert won.json()['journey_status'] == 'completed'
        assert won.json()['current_level'] == 5
    else:
        # One fast win is not enough to advance.
        assert won.json()['journey_status'] == 'active'
        assert won.json()['current_level'] == difficulty


# ------------------------------------------------------------
# Racing abandon and final guess
# ------------------------------------------------------------

def test_racing_abandon_and_final_guess_has_one_consistent_journey_transition(
    client,
    database,
):
    register(client)

    first = start(client)
    win_three_fast_games(client, database, first)

    second = start(client)
    win_three_fast_games(client, database, second)

    game = start(client)

    assert game['difficulty'] == 3

    with Session(database) as db:
        saved = db.get(
            Game,
            UUID(game['id']),
        )

        answer = db.get(
            Solution,
            saved.solution_id,
        ).word

    assert answer not in {'alley', 'allee'}

    # Five wrong guesses, then the correct guess: 6 total.
    for _ in range(5):
        response = guess(
            client,
            game['id'],
            'alley',
        )

        assert response.status_code == 200

    token = client.cookies.get(COOKIE)
    barrier = Barrier(2)

    def abandon_request(_):
        with TestClient(
            app,
            headers={'Origin': 'http://localhost:8000'},
        ) as concurrent_client:
            concurrent_client.cookies.set(COOKIE, token)
            barrier.wait(timeout=10)

            return concurrent_client.post(
                f"/api/v1/games/{game['id']}/abandon"
            )

    def final_guess_request(_):
        with TestClient(
            app,
            headers={'Origin': 'http://localhost:8000'},
        ) as concurrent_client:
            concurrent_client.cookies.set(COOKIE, token)
            barrier.wait(timeout=10)

            return guess(
                concurrent_client,
                game['id'],
                answer,
            )

    with ThreadPoolExecutor(2) as pool:
        abandon_future = pool.submit(abandon_request, 0)
        guess_future = pool.submit(final_guess_request, 1)

        abandon_response = abandon_future.result(timeout=30)
        guess_response = guess_future.result(timeout=30)

    assert sorted([
        abandon_response.status_code,
        guess_response.status_code,
    ]) == [200, 409]

    with Session(database) as db:
        saved_game = db.get(
            Game,
            UUID(game['id']),
        )

        journey = db.get(
            Journey,
            UUID(game['journey_id']),
        )

        terminal_events = list(
            db.scalars(
                select(Event.event_type).where(
                    Event.game_id == saved_game.id,
                    Event.event_type.in_([
                        'game_abandoned',
                        'game_won',
                    ]),
                )
            )
        )

        advanced_events = db.scalar(
            select(func.count())
            .select_from(Event)
            .where(
                Event.game_id == saved_game.id,
                Event.event_type == 'journey_level_advanced',
            )
        )

        assert len(terminal_events) == 1
        assert advanced_events == 0

        if saved_game.status == 'won':
            assert journey.status == 'active'
            assert journey.current_level == 2
            assert journey.can_select_level is False
            assert journey.transition_reason == 'win_maintain_level'

            assert terminal_events == ['game_won']
            assert abandon_response.status_code == 409
            assert guess_response.status_code == 200

        else:
            assert saved_game.status == 'abandoned'
            assert journey.status == 'active'
            assert journey.current_level == 2
            assert journey.can_select_level is True
            assert journey.transition_reason == (
                'abandon_reselection_available'
            )

            assert terminal_events == ['game_abandoned']
            assert abandon_response.status_code == 200
            assert guess_response.status_code == 409



@pytest.mark.parametrize('selected_level', range(1, 6))
def test_loss_at_level_three_allows_player_reselection(
    client,
    database,
    selected_level,
):
    register(client)

    # Level 1 -> Level 2: requires 3 consecutive fast wins.
    level_one = start(client)
    win_three_fast_games(client, database, level_one)

    level_two = start(client)
    assert level_two['difficulty'] == 2

    # Level 2 -> Level 3: also requires 3 consecutive fast wins.
    win_three_fast_games(client, database, level_two)

    level_three = start(client)
    assert level_three['difficulty'] == 3

    # Only the second consecutive loss opens reselection.
    _, second_loss = lose_twice_at_current_level(client, level_three)

    lost = second_loss.json()

    assert lost['can_select_level'] is True
    assert lost['current_level'] == 2

    selected = start(client, difficulty=selected_level)

    assert selected['difficulty'] == selected_level
    assert selected['journey_id'] == level_three['journey_id']
    assert selected['transition_reason'] == 'player_reselection'
    assert selected['can_select_level'] is False

    with Session(database) as db:
        journey_event = db.scalar(
            select(Event).where(
                Event.game_id == UUID(selected['id']),
                Event.event_type == 'journey_level_reselected',
            )
        )

        assert journey_event is not None
        assert journey_event.payload_json['previous_level'] == 2
        assert journey_event.payload_json['selected_level'] == selected_level


def test_reselected_level_one_win_advances_to_level_two(client, database):
    register(client)

    # Reach level 3 using the required fast-win streaks.
    first = start(client)
    win_three_fast_games(client, database, first)

    second = start(client)
    win_three_fast_games(client, database, second)

    third = start(client)
    assert third['difficulty'] == 3

    # Two consecutive losses unlock level reselection.
    lose_twice_at_current_level(client, third)

    chosen = start(client, difficulty=1)

    assert chosen['difficulty'] == 1

    # One or two fast wins are not enough to advance.
    first_win = win_game(client, database, chosen)
    assert first_win.json()['current_level'] == 1

    second_game = start(client)
    assert second_game['difficulty'] == 1

    second_win = win_game(client, database, second_game)
    assert second_win.json()['current_level'] == 1

    # The third consecutive fast win advances to level 2.
    third_game = start(client)
    assert third_game['difficulty'] == 1

    third_win = win_game(client, database, third_game)

    assert third_win.status_code == 200
    assert third_win.json()['current_level'] == 2

    next_game = start(client)

    assert next_game['difficulty'] == 2
    assert next_game['transition_reason'] == 'win_progression'


@pytest.mark.parametrize('difficulty', [0, 6])
def test_level_selection_outside_one_to_five_is_rejected(
    client,
    difficulty,
):
    register(client)

    response = client.post(
        '/api/v1/games',
        json={
            'request_id': str(uuid4()),
            'difficulty': difficulty,
        },
    )

    assert response.status_code == 422


def test_player_cannot_override_win_progression(client, database):
    register(client)

    first = start(client)

    # A single win must not advance the Journey.
    first_win = win_game(client, database, first)
    assert first_win.json()['current_level'] == 1

    second = start(client)
    assert second['difficulty'] == 1

    second_win = win_game(client, database, second)
    assert second_win.json()['current_level'] == 1

    third = start(client)
    assert third['difficulty'] == 1

    third_win = win_game(client, database, third)
    assert third_win.json()['current_level'] == 2

    # User requests level 5, but Journey progression controls
    # the actual level.
    next_game = start(client, difficulty=5)

    assert next_game['difficulty'] == 2
    assert next_game['decision']['journey_requested_level_accepted'] is False
    assert next_game['decision']['journey_requested_level_ignored'] is True


def test_abandon_allows_reselection_and_records_event(client, database):
    register(client)

    first = start(client)
    win_three_fast_games(client, database, first)

    second = start(client)
    win_three_fast_games(client, database, second)

    third = start(client)
    assert third['difficulty'] == 3

    abandoned = client.post(
        f"/api/v1/games/{third['id']}/abandon"
    )

    assert abandoned.status_code == 200
    assert abandoned.json()['can_select_level'] is True

    selected = start(client, difficulty=4)

    assert selected['difficulty'] == 4
    assert selected['transition_reason'] == 'player_reselection'

    with Session(database) as db:
        record = db.scalar(
            select(Event).where(
                Event.game_id == UUID(selected['id']),
                Event.event_type == 'journey_level_reselected',
            )
        )

        assert record is not None
        assert record.payload_json['previous_level'] == 3
        assert record.payload_json['selected_level'] == 4
        assert record.payload_json['available_after'] == (
            'abandon_reselection_available'
        )


def test_completed_journey_restart_creates_new_level_one_journey(
    client,
    database,
):
    register(client)

    old_journey_id = None
    game = start(client)

    for level in range(1, 6):
        assert game['difficulty'] == level
        old_journey_id = game['journey_id']

        if level < 5:
            win_three_fast_games(client, database, game)
            game = start(client)
        else:
            final_win = win_game(client, database, game)
            assert final_win.status_code == 200

    completed = client.get('/api/v1/me/journey').json()

    assert completed['journey_status'] == 'completed'
    assert completed['can_start_new_journey'] is True

    restarted = start(client, difficulty=4)

    assert restarted['difficulty'] == 1
    assert restarted['journey_id'] != old_journey_id
    assert restarted['transition_reason'] == 'journey_restart'
    assert restarted['decision']['journey_requested_level_ignored'] is True

    with Session(database) as db:
        assert db.scalar(
            select(func.count()).select_from(Journey)
        ) == 2

        event_row = db.scalar(
            select(Event).where(
                Event.game_id == UUID(restarted['id']),
                Event.event_type == 'journey_restarted',
            )
        )

        assert event_row is not None
        assert event_row.payload_json['selected_level'] == 1


def test_resume_and_retry_preserve_journey_and_difficulty(client, database):
    register(client)

    request_id = str(uuid4())
    game = start(client, request_id=request_id, difficulty=4)

    assert game['difficulty'] == 1

    resumed = client.get('/api/v1/games/' + game['id']).json()

    assert resumed['difficulty'] == 1
    assert resumed['journey_id'] == game['journey_id']

    retry = start(client, request_id=request_id, difficulty=4)

    assert retry['id'] == game['id']
    assert retry['difficulty'] == 1

    conflict = client.post(
        '/api/v1/games',
        json={
            'request_id': request_id,
            'difficulty': 2,
        },
    )

    assert conflict.status_code == 409
    assert conflict.json()['error']['code'] == 'game_idempotency_conflict'

    next_request = client.post(
        '/api/v1/games',
        json={
            'request_id': str(uuid4()),
            'difficulty': 5,
        },
    )

    assert next_request.status_code == 409
    assert next_request.json()['error']['code'] == 'active_game_exists'


def test_reselected_level_five_win_completes_journey_without_another_level_five_game(
    client,
    database,
):
    register(client)

    first = start(client)
    win_three_fast_games(client, database, first)

    second = start(client)
    win_three_fast_games(client, database, second)

    third = start(client)
    assert third['difficulty'] == 3

    lose_twice_at_current_level(client, third)

    selected_five = start(client, difficulty=5)

    assert selected_five['difficulty'] == 5
    assert selected_five['journey_id'] == third['journey_id']

    completed = win_game(client, database, selected_five)

    assert completed.status_code == 200
    assert completed.json()['journey_status'] == 'completed'
    assert completed.json()['journey_completed'] is True
    assert completed.json()['can_start_new_journey'] is True

    with Session(database) as db:
        journey = db.get(Journey, UUID(third['journey_id']))

        level_five_games = db.scalar(
            select(func.count())
            .select_from(Game)
            .where(
                Game.journey_id == UUID(third['journey_id']),
                Game.difficulty == 5,
            )
        )

        assert journey.status == 'completed'
        assert journey.current_level == 5
        assert journey.can_select_level is False
        assert level_five_games == 1


def test_completed_level_five_game_rejects_later_guess_without_changing_journey(
    client,
    database,
):
    register(client)

    game = start(client)

    # Complete levels 1 through 4 with 3 fast wins each.
    for level in range(1, 5):
        assert game['difficulty'] == level

        win_three_fast_games(client, database, game)

        game = start(client)

    assert game['difficulty'] == 5

    final_game = game
    won = win_game(client, database, final_game)

    assert won.status_code == 200
    assert won.json()['journey_status'] == 'completed'

    journey_before = client.get('/api/v1/me/journey').json()

    with Session(database) as db:
        guess_count_before = db.scalar(
            select(func.count())
            .select_from(Guess)
            .where(Guess.game_id == UUID(final_game['id']))
        )

        events_before = db.scalar(
            select(func.count())
            .select_from(Event)
            .where(Event.game_id == UUID(final_game['id']))
        )

    rejected = guess(client, final_game['id'], 'alley')

    assert rejected.status_code == 409
    assert rejected.json()['error']['code'] == 'game_finished'

    assert client.get('/api/v1/me/journey').json() == journey_before

    with Session(database) as db:
        assert db.scalar(
            select(func.count())
            .select_from(Guess)
            .where(Guess.game_id == UUID(final_game['id']))
        ) == guess_count_before

        assert db.scalar(
            select(func.count())
            .select_from(Event)
            .where(Event.game_id == UUID(final_game['id']))
        ) == events_before

        journey = db.get(Journey, UUID(final_game['journey_id']))

        assert journey.status == 'completed'
        assert journey.current_level == 5
        assert journey.can_select_level is False


def test_missing_reselected_level_solution_rolls_back_journey_selection(
    client,
    database,
):
    register(client)

    first = start(client)
    win_three_fast_games(client, database, first)

    second = start(client)
    win_three_fast_games(client, database, second)

    third = start(client)
    assert third['difficulty'] == 3

    lose_twice_at_current_level(client, third)

    with Session(database) as db, db.begin():
        journey = db.get(Journey, UUID(third['journey_id']))

        assert journey.current_level == 2
        assert journey.can_select_level is True

        for solution in db.scalars(
            select(Solution).where(Solution.difficulty == 4)
        ):
            solution.enabled = False

        games_before = db.scalar(
            select(func.count())
            .select_from(Game)
            .where(Game.player_id == journey.player_id)
        )

        events_before = db.scalar(
            select(func.count())
            .select_from(Event)
            .where(Event.player_id == journey.player_id)
        )

    response = client.post(
        '/api/v1/games',
        json={
            'request_id': str(uuid4()),
            'difficulty': 4,
        },
    )

    assert response.status_code == 503
    assert response.json()['error']['code'] == 'dictionary_unavailable'
    assert 'Journey level 4' in response.json()['error']['message']

    with Session(database) as db:
        journey = db.get(Journey, UUID(third['journey_id']))

        assert journey.current_level == 2
        assert journey.can_select_level is True
        assert journey.transition_reason == 'two_consecutive_losses'

        assert db.scalar(
            select(func.count())
            .select_from(Game)
            .where(Game.player_id == journey.player_id)
        ) == games_before

        assert db.scalar(
            select(func.count())
            .select_from(Event)
            .where(Event.player_id == journey.player_id)
        ) == events_before


@pytest.mark.parametrize('difficulty', range(1, 6))
def test_hint_v1_at_every_journey_level_preserves_progression(
    client,
    database,
    difficulty,
):
    register(client)

    # Reach the requested level using the correct progression rule.
    game = start(client)

    for level in range(1, difficulty):
        assert game['difficulty'] == level

        win_three_fast_games(client, database, game)

        game = start(client)

    assert game['difficulty'] == difficulty

    journey_before = client.get('/api/v1/me/journey').json()

    path = f"/api/v1/games/{game['id']}/hints"
    request_id = str(uuid4())

    first_hint = client.post(
        path,
        json={
            'position': 2,
            'request_id': request_id,
        },
    )

    assert first_hint.status_code == 200, first_hint.text
    assert set(first_hint.json()) == {'position', 'letter'}
    assert first_hint.json()['position'] == 2

    with Session(database) as db:
        saved_game = db.get(Game, UUID(game['id']))
        solution = db.get(Solution, saved_game.solution_id)

        hint_rows = db.scalars(
            select(Hint).where(Hint.game_id == saved_game.id)
        ).all()

        assert len(hint_rows) == 1
        assert hint_rows[0].type == 'reveal_letter'
        assert hint_rows[0].cost == 0
        assert hint_rows[0].result_json == first_hint.json()
        assert first_hint.json()['letter'] == solution.word[2]

        hint_events = db.scalars(
            select(Event).where(
                Event.game_id == saved_game.id,
                Event.event_type == 'hint_used',
            )
        ).all()

        assert len(hint_events) == 1
        assert saved_game.difficulty == difficulty
        assert saved_game.status == 'active'

    second_hint = client.post(
        path,
        json={
            'position': 3,
            'request_id': str(uuid4()),
        },
    )

    assert second_hint.status_code == 409
    assert second_hint.json()['error']['code'] == 'hint_already_used'

    assert client.get('/api/v1/me/journey').json() == journey_before

    with Session(database) as db:
        assert db.scalar(
            select(func.count())
            .select_from(Hint)
            .where(Hint.game_id == UUID(game['id']))
        ) == 1

        assert db.scalar(
            select(func.count())
            .select_from(Event)
            .where(
                Event.game_id == UUID(game['id']),
                Event.event_type == 'hint_used',
            )
        ) == 1

    won = win_game(client, database, game)

    assert won.status_code == 200

    if difficulty == 5:
        assert won.json()['journey_status'] == 'completed'
        assert won.json()['current_level'] == 5
    else:
        # A single fast win, even with a hint, does not advance a level.
        assert won.json()['journey_status'] == 'active'
        assert won.json()['current_level'] == difficulty


def test_racing_abandon_and_final_guess_has_one_consistent_journey_transition(
    client,
    database,
):
    register(client)

    # Reach level 3 correctly: 3 fast wins at level 1,
    # followed by 3 fast wins at level 2.
    first = start(client)
    win_three_fast_games(client, database, first)

    second = start(client)
    win_three_fast_games(client, database, second)

    game = start(client)

    assert game['difficulty'] == 3

    with Session(database) as db:
        saved = db.get(Game, UUID(game['id']))
        answer = db.get(Solution, saved.solution_id).word

    assert answer not in {'alley', 'allee'}

    # Five wrong guesses followed by the correct guess means
    # the game is won in 6 guesses, not a fast win.
    for _ in range(5):
        response = guess(client, game['id'], 'alley')
        assert response.status_code == 200

    token = client.cookies.get(COOKIE)
    barrier = Barrier(2)

    def abandon_request(_):
        with TestClient(
            app,
            headers={'Origin': 'http://localhost:8000'},
        ) as concurrent_client:
            concurrent_client.cookies.set(COOKIE, token)
            barrier.wait(timeout=10)

            return concurrent_client.post(
                f"/api/v1/games/{game['id']}/abandon"
            )

    def final_guess_request(_):
        with TestClient(
            app,
            headers={'Origin': 'http://localhost:8000'},
        ) as concurrent_client:
            concurrent_client.cookies.set(COOKIE, token)
            barrier.wait(timeout=10)

            return guess(concurrent_client, game['id'], answer)

    with ThreadPoolExecutor(2) as pool:
        abandon_future = pool.submit(abandon_request, 0)
        guess_future = pool.submit(final_guess_request, 1)

        abandon_response = abandon_future.result(timeout=30)
        guess_response = guess_future.result(timeout=30)

    assert sorted([
        abandon_response.status_code,
        guess_response.status_code,
    ]) == [200, 409]

    with Session(database) as db:
        saved_game = db.get(Game, UUID(game['id']))
        journey = db.get(Journey, UUID(game['journey_id']))

        terminal_events = list(
            db.scalars(
                select(Event.event_type).where(
                    Event.game_id == saved_game.id,
                    Event.event_type.in_([
                        'game_abandoned',
                        'game_won',
                    ]),
                )
            )
        )

        advanced_events = db.scalar(
            select(func.count())
            .select_from(Event)
            .where(
                Event.game_id == saved_game.id,
                Event.event_type == 'journey_level_advanced',
            )
        )

        assert len(terminal_events) == 1

        if saved_game.status == 'won':
            # Six guesses means the win streak is reset.
            # Journey must stay at level 3.
            assert journey.status == 'active'
            assert journey.current_level == 3
            assert journey.can_select_level is False
            assert journey.transition_reason == 'win_maintain_level'

            assert terminal_events == ['game_won']
            assert advanced_events == 0

            assert abandon_response.status_code == 409
            assert guess_response.status_code == 200

        else:
            assert saved_game.status == 'abandoned'
            assert journey.status == 'active'
            assert journey.current_level == 3
            assert journey.can_select_level is True
            assert journey.transition_reason == 'abandon_reselection_available'

            assert terminal_events == ['game_abandoned']
            assert advanced_events == 0

            assert abandon_response.status_code == 200
            assert guess_response.status_code == 409
# ============================================================
# Game validation, hints and idempotency
# ============================================================

def test_game_validation_terminal_retry(client, database):
    register(client)

    key = str(uuid4())
    game = start(client, key)

    assert start(client, key)['id'] == game['id']

    assert client.post(
        '/api/v1/games',
        json={'request_id': str(uuid4())},
    ).status_code == 409

    for invalid in ['abc', 'abcdef', 'ápple', '12345', 'zzzzz']:
        assert guess(client, game['id'], invalid).status_code == 422

    retry = str(uuid4())

    assert guess(
        client,
        game['id'],
        'alley',
        retry,
    ).json()['remaining'] == 5

    assert guess(
        client,
        game['id'],
        'alley',
        retry,
    ).json()['remaining'] == 5

    assert guess(
        client,
        game['id'],
        'apple',
        retry,
    ).status_code == 409

    won = win_game(client, database, game).json()

    assert won['status'] == 'won'
    assert won['solution'] == 'civic'

    assert guess(client, game['id']).status_code == 409

    second = start(client)

    for _ in range(6):
        response = guess(client, second['id'], 'alley')
        assert response.status_code == 200

    assert response.json()['status'] == 'lost'
    assert guess(client, second['id']).status_code == 409

    with Session(database) as db:
        kinds = list(db.scalars(select(Event.event_type)))

        assert kinds.count('game_won') == 1
        assert kinds.count('game_lost') == 1
        assert kinds.count('next_game_started') == 1
        assert kinds.count('guess_submitted') == 8


def test_hint_reveal_idempotency_and_limits(client, database):
    register(client)

    game = start(client)
    request_id = str(uuid4())

    path = f"/api/v1/games/{game['id']}/hints"

    payload = {
        'position': 2,
        'request_id': request_id,
    }

    first = client.post(path, json=payload)

    assert first.status_code == 200
    assert first.json() == {
        'position': 2,
        'letter': 'v',
    }

    assert 'solution' not in first.json()
    assert client.post(path, json=payload).json() == first.json()

    assert client.post(
        path,
        json={
            'position': 3,
            'request_id': request_id,
        },
    ).status_code == 409

    assert client.post(
        path,
        json={
            'position': 1,
            'request_id': str(uuid4()),
        },
    ).json()['error']['code'] == 'hint_already_used'

    restored = client.get(
        f"/api/v1/games/{game['id']}"
    ).json()

    assert restored['hint_used'] is True
    assert restored['hint'] == first.json()

    with Session(database) as db, db.begin():
        saved_game = db.scalar(
            select(Game).where(Game.id == game['id'])
        )

        saved_game.decision_json = {
            'simulator_version': 'synthetic-v2.1',
        }

    # A second game lets the test verify source attribution independently.
    client.post(f"/api/v1/games/{game['id']}/abandon")

    synthetic_game = start(client)

    with Session(database) as db, db.begin():
        saved_game = db.scalar(
            select(Game).where(Game.id == synthetic_game['id'])
        )

        saved_game.decision_json = {
            'simulator_version': 'synthetic-v2.1',
        }

    assert client.post(
        f"/api/v1/games/{synthetic_game['id']}/hints",
        json={
            'position': 0,
            'request_id': str(uuid4()),
        },
    ).status_code == 200

    with Session(database) as db:
        hint_event = db.scalar(
            select(Event).where(
                Event.event_type == 'hint_used',
                Event.game_id == synthetic_game['id'],
            )
        )

        assert hint_event.source == 'synthetic'

        solution_word = db.scalar(
            select(Solution.word).where(
                Solution.id == db.scalar(
                    select(Game.solution_id).where(
                        Game.id == synthetic_game['id']
                    )
                )
            )
        )

    assert guess(
        client,
        synthetic_game['id'],
        solution_word,
    ).json()['status'] == 'won'

    assert client.post(
        f"/api/v1/games/{synthetic_game['id']}/hints",
        json={
            'position': 0,
            'request_id': str(uuid4()),
        },
    ).json()['error']['code'] == 'game_finished'

    with TestClient(
        app,
        headers={'Origin': 'http://localhost:8000'},
    ) as other:
        register(other, 'bob')

        assert other.post(
            path,
            json={
                'position': 0,
                'request_id': str(uuid4()),
            },
        ).status_code == 404


# ============================================================
# Concurrency
# ============================================================

def test_concurrent_guess_and_start(client, database):
    register(client)

    token = client.cookies.get(COOKIE)

    def new_game(_):
        with TestClient(
            app,
            headers={'Origin': 'http://localhost:8000'},
        ) as c:
            c.cookies.set(COOKIE, token)

            return c.post(
                '/api/v1/games',
                json={'request_id': str(uuid4())},
            )

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(new_game, range(2)))

    assert sorted(r.status_code for r in results) == [201, 409]

    game = next(
        r.json()
        for r in results
        if r.status_code == 201
    )

    for _ in range(5):
        assert guess(
            client,
            game['id'],
            'alley',
        ).status_code == 200

    def submit(_):
        with TestClient(
            app,
            headers={'Origin': 'http://localhost:8000'},
        ) as c:
            c.cookies.set(COOKIE, token)

            return guess(c, game['id'], 'alley')

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(submit, range(2)))

    assert sorted(r.status_code for r in results) == [200, 409]

    with Session(database) as db:
        assert db.scalar(
            select(func.count()).select_from(Guess)
        ) == 6

        assert db.scalar(
            select(func.count())
            .select_from(Event)
            .where(Event.event_type == 'game_lost')
        ) == 1


def test_concurrent_login_and_guess_retry(client, database):
    player = register(client)

    def sign_in(_):
        with TestClient(
            app,
            headers={'Origin': 'http://localhost:8000'},
        ) as c:
            response = c.post(
                '/api/v1/auth/login',
                json={
                    'username': 'alice',
                    'password': PASSWORD,
                },
            )

            return response.json()['player_id']

    with ThreadPoolExecutor(2) as pool:
        assert list(
            pool.map(sign_in, range(2))
        ) == [player['player_id']] * 2

    game = start(client)
    token = client.cookies.get(COOKIE)
    request_id = str(uuid4())

    def retry(_):
        with TestClient(
            app,
            headers={'Origin': 'http://localhost:8000'},
        ) as c:
            c.cookies.set(COOKIE, token)

            return guess(
                c,
                game['id'],
                'alley',
                request_id,
            )

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(retry, range(2)))

    assert [r.status_code for r in results] == [200, 200]

    with Session(database) as db:
        assert db.scalar(
            select(func.count()).select_from(Guess)
        ) == 1


# ============================================================
# Dictionary import
# ============================================================

def test_dictionary_import_idempotent(database, monkeypatch):
    from pathlib import Path
    import backend.import_data as importer

    # engine is imported locally inside import_dictionary().
    # Therefore patch backend.db.engine, not importer.engine.
    monkeypatch.setattr(db_module, 'engine', database)

    summary = importer.import_dictionary(
        Path('data/curated_words.csv'),
        'Test-only project dictionary',
    )

    assert summary['solutions'] == 50

    with Session(database) as db:
        from backend.models import AllowedGuess

        before = (
            db.scalar(
                select(func.count()).select_from(Solution)
            ),
            db.scalar(
                select(func.count()).select_from(AllowedGuess)
            ),
        )

    assert importer.import_dictionary(
        Path('data/curated_words.csv'),
        'Test-only project dictionary',
    ) == summary

    with Session(database) as db:
        from backend.models import AllowedGuess

        after = (
            db.scalar(
                select(func.count()).select_from(Solution)
            ),
            db.scalar(
                select(func.count()).select_from(AllowedGuess)
            ),
        )

    assert before == after


def test_migration_matches_orm(database):
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext
    from backend.models import Base

    with database.connect() as connection:
        differences = compare_metadata(
            MigrationContext.configure(connection),
            Base.metadata,
        )

    assert differences == []


def test_activate_dictionary_preserves_game(
    client,
    database,
    monkeypatch,
    tmp_path,
):
    import backend.import_data as importer
    from backend.models import Solution

    # Patch the actual engine reference used by import_dictionary().
    monkeypatch.setattr(db_module, 'engine', database)

    register(client)

    game = start(client)

    with Session(database) as db:
        original_solution_id = db.get(
            Game,
            UUID(game['id']),
        ).solution_id

    path = tmp_path / 'dictionary.csv'

    path.write_text(
        (
            'word,occurrence,day\n'
            'apple,5,1\n'
            'bread,4,2\n'
            'chair,3,3\n'
            'dance,2,4\n'
            'earth,1,5\n'
            'alley,0,\n'
        ),
        encoding='utf-8',
    )

    # Default import still refuses an unrequested change
    # and rolls back new words.
    with pytest.raises(ValueError, match='Dictionary changed'):
        importer.import_dictionary(
            path,
            'Test-only source',
        )

    for _ in range(2):
        importer.import_dictionary(
            path,
            'Test-only source activation',
            activate_source=True,
        )

        with Session(database) as db:
            assert db.scalar(
                select(func.count())
                .select_from(Solution)
                .where(Solution.enabled.is_(True))
            ) == 5

            apple = db.scalar(
                select(Solution).where(
                    Solution.word == 'apple'
                )
            )

            historical = db.scalar(select(Game))

            assert apple.difficulty == 1
            assert historical.difficulty == 1
            assert historical.solution_id == original_solution_id

            crane = db.scalar(
                select(Solution).where(
                    Solution.word == 'crane'
                )
            )

            assert crane.enabled is False

    restored = client.get(
        '/api/v1/games/' + game['id']
    ).json()

    def normalized_timestamp(value):
        if value is None:
            return None

        parsed = datetime.fromisoformat(value)

        assert parsed.tzinfo is not None
        assert parsed.utcoffset() is not None

        return parsed.astimezone(timezone.utc)

    for field in ('started_at', 'ended_at'):
        assert normalized_timestamp(
            restored[field]
        ) == normalized_timestamp(game[field])

    comparable_restored = {
        **restored,
        'started_at': game['started_at'],
        'ended_at': game['ended_at'],
    }

    assert comparable_restored == game

    # One win is not enough to progress from level 1 to level 2.
    assert win_game(
        client,
        database,
        game,
    ).json()['status'] == 'won'

    next_game = start(client)

    assert next_game['difficulty'] == 1


# ============================================================
# Transaction rollback
# ============================================================

def test_rollback(client, database, monkeypatch):
    register(client)

    game = start(client)

    import backend.main as main

    def broken(*args, **kwargs):
        raise RuntimeError('injected transaction failure')

    monkeypatch.setattr(main, 'event', broken)

    with pytest.raises(RuntimeError, match='injected'):
        guess(client, game['id'])

    with Session(database) as db:
        assert db.scalar(
            select(func.count()).select_from(Guess)
        ) == 0

        assert db.scalar(select(Game)).status == 'active'


# ============================================================
# Abandon and security
# ============================================================

def test_abandon_and_security(client):
    register(client)

    game = start(client, difficulty=2)

    assert game['difficulty'] == 1

    assert client.post(
        f"/api/v1/games/{game['id']}/abandon"
    ).json()['status'] == 'abandoned'

    assert client.post(
        f"/api/v1/games/{game['id']}/abandon"
    ).status_code == 200

    assert guess(client, game['id']).status_code == 409

    # Abandoning allows the player to reselect a level.
    next_game = start(client, difficulty=5)

    assert next_game['difficulty'] == 5

    assert client.get('/api/v1/health').json() == {
        'status': 'ok',
    }

    assert client.get('/').status_code == 200
    assert client.get('/static/app.js').status_code == 200

    assert client.get(
        '/api/v1/does-not-exist'
    ).json()['error']['code'] == 'http_error'

    assert client.post(
        '/api/v1/auth/logout',
        headers={'Origin': 'https://attacker.example'},
    ).status_code == 403

    client.headers.pop('Origin')

    assert client.post(
        '/api/v1/auth/logout'
    ).status_code == 403


# ============================================================
# Elapsed time and secret-free errors
# ============================================================

def test_elapsed_censoring_and_secret_free_errors(client, database):
    register(client)

    game = start(client)

    with Session(database) as db, db.begin():
        current = db.scalar(select(Game))
        current.started_at = utcnow() - timedelta(days=40)

    result = guess(client, game['id'], 'alley')

    assert result.status_code == 200
    assert result.json()['guesses'][0]['elapsed_ms'] == (
        get_settings().max_elapsed_ms
    )

    with Session(database) as db:
        submitted = db.scalar(
            select(Event).where(
                Event.event_type == 'guess_submitted'
            )
        )

        assert submitted.payload_json['elapsed_capped'] is True

    invalid = client.post(
        '/api/v1/auth/register',
        json={
            'username': 'x',
            'password': 'sensitive-value',
        },
    )

    assert invalid.status_code == 422
    assert 'sensitive-value' not in invalid.text


# ============================================================
# Rate limiting
# ============================================================

def test_rate_limit(client, monkeypatch):
    monkeypatch.setattr(
        get_settings(),
        'auth_rate_limit',
        2,
    )

    limiter.entries.clear()

    for _ in range(2):
        assert client.post(
            '/api/v1/auth/login',
            json={
                'username': 'nobody',
                'password': PASSWORD,
            },
        ).status_code == 401

    assert client.post(
        '/api/v1/auth/login',
        json={
            'username': 'nobody',
            'password': PASSWORD,
        },
    ).status_code == 429