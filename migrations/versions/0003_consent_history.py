"""Add purpose-specific consent history and coverage."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID


revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "player_consent_history",
        sa.Column("consent_id", UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "player_id",
            UUID(as_uuid=True),
            sa.ForeignKey("players.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("purpose", sa.String(32), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("policy_version", sa.String(64), nullable=False),
        sa.Column("effective_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("request_id", UUID(as_uuid=True), nullable=False),
        sa.Column("record_origin", sa.String(32), nullable=False),
        sa.Column("event_sequence", sa.BigInteger(), nullable=False),
        sa.Column("withdraws_consent_id", UUID(as_uuid=True)),
        sa.Column("withdraws_consent_status", sa.String(16)),
        sa.CheckConstraint(
            "purpose IN ('research','product_personalization')",
            name="ck_player_consent_history_purpose",
        ),
        sa.CheckConstraint(
            "status IN ('granted','withdrawn')",
            name="ck_player_consent_history_status",
        ),
        sa.CheckConstraint(
            "record_origin IN ('user_action','legacy_snapshot','system_migration')",
            name="ck_player_consent_history_origin",
        ),
        sa.CheckConstraint(
            "(withdraws_consent_id IS NULL AND withdraws_consent_status IS NULL) OR "
            "(status = 'withdrawn' AND withdraws_consent_id IS NOT NULL "
            "AND withdraws_consent_status IS NOT NULL "
            "AND withdraws_consent_status = 'granted')",
            name="ck_player_consent_history_withdrawal_target",
        ),
        sa.CheckConstraint(
            "event_sequence > 0",
            name="ck_player_consent_history_sequence_positive",
        ),
        sa.CheckConstraint(
            "request_id <> '00000000000000000000000000000000'",
            name="ck_player_consent_history_request_not_nil",
        ),
        sa.UniqueConstraint(
            "consent_id", "player_id", "purpose", "status",
            name="uq_player_consent_history_target_status",
        ),
        sa.UniqueConstraint(
            "player_id", "purpose", "request_id",
            name="uq_player_consent_history_request",
        ),
        sa.UniqueConstraint(
            "player_id", "purpose", "event_sequence",
            name="uq_player_consent_history_sequence",
        ),
        sa.ForeignKeyConstraint(
            ["withdraws_consent_id", "player_id", "purpose", "withdraws_consent_status"],
            [
                "player_consent_history.consent_id",
                "player_consent_history.player_id",
                "player_consent_history.purpose",
                "player_consent_history.status",
            ],
            name="fk_player_consent_history_withdraws_grant",
        ),
    )
    op.create_index(
        "ix_player_consent_history_player_purpose_effective_sequence",
        "player_consent_history",
        ["player_id", "purpose", "effective_at", "event_sequence"],
    )

    op.create_table(
        "consent_history_coverage",
        sa.Column(
            "player_id",
            UUID(as_uuid=True),
            sa.ForeignKey("players.id", ondelete="RESTRICT"),
            primary_key=True,
        ),
        sa.Column("purpose", sa.String(32), primary_key=True),
        sa.Column("history_complete_from", sa.DateTime(timezone=True)),
        sa.Column("coverage_status", sa.String(24), nullable=False),
        sa.CheckConstraint(
            "purpose IN ('research','product_personalization')",
            name="ck_consent_history_coverage_purpose",
        ),
        sa.CheckConstraint(
            "coverage_status IN ('complete','legacy_incomplete')",
            name="ck_consent_history_coverage_status",
        ),
        sa.CheckConstraint(
            "(coverage_status = 'complete' AND history_complete_from IS NOT NULL) OR "
            "(coverage_status = 'legacy_incomplete' AND history_complete_from IS NULL)",
            name="ck_consent_history_coverage_completeness",
        ),
    )


def downgrade():
    bind = op.get_bind()
    bind.execute(
        sa.text(
            "LOCK TABLE player_consent_history, consent_history_coverage "
            "IN ACCESS EXCLUSIVE MODE"
        )
    )
    history_has_rows = bind.execute(
        sa.text("SELECT EXISTS (SELECT 1 FROM player_consent_history LIMIT 1)")
    ).scalar_one()
    coverage_has_rows = bind.execute(
        sa.text("SELECT EXISTS (SELECT 1 FROM consent_history_coverage LIMIT 1)")
    ).scalar_one()
    if history_has_rows or coverage_has_rows:
        raise RuntimeError(
            "Refusing downgrade of 0003: consent history or coverage contains data. "
            "Export and review the data before using a separately approved procedure."
        )

    op.drop_table("consent_history_coverage")
    op.drop_index(
        "ix_player_consent_history_player_purpose_effective_sequence",
        table_name="player_consent_history",
    )
    op.drop_table("player_consent_history")
