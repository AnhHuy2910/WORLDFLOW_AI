"""PostgreSQL-backed Phase 6 consent/provenance integration coverage.

All rows created here are disposable test fixtures in the UUID schema supplied
by tests/conftest.py. The explicit ``real`` provenance marker exercises the
production query contract only; these fixtures are not real-player evidence.
"""

from datetime import timedelta
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.models import (
    ConsentHistoryCoverage,
    Game,
    Guess,
    Hint,
    Player,
    PlayerConsentHistory,
    Solution,
    utcnow,
)
from backend.services.personalization import PersonalizationService
from backend.services.real_personalization import (
    build_real_player_feature_windows,
    product_personalization_consent_start,
)


def _new_player(db, *, username_suffix):
    player = Player(
        username=f"p6test_{username_suffix}",
        password_hash="test-only-not-a-real-password-hash",
        is_guest=False,
        experiment_group=None,
    )
    db.add(player)
    db.flush()
    return player


def _consent_event(
    db,
    *,
    player_id,
    purpose,
    status,
    policy_version,
    effective_at,
    event_sequence,
    withdraws_consent_id=None,
):
    event = PlayerConsentHistory(
        player_id=player_id,
        purpose=purpose,
        status=status,
        policy_version=policy_version,
        effective_at=effective_at,
        recorded_at=effective_at,
        request_id=uuid4(),
        record_origin="user_action",
        event_sequence=event_sequence,
        withdraws_consent_id=withdraws_consent_id,
        withdraws_consent_status=("granted" if withdraws_consent_id else None),
    )
    db.add(event)
    db.flush()
    return event


def _add_game(
    db,
    *,
    player_id,
    solution_id,
    started_at,
    ended_at,
    status="won",
    provenance="real",
    simulator_version=None,
    guess_created_at=None,
    include_hint=False,
):
    game = Game(
        player_id=player_id,
        journey_id=None,
        solution_id=solution_id,
        difficulty=3,
        status=status,
        started_at=started_at,
        ended_at=ended_at,
        policy_version="journey-v1",
        model_version=None,
        feature_cutoff_at=ended_at or started_at,
        request_id=uuid4(),
        decision_json={
            "mode": "journey",
            "data_provenance": provenance,
            "simulator_version": simulator_version,
        },
    )
    db.add(game)
    db.flush()
    if status in {"won", "lost"}:
        db.add(Guess(
            game_id=game.id,
            guess_index=1,
            guess_word="xxxxx",
            feedback=["gray"] * 5,
            elapsed_ms=250,
            request_id=uuid4(),
            created_at=guess_created_at or (ended_at - timedelta(seconds=1)),
        ))
        if include_hint:
            db.add(Hint(
                game_id=game.id,
                type="reveal_letter",
                cost=0,
                result_json={"position": 0, "letter": "x"},
                idempotency_key=uuid4(),
                created_at=ended_at - timedelta(seconds=2),
            ))
    return game


