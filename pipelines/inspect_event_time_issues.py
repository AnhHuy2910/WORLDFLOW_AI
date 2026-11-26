from sqlalchemy import select
from backend.db import engine
from backend.models import Event, Game

with engine.connect() as connection:
    connection.exec_driver_sql("SET TRANSACTION READ ONLY")

    query = (
        select(
            Event.id,
            Event.event_type,
            Event.source,
            Event.event_at,
            Event.payload_json,
            Game.id.label("game_id"),
            Game.status,
            Game.started_at,
            Game.ended_at,
        )
        .join(Game, Event.game_id == Game.id)
        .where(
            Game.ended_at.is_not(None),
            Event.event_at > Game.ended_at,
        )
        .order_by(Event.event_at)
    )

    rows = connection.execute(query).all()

    print(f"\nFound {len(rows)} events after game end\n")

    for i, row in enumerate(rows, 1):
        delay = (row.event_at - row.ended_at).total_seconds()

        print(f"\n========== EVENT {i} ==========")
        print("Event ID   :", row.id)
        print("Event type :", row.event_type)
        print("Source     :", row.source)
        print("Game ID    :", row.game_id)
        print("Game status:", row.status)
        print("Started at :", row.started_at)
        print("Ended at   :", row.ended_at)
        print("Event at   :", row.event_at)
        print("Delay      :", f"{delay:.3f} seconds")
        print("Payload    :", row.payload_json)
