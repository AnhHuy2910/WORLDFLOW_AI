
"""Generate a separate, behaviorally varied WordFlow synthetic-v2.1 cohort.

Default is DRY RUN. Nothing is inserted unless --commit is supplied.
This script never updates synthetic-v1 or non-synthetic accounts.

Synthetic scenarios are not observed human gameplay.
Skill is a stable player trait; performance_state changes over time.
"""

import argparse
import random
from collections import Counter
from datetime import datetime, timedelta, timezone
from statistics import mean, pstdev
from uuid import UUID

from argon2 import PasswordHasher
from sqlalchemy import select
from backend.models import (
    Player,
    Solution,
    AllowedGuess,
    Game,
    Guess,
    Event,
    Hint,
    WalletTransaction,
)
from backend.rules import feedback, baseline


SEED = 20261114
SIMULATOR_VERSION = "synthetic-v2.1"
BASE_DATE = datetime(2026, 1, 1, tzinfo=timezone.utc)

PLAYER_GROUPS = {
    "strong": 25,
    "good": 35,
    "average": 25,
    "weak": 15,
}

GAMES_PER_PLAYER = (25, 60)
HINT_COST = 3

PROFILES = {
    "strong": {"skill": 0.76, "guess_speed": 1.00},
    "good": {"skill": 0.61, "guess_speed": 1.08},
    "average": {"skill": 0.46, "guess_speed": 1.16},
    "weak": {"skill": 0.32, "guess_speed": 1.25},
}

TRAJECTORIES = ("improving", "stable", "declining", "volatile")

HINT_STYLES = ("rare", "occasional", "frequent", "dependent", "never")

HINT_BASE = {
    "rare": 0.035,
    "occasional": 0.13,
    "frequent": 0.29,
    "dependent": 0.43,
    "never": 0.0,
}

hasher = PasswordHasher()


def make_uuid(rng):
    return UUID(int=rng.getrandbits(128), version=4)


def clamp(value, low, high):
    return max(low, min(high, value))


def safe_rate(numerator, denominator):
    return numerator / denominator if denominator else 0.0


def make_event(rng, player_id, game_id, event_type, at, payload=None):
    return Event(
        id=make_uuid(rng),
        player_id=player_id,
        game_id=game_id,
        event_type=event_type,
        event_at=at,
        payload_json={
            "schema_version": 1,
            "simulator_version": SIMULATOR_VERSION,
            **(payload or {}),
        },
        source="synthetic",
    )


def load_dictionary(db):
    solutions = db.scalars(
        select(Solution).where(Solution.enabled.is_(True))
    ).all()

    words_by_level = {}

    for solution in solutions:
        word = solution.word.lower()

        if len(word) == 5:
            words_by_level.setdefault(
                solution.difficulty, []
            ).append(solution)

    missing = [
        level
        for level in range(1, 6)
        if not words_by_level.get(level)
    ]

    if missing:
        raise RuntimeError(
            f"No enabled solutions for difficulty levels: {missing}"
        )

    allowed = sorted({
        word.lower()
        for word in db.scalars(select(AllowedGuess.word)).all()
        if isinstance(word, str)
        and len(word) == 5
        and word.isalpha()
    })

    if len(allowed) < 20:
        raise RuntimeError("Allowed-guess dictionary is too small")

    return words_by_level, allowed


