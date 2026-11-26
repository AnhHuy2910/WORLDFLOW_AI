"""T08: read-only PostgreSQL operational-log audit; no raw player data in output."""
import json
from time import perf_counter

from sqlalchemy import Engine, and_, func, select, text

from backend.db import engine as application_engine
from backend.config import get_settings
from backend.models import Base, Game, Guess, Solution
from backend.rules import feedback


CHECKS = {
    'duplicate_usernames': 'SELECT COUNT(*) FROM (SELECT lower(username) FROM players GROUP BY lower(username) HAVING COUNT(*)>1) x',
    'duplicate_active_games': "SELECT COUNT(*) FROM (SELECT player_id FROM games WHERE status='active' GROUP BY player_id HAVING COUNT(*)>1) x",
    'duplicate_guess_indices': 'SELECT COUNT(*) FROM (SELECT game_id,guess_index FROM guesses GROUP BY game_id,guess_index HAVING COUNT(*)>1) x',
    'duplicate_guess_requests': 'SELECT COUNT(*) FROM (SELECT game_id,request_id FROM guesses GROUP BY game_id,request_id HAVING COUNT(*)>1) x',
    'invalid_game_times': "SELECT COUNT(*) FROM games WHERE (status='active' AND ended_at IS NOT NULL) OR (status<>'active' AND ended_at IS NULL) OR ended_at<started_at OR feature_cutoff_at>=started_at",
    'invalid_guess_times': 'SELECT COUNT(*) FROM guesses q JOIN games g ON g.id=q.game_id WHERE q.created_at<g.started_at OR q.created_at>g.ended_at OR q.elapsed_ms<0',
    'out_of_order_guesses': 'SELECT COUNT(*) FROM (SELECT created_at,lag(created_at) OVER(PARTITION BY game_id ORDER BY guess_index) previous FROM guesses) x WHERE created_at<previous',
    'noncontiguous_guesses': 'SELECT COUNT(*) FROM (SELECT game_id,count(*) n,max(guess_index) hi,min(guess_index) lo FROM guesses GROUP BY game_id) x WHERE lo<>1 OR hi<>n OR n>6',
    'invalid_dictionary_words': "SELECT COUNT(*) FROM (SELECT word FROM allowed_guesses WHERE word !~ '^[a-z]{5}$' UNION ALL SELECT word FROM solutions WHERE word !~ '^[a-z]{5}$') x",
    'solutions_not_allowed': 'SELECT COUNT(*) FROM solutions s LEFT JOIN allowed_guesses a ON a.word=s.word WHERE a.word IS NULL',
    'guesses_not_allowed': 'SELECT COUNT(*) FROM guesses q LEFT JOIN allowed_guesses a ON a.word=q.guess_word WHERE a.word IS NULL',
    'invalid_outcomes': """SELECT COUNT(*) FROM games g JOIN solutions s ON s.id=g.solution_id
        LEFT JOIN (SELECT game_id,count(*) n,max(guess_index) last_index FROM guesses GROUP BY game_id) n ON n.game_id=g.id
        LEFT JOIN guesses last ON last.game_id=g.id AND last.guess_index=n.last_index
        WHERE (g.status='won' AND (last.guess_word IS DISTINCT FROM s.word))
           OR (g.status='lost' AND (coalesce(n.n,0)<>6 OR last.guess_word=s.word))
           OR (g.status='active' AND (coalesce(n.n,0)>=6 OR last.guess_word=s.word))""",
    'invalid_event_sources': "SELECT COUNT(*) FROM events WHERE source NOT IN ('real','synthetic')",
    'invalid_event_schema': "SELECT COUNT(*) FROM events WHERE (payload_json->>'schema_version') IS DISTINCT FROM '1'",
    'event_owner_mismatch': 'SELECT COUNT(*) FROM events e JOIN games g ON g.id=e.game_id WHERE e.player_id<>g.player_id',
    'invalid_event_types': "SELECT COUNT(*) FROM events WHERE event_type NOT IN ('game_started','guess_submitted','game_won','game_lost','game_abandoned','hint_used','next_game_started','journey_started','journey_level_reselected','journey_restarted','journey_level_advanced','journey_completed')",
    'event_before_game': "SELECT COUNT(*) FROM events e JOIN games g ON g.id=e.game_id WHERE e.event_at<g.started_at",
    'invalid_start_events': "SELECT COUNT(*) FROM games g WHERE (SELECT count(*) FROM events e WHERE e.game_id=g.id AND e.event_type='game_started')<>1",
    'invalid_terminal_events': """SELECT COUNT(*) FROM games g WHERE
       (SELECT count(*) FROM events e WHERE e.game_id=g.id AND e.event_type IN ('game_won','game_lost','game_abandoned'))<>
        CASE WHEN g.status='active' THEN 0 ELSE 1 END OR
       (g.status<>'active' AND (SELECT count(*) FROM events e WHERE e.game_id=g.id AND e.event_type='game_'||g.status)<>1)""",
    'duplicate_next_events': "SELECT COUNT(*) FROM (SELECT game_id FROM events WHERE event_type='next_game_started' GROUP BY game_id HAVING COUNT(*)>1) x",
    'invalid_guess_events': """SELECT COUNT(*) FROM guesses q WHERE
       (SELECT count(*) FROM events e WHERE e.game_id=q.game_id AND e.event_type='guess_submitted' AND e.payload_json->>'guess_id'=q.id::text)<>1""",
    'orphan_guess_events': """SELECT COUNT(*) FROM events e LEFT JOIN guesses q
       ON q.id::text=e.payload_json->>'guess_id' AND q.game_id=e.game_id
       WHERE e.event_type='guess_submitted' AND q.id IS NULL""",
    'guess_event_payload_mismatch': """SELECT COUNT(*) FROM events e JOIN guesses q ON q.id::text=e.payload_json->>'guess_id'
       WHERE e.event_type='guess_submitted' AND (e.payload_json->'feedback' IS DISTINCT FROM q.feedback
         OR e.payload_json->>'elapsed_ms' IS DISTINCT FROM q.elapsed_ms::text
         OR e.payload_json->>'guess_index' IS DISTINCT FROM q.guess_index::text)""",
    'invalid_hints': "SELECT COUNT(*) FROM hints WHERE cost<0 OR type NOT IN ('reveal_letter','eliminate_letters')",
    'wallet_owner_mismatch': 'SELECT COUNT(*) FROM wallet_transactions w JOIN games g ON g.id=w.game_id WHERE w.player_id<>g.player_id',
    'negative_wallet_balances': 'SELECT COUNT(*) FROM (SELECT sum(amount) OVER(PARTITION BY player_id ORDER BY created_at,id) balance FROM wallet_transactions) x WHERE balance<0',
    'hint_wallet_mismatch': """SELECT COUNT(*) FROM games g WHERE
       coalesce((SELECT sum(cost) FROM hints h WHERE h.game_id=g.id),0)<>
       coalesce((SELECT -sum(amount) FROM wallet_transactions w WHERE w.game_id=g.id AND amount<0),0)""",
    'invalid_hint_events': "SELECT COUNT(*) FROM games g WHERE (SELECT count(*) FROM hints h WHERE h.game_id=g.id)<>(SELECT count(*) FROM events e WHERE e.game_id=g.id AND e.event_type='hint_used')",
}


