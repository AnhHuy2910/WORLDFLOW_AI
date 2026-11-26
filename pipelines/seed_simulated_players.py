
"""
Generate synthetic WordFlow players and games in PostgreSQL.

Default mode: dry-run (no database writes).
Use --commit to insert synthetic records.

Synthetic records are for pipeline testing only.
Never mix them with real-user training/evaluation data.
"""

import argparse
import random
from datetime import datetime, timedelta, timezone
from uuid import UUID

from argon2 import PasswordHasher
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.db import engine
from backend.models import (
    Player,
    Solution,
    AllowedGuess,
    Game,
    Guess,
    Event,
)
from backend.rules import feedback


# ============================================================
# 1. CONFIGURATION
# ============================================================

SEED = 42

PLAYERS_PER_GROUP = {
    "strong": 25,
    "good": 35,
    "average": 25,
    "weak": 15,
}

GAMES_PER_PLAYER = 50
SIMULATOR_VERSION = "synthetic-v1"

BASE_DATE = datetime(2026, 8, 1, tzinfo=timezone.utc)

hasher = PasswordHasher()


# ============================================================
# 2. PLAYER SKILL PROFILES
# ============================================================

SKILL_PROFILES = {
    "strong": {
        "win_probability": 0.96,
        "guess_distribution": {
            2: 0.15,
            3: 0.45,
            4: 0.30,
            5: 0.10,
        },
    },
    "good": {
        "win_probability": 0.86,
        "guess_distribution": {
            3: 0.20,
            4: 0.40,
            5: 0.35,
            6: 0.05,
        },
    },
    "average": {
        "win_probability": 0.65,
        "guess_distribution": {
            4: 0.20,
            5: 0.40,
            6: 0.40,
        },
    },
    "weak": {
        "win_probability": 0.35,
        "guess_distribution": {
            5: 0.25,
            6: 0.75,
        },
    },
}


# ============================================================
# 3. HELPER FUNCTIONS
# ============================================================

def deterministic_uuid(rng):
    """Generate reproducible UUIDs."""
    return UUID(
        int=rng.getrandbits(128),
        version=4,
    )


def weighted_choice(rng, distribution):
    """Choose a value according to its probability."""
    values = list(distribution.keys())
    weights = list(distribution.values())

    return rng.choices(
        values,
        weights=weights,
        k=1,
    )[0]


def create_event(
    player_id,
    game_id,
    event_type,
    event_at,
    payload=None,
):
    """Create an event explicitly marked as synthetic."""

    return Event(
        player_id=player_id,
        game_id=game_id,
        event_type=event_type,
        event_at=event_at,
        payload_json={
            "schema_version": 1,
            "simulator_version": SIMULATOR_VERSION,
            **(payload or {}),
        },
        source="synthetic",
    )


# ============================================================
# 4. LOAD DICTIONARY
# ============================================================

def load_dictionary(db):

    solutions = db.scalars(
        select(Solution).where(
            Solution.enabled.is_(True)
        )
    ).all()

    allowed_words = db.scalars(
        select(AllowedGuess.word)
    ).all()

    solutions_by_difficulty = {}

    for solution in solutions:
        solutions_by_difficulty.setdefault(
            solution.difficulty,
            [],
        ).append(solution)

    for difficulty in range(1, 6):

        if not solutions_by_difficulty.get(difficulty):
            raise RuntimeError(
                f"No enabled solutions for difficulty {difficulty}"
            )

    allowed_words = sorted(set(allowed_words))

    if len(allowed_words) < 10:
        raise RuntimeError(
            "Allowed guess dictionary is too small"
        )

    return solutions_by_difficulty, allowed_words


# ============================================================
# 5. BUILD ONE SIMULATED GAME
# ============================================================