def update_performance_state(
    current_state,
    trajectory,
    game_index,
    won,
    rng,
):
    """Update temporary form without changing baseline skill."""

    if trajectory == "improving":
        trajectory_change = 0.010

    elif trajectory == "declining":
        trajectory_change = -0.010

    elif trajectory == "stable":
        trajectory_change = -0.25 * current_state

    else:
        phase = (game_index // 5) % 2
        target = 0.18 if phase == 0 else -0.18
        trajectory_change = 0.45 * (target - current_state)

    outcome_change = 0.008 if won else -0.006

    noise_scale = {
        "improving": 0.006,
        "stable": 0.006,
        "declining": 0.006,
        "volatile": 0.012,
    }[trajectory]

    noise = rng.gauss(0, noise_scale)

    return clamp(
        current_state + trajectory_change + outcome_change + noise,
        -0.35,
        0.35,
    )


def choose_hint(
    rng,
    style,
    loss_streak,
    difficulty,
    performance_state,
):
    # Vẫn tiêu thụ một random draw để giữ nguyên
    # chuỗi random của các hành vi mô phỏng tiếp theo.
    draw = rng.random()

    # Người chơi thuộc nhóm never không bao giờ sử dụng hint.
    if style == "never":
        return False

    probability = HINT_BASE[style]
    probability += min(loss_streak, 3) * 0.065
    probability += max(0, difficulty - 3) * 0.025
    probability += max(0.0, -performance_state) * 0.15

    return draw < clamp(probability, 0.0, 0.78)


def choose_guess(
    rng,
    candidates,
    allowed_words,
    skill,
    performance_state,
    difficulty,
    used_words,
):
    """Choose a guess using only the current belief state."""

    possible_answers = [
        word for word in candidates
        if word not in used_words
    ]

    exploratory_words = [
        word for word in allowed_words
        if word not in used_words
    ]

    if not exploratory_words and not possible_answers:
        return None

    strategic_probability = (
        0.10
        + skill * 0.62
        + performance_state * 0.25
        - max(0, difficulty - 3) * 0.025
    )

    strategic_probability = clamp(
        strategic_probability,
        0.12,
        0.82,
    )

    use_candidates = (
        bool(possible_answers)
        and rng.random() < strategic_probability
    )

    if use_candidates:
        return rng.choice(possible_answers)

    if exploratory_words:
        return rng.choice(exploratory_words)

    return rng.choice(possible_answers)


def build_game(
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
):
    difficulty, policy_reason = baseline(
        history,
        policy="adaptive",
        cold_start=3,
    )

    solution = rng.choice(solutions_by_level[difficulty])
    secret = solution.word.lower()

    profile = PROFILES[group]

    candidates = sorted({
        item.word.lower()
        for item in solutions_by_level[difficulty]
    })

    started_at = next_start + timedelta(
        minutes=rng.randint(0, 600)
    )

    game_id = make_uuid(rng)

    game = Game(
        id=game_id,
        player_id=player.id,
        solution_id=solution.id,
        difficulty=difficulty,
        status="lost",
        started_at=started_at,
        ended_at=None,
        policy_version=SIMULATOR_VERSION,
        model_version=None,
        feature_cutoff_at=started_at,
        request_id=make_uuid(rng),
       decision_json={
            "source": "synthetic",
            "simulator_version": SIMULATOR_VERSION,
            "initial_skill_group": group,
            "skill": round(skill, 4),
            "performance_state": round(performance_state, 4),
            "trajectory": trajectory,
            "hint_style": hint_style,
            "difficulty": difficulty,
            "reason": policy_reason,
            "policy": "adaptive_baseline",
            "history_order": "newest_first",
            "simulation_note": (
                "stable_skill_separate_from_dynamic_performance; "
                "not human gameplay"
            ),
        },
    )

    guesses = []
    events = []
    hints = []
    wallet = []

    events.append(make_event(
        rng,
        player.id,
        game_id,
        "game_started",
        started_at,
        {
            "difficulty": difficulty,
            "initial_skill_group": group,
            "skill": round(skill, 4),
            "performance_state": round(performance_state, 4),
            "trajectory": trajectory,
        },
    ))

    current_time = started_at
    used_words = set()
    previous_feedback = None

    hint_created = False
    won = False
    guess_count = 0

    for guess_index in range(1, 7):

        if (
            guess_index == 2
            and not hint_created
            and previous_feedback is not None
            and choose_hint(
                rng,
                hint_style,
                loss_streak,
                difficulty,
                performance_state,
            )
        ):
            position = next(
                (
                    i for i, color in enumerate(previous_feedback)
                    if color != "green"
                ),
                None,
            )

            if position is not None:
                hint_at = current_time + timedelta(
                    seconds=rng.randint(5, 25)
                )

                hint_key = make_uuid(rng)
                hint_letter = secret[position]

                hints.append(Hint(
                    id=make_uuid(rng),
                    game_id=game_id,
                    type="reveal_letter",
                    cost=HINT_COST,
                    result_json={
                        "position": position,
                        "letter": hint_letter,
                    },
                    idempotency_key=hint_key,
                    created_at=hint_at,
                ))

                wallet.extend([
                    WalletTransaction(
                        id=make_uuid(rng),
                        player_id=player.id,
                        game_id=game_id,
                        amount=HINT_COST,
                        reason="synthetic_hint_budget",
                        idempotency_key=make_uuid(rng),
                        created_at=started_at,
                    ),
                    WalletTransaction(
                        id=make_uuid(rng),
                        player_id=player.id,
                        game_id=game_id,
                        amount=-HINT_COST,
                        reason="hint",
                        idempotency_key=make_uuid(rng),
                        created_at=hint_at,
                    ),
                ])

                events.append(make_event(
                    rng,
                    player.id,
                    game_id,
                    "hint_used",
                    hint_at,
                    {
                        "type": "reveal_letter",
                        "cost": HINT_COST,
                        "position": position,
                    },
                ))

                candidates = [
                    word for word in candidates
                    if word[position] == hint_letter
                ]

                current_time = hint_at
                hint_created = True

        guess_word = choose_guess(
            rng,
            candidates,
            allowed_words,
            skill,
            performance_state,
            difficulty,
            used_words,
        )

        if guess_word is None:
            break

        used_words.add(guess_word)
        guess_count += 1

        base_seconds = int(
            clamp(
                150 * profile["guess_speed"]
                - skill * 45
                - performance_state * 30,
                65,
                230,
            )
        )

        elapsed_ms = rng.randint(
            max(25, base_seconds - 55),
            base_seconds + 95,
        ) * 1000

        current_time += timedelta(milliseconds=elapsed_ms)

        fb = feedback(secret, guess_word)

        guess_id = make_uuid(rng)

        guesses.append(Guess(
            id=guess_id,
            game_id=game_id,
            guess_index=guess_index,
            guess_word=guess_word,
            feedback=fb,
            elapsed_ms=elapsed_ms,
            request_id=make_uuid(rng),
            created_at=current_time,
        ))

        events.append(make_event(
            rng,
            player.id,
            game_id,
            "guess_submitted",
            current_time,
            {
                "guess_id": str(guess_id),
                "guess_index": guess_index,
                "guess_word": guess_word,
                "feedback": fb,
                "elapsed_ms": elapsed_ms,
            },
        ))

        if guess_word == secret:
            won = True
            break

        previous_feedback = fb

        candidates = [
            word for word in candidates
            if word != guess_word
            and feedback(word, guess_word) == fb
        ]

    game.status = "won" if won else "lost"
    game.ended_at = current_time

    events.append(make_event(
        rng,
        player.id,
        game_id,
        "game_won" if won else "game_lost",
        game.ended_at,
        {
            "guess_count": guess_count,
            "status": game.status,
        },
    ))

    return (
        game,
        guesses,
        events,
        hints,
        wallet,
        won,
        difficulty,
        guess_count,
    )


def print_behavior_report(
    group_metrics,
    trajectory_metrics,
    difficulty_group_metrics,
):
    print("\n========== BEHAVIOR QUALITY REPORT ==========")

    print("\nBy starting skill group:")

    for group in PLAYER_GROUPS:
        values = group_metrics[group]
        games = values["games"]

        print(
            f"  {group:8s} "
            f"games={games:4d} "
            f"win={safe_rate(values['wins'], games):.1%} "
            f"avg_guesses={safe_rate(values['guesses'], games):.2f} "
            f"hint_rate={safe_rate(values['hinted_games'], games):.1%}"
        )

    print("\nBy behavior trajectory:")

    for trajectory in TRAJECTORIES:
        players = trajectory_metrics[trajectory]

        if not players:
            print(f"  {trajectory:10s} no players")
            continue

        first_guesses = mean(
            item["first_avg_guesses"] for item in players
        )
        second_guesses = mean(
            item["second_avg_guesses"] for item in players
        )
        first_win = mean(
            item["first_win_rate"] for item in players
        )
        second_win = mean(
            item["second_win_rate"] for item in players
        )
        first_state = mean(
            item["first_avg_state"] for item in players
        )
        second_state = mean(
            item["second_avg_state"] for item in players
        )
        state_volatility = mean(
            item["state_sd"] for item in players
        )

        print(
            f"  {trajectory:10s} "
            f"players={len(players):2d} "
            f"guesses={first_guesses:.2f}->{second_guesses:.2f} "
            f"win={first_win:.1%}->{second_win:.1%} "
            f"state={first_state:+.3f}->{second_state:+.3f} "
            f"state_sd={state_volatility:.3f}"
        )

    print("\nDifficulty x starting skill group:")

    for group in PLAYER_GROUPS:
        print(f"  {group}:")

        for level in range(1, 6):
            values = difficulty_group_metrics[group][level]
            games = values["games"]

            if games:
                print(
                    f"    difficulty={level}: "
                    f"games={games:3d} "
                    f"win={safe_rate(values['wins'], games):.1%} "
                    f"avg_guesses={safe_rate(values['guesses'], games):.2f}"
                )

    print(
        "\nInterpretation: synthetic scenarios only; "
        "not measured human behavior."
    )



def build_dataset(db, seed, check_existing=True):
    rng = random.Random(seed)

    solutions_by_level, allowed_words = load_dictionary(db)

    # Chỉ kiểm tra tài khoản cũ khi check_existing=True.
    # Khi thử nghiệm RAM, truyền check_existing=False.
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

    # Chia đều 4 trajectory: mỗi loại 25 người.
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
                        item["guesses"] for item in first_half
                    ),
                    "second_avg_guesses": mean(
                        item["guesses"] for item in second_half
                    ),
                    "first_win_rate": safe_rate(
                        sum(item["won"] for item in first_half),
                        len(first_half),
                    ),
                    "second_win_rate": safe_rate(
                        sum(item["won"] for item in second_half),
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
                        pstdev(states) if len(states) > 1 else 0.0
                    ),
                })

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

    print("\n========== SYNTHETIC V2.1 DRY-RUN PREVIEW ==========")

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

    print("\nBehavior trajectories:", dict(trajectory_results))
    print("Hint styles:", dict(hint_style_results))

    print_behavior_report(
        group_metrics,
        trajectory_metrics,
        difficulty_group_metrics,
    )

    print("\nNOTE: Synthetic scenarios only; not observed human gameplay.")

    return (
        players,
        games,
        guesses,
        events,
        hints,
        wallet,
    )



