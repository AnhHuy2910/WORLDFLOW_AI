from collections import OrderedDict, deque
from datetime import timedelta
from hashlib import sha256
from pathlib import Path
from secrets import choice, token_urlsafe
from threading import Lock
from time import monotonic
from typing import Annotated
from uuid import UUID

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError, OperationalError, SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.exceptions import HTTPException as StarletteHTTPException

from backend.config import get_settings
from backend.db import get_db
from backend.consent_service import (
    ConsentCoverageUnavailable,
    ConsentIdempotencyConflict,
    ConsentInputError,
    ConsentNotGranted,
    ConsentPlayerNotFound,
    ConsentServiceError,
    ConsentTransactionRequired,
    grant_consent,
    withdraw_consent,
)
from backend.evidence_service import (
    EvidenceConfigurationUnavailable,
    configure_subject_reference_provider,
    create_ephemeral_nonproduction_provider,
)
from backend.models import AllowedGuess, AuthSession, ConsentHistoryCoverage, Event, Game, Guess, Hint, Journey, Player, Solution, utcnow
from backend.rules import baseline, feedback
from backend.schemas import (
    Consent,
    ConsentGrantInput,
    ConsentPurpose,
    ConsentResponse,
    ConsentWithdrawalInput,
    Credentials,
    DeleteAccount,
    GuessInput,
    HintInput,
    NewGame,
    Registration,
)
from backend.privacy import erase_player, export_player
from backend.services.personalization import personalization_service
from backend.services.real_personalization import (
    build_real_player_feature_windows,
    classify_player_provenance,
    product_personalization_consent_start,
)

app = FastAPI(title="WordFlow AI", version="0.1.0", docs_url=None, redoc_url=None)


@app.on_event("startup")
def configure_demo_evidence_provider():
    settings = get_settings()
    provider = create_ephemeral_nonproduction_provider(
        environment=settings.environment,
        explicitly_enabled=settings.enable_ephemeral_evidence_key,
    )
    if provider is not None:
        configure_subject_reference_provider(provider)


DB = Annotated[Session, Depends(get_db)]
hasher = PasswordHasher()
dummy_hash = hasher.hash(token_urlsafe(32))
COOKIE = "wordflow_session"
FRONTEND = Path(__file__).resolve().parent.parent / "frontend"
HINT_STRATEGIES = {
    "proactive_optional_hint",
    "keep_hint_available",
    "do_not_push_hint",
}


def fail(status: int, code: str, message: str):
    raise HTTPException(status, detail={"code": code, "message": message})


@app.exception_handler(StarletteHTTPException)
async def http_error(request: Request, exc: StarletteHTTPException):
    detail = exc.detail if isinstance(exc.detail, dict) else {"code": "http_error", "message": str(exc.detail)}
    return JSONResponse({"error": detail}, status_code=exc.status_code)


@app.exception_handler(Exception)
async def unexpected_error(request: Request, exc: Exception):
    return JSONResponse({"error": {"code": "internal_error", "message": "Unexpected server error"}}, status_code=500)


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    # Never echo input: validation errors may contain a supplied password.
    return JSONResponse({"error": {"code": "validation_error", "message": "Invalid request fields"}}, status_code=422)


@app.exception_handler(IntegrityError)
async def conflict(request: Request, exc: IntegrityError):
    return JSONResponse({"error": {"code": "conflict", "message": "Conflicting write; reload and retry"}}, status_code=409)


@app.exception_handler(OperationalError)
async def unavailable(request: Request, exc: OperationalError):
    return JSONResponse({"error": {"code": "database_unavailable", "message": "Database temporarily unavailable"}}, status_code=503)


@app.middleware("http")
async def security(request: Request, call_next):
    if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        if request.headers.get("origin") not in get_settings().allowed_origins:
            return JSONResponse({"error": {"code": "origin_denied", "message": "Trusted Origin header required"}}, status_code=403)
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Content-Security-Policy"] = "default-src 'self'; script-src 'self'; style-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    return response


class AuthLimiter:
    """Bounded per-process limiter; deploy one worker or enforce limits at proxy."""
    def __init__(self):
        self.entries: OrderedDict[str, deque] = OrderedDict()
        self.lock = Lock()

    def check(self, request: Request):
        key = request.client.host if request.client else "unknown"
        now = monotonic()
        with self.lock:
            hits = self.entries.setdefault(key, deque())
            self.entries.move_to_end(key)
            while hits and hits[0] <= now - 60:
                hits.popleft()
            if len(hits) >= get_settings().auth_rate_limit:
                fail(429, "rate_limited", "Too many authentication attempts; wait one minute")
            hits.append(now)
            if len(self.entries) > 10000:
                self.entries.popitem(last=False)


