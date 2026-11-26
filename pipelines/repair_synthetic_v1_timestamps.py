import argparse
from sqlalchemy import text
from backend.db import engine


PREFLIGHT = """
WITH target_games AS (
    SELECT g.id, g.started_at, g.ended_at, g.feature_cutoff_at
    FROM games g
    JOIN players p ON p.id = g.player_id
    WHERE p.is_guest = TRUE
      AND p.experiment_group = 'synthetic'
      AND g.policy_version = 'synthetic-v1'
),
target_guesses AS (
    SELECT q.id, q.game_id, q.guess_index, q.guess_word, q.feedback
    FROM guesses q
    JOIN target_games g ON g.id = q.game_id
),
target_events AS (
    SELECT e.id, e.game_id, e.event_at,
           e.payload_json->>'guess_index' AS guess_index,
           e.payload_json->>'guess_word' AS guess_word,
           e.payload_json->'feedback' AS feedback
    FROM events e
    JOIN target_games g ON g.id = e.game_id
    WHERE e.event_type = 'guess_submitted'
),
event_counts AS (
    SELECT game_id, guess_index, COUNT(*) AS n
    FROM target_events
    GROUP BY game_id, guess_index
)
SELECT
    (SELECT COUNT(*) FROM target_games) AS games,
    (SELECT COUNT(*) FROM target_games
     WHERE feature_cutoff_at >= started_at) AS games_to_fix,
    (SELECT COUNT(*) FROM target_guesses) AS guesses,
    (SELECT COUNT(*) FROM target_events) AS guess_events,
    (SELECT COUNT(*) FROM target_guesses q
     WHERE NOT EXISTS (
         SELECT 1 FROM target_events e
         WHERE e.game_id = q.game_id
           AND e.guess_index = q.guess_index::text
     )) AS missing_events,
    (SELECT COUNT(*) FROM event_counts WHERE n > 1) AS duplicate_event_keys,
    (SELECT COUNT(*) FROM target_guesses q
     JOIN target_events e
       ON e.game_id = q.game_id
      AND e.guess_index = q.guess_index::text
     WHERE e.guess_word IS DISTINCT FROM q.guess_word
        OR e.feedback IS DISTINCT FROM q.feedback) AS mismatched_payload,
    (SELECT COUNT(*) FROM target_events e
     JOIN target_games g ON g.id = e.game_id
     WHERE e.event_at < g.started_at
        OR e.event_at > g.ended_at) AS invalid_event_times
"""


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--commit",
        action="store_true",
        help="Apply database repairs. Without this flag, only preview."
    )
    args = parser.parse_args()

    with engine.begin() as conn:
        result = conn.execute(text(PREFLIGHT)).mappings().one()
        print("========== PREFLIGHT ==========")
        for key, value in result.items():
            print(f"{key}: {value}")

        expected = {
            "games": 5000,
            "games_to_fix": 5000,
            "guesses": 23445,
            "guess_events": 23445,
            "missing_events": 0,
            "duplicate_event_keys": 0,
            "mismatched_payload": 0,
            "invalid_event_times": 0,
        }

        for key, expected_value in expected.items():
            if result[key] != expected_value:
                raise RuntimeError(
                    f"Preflight failed: {key}={result[key]}, "
                    f"expected {expected_value}. No changes applied."
                )

        if not args.commit:
            print("\nDRY RUN: Khong co du lieu nao bi thay doi.")
            print("Neu preview dung, chay lai voi --commit de cap nhat.")
            return

        print("\n========== APPLYING REPAIRS ==========")

        r1 = conn.execute(text("""
            UPDATE games g
            SET feature_cutoff_at = g.started_at - INTERVAL '1 second'
            FROM players p
            WHERE p.id = g.player_id
              AND p.is_guest = TRUE
              AND p.experiment_group = 'synthetic'
              AND g.policy_version = 'synthetic-v1'
              AND g.feature_cutoff_at >= g.started_at
        """))

        r2 = conn.execute(text("""
            UPDATE guesses q
            SET created_at = e.event_at
            FROM events e
            JOIN games g ON g.id = e.game_id
            JOIN players p ON p.id = g.player_id
            WHERE q.game_id = g.id
              AND e.game_id = q.game_id
              AND e.event_type = 'guess_submitted'
              AND e.payload_json->>'guess_index' = q.guess_index::text
              AND p.is_guest = TRUE
              AND p.experiment_group = 'synthetic'
              AND g.policy_version = 'synthetic-v1'
        """))

        r3 = conn.execute(text("""
            UPDATE events e
            SET payload_json = e.payload_json || jsonb_build_object(
                'guess_id', q.id::text,
                'elapsed_ms', q.elapsed_ms
            )
            FROM guesses q
            JOIN games g ON g.id = q.game_id
            JOIN players p ON p.id = g.player_id
            WHERE e.game_id = q.game_id
              AND e.event_type = 'guess_submitted'
              AND e.payload_json->>'guess_index' = q.guess_index::text
              AND p.is_guest = TRUE
              AND p.experiment_group = 'synthetic'
              AND g.policy_version = 'synthetic-v1'
        """))

        print("Games updated:", r1.rowcount)
        print("Guesses updated:", r2.rowcount)
        print("Events updated:", r3.rowcount)

        if (r1.rowcount, r2.rowcount, r3.rowcount) != (5000, 23445, 23445):
            raise RuntimeError(
                "Unexpected update counts. Transaction will be rolled back."
            )

        print("\nRepairs completed inside transaction.")
        print("Transaction will commit if no error occurs.")


if __name__ == "__main__":
    main()
