"""T09: stream consented WordFlow game snapshots to explicitly typed Parquet."""
import argparse
from datetime import datetime, timezone
from hashlib import file_digest
import json
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
from sqlalchemy import Engine, text

from backend.config import get_settings
from backend.db import engine as application_engine


GAME_SCHEMA = pa.schema([
    ('source', pa.string()), ('player_id', pa.string()), ('game_id', pa.string()),
    ('journey_id', pa.string()),
    ('status', pa.string()), ('difficulty', pa.int32()),
    ('started_at', pa.timestamp('us', tz='UTC')), ('ended_at', pa.timestamp('us', tz='UTC')),
    ('guess_count', pa.int32()), ('hint_count', pa.int32()), ('elapsed_capped', pa.bool_()),
    ('policy_version', pa.string()),
])


def as_utc(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if parsed.tzinfo is None:
        raise ValueError('as-of must include a timezone')
    return parsed.astimezone(timezone.utc)


def export_wordflow(output: Path, as_of: datetime, engine: Engine = application_engine) -> dict:
    if as_of.tzinfo is None:
        raise ValueError('as-of must include a timezone')
    if output.exists():
        raise FileExistsError('Raw snapshots are immutable; choose an unused output path')
    output.mkdir(parents=True)
    rows = 0
    query = text("""SELECT 'real' source,p.id::text player_id,g.id::text game_id,
       g.journey_id::text journey_id,
       CASE WHEN g.ended_at>:as_of THEN 'active' ELSE g.status END status,g.difficulty,
       g.started_at,CASE WHEN g.ended_at<=:as_of THEN g.ended_at END ended_at,
       (SELECT count(*) FROM guesses q WHERE q.game_id=g.id AND q.created_at<=:as_of)::int guess_count,
       (SELECT count(*) FROM hints h WHERE h.game_id=g.id AND h.created_at<=:as_of)::int hint_count,
       EXISTS(SELECT 1 FROM events e WHERE e.game_id=g.id AND e.event_at<=:as_of
         AND e.event_type='guess_submitted' AND e.payload_json->>'elapsed_capped'='true') elapsed_capped,
       g.policy_version
       FROM games g JOIN players p ON p.id=g.player_id
       WHERE p.consent_at IS NOT NULL AND p.consent_at<=:as_of AND p.consent_version=:consent_version
       AND g.started_at>=p.consent_at AND g.started_at<=:as_of
       AND NOT EXISTS(SELECT 1 FROM events e WHERE e.game_id=g.id AND e.source<>'real')
       ORDER BY g.player_id,g.started_at,g.id""")
    with engine.connect().execution_options(isolation_level='REPEATABLE READ') as conn, conn.begin():
        conn.execute(text('SET TRANSACTION READ ONLY'))
        conn.execute(text("SET LOCAL TIME ZONE 'UTC'"))
        result = conn.execution_options(stream_results=True).execute(query, {
            'as_of': as_of, 'consent_version': get_settings().consent_version})
        with pq.ParquetWriter(output / 'games.parquet', GAME_SCHEMA, compression='snappy') as writer:
            for batch in result.mappings().partitions(10000):
                writer.write_table(pa.Table.from_pylist([dict(row) for row in batch], schema=GAME_SCHEMA))
                rows += len(batch)
    with (output / 'games.parquet').open('rb') as file:
        checksum = file_digest(file, 'sha256').hexdigest()
    metadata = {'schema_version':'wordflow-export-v2', 'source':'real', 'rows':rows,
                'as_of':as_of.isoformat(), 'sha256':checksum,
                'consent_version':get_settings().consent_version,
                'fields_excluded':['username','password_hash','auth_sessions','solution_word','solution_id'],
                'privacy':'Re-export from active consent before research use; withdrawal excludes future exports'}
    (output / 'manifest.json').write_text(json.dumps(metadata, indent=2), encoding='utf-8')
    return metadata


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--as-of', type=as_utc, required=True)
    args = parser.parse_args()
    print(json.dumps(export_wordflow(args.output, args.as_of), indent=2))


if __name__ == '__main__':
    main()