limiter = AuthLimiter()


def auth(request: Request, db: DB) -> tuple[Player, AuthSession]:
    token = request.cookies.get(COOKIE, "")
    if not token or len(token) > 256:
        fail(401, "unauthorized", "Please sign in")
    session = db.scalar(select(AuthSession).where(
        AuthSession.token_hash == sha256(token.encode()).hexdigest(),
        AuthSession.revoked_at.is_(None), AuthSession.expires_at > utcnow(),
    ))
    if session is None:
        fail(401, "unauthorized", "Session expired or revoked")
    return db.get(Player, session.player_id), session


User = Annotated[tuple[Player, AuthSession], Depends(auth)]


def player_view(player: Player) -> dict:
    return {"player_id": str(player.id), "username": player.username,
            "research_consent": player.consent_at is not None, "consent_version": player.consent_version}


def issue_session(db: Session, player: Player, response: Response):
    token = token_urlsafe(32)
    settings = get_settings()
    db.add(AuthSession(player_id=player.id, token_hash=sha256(token.encode()).hexdigest(),
                       expires_at=utcnow() + timedelta(hours=settings.session_hours)))
    db.flush()
    response.set_cookie(COOKIE, token, httponly=True, secure=settings.cookie_secure,
                        samesite="strict", max_age=settings.session_hours * 3600, path="/")


@app.post("/api/v1/auth/register", status_code=201)
def register(body: Registration, request: Request, response: Response, db: DB):
    limiter.check(request)
    if db.scalar(select(Player.id).where(Player.username == body.username)):
        fail(409, "registration_conflict", "Username unavailable")
    player = Player(username=body.username, password_hash=hasher.hash(body.password),
                    consent_at=utcnow() if body.research_consent else None,
                    consent_version=get_settings().consent_version if body.research_consent else None)
    db.add(player)
    db.flush()
    created_at = player.created_at
    if created_at.tzinfo is None or created_at.utcoffset() is None:
        raise RuntimeError("Player creation timestamp must be timezone-aware")
    db.add_all(
        [
            ConsentHistoryCoverage(
                player_id=player.id,
                purpose="research",
                history_complete_from=created_at,
                coverage_status="complete",
            ),
            ConsentHistoryCoverage(
                player_id=player.id,
                purpose="product_personalization",
                history_complete_from=created_at,
                coverage_status="complete",
            ),
        ]
    )
    db.flush()
    issue_session(db, player, response)
    return player_view(player)


@app.post("/api/v1/auth/login")
def login(body: Credentials, request: Request, response: Response, db: DB):
    limiter.check(request)
    player = db.scalar(select(Player).where(Player.username == body.username))
    try:
        hasher.verify(player.password_hash if player else dummy_hash, body.password)
    except VerifyMismatchError:
        fail(401, "invalid_credentials", "Invalid username or password")
    if player is None:
        fail(401, "invalid_credentials", "Invalid username or password")
    issue_session(db, player, response)
    return player_view(player)


@app.post("/api/v1/auth/logout", status_code=204)
def logout(response: Response, db: DB, user: User):
    user[1].revoked_at = utcnow()
    response.delete_cookie(COOKIE, path="/")


@app.get("/api/v1/auth/me")
def me(user: User):
    return player_view(user[0])


@app.get('/api/v1/me/data')
def own_data(db: DB, user: User):
    result = export_player(db.get_bind(), user[0].id)
    if result is None:
        fail(401, 'unauthorized', 'Please sign in')
    return result


@app.delete('/api/v1/me/account', status_code=204)
def delete_account(body: DeleteAccount, request: Request, response: Response, db: DB, user: User):
    limiter.check(request)
    player = db.scalar(select(Player).where(Player.id == user[0].id).with_for_update())
    if player is None:
        fail(401, 'unauthorized', 'Please sign in')
    try:
        hasher.verify(player.password_hash, body.password)
    except VerifyMismatchError:
        fail(401, 'invalid_credentials', 'Invalid username or password')
    try:
        erase_player(db, player.id)
    except EvidenceConfigurationUnavailable:
        fail(
            503,
            "consent_evidence_unavailable",
            "Account deletion cannot be completed safely right now",
        )
    response.delete_cookie(COOKIE, path='/')


@app.post("/api/v1/me/consent")
def consent(body: Consent, db: DB, user: User):
    player = db.scalar(select(Player).where(Player.id == user[0].id).with_for_update())
    player.consent_at = utcnow() if body.research_consent else None
    player.consent_version = get_settings().consent_version if body.research_consent else None
    db.flush()
    return player_view(player)


