from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from threading import Barrier
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.config import get_settings
from backend.main import app, COOKIE, limiter
from backend.models import AuthSession, Event, Game, Guess, Hint, Journey, Player, Solution, utcnow

pytestmark = pytest.mark.postgres
PASSWORD = 'test-only-password-123'


def register(client, name='alice', **extra):
    response = client.post('/api/v1/auth/register', json={'username': name, 'password': PASSWORD, **extra})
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
    return client.post(f'/api/v1/games/{game_id}/guesses', json={'word':word, 'request_id':request_id or str(uuid4())})


def win_game(client, database, game):
    with Session(database) as db:
        saved = db.get(Game, UUID(game['id']))
        word = db.get(Solution, saved.solution_id).word
    return guess(client, game['id'], word)


def lose_game(client, game):
    result = None
    for _ in range(6):
        result = guess(client, game['id'], 'alley')
        assert result.status_code == 200, result.text
    assert result.json()['status'] == 'lost'
    return result


def test_auth_persistence_and_events(client, database):
    user = register(client, ' Alice ')
    assert user['username'] == 'alice'
    assert user['research_consent'] is False
    cookie = client.cookies.get(COOKIE)
    assert 'httponly' in {k.lower() for k in client.cookies.jar._cookies['testserver.local']['/'][COOKIE]._rest}
    game = start(client, difficulty=4)
    assert game['difficulty'] == 1
    assert game['decision']['journey_requested_level_ignored'] is True
    assert 'solution' not in game and 'solution_id' not in game
    assert guess(client, game['id'], 'ALLEY').status_code == 200
    assert client.get('/api/v1/games/' + game['id']).json()['remaining'] == 5
    assert client.post('/api/v1/auth/logout').status_code == 204
    client.cookies.set(COOKIE, cookie)
    assert client.get('/api/v1/auth/me').status_code == 401
    client.cookies.clear()
    response = client.post('/api/v1/auth/login', json={'username':'ALICE','password':PASSWORD})
    assert response.json()['player_id'] == user['player_id']
    assert client.get('/api/v1/me/history').json()['games'][0]['id'] == game['id']
    # New client/app lifecycle reconnects to the same PostgreSQL data.
    with TestClient(app, headers={'Origin':'http://localhost:8000'}) as second:
        assert second.post('/api/v1/auth/login', json={'username':'alice','password':PASSWORD}).status_code == 200
        restored = second.get('/api/v1/games/' + game['id']).json()
        assert restored['remaining'] == 5 and restored['difficulty'] == 1
        assert restored['journey_id'] == game['journey_id']
    with Session(database) as db:
        player = db.scalar(select(Player))
        assert player.password_hash.startswith('$argon2id$')
        assert db.scalar(select(AuthSession).where(AuthSession.token_hash == sha256(cookie.encode()).hexdigest())).revoked_at
        assert db.scalar(select(func.count()).select_from(Event).where(Event.event_type == 'game_started')) == 1
        assert db.scalar(select(func.count()).select_from(Event).where(Event.event_type == 'guess_submitted')) == 1
    assert 'password' not in str(response.json()) and 'token' not in str(response.json())


def test_credentials_expiry_consent(client, database):
    register(client)
    assert client.post('/api/v1/auth/register', json={'username':'ALICE','password':PASSWORD}).status_code == 409
    assert client.post('/api/v1/auth/login', json={'username':'alice','password':'wrong-password-123'}).status_code == 401
    assert client.post('/api/v1/auth/login', json={'username':'nobody','password':'wrong-password-123'}).json() == {'error':{'code':'invalid_credentials','message':'Invalid username or password'}}
    assert client.post('/api/v1/me/consent', json={'research_consent':True}).json()['research_consent']
    assert not client.post('/api/v1/me/consent', json={'research_consent':False}).json()['research_consent']
    with Session(database) as db, db.begin():
        session = db.scalar(select(AuthSession))
        session.expires_at = utcnow() - timedelta(seconds=1)
    assert client.get('/api/v1/auth/me').status_code == 401


