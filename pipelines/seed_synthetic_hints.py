import argparse
from collections import defaultdict
from uuid import uuid5, NAMESPACE_URL

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.db import engine
from backend.models import (
    Player, Game, Solution, Event,
    Hint, WalletTransaction
)


COST = 3
SIMULATOR_VERSION = "synthetic-v1"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--commit",
        action="store_true",
        help="Actually insert synthetic hints into database"
    )
    args = parser.parse_args()

    with Session(engine) as db:
        with db.begin():

            # 1. Load only synthetic-v1 games
            rows = db.execute(
                select(Game, Player, Solution)
                .join(Player, Player.id == Game.player_id)
                .join(Solution, Solution.id == Game.solution_id)
                .where(
                    Player.experiment_group == "synthetic",
                    Player.is_guest.is_(True),
                    Game.policy_version == SIMULATOR_VERSION,
                    Game.status.in_(["won", "lost"]),
                    Game.ended_at.is_not(None),
                )
                .order_by(Game.player_id, Game.started_at, Game.id)
            ).all()

            print("Total synthetic games:", len(rows))

            game_ids = [game.id for game, player, solution in rows]

            if not game_ids:
                raise RuntimeError("No synthetic-v1 games found.")

            # 2. Load guess events in simulated time
            guess_events = db.scalars(
                select(Event)
                .where(
                    Event.game_id.in_(game_ids),
                    Event.event_type == "guess_submitted",
                    Event.source == "synthetic",
                )
                .order_by(Event.game_id, Event.event_at)
            ).all()

            events_by_game = defaultdict(list)
            for event in guess_events:
                events_by_game[event.game_id].append(event)

            # 3. Select every fifth game per player
            selected = []
            player_indexes = defaultdict(int)

            for game, player, solution in rows:
                index = player_indexes[player.id]
                player_indexes[player.id] += 1

                if index % 5 != 4:
                    continue

                game_guesses = events_by_game.get(game.id, [])

                if len(game_guesses) < 2:
                    continue

                first_guess = game_guesses[0].event_at
                second_guess = game_guesses[1].event_at

                if second_guess <= first_guess:
                    continue

                hint_at = first_guess + (second_guess - first_guess) / 2

                if not (game.started_at <= hint_at <= game.ended_at):
                    continue

                selected.append(
                    (game, player, solution, hint_at)
                )

            print("Selected games:", len(selected))

            if not selected:
                raise RuntimeError("No eligible games for hints.")

            selected_ids = [item[0].id for item in selected]

            # 4. Safety check: prevent duplicate or partial records
            existing_hints = db.scalars(
                select(Hint.game_id)
                .where(Hint.game_id.in_(selected_ids))
            ).all()

            existing_wallet = db.scalars(
                select(WalletTransaction.game_id)
                .where(WalletTransaction.game_id.in_(selected_ids))
            ).all()

            existing_events = db.scalars(
                select(Event.game_id)
                .where(
                    Event.game_id.in_(selected_ids),
                    Event.event_type == "hint_used",
                )
            ).all()

            if existing_hints or existing_wallet or existing_events:
                raise RuntimeError(
                    "Some selected games already contain hint-related data. "
                    "Aborting to prevent duplicates."
                )

            # 5. Build records
            hints = []
            transactions = []
            new_events = []

            for game, player, solution, hint_at in selected:
                hint_key = uuid5(
                    NAMESPACE_URL,
                    f"wordflow:synthetic-v1:hint:{game.id}"
                )

                credit_key = uuid5(
                    NAMESPACE_URL,
                    f"wordflow:synthetic-v1:budget:{game.id}"
                )

                debit_key = uuid5(
                    NAMESPACE_URL,
                    f"wordflow:synthetic-v1:debit:{game.id}"
                )

                hints.append(
                    Hint(
                        game_id=game.id,
                        type="reveal_letter",
                        cost=COST,
                        result_json={
                            "position": 0,
                            "letter": solution.word[0],
                        },
                        idempotency_key=hint_key,
                        created_at=hint_at,
                    )
                )

                transactions.extend([
                    WalletTransaction(
                        player_id=player.id,
                        game_id=game.id,
                        amount=COST,
                        reason="synthetic_hint_budget",
                        idempotency_key=credit_key,
                        created_at=game.started_at,
                    ),
                    WalletTransaction(
                        player_id=player.id,
                        game_id=game.id,
                        amount=-COST,
                        reason="hint",
                        idempotency_key=debit_key,
                        created_at=hint_at,
                    ),
                ])

                new_events.append(
                    Event(
                        player_id=player.id,
                        game_id=game.id,
                        event_type="hint_used",
                        event_at=hint_at,
                        payload_json={
                            "schema_version": 1,
                            "simulator_version": SIMULATOR_VERSION,
                            "type": "reveal_letter",
                            "cost": COST,
                        },
                        source="synthetic",
                    )
                )

            print("\n========== PREVIEW ==========")
            print("Hints to insert:", len(hints))
            print("Wallet transactions:", len(transactions))
            print("Hint events:", len(new_events))
            print("Total credit:", len(hints) * COST)
            print("Total debit:", len(hints) * COST)

            print("\nSample records:")
            for game, player, solution, hint_at in selected[:5]:
                print(
                    player.username,
                    "|", game.id,
                    "|", game.status,
                    "|", solution.word,
                    "|", hint_at,
                )

            if args.commit:
                db.add_all(hints)
                db.add_all(transactions)
                db.add_all(new_events)
                db.flush()

                print("\nINSERTED successfully.")
            else:
                print("\nDRY RUN: database was not changed.")
                print("Run with --commit only after checking this preview.")


if __name__ == "__main__":
    main()