def consent_service_error(exc: ConsentServiceError):
    if isinstance(exc, ConsentInputError):
        fail(422, "invalid_consent_request", "Consent request is invalid")
    if isinstance(exc, ConsentIdempotencyConflict):
        fail(409, "consent_request_conflict", "Consent request conflicts with a previous request")
    if isinstance(exc, ConsentNotGranted):
        fail(409, "consent_not_granted", "Consent is not currently granted")
    if isinstance(exc, ConsentCoverageUnavailable):
        fail(503, "consent_history_unavailable", "Consent history is unavailable")
    if isinstance(exc, ConsentPlayerNotFound):
        fail(401, "unauthorized", "Please sign in")
    if isinstance(exc, ConsentTransactionRequired):
        fail(500, "internal_error", "Unexpected server error")
    fail(500, "internal_error", "Unexpected server error")


@app.post(
    "/api/v1/me/consents/{purpose}/grant",
    response_model=ConsentResponse,
)
def grant_player_consent(
    purpose: ConsentPurpose,
    body: ConsentGrantInput,
    db: DB,
    user: User,
):
    try:
        result = grant_consent(
            db,
            user[0].id,
            purpose,
            body.request_id,
            body.policy_version,
        )
    except ConsentServiceError as exc:
        consent_service_error(exc)
    return ConsentResponse(
        purpose=purpose,
        status=result.status,
        policy_version=result.policy_version,
        effective_at=result.effective_at,
    )


@app.post(
    "/api/v1/me/consents/{purpose}/withdraw",
    response_model=ConsentResponse,
)
def withdraw_player_consent(
    purpose: ConsentPurpose,
    body: ConsentWithdrawalInput,
    db: DB,
    user: User,
):
    try:
        result = withdraw_consent(
            db,
            user[0].id,
            purpose,
            body.request_id,
            body.policy_version,
        )
    except ConsentServiceError as exc:
        consent_service_error(exc)
    return ConsentResponse(
        purpose=purpose,
        status=result.status,
        policy_version=result.policy_version,
        effective_at=result.effective_at,
    )


def event(
    db: Session,
    game: Game,
    kind: str,
    payload: dict | None = None,
    event_at=None,
):
    db.add(
        Event(
            player_id=game.player_id,
            game_id=game.id,
            event_type=kind,
            event_at=event_at or utcnow(),
            payload_json={
                "schema_version": 1,
                **(payload or {}),
            },
            source=("synthetic" if str((game.decision_json or {}).get("simulator_version", "")).startswith("synthetic") else "real"),
        )
    )


def owned_game(db: Session, game_id: UUID, player_id: UUID, lock: bool = False) -> Game:
    query = select(Game).where(Game.id == game_id, Game.player_id == player_id)
    game = db.scalar(query.with_for_update() if lock else query)
    if game is None:
        fail(404, "game_not_found", "Game not found")
    return game


def journey_view(journey: Journey | None) -> dict:
    if journey is None:
        return {
            "journey_id": None,
            "journey_status": None,
            "current_level": None,
            "can_select_level": False,
            "can_start_new_journey": False,
            "transition_reason": None,
            "journey_completed": False,
        }
    completed = journey.status == "completed"
    return {
        "journey_id": str(journey.id),
        "journey_status": journey.status,
        "current_level": journey.current_level,
        "can_select_level": journey.can_select_level,
        "can_start_new_journey": completed,
        "transition_reason": journey.transition_reason,
        "journey_completed": completed,
    }


def current_journey(db: Session, player_id: UUID, lock: bool = False) -> Journey | None:
    active_query = select(Journey).where(
        Journey.player_id == player_id,
        Journey.status == "active",
    )
    if lock:
        active_query = active_query.with_for_update()
    journey = db.scalar(active_query)
    if journey is not None:
        return journey

    completed_query = (select(Journey)
                       .where(Journey.player_id == player_id)
                       .order_by(Journey.created_at.desc(), Journey.id.desc())
                       .limit(1))
    if lock:
        completed_query = completed_query.with_for_update()
    return db.scalar(completed_query)


def game_view(db: Session, game: Game) -> dict:
    guesses = db.scalars(select(Guess).where(Guess.game_id == game.id).order_by(Guess.guess_index)).all()
    saved_hint = db.scalar(select(Hint).where(Hint.game_id == game.id))
    decision = dict(game.decision_json or {})
    # Provenance is an internal eligibility marker, not a client-facing field.
    decision.pop("data_provenance", None)
    hint_strategy = decision.get("hint_strategy")
    if hint_strategy not in HINT_STRATEGIES:
        hint_strategy = None
    result = {"id": str(game.id), "status": game.status, "difficulty": game.difficulty,
              "started_at": game.started_at, "ended_at": game.ended_at,
              "policy_version": game.policy_version, "model_version": game.model_version,
              "decision": decision,
              "hint_strategy": hint_strategy,
              "guesses": [{"index": g.guess_index, "word": g.guess_word, "feedback": g.feedback,
                           "elapsed_ms": g.elapsed_ms} for g in guesses],
              "remaining": 6 - len(guesses), "hint_used": saved_hint is not None,
              "hint": saved_hint.result_json if saved_hint is not None else None}
    result.update(journey_view(db.get(Journey, game.journey_id) if game.journey_id else None))
    if game.status != "active":
        result["solution"] = db.get(Solution, game.solution_id).word
    return result