def validate_dataset(db, players, games, guesses, events, hints, wallet):
    """Run integrity checks before inserting any synthetic-v2.1 records."""
    from collections import defaultdict

    errors = []

    def require(condition, message):
        if not condition:
            errors.append(message)

    def all_unique(items, field):
        values = [getattr(item, field) for item in items]
        return (
            all(value is not None for value in values)
            and len(values) == len(set(values))
        )

    # Players and cohort composition.
    require(len(players) == 100, f"Expected 100 players, got {len(players)}")
    for field, items in (
        ("id", players), ("username", players),
        ("id", games), ("id", guesses), ("id", events),
        ("id", hints), ("id", wallet),
        ("idempotency_key", hints), ("idempotency_key", wallet),
    ):
        require(
            all_unique(items, field),
            f"Missing or duplicate {field} in {items[0].__class__.__name__ if items else 'empty collection'}",
        )

    player_ids = {p.id for p in players}
    require(
        all(p.username.startswith("sim_v2_") for p in players),
        "A generated username does not start with sim_v2_",
    )

    games_by_id = {g.id: g for g in games}
    games_by_player = defaultdict(list)
    guesses_by_game = defaultdict(list)
    events_by_game = defaultdict(list)
    hints_by_game = defaultdict(list)
    wallet_by_game = defaultdict(list)

    for g in games:
        games_by_player[g.player_id].append(g)
        require(g.player_id in player_ids, f"Game {g.id}: unknown player")

    group_by_player = {}
    trajectory_by_player = {}

    for p in players:
        player_games = games_by_player[p.id]
        require(
            25 <= len(player_games) <= 60,
            f"{p.username}: invalid game count {len(player_games)}",
        )
        if not player_games:
            continue

        first = player_games[0].decision_json or {}
        group = first.get("initial_skill_group")
        trajectory = first.get("trajectory")
        hint_style = first.get("hint_style")
        group_by_player[p.id] = group
        trajectory_by_player[p.id] = trajectory

        require(
            hint_style in HINT_STYLES,
            f"{p.username}: invalid or missing hint_style {hint_style!r}",
        )

        for g in player_games:
            d = g.decision_json or {}
            require(
                d.get("source") == "synthetic",
                f"Game {g.id}: non-synthetic decision source",
            )
            require(
                d.get("simulator_version") == SIMULATOR_VERSION,
                f"Game {g.id}: simulator version mismatch",
            )
            require(
                d.get("initial_skill_group") == group,
                f"Game {g.id}: skill group changed",
            )
            require(
                d.get("trajectory") == trajectory,
                f"Game {g.id}: trajectory changed",
            )
            require(
                d.get("hint_style") == hint_style,
                f"Game {g.id}: hint_style changed or missing",
            )
            require(
                d.get("difficulty") == g.difficulty,
                f"Game {g.id}: decision difficulty mismatch",
            )
            require(
                1 <= g.difficulty <= 5,
                f"Game {g.id}: difficulty outside 1-5",
            )
            require(
                g.feature_cutoff_at == g.started_at,
                f"Game {g.id}: feature cutoff mismatch",
            )

    group_counts = Counter(group_by_player.values())
    trajectory_counts = Counter(trajectory_by_player.values())

    require(
        group_counts == Counter({
            "strong": 25,
            "good": 35,
            "average": 25,
            "weak": 15,
        }),
        f"Skill group distribution mismatch: {dict(group_counts)}",
    )
    require(
        trajectory_counts == Counter({
            "improving": 25,
            "stable": 25,
            "declining": 25,
            "volatile": 25,
        }),
        f"Trajectory distribution mismatch: {dict(trajectory_counts)}",
    )

    # Dictionaries used to verify solutions and guesses.
    solutions = {
        s.id: s for s in db.scalars(select(Solution)).all()
    }
    allowed_words = {
        w.lower() for w in db.scalars(select(AllowedGuess.word)).all()
    }

    for guess in guesses:
        guesses_by_game[guess.game_id].append(guess)
        require(
            guess.game_id in games_by_id,
            f"Guess {guess.id}: unknown game",
        )
        require(
            guess.guess_word.lower() in allowed_words,
            f"Guess {guess.id}: word not in allowed dictionary",
        )
        require(
            guess.elapsed_ms >= 0,
            f"Guess {guess.id}: negative elapsed_ms",
        )

    # Game outcomes, chronology, and Wordle feedback.
    for g in games:
        rows = sorted(
            guesses_by_game[g.id],
            key=lambda x: x.guess_index,
        )
        solution = solutions.get(g.solution_id)

        require(solution is not None, f"Game {g.id}: missing solution")
        require(
            g.status in ("won", "lost"),
            f"Game {g.id}: invalid status {g.status}",
        )
        require(g.ended_at is not None, f"Game {g.id}: missing end time")
        require(
            1 <= len(rows) <= 6,
            f"Game {g.id}: invalid guess count {len(rows)}",
        )
        require(
            [x.guess_index for x in rows] == list(range(1, len(rows) + 1)),
            f"Game {g.id}: guess indices not contiguous",
        )

        if g.ended_at is not None:
            require(
                g.ended_at >= g.started_at,
                f"Game {g.id}: end precedes start",
            )

        previous_time = g.started_at
        for row in rows:
            require(
                row.created_at >= previous_time,
                f"Game {g.id}: guess timestamps out of order",
            )
            if g.ended_at is not None:
                require(
                    row.created_at <= g.ended_at,
                    f"Game {g.id}: guess after game end",
                )
            previous_time = row.created_at

            if solution is not None:
                require(
                    solution.enabled,
                    f"Game {g.id}: solution disabled",
                )
                require(
                    solution.difficulty == g.difficulty,
                    f"Game {g.id}: solution difficulty mismatch",
                )
                require(
                    row.feedback == feedback(
                        solution.word.lower(),
                        row.guess_word.lower(),
                    ),
                    f"Game {g.id}: feedback mismatch at guess {row.guess_index}",
                )

        if solution is not None and rows:
            guessed_solution = (
                rows[-1].guess_word.lower() == solution.word.lower()
            )
            require(
                (g.status == "won") == guessed_solution,
                f"Game {g.id}: status disagrees with final guess",
            )

    # Events: ownership, schema, timestamps, and guess matching.
    for e in events:
        require(e.player_id in player_ids, f"Event {e.id}: unknown player")
        require(e.game_id in games_by_id, f"Event {e.id}: unknown game")
        require(
            e.source == "synthetic",
            f"Event {e.id}: source is not synthetic",
        )

        payload = e.payload_json or {}
        require(
            payload.get("schema_version") == 1,
            f"Event {e.id}: invalid schema version",
        )
        require(
            payload.get("simulator_version") == SIMULATOR_VERSION,
            f"Event {e.id}: simulator version mismatch",
        )

        if e.game_id in games_by_id:
            g = games_by_id[e.game_id]
            events_by_game[e.game_id].append(e)
            require(
                e.player_id == g.player_id,
                f"Event {e.id}: player/game mismatch",
            )
            require(
                g.ended_at is not None
                and g.started_at <= e.event_at <= g.ended_at,
                f"Event {e.id}: timestamp outside game",
            )

    for g in games:
        erows = events_by_game[g.id]
        grows = guesses_by_game[g.id]

        starts = [
            e for e in erows
            if e.event_type == "game_started"
        ]
        ends = [
            e for e in erows
            if e.event_type in ("game_won", "game_lost")
        ]
        guess_events = [
            e for e in erows
            if e.event_type == "guess_submitted"
        ]

        require(
            len(starts) == 1,
            f"Game {g.id}: expected one start event",
        )
        require(
            len(ends) == 1,
            f"Game {g.id}: expected one terminal event",
        )
        require(
            len(guess_events) == len(grows),
            f"Game {g.id}: guess/event count mismatch",
        )

        if starts:
            require(
                starts[0].event_at == g.started_at,
                f"Game {g.id}: start event timestamp mismatch",
            )

        if ends:
            terminal = ends[0]
            payload = terminal.payload_json or {}

            require(
                terminal.event_type == f"game_{g.status}",
                f"Game {g.id}: terminal event mismatch",
            )
            require(
                terminal.event_at == g.ended_at,
                f"Game {g.id}: terminal timestamp mismatch",
            )
            require(
                payload.get("status") == g.status,
                f"Game {g.id}: terminal payload status mismatch",
            )
            require(
                payload.get("guess_count") == len(grows),
                f"Game {g.id}: terminal payload guess count mismatch",
            )

        expected = {
            str(row.id): row
            for row in grows
        }
        seen = set()

        for event in guess_events:
            payload = event.payload_json or {}
            guess_id = payload.get("guess_id")
            row = expected.get(guess_id)

            require(
                row is not None,
                f"Game {g.id}: unmatched guess event",
            )
            require(
                guess_id not in seen,
                f"Game {g.id}: duplicate guess event",
            )
            seen.add(guess_id)

            if row is not None:
                require(
                    payload.get("guess_index") == row.guess_index,
                    f"Game {g.id}: event guess index mismatch",
                )
                require(
                    payload.get("guess_word") == row.guess_word,
                    f"Game {g.id}: event guess word mismatch",
                )
                require(
                    payload.get("feedback") == row.feedback,
                    f"Game {g.id}: event feedback mismatch",
                )
                require(
                    payload.get("elapsed_ms") == row.elapsed_ms,
                    f"Game {g.id}: event duration mismatch",
                )
                require(
                    event.event_at == row.created_at,
                    f"Game {g.id}: guess event timestamp mismatch",
                )

        require(
            seen == set(expected),
            f"Game {g.id}: missing guess event",
        )

    # Hint rows and their revealed letters.
    for h in hints:
        hints_by_game[h.game_id].append(h)

        require(h.game_id in games_by_id, f"Hint {h.id}: unknown game")
        require(h.type == "reveal_letter", f"Hint {h.id}: invalid type")
        require(h.cost == HINT_COST, f"Hint {h.id}: invalid cost")

        g = games_by_id.get(h.game_id)
        if g is None:
            continue

        s = solutions.get(g.solution_id)
        result = h.result_json or {}
        position = result.get("position")

        require(
            isinstance(position, int) and 0 <= position < 5,
            f"Hint {h.id}: invalid position",
        )

        first_guesses = sorted(
            guesses_by_game[h.game_id],
            key=lambda x: x.guess_index,
        )
        require(
            bool(first_guesses),
            f"Hint {h.id}: no preceding guess",
        )

        if first_guesses and isinstance(position, int) and 0 <= position < 5:
            require(
                len(first_guesses[0].feedback) == 5,
                f"Hint {h.id}: invalid first-guess feedback length",
            )
            if len(first_guesses[0].feedback) == 5:
                require(
                    first_guesses[0].feedback[position] != "green",
                    f"Hint {h.id}: position was already green",
                )
            require(
                h.created_at >= first_guesses[0].created_at,
                f"Hint {h.id}: hint precedes first guess",
            )

        if s is not None and isinstance(position, int) and 0 <= position < 5:
            require(
                result.get("letter") == s.word.lower()[position],
                f"Hint {h.id}: revealed letter mismatch",
            )

        require(
            g.ended_at is not None
            and g.started_at <= h.created_at <= g.ended_at,
            f"Hint {h.id}: timestamp outside game",
        )

    for game_id, rows in hints_by_game.items():
        require(
            len(rows) == 1,
            f"Game {game_id}: more than one hint",
        )

    # Wallet: exactly one budget credit and one matching debit per hint.
    for tx in wallet:
        require(tx.player_id in player_ids, f"Wallet {tx.id}: unknown player")
        require(tx.game_id in games_by_id, f"Wallet {tx.id}: unknown game")

        if tx.game_id in games_by_id:
            wallet_by_game[tx.game_id].append(tx)
            require(
                tx.player_id == games_by_id[tx.game_id].player_id,
                f"Wallet {tx.id}: player/game mismatch",
            )

    for g in games:
        hrows = hints_by_game[g.id]
        txrows = wallet_by_game[g.id]

        if not hrows:
            require(
                not txrows,
                f"Game {g.id}: wallet entries without hint",
            )
            continue

        credits = [
            tx for tx in txrows
            if tx.reason == "synthetic_hint_budget"
        ]
        debits = [
            tx for tx in txrows
            if tx.reason == "hint"
        ]

        require(
            len(txrows) == 2
            and len(credits) == 1
            and len(debits) == 1,
            f"Game {g.id}: expected exactly one hint credit and debit",
        )

        if len(hrows) == len(credits) == len(debits) == 1:
            cost = hrows[0].cost

            require(
                credits[0].amount == cost,
                f"Game {g.id}: hint budget credit mismatch",
            )
            require(
                debits[0].amount == -cost,
                f"Game {g.id}: hint debit mismatch",
            )
            require(
                credits[0].amount + debits[0].amount == 0,
                f"Game {g.id}: hint wallet does not balance",
            )
            require(
                credits[0].created_at == g.started_at,
                f"Game {g.id}: budget timestamp mismatch",
            )
            require(
                debits[0].created_at == hrows[0].created_at,
                f"Game {g.id}: debit timestamp mismatch",
            )

    # Every Hint must have exactly one matching hint_used event.
    for g in games:
        hrows = hints_by_game[g.id]
        hint_events = [
            e for e in events_by_game[g.id]
            if e.event_type == "hint_used"
        ]

        require(
            len(hint_events) == len(hrows),
            f"Game {g.id}: hint/event count mismatch",
        )

        if len(hrows) == len(hint_events) == 1:
            h = hrows[0]
            event = hint_events[0]
            result = h.result_json or {}
            payload = event.payload_json or {}

            require(
                payload.get("type") == h.type,
                f"Game {g.id}: hint event type mismatch",
            )
            require(
                payload.get("cost") == h.cost,
                f"Game {g.id}: hint event cost mismatch",
            )
            require(
                payload.get("position") == result.get("position"),
                f"Game {g.id}: hint event position mismatch",
            )
            require(
                event.event_at == h.created_at,
                f"Game {g.id}: hint event timestamp mismatch",
            )

    print("\n========== SYNTHETIC V2.1 INTEGRITY VALIDATION ==========")
    print(f"Players: {len(players)} | Games: {len(games)}")
    print(f"Guesses: {len(guesses)} | Hints: {len(hints)}")
    print(f"Wallet transactions: {len(wallet)} | Events: {len(events)}")
    print("Skill groups:", dict(group_counts))
    print("Trajectories:", dict(trajectory_counts))

    if errors:
        print(f"\nVALIDATION FAILED: {len(errors)} issue(s)")
        for number, message in enumerate(errors[:50], 1):
            print(f"{number}. {message}")
        if len(errors) > 50:
            print(f"... and {len(errors) - 50} more issue(s)")

        raise ValueError(
            "Synthetic-v2.1 validation failed; commit aborted."
        )

    print("\nVALIDATION PASSED: all integrity checks succeeded.")


