"""Fail-closed, consent-scoped KMeans features for explicitly marked games.

This module performs no artifact loading. It selects only server-marked real
Journey games and builds complete, non-overlapping ten-game windows entirely
in memory. Raw guesses, feedback, solutions, and identifiers are never returned
from the feature builder.
"""

from collections import defaultdict
from datetime import datetime
from math import isfinite
from statistics import mean, pstdev
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.models import (
    ConsentHistoryCoverage,
    Game,
    Guess,
    Hint,
    Player,
    PlayerConsentHistory,
)

KMEANS_FEATURES = (
    "win_rate",
    "avg_guesses",
    "guess_variability",
    "avg_guess_time_ms",
    "hint_game_rate",
)
WINDOW_SIZE = 10
_REAL_GAME_POLICIES = frozenset({"journey-v1", "kmeans-personalization-v2"})


def aggregate_kmeans_features(
    statuses: list[str],
    guess_counts: list[int],
    per_game_times: list[float],
    hint_counts: list[int],
    difficulties: list[float],
) -> dict[str, float]:
    """Shared V2 window formulas; input order is the artifact feature order."""
    size = len(statuses)
    if (
        size <= 0
        or len(guess_counts) != size
        or len(hint_counts) != size
        or len(difficulties) != size
    ):
        raise ValueError("KMeans V2 features require a complete game window")
    return {
        "win_rate": sum(status == "won" for status in statuses) / size,
        "avg_guesses": mean(guess_counts),
        "guess_variability": pstdev(guess_counts),
        "avg_guess_time_ms": mean(per_game_times) if per_game_times else 0.0,
        "hint_game_rate": sum(count > 0 for count in hint_counts) / size,
        "avg_difficulty": mean(difficulties),
        "difficulty_variability": pstdev(difficulties),
    }


def _aware(value: Any) -> bool:
    if not isinstance(value, datetime) or value.tzinfo is None:
        return False
    try:
        return value.utcoffset() is not None
    except Exception:
        return False


def classify_player_provenance(settings: Any, player: Player) -> str:
    """Classify only from explicit deployment/player markers; default unknown."""
    if settings.analytics_source_namespace == "synthetic" or player.experiment_group == "synthetic":
        return "synthetic"
    if settings.environment == "test" or settings.analytics_source_namespace == "browser_test":
        return "browser_test"
    if (
        settings.environment == "production"
        and settings.analytics_source_namespace == "production"
        and player.is_guest is False
        and player.experiment_group is None
    ):
        return "real"
    return "unknown"


def product_personalization_consent_start(
    db: Session,
    player_id: UUID,
    *,
    cutoff: datetime,
    expected_policy_version: str,
) -> datetime | None:
    """Return the current valid grant time at cutoff, otherwise fail closed."""
    if not _aware(cutoff) or not isinstance(expected_policy_version, str) or not expected_policy_version.strip():
        return None

    coverage = db.scalar(
        select(ConsentHistoryCoverage).where(
            ConsentHistoryCoverage.player_id == player_id,
            ConsentHistoryCoverage.purpose == "product_personalization",
        )
    )
    if (
        coverage is None
        or coverage.coverage_status != "complete"
        or not _aware(coverage.history_complete_from)
        or coverage.history_complete_from > cutoff
    ):
        return None

    latest = db.scalar(
        select(PlayerConsentHistory)
        .where(
            PlayerConsentHistory.player_id == player_id,
            PlayerConsentHistory.purpose == "product_personalization",
            PlayerConsentHistory.effective_at <= cutoff,
            PlayerConsentHistory.recorded_at <= cutoff,
            PlayerConsentHistory.effective_at >= coverage.history_complete_from,
        )
        .order_by(
            PlayerConsentHistory.effective_at.desc(),
            PlayerConsentHistory.event_sequence.desc(),
        )
        .limit(1)
    )
    if (
        latest is None
        or latest.status != "granted"
        or latest.record_origin != "user_action"
        or latest.policy_version != expected_policy_version
        or not _aware(latest.effective_at)
    ):
        return None
    return latest.effective_at