def validated_personalization_policy(result: dict | None) -> dict | None:
    """Accept only a complete V2 result that matches the loaded artifact policy."""
    if not isinstance(result, dict):
        return None

    stable_cluster = result.get("stable_cluster")
    predicted_cluster = result.get("cluster")
    if type(stable_cluster) is not int or type(predicted_cluster) is not int:
        return None

    policy = personalization_service.policy_config.get(stable_cluster)
    role = personalization_service.cluster_mapping.get(stable_cluster)
    if not policy or predicted_cluster not in personalization_service.policy_config or not role:
        return None
    if (result.get("behavior_role") != role
            or result.get("policy") != policy.get("policy")
            or policy.get("hint_strategy") not in HINT_STRATEGIES
            or result.get("hint_strategy") != policy.get("hint_strategy")
            or type(policy.get("difficulty_change")) is not int
            or not isinstance(result.get("features"), dict)
            or type(result.get("window_start")) is not int
            or type(result.get("window_end")) is not int
            or not isinstance(result.get("model_version"), str)
            or not result["model_version"]):
        return None
    return policy


@app.post("/api/v1/games/{game_id}/hints")
def use_hint(game_id: UUID, body: HintInput, db: DB, user: User):
    game = owned_game(db, game_id, user[0].id, lock=True)

    # Check idempotency before the active-state check so a retry after a later
    # game action still receives the original hint result.
    prior = db.scalar(select(Hint).where(Hint.idempotency_key == body.request_id))
    if prior:
        if prior.game_id != game.id or prior.result_json.get("position") != body.position:
            fail(409, "hint_idempotency_conflict", "Request ID already used for a different hint")
        return prior.result_json

    if game.status != "active":
        fail(409, "game_finished", "This game has ended")
    if db.scalar(select(Hint.id).where(Hint.game_id == game.id)):
        fail(409, "hint_already_used", "This game has already used its hint")

    solution = db.get(Solution, game.solution_id)
    result = {"position": body.position, "letter": solution.word[body.position]}
    db.add(Hint(game_id=game.id, type="reveal_letter", cost=0,
                result_json=result, idempotency_key=body.request_id))
    event(db, game, "hint_used", {"position": body.position})
    db.flush()
    return result



