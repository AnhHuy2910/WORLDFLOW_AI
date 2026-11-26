from datetime import timedelta
from uuid import UUID

import pyarrow.parquet as pq
from sqlalchemy.orm import Session

from backend.models import Event, utcnow
from pipelines.export_wordflow import export_wordflow
from test_api import register, start, win_game


def test_export_consent_and_as_of(client, database, tmp_path):
    register(client, research_consent=True)
    game = start(client)
    as_of = utcnow()
    assert win_game(client, database, game).json()['status'] == 'won'
    output = tmp_path / 'snapshot'
    metadata = export_wordflow(output, as_of, database)
    assert metadata['rows'] == 1
    rows = pq.read_table(output / 'games.parquet').to_pylist()
    assert rows[0]['status'] == 'active' and rows[0]['ended_at'] is None
    assert rows[0]['journey_id'] == game['journey_id']
    assert rows[0]['guess_count'] == 0
    assert not {'username','password_hash','solution_id','solution_word'}.intersection(rows[0])
    assert rows[0]['started_at'].tzinfo is not None
    assert client.post('/api/v1/me/consent',json={'research_consent':False}).status_code == 200
    assert export_wordflow(tmp_path / 'withdrawn',utcnow(),database)['rows'] == 0


def test_export_excludes_unconsented_and_synthetic(client, database, tmp_path):
    user = register(client)
    game = start(client)
    assert export_wordflow(tmp_path / 'declined',utcnow(),database)['rows'] == 0
    assert client.post('/api/v1/me/consent',json={'research_consent':True}).status_code == 200
    # Consent granted after the game is not retrospective permission.
    assert export_wordflow(tmp_path / 'late_consent',utcnow(),database)['rows'] == 0
    client.post(f"/api/v1/games/{game['id']}/abandon")
    new = start(client)
    with Session(database) as db, db.begin():
        db.add(Event(player_id=UUID(user['player_id']),game_id=UUID(new['id']),event_type='game_started',
                     source='synthetic',payload_json={'schema_version':1}))
    assert export_wordflow(tmp_path / 'mixed',utcnow()+timedelta(seconds=1),database)['rows'] == 0