def test_postgres_real_consent_regrant_provenance_cutoff_and_kmeans(database):
    cutoff = utcnow()
    old_grant_at = cutoff - timedelta(hours=10)
    withdrawal_at = cutoff - timedelta(hours=8)
    current_grant_at = cutoff - timedelta(hours=6)

    with Session(database) as db, db.begin():
        player = _new_player(db, username_suffix=uuid4().hex[:16])
        db.add(ConsentHistoryCoverage(
            player_id=player.id,
            purpose="product_personalization",
            history_complete_from=cutoff - timedelta(hours=12),
            coverage_status="complete",
        ))
        db.flush()
        old_grant = _consent_event(
            db,
            player_id=player.id,
            purpose="product_personalization",
            status="granted",
            policy_version="product-personalization-v1",
            effective_at=old_grant_at,
            event_sequence=1,
        )
        _consent_event(
            db,
            player_id=player.id,
            purpose="product_personalization",
            status="withdrawn",
            policy_version="product-personalization-v1",
            effective_at=withdrawal_at,
            event_sequence=2,
            withdraws_consent_id=old_grant.consent_id,
        )
        current_grant = _consent_event(
            db,
            player_id=player.id,
            purpose="product_personalization",
            status="granted",
            policy_version="product-personalization-v1",
            effective_at=current_grant_at,
            event_sequence=3,
        )
        solution = Solution(
            word="apple", difficulty=3, enabled=True, frequency_score=None
        )
        db.add(solution)
        db.flush()
        player_id, solution_id = player.id, solution.id
        current_grant_id = current_grant.consent_id

        # Nine post-regrant games are insufficient for a KMeans window.
        for index in range(9):
            started = current_grant_at + timedelta(minutes=2 + index * 3)
            ended = started + timedelta(minutes=1)
            _add_game(
                db,
                player_id=player_id,
                solution_id=solution_id,
                started_at=started,
                ended_at=ended,
                include_hint=index == 0,
            )

    with Session(database) as db:
        grant_at = product_personalization_consent_start(
            db,
            player_id,
            cutoff=cutoff,
            expected_policy_version="product-personalization-v1",
        )
        assert grant_at == current_grant_at
        assert build_real_player_feature_windows(
            db, player_id, consent_at=grant_at, cutoff=cutoff
        ) == []

    with Session(database) as db, db.begin():
        tenth_start = current_grant_at + timedelta(minutes=32)
        tenth_end = tenth_start + timedelta(minutes=1)
        _add_game(
            db,
            player_id=player_id,
            solution_id=solution_id,
            started_at=tenth_start,
            ended_at=tenth_end,
        )
        # These rows exercise actual PostgreSQL JSON and timestamp predicates.
        _add_game(
            db,
            player_id=player_id,
            solution_id=solution_id,
            started_at=current_grant_at - timedelta(minutes=2),
            ended_at=current_grant_at - timedelta(minutes=1),
        )
        _add_game(
            db,
            player_id=player_id,
            solution_id=solution_id,
            started_at=cutoff - timedelta(minutes=2),
            ended_at=cutoff,
        )
        _add_game(
            db,
            player_id=player_id,
            solution_id=solution_id,
            started_at=cutoff - timedelta(minutes=2),
            ended_at=cutoff + timedelta(seconds=1),
        )
        _add_game(
            db,
            player_id=player_id,
            solution_id=solution_id,
            started_at=current_grant_at + timedelta(minutes=40),
            ended_at=current_grant_at + timedelta(minutes=41),
            provenance="unknown",
        )
        _add_game(
            db,
            player_id=player_id,
            solution_id=solution_id,
            started_at=current_grant_at + timedelta(minutes=42),
            ended_at=current_grant_at + timedelta(minutes=43),
            provenance="synthetic",
            simulator_version="synthetic-v2.1",
        )
        _add_game(
            db,
            player_id=player_id,
            solution_id=solution_id,
            started_at=current_grant_at + timedelta(minutes=44),
            ended_at=current_grant_at + timedelta(minutes=45),
            guess_created_at=current_grant_at + timedelta(minutes=43),
        )
        _add_game(
            db,
            player_id=player_id,
            solution_id=solution_id,
            started_at=current_grant_at + timedelta(minutes=46),
            ended_at=None,
            status="active",
        )

    with Session(database) as db:
        windows = build_real_player_feature_windows(
            db,
            player_id,
            consent_at=current_grant_at,
            cutoff=cutoff,
        )
        assert len(windows) == 1
        assert (windows[0]["window_start"], windows[0]["window_end"]) == (1, 10)
        assert windows[0]["features"]["hint_game_rate"] == 0.1
        prediction = PersonalizationService().predict_stable_cluster(windows)
        assert prediction["model_version"]
        assert prediction["hint_strategy"] in {
            "proactive_optional_hint", "keep_hint_available", "do_not_push_hint"
        }

    with Session(database) as db, db.begin():
        withdrawn_at = utcnow()
        _consent_event(
            db,
            player_id=player_id,
            purpose="product_personalization",
            status="withdrawn",
            policy_version="product-personalization-v1",
            effective_at=withdrawn_at,
            event_sequence=4,
            withdraws_consent_id=current_grant_id,
        )
        regrant_at = utcnow() + timedelta(seconds=1)
        _consent_event(
            db,
            player_id=player_id,
            purpose="product_personalization",
            status="granted",
            policy_version="product-personalization-v1",
            effective_at=regrant_at,
            event_sequence=5,
        )

    with Session(database) as db:
        later_cutoff = regrant_at + timedelta(seconds=1)
        current_start = product_personalization_consent_start(
            db,
            player_id,
            cutoff=later_cutoff,
            expected_policy_version="product-personalization-v1",
        )
        assert current_start == regrant_at
        assert build_real_player_feature_windows(
            db, player_id, consent_at=current_start, cutoff=later_cutoff
        ) == []


def test_postgres_research_only_missing_and_incomplete_coverage_fail_closed(database):
    cutoff = utcnow()
    with Session(database) as db, db.begin():
        research_player = _new_player(db, username_suffix=uuid4().hex[:16])
        db.add(ConsentHistoryCoverage(
            player_id=research_player.id,
            purpose="research",
            history_complete_from=cutoff - timedelta(days=1),
            coverage_status="complete",
        ))
        _consent_event(
            db,
            player_id=research_player.id,
            purpose="research",
            status="granted",
            policy_version="research-v1",
            effective_at=cutoff - timedelta(minutes=5),
            event_sequence=1,
        )

        incomplete_player = _new_player(db, username_suffix=uuid4().hex[:16])
        db.add(ConsentHistoryCoverage(
            player_id=incomplete_player.id,
            purpose="product_personalization",
            history_complete_from=None,
            coverage_status="legacy_incomplete",
        ))
        research_player_id = research_player.id
        incomplete_player_id = incomplete_player.id

        missing_coverage_player = _new_player(
            db, username_suffix=uuid4().hex[:16]
        )
        missing_coverage_player_id = missing_coverage_player.id

    with Session(database) as db:
        for player_id in (
            research_player_id,
            incomplete_player_id,
            missing_coverage_player_id,
        ):
            assert product_personalization_consent_start(
                db,
                player_id,
                cutoff=cutoff,
                expected_policy_version="product-personalization-v1",
            ) is None