def commit_dataset(
    db,
    players,
    games,
    guesses,
    events,
    hints,
    wallet,
):
    db.add_all(players)
    db.flush()

    db.add_all(games)
    db.flush()

    db.add_all(guesses)
    db.add_all(hints)
    db.add_all(wallet)
    db.add_all(events)

    db.flush()


def main():
    # Keep database construction inside the legacy database entrypoint. Pure
    # offline callers may import the V2.1 generator without loading settings,
    # reading .env, or constructing an application engine.
    from sqlalchemy.orm import Session

    from backend.db import engine

    parser = argparse.ArgumentParser(
        description="Generate a separate WordFlow synthetic-v2.1 cohort"
    )

    parser.add_argument(
        "--seed",
        type=int,
        default=SEED,
    )

    parser.add_argument(
        "--commit",
        action="store_true",
        help="Insert synthetic-v2.1 rows into PostgreSQL",
    )

    args = parser.parse_args()

    with Session(engine) as db:

        if args.commit:
            with db.begin():
                records = build_dataset(db, args.seed)
                validate_dataset(db, *records)
                commit_dataset(db, *records)

            print(
                "\nSUCCESS: synthetic-v2.1 committed. "
                "Existing cohorts were not updated."
            )

        else:
            with db.begin():
                records = build_dataset(db, args.seed)
                validate_dataset(db, *records)

            print("\nDRY RUN COMPLETE: database was not modified.")
            print("Integrity validation passed; no rows were inserted.")


if __name__ == "__main__":
    main()
