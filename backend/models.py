from datetime import datetime, timezone
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger, Boolean, CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint, Index, Integer, JSON, String,
    UniqueConstraint, Uuid, text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class Identity:
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)


class Timestamp:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


json_type = JSON().with_variant(JSONB, "postgresql")


class Player(Identity, Timestamp, Base):
    __tablename__ = "players"
    username: Mapped[str] = mapped_column(String(32), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    is_guest: Mapped[bool] = mapped_column(Boolean, default=False)
    consent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    consent_version: Mapped[str | None] = mapped_column(String(32))
    experiment_group: Mapped[str | None] = mapped_column(String(32))


class PlayerConsentHistory(Base):
    __tablename__ = "player_consent_history"

    consent_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    player_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("players.id", ondelete="RESTRICT"), nullable=False
    )
    purpose: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    policy_version: Mapped[str] = mapped_column(String(64), nullable=False)
    effective_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    request_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    record_origin: Mapped[str] = mapped_column(String(32), nullable=False)
    event_sequence: Mapped[int] = mapped_column(BigInteger, nullable=False)
    withdraws_consent_id: Mapped[UUID | None] = mapped_column(Uuid)
    # A checked discriminator lets the composite FK enforce that a referenced
    # withdrawal target is a grant for the same player and purpose.
    withdraws_consent_status: Mapped[str | None] = mapped_column(String(16))

    __table_args__ = (
        CheckConstraint(
            "purpose IN ('research','product_personalization')",
            name="ck_player_consent_history_purpose",
        ),
        CheckConstraint(
            "status IN ('granted','withdrawn')",
            name="ck_player_consent_history_status",
        ),
        CheckConstraint(
            "record_origin IN ('user_action','legacy_snapshot','system_migration')",
            name="ck_player_consent_history_origin",
        ),
        CheckConstraint(
            "(withdraws_consent_id IS NULL AND withdraws_consent_status IS NULL) OR "
            "(status = 'withdrawn' AND withdraws_consent_id IS NOT NULL "
            "AND withdraws_consent_status IS NOT NULL "
            "AND withdraws_consent_status = 'granted')",
            name="ck_player_consent_history_withdrawal_target",
        ),
        CheckConstraint(
            "event_sequence > 0",
            name="ck_player_consent_history_sequence_positive",
        ),
        CheckConstraint(
            "request_id <> '00000000000000000000000000000000'",
            name="ck_player_consent_history_request_not_nil",
        ),
        UniqueConstraint(
            "consent_id", "player_id", "purpose", "status",
            name="uq_player_consent_history_target_status",
        ),
        UniqueConstraint(
            "consent_id", "player_id", "purpose", "status", "request_id",
            name="uq_player_consent_history_event_request_target",
        ),
        UniqueConstraint(
            "player_id", "purpose", "request_id",
            name="uq_player_consent_history_request",
        ),
        UniqueConstraint(
            "player_id", "purpose", "event_sequence",
            name="uq_player_consent_history_sequence",
        ),
        ForeignKeyConstraint(
            ["withdraws_consent_id", "player_id", "purpose", "withdraws_consent_status"],
            [
                "player_consent_history.consent_id",
                "player_consent_history.player_id",
                "player_consent_history.purpose",
                "player_consent_history.status",
            ],
            name="fk_player_consent_history_withdraws_grant",
        ),
        Index(
            "ix_player_consent_history_player_purpose_effective_sequence",
            "player_id", "purpose", "effective_at", "event_sequence",
        ),
    )