def test_ownership_and_untrusted_fields(client):
    register(client)
    game = start(client)
    with TestClient(app, headers={'Origin':'http://localhost:8000'}) as other:
        register(other, 'bob')
        assert other.get('/api/v1/games/' + game['id']).status_code == 404
        assert guess(other, game['id']).status_code == 404
        assert other.post(f"/api/v1/games/{game['id']}/abandon").status_code == 404
        assert other.get('/api/v1/me/history').json()['games'] == []
        assert other.post('/api/v1/games', json={'request_id':str(uuid4()),'player_id':'forged'}).status_code == 422


def test_new_player_starts_level_one_and_old_history_is_not_backfilled(client, database):
    register(client)
    with Session(database) as db, db.begin():
        player = db.scalar(select(Player))
        solution = db.scalar(select(Solution).where(Solution.difficulty == 4))
        old_game = Game(
            player_id=player.id, solution_id=solution.id, difficulty=4,
            status='won', started_at=utcnow() - timedelta(days=2),
            ended_at=utcnow() - timedelta(days=2), policy_version='fixed-v1',
            feature_cutoff_at=utcnow() - timedelta(days=2), decision_json={},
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
        assert saved_old.difficulty == 4 and saved_old.journey_id is None
        new_game = db.get(Game, UUID(game['id']))
        assert new_game.difficulty == 1 and new_game.journey_id == UUID(game['journey_id'])
        journey = db.get(Journey, UUID(game['journey_id']))
        assert journey.status == 'active' and journey.current_level == 1


def test_wins_progress_level_one_through_five_and_complete_journey(client, database):
    register(client)
    game = start(client)
    journey_id = game['journey_id']
    for level in range(1, 6):
        assert game['difficulty'] == level
        result = win_game(client, database, game)
        assert result.status_code == 200, result.text
        result_body = result.json()
        if level < 5:
            assert result_body['journey_status'] == 'active'
            assert result_body['current_level'] == level + 1
            assert result_body['can_select_level'] is False
            game = start(client, difficulty=5)
            assert game['difficulty'] == level + 1
            assert game['journey_id'] == journey_id
            assert game['transition_reason'] == 'win_progression'
            assert game['decision']['journey_requested_level_ignored'] is (level + 1 != 5)
        else:
            assert result_body['journey_status'] == 'completed'
            assert result_body['journey_completed'] is True
            assert result_body['can_start_new_journey'] is True
            assert result_body['current_level'] == 5
    with Session(database) as db:
        journey = db.get(Journey, UUID(journey_id))
        assert journey.status == 'completed' and journey.current_level == 5
        assert journey.can_select_level is False and journey.completed_at is not None


@pytest.mark.parametrize('selected_level', range(1, 6))
def test_loss_at_level_three_allows_player_reselection(client, database, selected_level):
    register(client)
    level_one = start(client)
    win_game(client, database, level_one)
    level_two = start(client)
    win_game(client, database, level_two)
    level_three = start(client)
    assert level_three['difficulty'] == 3
    lost = lose_game(client, level_three).json()
    assert lost['can_select_level'] is True
    assert lost['current_level'] == 3

    selected = start(client, difficulty=selected_level)
    assert selected['difficulty'] == selected_level
    assert selected['journey_id'] == level_three['journey_id']
    assert selected['transition_reason'] == 'player_reselection'
    assert selected['can_select_level'] is False
    with Session(database) as db:
        journey_event = db.scalar(select(Event).where(
            Event.game_id == UUID(selected['id']),
            Event.event_type == 'journey_level_reselected',
        ))
        assert journey_event.payload_json['previous_level'] == 3
        assert journey_event.payload_json['selected_level'] == selected_level


def test_reselected_level_one_win_advances_to_level_two(client, database):
    register(client)
    for _ in range(2):
        game = start(client)
        win_game(client, database, game)
    failed = start(client)
    lose_game(client, failed)
    chosen = start(client, difficulty=1)
    assert chosen['difficulty'] == 1
    win_game(client, database, chosen)
    next_game = start(client)
    assert next_game['difficulty'] == 2
    assert next_game['transition_reason'] == 'win_progression'


@pytest.mark.parametrize('difficulty', [0, 6])
def test_level_selection_outside_one_to_five_is_rejected(client, difficulty):
    register(client)
    response = client.post('/api/v1/games', json={
        'request_id': str(uuid4()), 'difficulty': difficulty,
    })
    assert response.status_code == 422


def test_player_cannot_override_win_progression(client, database):
    register(client)
    first = start(client)
    win_game(client, database, first)
    next_game = start(client, difficulty=5)
    assert next_game['difficulty'] == 2
    assert next_game['decision']['journey_requested_level_accepted'] is False
    assert next_game['decision']['journey_requested_level_ignored'] is True


def test_abandon_allows_reselection_and_records_event(client, database):
    register(client)
    first = start(client)
    win_game(client, database, first)
    second = start(client)
    win_game(client, database, second)
    third = start(client)
    abandoned = client.post(f"/api/v1/games/{third['id']}/abandon")
    assert abandoned.status_code == 200
    assert abandoned.json()['can_select_level'] is True
    selected = start(client, difficulty=4)
    assert selected['difficulty'] == 4
    assert selected['transition_reason'] == 'player_reselection'
    with Session(database) as db:
        record = db.scalar(select(Event).where(
            Event.game_id == UUID(selected['id']),
            Event.event_type == 'journey_level_reselected',
        ))
        assert record.payload_json['previous_level'] == 3
        assert record.payload_json['selected_level'] == 4
        assert record.payload_json['available_after'] == 'abandon_reselection_available'


def test_completed_journey_restart_creates_new_level_one_journey(client, database):
    register(client)
    old_journey_id = None
    for level in range(1, 6):
        game = start(client)
        old_journey_id = game['journey_id']
        assert game['difficulty'] == level
        win_game(client, database, game)
    completed = client.get('/api/v1/me/journey').json()
    assert completed['journey_status'] == 'completed'
    assert completed['can_start_new_journey'] is True
    restarted = start(client, difficulty=4)
    assert restarted['difficulty'] == 1
    assert restarted['journey_id'] != old_journey_id
    assert restarted['transition_reason'] == 'journey_restart'
    assert restarted['decision']['journey_requested_level_ignored'] is True
    with Session(database) as db:
        assert db.scalar(select(func.count()).select_from(Journey)) == 2
        event_row = db.scalar(select(Event).where(
            Event.game_id == UUID(restarted['id']), Event.event_type == 'journey_restarted'))
        assert event_row.payload_json['selected_level'] == 1


def test_resume_and_retry_preserve_journey_and_difficulty(client, database):
    register(client)
    request_id = str(uuid4())
    game = start(client, request_id=request_id, difficulty=4)
    assert game['difficulty'] == 1
    resumed = client.get('/api/v1/games/' + game['id']).json()
    assert resumed['difficulty'] == 1 and resumed['journey_id'] == game['journey_id']
    retry = start(client, request_id=request_id, difficulty=4)
    assert retry['id'] == game['id'] and retry['difficulty'] == 1
    conflict = client.post('/api/v1/games', json={
        'request_id': request_id, 'difficulty': 2,
    })
    assert conflict.status_code == 409
    assert conflict.json()['error']['code'] == 'game_idempotency_conflict'
    next_request = client.post('/api/v1/games', json={
        'request_id': str(uuid4()), 'difficulty': 5,
    })
    assert next_request.status_code == 409
    assert next_request.json()['error']['code'] == 'active_game_exists'


def test_reselected_level_five_win_completes_journey_without_another_level_five_game(client, database):
    register(client)
    first = start(client)
    win_game(client, database, first)
    second = start(client)
    win_game(client, database, second)
    third = start(client)
    lose_game(client, third)

    selected_five = start(client, difficulty=5)
    assert selected_five['difficulty'] == 5
    assert selected_five['journey_id'] == third['journey_id']
    completed = win_game(client, database, selected_five)
    assert completed.status_code == 200, completed.text
    assert completed.json()['journey_status'] == 'completed'
    assert completed.json()['journey_completed'] is True
    assert completed.json()['can_start_new_journey'] is True

    with Session(database) as db:
        journey = db.get(Journey, UUID(third['journey_id']))
        level_five_games = db.scalar(select(func.count()).select_from(Game).where(
            Game.journey_id == UUID(third['journey_id']), Game.difficulty == 5,
        ))
        assert journey.status == 'completed'
        assert journey.current_level == 5 and journey.can_select_level is False
        assert level_five_games == 1


def test_completed_level_five_game_rejects_later_guess_without_changing_journey(client, database):
    register(client)
    for _ in range(4):
        game = start(client)
        win_game(client, database, game)
    final_game = start(client)
    assert final_game['difficulty'] == 5
    won = win_game(client, database, final_game)
    assert won.status_code == 200
    journey_before = client.get('/api/v1/me/journey').json()
    with Session(database) as db:
        guess_count_before = db.scalar(select(func.count()).select_from(Guess).where(
            Guess.game_id == UUID(final_game['id']),
        ))
        events_before = db.scalar(select(func.count()).select_from(Event).where(
            Event.game_id == UUID(final_game['id']),
        ))

    rejected = guess(client, final_game['id'], 'alley')
    assert rejected.status_code == 409
    assert rejected.json()['error']['code'] == 'game_finished'
    assert client.get('/api/v1/me/journey').json() == journey_before
    with Session(database) as db:
        assert db.scalar(select(func.count()).select_from(Guess).where(
            Guess.game_id == UUID(final_game['id']),
        )) == guess_count_before
        assert db.scalar(select(func.count()).select_from(Event).where(
            Event.game_id == UUID(final_game['id']),
        )) == events_before
        journey = db.get(Journey, UUID(final_game['journey_id']))
        assert journey.status == 'completed' and journey.current_level == 5
        assert journey.can_select_level is False


def test_missing_reselected_level_solution_rolls_back_journey_selection(client, database):
    register(client)
    first = start(client)
    win_game(client, database, first)
    second = start(client)
    win_game(client, database, second)
    third = start(client)
    lose_game(client, third)

    with Session(database) as db, db.begin():
        journey = db.get(Journey, UUID(third['journey_id']))
        assert journey.current_level == 3 and journey.can_select_level is True
        for solution in db.scalars(select(Solution).where(Solution.difficulty == 4)):
            solution.enabled = False
        games_before = db.scalar(select(func.count()).select_from(Game).where(
            Game.player_id == journey.player_id,
        ))
        events_before = db.scalar(select(func.count()).select_from(Event).where(
            Event.player_id == journey.player_id,
        ))

    response = client.post('/api/v1/games', json={
        'request_id': str(uuid4()), 'difficulty': 4,
    })
    assert response.status_code == 503
    assert response.json()['error']['code'] == 'dictionary_unavailable'
    assert 'Journey level 4' in response.json()['error']['message']
    with Session(database) as db:
        journey = db.get(Journey, UUID(third['journey_id']))
        assert journey.current_level == 3
        assert journey.can_select_level is True
        assert journey.transition_reason == 'loss_reselection_available'
        assert db.scalar(select(func.count()).select_from(Game).where(
            Game.player_id == journey.player_id,
        )) == games_before
        assert db.scalar(select(func.count()).select_from(Event).where(
            Event.player_id == journey.player_id,
        )) == events_before


@pytest.mark.parametrize('difficulty', range(1, 6))
def test_hint_v1_at_every_journey_level_preserves_progression(client, database, difficulty):
    register(client)
    if difficulty == 1:
        game = start(client)
    else:
        first = start(client)
        win_game(client, database, first)
        if difficulty == 2:
            game = start(client)
        else:
            second = start(client)
            win_game(client, database, second)
            third = start(client)
            lose_game(client, third)
            game = start(client, difficulty=difficulty)

    assert game['difficulty'] == difficulty
    journey_before = client.get('/api/v1/me/journey').json()
    path = f"/api/v1/games/{game['id']}/hints"
    request_id = str(uuid4())
    first_hint = client.post(path, json={'position': 2, 'request_id': request_id})
    assert first_hint.status_code == 200, first_hint.text
    assert set(first_hint.json()) == {'position', 'letter'}
    assert first_hint.json()['position'] == 2
    with Session(database) as db:
        saved_game = db.get(Game, UUID(game['id']))
        solution = db.get(Solution, saved_game.solution_id)
        hint_rows = db.scalars(select(Hint).where(Hint.game_id == saved_game.id)).all()
        assert len(hint_rows) == 1
        assert hint_rows[0].type == 'reveal_letter'
        assert hint_rows[0].cost == 0
        assert hint_rows[0].result_json == first_hint.json()
        assert first_hint.json()['letter'] == solution.word[2]
        hint_events = db.scalars(select(Event).where(
            Event.game_id == saved_game.id, Event.event_type == 'hint_used',
        )).all()
        assert len(hint_events) == 1
        assert saved_game.difficulty == difficulty and saved_game.status == 'active'

    second_hint = client.post(path, json={'position': 3, 'request_id': str(uuid4())})
    assert second_hint.status_code == 409
    assert second_hint.json()['error']['code'] == 'hint_already_used'
    assert client.get('/api/v1/me/journey').json() == journey_before
    with Session(database) as db:
        assert db.scalar(select(func.count()).select_from(Hint).where(
            Hint.game_id == UUID(game['id']),
        )) == 1
        assert db.scalar(select(func.count()).select_from(Event).where(
            Event.game_id == UUID(game['id']), Event.event_type == 'hint_used',
        )) == 1

    won = win_game(client, database, game)
    assert won.status_code == 200
    if difficulty == 5:
        assert won.json()['journey_status'] == 'completed'
        assert won.json()['current_level'] == 5
    else:
        assert won.json()['journey_status'] == 'active'
        assert won.json()['current_level'] == difficulty + 1


def test_racing_abandon_and_final_guess_has_one_consistent_journey_transition(client, database):
    register(client)
    for _ in range(2):
        previous = start(client)
        win_game(client, database, previous)
    game = start(client)
    assert game['difficulty'] == 3
    with Session(database) as db:
        saved = db.get(Game, UUID(game['id']))
        answer = db.get(Solution, saved.solution_id).word
    assert answer not in {'alley', 'allee'}
    for _ in range(5):
        response = guess(client, game['id'], 'alley')
        assert response.status_code == 200

    token = client.cookies.get(COOKIE)
    barrier = Barrier(2)

    def abandon_request(_):
        with TestClient(app, headers={'Origin': 'http://localhost:8000'}) as concurrent_client:
            concurrent_client.cookies.set(COOKIE, token)
            barrier.wait(timeout=10)
            return concurrent_client.post(f"/api/v1/games/{game['id']}/abandon")

    def final_guess_request(_):
        with TestClient(app, headers={'Origin': 'http://localhost:8000'}) as concurrent_client:
            concurrent_client.cookies.set(COOKIE, token)
            barrier.wait(timeout=10)
            return guess(concurrent_client, game['id'], answer)

    with ThreadPoolExecutor(2) as pool:
        abandon_future = pool.submit(abandon_request, 0)
        guess_future = pool.submit(final_guess_request, 1)
        abandon_response = abandon_future.result(timeout=30)
        guess_response = guess_future.result(timeout=30)

    assert sorted([abandon_response.status_code, guess_response.status_code]) == [200, 409]
    with Session(database) as db:
        saved_game = db.get(Game, UUID(game['id']))
        journey = db.get(Journey, UUID(game['journey_id']))
        terminal_events = list(db.scalars(select(Event.event_type).where(
            Event.game_id == saved_game.id,
            Event.event_type.in_(['game_abandoned', 'game_won']),
        )))
        advanced_events = db.scalar(select(func.count()).select_from(Event).where(
            Event.game_id == saved_game.id,
            Event.event_type == 'journey_level_advanced',
        ))
        assert len(terminal_events) == 1
        if saved_game.status == 'won':
            assert journey.status == 'active' and journey.current_level == 4
            assert journey.can_select_level is False
            assert journey.transition_reason == 'win_progression'
            assert terminal_events == ['game_won']
            assert advanced_events == 1
            assert abandon_response.status_code == 409
            assert guess_response.status_code == 200
        else:
            assert saved_game.status == 'abandoned'
            assert journey.status == 'active' and journey.current_level == 3
            assert journey.can_select_level is True
            assert journey.transition_reason == 'abandon_reselection_available'
            assert terminal_events == ['game_abandoned']
            assert advanced_events == 0
            assert abandon_response.status_code == 200
            assert guess_response.status_code == 409


def test_game_validation_terminal_retry(client, database):
    register(client)
    key = str(uuid4())
    game = start(client, key)
    assert start(client, key)['id'] == game['id']
    assert client.post('/api/v1/games', json={'request_id':str(uuid4())}).status_code == 409
    for invalid in ['abc','abcdef','ápple','12345','zzzzz']:
        assert guess(client, game['id'], invalid).status_code == 422
    retry = str(uuid4())
    assert guess(client, game['id'], 'alley', retry).json()['remaining'] == 5
    assert guess(client, game['id'], 'alley', retry).json()['remaining'] == 5
    assert guess(client, game['id'], 'apple', retry).status_code == 409
    won = win_game(client, database, game).json()
    assert won['status'] == 'won' and won['solution'] == 'civic'
    assert guess(client, game['id']).status_code == 409
    second = start(client)
    for _ in range(6):
        response = guess(client, second['id'], 'alley')
        assert response.status_code == 200
    assert response.json()['status'] == 'lost'
    assert guess(client, second['id']).status_code == 409
    with Session(database) as db:
        kinds = list(db.scalars(select(Event.event_type)))
        assert kinds.count('game_won') == 1 and kinds.count('game_lost') == 1
        assert kinds.count('next_game_started') == 1
        assert kinds.count('guess_submitted') == 8


def test_hint_reveal_idempotency_and_limits(client, database):
    register(client)
    game = start(client)
    request_id = str(uuid4())
    path = f"/api/v1/games/{game['id']}/hints"
    payload = {'position': 2, 'request_id': request_id}

    first = client.post(path, json=payload)
    assert first.status_code == 200
    assert first.json() == {'position': 2, 'letter': 'v'}
    assert 'solution' not in first.json()
    assert client.post(path, json=payload).json() == first.json()
    assert client.post(path, json={'position': 3, 'request_id': request_id}).status_code == 409
    assert client.post(path, json={'position': 1, 'request_id': str(uuid4())}).json()['error']['code'] == 'hint_already_used'
    restored = client.get(f"/api/v1/games/{game['id']}").json()
    assert restored['hint_used'] is True and restored['hint'] == first.json()

    with Session(database) as db, db.begin():
        saved_game = db.scalar(select(Game).where(Game.id == game['id']))
        saved_game.decision_json = {'simulator_version': 'synthetic-v2.1'}
    # A second game lets the test verify source attribution independently.
    client.post(f"/api/v1/games/{game['id']}/abandon")
    synthetic_game = start(client)
    with Session(database) as db, db.begin():
        saved_game = db.scalar(select(Game).where(Game.id == synthetic_game['id']))
        saved_game.decision_json = {'simulator_version': 'synthetic-v2.1'}
    assert client.post(f"/api/v1/games/{synthetic_game['id']}/hints", json={
        'position': 0, 'request_id': str(uuid4())
    }).status_code == 200
    with Session(database) as db:
        hint_event = db.scalar(select(Event).where(
            Event.event_type == 'hint_used', Event.game_id == synthetic_game['id']))
        assert hint_event.source == 'synthetic'
        solution_word = db.scalar(select(Solution.word).where(Solution.id == db.scalar(
            select(Game.solution_id).where(Game.id == synthetic_game['id']))))
    assert guess(client, synthetic_game['id'], solution_word).json()['status'] == 'won'
    assert client.post(f"/api/v1/games/{synthetic_game['id']}/hints", json={
        'position': 0, 'request_id': str(uuid4())
    }).json()['error']['code'] == 'game_finished'

    with TestClient(app, headers={'Origin':'http://localhost:8000'}) as other:
        register(other, 'bob')
        assert other.post(path, json={'position': 0, 'request_id': str(uuid4())}).status_code == 404


def test_concurrent_guess_and_start(client, database):
    register(client)
    token = client.cookies.get(COOKIE)
    def new_game(_):
        with TestClient(app, headers={'Origin':'http://localhost:8000'}) as c:
            c.cookies.set(COOKIE, token)
            return c.post('/api/v1/games', json={'request_id':str(uuid4())})
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(new_game, range(2)))
    assert sorted(r.status_code for r in results) == [201,409]
    game = next(r.json() for r in results if r.status_code == 201)
    for _ in range(5):
        assert guess(client, game['id'], 'alley').status_code == 200
    def submit(_):
        with TestClient(app, headers={'Origin':'http://localhost:8000'}) as c:
            c.cookies.set(COOKIE, token)
            return guess(c, game['id'], 'alley')
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(submit, range(2)))
    assert sorted(r.status_code for r in results) == [200,409]
    with Session(database) as db:
        assert db.scalar(select(func.count()).select_from(Guess)) == 6
        assert db.scalar(select(func.count()).select_from(Event).where(Event.event_type == 'game_lost')) == 1