def audit_logs(engine: Engine = application_engine) -> dict:
    started = perf_counter()
    with engine.connect().execution_options(isolation_level='REPEATABLE READ') as connection:
        with connection.begin():
            connection.execute(text('SET TRANSACTION READ ONLY'))
            connection.execute(text("SET LOCAL TIME ZONE 'UTC'"))
            counts = {name: connection.scalar(select(func.count()).select_from(table))
                      for name, table in Base.metadata.tables.items()}
            violations = {name: connection.scalar(text(query)) for name, query in CHECKS.items()}
            orphan_count = 0
            for table in Base.metadata.tables.values():
                for constraint in table.foreign_key_constraints:
                    pairs = [(element.parent, element.column) for element in constraint.elements]
                    target = pairs[0][1].table
                    join_condition = and_(*(local == remote for local, remote in pairs))
                    query = select(func.count()).select_from(table.outerjoin(target, join_condition)).where(
                        and_(*(local.is_not(None) for local, _ in pairs)),
                        pairs[0][1].is_(None),
                    )
                    orphan_count += connection.scalar(query)
            violations['orphan_foreign_keys'] = orphan_count
            violations['invalid_timestamp_types'] = connection.scalar(text("""SELECT count(*) FROM information_schema.columns
                WHERE table_schema=current_schema() AND table_name IN
                ('players','auth_sessions','games','guesses','hints','wallet_transactions','events','journeys')
                AND (column_name LIKE '%_at') AND data_type<>'timestamp with time zone'"""))
            wrong_feedback = 0
            query = select(Guess.guess_word, Guess.feedback, Solution.word).join(Game, Guess.game_id == Game.id).join(
                Solution, Game.solution_id == Solution.id)
            for guess_word, stored, secret in connection.execute(query).yield_per(1000):
                if len(guess_word) != 5 or len(secret) != 5 or stored != feedback(secret, guess_word):
                    wrong_feedback += 1
            violations['invalid_feedback'] = wrong_feedback
            active = connection.scalar(select(func.count()).select_from(Game).where(Game.status == 'active'))
            eligible = connection.scalar(text("""SELECT count(*) FROM games g JOIN players p ON p.id=g.player_id
                WHERE p.consent_at IS NOT NULL AND p.consent_version=:version AND g.started_at>=p.consent_at"""),
                {'version': get_settings().consent_version})
            playtest = dict(connection.execute(text("""WITH eligible AS (
                SELECT p.id, count(g.id) n,
                    count(g.id) FILTER (WHERE g.status IN ('won','lost')) completed,
                    min(g.started_at) first_game, max(coalesce(g.ended_at,g.started_at)) last_game
                FROM players p LEFT JOIN games g ON g.player_id=p.id AND g.started_at>=p.consent_at
                    AND NOT EXISTS (SELECT 1 FROM events e WHERE e.game_id=g.id AND e.source='synthetic')
                WHERE p.consent_at IS NOT NULL AND p.consent_version=:version GROUP BY p.id
            ) SELECT count(*) consented_accounts, coalesce(sum(n),0)::bigint eligible_games,
                coalesce(sum(completed),0)::bigint completed_games,
                count(*) FILTER (WHERE n>=5) accounts_ge_5_games,
                count(*) FILTER (WHERE n>=10) accounts_ge_10_games,
                min(first_game)::text observation_start_utc, max(last_game)::text observation_end_utc
            FROM eligible"""), {'version': get_settings().consent_version}).mappings().one())
            playtest['verified_volunteers'] = None
            playtest['note'] = 'Accounts are not verified humans; voluntary recruitment target is 20-50, not achieved evidence'
    return {'task': 'T08', 'status': 'PASS' if not any(violations.values()) else 'FAIL',
            'counts': counts, 'violations': violations, 'active_games_not_inferred_abandoned': active,
            'consent_eligible_games': eligible, 'playtest': playtest, 'runtime_seconds': round(perf_counter() - started, 3),
            'scope': 'Read-only operational audit; account counts do not prove voluntary research participation',
            'session_definition': 'One game UUID; abandoned only when explicitly recorded, never inferred from an open game',
            'hint_wallet_rule': 'All negative game-linked wallet entries represent hint debits in the current contract'}


def main():
    result = audit_logs()
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result['status'] == 'PASS' else 1)


if __name__ == '__main__':
    main()