class ConsentRequestReceipt(Base):
    __tablename__ = "consent_request_receipts"

    receipt_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    player_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey(
            "players.id",
            ondelete="RESTRICT",
            name="fk_consent_request_receipts_player",
        ),
        nullable=False,
    )
    purpose: Mapped[str] = mapped_column(String(32), nullable=False)
    request_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    action: Mapped[str] = mapped_column(String(16), nullable=False)
    policy_version: Mapped[str] = mapped_column(String(64), nullable=False)
    result_status: Mapped[str] = mapped_column(String(16), nullable=False)
    result_policy_version: Mapped[str] = mapped_column(String(64), nullable=False)
    result_effective_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    consent_id: Mapped[UUID | None] = mapped_column(Uuid)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    __table_args__ = (
        CheckConstraint(
            "purpose IN ('research','product_personalization')",
            name="ck_consent_request_receipts_purpose",
        ),
        CheckConstraint(
            "action IN ('grant','withdraw')",
            name="ck_consent_request_receipts_action",
        ),
        CheckConstraint(
            "result_status IN ('granted','withdrawn')",
            name="ck_consent_request_receipts_result_status",
        ),
        CheckConstraint(
            "(action = 'grant' AND result_status = 'granted') OR "
            "(action = 'withdraw' AND result_status = 'withdrawn')",
            name="ck_consent_request_receipts_action_result",
        ),
        CheckConstraint(
            "request_id <> '00000000000000000000000000000000'",
            name="ck_consent_request_receipts_request_not_nil",
        ),
        CheckConstraint(
            "policy_version ~ '[^[:space:]]' AND "
            "result_policy_version ~ '[^[:space:]]'",
            name="ck_consent_request_receipts_policy_versions_nonempty",
        ),
        CheckConstraint(
            "consent_id IS NULL OR "
            "consent_id <> '00000000000000000000000000000000'",
            name="ck_consent_request_receipts_consent_not_nil",
        ),
        UniqueConstraint(
            "player_id", "purpose", "request_id",
            name="uq_consent_request_receipts_player_purpose_request",
        ),
        ForeignKeyConstraint(
            ["consent_id", "player_id", "purpose", "result_status", "request_id"],
            [
                "player_consent_history.consent_id",
                "player_consent_history.player_id",
                "player_consent_history.purpose",
                "player_consent_history.status",
                "player_consent_history.request_id",
            ],
            name="fk_consent_request_receipts_event_request",
        ),
        Index(
            "ix_consent_request_receipts_consent_id",
            "consent_id",
        ),
    )


class ConsentHistoryCoverage(Base):
    __tablename__ = "consent_history_coverage"

    player_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("players.id", ondelete="RESTRICT"),
        primary_key=True,
    )
    purpose: Mapped[str] = mapped_column(String(32), primary_key=True)
    history_complete_from: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    coverage_status: Mapped[str] = mapped_column(String(24), nullable=False)

    __table_args__ = (
        CheckConstraint(
            "purpose IN ('research','product_personalization')",
            name="ck_consent_history_coverage_purpose",
        ),
        CheckConstraint(
            "coverage_status IN ('complete','legacy_incomplete')",
            name="ck_consent_history_coverage_status",
        ),
        CheckConstraint(
            "(coverage_status = 'complete' AND history_complete_from IS NOT NULL) OR "
            "(coverage_status = 'legacy_incomplete' AND history_complete_from IS NULL)",
            name="ck_consent_history_coverage_completeness",
        ),
    )


