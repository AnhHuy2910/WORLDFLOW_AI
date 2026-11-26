"""Owner-only data portability and transactional erasure helpers."""
from uuid import UUID, uuid4
from datetime import timezone
import re

from sqlalchemy import delete, select, text
from sqlalchemy.orm import Session

from backend.evidence_service import (
    EvidenceConfigurationUnavailable,
    SubjectReferenceProvider,
    get_subject_reference_provider,
)
from backend.models import (
    AuthSession,
    ConsentHistoryCoverage,
    ConsentRequestReceipt,
    Event,
    Game,
    Guess,
    Hint,
    Journey,
    Player,
    PlayerConsentHistory,
    RetainedConsentEvidence,
    WalletTransaction,
    utcnow,
)


def export_player(engine, player_id):
    # An independent snapshot avoids inconsistent game/guess reads during play.
    with engine.connect().execution_options(isolation_level='REPEATABLE READ') as conn:
        with conn.begin():
            conn.execute(text('SET TRANSACTION READ ONLY'))
            with Session(bind=conn) as db:
                player = db.get(Player, player_id)
                if player is None:
                    return None
                games = select(Game.id).where(Game.player_id == player_id)
                def rows(model, condition, excluded=()):
                    columns = [c for c in model.__table__.columns if c.name not in excluded]
                    return [dict(row) for row in db.execute(select(*columns).where(condition)).mappings()]
                consent_history = db.execute(
                    select(
                        PlayerConsentHistory.purpose,
                        PlayerConsentHistory.status,
                        PlayerConsentHistory.policy_version,
                        PlayerConsentHistory.effective_at,
                        PlayerConsentHistory.recorded_at,
                        PlayerConsentHistory.event_sequence,
                        PlayerConsentHistory.withdraws_consent_id,
                    )
                    .where(PlayerConsentHistory.player_id == player_id)
                    .order_by(
                        PlayerConsentHistory.purpose,
                        PlayerConsentHistory.event_sequence,
                    )
                ).mappings().all()
                return {
                    'schema_version': 'owner-export-v2',
                    'player': rows(Player, Player.id == player_id, ('password_hash',))[0],
                    'journeys': rows(Journey, Journey.player_id == player_id),
                    'games': rows(Game, Game.player_id == player_id, ('solution_id', 'decision_json')),
                    'guesses': rows(Guess, Guess.game_id.in_(games)),
                    'hints': rows(Hint, Hint.game_id.in_(games)),
                    'wallet_transactions': rows(WalletTransaction, WalletTransaction.player_id == player_id),
                    'events': rows(Event, Event.player_id == player_id),
                    'consent_history': [
                        {
                            'purpose': row['purpose'],
                            'action': 'grant' if row['status'] == 'granted' else 'withdraw',
                            'status': row['status'],
                            'policy_version': row['policy_version'],
                            'effective_at': row['effective_at'],
                            'recorded_at': row['recorded_at'],
                            'event_sequence': row['event_sequence'],
                            'withdrawal_references_prior_grant': (
                                row['withdraws_consent_id'] is not None
                            ),
                        }
                        for row in consent_history
                    ],
                }