def build_game(
    rng,
    player,
    skill_group,
    game_number,
    solutions_by_difficulty,
    allowed_words,
):

    profile = SKILL_PROFILES[skill_group]

    # Choose difficulty and answer.
    difficulty = rng.randint(1, 5)

    solution = rng.choice(
        solutions_by_difficulty[difficulty]
    )

    secret = solution.word.lower()

    # Determine result.
    is_win = (
        rng.random() < profile["win_probability"]
    )

    if is_win:

        guess_count = weighted_choice(
            rng,
            profile["guess_distribution"],
        )

        status = "won"

    else:

        guess_count = 6
        status = "lost"

    # Generate valid guesses.
    candidates = [
        word.lower()
        for word in allowed_words
        if word.lower() != secret
    ]

    distractor_count = (
        guess_count - 1 if is_win else guess_count
    )

    if len(candidates) < distractor_count:
        raise RuntimeError(
            "Not enough allowed words to simulate guesses"
        )

    distractors = rng.sample(
        candidates,
        distractor_count,
    )

    if is_win:
        guess_words = distractors + [secret]
    else:
        guess_words = distractors

    # Generate timestamps.
    started_at = (
        BASE_DATE
        + timedelta(days=game_number)
        + timedelta(minutes=rng.randint(0, 600))
    )

    game_id = deterministic_uuid(rng)

    game = Game(
        id=game_id,
        player_id=player.id,
        solution_id=solution.id,
        difficulty=difficulty,
        status=status,
        started_at=started_at,
        ended_at=None,
        policy_version=SIMULATOR_VERSION,
        model_version=None,
        feature_cutoff_at=started_at - timedelta(seconds = 1),
        request_id=deterministic_uuid(rng),
        decision_json={
            "source": "synthetic",
            "simulator_version": SIMULATOR_VERSION,
            "skill_group": skill_group,
            "difficulty": difficulty,
            "reason": "simulated_skill_profile",
        },
    )

    guesses = []
    events = []

    # Game started event.
    events.append(
        create_event(
            player.id,
            game_id,
            "game_started",
            started_at,
            {
                "difficulty": difficulty,
                "skill_group": skill_group,
            },
        )
    )

    current_time = started_at

    # Generate guesses.
    for index, guess_word in enumerate(
        guess_words,
        start=1,
    ):

        elapsed_ms = rng.randint(
            30_000,
            240_000,
        )

        current_time += timedelta(
            milliseconds=elapsed_ms
        )

        guess_feedback = feedback(
            secret,
            guess_word,
        )

        guess = Guess(
            id=deterministic_uuid(rng),
            game_id=game_id,
            guess_index=index,
            guess_word=guess_word,
            feedback=guess_feedback,
            elapsed_ms=elapsed_ms,
            request_id=deterministic_uuid(rng),
	        created_at = current_time,
        )

        guesses.append(guess)

        events.append(
            create_event(
                player.id,
                game_id,
                "guess_submitted",
                current_time,
                {   
		    "guess_id": str(guess.id),
                    "guess_index": index,
                    "guess_word": guess_word,
                    "feedback": guess_feedback,
		            "elapsed_ms": elapsed_ms,
                },
            )
        )

    game.ended_at = current_time

    final_event = (
        "game_won" if is_win else "game_lost"
    )

    events.append(
        create_event(
            player.id,
            game_id,
            final_event,
            current_time,
            {
                "guess_count": guess_count,
                "status": status,
            },
        )
    )

    return game, guesses, events


# ============================================================
# 6. BUILD ALL SYNTHETIC RECORDS
# ============================================================