@app.post("/api/v1/games", status_code=201)
def create_game(body: NewGame, db: DB, user: User):
    # Serialize starts per player, including races before any game row exists.
    player = db.scalar(
        select(Player)
        .where(Player.id == user[0].id)
        .with_for_update()
    )

    retry = db.scalar(
        select(Game).where(
            Game.player_id == player.id,
            Game.request_id == body.request_id
        )
    )
    if retry:
        retry_decision = retry.decision_json or {}
        saved_level_request = retry_decision.get(
            "journey_requested_level",
            retry_decision.get("difficulty_requested"),
        )
        if saved_level_request != body.difficulty:
            fail(409, "game_idempotency_conflict",
                 "Request ID was already used with a different level selection")
        return game_view(db, retry)

    if db.scalar(
        select(Game.id).where(
            Game.player_id == player.id,
            Game.status == "active"
        )
    ):
        fail(409, "active_game_exists",
             "Resume or abandon your active game first")

    previous_journey = current_journey(db, player.id, lock=True)
    journey = previous_journey
    journey_event = None
    requested_level_accepted = True

    if journey is None or journey.status == "completed":
        restarting = journey is not None
        journey = Journey(
            player_id=player.id,
            status="active",
            current_level=1,
            can_select_level=False,
            transition_reason="journey_restart" if restarting else "journey_started",
        )
        db.add(journey)
        db.flush()
        difficulty = 1
        transition_reason = journey.transition_reason
        requested_level_accepted = body.difficulty in (None, 1)
        if restarting:
            journey_event = (
                "journey_restarted",
                {
                    "previous_journey_id": str(previous_journey.id),
                    "previous_level": previous_journey.current_level,
                    "selected_level": 1,
                },
            )
    elif journey.can_select_level:
        previous_level = journey.current_level
        selection_available_after = journey.transition_reason
        difficulty = body.difficulty if body.difficulty is not None else previous_level
        requested_level_accepted = True
        transition_reason = (
            "player_reselection" if body.difficulty is not None
            else "retry_after_loss" if journey.transition_reason == "loss_reselection_available"
            else "retry_after_abandon"
        )
        journey.current_level = difficulty
        journey.can_select_level = False
        journey.transition_reason = transition_reason
        if body.difficulty is not None:
            journey_event = (
                "journey_level_reselected",
                {
                    "previous_level": previous_level,
                    "selected_level": difficulty,
                    "available_after": selection_available_after,
                },
            )
    else:
        difficulty = journey.current_level
        transition_reason = journey.transition_reason
        requested_level_accepted = body.difficulty in (None, difficulty)

    requested_level_ignored = (
        body.difficulty is not None and body.difficulty != difficulty
    )

    cutoff = utcnow()

    settings = get_settings()
    data_provenance = classify_player_provenance(settings, player)
    product_consent_at = None
    if data_provenance == "real":
        product_consent_at = product_personalization_consent_start(
            db,
            player.id,
            cutoff=cutoff,
            expected_policy_version=(
                settings.product_personalization_consent_policy_version
            ),
        )

    # History is only read for personalization when its purpose-specific
    # consent is valid. Synthetic cohort behavior remains unchanged.
    recent_query = (
        select(Game, func.count(Guess.id))
        .outerjoin(Guess, Guess.game_id == Game.id)
        .where(
            Game.player_id == player.id,
            Game.status.in_(["won", "lost"]),
            Game.ended_at < cutoff,
        )
        .group_by(Game.id)
        .order_by(Game.ended_at.desc())
        .limit(3)
    )
    if data_provenance == "synthetic":
        recent = db.execute(recent_query).all()
    elif data_provenance == "real" and product_consent_at is not None:
        recent = db.execute(
            recent_query.where(
                Game.started_at > product_consent_at,
                Game.decision_json["mode"].as_string() == "journey",
                Game.decision_json["data_provenance"].as_string() == "real",
                Game.decision_json["simulator_version"].as_string().is_(None),
            )
        ).all()
    else:
        recent = []

    # Preserve baseline and KMeans outputs as metadata. Journey state is the
    # sole authority for difficulty; KMeans continues to select Hint policy.
    baseline_difficulty, baseline_reason = baseline(
        [
            {
                "status": game.status,
                "difficulty": game.difficulty,
                "guesses": guess_count
            }
            for game, guess_count in recent
        ],
        settings.policy,
        settings.cold_start_difficulty
    )
    model_version = None
    policy_version = "journey-v1"
    personalization_result = None
    real_personalization_result = False
    personalization_predicted_at = None
    kmeans_difficulty_change = None
    kmeans_difficulty_recommendation = None

    # Preserve the existing synthetic-v2.1 path.
    if player.experiment_group == "synthetic":
        try:
            windows = personalization_service.build_feature_windows(
                db, player.id
            )

            if windows:
                # Confirm that this player's completed games belong to v2.1.
                v21_count = db.scalar(
                    select(func.count(Game.id)).where(
                        Game.player_id == player.id,
                        Game.status.in_(["won", "lost"]),
                        Game.decision_json["simulator_version"].as_string()
                        == "synthetic-v2.1"
                    )
                ) or 0

                if v21_count >= len(windows) * 10:
                    candidate_result = personalization_service.predict_stable_cluster(windows)
                    cluster_policy = validated_personalization_policy(candidate_result)

                    if cluster_policy is not None:
                        personalization_result = candidate_result
                        cluster = candidate_result["stable_cluster"]

                        kmeans_difficulty_change = int(
                            cluster_policy["difficulty_change"]
                        )

                        kmeans_difficulty_recommendation = max(
                            1,
                            min(5, baseline_difficulty + kmeans_difficulty_change)
                        )
                        model_version = personalization_result["model_version"]
                        policy_version = "kmeans-personalization-v2"

        except SQLAlchemyError:
            # A database failure leaves the caller transaction unusable; let
            # the request roll back rather than continuing with a broken unit.
            raise
        except Exception:
            # A model failure must not prevent a player from starting a game.
            personalization_result = None
            model_version = None
            policy_version = "journey-v1"
            kmeans_difficulty_change = None
            kmeans_difficulty_recommendation = None

    elif data_provenance == "real" and product_consent_at is not None:
        try:
            windows = build_real_player_feature_windows(
                db,
                player.id,
                consent_at=product_consent_at,
                cutoff=cutoff,
            )
            if windows:
                candidate_result = personalization_service.predict_stable_cluster(windows)
                cluster_policy = validated_personalization_policy(candidate_result)
                if cluster_policy is not None:
                    personalization_result = candidate_result
                    real_personalization_result = True
                    personalization_predicted_at = utcnow()
                    kmeans_difficulty_change = int(cluster_policy["difficulty_change"])
                    kmeans_difficulty_recommendation = max(
                        1,
                        min(5, baseline_difficulty + kmeans_difficulty_change),
                    )
                    model_version = candidate_result["model_version"]
                    policy_version = "kmeans-personalization-v2"
        except SQLAlchemyError:
            raise
        except Exception:
            # Keep the game usable if feature validation or model inference
            # fails. Do not log exception text, player identifiers, or features.
            personalization_result = None
            real_personalization_result = False
            personalization_predicted_at = None
            model_version = None
            policy_version = "journey-v1"
            kmeans_difficulty_change = None
            kmeans_difficulty_recommendation = None

    reason = transition_reason
    difficulty_reason = transition_reason

    candidates = db.scalars(
        select(Solution).where(
            Solution.enabled.is_(True),
            Solution.difficulty == difficulty
        )
    ).all()

    if not candidates:
        fail(
            503,
            "dictionary_unavailable",
            f"No enabled solutions are available for Journey level {difficulty}"
        )

    used = set(
        db.scalars(
            select(Game.solution_id)
            .where(Game.player_id == player.id)
            .order_by(Game.started_at.desc())
            .limit(20)
        ).all()
    )

    solution = choice([s for s in candidates if s.id not in used] or candidates)

    decision = {
        "difficulty": difficulty,
        "reason": reason,
        "mode": "journey",
        "journey_id": str(journey.id),
        "journey_transition_reason": transition_reason,
        "journey_requested_level": body.difficulty,
        "journey_requested_level_accepted": requested_level_accepted,
        "journey_requested_level_ignored": requested_level_ignored,
        "difficulty_requested": body.difficulty,
        "difficulty_selected": difficulty,
        "difficulty_reason": difficulty_reason,
        "difficulty_change_applied": False,
        "baseline_difficulty": baseline_difficulty,
        "baseline_reason": baseline_reason,
        "kmeans_difficulty_recommendation": kmeans_difficulty_recommendation,
        "kmeans_difficulty_change": kmeans_difficulty_change,
        "kmeans_difficulty_change_applied": False,
        "kmeans_difficulty_change_ignored": personalization_result is not None,
        "feature_cutoff_at": cutoff.isoformat(),
        "data_provenance": data_provenance,
        "assignment_group": None,
    }

    if personalization_result:
        decision.update({
            "cluster": personalization_result["cluster"],
            "stable_cluster": personalization_result["stable_cluster"],
            "behavior_role": personalization_result["behavior_role"],
            "hint_strategy": personalization_result["hint_strategy"],
            "window_start": personalization_result["window_start"],
            "window_end": personalization_result["window_end"],
            "difficulty_change": kmeans_difficulty_change,
        })
        if not real_personalization_result:
            # Retain the existing synthetic experiment diagnostics. Real
            # player feature values are not persisted into the game JSON.
            decision["features"] = personalization_result["features"]
        if personalization_predicted_at is not None:
            decision["personalization_predicted_at"] = (
                personalization_predicted_at.isoformat()
            )

    game = Game(
        player_id=player.id,
        journey_id=journey.id,
        solution_id=solution.id,
        difficulty=difficulty,
        request_id=body.request_id,
        policy_version=policy_version,
        model_version=model_version,
        feature_cutoff_at=cutoff,
        started_at=utcnow(),
        decision_json=decision
    )

    db.add(game)
    db.flush()

    if journey_event is not None:
        event(db, game, journey_event[0], {
            "journey_id": str(journey.id),
            **journey_event[1],
        })
    elif transition_reason == "journey_started":
        event(db, game, "journey_started", {
            "journey_id": str(journey.id),
            "selected_level": difficulty,
        })

    event(db, game, "game_started")

    if db.scalar(
        select(Game.id).where(
            Game.player_id == player.id,
            Game.id != game.id
        ).limit(1)
    ):
        event(db, game, "next_game_started")

    return game_view(db, game)



