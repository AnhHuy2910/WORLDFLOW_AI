from fastapi.testclient import TestClient
import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.main import app, COOKIE
from backend.models import AuthSession, Event, Game, Guess, Journey, Player
from backend.evidence_service import HmacSubjectReferenceProvider
from test_api import PASSWORD, register, start, guess

pytestmark = pytest.mark.postgres


def test_owner_export_and_password_confirmed_erasure(client, database, monkeypatch):
    import backend.privacy as privacy
    monkeypatch.setattr(
        privacy,
        "get_subject_reference_provider",
        lambda: HmacSubjectReferenceProvider(
            b"test-only-evidence-key".ljust(32, b"!"),
            "test-key-v1",
            "test-wordflow",
        ),
    )
    alice = register(client, research_consent=True)
    game = start(client)
    assert guess(client, game['id'], 'alley').status_code == 200
    token = client.cookies.get(COOKIE)
    with TestClient(app, headers={'Origin':'http://localhost:8000'}) as bob:
        other = register(bob, 'bob')
        other_game = start(bob)
        exported = client.get('/api/v1/me/data')
        assert exported.status_code == 200
        data = exported.json()
        assert data['player']['id'] == alice['player_id']
        assert len(data['journeys']) == 1
        assert len(data['games']) == 1 and data['games'][0]['id'] == game['id']
        assert data['games'][0]['journey_id'] == data['journeys'][0]['id']
        assert len(data['guesses']) == 1
        assert other['player_id'] not in exported.text and other_game['id'] not in exported.text
        assert all(secret not in exported.text for secret in ['password_hash','token_hash','solution_id','decision_json'])
        assert client.request('DELETE','/api/v1/me/account',json={'password':'wrong-password-123'}).status_code == 401
        assert client.get('/api/v1/auth/me').status_code == 200
        assert client.request('DELETE','/api/v1/me/account',json={'password':PASSWORD,'player_id':other['player_id']}).status_code == 422
        assert client.request('DELETE','/api/v1/me/account',json={'password':PASSWORD}).status_code == 204
        client.cookies.set(COOKIE, token)
        assert client.get('/api/v1/me/data').status_code == 401
        assert bob.get('/api/v1/me/data').json()['player']['id'] == other['player_id']
        assert bob.get('/api/v1/games/'+other_game['id']).status_code == 200
    with Session(database) as db:
        assert db.scalar(select(func.count()).select_from(Player)) == 1
        assert db.scalar(select(func.count()).select_from(Game)) == 1
        assert db.scalar(select(func.count()).select_from(Journey)) == 1
        assert db.scalar(select(func.count()).select_from(Guess)) == 0
        assert db.scalar(select(func.count()).select_from(Event)) == 2
        assert db.scalar(select(func.count()).select_from(AuthSession)) == 1