class RetainedConsentEvidence(Base):
    """Minimized, purpose-scoped HMAC evidence retained after account erasure.

    The subject token is a keyed pseudonym, not anonymous data. Key custody,
    access restrictions and approved retention remain deployment obligations.
    """

    __tablename__ = "retained_consent_evidence"

    evidence_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    subject_token: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    purpose: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    policy_version: Mapped[str] = mapped_column(String(64), nullable=False)
    effective_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    event_sequence: Mapped[int] = mapped_column(BigInteger, nullable=False)
    record_origin: Mapped[str] = mapped_column(String(32), nullable=False)
    subject_namespace: Mapped[str | None] = mapped_column(String(64))
    subject_scope: Mapped[str | None] = mapped_column(String(32))
    subject_key_version: Mapped[str | None] = mapped_column(String(64))
    withdraws_evidence_id: Mapped[UUID | None] = mapped_column(Uuid)
    withdraws_evidence_status: Mapped[str | None] = mapped_column(String(16))
    retained_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    __table_args__ = (
        CheckConstraint(
            "purpose IN ('research','product_personalization')",
            name="ck_retained_consent_evidence_purpose",
        ),
        CheckConstraint(
            "status IN ('granted','withdrawn')",
            name="ck_retained_consent_evidence_status",
        ),
        CheckConstraint(
            "record_origin IN ('user_action','legacy_snapshot','system_migration')",
            name="ck_retained_consent_evidence_origin",
        ),
        CheckConstraint(
            "event_sequence > 0",
            name="ck_retained_consent_evidence_sequence_positive",
        ),
        CheckConstraint(
            "policy_version ~ '[^[:space:]]'",
            name="ck_retained_consent_evidence_policy_nonempty",
        ),
        CheckConstraint(
            "subject_key_version IS NULL OR subject_key_version ~ '[^[:space:]]'",
            name="ck_retained_consent_evidence_key_version_nonempty",
        ),
        CheckConstraint(
            "subject_namespace IS NULL OR subject_namespace ~ '^[A-Za-z0-9._-]{1,64}$'",
            name="ck_retained_consent_evidence_namespace_format",
        ),
        CheckConstraint(
            "subject_scope IS NULL OR subject_scope IN ('consent_history','legacy_snapshot')",
            name="ck_retained_consent_evidence_scope",
        ),
        CheckConstraint(
            "evidence_id <> '00000000000000000000000000000000' AND "
            "subject_token <> '00000000000000000000000000000000'",
            name="ck_retained_consent_evidence_ids_not_nil",
        ),
        CheckConstraint(
            "(withdraws_evidence_id IS NULL AND withdraws_evidence_status IS NULL) OR "
            "(status = 'withdrawn' AND withdraws_evidence_id IS NOT NULL "
            "AND withdraws_evidence_status IS NOT NULL "
            "AND withdraws_evidence_status = 'granted')",
            name="ck_retained_consent_evidence_withdrawal_target",
        ),
        UniqueConstraint(
            "evidence_id", "subject_token", "purpose", "status",
            name="uq_retained_consent_evidence_target_status",
        ),
        UniqueConstraint(
            "subject_token", "purpose", "event_sequence",
            name="uq_retained_consent_evidence_sequence",
        ),
        ForeignKeyConstraint(
            ["withdraws_evidence_id", "subject_token", "purpose", "withdraws_evidence_status"],
            [
                "retained_consent_evidence.evidence_id",
                "retained_consent_evidence.subject_token",
                "retained_consent_evidence.purpose",
                "retained_consent_evidence.status",
            ],
            name="fk_retained_consent_evidence_withdraws_grant",
        ),
        Index(
            "ix_retained_consent_evidence_subject_purpose_time_sequence",
            "subject_token", "purpose", "effective_at", "event_sequence",
        ),
    )


class RetainedEvidencePurgeAudit(Base):
    """Minimal audit for authorized internal evidence purge requests."""

    __tablename__ = "retained_evidence_purge_audit"

    audit_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    request_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    subject_token: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    purpose: Mapped[str] = mapped_column(String(32), nullable=False)
    actor_reference: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    records_purged: Mapped[int] = mapped_column(Integer, nullable=False)
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        CheckConstraint(
            "purpose IN ('research','product_personalization')",
            name="ck_retained_evidence_purge_audit_purpose",
        ),
        CheckConstraint(
            "request_id <> '00000000000000000000000000000000' AND "
            "subject_token <> '00000000000000000000000000000000' AND "
            "audit_id <> '00000000000000000000000000000000' AND "
            "actor_reference <> '00000000000000000000000000000000'",
            name="ck_retained_evidence_purge_audit_ids_not_nil",
        ),
        CheckConstraint(
            "records_purged >= 0",
            name="ck_retained_evidence_purge_audit_count_nonnegative",
        ),
        UniqueConstraint(
            "request_id",
            name="uq_retained_evidence_purge_audit_request_id",
        ),
        Index(
            "ix_retained_evidence_purge_audit_subject_purpose_requested",
            "subject_token", "purpose", "requested_at",
        ),
    )