def _make_windows(
    games: list[dict[str, Any]],
    guesses_by_game: dict[UUID, list[tuple[int | None, datetime]]],
    hints_by_game: dict[UUID, list[tuple[str, int, datetime]]],
    *,
    consent_at: datetime,
    cutoff: datetime,
    window_size: int,
) -> list[dict[str, Any]]:
    valid_games = []
    for game in games:
        started_at = game["started_at"]
        ended_at = game["ended_at"]
        game_id = game["id"]
        if (
            game["status"] not in {"won", "lost"}
            or type(game["difficulty"]) is not int
            or not 1 <= game["difficulty"] <= 5
            or not _aware(started_at)
            or not _aware(ended_at)
            or started_at <= consent_at
            or ended_at >= cutoff
            or ended_at < started_at
        ):
            continue

        game_guesses = guesses_by_game.get(game_id, [])
        game_hints = hints_by_game.get(game_id, [])
        if not 1 <= len(game_guesses) <= 6 or len(game_hints) > 1:
            continue
        if any(
            not _aware(created_at)
            or created_at < started_at
            or created_at > cutoff
            or created_at > ended_at
            or (
                elapsed_ms is not None
                and (
                    type(elapsed_ms) is not int
                    or not 0 <= elapsed_ms <= 86_400_000
                )
            )
            for elapsed_ms, created_at in game_guesses
        ):
            continue
        if any(
            not _aware(created_at)
            or created_at < started_at
            or created_at > cutoff
            or created_at > ended_at
            or hint_type != "reveal_letter"
            or cost != 0
            for hint_type, cost, created_at in game_hints
        ):
            continue
        valid_games.append(game)

    valid_games.sort(key=lambda game: (game["started_at"], str(game["id"])))
    windows = []
    for start in range(0, len(valid_games) - window_size + 1, window_size):
        window = valid_games[start : start + window_size]
        guess_counts = [len(guesses_by_game[game["id"]]) for game in window]
        per_game_times = []
        for game in window:
            elapsed_values = [
                float(elapsed)
                for elapsed, _ in guesses_by_game[game["id"]]
                if elapsed is not None
            ]
            if elapsed_values:
                per_game_times.append(mean(elapsed_values))
        hint_counts = [len(hints_by_game.get(game["id"], [])) for game in window]
        features = aggregate_kmeans_features(
            [game["status"] for game in window],
            guess_counts,
            per_game_times,
            hint_counts,
            [game["difficulty"] for game in window],
        )
        if not all(isfinite(float(features[name])) for name in KMEANS_FEATURES):
            continue
        windows.append({
            "window_start": start + 1,
            "window_end": start + window_size,
            "features": features,
        })
    return windows


def build_real_player_feature_windows(
    db: Session,
    player_id: UUID,
    *,
    consent_at: datetime,
    cutoff: datetime,
    window_size: int = WINDOW_SIZE,
) -> list[dict[str, Any]]:
    """Build KMeans V2-compatible windows from post-consent real games only."""
    if (
        not _aware(consent_at)
        or not _aware(cutoff)
        or consent_at > cutoff
        or type(window_size) is not int
        or window_size != WINDOW_SIZE
    ):
        return []

    # Join and require the explicit server-written provenance marker. Absence
    # of simulator_version is deliberately not treated as proof of real data.
    rows = db.execute(
        select(
            Game.id,
            Game.difficulty,
            Game.status,
            Game.started_at,
            Game.ended_at,
        )
        .join(Player, Player.id == Game.player_id)
        .where(
            Game.player_id == player_id,
            Player.is_guest.is_(False),
            Player.experiment_group.is_(None),
            Game.status.in_(("won", "lost")),
            Game.started_at > consent_at,
            Game.ended_at.is_not(None),
            Game.ended_at < cutoff,
            Game.policy_version.in_(tuple(_REAL_GAME_POLICIES)),
            Game.decision_json["mode"].as_string() == "journey",
            Game.decision_json["data_provenance"].as_string() == "real",
            Game.decision_json["simulator_version"].as_string().is_(None),
        )
        .order_by(Game.started_at, Game.id)
    ).all()
    if len(rows) < window_size:
        return []

    game_rows = [
        {
            "id": row.id,
            "difficulty": row.difficulty,
            "status": row.status,
            "started_at": row.started_at,
            "ended_at": row.ended_at,
        }
        for row in rows
    ]
    game_ids = [row["id"] for row in game_rows]
    guesses_by_game: dict[UUID, list[tuple[int | None, datetime]]] = defaultdict(list)
    hints_by_game: dict[UUID, list[tuple[str, int, datetime]]] = defaultdict(list)
    guess_rows = db.execute(
        select(Guess.game_id, Guess.elapsed_ms, Guess.created_at).where(
            Guess.game_id.in_(game_ids)
        )
    ).all()
    for row in guess_rows:
        guesses_by_game[row.game_id].append((row.elapsed_ms, row.created_at))
    hint_rows = db.execute(
        select(Hint.game_id, Hint.type, Hint.cost, Hint.created_at).where(
            Hint.game_id.in_(game_ids)
        )
    ).all()
    for row in hint_rows:
        hints_by_game[row.game_id].append((row.type, row.cost, row.created_at))

    return _make_windows(
        game_rows,
        guesses_by_game,
        hints_by_game,
        consent_at=consent_at,
        cutoff=cutoff,
        window_size=window_size,
    )