def _retain_consent_history(
    db: Session,
    player_id,
    subject_reference_provider: SubjectReferenceProvider | None = None,
):
    """Copy minimized consent evidence before deleting the operational rows.

    Purpose-scoped references come only from an injected HMAC provider. Raw
    player/consent UUIDs are used only in memory to map withdrawal references;
    they are never copied into the evidence table or logged.
    """
    history = db.scalars(
        select(PlayerConsentHistory)
        .where(PlayerConsentHistory.player_id == player_id)
        .order_by(
            PlayerConsentHistory.purpose,
            PlayerConsentHistory.event_sequence,
        )
    ).all()
    player = db.get(Player, player_id)
    legacy_snapshot_required = player is not None and player.consent_at is not None
    if not history and not legacy_snapshot_required:
        return
    provider = (
        subject_reference_provider
        if subject_reference_provider is not None
        else get_subject_reference_provider()
    )
    if provider is None:
        raise EvidenceConfigurationUnavailable(
            "Retained consent evidence key provider is not configured"
        )

    tokens_by_purpose = {}
    evidence_ids_by_source_id = {}
    expected_evidence = {}
    issued_tokens = set()

    def subject_token(purpose, scope):
        token = provider.create_reference(player_id, purpose, scope)
        if not isinstance(token, UUID) or token.int == 0:
            raise EvidenceConfigurationUnavailable(
                "Evidence key provider returned an invalid subject reference"
            )
        if token in issued_tokens:
            raise EvidenceConfigurationUnavailable(
                "Evidence key provider failed purpose/scope separation"
            )
        issued_tokens.add(token)
        return token

    key_version = provider.key_version
    if not isinstance(key_version, str) or not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", key_version):
        raise EvidenceConfigurationUnavailable("Evidence key provider version is invalid")
    source_namespace = provider.source_namespace
    if not isinstance(source_namespace, str) or not re.fullmatch(
        r"[A-Za-z0-9._-]{1,64}", source_namespace
    ):
        raise EvidenceConfigurationUnavailable("Evidence source namespace is invalid")

    for row in history:
        if row.purpose not in tokens_by_purpose:
            tokens_by_purpose[row.purpose] = subject_token(row.purpose, "consent_history")
        purpose_token = tokens_by_purpose[row.purpose]
        withdrawal_target = None
        if row.withdraws_consent_id is not None:
            withdrawal_target = evidence_ids_by_source_id.get(row.withdraws_consent_id)
            if withdrawal_target is None:
                raise RuntimeError(
                    "Consent history contains an unresolved withdrawal reference"
                )

        evidence_id = uuid4()
        db.add(
            RetainedConsentEvidence(
                evidence_id=evidence_id,
                subject_token=purpose_token,
                purpose=row.purpose,
                status=row.status,
                policy_version=row.policy_version,
                effective_at=row.effective_at,
                recorded_at=row.recorded_at,
                event_sequence=row.event_sequence,
                record_origin=row.record_origin,
                subject_namespace=source_namespace,
                subject_scope="consent_history",
                subject_key_version=key_version,
                withdraws_evidence_id=withdrawal_target,
                withdraws_evidence_status=(
                    "granted" if withdrawal_target is not None else None
                ),
            )
        )
        # Flush each item so a withdrawal can only point to an already retained
        # grant, and any failure aborts the caller-owned deletion transaction.
        db.flush()
        evidence_ids_by_source_id[row.consent_id] = evidence_id
        expected_evidence[evidence_id] = (
            purpose_token, row.purpose, row.status, row.policy_version,
            row.effective_at, row.event_sequence, row.record_origin,
            withdrawal_target, "granted" if withdrawal_target is not None else None,
        )

    # Preserve the legacy Research field as a separately tokenized snapshot.
    # It is not merged into event history and never creates Product
    # Personalization data. A separate token avoids implying that legacy state
    # and purpose-specific events form one complete timeline.
    if legacy_snapshot_required:
        if (
            not player.consent_version
            or player.consent_at.tzinfo is None
            or player.consent_at.utcoffset() is None
        ):
            raise RuntimeError("Legacy consent snapshot is incomplete")
        legacy_evidence_id = uuid4()
        legacy_token = subject_token("research", "legacy_snapshot")
        db.add(
            RetainedConsentEvidence(
                evidence_id=legacy_evidence_id,
                subject_token=legacy_token,
                purpose="research",
                status="granted",
                policy_version=player.consent_version,
                effective_at=player.consent_at.astimezone(timezone.utc),
                recorded_at=utcnow(),
                event_sequence=1,
                record_origin="legacy_snapshot",
                subject_namespace=source_namespace,
                subject_scope="legacy_snapshot",
                subject_key_version=key_version,
            )
        )
        db.flush()
        expected_evidence[legacy_evidence_id] = (
            legacy_token, "research", "granted", player.consent_version,
            player.consent_at.astimezone(timezone.utc), 1, "legacy_snapshot", None,
            None,
        )

    if expected_evidence:
        persisted = db.scalars(
            select(RetainedConsentEvidence).where(
                RetainedConsentEvidence.evidence_id.in_(expected_evidence)
            )
        ).all()
        if len(persisted) != len(expected_evidence):
            raise RuntimeError("Consent evidence transfer verification failed")
        for row in persisted:
            expected = expected_evidence.get(row.evidence_id)
            actual = (
                row.subject_token, row.purpose, row.status, row.policy_version,
                row.effective_at, row.event_sequence, row.record_origin,
                row.withdraws_evidence_id, row.withdraws_evidence_status,
            )
            if expected is None or actual != expected:
                raise RuntimeError("Consent evidence transfer verification failed")


def erase_player(
    db,
    player_id,
    *,
    subject_reference_provider: SubjectReferenceProvider | None = None,
):
    """Caller authenticates and verifies password before calling this helper.

    Consent evidence transfer and erasure must share the caller's transaction.
    If transfer or any subsequent delete fails, the caller must roll back.
    """
    player = db.scalar(
        select(Player).where(Player.id == player_id).with_for_update()
    )
    if player is None:
        # Repeated internal erasure is a safe no-op after the account is gone.
        return
    games = select(Game.id).where(Game.player_id == player_id)

    _retain_consent_history(db, player_id, subject_reference_provider)
    db.execute(
        delete(ConsentRequestReceipt).where(
            ConsentRequestReceipt.player_id == player_id
        )
    )
    # Withdrawals reference grants, so remove withdrawal rows before grants.
    db.execute(
        delete(PlayerConsentHistory).where(
            PlayerConsentHistory.player_id == player_id,
            PlayerConsentHistory.status == "withdrawn",
        )
    )
    db.execute(
        delete(PlayerConsentHistory).where(
            PlayerConsentHistory.player_id == player_id,
            PlayerConsentHistory.status == "granted",
        )
    )
    db.execute(
        delete(ConsentHistoryCoverage).where(
            ConsentHistoryCoverage.player_id == player_id
        )
    )

    for model, condition in (
        (Event, Event.player_id == player_id),
        (WalletTransaction, WalletTransaction.player_id == player_id),
        (Hint, Hint.game_id.in_(games)),
        (Guess, Guess.game_id.in_(games)),
        (Game, Game.player_id == player_id),
        (Journey, Journey.player_id == player_id),
        (AuthSession, AuthSession.player_id == player_id),
        (Player, Player.id == player_id),
    ):
        db.execute(delete(model).where(condition).execution_options(synchronize_session=False))