@app.get("/api/v1/games/{game_id}")
def get_game(game_id: UUID, db: DB, user: User):
    return game_view(db, owned_game(db, game_id, user[0].id))


@app.post("/api/v1/games/{game_id}/guesses")
def submit_guess(game_id: UUID, body: GuessInput, db: DB, user: User):
    # Keep the same Player -> Game lock order as create_game/abandon so a
    # terminal result cannot race journey creation for this player.
    db.scalar(select(Player).where(Player.id == user[0].id).with_for_update())
    game = owned_game(db, game_id, user[0].id, lock=True)

    prior = db.scalar(
        select(Guess).where(
            Guess.game_id == game.id,
            Guess.request_id == body.request_id,
        )
    )

    if prior:
        if prior.guess_word != body.word:
            fail(409, "idempotency_conflict",
                 "Request ID already used for a different guess")
        return game_view(db, game)

    if game.status != "active":
        fail(409, "game_finished", "This game has ended")

    if db.get(AllowedGuess, body.word) is None:
        import logging
        logging.getLogger("wordflow").warning(
            "WORD_NOT_ALLOWED: %r (game=%s, player=%s)",
            body.word, game_id, user[0].username
        )
        fail(422, "word_not_allowed", "Word is not in the dictionary")

    guesses = db.scalars(
        select(Guess)
        .where(Guess.game_id == game.id)
        .order_by(Guess.guess_index)
    ).all()

    if len(guesses) >= 6:
        fail(409, "guess_limit", "No guesses remaining")

    now = utcnow()

    raw_elapsed = max(
        0,
        int(
            (now - (guesses[-1].created_at if guesses else game.started_at))
            .total_seconds() * 1000
        ),
    )
    elapsed = min(raw_elapsed, get_settings().max_elapsed_ms)

    secret = db.get(Solution, game.solution_id).word
    colors = feedback(secret, body.word)

    guess = Guess(
        game_id=game.id,
        guess_index=len(guesses) + 1,
        guess_word=body.word,
        feedback=colors,
        elapsed_ms=elapsed,
        created_at=now,
        request_id=body.request_id,
    )

    db.add(guess)
    db.flush()

    event(
        db, game, "guess_submitted",
        {
            "guess_id": str(guess.id),
            "guess_index": guess.guess_index,
            "elapsed_ms": elapsed,
            "elapsed_capped": raw_elapsed > elapsed,
            "feedback": colors,
        },
        event_at=now,
    )

    
    
    

    if body.word == secret or guess.guess_index == 6:
        game.status = "won" if body.word == secret else "lost"
        game.ended_at = now
        event(db, game, f"game_{game.status}", event_at=now)

        if game.journey_id is not None:
            journey = db.scalar(
                select(Journey)
                .where(Journey.id == game.journey_id)
                .with_for_update()
            )

            if journey is not None and journey.status == "active":
                if game.status == "won":
    # Thắng ở Level 5 thì hoàn thành Journey
                    if game.difficulty == 5:
                        journey.status = "completed"
                        journey.current_level = 5
                        journey.can_select_level = False
                        journey.transition_reason = "journey_completed"
                        journey.completed_at = now

                        event(db, game, "journey_completed", {
                            "journey_id": str(journey.id),
                            "completed_level": 5,
                        }, event_at=now)

                    else:
                        # Tìm lần gần nhất Journey đã tăng hoặc giảm Level
                        last_reset_at = db.scalar(
                            select(Event.event_at)
                            .join(Game, Event.game_id == Game.id)
                            .where(
                                Game.journey_id == journey.id,
                                Event.event_type.in_([
                                    "journey_level_advanced",
                                    "journey_level_decreased",
                                    "journey_minimum_level_reached",
                                ]),
                            )
                            .order_by(Event.event_at.desc())
                            .limit(1)
                        )

                        # Lấy 2 ván hoàn thành gần nhất trước ván hiện tại
                        previous_query = (
                            select(
                                Game.status,
                                func.count(Guess.id).label("guess_count"),
                            )
                            .outerjoin(Guess, Guess.game_id == Game.id)
                            .where(
                                Game.journey_id == journey.id,
                                Game.status.in_(["won", "lost"]),
                                Game.ended_at.is_not(None),
                                Game.ended_at < now,
                            )
                        )

                        if last_reset_at is not None:
                            previous_query = previous_query.where(
                                Game.ended_at > last_reset_at
                            )

                        previous_games = db.execute(
                            previous_query
                            .group_by(Game.id, Game.status, Game.ended_at)
                            .order_by(Game.ended_at.desc())
                            .limit(2)
                        ).all()

                        # Kiểm tra 3 trận thắng liên tiếp, mỗi trận tối đa 3 lượt đoán
                        current_fast_win = guess.guess_index <= 3

                        previous_two_fast_wins = (
                            len(previous_games) == 2
                            and all(
                                row.status == "won" and row.guess_count <= 3
                                for row in previous_games
                            )
                        )

                        three_consecutive_fast_wins = (
                            current_fast_win and previous_two_fast_wins
                        )

                        if three_consecutive_fast_wins:
                            previous_level = journey.current_level
                            next_level = previous_level + 1

                            journey.current_level = next_level
                            journey.can_select_level = False
                            journey.transition_reason = "win_progression"

                            event(db, game, "journey_level_advanced", {
                                "journey_id": str(journey.id),
                                "previous_level": previous_level,
                                "next_level": next_level,
                                "consecutive_fast_wins": 3,
                            }, event_at=now)

                        else:
                            # Chưa đủ 3 trận thắng nhanh liên tiếp: giữ nguyên Level
                            journey.can_select_level = False
                            journey.transition_reason = "win_maintain_level"


                else:
                    last_reset_at = db.scalar(
                        select(Event.event_at)
                        .join(Game, Event.game_id == Game.id)
                        .where(
                            Game.journey_id == journey.id,
                            Event.event_type.in_([
                                "journey_level_decreased",
                                "journey_minimum_level_reached",
                            ]),
                        )
                        .order_by(Event.event_at.desc())
                        .limit(1)
                    )

                    recent_query = (
                        select(Game)
                        .where(
                            Game.journey_id == journey.id,
                            Game.status.in_(["won", "lost"]),
                            Game.ended_at.is_not(None),
                        )
                    )

                    if last_reset_at is not None:
                        recent_query = recent_query.where(
                            Game.ended_at > last_reset_at
                        )

                    recent_games = db.scalars(
                        recent_query
                        .order_by(Game.ended_at.desc())
                        .limit(2)
                    ).all()

                    two_consecutive_losses = (
                        len(recent_games) == 2
                        and recent_games[0].status == "lost"
                        and recent_games[1].status == "lost"
                    )

                    if two_consecutive_losses:
                        previous_level = journey.current_level

                        if previous_level > 1:
                            next_level = previous_level - 1
                            journey.current_level = next_level
                            journey.can_select_level = True
                            journey.transition_reason = "two_consecutive_losses"

                            event(db, game, "journey_level_decreased", {
                                "journey_id": str(journey.id),
                                "previous_level": previous_level,
                                "next_level": next_level,
                                "consecutive_losses": 2,
                            }, event_at=now)

                        else:
                            journey.current_level = 1
                            journey.can_select_level = False
                            journey.transition_reason = "minimum_level_reached"

                            event(db, game, "journey_minimum_level_reached", {
                                "journey_id": str(journey.id),
                                "current_level": 1,
                                "consecutive_losses": 2,
                            }, event_at=now)

                    else:
                        journey.can_select_level = False
                        journey.transition_reason = "loss_maintain_level"
    return game_view(db, game)






