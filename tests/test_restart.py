"""Actual uvicorn process restart against the isolated migrated PostgreSQL schema."""
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url
from conftest import seed_dictionary

pytestmark = pytest.mark.postgres


def test_server_process_restart(database):
    seed_dictionary(database)
    with database.connect() as conn:
        schema = conn.scalar(text('SELECT current_schema()'))
    url = make_url(os.environ['TEST_DATABASE_URL']).update_query_dict({'options':f'-csearch_path={schema}'})
    env = {**os.environ, 'DATABASE_URL':url.render_as_string(hide_password=False)}
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0))
        port = sock.getsockname()[1]
    origin = f'http://127.0.0.1:{port}'
    env['ALLOWED_ORIGINS'] = '["' + origin + '"]'
    env['COOKIE_SECURE'] = 'false'
    env['POLICY'] = 'fixed'
    def launch():
        process = subprocess.Popen([sys.executable,'-m','uvicorn','backend.main:app','--host','127.0.0.1','--port',str(port)],
                                   cwd=Path(__file__).resolve().parents[1], env=env,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        try:
            with httpx.Client(base_url=origin, trust_env=False, timeout=1) as probe:
                for _ in range(100):
                    if process.poll() is not None:
                        pytest.fail('uvicorn exited during startup')
                    try:
                        if probe.get('/api/v1/health').status_code == 200:
                            return process
                    except httpx.TransportError:
                        pass
                    time.sleep(.1)
            pytest.fail('uvicorn startup timed out')
        except BaseException:
            process.terminate()
            process.wait(timeout=10)
            raise
    process = launch()
    try:
        with httpx.Client(base_url=origin, headers={'Origin':origin}, trust_env=False, timeout=5) as client:
            body = {'username':'restart_user','password':'restart-test-password-123'}
            response = client.post('/api/v1/auth/register', json=body)
            assert response.status_code == 201
            player_id = response.json()['player_id']
            game = client.post('/api/v1/games',json={'request_id':str(uuid4())}).json()
            assert client.post(f"/api/v1/games/{game['id']}/guesses", json={'request_id':str(uuid4()),'word':'alley'}).status_code == 200
            process.terminate()
            process.wait(timeout=10)
            process = launch()
            assert client.get('/api/v1/auth/me').json()['player_id'] == player_id
            assert client.get('/api/v1/me/history').json()['games'][0]['id'] == game['id']
            assert client.get('/api/v1/games/' + game['id']).json()['remaining'] == 5
            assert client.post('/api/v1/auth/logout').status_code == 204
            assert client.post('/api/v1/auth/login',json=body).json()['player_id'] == player_id
    finally:
        process.terminate()
        process.wait(timeout=10)
