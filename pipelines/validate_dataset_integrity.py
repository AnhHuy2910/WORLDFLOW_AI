
from collections import Counter, defaultdict
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.db import engine
from backend.models import (
    Player,
    Solution,
    Game,
    Guess,
    Hint,
    WalletTransaction,
    Event,
)


# ============================================================
# CONFIGURATION
# ============================================================

MAX_ISSUES = 100

# Ngày bản sửa lỗi timestamp được áp dụng và kiểm chứng.
EVENT_TIME_FIX_DATE = date(2026, 11, 14)

issues = []
warnings = []


# ============================================================
# ISSUE / WARNING HELPERS
# ============================================================

def add_issue(category, message):
    if len(issues) < MAX_ISSUES:
        issues.append((category, message))


def add_warning(category, message):
    if len(warnings) < MAX_ISSUES:
        warnings.append((category, message))


# ============================================================
# DATABASE VALIDATION
# ============================================================

def check_database(db):
    print("\n========== DATABASE INTEGRITY AUDIT ==========\n")

    # --------------------------------------------------------
    # Load records for read-only validation.
    # --------------------------------------------------------

    players = db.execute(
        select(Player.id, Player.username)
    ).all()

    solutions = db.execute(
        select(Solution.id, Solution.word, Solution.difficulty)
    ).all()

    games = db.execute(
        select(
            Game.id,
            Game.player_id,
            Game.solution_id,
            Game.status,
            Game.difficulty,
            Game.started_at,
            Game.ended_at,
        )
    ).all()

    guesses = db.execute(
        select(
            Guess.id,
            Guess.game_id,
            Guess.guess_index,
            Guess.guess_word,
            Guess.created_at,
            Guess.elapsed_ms,
        )
    ).all()

    hints = db.execute(
        select(
            Hint.id,
            Hint.game_id,
            Hint.created_at,
            Hint.cost,
        )
    ).all()

    wallets = db.execute(
        select(
            WalletTransaction.id,
            WalletTransaction.player_id,
            WalletTransaction.game_id,
        )
    ).all()

    events = db.execute(
        select(
            Event.id,
            Event.player_id,
            Event.game_id,
            Event.event_at,
        )
    ).all()

    # --------------------------------------------------------
    # Record counts.
    # --------------------------------------------------------

    print("RECORD COUNTS")
    print("--------------------------------")
    print(f"Players             : {len(players):,}")
    print(f"Solutions           : {len(solutions):,}")
    print(f"Games               : {len(games):,}")
    print(f"Guesses             : {len(guesses):,}")
    print(f"Hints               : {len(hints):,}")
    print(f"Wallet transactions : {len(wallets):,}")
    print(f"Events              : {len(events):,}")

    player_ids = {row.id for row in players}
    solution_ids = {row.id for row in solutions}
    game_ids = {row.id for row in games}

    game_map = {row.id: row for row in games}

    guesses_by_game = defaultdict(list)

    for row in guesses:
        guesses_by_game[row.game_id].append(row)

    # ========================================================
    # 1. GAME OWNERSHIP AND SOLUTION REFERENCES
    # ========================================================

    for game in games:

        if game.player_id not in player_ids:
            add_issue(
                "GAME_PLAYER",
                f"Game {game.id}: player_id không tồn tại"
            )

        if game.solution_id not in solution_ids:
            add_issue(
                "GAME_SOLUTION",
                f"Game {game.id}: solution_id không tồn tại"
            )

        if game.difficulty not in range(1, 6):
            add_issue(
                "GAME_DIFFICULTY",
                f"Game {game.id}: difficulty={game.difficulty}"
            )

        if game.status not in {
            "active",
            "won",
            "lost",
            "abandoned",
        }:
            add_issue(
                "GAME_STATUS",
                f"Game {game.id}: status={game.status}"
            )

        if (
            game.started_at is not None
            and game.ended_at is not None
            and game.ended_at < game.started_at
        ):
            add_issue(
                "GAME_TIME",
                f"Game {game.id}: ended_at trước started_at"
            )

        if (
            game.status == "active"
            and game.ended_at is not None
        ):
            add_issue(
                "GAME_TIME",
                f"Game {game.id}: active nhưng đã có ended_at"
            )

        if (
            game.status in {"won", "lost", "abandoned"}
            and game.ended_at is None
        ):
            add_issue(
                "GAME_TIME",
                f"Game {game.id}: trạng thái kết thúc nhưng thiếu ended_at"
            )

    # ========================================================
    # 2. GUESS REFERENCES, INDEXES AND TIMESTAMPS
    # ========================================================

    for guess in guesses:

        game = game_map.get(guess.game_id)

        if game is None:
            add_issue(
                "GUESS_GAME",
                f"Guess {guess.id}: game_id không tồn tại"
            )
            continue

        if not 1 <= guess.guess_index <= 6:
            add_issue(
                "GUESS_INDEX",
                f"Guess {guess.id}: index={guess.guess_index}"
            )

        if len(guess.guess_word or "") != 5:
            add_issue(
                "GUESS_WORD",
                f"Guess {guess.id}: từ đoán không đủ 5 ký tự"
            )

        if guess.elapsed_ms < 0:
            add_issue(
                "GUESS_TIME",
                f"Guess {guess.id}: elapsed_ms âm"
            )

        if (
            guess.created_at is not None
            and game.started_at is not None
            and guess.created_at < game.started_at
        ):
            add_issue(
                "GUESS_TIME",
                f"Guess {guess.id}: thời gian trước khi game bắt đầu"
            )

        if (
            guess.created_at is not None
            and game.ended_at is not None
            and guess.created_at > game.ended_at
        ):
            add_issue(
                "GUESS_TIME",
                f"Guess {guess.id}: thời gian sau khi game kết thúc"
            )

    # ========================================================
    # 3. GUESS INDEXES MUST BE SEQUENTIAL
    # ========================================================

    for game_id, rows in guesses_by_game.items():

        indexes = sorted(
            row.guess_index for row in rows
        )

        expected = list(
            range(1, len(indexes) + 1)
        )

        if indexes != expected:
            add_issue(
                "GUESS_SEQUENCE",
                f"Game {game_id}: indexes={indexes}, "
                f"expected={expected}"
            )

        if len(indexes) > 6:
            add_issue(
                "GUESS_COUNT",
                f"Game {game_id}: có {len(indexes)} lượt đoán"
            )

    # ========================================================
    # 4. HINT REFERENCES AND TIMESTAMPS
    # ========================================================

    for hint in hints:

        game = game_map.get(hint.game_id)

        if game is None:
            add_issue(
                "HINT_GAME",
                f"Hint {hint.id}: game_id không tồn tại"
            )
            continue

        if (
            hint.created_at is not None
            and game.started_at is not None
            and hint.created_at < game.started_at
        ):
            add_issue(
                "HINT_TIME",
                f"Hint {hint.id}: thời gian trước khi game bắt đầu"
            )

        if (
            hint.created_at is not None
            and game.ended_at is not None
            and hint.created_at > game.ended_at
        ):
            add_issue(
                "HINT_TIME",
                f"Hint {hint.id}: thời gian sau khi game kết thúc"
            )

    # ========================================================
    # 5. WALLET OWNERSHIP
    # ========================================================

    for wallet in wallets:

        if wallet.player_id not in player_ids:
            add_issue(
                "WALLET_PLAYER",
                f"Wallet {wallet.id}: player_id không tồn tại"
            )

        if wallet.game_id is not None:

            game = game_map.get(wallet.game_id)

            if game is None:
                add_issue(
                    "WALLET_GAME",
                    f"Wallet {wallet.id}: game_id không tồn tại"
                )

            elif game.player_id != wallet.player_id:
                add_issue(
                    "WALLET_OWNER",
                    f"Wallet {wallet.id}: game thuộc player khác"
                )

    # ========================================================
    # 6. EVENT OWNERSHIP AND TIMESTAMPS
    # ========================================================

    for event in events:

        game = None

        if event.player_id not in player_ids:
            add_issue(
                "EVENT_PLAYER",
                f"Event {event.id}: player_id không tồn tại"
            )

        if event.game_id is not None:

            game = game_map.get(event.game_id)

            if game is None:
                add_issue(
                    "EVENT_GAME",
                    f"Event {event.id}: game_id không tồn tại"
                )

            elif game.player_id != event.player_id:
                add_issue(
                    "EVENT_OWNER",
                    f"Event {event.id}: game thuộc player khác"
                )

        # Event must not happen before game starts.
        if (
            game is not None
            and game.started_at is not None
            and event.event_at is not None
            and event.event_at < game.started_at
        ):
            add_issue(
                "EVENT_TIME",
                f"Event {event.id}: xảy ra trước khi game bắt đầu"
            )

        # Event must not happen after game ends.
        if (
            game is not None
            and game.ended_at is not None
            and event.event_at is not None
            and event.event_at > game.ended_at
        ):

            delay = (
                event.event_at - game.ended_at
            ).total_seconds()

            message = (
                f"Event {event.id}: xảy ra sau khi game kết thúc "
                f"(delay={delay:.6f}s)"
            )

            # Historical records before the timestamp fix.
            if event.event_at.date() < EVENT_TIME_FIX_DATE:

                add_warning(
                    "EVENT_TIME_HISTORICAL",
                    message
                )

            # Records on or after the fix date remain strict.
            else:

                add_issue(
                    "EVENT_TIME",
                    message
                )

    # ========================================================
    # 7. SOLUTION DIFFICULTY
    # ========================================================

    for solution in solutions:

        if solution.difficulty not in range(1, 6):
            add_issue(
                "SOLUTION_DIFFICULTY",
                f"Solution {solution.word}: "
                f"difficulty={solution.difficulty}"
            )

    # ========================================================
    # 8. SUMMARY
    # ========================================================

    print("\nVALIDATION RESULTS")
    print("--------------------------------")

    # --------------------------------------------------------
    # FAILURES
    # --------------------------------------------------------

    if not issues:

        print("PASS: Không phát hiện lỗi nghiêm trọng.")

    else:

        print(
            f"FAIL: Phát hiện {len(issues)} lỗi "
            f"(tối đa {MAX_ISSUES} được hiển thị)."
        )

        categories = Counter(
            category for category, _ in issues
        )

        for category, count in categories.items():
            print(f"{category:22s}: {count}")

        print("\nISSUE DETAILS")
        print("--------------------------------")

        for category, message in issues:
            print(f"[{category}] {message}")

    # --------------------------------------------------------
    # WARNINGS
    # --------------------------------------------------------

    if warnings:

        print(
            f"\nWARNING: Có {len(warnings)} cảnh báo lịch sử "
            f"(tối đa {MAX_ISSUES} được hiển thị)."
        )

        categories = Counter(
            category for category, _ in warnings
        )

        for category, count in categories.items():
            print(f"{category:22s}: {count}")

        print("\nWARNING DETAILS")
        print("--------------------------------")

        for category, message in warnings:
            print(f"[{category}] {message}")

    else:

        print("\nWARNING: Không có cảnh báo.")

    print("\n========== AUDIT FINISHED ==========")

    return len(issues) == 0


# ============================================================
# MAIN
# ============================================================

def main():

    print("Opening READ-ONLY database transaction...")

    # PostgreSQL rejects write statements in this transaction.
    with engine.connect() as connection:

        connection.exec_driver_sql(
            "SET TRANSACTION READ ONLY"
        )

        db = Session(bind=connection)

        try:
            passed = check_database(db)

        finally:
            db.close()

    if not passed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
