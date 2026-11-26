from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.models import Event, Game, Guess, utcnow
from pipelines.audit_logs import audit_logs
from test_api import register, start, guess, win_game


def test_audit_accepts_valid_lifecycle_without_mutation(client, database):
    register(client)
    game = start(client)
    assert guess(client, game['id'], 'alley').status_code == 200
    report = audit_logs(database)
    assert report['status'] == 'PASS', report['violations']
    assert report['counts']['games'] == 1 and report['counts']['guesses'] == 1
    assert report['active_games_not_inferred_abandoned'] == 1
    assert report['consent_eligible_games'] == 0
    assert win_game(client, database, game).json()['status'] == 'won'
    report = audit_logs(database)
    assert report['status'] == 'PASS', report['violations']
    assert report['active_games_not_inferred_abandoned'] == 0
    with Session(database) as db:
        assert db.scalar(select(func.count()).select_from(Event)) == 6
        assert db.get(Game, UUID(game['id'])).status == 'won'


def test_audit_reports_corruption_without_repairing(client, database):
    user = register(client)
    game = start(client)
    assert win_game(client, database, game).status_code == 200
    with Session(database) as db, db.begin():
        db.get(Game, UUID(game['id'])).ended_at = None
        db.scalar(select(Guess)).feedback = ['gray'] * 5
        db.add(Event(player_id=UUID(user['player_id']), game_id=UUID(game['id']),
                     event_type='game_started', event_at=utcnow(), source='synthetic', payload_json={}))
    result = audit_logs(database)
    assert result['status'] == 'FAIL'
    assert result['violations']['invalid_game_times'] == 1
    assert result['violations']['invalid_feedback'] == 1
    assert result['violations']['invalid_start_events'] == 1
    assert result['violations']['invalid_event_schema'] == 1
    with Session(database) as db:
        assert db.get(Game, UUID(game['id'])).ended_at is None
        assert db.scalar(select(Guess)).feedback == ['gray'] * 5