class AuthSession(Identity, Timestamp, Base):
    __tablename__ = "auth_sessions"
    player_id: Mapped[UUID] = mapped_column(ForeignKey("players.id"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Solution(Identity, Base):
    __tablename__ = "solutions"
    word: Mapped[str] = mapped_column(String(5), unique=True)
    difficulty: Mapped[int] = mapped_column(Integer)
    frequency_score: Mapped[float | None]
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    __table_args__ = (CheckConstraint("difficulty BETWEEN 1 AND 5"),)


class AllowedGuess(Base):
    __tablename__ = "allowed_guesses"
    word: Mapped[str] = mapped_column(String(5), primary_key=True)


class Journey(Identity, Timestamp, Base):
    __tablename__ = "journeys"
    player_id: Mapped[UUID] = mapped_column(ForeignKey("players.id"), index=True)
    status: Mapped[str] = mapped_column(String(16), default="active")
    current_level: Mapped[int] = mapped_column(Integer)
    can_select_level: Mapped[bool] = mapped_column(Boolean, default=False)
    transition_reason: Mapped[str] = mapped_column(String(48))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        CheckConstraint("status IN ('active','completed')"),
        CheckConstraint("current_level BETWEEN 1 AND 5"),
        CheckConstraint(
            "(status = 'active' AND completed_at IS NULL) OR "
            "(status = 'completed' AND completed_at IS NOT NULL)",
            name="ck_journeys_completion_state",
        ),
        CheckConstraint("status != 'completed' OR can_select_level = false",
                        name="ck_journeys_completed_cannot_reselect"),
        UniqueConstraint("id", "player_id", name="uq_journeys_id_player"),
        Index("uq_active_journey", "player_id", unique=True,
              postgresql_where=text("status = 'active'"), sqlite_where=text("status = 'active'")),
    )


class Game(Identity, Base):
    __tablename__ = "games"
    player_id: Mapped[UUID] = mapped_column(ForeignKey("players.id"))
    journey_id: Mapped[UUID | None] = mapped_column(Uuid, index=True)
    solution_id: Mapped[UUID] = mapped_column(ForeignKey("solutions.id"))
    difficulty: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), default="active")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    policy_version: Mapped[str] = mapped_column(String(32))
    model_version: Mapped[str | None] = mapped_column(String(32))
    feature_cutoff_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    decision_json: Mapped[dict] = mapped_column(json_type)
    request_id: Mapped[UUID] = mapped_column(Uuid)
    __table_args__ = (
        ForeignKeyConstraint(
            ["journey_id", "player_id"], ["journeys.id", "journeys.player_id"],
            name="fk_games_journey_player_journeys",
        ),
        UniqueConstraint("player_id", "request_id"),
        CheckConstraint("status IN ('active','won','lost','abandoned')"),
        CheckConstraint("difficulty BETWEEN 1 AND 5"),
        Index("ix_games_player_started", "player_id", "started_at"),
        Index("uq_active_player", "player_id", unique=True,
              postgresql_where=text("status = 'active'"), sqlite_where=text("status = 'active'")),
    )


class Guess(Identity, Timestamp, Base):
    __tablename__ = "guesses"
    game_id: Mapped[UUID] = mapped_column(ForeignKey("games.id"))
    guess_index: Mapped[int] = mapped_column(Integer)
    guess_word: Mapped[str] = mapped_column(String(5))
    feedback: Mapped[list] = mapped_column(json_type)
    elapsed_ms: Mapped[int] = mapped_column(Integer)
    request_id: Mapped[UUID] = mapped_column(Uuid)
    __table_args__ = (
        UniqueConstraint("game_id", "guess_index"), UniqueConstraint("game_id", "request_id"),
        CheckConstraint("guess_index BETWEEN 1 AND 6"), CheckConstraint("elapsed_ms >= 0"),
        Index("ix_guesses_game_created", "game_id", "created_at"),
    )


class Hint(Identity, Timestamp, Base):
    __tablename__ = "hints"
    game_id: Mapped[UUID] = mapped_column(ForeignKey("games.id"), index=True)
    type: Mapped[str] = mapped_column(String(32))
    cost: Mapped[int] = mapped_column(Integer)
    result_json: Mapped[dict] = mapped_column(json_type)
    idempotency_key: Mapped[UUID] = mapped_column(Uuid, unique=True)


class WalletTransaction(Identity, Timestamp, Base):
    __tablename__ = "wallet_transactions"
    player_id: Mapped[UUID] = mapped_column(ForeignKey("players.id"), index=True)
    game_id: Mapped[UUID | None] = mapped_column(ForeignKey("games.id"))
    amount: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(String(64))
    idempotency_key: Mapped[UUID] = mapped_column(Uuid, unique=True)


class Event(Identity, Base):
    __tablename__ = "events"
    player_id: Mapped[UUID] = mapped_column(ForeignKey("players.id"), index=True)
    game_id: Mapped[UUID | None] = mapped_column(ForeignKey("games.id"))
    event_type: Mapped[str] = mapped_column(String(32))
    event_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    payload_json: Mapped[dict] = mapped_column(json_type, default=dict)
    source: Mapped[str] = mapped_column(String(16), default="real")
    __table_args__ = (Index("ix_events_game_at", "game_id", "event_at"),)