@app.post("/api/v1/games/{game_id}/abandon")
def abandon(game_id: UUID, db: DB, user: User):
    db.scalar(select(Player).where(Player.id == user[0].id).with_for_update())
    game = owned_game(db, game_id, user[0].id, lock=True)

    if game.status == "abandoned":
        return game_view(db, game)

    if game.status != "active":
        fail(409, "game_finished", "This game has ended")

    ended_at = utcnow()
    game.status = "abandoned"
    game.ended_at = ended_at
    if game.journey_id is not None:
        journey = db.scalar(select(Journey).where(
            Journey.id == game.journey_id
        ).with_for_update())
        if journey is not None:
            journey.current_level = game.difficulty
            journey.can_select_level = True
            journey.transition_reason = "abandon_reselection_available"

    event(db, game, "game_abandoned", event_at=ended_at)

    db.flush()
    return game_view(db, game)


@app.get("/api/v1/me/history")
def history(db: DB, user: User, offset: int = 0, limit: int = 20):
    if offset < 0 or not 1 <= limit <= 100:
        fail(422, "invalid_pagination", "Use offset >= 0 and limit 1–100")
    rows = db.execute(select(Game, func.count(Guess.id)).outerjoin(Guess, Guess.game_id == Game.id)
                      .where(Game.player_id == user[0].id).group_by(Game.id)
                      .order_by(Game.started_at.desc(), Game.id).offset(offset).limit(limit)).all()
    return {"games": [{"id": str(g.id), "journey_id": str(g.journey_id) if g.journey_id else None,
                       "status": g.status, "difficulty": g.difficulty,
                       "started_at": g.started_at, "ended_at": g.ended_at, "guess_count": n}
                      for g, n in rows], "offset": offset, "limit": limit}


@app.get("/api/v1/me/profile")
def profile(db: DB, user: User):
    rows = db.execute(select(Game.status, func.count()).where(Game.player_id == user[0].id)
                      .group_by(Game.status)).all()
    counts = dict(rows)
    finished = counts.get("won", 0) + counts.get("lost", 0)
    return {**player_view(user[0]), "games": sum(counts.values()), "status_counts": counts,
            "win_rate": counts.get("won", 0) / finished if finished else None}


@app.get("/api/v1/me/journey")
def get_journey(db: DB, user: User):
    return journey_view(current_journey(db, user[0].id))


@app.get("/api/v1/health")
def health(db: DB):
    db.execute(text("SELECT 1"))
    return {"status": "ok"}


@app.get("/")
def index():
    return FileResponse(FRONTEND / "index.html")


app.mount("/static", StaticFiles(directory=FRONTEND), name="static")