def test_concurrent_login_and_guess_retry(client, database):
    player = register(client)
    def sign_in(_):
        with TestClient(app, headers={'Origin':'http://localhost:8000'}) as c:
            response = c.post('/api/v1/auth/login', json={'username':'alice','password':PASSWORD})
            return response.json()['player_id']
    with ThreadPoolExecutor(2) as pool:
        assert list(pool.map(sign_in, range(2))) == [player['player_id']] * 2
    game = start(client)
    token = client.cookies.get(COOKIE)
    request_id = str(uuid4())
    def retry(_):
        with TestClient(app, headers={'Origin':'http://localhost:8000'}) as c:
            c.cookies.set(COOKIE, token)
            return guess(c, game['id'], 'alley', request_id)
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(retry, range(2)))
    assert [r.status_code for r in results] == [200,200]
    with Session(database) as db:
        assert db.scalar(select(func.count()).select_from(Guess)) == 1


def test_dictionary_import_idempotent(database, monkeypatch):
    from pathlib import Path
    import backend.import_data as importer
    monkeypatch.setattr(importer, 'engine', database)
    summary = importer.import_dictionary(Path('data/curated_words.csv'), 'Test-only project dictionary')
    assert summary['solutions'] == 50
    with Session(database) as db:
        from backend.models import Solution, AllowedGuess
        before = (db.scalar(select(func.count()).select_from(Solution)),
                  db.scalar(select(func.count()).select_from(AllowedGuess)))
    assert importer.import_dictionary(Path('data/curated_words.csv'), 'Test-only project dictionary') == summary
    with Session(database) as db:
        assert before == (db.scalar(select(func.count()).select_from(Solution)),
                          db.scalar(select(func.count()).select_from(AllowedGuess)))


