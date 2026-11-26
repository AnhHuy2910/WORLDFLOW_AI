
"""Read-only audit for synthetic WordFlow database data."""

from sqlalchemy import text
from backend.db import engine


def main():
    with engine.connect() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")

        print("\n========== SYNTHETIC DATABASE AUDIT ==========")

        # 1. Tổng số người chơi và game
        rows = conn.execute(text("""
            SELECT
                COALESCE(p.experiment_group, '(NULL)') AS player_group,
                COUNT(DISTINCT p.id) AS players,
                COUNT(DISTINCT g.id) AS games
            FROM players p
            LEFT JOIN games g ON g.player_id = p.id
            GROUP BY p.experiment_group
            ORDER BY player_group
        """)).fetchall()

        print("\n[1] PLAYERS AND GAMES")
        for row in rows:
            print(row)

        # 2. Phân bố phiên bản game
        rows = conn.execute(text("""
            SELECT
                COALESCE(g.policy_version, '(NULL)') AS policy_version,
                COALESCE(g.model_version, '(NULL)') AS model_version,
                COUNT(*) AS total_games
            FROM games g
            JOIN players p ON p.id = g.player_id
            WHERE p.experiment_group = 'synthetic'
            GROUP BY g.policy_version, g.model_version
            ORDER BY total_games DESC
        """)).fetchall()

        print("\n[2] GAME VERSIONS")
        for row in rows:
            print(row)

        # 3. Kiểm tra metadata trong decision_json
        rows = conn.execute(text("""
            SELECT
                g.decision_json ->> 'simulator_version' AS simulator_version,
                COUNT(*) AS total_games,
                COUNT(DISTINCT g.player_id) AS players
            FROM games g
            JOIN players p ON p.id = g.player_id
            WHERE p.experiment_group = 'synthetic'
            GROUP BY g.decision_json ->> 'simulator_version'
            ORDER BY total_games DESC
        """)).fetchall()

        print("\n[3] SIMULATOR VERSION IN DECISION_JSON")
        for row in rows:
            print(row)

        # 4. Kiểm tra các metadata hành vi
        rows = conn.execute(text("""
            SELECT
                g.decision_json ->> 'hint_style' AS hint_style,
                COUNT(*) AS total_games
            FROM games g
            JOIN players p ON p.id = g.player_id
            WHERE p.experiment_group = 'synthetic'
            GROUP BY g.decision_json ->> 'hint_style'
            ORDER BY total_games DESC
        """)).fetchall()

        print("\n[4] HINT STYLE")
        for row in rows:
            print(row)

        # 5. Trạng thái game
        rows = conn.execute(text("""
            SELECT
                g.status,
                COUNT(*) AS total_games
            FROM games g
            JOIN players p ON p.id = g.player_id
            WHERE p.experiment_group = 'synthetic'
            GROUP BY g.status
            ORDER BY g.status
        """)).fetchall()

        print("\n[5] GAME STATUS")
        for row in rows:
            print(row)

        print("\n========== AUDIT COMPLETE ==========")


if __name__ == "__main__":
    main()