def build_dataset(db, seed, check_existing=True):
    """
    Generate synthetic-v2.1 data in memory.

    check_existing=True:
        Kiểm tra tài khoản sim_v2_ trùng trước khi tạo cohort mới.

    check_existing=False:
        Bỏ qua kiểm tra trùng để tạo dữ liệu thử nghiệm trong RAM.
        Không ghi dữ liệu vào database.
    """

    rng = random.Random(seed)

    # Chỉ đọc dữ liệu từ điển trong database.
    solutions_by_level, allowed_words = load_dictionary(db)

    # Kiểm tra tài khoản đã tồn tại nếu đang chuẩn bị tạo cohort mới.
    if check_existing:
        existing = db.scalars(
            select(Player.username).where(
                Player.username.startswith("sim_v2_")
            )
        ).all()

        if existing:
            raise RuntimeError(
                f"Found {len(existing)} existing sim_v2_ accounts. "
                "Aborting to prevent duplicates."
            )

    # Các collection chỉ tồn tại trong RAM.
    players = []
    games = []
    guesses = []
    events = []
    hints = []
    wallet = []

    group_results = {
        name: Counter()
        for name in PLAYER_GROUPS
    }

    difficulty_results = {
        level: Counter()
        for level in range(1, 6)
    }

    difficulty_group_metrics = {
        group: {
            level: Counter()
            for level in range(1, 6)
        }
        for group in PLAYER_GROUPS
    }

    trajectory_results = Counter()
    hint_style_results = Counter()

    player_game_counts = []
    player_hint_rates = []

    group_metrics = {
        name: Counter()
        for name in PLAYER_GROUPS
    }

    trajectory_metrics = {
        name: []
        for name in TRAJECTORIES
    }

    # Đảm bảo mỗi trajectory có đúng 25 người chơi.
    trajectory_pool = list(TRAJECTORIES) * 25
    rng.shuffle(trajectory_pool)
    trajectory_index = 0

    for group, player_count in PLAYER_GROUPS.items():

        for player_number in range(1, player_count + 1):

            player = Player(
                id=make_uuid(rng),
                username=f"sim_v2_{group}_{player_number:03d}",
                password_hash=hasher.hash(
                    "SYNTHETIC-NO-LOGIN-" + str(make_uuid(rng))
                ),
                is_guest=True,
                consent_at=None,
                consent_version=None,
                experiment_group="synthetic",
                created_at=BASE_DATE - timedelta(days=1),
            )

            players.append(player)

            trajectory = trajectory_pool[trajectory_index]
            trajectory_index += 1

            # Mỗi người chơi được gán một hint_style cố định.
            hint_style = rng.choices(
                HINT_STYLES,
                weights=[0.22, 0.30, 0.20, 0.13, 0.15],
                k=1,
            )[0]

            trajectory_results[trajectory] += 1
            hint_style_results[hint_style] += 1

            skill = clamp(
                rng.gauss(PROFILES[group]["skill"], 0.07),
                0.12,
                0.95,
            )

            performance_state = 0.0

            game_total = rng.randint(*GAMES_PER_PLAYER)
            player_game_counts.append(game_total)

            next_start = BASE_DATE + timedelta(
                days=rng.randint(0, 20)
            )

            history = []
            loss_streak = 0
            player_hints = 0
            player_records = []

            for game_index in range(game_total):

                result = build_game(
                    rng,
                    player,
                    group,
                    trajectory,
                    skill,
                    performance_state,
                    hint_style,
                    history,
                    next_start,
                    solutions_by_level,
                    allowed_words,
                    loss_streak,
                )

                (
                    game,
                    game_guesses,
                    game_events,
                    game_hints,
                    game_wallet,
                    won,
                    difficulty,
                    guess_count,
                ) = result

                games.append(game)
                guesses.extend(game_guesses)
                events.extend(game_events)
                hints.extend(game_hints)
                wallet.extend(game_wallet)

                player_hints += len(game_hints)

                group_results[group][
                    "win" if won else "loss"
                ] += 1

                difficulty_results[difficulty][
                    "win" if won else "loss"
                ] += 1

                group_metrics[group]["games"] += 1
                group_metrics[group]["wins"] += int(won)
                group_metrics[group]["guesses"] += guess_count
                group_metrics[group]["hinted_games"] += int(
                    bool(game_hints)
                )

                difficulty_group_metrics[group][difficulty][
                    "games"
                ] += 1

                difficulty_group_metrics[group][difficulty][
                    "wins"
                ] += int(won)

                difficulty_group_metrics[group][difficulty][
                    "guesses"
                ] += guess_count

                player_records.append({
                    "won": won,
                    "guesses": guess_count,
                    "hints": len(game_hints),
                    "performance_state": performance_state,
                })

                history.insert(0, {
                    "status": game.status,
                    "guesses": guess_count,
                    "difficulty": difficulty,
                })

                loss_streak = 0 if won else loss_streak + 1

                performance_state = update_performance_state(
                    performance_state,
                    trajectory,
                    game_index,
                    won,
                    rng,
                )

                next_start += timedelta(
                    days=rng.randint(1, 3)
                )

            player_hint_rates.append(
                player_hints / game_total
            )

            # So sánh hành vi nửa đầu và nửa sau lịch sử.
            midpoint = max(1, len(player_records) // 2)

            first_half = player_records[:midpoint]
            second_half = player_records[midpoint:]

            if second_half:

                states = [
                    item["performance_state"]
                    for item in player_records
                ]

                trajectory_metrics[trajectory].append({
                    "first_avg_guesses": mean(
                        item["guesses"]
                        for item in first_half
                    ),

                    "second_avg_guesses": mean(
                        item["guesses"]
                        for item in second_half
                    ),

                    "first_win_rate": safe_rate(
                        sum(
                            item["won"]
                            for item in first_half
                        ),
                        len(first_half),
                    ),

                    "second_win_rate": safe_rate(
                        sum(
                            item["won"]
                            for item in second_half
                        ),
                        len(second_half),
                    ),

                    "first_avg_state": mean(
                        item["performance_state"]
                        for item in first_half
                    ),

                    "second_avg_state": mean(
                        item["performance_state"]
                        for item in second_half
                    ),

                    "state_sd": (
                        pstdev(states)
                        if len(states) > 1
                        else 0.0
                    ),
                })

    # Tổng hợp kết quả.
    total_games = len(games)

    total_wins = sum(
        counts["win"]
        for counts in group_results.values()
    )

    total_losses = total_games - total_wins

    all_dates = [
        game.started_at
        for game in games
    ]

    sorted_game_counts = sorted(player_game_counts)

    median_games = sorted_game_counts[
        len(sorted_game_counts) // 2
    ]

    # Báo cáo tổng quan.
    print(
        "\n========== SYNTHETIC V2.1 RAM PREVIEW =========="
    )

    print(
        f"Seed: {seed} | Players: {len(players)} | "
        f"Games: {total_games}"
    )

    print(
        f"Guesses: {len(guesses)} | Hints: {len(hints)} | "
        f"Wallet transactions: {len(wallet)} | "
        f"Events: {len(events)}"
    )

    print(
        f"Games/player: min={min(player_game_counts)}, "
        f"median={median_games}, "
        f"max={max(player_game_counts)}"
    )

    print(
        f"Date range: {min(all_dates).date()} "
        f"to {max(all_dates).date()}"
    )

    print(
        f"Outcome: wins={total_wins} "
        f"({safe_rate(total_wins, total_games):.1%}), "
        f"losses={total_losses} "
        f"({safe_rate(total_losses, total_games):.1%})"
    )

    print(
        f"Games with Hint: {len(hints)} "
        f"({safe_rate(len(hints), total_games):.1%})"
    )

    print(
        f"Mean hints/player-game: "
        f"{mean(player_hint_rates):.3f}"
    )

    print("\nBy difficulty:")

    for level, counts in difficulty_results.items():

        total = counts["win"] + counts["loss"]

        if total:
            print(
                f"  {level}: games={total:4d} "
                f"win={safe_rate(counts['win'], total):.1%} "
                f"loss={safe_rate(counts['loss'], total):.1%}"
            )
        else:
            print(f"  {level}: games=0")

    print(
        "\nBehavior trajectories:",
        dict(trajectory_results),
    )

    print(
        "Hint styles:",
        dict(hint_style_results),
    )

    print_behavior_report(
        group_metrics,
        trajectory_metrics,
        difficulty_group_metrics,
    )

    print(
        "\nNOTE: Synthetic scenarios only; "
        "not observed human gameplay."
    )

    # Trả dữ liệu về RAM, không ghi vào database.
    return (
        players,
        games,
        guesses,
        events,
        hints,
        wallet,
    )


# ============================================================
# 7. INSERT INTO DATABASE
# ============================================================

def commit_dataset(
    db,
    players,
    games,
    guesses,
    events,
):

    # Insert in foreign-key dependency order.
    db.add_all(players)
    db.flush()

    db.add_all(games)
    db.flush()

    db.add_all(guesses)
    db.add_all(events)

    db.flush()


# ============================================================
# 8. MAIN
# ============================================================

def main():

    parser = argparse.ArgumentParser(
        description=(
            "Create synthetic WordFlow players and games"
        )
    )

    parser.add_argument(
        "--seed",
        type=int,
        default=SEED,
        help="Random seed (default: 42)",
    )

    parser.add_argument(
        "--commit",
        action="store_true",
        help=(
            "Actually insert records into PostgreSQL"
        ),
    )

    args = parser.parse_args()

    with Session(engine) as db:

        if args.commit:

            with db.begin():

                players, games, guesses, events = (
                    build_dataset(
                        db,
                        args.seed,
                    )
                )

                commit_dataset(
                    db,
                    players,
                    games,
                    guesses,
                    events,
                )

            print(
                "\nSUCCESS: Synthetic data committed."
            )

        else:

            # Default mode: no INSERT.
            with db.begin():

                build_dataset(
                    db,
                    args.seed,
                )

            print("\nDRY-RUN COMPLETE.")
            print("Database was not modified.")
            print(
                "Use --commit only after reviewing."
            )


if __name__ == "__main__":
    main()