def test_migration_matches_orm(database):
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext
    from backend.models import Base
    with database.connect() as connection:
        assert compare_metadata(MigrationContext.configure(connection), Base.metadata) == []


def test_activate_dictionary_preserves_game(client, database, monkeypatch, tmp_path):
    import backend.import_data as importer
    from backend.models import Solution
    monkeypatch.setattr(importer, 'engine', database)
    register(client)
    game = start(client)
    with Session(database) as db:
        original_solution_id = db.get(Game, UUID(game['id'])).solution_id
    path = tmp_path / 'dictionary.csv'
    path.write_text('word,occurrence,day\napple,5,1\nbread,4,2\nchair,3,3\ndance,2,4\nearth,1,5\nalley,0,\n', encoding='utf-8')
    # Default import still refuses an unrequested change and rolls back new words.
    with pytest.raises(ValueError, match='Dictionary changed'):
        importer.import_dictionary(path, 'Test-only source')
    for _ in range(2):
        importer.import_dictionary(path, 'Test-only source activation', activate_source=True)
        with Session(database) as db:
            assert db.scalar(select(func.count()).select_from(Solution).where(Solution.enabled.is_(True))) == 5
            apple = db.scalar(select(Solution).where(Solution.word == 'apple'))
            historical = db.scalar(select(Game))
            assert apple.difficulty == 1 and historical.difficulty == 1
            assert historical.solution_id == original_solution_id
            assert db.scalar(select(Solution).where(Solution.word == 'crane')).enabled is False
    restored = client.get('/api/v1/games/' + game['id']).json()
    def normalized_timestamp(value):
        if value is None:
            return None
        parsed = datetime.fromisoformat(value)
        assert parsed.tzinfo is not None and parsed.utcoffset() is not None
        return parsed.astimezone(timezone.utc)

    for field in ('started_at', 'ended_at'):
        assert normalized_timestamp(restored[field]) == normalized_timestamp(game[field])
    comparable_restored = {
        **restored,
        'started_at': game['started_at'],
        'ended_at': game['ended_at'],
    }
    assert comparable_restored == game
    assert win_game(client, database, game).json()['status'] == 'won'
    assert start(client)['difficulty'] == 2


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
        assert db.scalar(select(func.count()).select_from(Guess)) == 0
        assert db.scalar(select(Game)).status == 'active'


def test_abandon_and_security(client):
    register(client)
    game = start(client, difficulty=2)
    assert client.post(f"/api/v1/games/{game['id']}/abandon").json()['status'] == 'abandoned'
    assert client.post(f"/api/v1/games/{game['id']}/abandon").status_code == 200
    assert guess(client, game['id']).status_code == 409
    next_game = start(client, difficulty=5)
    assert next_game['difficulty'] == 5
    assert client.get('/api/v1/health').json() == {'status':'ok'}
    assert client.get('/').status_code == 200
    assert client.get('/static/app.js').status_code == 200
    assert client.get('/api/v1/does-not-exist').json()['error']['code'] == 'http_error'
    assert client.post('/api/v1/auth/logout', headers={'Origin':'https://attacker.example'}).status_code == 403
    client.headers.pop('Origin')
    assert client.post('/api/v1/auth/logout').status_code == 403


def test_elapsed_censoring_and_secret_free_errors(client, database):
    register(client)
    game = start(client)
    with Session(database) as db, db.begin():
        current = db.scalar(select(Game))
        current.started_at = utcnow() - timedelta(days=40)
    result = guess(client, game['id'], 'alley')
    assert result.status_code == 200
    assert result.json()['guesses'][0]['elapsed_ms'] == get_settings().max_elapsed_ms
    with Session(database) as db:
        submitted = db.scalar(select(Event).where(Event.event_type == 'guess_submitted'))
        assert submitted.payload_json['elapsed_capped'] is True
    invalid = client.post('/api/v1/auth/register', json={'username':'x','password':'sensitive-value'})
    assert invalid.status_code == 422
    assert 'sensitive-value' not in invalid.text


def test_rate_limit(client, monkeypatch):
    monkeypatch.setattr(get_settings(), 'auth_rate_limit', 2)
    limiter.entries.clear()
    for _ in range(2):
        assert client.post('/api/v1/auth/login',json={'username':'nobody','password':PASSWORD}).status_code == 401
    assert client.post('/api/v1/auth/login',json={'username':'nobody','password':PASSWORD}).status_code == 429
